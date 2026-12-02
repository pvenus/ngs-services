"""Scoped Story canonical JSON writes with an atomic head and exact publication proof."""
import json
import os
from story_contract import LIMIT,OFFICIAL,exact,match,revision,state,wire
from server import Conflict

def need(ok):
    if not ok:raise ValueError('STORY_STORAGE_INVALID')

def canonical_read(store,path,maximum):
    try:raw=store._read(path,maximum)
    except FileNotFoundError:return None
    record=json.loads(raw)
    need(raw==wire(record)+b'\n')
    return record

def read(store,path,aid):
    record=canonical_read(store,path,LIMIT)
    need(record is None or state(record) and record['storyId']==aid)
    return record

def receipt(store,aid,oid,revision_num):
    path=store.layout_path(f'.story-receipts/{aid}/{oid}.json')
    value=read(store,path,aid)
    need(value is None or value['officialRequestId']==oid and value['revision']==revision_num)
    return path,value

def expected_pin(expect):
    return exact(expect,('revision','officialRequestId')) and revision(expect['revision']) and match(expect['officialRequestId'],OFFICIAL)

def packet_ok(packet):
    if not exact(packet,('expected','state')) or not state(packet['state']):return False
    expect=packet['expected'];v=packet['state'];n=v['revision']
    return (expect is None and n==1 or expected_pin(expect) and n==expect['revision']+1 and v['officialRequestId']!=expect['officialRequestId'])

def require_base(current,v,expected):
    if expected is None:
        if current is not None:raise Conflict('story already exists')
    elif current is None or current['revision']!=expected['revision'] or current['officialRequestId']!=expected['officialRequestId'] or current['intent']!=v['intent'] or current['title']!=v['title']:
        raise Conflict('story revision changed')

def finish_pending(store,path,pending,packet,aid):
    """Recover only a previously authorized, durable write; never accept stale CAS."""
    v=packet['state']
    need(packet_ok(packet) and v['storyId']==aid)
    current=read(store,path,aid)
    if current!=v:
        require_base(current,v,packet['expected'])
        store.write(path,wire(v)+b'\n')
    need(read(store,path,aid)==v)
    stored_path,stored=receipt(store,aid,v['officialRequestId'],v['revision'])
    need(stored is None or stored==v)
    if stored is None:store.write(stored_path,wire(v)+b'\n')
    pending.unlink()
    fd=os.open(pending.parent,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
    return v

def require_cinematic_bindings(store,data):
    from actor_store import read as actor_read,receipt as actor_receipt,retirement as actor_retirement
    for aid in {row['actorId'] for row in data['actors']}:
        if actor_retirement(store,aid).exists():raise Conflict('story actor retired')
        actor=actor_read(store,store.layout_path(f'actors/{aid}/metadata.json'),aid)
        if actor is None:raise Conflict('story actor not published')
        _,stored=actor_receipt(store,aid,actor['officialRequestId'],actor['revision'])
        if stored!=actor:raise Conflict('story actor receipt not published')
    for cid in {row['cinematicId'] for row in data['cinematics']}:
        try:
            if cid in store._archived():raise Conflict('story cinematic hidden')
            found=store._seq_result(cid)
            if found.get('group'):raise Conflict('story cinematic cannot be a background sequence')
        except FileNotFoundError:
            try:store._result(cid)
            except FileNotFoundError as exc:raise Conflict('story cinematic not published') from exc

def call(store,operation,packet):
    if operation=='result':
        need(exact(packet,('storyId','officialRequestId','revision')) and match(packet['storyId'],OFFICIAL) and
             match(packet['officialRequestId'],OFFICIAL) and revision(packet['revision']))
        aid,oid,n=packet['storyId'],packet['officialRequestId'],packet['revision']
        with store.lock():
            current=read(store,store.layout_path(f'stories/{aid}/metadata.json'),aid)
            _,saved=receipt(store,aid,oid,n)
            if current is None or saved is None or current['revision']<n or current['revision']==n and current!=saved:
                raise FileNotFoundError('story not published')
            return saved
    need(operation=='publish' and packet_ok(packet))
    expect=packet['expected'];v=packet['state'];aid,oid,n=v['storyId'],v['officialRequestId'],v['revision']
    with store.lock():
        path=store.layout_path(f'stories/{aid}/metadata.json')
        pending=store.layout_path(f'.story-pending/{aid}.json')
        journal=canonical_read(store,pending,LIMIT+1024)
        if journal is not None:
            need(packet_ok(journal))
            finish_pending(store,path,pending,journal,aid)
        current=read(store,path,aid)
        _,saved=receipt(store,aid,oid,n)
        if saved is not None:
            # The first valid result of one admitted generation wins its retry.
            same=all(saved[k]==v[k] for k in v if k!='script' or n!=1)
            if not same:raise Conflict('story retry changed input')
            need(current is not None and (current['revision']>n or current==saved))
            return saved
        require_base(current,v,expect)
        require_cinematic_bindings(store,v['bindings'])
        store.write(pending,wire(packet)+b'\n')
        return finish_pending(store,path,pending,packet,aid)
