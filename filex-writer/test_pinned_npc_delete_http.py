"""Exercise the actual planned-claim PDS -> Filex whole-NPC transaction."""
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
from unittest.mock import patch

from test_workflow_native_media_http import NativeFixture
from test_workflow_delete_http import digest,encoded
from project_data_service.single_target_delete import SingleTargetDelete,PATH,NPC_STANDALONE_CAPABILITY
from project_data_service.workflow_delete import WorkflowDelete,NPC_ROOT


class PinnedNpcDelete(NativeFixture):
    def configure(self):
        media=self.pds.workflow_native_media
        self.pds.workflow_delete=WorkflowDelete(media.source,media.verifier)
        legacy=self.pds.workflow_delete.storage_provider()
        self.pds.single_target_delete=SingleTargetDelete({NPC_ROOT:self.pds.workflow_delete.with_standalone_storage(legacy)})
        self.pds.npc_standalone_delete=True

    def delete_claim(self,label,owner,creation):
        oid='request.official.'+label*64
        tid='workflow.task.'+digest([oid,'file_delete'])
        target={'root':NPC_ROOT,'path':owner,'kind':'directory'}
        inp={'target':target,'expected':{'creationTaskId':creation}}
        schema='ngs.file-delete.v1';payload={**inp,'schemaVersion':schema,'projectId':'binari'}
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,1,'planned',1,NULL)",
                       (oid,'binari','file.delete',schema,encoded(payload).decode(),digest(payload)))
            db.execute("INSERT INTO workflow_tasks VALUES(?,?,'file_delete','file.delete','file',?,NULL,20,NULL,'running')",
                       (tid,oid,encoded(inp).decode()))
        return {'target':target,'claim':{'officialRequestId':oid,'taskId':tid,'projectId':'binari',
                                         'payloadSha256':digest(payload),'claimStamp':20}}

    def test_exact_creation_receipt_is_required_and_full_folder_is_recoverable(self):
        self.configure()
        owner=self.c['npcId']; other='npc.other'
        before=self.writer.owner_files(owner); neighbors=self.writer.owner_files(other)
        self.assertGreater(len(before),3)
        creation=json.loads(before[owner+'/metadata.json'])['creationBasis']['requestId']
        bad=self.delete_claim('8',owner,'workflow.task.'+'9'*64)
        self.assertEqual(self.post(bad,path=PATH),(409,{'error':'STORAGE_DELETE_STALE_TARGET'}))
        wrong_owner=self.delete_claim('a',other,creation)
        self.assertEqual(self.post(wrong_owner,path=PATH),(409,{'error':'STORAGE_DELETE_STALE_TARGET'}))
        self.assertEqual(before,self.writer.owner_files(owner))
        claim=self.delete_claim('b',owner,creation)
        with patch.object(self.writer,'snapshot_unlocked',side_effect=AssertionError('cannot scan other NPC media during a folder delete')):
            ok,result=self.post(claim,path=PATH)
        self.assertEqual(ok,200,result)
        self.assertTrue(result['targetAbsent'])
        self.assertEqual(self.writer.owner_files(owner),{})
        self.assertEqual(self.writer.owner_files(other),neighbors)
        self.assertNotIn(owner,self.writer.snapshot()['documents']['metadata.json']['characterOrder'])
        self.assertEqual(self.post(claim,path=PATH),(200,result))

    def test_direct_npc_requires_its_own_creation_receipt_then_removes_exact_folder(self):
        from npc_design_store import call
        from project_data_service.workflow_npc_design import profile
        from test_npc_design_workflow import bind,image

        self.configure()
        original=bind('d',{'kind':'original','intent':'이름: Direct original'})
        owner=original['npcId']
        call(self.writer,'publish',{'binding':original,'profile':profile(original),
                    'artifact':{'image':image(100,False),'cutout':image(100)},'claimStamp':25})
        before=self.writer.owner_files(owner)
        self.assertIn(owner+'/design/original/image.png',before)
        original_receipt=self.writer.receipt(original['taskId'])
        self.assertNotIn('workflowPresetBinding',original_receipt)
        self.assertEqual(original_receipt['npcDesignBinding'],original)
        neighbor=self.c['npcId']
        other_files=self.writer.owner_files(neighbor)
        wrong=self.delete_claim('e',neighbor,original['taskId'])
        self.assertEqual(self.post(wrong,path=PATH),(409,{'error':'STORAGE_DELETE_STALE_TARGET'}))
        self.assertEqual(self.writer.owner_files(neighbor),other_files)
        valid=self.delete_claim('f',owner,original['taskId'])
        status,result=self.post(valid,path=PATH)
        self.assertEqual(status,200,result)
        self.assertTrue(result['targetAbsent'])
        self.assertEqual(self.writer.owner_files(owner),{})
        self.assertEqual(self.writer.owner_files(neighbor),other_files)
        self.assertEqual(self.post(valid,path=PATH),(200,result))

    def test_historical_folder_move_roundtrips_without_old_roots(self):
        from server import Conflict

        self.configure()
        owner=self.c['npcId']
        before=self.writer.owner_files(owner)
        creation=json.loads(before[owner+'/metadata.json'])['creationBasis']['requestId']
        claim=self.delete_claim('e',owner,creation)
        rid=claim['claim']['taskId']
        status,response=self.post(claim,path=PATH)
        self.assertEqual(status,200,response)
        receipt=self.writer.receipt(rid)
        bid=receipt['backupId']; version=receipt.pop('archiveVersion')
        self.assertRegex(version,r'^[0-9]{8}T[0-9]{6}\.[0-9]{3}Z$')
        self.assertFalse((self.writer.root/'.deleted').exists())
        self.assertFalse((self.writer.root/'.storage-quarantine').exists())
        manifest,data=self.writer.verified_restorable_backup(bid)

        # Reconstruct pre-change physical storage and its original receipt.
        legacy=self.writer.root/'.deleted'/bid
        for key,value in data.items():self.writer.write(legacy/'files'/key,value)
        self.writer.write(legacy/'manifest.json',encoded(manifest))
        old_slot=self.writer.root/'.storage-quarantine'/response['recoveryId']
        old_slot.mkdir(mode=0o700,parents=True)
        slot=self.writer.archive_version_dir(version)
        (slot/'target').rename(old_slot/'target')
        (slot/'operation.json').rename(old_slot/'operation.json')
        shutil.rmtree(self.writer.root/'.versions')
        self.writer.write(self.writer.receipt_path(rid),encoded(receipt))
        self.assertEqual(self.post(claim,path=PATH),(200,response))

        script=Path(__file__).resolve().parents[1]/'tools/migrate_npc_versions.py'
        spec=importlib.util.spec_from_file_location('migrate_npc_versions_test',script)
        m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        entries,legacy_excluded=m.plan(self.writer)
        self.assertEqual(len(entries),1);self.assertEqual(legacy_excluded,[])
        m.install_verified(self.writer,entries)
        self.assertEqual(m.plan(self.writer),(entries,[]))
        m.install_verified(self.writer,entries)
        for name in ('.deleted','.storage-quarantine'):
            shutil.rmtree(self.writer.root/name)
        self.assertEqual(self.writer.verified_restorable_backup(bid),(manifest,data))
        self.assertEqual(self.writer.scoped_owner_files(self.writer.archived_owner_path(receipt),owner),before)
        self.assertIn(owner+'/metadata.json',self.writer.backup_preview(bid)['documents'])
        self.assertEqual(self.post(claim,path=PATH),(200,response))
        archived=self.writer.archived_owner_path(receipt)
        self.writer.write(archived/'metadata.json',b'{}')
        with self.assertRaises(Conflict):self.writer.backup_preview(bid)
