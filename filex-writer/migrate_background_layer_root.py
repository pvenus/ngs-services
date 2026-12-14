"""Offline, same-device cutover. Dry-run unless --apply is passed.

Stop canonical writers and senders first. Do not rewrite checksummed receipts.
"""
import argparse
from itertools import chain
from pathlib import Path
import stat

OLD = Path('cinematics/background-layer-sets')
NEW = Path('background-layers')


def migrate(root: Path, *, apply: bool = False):
    if not root.is_dir() or root != root.resolve():
        raise ValueError('use the exact canonical project directory')
    source, destination = root / OLD, root / NEW
    for path in (source.parent, source, destination):
        if path.is_symlink() or path.exists() and not path.is_dir():
            raise ValueError(f'unsafe directory: {path}')
    if not source.exists():
        return None
    if destination.exists() and any(destination.iterdir()):
        raise ValueError(f'non-empty destination: {destination}')
    device = root.stat().st_dev
    for path in chain((source,), source.rglob('*')):
        st = path.lstat()
        if st.st_dev != device or not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode) and st.st_nlink == 1):
            raise ValueError(f'unsafe source object: {path}')
    if apply:
        if destination.exists():
            destination.rmdir()
        source.rename(destination)
    return OLD, NEW


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('canonical_project', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    result = migrate(args.canonical_project, apply=args.apply)
    print('no legacy directory' if result is None else ' -> '.join(map(str, result)))
