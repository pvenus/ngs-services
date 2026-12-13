"""Variation source is a publication-time dependency, never a lifetime pin."""
from base64 import b64encode
from hashlib import sha256
from unittest import TestCase
from tempfile import TemporaryDirectory
from pathlib import Path
from media_store import CinematicProjectStore
from server import Conflict
from story_store import call, remove_story_direction, remove_story_folder, STORY_DELETE_ROOT, story_path
from test_story_design_lifecycle import ident, pin, row
from test_workflow_native_media_http import image

class StoryDirectionVariation(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory()))/'cinematics';root.mkdir()
        self.store=CinematicProjectStore(root)
        self.owner=call(self.store,'publish',{'expected':None,'state':row('a','선대')})
        self.chapter=call(self.store,'publish',{'expected':None,'state':{
            **row('b','첫 챕터'),'design':{'kind':'chapter','story':pin(self.owner),'chapter':None}}})
        self.original=image(48,24,12)
        self.edited=image(48,24,13)
        self.source=self.save(self.original,ident('c'))
        self.basis={'kind':'story-direction','officialRequestId':ident('c'),'storyOwnerId':self.owner['storyId'],'sha256':self.source['sha256']}

    def save(self,raw,oid,basis=None,pin_change=None):
        chapter={'storyId':self.chapter['storyId'],'revision':1,'beatIds':['opening']}
        return self.store.cinematic_source_generate({
           'manifest':{'schemaVersion':'ngs.cinematic-source-result.v1','projectId':'binari','title':'태항아리',
              'officialRequestId':oid,'sha256':sha256(raw).hexdigest(),'bytes':len(raw),'width':48,'height':24,
              'storyOwnerId':self.owner['storyId'],'storyDirection':pin_change or chapter},
           'base64':b64encode(raw).decode(),'claimStamp':22,**({'directionBasis':basis} if basis else {})})

    def remove_direction(self,manifest):
        oid=manifest['officialRequestId']
        return remove_story_direction(self.store,{'operationId':'workflow.task.'+sha256(oid.encode()).hexdigest(),
            'target':{'root':STORY_DELETE_ROOT,'path':self.owner['storyId']+'/directions/'+oid,'kind':'directory'},
            'expected':{'officialRequestId':oid,'sha256':manifest['sha256']}})

    def test_source_deleted_after_variant_keeps_variant_readable_and_removable(self):
        # Old chapter metadata need not remain live; the published basis already
        # proves the exact old chapter and beat used in this frame.
        chapter=self.chapter
        remove_story_folder(self.store,{'operationId':'workflow.task.'+'1'*64,
            'target':{'root':STORY_DELETE_ROOT,'path':chapter['storyId'],'kind':'directory'},
            'expected':{k:chapter[k] for k in ('officialRequestId','revision')}})
        with self.assertRaises(ValueError):self.save(self.edited,ident('d'))
        result=self.save(self.edited,ident('d'),self.basis)
        self.assertNotEqual(result['sha256'],self.source['sha256'])
        self.assertEqual(result['storyDirection'],self.source['storyDirection'])
        archive=self.remove_direction(self.source)
        self.assertTrue(archive['targetAbsent'])
        self.assertEqual(self.store.cinematic_source_result({'officialRequestId':ident('d')}),result)
        self.assertEqual(story_path(self.store,self.owner['storyId'],'directions',ident('d'),'source.png').read_bytes(),self.edited)
        with self.assertRaisesRegex(Conflict,'edit source retired'):self.save(self.edited,ident('e'),self.basis)
        self.assertTrue(self.remove_direction(result)['targetAbsent'])

    def test_deleting_variation_leaves_original_and_checks_wrong_scope(self):
        for basis in ({**self.basis,'sha256':'0'*64},{**self.basis,'storyOwnerId':ident('f')}):
            with self.assertRaises(ValueError):self.save(self.edited,ident('d'),basis)
        with self.assertRaises(ValueError):
            self.save(self.edited,ident('d'),self.basis,{**self.source['storyDirection'],'revision':2})
        with self.assertRaises(ValueError):self.save(self.original,ident('d'),self.basis)
        result=self.save(self.edited,ident('d'),self.basis)
        self.assertTrue(self.remove_direction(result)['targetAbsent'])
        self.assertEqual(self.store.cinematic_source_result({'officialRequestId':ident('c')}),self.source)
