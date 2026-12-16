"""Scoped Story canonical JSON writes with an atomic head and exact publication proof."""
import hashlib
import json
import os
import re
from datetime import datetime, timezone
import stat
import time
from story_contract import LIMIT,MARKDOWN_LIMIT,OFFICIAL,exact,match,revision,state,markdown_state,markdown_filename,character_link,wire,story_parts,script_markdown,restore_story_source,SCRIPT_SOURCE_LIMIT,text,story_link,legacy_character_markdown
from server import Conflict
from types import SimpleNamespace
from single_target_delete import PinnedDeleteRejected,SingleTargetDelete,STAMP,validate_target
STORY_DELETE_ROOT='canonical-files/binari/stories'

def recovery_id(root,operation):
    return hashlib.sha256(json.dumps([root,operation],separators=(',',':')).encode()).hexdigest()


def document_recovery(store,root,archive_root,operation,*,create=False):
    """A single private timestamp slot per exact published deletion.

    Caller holds the Filex lock. Write the stable pointer before moving any
    source so a process interruption cannot allocate a different slot.
    """
    rid=recovery_id(root,operation['operationId'])
    pointer=archive_root(store,'.version-operations',rid+'.json')
    current=canonical_read(store,pointer,4096)
    if current is None and create:
        stamp=document_version_slot(store,archive_root)
        current={'version':stamp,**operation}
        store.write(pointer,wire(current)+b'\n')
    if current is None:return None
    need(exact(current,('version','operationId','target')) and
         type(current['version']) is str and STAMP.fullmatch(current['version']) and
         current=={'version':current['version'],**operation})
    stamp=current['version']
    return SingleTargetDelete(SimpleNamespace(root=archive_root(store)),root,archive='.versions',slot=stamp),archive_root(store,'.versions',stamp)


