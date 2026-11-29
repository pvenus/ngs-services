"""Folder discovery catalog for immutable numeric map and assembly revisions.

The existing cinematic lock is the writer serialization boundary. A private
per-group journal keeps mounted-tree readers out during a content/catalog
publication; recovery reconciles only the touched item's durable head.
"""
import json
import re
from contextlib import contextmanager
from hashlib import sha256

from media_store import seq_sync_dir

GROUPS={'maps':'map','assemblies':'assembly'}
OID=re.compile(r'request\.official\.[a-f0-9]{64}\Z')
SHA=re.compile(r'[a-f0-9]{64}\Z')
LIMIT=1024*1024
MAX_REV=2**53-1
MAP_REVISION_FILE=re.compile(r'([1-9][0-9]{0,15})(?:\.(?:start|portals|collisions|decorations))?\.json')
ASSEMBLY_REVISION_FILE=re.compile(r'([1-9][0-9]{0,15})\.json')
LATEST_POLICY=b'active-original-only.v1\n'


def encode(value):
    return (json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False)+'\n').encode()


def need(condition):
    if not condition:raise ValueError('cinematic item folder catalog invalid')


def matches(pattern,value):
    return isinstance(value,str) and pattern.fullmatch(value) is not None


def index_path(store,group):
    need(group in GROUPS)
    return store.layout_path(group+'/meta/content.json')


def journal_path(store,group):
    need(group in GROUPS)
    return store.layout_path(group+'/.catalog-txn.json')


def make(group,entries):
    return {'schemaVersion':f'ngs.{GROUPS[group]}-folder-catalog.v1','itemIds':sorted(entries),'entries':entries}


def get_catalog(store,group):
    try:raw=store._read(index_path(store,group),LIMIT)
    except FileNotFoundError:return None
    value=json.loads(raw)
    need(type(value)is dict and type(value.get('entries'))is dict and value==make(group,value['entries']) and raw==encode(value))
    for oid,row in value['entries'].items():
        need(matches(OID,oid) and type(row)is dict and set(row)=={'revision','sha256'} and
             type(row['revision'])is int and 1<=row['revision']<=MAX_REV and matches(SHA,row['sha256']))
    return value


def current_entry(store,group,oid):
    need(matches(OID,oid))
    if group=='maps':
        from map_store import map_base,deletion_marker,read_revision,REVISION,MAP_SCHEMA
        item=map_base(store,oid)
        if deletion_marker(store,oid).exists() or not item.exists():return None
        revisions=[int(p.stem) for p in item.iterdir() if REVISION.fullmatch(p.name)]
        if not revisions:return None
        revision=max(revisions)
        state=read_revision(store,item,revision)
        need(state.get('projectId')=='binari' and state.get('schemaVersion')==MAP_SCHEMA and matches(OID,state.get('officialRequestId')))
    else:
        from assembly_store import base,retirement,head,revision as read_revision
        item=base(store,oid)
        if retirement(store,oid).exists():return None
        pin=head(store,item)
        if pin is None:return None
        revision=pin['revision']
        need(read_revision(store,item,revision)['officialRequestId']==pin['officialRequestId'])
    raw=store._read(store.layout_path(f'{group}/{oid}/{revision}.json'),65536)
    return {'revision':revision,'sha256':sha256(raw).hexdigest()}


def latest_only(store,group):
    path=store.layout_path(group+'/.active-original-only')
    try:raw=store._read(path,128)
    except FileNotFoundError:return False
    need(raw==LATEST_POLICY)
    return True


def older_files(store,group,oid,revision):
    folder=store.layout_path(group+'/'+oid)
    matcher=MAP_REVISION_FILE if group=='maps' else ASSEMBLY_REVISION_FILE
    out=[]
    for leaf in sorted(folder.iterdir()):
        match=matcher.fullmatch(leaf.name)
        if match is None or int(match[1])==revision:continue
        need(leaf.is_file() and not leaf.is_symlink() and leaf.stat().st_nlink==1)
        out.append(leaf)
    return out


def trim_item(store,group,oid,revision):
    paths=older_files(store,group,oid,revision)
    for leaf in paths:leaf.unlink()
    if paths:seq_sync_dir(paths[0].parent)
    return len(paths)


