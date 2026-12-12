"""Explicit offline consolidation of verified story/character recovery folders."""
import argparse
import json
import os
from pathlib import Path
from types import SimpleNamespace

from media_store import CinematicProjectStore
from single_target_delete import SingleTargetDelete, validate_target
from story_contract import LIMIT, OFFICIAL, SCRIPT_SOURCE_LIMIT, markdown_filename, match
from story_store import (
    CHARACTER_PLAN_DELETE_ROOT, STORY_DELETE_ROOT, character_path,
    document_migration_snapshot, document_recovery, need, read, recovery_id,
    story_path,
)


def _plans_for_legacy_delete(store, root, archive_root):
    base=archive_root(store)
    legacy=archive_root(store,'.storage-quarantine')
    if not legacy.exists():return []
    need(legacy.is_dir())
    commands=[]
    for old in sorted(legacy.iterdir()):
        need(not old.is_symlink() and old.is_dir() and match(old.name,r'[a-f0-9]{64}'))
        need({p.name for p in old.iterdir()}=={'operation.json','target'})
        record=json.loads(store._read(old/'operation.json',4096))
        operation={'operationId':record['operationId'],'target':validate_target(record['target'])}
        segments=operation['target']['path'].split('/')
        need(operation['target']['root']==root and operation['target']['kind']=='directory' and
             (len(segments)==1 and match(segments[0],OFFICIAL) if root==STORY_DELETE_ROOT else
              len(segments)==3 and segments[1]=='plans' and match(segments[0],OFFICIAL) and match(segments[2],OFFICIAL)) and
             recovery_id(root,operation['operationId'])==old.name)
        legacy_deleter=SingleTargetDelete(SimpleNamespace(root=base),root)
        need(legacy_deleter.verify_recovery_locked(operation,old.name))
        version=document_recovery(store,root,archive_root,operation)
        if version is not None:
            _,slot=version
            need(not list(slot.iterdir()))
        commands.append((root,archive_root,operation,old))
    return commands


def _plans_for_legacy_layout(store):
    base=story_path(store,'.previous-layout')
    if not base.is_dir():return []
    docs=[]
    for slot in sorted(base.iterdir()):
        need(slot.is_dir() and not slot.is_symlink() and match(slot.name,OFFICIAL))
        meta=slot/'metadata.json'
        row=read(store,meta,slot.name)
        need(row is not None)
        files={'metadata.json':store._read(meta,LIMIT)}
        md=slot/markdown_filename(row)
        if md.is_file():files[md.name]=store._read(md,SCRIPT_SOURCE_LIMIT)
        need({x.name for x in slot.iterdir()}==set(files))
        docs.append((slot,files))
    return docs


def migrate(store,*,apply=False):
    with store.lock():
        deletes=[]
        for root,archive in ((STORY_DELETE_ROOT,story_path),(CHARACTER_PLAN_DELETE_ROOT,character_path)):
            pending=archive(store,'.pending')
            need(not pending.is_dir() or not any(pending.iterdir()))
            deletes.extend(_plans_for_legacy_delete(store,root,archive))
        layouts=_plans_for_legacy_layout(store)
        if apply:
            for root,archive,operation,old in deletes:
                deleter,slot=document_recovery(store,root,archive,operation,create=True)
                need(not list(slot.iterdir()) and old.stat().st_dev==slot.stat().st_dev)
                os.replace(old,slot)
                for path in (old.parent,slot.parent):
                    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
                    try:os.fsync(fd)
                    finally:os.close(fd)
                need(deleter.verify_recovery_locked(operation,old.name))
            for old,files in layouts:
                document_migration_snapshot(store,story_path,'legacy-story-nested-layout',old.name,files)
                # Metadata is removed first: a partial cleanup is never
                # mistaken for a complete backup. The verified version is durable.
                for name in files:(old/name).unlink()
                old.rmdir()
        return {'deleteArchives':len(deletes),'layoutSnapshots':len(layouts),'applied':apply}


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--cinematics',type=Path,required=True)
    cli.add_argument('--apply',action='store_true')
    opts=cli.parse_args()
    print(json.dumps(migrate(CinematicProjectStore(opts.cinematics),apply=opts.apply),sort_keys=True))
