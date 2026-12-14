import base64
import json
import errno
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import media_store as store_module
import test_cinematic_sequence_http as fixture
from media_store import CinematicProjectStore,CinematicTargetDelete,wire,sha,ROOT
from server import Conflict

def oid(char):
    return 'request.official.'+char*64

class CinematicFolderCatalog(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve();self.store=CinematicProjectStore(self.root)
        raw=fixture.png(201);self.source=sha(raw)
        meta={'schemaVersion':'ngs.cinematic-source-result.v1','projectId':'binari','officialRequestId':oid('b'),
              'title':'Test source','sha256':self.source,'bytes':len(raw),'width':128,'height':128}
        self.store.write(self.root/'sources'/(self.source+'.png'),raw)
        self.store.write(self.root/'sources'/(self.source+'.json'),wire(meta))

    def sequence(self,id):
        raw=fixture.png(7);body=self.store
        frames=[]
        for i in range(45):
            row={'index':i,'sha256':sha(raw),'bytes':len(raw)};frames.append(row)
            body.cinematic_sequence_frame({'officialRequestId':id,'frame':{**row,'base64':base64.b64encode(raw).decode()}})
        manifest={'schemaVersion':'ngs.cinematic-sequence-result.v1','projectId':'binari','officialRequestId':id,
            'sourceSha256':self.source,'width':128,'height':128,'masterFps':24,'frameCount':45,'frames':frames,'playback':fixture.PLAYBACK}
        self.assertEqual(body.cinematic_sequence_publish({'manifest':manifest}),manifest)
        return manifest

    def test_live_frame_keeps_manifest_hash_while_archived_frame_moves_off_replica(self):
        kept=self.sequence(oid('c'));gone=self.sequence(oid('d'))
        remove={'officialRequestId':oid('e'),'sequenceIds':[gone['officialRequestId']]}
        self.store.cinematic_sequences_archive(remove)
        self.assertTrue((self.root/'sequences'/gone['officialRequestId']).is_dir())
        self.assertEqual(self.store.migrate_layout(dry_run=True)['archivedFolders'],1)
        self.assertIsNone(self.store.folder_catalog())
        summary=self.store.migrate_layout()
        self.assertEqual(summary['movedSources'],1);self.assertEqual(summary['movedSequences'],1)
        self.assertEqual(self.store.cinematic_sequences_archive_result(remove),remove)
        self.assertTrue((self.root/'scenes'/self.source/'source.png').is_file())
        self.assertEqual(self.store.cinematic_sequence_result({'officialRequestId':kept['officialRequestId']}),kept)
        self.assertFalse((self.root/'sequences').exists())
        self.assertEqual(len(list((self.root/'.versions').glob('*/target/frames/*.png'))),45)
        self.assertEqual(self.store.folder_catalog()['archiveSequenceIds'],[gone['officialRequestId']])
        with self.assertRaises(FileNotFoundError):self.store.cinematic_sequence_result({'officialRequestId':gone['officialRequestId']})
        future=self.sequence(oid('f'))
        path='scenes/'+self.source+'/sequences/'+future['officialRequestId']
        command={'operationId':'workflow.task.'+'a'*64,'target':{'root':ROOT,'path':path,'kind':'directory'},
                 'expected':{'sourceSha256':self.source,'sequenceId':future['officialRequestId']}}
        receipt=CinematicTargetDelete(self.store).remove(command)
        self.assertEqual(CinematicTargetDelete(self.store).remove(command),receipt)
        self.assertEqual(len(list((self.root/'.versions').glob('*/target/frames/*.png'))),90)
        self.assertNotIn(future['officialRequestId'],self.store.folder_catalog()['sequenceLocations'])
        self.assertFalse((self.root/'scene-index').exists())

    def test_layout_rolls_forward_after_moves_before_final_catalog(self):
        kept=self.sequence(oid('c'))
        with patch.object(self.store,'publish_catalog',side_effect=OSError('crash before index')):
            with self.assertRaisesRegex(OSError,'crash before index'):self.store.migrate_layout()
        self.assertTrue((self.root/self.store.SCENE_JOURNAL).exists())
        new=CinematicProjectStore(self.root)
        self.assertEqual(new.cinematic_sequence_result({'officialRequestId':kept['officialRequestId']}),kept)
        self.assertIn(kept['officialRequestId'],new.folder_catalog()['sequenceLocations'])
        self.assertFalse((self.root/self.store.SCENE_JOURNAL).exists())

    def test_cutover_keeps_assets_receipts_writes_and_delete_bound_to_the_same_scene(self):
        from scene_root_migration import migrate
        cinema=self.root/'project'/'cinematics'
        cinema.mkdir(parents=True)
        (self.root/'sources').rename(cinema/'sources')
        self.root=cinema;self.store=CinematicProjectStore(cinema)
        original=self.sequence(oid('c'))
        self.store.migrate_layout()
        before=cinema/'scenes'
        after=cinema.parent/'scenes'
        # OPS provisions the host source before it may bind-mount the scope.
        after.mkdir()
        self.assertEqual(self.store.scene_root(),before)
        plan=migrate(self.store)
        self.assertEqual(plan['scenes'],1)
        self.assertTrue(before.is_dir());self.assertEqual(list(after.iterdir()),[])
        self.assertEqual(migrate(self.store,apply=True),plan)
        self.assertFalse(before.exists())
        self.assertTrue((after/self.source/'source.png').is_file())
        self.assertEqual(migrate(self.store,apply=True)['alreadyMoved'],True)
        self.assertEqual(self.store.cinematic_sequence_result({'officialRequestId':oid('c')}),original)
        rename=os.rename
        def mounted_rename(src,dst):
            if Path(src).is_relative_to(after)!=Path(dst).is_relative_to(after):
                raise OSError(errno.EXDEV,'separately scoped Docker binds')
            return rename(src,dst)
        with patch.object(store_module.os,'rename',side_effect=mounted_rename):
            self.sequence(oid('d'))
            def box(kind,data):return struct.pack('>I4s',len(data)+8,kind)+data
            movie=box(b'ftyp',b'isom0000')+box(b'mdat',b'A')+box(b'moov',b'B')
            clip={'schemaVersion':'ngs.cinematic-result.v1','projectId':'binari',
                'officialRequestId':oid('e'),'sourceSha256':self.source,'sha256':sha(movie),'bytes':len(movie),
                'mimeType':'video/mp4','width':128,'height':128,'fps':24,'frameCount':45}
            self.assertEqual(self.store.cinematic_publish({'manifest':clip,'base64':base64.b64encode(movie).decode()}),clip)
            self.assertEqual(self.store.cinematic_result({'officialRequestId':oid('e')}),clip)
            self.assertTrue((after/self.source/'sequences'/oid('d')/'manifest.json').is_file())
            command={'operationId':'workflow.task.'+'a'*64,
                     'target':{'root':ROOT,'path':'scenes/'+self.source+'/sequences/'+oid('d'),'kind':'directory'},
                     'expected':{'sourceSha256':self.source,'sequenceId':oid('d')}}
            receipt=CinematicTargetDelete(self.store).remove(command)
            self.assertEqual(CinematicTargetDelete(self.store).remove(command),receipt)
            self.assertFalse((after/self.source/'sequences'/oid('d')).exists())
            self.assertEqual(len(list((after/'.versions').glob('*/target/frames/*.png'))),45)
