"""Scoped Actor canonical JSON writes with an atomic head and exact publication proof."""
import json
import os
from types import SimpleNamespace
from single_target_delete import PinnedDeleteRejected,SingleTargetDelete,validate_target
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

ACTOR_DELETE_ROOT='canonical-files/binari/actors'

def retirement(store,aid):
    need(match(aid,OFFICIAL))
    return store.layout_path(f'.actor-deleted/{aid}.json')

def check_story_references(store,aid):
    # Story publication uses this same cinematic writer lock. Include durable
    # in-flight Story journals so later recovery cannot create a dangling pin.
    from story_store import read as story_read,packet_ok as story_packet, story_path
    from story_contract import LIMIT as story_limit
    def assert_unbound(record):
        if record is not None and any(row['actorId']==aid for row in record['bindings']['actors']):
            raise PinnedDeleteRejected('Actor is referenced by a published or staged Story')
    for folder,journal in [((),False),(('.pending',),True)]:
        root=story_path(store,*folder)
        if not root.exists():continue
        for path in root.iterdir():
            sid=path.stem if journal and path.suffix=='.json' else path.name if not journal else ''
            if not match(sid,OFFICIAL):continue
            if journal:
                packet=canonical_read(store,story_path(store,*folder,sid+'.json'),story_limit+1024)
                if packet is None:continue
                need(story_packet(packet) and packet['state']['storyId']==sid)
                record=packet['state']
                assert_unbound(record)
            else:
                assert_unbound(story_read(store,story_path(store,sid,'metadata.json'),sid))
                assert_unbound(story_read(store,story_path(store,sid,'overview','metadata.json'),sid))
                for group in ('chapters','dialogues'):
                    bucket=story_path(store,sid,group)
                    if not bucket.exists():continue
                    for child in bucket.iterdir():
                        if match(child.name,OFFICIAL):
                            assert_unbound(story_read(store,story_path(store,sid,group,child.name,'metadata.json'),child.name))

def remove_actor_folder(store,command):
    try:
        need(exact(command,('operationId','target','expected')))
        target=validate_target(command['target']);aid=target['path'];expected=command['expected']
        need(target['root']==ACTOR_DELETE_ROOT and target['kind']=='directory' and match(aid,OFFICIAL) and
             match(command['operationId'],r'workflow\.task\.[a-f0-9]{64}') and expected_pin(expected))
    except (KeyError,TypeError,ValueError) as exc:raise PinnedDeleteRejected('Actor delete binding') from exc
    with store.lock():
        try:
            folder=store.layout_path(f'actors/{aid}')
            marker=retirement(store,aid)
            frozen=canonical_read(store,marker,4096)
            if frozen is not None:need(frozen==command)
            if folder.exists():
                pending=store.layout_path(f'.actor-pending/{aid}.json')
                need(not pending.exists())
                current=read(store,store.layout_path(f'actors/{aid}/metadata.json'),aid)
                need(current is not None and all(current[k]==v for k,v in expected.items()))
                _,published=receipt(store,aid,current['officialRequestId'],current['revision'])
                need(published==current)
                check_story_references(store,aid)
            else:need(frozen==command)
            if frozen is None:store.write(marker,wire(command)+b'\n')
        except (FileNotFoundError,NotADirectoryError,ValueError) as exc:
            raise PinnedDeleteRejected('Actor revision no longer matches') from exc
        return SingleTargetDelete(SimpleNamespace(root=folder.parent),ACTOR_DELETE_ROOT).remove_locked(
            {'operationId':command['operationId'],'target':target})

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
        if retirement(store,aid).exists():raise Conflict('Actor retired')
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
        if v['settings']['tts']:
            from workflow_audio_store import require_published_tts
            pin=v['settings']['tts']
            require_published_tts(store.root.parent/'tts',pin['id'],pin['sha256'],voice=True)
        store.write(pending,wire(packet)+b'\n')
        return finish_pending(store,path,pending,packet,aid)
