"""Offline Filex cutover. Stop writers and senders before using --apply."""
import argparse
from pathlib import Path

ROOTS = {'ui/titles': 'titles', 'cinematics/assemblies': 'assemblies', 'cinematics/actors': 'actors'}

def plan(root: Path):
    if root.is_symlink() or not root.is_dir() or root != root.resolve():
        raise ValueError('use the exact canonical project directory')
    moves=[]
    for old,new in ROOTS.items():
        src,dst=root/old,root/new
        for path in (src.parent,src,dst):
            if path.is_symlink() or path.exists() and not path.is_dir():
                raise ValueError(f'unsafe directory {path}')
        if not src.exists():
            continue
        if dst.exists() and any(dst.iterdir()):
            raise ValueError(f'non-empty destination: {dst}')
        if (src/'.catalog-txn.json').exists():
            raise ValueError(f'recover pending writer transaction: {src}')
        if src.stat().st_dev != root.stat().st_dev:
            raise ValueError(f'migration requires one device: {src}')
        for leaf in src.rglob('*'):
            if leaf.is_symlink():
                raise ValueError(f'linked file in production root: {leaf}')
        moves.append((src,dst))
    return moves

def migrate(root: Path, *, apply: bool):
    moves=plan(root)
    for src,dst in moves:
        if apply:
            if dst.exists():
                dst.rmdir()
            src.rename(dst)
        yield src.relative_to(root),dst.relative_to(root)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('canonical_project',type=Path)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    for pair in migrate(args.canonical_project,apply=args.apply):
        print(*pair,sep=' -> ')
