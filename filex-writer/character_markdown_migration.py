"""Dry-run or migrate published Character heads and one explicit Story's links."""
import argparse
import hashlib
import json
from pathlib import Path

from media_store import CinematicProjectStore
from story_contract import LIMIT, MARKDOWN_LIMIT, OFFICIAL, legacy_character_markdown, link_references, markdown_filename, match, state, wire
from story_store import (canonical_read, character_head_path, character_path, need, publication_proof, read,
                         receipt, retirement, story_path, story_head_path, document_migration_snapshot)


def _entry(store, aid, path, character):
    need(match(aid,OFFICIAL))
    need(not (character_path if character else story_path)(store,'.pending',aid+'.json').exists())
    if not character:need(not retirement(store,aid).exists())
    raw=canonical_read(store,path,LIMIT)
    current=read(store,path,aid,character)
    need(current is not None and ('character' in current)==character)
    marker_path=(character_path(store,'.markdown-migrations',aid+'.json') if character else
                 story_path(store,'.character-link-migrations',aid+'.json'))
    journal=canonical_read(store,marker_path,4096)
    old_path,proof=receipt(store,aid,current['officialRequestId'],current['revision'],character)
    before=publication_proof(current)
    if character and 'markdown' not in current:
        need(path==character_head_path(store,aid) and current.get('bindings')=={'actors':[],'cinematics':[],'tts':[]})
        new={k:v for k,v in current.items() if k not in ('script','bindings','cast')}|{'markdown':legacy_character_markdown(current)}
    elif not character:
        need('markdown' in current and 'design' not in current)
        new=current.copy()
        if 'references' in current:new['references']=link_references(current['references'])
    else:new=current
    need(state(new))
    after=publication_proof(new)
    filename=markdown_filename(new)
    source=path.with_name(filename)
    need(not source.is_symlink())
    data=new['markdown'].encode('utf-8')
    try:existing=store._read(source,MARKDOWN_LIMIT)
    except FileNotFoundError:existing=None
    need(existing is None or existing==data)
    if current==new:
        if proof==after:return None
        need(journal and journal.get('after')==after and journal.get('before')==proof)
        return ('finish',old_path,after)
    need(proof==before and (journal is None or journal=={'before':before,'after':after}))
    meta={k:v for k,v in new.items() if k!='markdown'}|{'markdownSha256':hashlib.sha256(data).hexdigest()}
    return ('publish',old_path,after,marker_path,{'before':before,'after':after},source if existing is None else None,data,path,meta,character)


def migrate(store, character_ids, story_id=None, *, apply=False):
    ids=tuple(dict.fromkeys(character_ids))
    need(bool(ids) or story_id is not None)
    with store.lock():
        candidates=[]
        for aid in ids:
            need(match(aid,OFFICIAL))
            head=character_head_path(store,aid)
            candidates.append(_entry(store,aid,head,True))
        if story_id is not None:
            need(match(story_id,OFFICIAL))
            candidates.append(_entry(store,story_id,story_head_path(store,story_id),False))
        # All requested documents are verified before touching any of them.
        for entry in candidates:
            if not apply or entry is None:continue
            mode,proof_path,proof,*rest=entry
            if mode=='publish':
                marker_path,marker,source,body,head,metadata,is_character=rest
                archive=character_path if is_character else story_path
                backup={'metadata.json':store._read(head,LIMIT)}
                current_md=head.with_name(markdown_filename(metadata))
                if current_md.exists():backup[current_md.name]=store._read(current_md,MARKDOWN_LIMIT)
                document_migration_snapshot(store,archive,'character-markdown' if is_character else 'story-character-links',
                                            head.parent.relative_to(archive(store)).as_posix(),backup)
                store.write(marker_path,wire(marker)+b'\n')
                if source:store.write(source,body)
                store.write(head,wire(metadata)+b'\n')
            store.write(proof_path,wire(proof)+b'\n')
        return {'documents':len(ids),'storyLinks':bool(story_id),'changed':sum(x is not None for x in candidates),'applied':apply}


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--cinematics',type=Path,required=True)
    cli.add_argument('--character-id',action='append',default=[])
    cli.add_argument('--story-id')
    cli.add_argument('--apply',action='store_true')
    a=cli.parse_args()
    print(json.dumps(migrate(CinematicProjectStore(a.cinematics),a.character_id,a.story_id,apply=a.apply),sort_keys=True))
