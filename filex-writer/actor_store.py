"""Scoped Actor canonical JSON writes with an atomic head and exact publication proof."""
import json
import os
from actor_contract import LIMIT,OFFICIAL,exact,match,revision,state,wire
from server import Conflict

def need(ok):
    if not ok:raise ValueError('ACTOR_STORAGE_INVALID')

def canonical_read(store,path,maximum):
    try:raw=store._read(path,maximum)
    except FileNotFoundError:return None
    record=json.loads(raw)
    need(raw==wire(record)+b'\n')
    return record

def read(store,path,aid):
    record=canonical_read(store,path,LIMIT)
    need(record is None or state(record) and record['actorId']==aid)
    return record

def receipt(store,aid,oid,revision_num):
    path=store.layout_path(f'.actor-receipts/{aid}/{oid}.json')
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
        if current is not None:raise Conflict('actor already exists')
    elif current is None or current['revision']!=expected['revision'] or current['officialRequestId']!=expected['officialRequestId'] or current['intent']!=v['intent']:
        raise Conflict('actor revision changed')

def finish_pending(store,path,pending,packet,aid):
    """Recover only a previously authorized, durable write; never accept stale CAS."""
    v=packet['state']
    need(packet_ok(packet) and v['actorId']==aid)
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

def call(store,operation,packet):
    if operation=='result':
        need(exact(packet,('actorId','officialRequestId','revision')) and match(packet['actorId'],OFFICIAL) and
             match(packet['officialRequestId'],OFFICIAL) and revision(packet['revision']))
        aid,oid,n=packet['actorId'],packet['officialRequestId'],packet['revision']
        with store.lock():
            current=read(store,store.layout_path(f'actors/{aid}/metadata.json'),aid)
            _,saved=receipt(store,aid,oid,n)
            if current is None or saved is None or current['revision']<n or current['revision']==n and current!=saved:
                raise FileNotFoundError('actor not published')
            return saved
    need(operation=='publish' and packet_ok(packet))
    expect=packet['expected'];v=packet['state'];aid,oid,n=v['actorId'],v['officialRequestId'],v['revision']
    with store.lock():
        path=store.layout_path(f'actors/{aid}/metadata.json')
        pending=store.layout_path(f'.actor-pending/{aid}.json')
        journal=canonical_read(store,pending,LIMIT+1024)
        if journal is not None:
            need(packet_ok(journal))
            finish_pending(store,path,pending,journal,aid)
        current=read(store,path,aid)
        _,saved=receipt(store,aid,oid,n)
        if saved is not None:
            # The first valid result of one admitted generation wins its retry.
            same=all(saved[k]==v[k] for k in v if k!='characterNotes' or n!=1)
            if not same:raise Conflict('actor retry changed input')
            need(current is not None and (current['revision']>n or current==saved))
            return saved
        require_base(current,v,expect)
        store.write(pending,wire(packet)+b'\n')
        return finish_pending(store,path,pending,packet,aid)
