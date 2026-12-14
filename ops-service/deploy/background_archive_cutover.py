"""Offline, reversible path-only cutover for the old Binari background catalog.

Stop writers and sync first. Run without --apply to validate the move.
This tool does not alter encoded receipts, manifests, or any object bytes.
"""
import argparse
import json
import os
from pathlib import Path


def cutover(project, *, apply=False, rollback=False):
    project = Path(project)
    root = project / 'cinematics'
    if project.name != 'binari' or project.resolve(strict=True) != project or not root.is_dir() or root.is_symlink():
        raise ValueError('expected absolute, real binari project and cinematics directories')
    if (root / '.background-tx.json').exists():
        raise ValueError('background transaction pending; recover before cutover')
    old = root / 'backgrounds'
    new = root / 'background-archive'
    src, dst = (new, old) if rollback else (old, new)
    if src.is_symlink() or dst.is_symlink():
        raise ValueError('archive path cannot be a symlink')
    if not src.exists() and dst.is_dir():
        source = dst
        ready = True
    elif src.is_dir() and not dst.exists():
        source = src
        ready = False
    else:
        raise ValueError('expected exactly one standalone background catalog')
    if not (source / 'meta' / 'content.json').is_file():
        raise ValueError('catalog index missing')
    count = sum(child.is_dir() and not child.is_symlink() for child in source.iterdir())
    if apply and not ready:
        src.rename(dst)
        fd = os.open(root, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return {'folders': count, 'source': str(src), 'target': str(dst), 'moved': apply and not ready, 'alreadyAtTarget': ready}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--rollback', action='store_true')
    args = parser.parse_args()
    print(json.dumps(cutover(args.project, apply=args.apply, rollback=args.rollback), ensure_ascii=False))