def preflight_latest(store,group):
    catalog=get_catalog(store,group);need(catalog is not None)
    for oid,record in catalog['entries'].items():
        need(current_entry(store,group,oid)==record)
    from assembly_store import base,revision
    from assembly_contract import playable,affected_conditions_exist
    from map_store import map_base,read_revision
    assemblies=get_catalog(store,'assemblies');maps=get_catalog(store,'maps')
    need(assemblies is not None and maps is not None)
    unresolved=[];incompatible=[]
    for aid,record in assemblies['entries'].items():
        need(current_entry(store,'assemblies',aid)==record)
        assembly=revision(store,base(store,aid),record['revision'])
        mid=assembly['map']['mapId'];active_map=maps['entries'].get(mid)
        if active_map is None:
            unresolved.append(aid)  # explicit current-only missing state; never search older records
            continue
        need(current_entry(store,'maps',mid)==active_map)
        m=read_revision(store,map_base(store,mid),active_map['revision'])
        if not (playable(m['graph'],assembly['puzzles']) and affected_conditions_exist([],assembly['puzzles'],m['graph'])):
            incompatible.append(aid)
    return {'items':len(catalog['itemIds']),
            'oldFiles':sum(len(older_files(store,group,oid,r['revision'])) for oid,r in catalog['entries'].items()),
            'missingCurrentMap':unresolved,'incompatibleCurrentMap':incompatible}


def activate_latest_only(store,group,*,dry_run=True):
    """Run offline with writes and still-pending formal receipts drained first."""
    with store.lock():
        check=preflight_latest(store,group)
        if dry_run:return check
        need(not check['incompatibleCurrentMap'])
        path=journal_path(store,group)
        need(not path.exists())
        store.write(path,encode({'activateLatestOnly':True}))
        recover(store,group)
        return check


def recover(store,group):
    path=journal_path(store,group)
    try:raw=store._read(path,1024)
    except FileNotFoundError:return
    tx=json.loads(raw)
    need(type(tx)is dict and raw==encode(tx))
    catalog=get_catalog(store,group);need(catalog is not None)
    entries=catalog['entries']
    if tx=={'activateLatestOnly':True}:
        store.write(store.layout_path(group+'/.active-original-only'),LATEST_POLICY)
        for oid,record in entries.items():
            need(current_entry(store,group,oid)==record)
            trim_item(store,group,oid,record['revision'])
        path.unlink();seq_sync_dir(path.parent)
        return
    need(set(tx)=={'id'} and matches(OID,tx['id']))
    oid=tx['id']
    active=current_entry(store,group,oid)
    if active is None:
        # If deletion was interrupted after its permanent fence but before the
        # physical move, keep the checkpoint pending until the delete is replayed.
        # Otherwise a scope could re-export that retired folder.
        item=store.layout_path(group+'/'+oid)
        if item.exists() and oid in entries:return
        entries.pop(oid,None)
    else:entries[oid]=active
    next_catalog=make(group,entries)
    store.write(index_path(store,group),encode(next_catalog))
    if active is not None and latest_only(store,group):trim_item(store,group,oid,active['revision'])
    path.unlink()
    seq_sync_dir(path.parent)


@contextmanager
def updating(store,group,oid):
    """Caller holds the existing cinematic lock; no-op before explicit cutover."""
    if get_catalog(store,group) is None:
        yield
        return
    path=journal_path(store,group)
    if path.exists():
        check=store._read(path,1024)
        need(check==encode({'id':oid}))
    else:store.write(path,encode({'id':oid}))
    try:yield
    finally:recover(store,group)


def migrate(store,group,*,dry_run=False):
    """Operator-only marker bootstrap; does not move/rewrite existing item bytes."""
    need(group in GROUPS)
    with store.lock():
        catalog=get_catalog(store,group)
        if catalog is not None:return {'alreadyActive':True,'items':len(catalog['itemIds'])}
        root=store.layout_path(group)
        entries={}
        if root.exists():
            for item in sorted(root.iterdir()):
                if not matches(OID,item.name):continue
                need(item.is_dir() and not item.is_symlink())
                entry=current_entry(store,group,item.name)
                if entry is not None:entries[item.name]=entry
                else:
                    # A physical official ID without a public committed head
                    # must not silently become part of the replica catalog.
                    need(not any(item.iterdir()))
        if not dry_run:store.write(index_path(store,group),encode(make(group,entries)))
        return {'items':len(entries)}
