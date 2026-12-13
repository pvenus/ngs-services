from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from media_store import CinematicProjectStore
from server import Conflict
from single_target_delete import PinnedDeleteRejected, SingleTargetDelete
from story_store import call, remove_story_direction, remove_story_folder, STORY_DELETE_ROOT, story_path, direction_retirement
from test_story_design_lifecycle import ident,pin,row
from test_workflow_native_media_http import image

class StoryDirectionDelete(TestCase):
    def setUp(self):
        work=self.enterContext(TemporaryDirectory())
        cinema=Path(work)/'cinematics';cinema.mkdir()
        self.store=CinematicProjectStore(cinema)
        self.owner=call(self.store,'publish',{'expected':None,'state':row('a','스토리')})
        self.chapter=call(self.store,'publish',{'expected':None,'state':{**row('b','챕터'),
            'design':{'kind':'chapter','story':pin(self.owner),'chapter':None}}})
        self.raw=image(24,24,12)
        self.a=ident('d');self.b=ident('e')
        self.manifest=self.publish_image(self.a)
        self.publish_image(self.b)
        self.command={'operationId':'workflow.task.'+'1'*64,
            'target':{'root':STORY_DELETE_ROOT,'path':self.owner['storyId']+'/directions/'+self.a,'kind':'directory'},
            'expected':{'officialRequestId':self.a,'sha256':self.manifest['sha256']}}

    def publish_image(self,oid):
        return self.store.cinematic_source_generate({'manifest':{
            'schemaVersion':'ngs.cinematic-source-result.v1','projectId':'binari','title':'같은 이름',
            'sha256':sha256(self.raw).hexdigest(),'bytes':len(self.raw),'width':24,'height':24,
            'storyOwnerId':self.owner['storyId'],'storyDirection':{
                'storyId':self.chapter['storyId'],'revision':1,'beatIds':['opening']},'officialRequestId':oid},
            'base64':b64encode(self.raw).decode(),'claimStamp':42})

    def test_only_one_direction_removed_replayable_and_never_republished(self):
        original=story_path(self.store,self.owner['storyId'],'directions',self.a)
        receipt=remove_story_direction(self.store,self.command)
        self.assertTrue(receipt['targetAbsent'])
        self.assertFalse(original.exists())
        self.assertEqual(remove_story_direction(self.store,self.command),receipt)
        slots=list(story_path(self.store,'.versions').iterdir())
        self.assertEqual(len(slots),1)
        self.assertEqual((slots[0]/'target'/'source.png').read_bytes(),self.raw)
        self.assertTrue(self.store._source_receipt(self.a,direction=True).is_file())
        self.assertEqual(self.store.cinematic_source_result({'officialRequestId':self.b})['sha256'],self.manifest['sha256'])
        self.assertEqual(call(self.store,'result',{k:self.owner[k] for k in ('revision','officialRequestId','storyId')}),self.owner)
        with self.assertRaisesRegex(Conflict,'story direction retired'):self.publish_image(self.a)
        with self.assertRaises(PinnedDeleteRejected):
            remove_story_folder(self.store,{'operationId':self.command['operationId'],
                'target':{'root':STORY_DELETE_ROOT,'path':self.owner['storyId'],'kind':'directory'},
                'expected':{k:self.owner[k] for k in ('revision','officialRequestId')}})

    def test_refuses_different_owner_sha_or_unexpected_media(self):
        bad_paths=[ident('f')+'/directions/'+self.a,self.owner['storyId']+'/chapters/'+self.a,
                   self.owner['storyId']+'/directions/'+self.b,'../directions/'+self.a]
        for path in bad_paths:
            with self.assertRaises(PinnedDeleteRejected):
                remove_story_direction(self.store,self.command|{'target':self.command['target']|{'path':path}})
        with self.assertRaises(PinnedDeleteRejected):
            remove_story_direction(self.store,self.command|{'expected':self.command['expected']|{'sha256':'0'*64}})
        story_path(self.store,self.owner['storyId'],'directions',self.a,'other.txt').write_text('leave alone')
        with self.assertRaises(PinnedDeleteRejected):remove_story_direction(self.store,self.command)
        self.assertFalse(direction_retirement(self.store,self.a).exists())

    def test_retries_interruption_before_archive_move(self):
        with patch.object(SingleTargetDelete,'remove_locked',side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):remove_story_direction(self.store,self.command)
        self.assertTrue(direction_retirement(self.store,self.a).is_file())
        self.assertTrue(remove_story_direction(self.store,self.command)['targetAbsent'])
