"""Offline one-time conversion. Stop the old Filex writer before --apply."""
import argparse
import hashlib
import json
import os
import shutil
import stat
from pathlib import Path

def inventory(root):
    rows={}
    for p in sorted(root.rglob('*')):
        rel=p.relative_to(root).as_posix()
        mode=p.lstat().st_mode
        if stat.S_ISDIR(mode):
            rows[rel]=None
        elif stat.S_ISREG(mode):
            rows[rel]=hashlib.sha256(p.read_bytes()).hexdigest()
        else:
            raise ValueError('unsupported source entry: '+rel)
    return rows

def plan(root):
    data=inventory(root)
    allowed={'metadata.json','sections','.DS_Store','.requests','.versions','.writer.lock'}
    if {p.split('/')[0] for p in data}-allowed:
        raise ValueError('unexpected source layout or unfinished transaction')
    catalog=json.loads((root/'metadata.json').read_bytes())
    ids=catalog['sectionIds']
    if not ids or len(set(ids))!=len(ids) or set(ids)!=set(catalog['_markdownSections']):
        raise ValueError('inconsistent catalog')
    if set(p.name for p in (root/'sections').iterdir() if p.name!='.DS_Store')!=set(ids):
        raise ValueError('unexpected sections')
    for cid in ids:
        import re
        if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,127}',cid) or cid.lower() in ('meta','sections'):
            raise ValueError('reserved or unsafe concept identifier')
        key=f'sections/{cid}/content.md'
        if data.get(key)!=catalog['_markdownSections'][cid]['sha256']:
            raise ValueError('inconsistent body: '+cid)
    if len({cid.lower() for cid in ids})!=len(ids):
        raise ValueError('case-colliding concept IDs')
    if any((root/(f)).exists() and not (root/f).is_dir() for f in ('.requests','.versions')):
        raise ValueError('inconsistent history')
    return data,ids

def convert(root,backup,apply):
    if root.is_symlink() or not root.is_dir():
        raise ValueError('invalid source')
    basis,ids=plan(root)
    proof={'items':len(ids),'receipts':sum(p.startswith('.requests/') and h is not None for p,h in basis.items()),
          'archiveFiles':sum(p.startswith('.versions/') and h is not None for p,h in basis.items()),
          'catalogSha256':basis['metadata.json']}
    if not apply:return proof
    if backup.exists():raise ValueError('backup already exists')
    staged=root.with_name('.concept-scoped-stage')
    parked=root.with_name('.concept-scoped-original')
    if staged.exists() or parked.exists():raise ValueError('cutover remnants found')
    backup.parent.mkdir(parents=True,exist_ok=True)
    shutil.copytree(root,backup)
    if inventory(backup)!=basis:raise ValueError('backup integrity')
    shutil.copytree(root,staged)
    for cid in ids:
        (staged/'sections'/cid).rename(staged/cid)
    # Only the obsolete empty wrapper and lock are removed from the staged copy.
    if (staged/'sections'/'.DS_Store').is_file():
        (staged/'sections'/'.DS_Store').unlink()
    (staged/'sections').rmdir()
    (staged/'.writer.lock').unlink(missing_ok=True)
    (staged/'meta').mkdir()
    (staged/'metadata.json').rename(staged/'meta'/'content.json')
    (staged/'.locks').mkdir(mode=0o700)
    expected={'meta':None,'.locks':None}
    for key,value in basis.items():
        if key=='metadata.json':key='meta/content.json'
        elif key in ('sections','sections/.DS_Store','.writer.lock'):continue
        elif key.startswith('sections/'):key=key.removeprefix('sections/')
        expected[key]=value
    if inventory(staged)!=expected or inventory(root)!=basis:
        raise ValueError('staged path integrity or source changed')
    root.rename(parked)
    try:
        staged.rename(root)
        if inventory(root)!=expected:
            raise ValueError('published layout integrity')
        fd=os.open(root.parent,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
    except BaseException:
        if root.exists():root.rename(staged)
        parked.rename(root)
        raise
    return {**proof,'applied':True}

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('root',type=Path)
    cli.add_argument('--backup',type=Path,required=True)
    cli.add_argument('--apply',action='store_true')
    args=cli.parse_args()
    print(json.dumps(convert(args.root,args.backup,args.apply),sort_keys=True))
