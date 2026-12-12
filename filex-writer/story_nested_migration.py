"""Rehome published story artifacts without changing their IDs or receipt proofs."""
import argparse
import json
from pathlib import Path
from media_store import CinematicProjectStore,source_entry,source_image,CINEMATIC_MAX
from story_contract import LIMIT, OFFICIAL, markdown_filename, match, story_parts, wire
from story_store import (canonical_read,need,publication_proof,read,read_story,receipt,
                         retirement,story_parent_path,story_path,story_payload,document_migration_snapshot)

def migrate(store,*,apply=False):
    with store.lock():
        root=story_path(store)
        if not root.is_dir():return {'documents':0,'directions':0}
        pending=story_path(store,'.pending')
        need(not pending.is_dir() or not any(pending.iterdir()))
        docs=[];directions=[]
        for folder in sorted(root.iterdir()):
            sid=folder.name
            if not match(sid,OFFICIAL) or retirement(store,sid).exists():continue
            old=story_path(store,sid,'metadata.json')
            if not old.is_file():continue
            record=read(store,old,sid)
            _,proof=receipt(store,sid,record['officialRequestId'],record['revision'])
            need(proof==publication_proof(record))
            design=record.get('design'); path=story_path(store,*story_parts(sid,design))
            raw,meta=story_payload(record)
            existing=read(store,path,sid)
            need(existing is None or existing==record)
            if design:
                owner=read_story(store,design['story']['id'])
                need(owner is not None and not owner.get('design'))
                alias=story_parent_path(store,sid)
                pin={'parentId':design['story']['id'],'kind':design['kind']}
                saved=canonical_read(store,alias,4096)
                need(saved is None or saved==pin)
            else:alias=pin=None
            docs.append((old,path,raw,meta,alias,pin,record))
        flat=story_path(store,'directions')
        if flat.is_dir():
            for folder in sorted(flat.iterdir()):
                if not match(folder.name,OFFICIAL):continue
                old=story_path(store,'directions',folder.name,'metadata.json')
                manifest=source_entry(json.loads(store._read(old,8192)))
                need(manifest['officialRequestId']==folder.name and 'storyDirection' in manifest)
                need(read_story(store,manifest['storyOwnerId']) is not None)
                path=store._direction_path(manifest,'metadata.json')
                image=store._read(old.with_name('source.png'),CINEMATIC_MAX)
                source_image(image,manifest)
                need(store._result_source(folder.name)==manifest)
                if path.exists():need(store._read(path,8192)==wire(manifest))
                if path.with_name('source.png').exists():need(store._read(path.with_name('source.png'),CINEMATIC_MAX)==image)
                directions.append((old,path,image,manifest))
        if apply:
            for old,path,raw,meta,alias,pin,record in docs:
                was_markdown='markdownSha256' in json.loads(store._read(old,LIMIT))
                source=path.with_name(markdown_filename(record))
                if source.exists():need(store._read(source,80*1024)==raw)
                else:store.write(source,raw)
                if not path.exists():store.write(path,wire(meta)+b'\n')
                if alias is not None and not alias.exists():store.write(alias,wire(pin)+b'\n')
                need(read_story(store,record['storyId'])==record)
                # Keep the previous head in backup, outside the live catalog.
                snapshot={'metadata.json':store._read(old,LIMIT)}
                if was_markdown:
                    legacy=old.with_name(markdown_filename(record))
                    snapshot[legacy.name]=store._read(legacy,80*1024)
                document_migration_snapshot(store,story_path,'story-nested-layout',old.parent.relative_to(root).as_posix(),snapshot)
                old.unlink()
                if was_markdown:legacy.unlink()
                if not any(old.parent.iterdir()):old.parent.rmdir()
            for old,path,image,manifest in directions:
                png=path.with_name('source.png')
                if not png.exists():store.write(png,image)
                if not path.exists():store.write(path,wire(manifest))
                need(store._result_source(manifest['officialRequestId'])==manifest)
                document_migration_snapshot(store,story_path,'story-nested-layout',old.parent.relative_to(root).as_posix(),
                                            {'metadata.json':store._read(old,8192),'source.png':image})
                old.unlink();old.with_name('source.png').unlink()
                if not any(old.parent.iterdir()):old.parent.rmdir()
        return {'documents':len(docs),'directions':len(directions)}

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--cinematics',type=Path,required=True)
    cli.add_argument('--apply',action='store_true')
    args=cli.parse_args()
    print(json.dumps(migrate(CinematicProjectStore(args.cinematics),apply=args.apply),sort_keys=True))
