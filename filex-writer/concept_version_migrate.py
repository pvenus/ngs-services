"""Owner-invoked CLI for migrating the master concept deletion archives."""
from argparse import ArgumentParser
from pathlib import Path
import json
from concept_markdown import consolidate
from concept_store import ConceptStore

if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--apply',action='store_true',help='copy and verify; does not remove legacy originals')
    parser.add_argument('--retire',action='store_true',help='archive old roots into a hidden rollback inside unified history after verification')
    args=parser.parse_args()
    if args.retire and not args.apply:parser.error('--retire requires --apply')
    root=args.root
    if not root.is_absolute() or root.resolve(strict=True)!=root or root.name!='concept' or not root.is_dir():
        parser.error('canonical concept root required')
    print(json.dumps(consolidate(ConceptStore(root),apply=args.apply,retire=args.retire)))
