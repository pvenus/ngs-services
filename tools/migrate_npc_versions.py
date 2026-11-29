"""Classify/verify old NPC archives, then stage timestamped copies offline.

Default is read-only. Pass --apply only while Filex is stopped. No source
deletion here: remove reviewed old roots separately after proving restoration.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'filex-writer'))
from npc_store import NPC_PREFIX, digest, encoded
from owned_store import OwnedNPCStore
from server import Conflict

HASH=re.compile(r'[a-f0-9]{64}')


def plan(store):
    receipts={}
    for p in sorted(store.safe('.requests').glob('*.json')):
        store.safe(p.relative_to(store.root).as_posix())
        r=json.loads(p.read_bytes());bid=r.get('backupId')
        if bid is not None:receipts.setdefault(bid,[]).append(r)
    entries=[];legacy=[];matched=set()
    for p in sorted(store.safe('.deleted').glob('*/manifest.json')):
        bid=p.parent.name
        if not HASH.fullmatch(bid):raise Conflict('unexpected NPC archive ID')
        manifest,data=store.verified_legacy_backup(bid)
        related=receipts.get(bid,[])
        moves=[r for r in related if r.get('storageRecoveryId')]
        if manifest.get('schemaVersion')!='npc-owned-backup.v1':
            if moves:raise Conflict('legacy archive is required by an exact folder receipt')
            if manifest.get('schemaVersion') not in ('npc-pre-migration-backup.v1',None):
                raise Conflict('unexpected NPC archive format')
            legacy.append({'backupId':bid,'schema':manifest.get('schemaVersion'),
                           'requestIds':[r.get('requestId') for r in related]})
            continue
        owner=manifest['characterId']; mh=digest(manifest)
        store.verify_owner_closure(owner,data)
        if json.loads(data[owner+'/metadata.json']).get('id')!=owner:
            raise Conflict('historical NPC backup owner identity')
        row=store.archive_reference(bid)
        if row is not None and store.verified_restorable_backup(bid)!=(manifest,data):
            raise Conflict('historical NPC archive migration drift')
        if any(r.get('backupManifestHash')!=mh for r in related):raise Conflict('historical NPC receipt hash')
        if len(moves)>1:raise Conflict('multiple operations for one NPC backup')
        if moves:
            receipt=moves[0];rid=receipt['storageRecoveryId'];request=receipt['requestId']
            if not isinstance(rid,str) or not HASH.fullmatch(rid) or rid in matched:raise Conflict('historical NPC recovery ID')
            expected=hashlib.sha256(json.dumps([NPC_PREFIX.rstrip('/'),request],separators=(',',':')).encode()).hexdigest()
            slot=store.safe('.storage-quarantine/'+rid);record=json.loads(store.safe('.storage-quarantine/'+rid+'/operation.json').read_bytes())
            if rid!=expected or (record.get('state'),record.get('operationId'),record.get('target'))!=('moved',request,
                {'root':NPC_PREFIX.rstrip('/'),'path':owner,'kind':'directory'}):raise Conflict('historical NPC move identity')
            files=store.scoped_owner_files(slot/'target',owner,single_volume=True)
            if files!={k:v for k,v in data.items() if k!='metadata.json'}:raise Conflict('historical NPC move bytes')
            matched.add(rid)
        entries.append({'backupId':bid,'manifestHash':mh,'owner':owner,
                        'ms':p.stat().st_mtime_ns//1_000_000,'recoveryId':moves[0]['storageRecoveryId'] if moves else None})
    if matched!={p.parent.name for p in store.safe('.storage-quarantine').glob('*/operation.json')}:
        raise Conflict('unbound historical NPC move slots')
    return entries,legacy


def install_verified(store,entries):
    for entry in entries:
        bid,owner,mh=entry['backupId'],entry['owner'],entry['manifestHash']
        manifest,before=store.verified_legacy_backup(bid)
        if mh!=digest(manifest) or owner!=manifest['characterId']:raise Conflict('NPC archive source changed')
        if store.archive_reference(bid):
            if store.verified_restorable_backup(bid)!=(manifest,before):raise Conflict('NPC archive already staged changed')
            continue
        stamp=store.reserve_archive_version(entry['ms']); folder=store.archive_version_dir(stamp)
        if entry['recoveryId']:
            old=store.safe('.storage-quarantine/'+entry['recoveryId'])
            shutil.copytree(old/'target',folder/'target')
            store.write(folder/'operation.json',(old/'operation.json').read_bytes())
        else:
            shutil.copytree(store.safe('.deleted/'+bid+'/files/'+owner),folder/'target')
        store.write(folder/'catalog.json',before['metadata.json'])
        store.write(folder/'manifest.json',encoded(manifest))
        marker=store.archive_index_path(bid)
        store.write(marker,encoded({'version':stamp,'backupId':bid,'manifestHash':mh}))
        try:
            verified,after=store.verified_restorable_backup(bid)
            if digest(verified)!=mh or before!=after:raise Conflict('NPC archive staging mismatch')
        except BaseException:
            marker.unlink()
            raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('npc_root',type=Path)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    root=args.npc_root
    if not root.is_absolute() or not root.is_dir() or root.resolve()!=root:
        raise SystemExit('NPC root must be an exact absolute directory')
    store=OwnedNPCStore(root)
    if any(store.safe(p).exists() for p in ('.batch.json','.delete.json','.owned-tx.json')):
        raise Conflict('NPC writer journal pending; recover before offline migration')
    entries,legacy=plan(store)
    if args.apply:install_verified(store,entries)
    print(json.dumps({'ownedBackups':len(entries),'folderMoves':sum(bool(e['recoveryId']) for e in entries),
                      'legacyNotMigrated':legacy,'applied':args.apply},ensure_ascii=False))


if __name__=='__main__':main()
