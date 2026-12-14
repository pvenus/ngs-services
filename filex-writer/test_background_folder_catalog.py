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

    def test_archived_physical_catalog_keeps_legacy_receipts_and_source_paths(self):
        from map_store import map_context
        original,raw=self.create(1)
        h=original['sha256']
        self.store.migrate_background_layout()
        (self.root/'backgrounds').rename(self.root/'background-archive')
        self.assertFalse((self.root/'backgrounds').exists())
        self.assertEqual(self.store.background_catalog()['itemIds'],[h])
        bid='background.'+original['officialRequestId'][-64:]
        self.assertEqual(map_context(self.store,{'backgroundIds':[bid]}),{'backgrounds':[{'id':bid,'title':original['title'],'sha256':h}]})
        self.assertEqual(self.store._path('backgrounds',h+'.png').read_bytes(),raw)
        self.assertEqual(self.store.cinematic_source_result({'officialRequestId':original['officialRequestId']},background=True),original)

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

    def test_one_directory_command_archives_legacy_family_and_hidden_draft(self):
        parent='request.official.'+'1'*64
        def make(salt,key,title):
            manifest,raw=self.create(salt)
            old=self.store._private_result('.background-receipts',manifest['officialRequestId'])
            old.unlink()
            manifest['officialRequestId']=parent if key is None else 'request.official.'+hashlib.sha256(wire([parent,key])).hexdigest()
            manifest['title']=title
            self.store.write(self.store._private_result('.background-receipts',manifest['officialRequestId']),wire(manifest))
            self.store.write(self.store._path('backgrounds',manifest['sha256']+'.json'),wire(manifest))
            return manifest
        result=make(1,None,'Legacy · 픽셀 보정')
        original=make(2,'background_cinematic_source','Legacy · 시네마틱 원본')
        draft=make(3,'background_pixel_generate','Legacy · 픽셀 생성본')
        untouched,_=self.create(4)
        self.store.migrate_background_layout()
        h=result['sha256']
        cmd={'operationId':'workflow.task.'+'0'*64,
             'target':{'root':BACKGROUND_DELETE_ROOT,'path':h,'kind':'directory'},
             'expected':{'sourceRequestId':parent}}
        rejected={**cmd,'expected':{'sourceRequestId':untouched['officialRequestId']}}
        from single_target_delete import PinnedDeleteRejected
        with self.assertRaises(PinnedDeleteRejected):self.store.remove_background_file(rejected)
        self.assertEqual(len(self.store.background_catalog()['itemIds']),4)
        ack=self.store.remove_background_file(cmd)
        self.assertEqual(ack,self.store.remove_background_file(cmd))
        self.assertEqual(self.store.background_catalog()['itemIds'],[untouched['sha256']])
        archived=list((self.root/'backgrounds'/'.versions').glob('*/target'))
        self.assertEqual(len(archived),1)
        self.assertEqual({f.name for f in archived[0].iterdir()},{m['sha256'] for m in (result,original,draft)})
        leaf={**cmd,'operationId':'workflow.task.'+'5'*64,'target':{**cmd['target'],'kind':'file','path':h+'.json'}}
        self.assertTrue(self.store.remove_background_file(leaf)['targetAbsent'])

    def test_one_directory_command_archives_modern_family_but_not_reference(self):
        reference,_=self.create(4)
        self.store.migrate_background_layout()
        parent='request.official.'+'1'*64
        def make(salt,variant,key,source):
            raw=fixture.png(salt,2560,1440)
            manifest={'schemaVersion':'ngs.background-source-result.v2','projectId':'binari',
                'officialRequestId':parent if key is None else 'request.official.'+hashlib.sha256(wire([parent,key])).hexdigest(),
                'parentRequestId':parent,'variant':variant,'sourceSha256':source['sha256'],'title':'Modern fixture',
                'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'width':2560,'height':1440}
            packet={'manifest':manifest,'base64':base64.b64encode(raw).decode(),'claimStamp':1}
            self.assertEqual(self.store.cinematic_source_generate(packet,background=True),manifest)
            return manifest,packet
        original,_=make(1,'original','background_original',reference)
        spirit,_=make(2,'spiritual','background_spiritual',original)
        draft,_=make(3,'pixel-draft','background_pixel_generate',original)
        pixel,packet=make(5,'pixel',None,draft)
        cmd={'operationId':'workflow.task.'+'0'*64,
             'target':{'root':BACKGROUND_DELETE_ROOT,'path':pixel['sha256'],'kind':'directory'},
             'expected':{'sourceRequestId':parent}}
        self.assertTrue(self.store.remove_background_file(cmd)['targetAbsent'])
        self.assertEqual(self.store.background_catalog()['itemIds'],[reference['sha256']])
        archived=list((self.root/'backgrounds'/'.versions').glob('*/target'))
        self.assertEqual(len(archived),1)
        self.assertEqual({f.name for f in archived[0].iterdir()},{m['sha256'] for m in (original,spirit,draft,pixel)})
        from server import Conflict
        with self.assertRaises((ValueError,Conflict)):
            self.store.cinematic_source_generate(packet,background=True)
