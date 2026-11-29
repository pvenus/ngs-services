"""Owner-invoked, resumable consolidation of the concept deletion/conversion archives."""
from argparse import ArgumentParser
from datetime import datetime,timezone
from pathlib import Path
import json
import os
import re

from concept_markdown import encoded,sha
from concept_store import ConceptStore
from server import Conflict
from single_target_delete import identity

LEGACY=('.markdown-removed','.storage-quarantine')
HASH=re.compile('[0-9a-f]{64}')

def safe_legacy_path(relative,cid):
    base='sections/'+cid+'/'
    if not relative.startswith(base):raise Conflict('legacy concept backup escaped category')
    rel=relative[len(base):]
    if not all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',p) for p in rel.split('/')):
        raise Conflict('legacy concept backup path invalid')
    return rel

def load_records(store):
    records={}
    for path in sorted((store.root/'.requests').glob('*.json')):
        x=json.loads(path.read_bytes());rid=x.get('requestId')
        if isinstance(rid,str) and re.fullmatch(r'workflow\.task\.[a-f0-9]{64}',rid):
            records[sha(rid.encode())]=x
    return records

def collect(store):
    old=store.lifecycle_internal(LEGACY[0])
    quarantine=store.lifecycle_internal(LEGACY[1])
    receipts=load_records(store)
    archives=set(p.name for p in quarantine.iterdir()) if quarantine.exists() else set()
    selected=[]
    if not old.exists():
        if archives:raise Conflict('legacy quarantine is not mapped')
        return selected
    for slot in sorted(old.iterdir()):
        if slot.is_symlink() or not HASH.fullmatch(slot.name) or not slot.is_dir() or set(p.name for p in slot.iterdir())!={'record.json'}:
            raise Conflict('unknown legacy concept backup entry')
        record_path=store.lifecycle_internal(LEGACY[0]+'/'+slot.name+'/record.json')
        raw=record_path.read_bytes();record=json.loads(raw)
        receipt=receipts.get(slot.name);cid=record['categoryId']
        store.md_path(cid)
        if not receipt or receipt.get('backupHash')!=sha(raw) or raw!=encoded(record) or receipt.get('categoryId')!=cid:
            raise Conflict('legacy concept receipt mismatch')
        recovery=receipt.get('storageDelete',{}).get('recoveryId')
        if recovery:
            if recovery not in archives:raise Conflict('unpaired legacy concept quarantine')
            archives.remove(recovery)
            store.delete_archive().verify_recovery_locked(store.scope_delete_command(receipt['requestId'],cid),recovery)
            q=store.lifecycle_internal(LEGACY[1]+'/'+recovery)
            if set(p.name for p in q.iterdir())!={'target','operation.json'}:raise Conflict('unknown quarantine member')
            entries=store.version_tree(q/'target')
            operation=json.loads((q/'operation.json').read_bytes())
            payload=(q/'target',operation)
        else:
            files=record.get('physical')
            if not isinstance(files,dict) or not files:raise Conflict('legacy content cannot be reconstructed')
            payload={safe_legacy_path(k,cid):v.encode('utf-8') for k,v in files.items()}
            entries={k:sha(v) for k,v in payload.items()}
            for name in payload:
                parent=Path(name).parent
                while str(parent)!='.':
                    entries[parent.as_posix()]=None;parent=parent.parent
        selected.append((record_path.stat().st_mtime_ns//1_000_000,slot.name,receipt,record,entries,payload))
    if archives:raise Conflict('unmapped legacy concept quarantine entries')
    return sorted(selected)

def date_key(ms):
    return datetime.fromtimestamp(ms//1000,timezone.utc).strftime('%Y%m%dT%H%M%S')+f'.{ms%1000:03d}Z'

def consolidate(store,*,apply=False,retire=False):
    # A normal writer lock also finishes prepared mutations before copying history.
    with store.lock():
        selected=collect(store)
        if not apply:
            return {'total':len(selected),'deleted':sum(x[3]['operation']=='remove' for x in selected),
                    'converted':sum(x[3]['operation']=='migrate' for x in selected)}
        versions=store.lifecycle_internal('.versions');versions.mkdir(mode=0o700,exist_ok=True)
        if versions.stat().st_mode&0o777!=0o700 or versions.stat().st_uid!=os.getuid():raise Conflict('unsafe version root')
        index=store.lifecycle_internal('.versions/legacy-map.json')
        mapping=json.loads(index.read_bytes()) if index.is_file() else {}
        for ms,key,receipt,record,entries,payload in selected:
            rid=receipt['requestId']
            if key not in mapping:
                # The stored millisecond is used as-is unless an existing slot collides.
                stamp=date_key(ms)
                while store.version_slot(stamp).exists():
                    ms+=1;stamp=date_key(ms)
                slot=store.version_slot(stamp);slot.mkdir(mode=0o700)
                target=slot/'target'
                if isinstance(payload,tuple):
                    old,operation=payload
                    store.version_tree(old,target)
                    store.write(slot/'operation.json',encoded({**operation,'identity':identity(target.stat())}))
                else:
                    target.mkdir(mode=0o700)
                    for name,data in payload.items():store.write(target/name,data)
                raw=encoded({'schemaVersion':'ngs.concept-folder-version.v1','version':stamp,
                     'requestId':rid,'categoryId':record['categoryId'],'operation':record['operation'],
                     'title':record['title'],'placement':record['placement'],'legacyRecord':record,'entries':entries})
                store.write(slot/'record.json',raw)
                mapping[key]={'version':stamp,'recordHash':sha(raw)}
                store.write(index,encoded(mapping))
            stamp,verified=store.historical_version(rid,receipt)
            if verified!=record:raise Conflict('legacy version copy mismatch')
            if 'storageDelete' in receipt:
                store.delete_archive(stamp).verify_recovery_locked(store.scope_delete_command(rid,record['categoryId']),
                                                                 receipt['storageDelete']['recoveryId'])
        if retire and selected:
            rollback=store.lifecycle_internal('.versions/.legacy-source')
            rollback.mkdir(mode=0o700,exist_ok=False)
            moved=[]
            try:
                for name in LEGACY:
                    src=store.lifecycle_internal(name)
                    if src.exists():
                        dst=rollback/name
                        os.rename(src,dst)
                        moved.append((src,dst))
                for parent in (rollback,versions,store.root):
                    fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                    try:os.fsync(fd)
                    finally:os.close(fd)
            except OSError:
                for src,dst in reversed(moved):os.rename(dst,src)
                rollback.rmdir()
                raise
        return {'verified':len(selected),'legacyRootsRetired':bool(retire and selected)}

if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--apply',action='store_true',help='copy and verify; does not remove legacy originals')
    parser.add_argument('--retire',action='store_true',help='archive old roots into a hidden rollback inside unified history after verification')
    args=parser.parse_args()
    if args.retire and not args.apply:parser.error('--retire requires --apply')
    root=args.root
    if not root.is_absolute() or root.resolve(strict=True)!=root or root.name!='concept' or not root.is_dir():
        parser.error('canonical concept root required')
    print(json.dumps(consolidate(ConceptStore(root),apply=args.apply,retire=args.retire)))
