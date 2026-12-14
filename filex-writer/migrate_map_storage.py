"""Offline, non-destructive stage of a project-level maps mount."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import json
import re

WORKSPACE_ID = 'start-map-workspace'
PART = re.compile(r'[1-9][0-9]{0,15}\.(start|portals|collisions|decorations)\.json')
PUBLIC_MAP_ID = re.compile(r'request\.official\.[a-f0-9]{64}')

def plan(source):
    result = {}
    if (source/'maps'/'.catalog-txn.json').exists():
        raise RuntimeError('map catalog contains a pending transaction')
    def add_tree(root, target, *, split=False):
        if root.is_symlink():raise RuntimeError('unsafe map source')
        if not root.exists():return
        for file in root.rglob('*') if root.is_dir() else [root]:
            if file.is_symlink():raise RuntimeError('unsafe map source link')
            if file.is_dir():continue
            if not file.is_file() or file.stat().st_nlink!=1:raise RuntimeError('unsafe map source file')
            leaf = file.relative_to(root) if root.is_dir() else Path()
            if split and len(leaf.parts)==2 and PUBLIC_MAP_ID.fullmatch(leaf.parts[0]) and PART.fullmatch(leaf.name):
                leaf=leaf.parent/'map-start'/leaf.name
            path=target/leaf
            if path in result:raise RuntimeError('map migration collision')
            result[path]=file
    add_tree(source/'maps',Path(),split=True)
    add_tree(source/'.map-deleted',Path('.map-deleted'))
    for name in ('placement.json','portals.json','map-presentation.json','images'):
        add_tree(source/'map-start'/name,Path(WORKSPACE_ID)/'map-start'/name)
    return result

def digest(path):
    with path.open('rb') as source:
        import hashlib
        return hashlib.file_digest(source,sha256).hexdigest()

def stage(source,destination):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError('destination must not exist')
    entries=plan(source)
    baseline={target:digest(original) for target,original in entries.items()}
    with TemporaryDirectory(dir=destination.parent,prefix='.staged-maps-') as tmp:
        staged=Path(tmp)/'maps'
        staged.mkdir()
        for target,original in entries.items():
            result=staged/target
            result.parent.mkdir(parents=True,exist_ok=True)
            copyfile(original,result)
            if digest(result)!=baseline[target]:raise RuntimeError('copy content changed')
        if plan(source)!=entries or any(digest(original)!=baseline[target] for target,original in entries.items()):
            raise RuntimeError('source changed during staging; quiesce writers')
        if destination.exists() or destination.is_symlink():
            raise FileExistsError('destination appeared during staging')
        staged.rename(destination)
    return len(entries)

if __name__=='__main__':
    args=ArgumentParser(description=__doc__)
    args.add_argument('source_cinematics',type=Path)
    args.add_argument('fresh_staging_root',type=Path)
    args.add_argument('--apply',action='store_true',help='write verified staging copy; does not delete or publish')
    p=args.parse_args()
    print(json.dumps({'files':stage(p.source_cinematics,p.fresh_staging_root) if p.apply else len(plan(p.source_cinematics)), 'staged':p.apply}))
