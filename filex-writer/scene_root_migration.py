"""Offline cutover from cinematics/scenes to its sibling project scenes root."""
import argparse
import json
import os
from pathlib import Path

from media_store import CinematicProjectStore, CINEMATIC_DIGEST, cinematic_match, require, seq_sync_dir


def migrate(store, *, apply=False):
    require(store.root.name == 'cinematics', 'expected a project cinematics directory')
    before, after = store.root / 'scenes', store.root.parent / 'scenes'

    def plan():
        require(not before.is_symlink() and not after.is_symlink(), 'scene root cannot be a symlink')
        require(not (before.exists() and after.exists()), 'both scene roots exist; refusing to merge')
        catalog = store.folder_catalog()
        require(catalog is not None, 'cinematic folder catalog must be active')
        root = after if after.exists() else before
        require(not root.exists() or root.is_dir(), 'scene root is not a directory')
        items = sorted(root.iterdir()) if root.exists() else []
        require(all(item.is_dir() and not item.is_symlink() and cinematic_match(item.name, CINEMATIC_DIGEST)
                    for item in items), 'unexpected entry under scene root')
        names = {item.name for item in items}
        referenced = set(catalog['resultLocations'].values()) | {row['sourceSha256'] for row in catalog['sequenceLocations'].values() if row['kind']=='scene'}
        require(referenced <= names, 'catalog points to missing scene directories')
        return {'from': 'cinematics/scenes', 'to': 'scenes',
                'scenes': len(items), 'alreadyMoved': after.exists()}

    if not apply:
        return plan()
    with store.lock():
        report = plan()
        if not report['alreadyMoved']:
            if before.exists():
                os.rename(before, after)
            else:
                after.mkdir(mode=0o700)
            seq_sync_dir(store.root)
            seq_sync_dir(store.root.parent)
        return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cinematics', type=Path)
    parser.add_argument('--apply-offline', action='store_true')
    args = parser.parse_args()
    print(json.dumps(migrate(CinematicProjectStore(args.cinematics), apply=args.apply_offline), sort_keys=True))
