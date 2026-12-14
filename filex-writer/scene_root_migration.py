"""Offline cutover from cinematics/scenes to its sibling project scenes root."""
import argparse
import json
import os
from pathlib import Path

from media_store import CinematicProjectStore, CINEMATIC_DIGEST, cinematic_match, require, seq_sync_dir


def migrate(store, *, apply=False):
    require(store.root.name == 'cinematics', 'expected a project cinematics directory')
    before, after = store.root / 'scenes', store.root.parent / 'scenes'
    marker=after/store.SCENE_ROOT_MARKER

    def tree(root):
        require(not root.is_symlink() and (not root.exists() or root.is_dir()), 'invalid scene directory')
        if not root.exists():return {}
        items = {}
        for item in root.iterdir():
            if root==after and item.name in (store.SCENE_ROOT_MARKER,'.versions','.result-stage','.sequence-stage'):
                continue
            require(item.is_dir() and not item.is_symlink() and cinematic_match(item.name,CINEMATIC_DIGEST),
                    'unexpected entry under scene root')
            items[item.name]=item
        return items

    def plan():
        catalog = store.folder_catalog()
        require(catalog is not None, 'cinematic folder catalog must be active')
        old,new=tree(before),tree(after)
        active=store.scene_root_active()
        require(not (old and active) and not (old.keys()&new.keys()),'scene roots overlap; refusing to merge')
        referenced=set(catalog['resultLocations'].values()) | {row['sourceSha256'] for row in catalog['sequenceLocations'].values() if row['kind']=='scene'}
        require(referenced<=old.keys()|new.keys(), 'catalog points to missing scene directories')
        return {'from':'cinematics/scenes','to':'scenes','scenes':len(old)+len(new),'alreadyMoved':active},old

    if not apply:
        return plan()[0]
    with store.lock():
        report,old=plan()
        if not report['alreadyMoved']:
            after.mkdir(mode=0o700,exist_ok=True)
            for name,path in sorted(old.items()):
                os.rename(path,after/name)
                seq_sync_dir(before);seq_sync_dir(after)
            if before.exists():before.rmdir()
            seq_sync_dir(store.root)
            seq_sync_dir(store.root.parent)
            store.write(marker,b'v1\n')
        return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cinematics', type=Path)
    parser.add_argument('--apply-offline', action='store_true')
    args = parser.parse_args()
    print(json.dumps(migrate(CinematicProjectStore(args.cinematics), apply=args.apply_offline), sort_keys=True))
