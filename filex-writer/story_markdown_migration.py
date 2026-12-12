"""Move an explicitly selected non-playable Story head to its Markdown file.

Dry-run by default. IDs/revisions and the original rendered document are preserved;
the Filex receipt gets the new proof, and the migration marker retains both hashes.
"""
import argparse
import hashlib
import json
from pathlib import Path

from media_store import CinematicProjectStore
from story_contract import LIMIT, MARKDOWN_LIMIT, OFFICIAL, empty_bindings, exact, legacy_main_markdown, markdown, match, state, wire
from story_store import canonical_read, need, publication_proof, read, receipt, retirement, story_path, story_head_path, document_migration_snapshot
from assembly_store import base, head as assembly_head, retirement as assembly_retirement, revision as assembly_revision


def _no_playable_links(store, sid):
    root=store.layout_path('assemblies')
    if not root.is_dir():return
    for child in root.iterdir():
        if not match(child.name,OFFICIAL) or assembly_retirement(store,child.name).exists():continue
        location=base(store,child.name)
        pin=assembly_head(store,location)
        if pin:
            need((assembly_revision(store,location,pin['revision']).get('storyFlow') or {}).get('storyId')!=sid)


def migrate(store, sid, *, apply=False):
    need(match(sid,OFFICIAL))
    with store.lock():
        need(not retirement(store,sid).exists() and not story_path(store,'.pending',sid+'.json').exists())
        path=story_head_path(store,sid);source_path=path.with_name('story.md')
        marker_path=story_path(store,'.markdown-migrations',sid+'.json')
        marker=canonical_read(store,marker_path,4096)
        original=canonical_read(store,path,LIMIT)
        need(original is not None and original['storyId']==sid)
        _,proof=receipt(store,sid,original['officialRequestId'],original['revision'])
        if 'markdownSha256' in original:
            record=read(store,path,sid)
            after=publication_proof(record)
            if marker and marker.get('after')==after and proof==marker['before']:
                if not apply:return {'state':'ready_to_finish',**after}
                receipt_path,_=receipt(store,sid,original['officialRequestId'],original['revision'])
                store.write(receipt_path,wire(after)+b'\n')
            else:need(proof==after)
            return {'state':'already_markdown',**after}
        need(state(original) and 'design' not in original and 'character' not in original)
        need(original['bindings']==empty_bindings() and not original.get('cast') and
             all(b['kind']=='direction' for b in original['script']['beats']))
        _no_playable_links(store,sid)
        before=publication_proof(original)
        need(proof==before)
        text=legacy_main_markdown(original)
        need(markdown(text))
        raw=text.encode('utf-8')
        converted={k:v for k,v in original.items() if k not in ('script','bindings','cast')}|{'markdown':text}
        need(state(converted))
        after=publication_proof(converted);plan={'before':before,'after':after}
        need(marker is None or marker==plan)
        try:existing=store._read(source_path,MARKDOWN_LIMIT)
        except FileNotFoundError:existing=None
        need(existing is None or existing==raw)
        if not apply:return {'state':'ready',**after}
        receipt_path,_=receipt(store,sid,original['officialRequestId'],original['revision'])
        document_migration_snapshot(store,story_path,'story-markdown',path.parent.relative_to(story_path(store)).as_posix(),
                                    {'metadata.json':store._read(path,LIMIT)})
        if marker is None:store.write(marker_path,wire(plan)+b'\n')
        if existing is None:store.write(source_path,raw)
        metadata={k:v for k,v in converted.items() if k!='markdown'}|{'markdownSha256':hashlib.sha256(raw).hexdigest()}
        store.write(path,wire(metadata)+b'\n')
        need(read(store,path,sid)==converted)
        store.write(receipt_path,wire(after)+b'\n')
        return {'state':'migrated',**after}


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--cinematics',type=Path,required=True)
    cli.add_argument('--story-id',required=True)
    cli.add_argument('--apply',action='store_true')
    options=cli.parse_args()
    print(json.dumps(migrate(CinematicProjectStore(options.cinematics),options.story_id,apply=options.apply),sort_keys=True))