def document_version_slot(store,archive_root):
    versions=archive_root(store,'.versions')
    versions.mkdir(mode=0o700,exist_ok=True)
    st=versions.lstat()
    need(stat.S_ISDIR(st.st_mode) and st.st_uid==os.getuid() and stat.S_IMODE(st.st_mode)==0o700)
    now=time.time_ns()//1_000_000
    for offset in range(1000):
        ms=now+offset
        stamp=datetime.fromtimestamp(ms//1000,timezone.utc).strftime('%Y%m%dT%H%M%S')+f'.{ms%1000:03d}Z'
        slot=archive_root(store,'.versions',stamp)
        try:slot.mkdir(mode=0o700)
        except FileExistsError:continue
        fd=os.open(versions,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
        return stamp
    raise Conflict('document version time collision')


def document_migration_snapshot(store,archive_root,kind,source,files):
    """Archive exact before-images of an explicit storage migration.

    Never called by ordinary publication/regeneration. A stable plan key and
    digest record make reruns idempotent and detect divergence before cleanup.
    """
    need(source and all(type(name) is str and name and not name.startswith('.') and '/' not in name
                        and type(data) is bytes for name,data in files.items()) and files)
    hashes={name:hashlib.sha256(data).hexdigest() for name,data in files.items()}
    key=hashlib.sha256(wire([kind,source,hashes])).hexdigest()
    pointer=archive_root(store,'.version-migrations',key+'.json')
    summary=canonical_read(store,pointer,4096)
    expected={'operation':'migrate','kind':kind,'source':source,'entries':hashes}
    if summary is None:
        summary={**expected,'version':document_version_slot(store,archive_root)}
        store.write(pointer,wire(summary)+b'\n')
    need(type(summary.get('version')) is str and STAMP.fullmatch(summary['version'])
         and summary=={**expected,'version':summary['version']})
    target=archive_root(store,'.versions',summary['version'],'target')
    for name,data in files.items():
        path=target/name
        if path.exists():need(store._read(path,len(data))==data)
        else:store.write(path,data)
    need({child.name for child in target.iterdir()}==set(files))
    record=target.parent/'record.json'
    exists=canonical_read(store,record,4096)
    if exists is None:store.write(record,wire(summary)+b'\n')
    else:need(exists==summary)
    return summary['version']


def document_delete_record(store,slot,operation,row,recovery):
    """Archival bookkeeping only: never duplicate the Markdown in JSON."""
    record={'operation':'remove','version':slot.name,**operation,
            'document':publication_proof(row),'recoveryId':recovery}
    path=slot/'record.json'
    existing=canonical_read(store,path,4096)
    if existing is None:store.write(path,wire(record)+b'\n')
    else:need(existing==record)


def retirement(store,sid):
    return story_path(store,'.deleted',sid+'.json')

def require_no_story_dependents(store,sid):
    from assembly_store import head,revision as assembly_revision,retirement as assembly_retirement,base
    assemblies=store.layout_path('assemblies')
    if assemblies.is_dir():
        for child in assemblies.iterdir():
            if not match(child.name,OFFICIAL) or assembly_retirement(store,child.name).exists():continue
            folder=base(store,child.name)
            pin=head(store,folder)
            if pin and (assembly_revision(store,folder,pin['revision']).get('storyFlow') or {}).get('storyId')==sid:
                raise PinnedDeleteRejected('story is connected to published assembly')
    # Keep descendants safe: moving assets beneath their story must never
    # turn a single-target deletion into an implicit cascade.
    for kind in ('chapters','dialogues','directions'):
        folder=story_path(store,sid,kind)
        if folder.is_dir() and any(folder.iterdir()):
            raise PinnedDeleteRejected('story folder contains independently published content')
    for ident in story_ids(store):
        if ident==sid:continue
        record=read_story(store,ident)
        # Dialogue's source pins are generation-time provenance, not live dependencies.
        if record and record.get('design',{}).get('kind')=='dialogue':continue
        if record and (any(ref['id']==sid for ref in record.get('references',[])) or any((ref or {}).get('id')==sid for key,ref in record.get('design',{}).items() if key in ('story','chapter'))):
            raise PinnedDeleteRejected('story has a published chapter or dialogue')

def direction_retirement(store,oid):
    return story_path(store,'.direction-deleted',oid+'.json')

def remove_story_direction(store,command):
    """Archive one published direction without moving its story or other results."""
    from media_store import source_entry,source_image,CINEMATIC_MAX,wire as media_wire
    try:
        need(exact(command,('operationId','target','expected')))
        target=validate_target(command['target']);pin=command['expected']
        owner,segment,oid=target['path'].split('/')
        need(target['root']==STORY_DELETE_ROOT and target['kind']=='directory' and segment=='directions'
             and owner!=oid and match(owner,OFFICIAL) and match(oid,OFFICIAL)
             and match(command['operationId'],r'workflow\.task\.[a-f0-9]{64}')
             and exact(pin,('officialRequestId','sha256')) and pin['officialRequestId']==oid
             and type(pin['sha256']) is str and re.fullmatch('[a-f0-9]{64}',pin['sha256']))
    except (KeyError,ValueError,TypeError) as exc:
        raise PinnedDeleteRejected('story direction delete binding') from exc

    def verify(folder):
        raw=store._read(folder/'metadata.json',8192)
        m=source_entry(json.loads(raw))
        need(media_wire(m)==raw and 'storyDirection' in m and m['storyOwnerId']==owner
             and m['officialRequestId']==oid and m['sha256']==pin['sha256']
             and {p.name for p in folder.iterdir()}=={'metadata.json','source.png'}
             and store._read(store._source_receipt(oid,direction=True),8192)==raw)
        source_image(store._read(folder/'source.png',CINEMATIC_MAX),m)

    with store.lock():
        try:
            marker=direction_retirement(store,oid)
            frozen=canonical_read(store,marker,4096)
            need(frozen is None or frozen==command)
            folder=story_path(store,owner,'directions',oid)
            exists=folder.exists()
            if exists:verify(folder)
            else:need(frozen==command)
            if frozen is None:store.write(marker,wire(command)+b'\n')
        except (FileNotFoundError,NotADirectoryError,ValueError) as exc:
            raise PinnedDeleteRejected('story direction no longer matches') from exc
        operation={'operationId':command['operationId'],'target':target}
        version=document_recovery(store,STORY_DELETE_ROOT,story_path,operation,create=exists)
        need(version is not None)
        deleter,slot=version
        result=deleter.remove_locked(operation)
        need(deleter.verify_recovery_locked(operation,result['recoveryId']))
        verify(slot/'target')
        return result


def remove_story_folder(store,command):
    try:
        need(exact(command,('operationId','target','expected')))
        target=validate_target(command['target']);sid=target['path'];pin=command['expected']
        need(target['root']==STORY_DELETE_ROOT and target['kind']=='directory' and match(sid,OFFICIAL)
             and match(command['operationId'],r'workflow\.task\.[a-f0-9]{64}') and expected_pin(pin))
    except (KeyError,ValueError,TypeError) as e:
        raise PinnedDeleteRejected('story delete binding') from e
    with store.lock():
        try:
            marker=retirement(store,sid);frozen=canonical_read(store,marker,4096)
            need(frozen is None or frozen==command)
            alias=canonical_read(store,story_parent_path(store,sid),4096)
            head=story_head_path(store,sid)
            if alias and head==story_path(store,sid,'metadata.json') and not head.exists():
                folder=story_path(store,alias['parentId'],alias['kind']+'s',sid)
            else:
                folder=head.parent
                if folder.name=='overview':folder=folder.parent
            if folder.exists():
                need(not story_path(store,'.pending',sid+'.json').exists())
                row=read_story(store,sid)
                need(row is not None and all(row[k]==v for k,v in pin.items()))
                _,saved=receipt(store,sid,row['officialRequestId'],row['revision'])
                need(saved==publication_proof(row))
                require_no_story_dependents(store,sid)
            else:
                need(frozen==command)
            if frozen is None:store.write(marker,wire(command)+b'\n')
        except (FileNotFoundError,NotADirectoryError,ValueError) as e:
            raise PinnedDeleteRejected('story revision no longer matches') from e
        # The public target still uses one story ID. The storage primitive
        # receives the exact resolved relative path under the same project root.
        root=story_path(store)
        operation={'operationId':command['operationId'],'target':{**target,'path':folder.relative_to(root).as_posix()}}
        version=document_recovery(store,STORY_DELETE_ROOT,story_path,operation,create=folder.exists())
        if version is None:
            # Read-only proof for deletions completed before the archive cutover.
            legacy={'operationId':command['operationId'],'target':target}
            deleter=SingleTargetDelete(SimpleNamespace(root=folder.parent),STORY_DELETE_ROOT)
            rid=recovery_id(STORY_DELETE_ROOT,operation['operationId'])
            need(deleter.verify_recovery_locked(legacy,rid))
            return {'ok':True,'operationId':operation['operationId'],'targetAbsent':True,'recoveryId':rid}
        deleter,slot=version
        result=deleter.remove_locked(operation)
        need(deleter.verify_recovery_locked(operation,result['recoveryId']))
        backup=slot/'target'
        head=backup/'overview'/'metadata.json'
        if not head.is_file():head=backup/'metadata.json'
        saved=read(store,head,sid)
        need(saved is not None and all(saved[k]==v for k,v in pin.items()))
        need(receipt(store,sid,saved['officialRequestId'],saved['revision'])[1]==publication_proof(saved))
        document_delete_record(store,slot,operation,saved,result['recoveryId'])
        return result


PROP_DOCUMENT_DELETE_ROOT='canonical-files/binari/prop-documents'

def prop_document_retirement(store,ident):
    return prop_document_path(store,'.deleted',ident+'.json')

def remove_prop_document_folder(store,command):
    try:
        need(exact(command,('operationId','target','expected')))
        target=validate_target(command['target']);ident=target['path'];pin=command['expected']
        need(target['root']==PROP_DOCUMENT_DELETE_ROOT and target['kind']=='directory' and match(ident,OFFICIAL)
             and match(command['operationId'],r'workflow\.task\.[a-f0-9]{64}') and expected_pin(pin))
    except (KeyError,ValueError,TypeError) as exc:
        raise PinnedDeleteRejected('prop document delete binding') from exc
    with store.lock():
        marker=prop_document_retirement(store,ident)
        folder=prop_document_path(store,ident)
        try:
            frozen=canonical_read(store,marker,4096)
            need(frozen is None or frozen==command)
            if folder.exists():
                need(not prop_document_path(store,'.pending',ident+'.json').exists())
                row=read_prop_document(store,ident)
                need(row is not None and all(row[k]==v for k,v in pin.items()))
                need(receipt(store,ident,row['officialRequestId'],row['revision'],is_prop=True)[1]==publication_proof(row))
                for story_id in story_ids(store):
                    current=read_story(store,story_id)
                    if current and ident in current.get('propDocumentReferences',[]):
                        raise PinnedDeleteRejected('prop document linked to published story')
            else:
                need(frozen==command)
            if frozen is None:store.write(marker,wire(command)+b'\n')
        except (FileNotFoundError,NotADirectoryError,ValueError) as exc:
            raise PinnedDeleteRejected('prop document revision no longer matches') from exc
        operation={'operationId':command['operationId'],'target':target}
        version=document_recovery(store,PROP_DOCUMENT_DELETE_ROOT,prop_document_path,operation,create=folder.exists())
        need(version is not None)
        deleter,slot=version
        result=deleter.remove_locked(operation)
        need(deleter.verify_recovery_locked(operation,result['recoveryId']))
        saved=read(store,slot/'target'/'overview'/'metadata.json',ident,is_prop=True)
        need(saved is not None and all(saved[k]==v for k,v in pin.items()))
        need(receipt(store,ident,saved['officialRequestId'],saved['revision'],is_prop=True)[1]==publication_proof(saved))
        document_delete_record(store,slot,operation,saved,result['recoveryId'])
        return result


def need(ok):
    if not ok:raise ValueError('STORY_STORAGE_INVALID')

def canonical_read(store,path,maximum):
    try:raw=store._read(path,maximum)
    except FileNotFoundError:return None
    record=json.loads(raw)
    need(raw==wire(record)+b'\n')
    return record

def read(store,path,aid,is_character=False,is_prop=False):
    record=canonical_read(store,path,LIMIT)
    if type(record)is dict and 'markdownSha256' in record:
        need(('character' in record)==is_character and ('propDocument' in record)==is_prop)
        adjacent=path.with_name(markdown_filename(record))
        need(not adjacent.is_symlink())
        content=store._read(adjacent,SCRIPT_SOURCE_LIMIT)
        record=restore_story_source(record,content)
    need(record is None or state(record) and record['storyId']==aid and ('character' in record)==is_character and ('propDocument' in record)==is_prop)
    return record

def _project_path(store,root,*segments):
    path=store.root.parent/root
    need(not path.is_symlink())
    for part in segments:
        need(part not in ('','.','..') and '/' not in part)
        path=path/part
        need(not path.is_symlink())
    return path

def story_path(store,*segments):
    return _project_path(store,'stories',*segments)

def prop_document_path(store,*segments):
    return _project_path(store,'prop-documents',*segments)

def read_prop_document(store,aid):
    return read(store,prop_document_path(store,aid,'overview','metadata.json'),aid,is_prop=True)

def story_parent_path(store,sid):
    return story_path(store,'.story-parents',sid+'.json')

def story_head_path(store,sid):
    alias=canonical_read(store,story_parent_path(store,sid),4096)
    if alias is not None:
        need(exact(alias,('parentId','kind')) and match(alias['parentId'],OFFICIAL) and
             alias['parentId']!=sid and alias['kind'] in ('chapter','dialogue'))
        path=story_path(store,alias['parentId'],alias['kind']+'s',sid,'metadata.json')
        if path.exists():return path
    overview=story_path(store,sid,'overview','metadata.json')
    if overview.exists():return overview
    return story_path(store,sid,'metadata.json')

def read_story(store,sid):
    path=story_head_path(store,sid)
    row=read(store,path,sid)
    if row is not None and path.parent.name!=sid or row is not None and path.parent.parent.name in ('chapters','dialogues'):
        need(path==story_path(store,*story_parts(sid,row.get('design'))))
    return row

def story_ids(store):
    for child in story_path(store).iterdir():
        if match(child.name,OFFICIAL):yield child.name
    index=story_path(store,'.story-parents')
    if index.is_dir():
        for child in index.iterdir():
            if child.suffix=='.json' and match(child.stem,OFFICIAL):yield child.stem

def story_payload(v):
    if 'markdown' in v:
        raw=v['markdown'].encode()
        meta={k:x for k,x in v.items() if k!='markdown'}
    else:
        raw=script_markdown(v)
        meta={k:x for k,x in v.items() if k!='script'}
    return raw, meta|{'markdownSha256':hashlib.sha256(raw).hexdigest()}

def character_path(store,*segments):
    return _project_path(store,'character-plans',*segments)

def character_head_path(store,aid):
    alias=canonical_read(store,character_path(store,'.plan-parents',aid+'.json'),4096)
    if alias is None:return character_path(store,aid,'overview','metadata.json')
    need(exact(alias,('parentId',)) and match(alias['parentId'],OFFICIAL) and alias['parentId']!=aid)
    return character_path(store,alias['parentId'],'plans',aid,'metadata.json')

def read_character(store,aid):
    path=character_head_path(store,aid)
    current=read(store,path,aid,True)
    if current is not None:
        need(current['character']['kind']==('plan' if path.parent.parent.name=='plans' else 'overview'))
        if current['character']['kind']=='plan':need(current['character']['base']['id']==path.parent.parent.parent.name)
        return current
    return read(store,store.layout_path(f'character-designs/{aid}/metadata.json'),aid,True)

CHARACTER_PLAN_DELETE_ROOT='canonical-files/binari/character-plans'

def _published_character_plan_reference(store,pid):
    # A plan is live-linked only by an explicit typed reference, not by
    # prose, historical receipts, or a previously completed request.
    def refers(record):
        return any(ref.get('kind')=='character-plan' and ref.get('id')==pid
                   for ref in record.get('references',[]))
    projects=story_path(store)
    if not projects.is_dir():return False
    for folder in projects.iterdir():
        if not match(folder.name,OFFICIAL):continue
        paths=[story_path(store,folder.name,'metadata.json'),story_path(store,folder.name,'overview','metadata.json')]
        for child_type in ('chapters','dialogues'):
            bucket=story_path(store,folder.name,child_type)
            if bucket.is_dir():
                paths.extend(story_path(store,folder.name,child_type,child.name,'metadata.json')
                             for child in bucket.iterdir() if match(child.name,OFFICIAL))
        for path in paths:
            row=canonical_read(store,path,LIMIT)
            if row and refers(row):return True
    pending=story_path(store,'.pending')
    if pending.is_dir():
        for entry in pending.iterdir():
            if not entry.name.endswith('.json') or not match(entry.stem,OFFICIAL):continue
            packet=canonical_read(store,story_path(store,'.pending',entry.name),LIMIT+1024)
            if packet and refers(packet['state']):return True
    return False

def remove_character_plan_folder(store,command):
    try:
        need(exact(command,('operationId','target','expected')))
        target=validate_target(command['target']);expected=command['expected']
        owner,group,pid=target['path'].split('/')
        need(target['root']==CHARACTER_PLAN_DELETE_ROOT and target['kind']=='directory' and group=='plans'
             and owner!=pid and match(owner,OFFICIAL) and match(pid,OFFICIAL)
             and match(command['operationId'],r'workflow\.task\.[a-f0-9]{64}') and expected_pin(expected))
    except (KeyError,ValueError,TypeError) as e:
        raise PinnedDeleteRejected('character plan delete binding') from e
    operation={'operationId':command['operationId'],'target':target}
    with store.lock():
        try:
            root=character_path(store)
            head=character_path(store,owner,'plans',pid,'metadata.json')
            need(character_head_path(store,pid)==head)
            need(not character_path(store,'.pending',pid+'.json').exists())
            version=document_recovery(store,CHARACTER_PLAN_DELETE_ROOT,character_path,operation)
            recovery=recovery_id(CHARACTER_PLAN_DELETE_ROOT,operation['operationId'])
            if version is None:
                deleter=SingleTargetDelete(SimpleNamespace(root=root),CHARACTER_PLAN_DELETE_ROOT)
                backup=character_path(store,'.storage-quarantine',recovery,'target','metadata.json')
            else:
                deleter,slot=version
                backup=slot/'target'/'metadata.json'
            source=head if head.parent.exists() else backup
            row=read(store,source,pid,True)
            need(row is not None and row['character']['kind']=='plan' and row['character']['base']['id']==owner and 'markdown' in row)
            need(all(row[k]==v for k,v in expected.items()))
            _,saved=receipt(store,pid,row['officialRequestId'],row['revision'],True)
            need(saved==publication_proof(row))
            need({child.name for child in source.parent.iterdir()}=={'metadata.json','plan.md'})
            if source==head and _published_character_plan_reference(store,pid):
                raise PinnedDeleteRejected('published story refers to character plan')
        except (FileNotFoundError,NotADirectoryError,KeyError,AttributeError,ValueError,TypeError) as e:
            raise PinnedDeleteRejected('character plan revision or scope changed') from e
        if version is None and source==head:
            deleter,slot=document_recovery(store,CHARACTER_PLAN_DELETE_ROOT,character_path,operation,create=True)
            backup=slot/'target'/'metadata.json'
        if source==backup and version is None:
            need(deleter.verify_recovery_locked(operation,recovery))
            return {'ok':True,'operationId':operation['operationId'],'targetAbsent':True,'recoveryId':recovery}
        result=deleter.remove_locked(operation)
        need(deleter.verify_recovery_locked(operation,result['recoveryId']))
        need(read(store,backup,pid,True)==row)
        document_delete_record(store,slot,operation,row,result['recoveryId'])
        return result

def publication_proof(value):
    return {'storyId':value['storyId'],'officialRequestId':value['officialRequestId'],
            'revision':value['revision'],'sha256':hashlib.sha256(wire(value)+b'\n').hexdigest()}

def receipt(store,aid,oid,revision_num,is_character=False,is_prop=False):
    scope=prop_document_path if is_prop else character_path if is_character else story_path
    path=scope(store,'.receipts',aid,oid+'.json')
    value=canonical_read(store,path,LIMIT)
    if value is None and is_character:
        value=canonical_read(store,store.layout_path(f'.character-design-receipts/{aid}/{oid}.json'),LIMIT)
    if value is None:return path,None
    need(state(value) or exact(value,('storyId','officialRequestId','revision','sha256')) and match(value['sha256'],r'[a-f0-9]{64}'))
    need(value['storyId']==aid and value['officialRequestId']==oid and value['revision']==revision_num)
    return path,publication_proof(value) if state(value) else value

def expected_pin(expect):
    return exact(expect,('revision','officialRequestId')) and revision(expect['revision']) and match(expect['officialRequestId'],OFFICIAL)

def packet_ok(packet):
    rename=type(packet)is dict and 'previousTitle' in packet
    if not exact(packet,('expected','state')+(('previousTitle',) if rename else ())) or not state(packet['state']):return False
    expect=packet['expected'];v=packet['state'];n=v['revision']
    if rename and (expect is None or 'markdown' not in v or any(k in v for k in ('character','design','propDocument')) or
                   not text(packet['previousTitle'],100) or packet['previousTitle']==v['title']):return False
    return (expect is None and n==1 or expected_pin(expect) and n==expect['revision']+1 and v['officialRequestId']!=expect['officialRequestId'])

def require_base(current,v,expected,previous_title=None):
    if expected is None:
        if current is not None:raise Conflict('story already exists')
    elif current is None or current['revision']!=expected['revision'] or current['officialRequestId']!=expected['officialRequestId'] or current['intent']!=v['intent'] or current['title']!=(v['title'] if previous_title is None else previous_title):
        raise Conflict('story revision changed')

def finish_pending(store,path,pending,packet,aid,is_character=False,is_prop=False):
    """Recover only a previously authorized, durable write; never accept stale CAS."""
    v=packet['state']
    need(packet_ok(packet) and v['storyId']==aid)
    raw,metadata=story_payload(v)
    current=canonical_read(store,path,LIMIT)
    if current!=metadata:
        require_base(current,v,packet['expected'],packet.get('previousTitle'))
        source_path=path.with_name(markdown_filename(v))
        need(not source_path.is_symlink())
        try:previous=store._read(source_path,SCRIPT_SOURCE_LIMIT)
        except FileNotFoundError:previous=None
        if previous!=raw:store.write(source_path,raw)
        store.write(path,wire(metadata)+b'\n')
    need(read(store,path,aid,is_character,is_prop)==v)
    stored_path,stored=receipt(store,aid,v['officialRequestId'],v['revision'],is_character,is_prop)
    proof=publication_proof(v)
    need(stored is None or stored==proof)
    if stored is None:store.write(stored_path,wire(proof)+b'\n')
    pending.unlink()
    fd=os.open(pending.parent,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
    return v

def require_design_bases(store,design,refs):
    def source(pin):
        is_character=pin.get('kind','').startswith('character-')
        row=read_character(store,pin['id']) if is_character else read_story(store,pin['id'])
        if row is None or (not (character_link(pin) or story_link(pin)) and (row['revision']!=pin['revision'] or row['officialRequestId']!=pin['officialRequestId'])):
            raise Conflict('story source revision changed or character link unavailable')
        _,saved=receipt(store,row['storyId'],row['officialRequestId'],row['revision'],is_character)
        need(saved==publication_proof(row))
        return row
    for pin in refs:
        row=source(pin)
        need(('character-'+row['character']['kind'] if 'character' in row else row.get('design',{}).get('kind','story'))==pin['kind'])
    if design is None:return
    parent=source(design['story'])
    need('design' not in parent)
    if design['chapter']:
        chapter=source(design['chapter']).get('design',{})
        need(chapter.get('kind')=='chapter' and chapter['story']['id']==parent['storyId'])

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

def story_bundle(store,packet):
    need(exact(packet,('storyId','officialRequestId','revision','bundle')) and packet['bundle'] is True and
         match(packet['storyId'],OFFICIAL) and match(packet['officialRequestId'],OFFICIAL) and revision(packet['revision']))
    sid=packet['storyId']
    with store.lock():
        main=read_story(store,sid)
        if not main or 'design' in main or not all(main[key]==packet[key] for key in ('revision','officialRequestId')):
            raise Conflict('reference story changed or unavailable')
        _,proof=receipt(store,sid,main['officialRequestId'],main['revision'])
        need(proof==publication_proof(main))
        # One hop only. Enumerate actual published child heads without opening
        # linked Stories, unpublished work, or direction image files.
        result={'main':main,'chapters':[],'dialogues':[]}
        for kind,group in (('chapter','chapters'),('dialogue','dialogues')):
            parent=story_path(store,sid,group)
            if not parent.is_dir():continue
            for folder in sorted(parent.iterdir()):
                if not match(folder.name,OFFICIAL):continue
                child=read(store,story_path(store,sid,group,folder.name,'metadata.json'),folder.name)
                if child is None:continue
                design=child.get('design',{})
                need(design.get('kind')==kind and design.get('story',{}).get('id')==sid)
                _,proof=receipt(store,folder.name,child['officialRequestId'],child['revision'])
                need(proof==publication_proof(child))
                result[group].append(child)
                if len(wire(result))>450*1024:raise Conflict('STORY_CONTINUITY_TOO_LARGE')
        return result

def dialogue_characters(store,packet):
    """Read only the exact Story's linked Character documents in one snapshot."""
    need(exact(packet,('storyId','officialRequestId','revision','dialogueCharacters')) and
         packet['dialogueCharacters'] is True and match(packet['storyId'],OFFICIAL) and
         match(packet['officialRequestId'],OFFICIAL) and revision(packet['revision']))
    def published(row):
        if row is None:return None
        _,proof=receipt(store,row['storyId'],row['officialRequestId'],row['revision'],True)
        need(proof==publication_proof(row))
        return row
    def document(row):
        return {'title':row['title'],'markdown':row['markdown'] if 'markdown' in row else legacy_character_markdown(row)}
    with store.lock():
        sid=packet['storyId']
        main=read_story(store,sid)
        if not main or 'design' in main or not all(main[key]==packet[key] for key in ('revision','officialRequestId')):
            raise Conflict('reference story changed or unavailable')
        _,proof=receipt(store,sid,main['officialRequestId'],main['revision'])
        need(proof==publication_proof(main))
        parents={}
        for link in main.get('references',[]):
            kind=link['kind']
            if kind not in ('character-overview','character-plan'):continue
            row=published(read_character(store,link['id']))
            if row is None:continue  # A removed optional reference must not block writing.
            need(kind=='character-'+row['character']['kind'])
            parent=row if kind=='character-overview' else published(read_character(store,row['character']['base']['id']))
            if parent is None:continue
            need(parent['character']['kind']=='overview')
            parents.setdefault(parent['storyId'],parent)
        result=[]
        for cid,parent in parents.items():
            item={'overview':document(parent),'plans':[]}
            result.append(item)
            folder=character_path(store,cid,'plans')
            if folder.is_dir():
                for child in sorted(folder.iterdir()):
                    if not match(child.name,OFFICIAL):continue
                    row=published(read(store,character_path(store,cid,'plans',child.name,'metadata.json'),child.name,True))
                    if row is None:continue
                    need(row['character']['kind']=='plan' and row['character']['base']['id']==cid)
                    item['plans'].append(document(row))
                    if len(wire(result))>400*1024:raise Conflict('STORY_CONTINUITY_TOO_LARGE')
            if len(wire(result))>400*1024:raise Conflict('STORY_CONTINUITY_TOO_LARGE')
        return {'characters':result}

def call(store,operation,packet):
    if operation=='result':
        if type(packet)is dict and 'bundle' in packet:return story_bundle(store,packet)
        if type(packet)is dict and 'dialogueCharacters' in packet:return dialogue_characters(store,packet)
        head=type(packet)is dict and packet.get('current') is True
        is_character=type(packet)is dict and packet.get('character') is True
        is_prop=type(packet)is dict and packet.get('propDocument') is True
        need(not (is_character and is_prop) and exact(packet,('storyId','officialRequestId','revision')+(('current',) if head else ())+(('character',) if is_character else ('propDocument',) if is_prop else ())) and match(packet['storyId'],OFFICIAL) and
             match(packet['officialRequestId'],OFFICIAL) and revision(packet['revision']))
        aid,oid,n=packet['storyId'],packet['officialRequestId'],packet['revision']
        with store.lock():
            current=read_prop_document(store,aid) if is_prop else read_character(store,aid) if is_character else read_story(store,aid)
            _,saved=receipt(store,aid,oid,n,is_character,is_prop)
            if current is None or saved is None or current['revision']<n:
                raise FileNotFoundError('story not published')
            if current['revision']==n:
                need(saved==publication_proof(current))
                return current
            if head:raise FileNotFoundError('story is not the current revision')
            return saved
    need(operation=='publish' and packet_ok(packet))
    expect=packet['expected'];v=packet['state'];aid,oid,n=v['storyId'],v['officialRequestId'],v['revision']
    is_character='character' in v
    is_prop='propDocument' in v
    with store.lock():
        if not is_character and not is_prop and retirement(store,aid).exists():raise Conflict('story retired')
        if is_prop and prop_document_retirement(store,aid).exists():raise Conflict('prop document retired')
        parent=v['character']['base']['id'] if is_character and v['character']['kind']=='plan' else None
        path=prop_document_path(store,aid,'overview','metadata.json') if is_prop else (character_path(store,parent,'plans',aid,'metadata.json') if parent else character_path(store,aid,'overview','metadata.json')) if is_character else story_path(store,*story_parts(aid,v.get('design')))
        scope=prop_document_path if is_prop else character_path if is_character else story_path
        pending=scope(store,'.pending',aid+'.json')
        journal=canonical_read(store,pending,LIMIT+1024)
        if journal is not None:
            need(packet_ok(journal))
            finish_pending(store,path,pending,journal,aid,is_character,is_prop)
        current=read_prop_document(store,aid) if is_prop else read_character(store,aid) if is_character else read_story(store,aid)
        if not is_character and not is_prop and current is not None and not path.exists():raise Conflict('story storage migration required')
        _,saved=receipt(store,aid,oid,n,is_character,is_prop)
        if saved is not None:
            # There is only one full Story file. Replays for a superseded
            # request can use their read-only proof, but cannot republish.
            if current is None or current['revision']!=n or publication_proof(current)!=saved:
                raise Conflict('story revision changed')
            same=all(current.get(k)==v[k] for k in v if k not in ('script','markdown') or n!=1)
            if set(current)!=set(v) or not same:raise Conflict('story retry changed input')
            return current
        require_base(current,v,expect,packet.get('previousTitle'))
        prior_refs=current.get('references',[]) if current else []
        require_design_bases(store,v.get('design'),[r for r in v.get('references',[]) if r not in prior_refs])
        new_docs=set(v.get('propDocumentReferences',[]))-set((current or {}).get('propDocumentReferences',[]))
        for doc_id in sorted(new_docs):
            doc=read_prop_document(store,doc_id)
            if doc is None:raise Conflict('story prop document not published')
            _,proof=receipt(store,doc_id,doc['officialRequestId'],doc['revision'],is_prop=True)
            if proof!=publication_proof(doc):raise Conflict('story prop document not published')
        new_props=set(v.get('propReferences',[]))-set((current or {}).get('propReferences',[]))
        if is_prop:
            new_props=set(v['propDocument']['imagePropIds'])-set((current or {}).get('propDocument',{}).get('imagePropIds',[]))
        if new_props:
            from prop_package_store import PropPackageStore
            try:
                props=PropPackageStore(_project_path(store,'props'))
                if any(props.head(prop) is None for prop in sorted(new_props)):
                    raise FileNotFoundError('prop head unavailable')
            except FileNotFoundError as exc:
                raise Conflict('story prop not published') from exc
        new_backgrounds=set(v.get('backgroundReferences',[]))-set((current or {}).get('backgroundReferences',[]))
        if new_backgrounds:
            from background_layer_store import BASE,CATALOG,CATALOG_SCHEMA,load
            catalog=load(store,CATALOG)
            if not catalog or catalog.get('schemaVersion')!=CATALOG_SCHEMA:
                raise Conflict('story background catalog unavailable')
            for bid in sorted(new_backgrounds):
                entry=catalog.get('entries',{}).get(bid)
                if bid not in catalog.get('itemIds',[]) or not entry:
                    raise Conflict('story background not published')
                try:raw=store._read(store.layout_path(f'{BASE}/{bid}/source.json'),64*1024)
                except FileNotFoundError as exc:raise Conflict('story background not published') from exc
                background=json.loads(raw)
                if hashlib.sha256(raw).hexdigest()!=entry.get('sha256') or background.get('id')!=bid:
                    raise Conflict('story background publication does not match')
                if background.get('depthGroup') or background.get('reference'):
                    raise Conflict('story background references must select a main background')
        if is_character:
            need(current is None or current['character']['kind']==v['character']['kind'])
            if v['character']['kind']=='plan':
                if current is not None:
                    # Regeneration is guarded by the plan pin; its historic overview need not still be current.
                    need(current['character']==v['character'])
                else:require_design_bases(store,None,[{**v['character']['base'],'kind':'character-overview'}])
                head=character_path(store,parent,'overview','metadata.json')
                if not head.exists():
                    # Promote the verified, byte-identical preexisting overview.
                    previous=read_character(store,parent)
                    need('markdown' not in previous) # Only the truly legacy flat JSON can be promoted here.
                    store.write(head,wire(previous)+b'\n')
                alias=character_path(store,'.plan-parents',aid+'.json')
                prior=canonical_read(store,alias,4096)
                need(prior is None or prior=={'parentId':parent})
                if prior is None:store.write(alias,wire({'parentId':parent})+b'\n')
        if 'bindings' in v:
            need(current is None or 'markdown' not in current)
            require_cinematic_bindings(store,v['bindings'])
            from workflow_audio_store import require_published_tts
            for pin in v['bindings']['tts']:
                require_published_tts(store.root.parent/'tts',pin['voiceId'],pin['sha256'])
        if v.get('design'):
            alias=story_parent_path(store,aid)
            binding={'parentId':v['design']['story']['id'],'kind':v['design']['kind']}
            prior=canonical_read(store,alias,4096)
            need(prior is None or prior==binding)
            if prior is None:store.write(alias,wire(binding)+b'\n')
        store.write(pending,wire(packet)+b'\n')
        return finish_pending(store,path,pending,packet,aid,is_character,is_prop)
