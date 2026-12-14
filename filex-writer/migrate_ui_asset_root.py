"""Offline, same-device move of the approved UI asset domain. Dry run by default."""
from argparse import ArgumentParser
from hashlib import file_digest
from pathlib import Path
import os
import stat

def plan(project):
    if not project.is_absolute() or project.resolve(strict=True) != project or not project.is_dir():
        raise ValueError('exact canonical project root required')
    source, target = project/'ui'/'assets', project/'ui-assets'
    for path in (source.parent, source, target):
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError('unexpected UI mount entry')
    if not source.exists():
        if not target.is_dir():
            raise FileNotFoundError('no UI source or migrated root')
        return None
    if target.exists() and any(target.iterdir()):
        raise ValueError('new UI root is not empty')
    if (source/'.catalog-txn.json').exists():
        raise ValueError('recover UI catalog transaction before moving it')
    device=project.stat().st_dev
    files={}
    for entry in source.rglob('*'):
        st=entry.lstat()
        if st.st_dev!=device or not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode) and st.st_nlink==1):
            raise ValueError('UI source contains a link or separate mount')
        if entry.is_file():
            with entry.open('rb') as f:files[entry.relative_to(source)]=file_digest(f,'sha256').hexdigest()
    if source.stat().st_dev!=device:
        raise ValueError('UI source is on another device')
    return source,target,files

def migrate(project, apply=False):
    found=plan(project)
    if found is None:return 'already-moved',0
    source,target,files=found
    if not apply:return 'ready',len(files)
    if target.exists():target.rmdir()
    source.rename(target)
    for rel,digest in files.items():
        with (target/rel).open('rb') as f:
            if file_digest(f,'sha256').hexdigest()!=digest:raise ValueError('verify UI move before resuming writes')
    for path in (project,source.parent):
        fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    return 'moved',len(files)

if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('project',type=Path)
    p.add_argument('--apply',action='store_true',help='only after production writers and sender are safely stopped')
    a=p.parse_args()
    print(*migrate(a.project,a.apply))
