"""Offline, reviewed conversion to independent Master Concept item metadata.

Stop all Concept writers before --apply; update readers before resuming sync.
This tool does not edit Markdown or request/deletion history.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from migrate_concept_scoped_layout import inventory


def encoded(v):
    return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def convert(root,backup,apply=False):
    if not root.is_dir() or root.is_symlink() or backup==root or root in backup.parents:
        raise ValueError('invalid Concept origin or backup')
    paths=inventory(root)
    pending={'.concept-markdown.json','.concept-lifecycle.json','.batch.json','.stage'}
    if pending&paths.keys():raise ValueError('pending Concept transaction')
    key='meta/content.json'
    catalog=json.loads((root/key).read_bytes())
    if catalog.get('_sectionStorage')=='item-metadata':
        if '_markdownSections' in catalog:raise ValueError('duplicate Concept authority')
        return {'alreadyApplied':True,'items':len(catalog['sectionIds'])}
    ids=catalog.get('sectionIds')
    rows=catalog.pop('_markdownSections')
    if (type(ids)is not list or not ids or len({x.casefold() for x in ids})!=len(ids) or
        set(ids)!=set(rows) or type(catalog.get('revision')) is not int or catalog['revision']<1 or
        not isinstance(catalog.get('savedAt'),str)):
        raise ValueError('invalid Concept catalogue')
    result={}
    for priority,cid in enumerate(ids,1):
        v=rows[cid]
        item=cid+'/metadata.json'
        if (not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}',cid) or cid.lower() in ('meta','sections') or
            set(v)!={'mode','title','sha256','priority'} or not isinstance(v['title'],str) or not v['title'].strip() or
            v['mode'] not in ('authored','structured') or not re.fullmatch('[a-f0-9]{64}',v['sha256']) or
            paths.get(cid+'/content.md')!=v['sha256'] or item in paths or
            (not catalog.get('_sectionOrderAuthoritative') and v['priority']!=priority)):
            raise ValueError('unsafe Concept source for '+cid)
        result[item]=encoded({**{k:w for k,w in v.items() if k!='priority'},'id':cid,
            'revision':catalog['revision'],'savedAt':catalog['savedAt'],'lastRequestId':None})
    result[key]=encoded({**catalog,'_sectionStorage':'item-metadata','_sectionOrderAuthoritative':True})
    proof={'items':len(ids),'catalogRevision':catalog['revision'],'applied':False,
           'catalogSha256':paths[key],'itemRevisionBasis':'prior catalog revision (legacy items had no per-item revision)'}
    if not apply:return proof
    if backup.exists() or backup.is_symlink():raise ValueError('backup already exists')
    parked=root.with_name('.concept-item-meta-rollback')
    if parked.exists() or parked.is_symlink():raise ValueError('cutover remnants found')
    backup.parent.mkdir(parents=True,exist_ok=True)
    shutil.copytree(root,backup)
    if inventory(backup)!=paths:raise ValueError('backup integrity')
    with tempfile.TemporaryDirectory(prefix='.concept-item-meta-',dir=root.parent) as directory:
        staged=Path(directory)/'concept'
        shutil.copytree(root,staged)
        expect=paths.copy()
        for rel,data in result.items():
            p=staged/rel
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            expect[rel]=hashlib.sha256(data).hexdigest()
        if inventory(staged)!=expect or inventory(root)!=paths:raise ValueError('staged Concept bytes or source changed')
        root.rename(parked)
        try:
            staged.rename(root)
            if inventory(root)!=expect:raise ValueError('published layout integrity')
            fd=os.open(root.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
        except BaseException:
            if root.exists():root.rename(staged)
            parked.rename(root)
            raise
    return {**proof,'applied':True,'rollbackCopy':parked.name}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--backup',type=Path,required=True)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    print(json.dumps(convert(args.root,args.backup,args.apply),sort_keys=True))
