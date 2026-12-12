"""Stage a byte-identical Story root before an OPS cutover. Never remove the old data."""
import argparse
import json
from pathlib import Path

from media_store import CinematicProjectStore
from story_contract import LIMIT, OFFICIAL, match
from story_store import canonical_read, need, publication_proof, read, story_path, wire

def _entries(path):
    if not path.exists():
        return []
    need(path.is_dir() and not path.is_symlink())
    return sorted(path.iterdir())

def prepare(store, *, apply=False):
    """Caller must quiesce Story publication, deletion, and replica jobs through cutover."""
    with store.lock_at(store.root/'.writer.lock'):
        legacy = store.layout_path('stories')
        need(not _entries(store.layout_path('.story-pending')))
        # Do not suppress or change any historical direction artifacts during
        # a Story head cutover. If they exist, stage their own verified import first.
        for source in _entries(store.layout_path('.source-receipts')):
            if source.suffix!='.json' or not match(source.stem,OFFICIAL):continue
            record=canonical_read(store,store.layout_path(f'.source-receipts/{source.name}'),8192)
            if record and 'storyDirection' in record:
                raise ValueError('STORY_DIRECTION_LEGACY_IMPORT_REQUIRED')
        files, heads = {}, {}
        retired = {p.stem for p in _entries(store.layout_path('.story-deleted')) if p.suffix=='.json' and match(p.stem,OFFICIAL)}
        for item in _entries(legacy):
            if not match(item.name,OFFICIAL):
                continue  # Hidden recovery and quarantine stay in the old root.
            sid = item.name
            path=store.layout_path(f'stories/{sid}/metadata.json')
            record=read(store,path,sid)
            need(record is not None and sid not in retired)
            heads[sid]=publication_proof(record)
            files[(sid,'metadata.json')]=wire(record)+b'\n'
        for directory in _entries(store.layout_path('.story-receipts')):
            sid=directory.name
            if not match(sid,OFFICIAL):
                continue
            for receipt in _entries(store.layout_path(f'.story-receipts/{sid}')):
                oid=receipt.stem
                if receipt.suffix!='.json' or not match(oid,OFFICIAL):
                    continue
                saved=canonical_read(store,store.layout_path(f'.story-receipts/{sid}/{oid}.json'),LIMIT)
                need(isinstance(saved,dict) and saved.get('storyId')==sid and saved.get('officialRequestId')==oid)
                files[('.receipts',sid,receipt.name)]=wire(saved)+b'\n'
        for sid,proof in heads.items():
            raw=files.get(('.receipts',sid,proof['officialRequestId']+'.json'))
            need(raw is not None)
            recorded=json.loads(raw)
            need((publication_proof(recorded) if 'script' in recorded else recorded)==proof)
        for sid in retired:
            value=canonical_read(store,store.layout_path(f'.story-deleted/{sid}.json'),4096)
            need(isinstance(value,dict) and value.get('target',{}).get('path')==sid)
            files[('.deleted',sid+'.json')]=wire(value)+b'\n'
        new_root=story_path(store)
        existing={p.name for p in _entries(new_root) if match(p.name,OFFICIAL)}
        need(existing<=set(heads) and not _entries(story_path(store,'.pending')))
        # Full preflight before the first write. A retry never replaces different bytes.
        for parts,raw in files.items():
            p=story_path(store,*parts)
            if p.exists():
                need(store._read(p,LIMIT)==raw)
        if apply:
            new_root.mkdir(mode=0o700,exist_ok=True)
            # Publication proofs must be durable before making heads visible.
            for parts,raw in sorted(files.items(),key=lambda row: row[0]):
                p=story_path(store,*parts)
                if not p.exists():
                    store.write(p,raw)
                need(store._read(p,LIMIT)==raw)
        return {'heads':len(heads),'receipts':sum(p[0]=='.receipts' for p in files),'retired':len(retired),'applied':apply}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cinematics',type=Path,help='Canonical project cinematics directory')
    parser.add_argument('--apply',action='store_true',help='Copy verified data without changing the old root; use only during quiesced cutover')
    opts=parser.parse_args()
    print(json.dumps(prepare(CinematicProjectStore(opts.cinematics),apply=opts.apply),sort_keys=True))
