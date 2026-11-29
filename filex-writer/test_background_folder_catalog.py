import base64
import hashlib
import tempfile
import unittest
from pathlib import Path
from media_store import CinematicProjectStore,BACKGROUND_DELETE_ROOT,wire
import test_cinematic_sequence_http as fixture


class BackgroundFolderCatalog(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.store=CinematicProjectStore(self.root)

    def create(self,salt):
        raw=fixture.png(salt,1536,1024)
        manifest={'schemaVersion':'ngs.background-source-result.v1','projectId':'binari',
            'officialRequestId':'request.official.'+format(salt,'x')*64,'title':'Background fixture',
            'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'width':1536,'height':1024}
        packet={'manifest':manifest,'base64':base64.b64encode(raw).decode(),'claimStamp':1}
        self.assertEqual(self.store.cinematic_source_generate(packet,background=True),manifest)
        return manifest,raw

    def test_legacy_id_and_bytes_keep_stable_through_folder_cutover(self):
        original,raw=self.create(1)
        h=original['sha256']
        (self.root/'backgrounds'/'sequences').mkdir()
        self.assertEqual(self.store.migrate_background_layout(dry_run=True),{'backgrounds':1})
        self.assertIsNone(self.store.background_catalog())
        self.assertEqual(self.store.migrate_background_layout(),{'backgrounds':1})
        root=self.root/'backgrounds'
        self.assertFalse((root/(h+'.png')).exists())
        self.assertEqual((root/h/'source.png').read_bytes(),raw)
        self.assertEqual((root/h/'source.json').read_bytes(),wire(original))
        self.assertTrue((root/'sequences').is_dir())
        self.assertEqual(self.store.background_pixel_source({'sourceSha256':h},identity=True),original)
        self.assertEqual(self.store.cinematic_source_result({'officialRequestId':original['officialRequestId']},background=True),original)
        added,_=self.create(2)
        self.assertCountEqual(self.store.background_catalog()['itemIds'],[h,added['sha256']])

    def test_both_legacy_file_commands_verify_one_timestamped_archive(self):
        original,raw=self.create(1)
        h=original['sha256']
        self.store.migrate_background_layout()
        for n,ext in enumerate(('png','json')):
            command={'operationId':'workflow.task.'+str(n)*64,
                     'target':{'root':BACKGROUND_DELETE_ROOT,'path':h+'.'+ext,'kind':'file'},
                     'expected':{'sourceRequestId':original['officialRequestId']}}
            result=self.store.remove_background_file(command)
            self.assertTrue(result['targetAbsent']);self.assertEqual(self.store.remove_background_file(command),result)
        self.assertEqual(self.store.background_catalog()['itemIds'],[])
        root=self.root/'backgrounds'
        self.assertFalse((root/h).exists())
        targets=list((root/'.versions').glob('*/target/source.png'))
        self.assertEqual(len(targets),1);self.assertEqual(targets[0].read_bytes(),raw)
