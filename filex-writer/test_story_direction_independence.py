from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from media_store import CinematicProjectStore
from project_data_service.workflow_cinematic_project import source_result
from story_store import call, remove_story_folder, STORY_DELETE_ROOT, story_path
from test_story_design_lifecycle import ident, pin, row
from test_workflow_native_media_http import image

class StoryDirectionIndependence(TestCase):
    def test_independent_dialogue_and_direction_survive_removal_of_generation_sources(self):
        with TemporaryDirectory() as temp:
            cinema=Path(temp)/'cinematics';cinema.mkdir()
            store=CinematicProjectStore(cinema)
            def publish(value):return call(store,'publish',{'expected':None,'state':value})
            story=publish(row('a','첫 이야기'))
            chapter=publish({**row('b','첫 챕터'),'design':{'kind':'chapter','story':pin(story),'chapter':None}})
            dialogue=publish({**row('c','잔잔한 대사'),'design':{'kind':'dialogue','story':pin(story),'chapter':pin(chapter)},
                               'references':[{**pin(chapter),'kind':'chapter'}]})
            raw=image(24,24,12)
            base={'schemaVersion':'ngs.cinematic-source-result.v1','projectId':'binari','title':'같은 이름',
                  'sha256':sha256(raw).hexdigest(),'bytes':len(raw),'width':24,'height':24,
                  'storyOwnerId':story['storyId'],'storyDirection':{'storyId':chapter['storyId'],'revision':1,'beatIds':['opening']}}
            def publish_image(oid,**overrides):
                return store.cinematic_source_generate({'manifest':{**base,'officialRequestId':oid,**overrides},
                    'base64':b64encode(raw).decode(),'claimStamp':42})
            with self.assertRaises(ValueError):
                publish_image(ident('d'),storyOwnerId=ident('f'))
            a=publish_image(ident('d'))
            b=publish_image(ident('e'))
            self.assertEqual(publish_image(ident('d')),a)
            for artifact in (a,b):
                oid=artifact['officialRequestId']
                self.assertEqual(source_result(artifact,oid,artifact['title']),f'binari/stories/directions/{oid}/metadata.json')
                self.assertEqual(story_path(store,'directions',oid,'source.png').read_bytes(),raw)
            self.assertFalse((cinema/'scenes').exists())
            for source in (chapter,story):
                operation={'operationId':'workflow.task.'+sha256(source['storyId'].encode()).hexdigest(),
                           'target':{'root':STORY_DELETE_ROOT,'path':source['storyId'],'kind':'directory'},
                           'expected':{k:source[k] for k in ('revision','officialRequestId')}}
                self.assertTrue(remove_story_folder(store,operation)['targetAbsent'])
            self.assertEqual(call(store,'result',{k:dialogue[k] for k in ('revision','officialRequestId','storyId')}),dialogue)
            self.assertEqual(store.cinematic_source_result({'officialRequestId':ident('d')}),a)
            self.assertEqual(store.cinematic_source_reconcile({'officialRequestId':ident('e'),'claimStamp':42}),{'state':'published','manifest':b})
            with self.assertRaises(ValueError):
                publish_image(ident('f'))
