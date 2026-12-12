"""Exact design dependencies and recoverable Story folder deletion."""
import hashlib,json
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from media_store import CinematicProjectStore
from single_target_delete import PinnedDeleteRejected
from story_store import call,remove_story_folder,STORY_DELETE_ROOT
from project_data_service.workflow_story import WorkflowStory
from project_data_service.assembly_contract import content

def ident(n):return 'request.official.'+n*64
def row(n,title):
    sid=ident(n)
    return {'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':sid,'officialRequestId':sid,
            'revision':1,'title':title,'intent':'다음 이야기','script':{'roles':[{'id':'hero','label':'명선','description':'선대'}],
                'beats':[{'id':'opening','kind':'direction','roleId':None,'text':'','direction':'## 첫 장면\n문턱에 선 사람.'}]},
            'bindings':{'actors':[],'tts':[],'cinematics':[]}}
def pin(v):return {'id':v['storyId'],'revision':v['revision'],'officialRequestId':v['officialRequestId']}

class StoryDesignLifecycle(TestCase):
    def test_ordered_typed_references_and_pins(self):
        with TemporaryDirectory() as temp:
            cinematics=Path(temp)/'cinematics';cinematics.mkdir()
            store=CinematicProjectStore(cinematics)
            publish=lambda v:call(store,'publish',{'expected':None,'state':v})
            main=publish(row('a','메인'))
            chapter=publish({**row('b','챕터'),'design':{'kind':'chapter','story':pin(main),'chapter':None}})
            refs=[{**pin(chapter),'kind':'chapter'},{**pin(main),'kind':'story'}]
            nextrow=publish({**row('c','후속'),'references':refs})
            owner=object.__new__(WorkflowStory)
            owner.storage=lambda op,body,**kwargs:call(store,op,body)
            self.assertEqual([x['title'] for x in owner.ordered_references(refs)],['챕터','메인'])
            self.assertEqual(nextrow['references'],refs)
            def command(v):
                return {'operationId':'workflow.task.'+hashlib.sha256(v['storyId'].encode()).hexdigest(),
                        'target':{'root':STORY_DELETE_ROOT,'path':v['storyId'],'kind':'directory'},
                        'expected':{k:v[k] for k in ('revision','officialRequestId')}}
            with self.assertRaises(PinnedDeleteRejected):remove_story_folder(store,command(main))
            with self.assertRaises(PinnedDeleteRejected):remove_story_folder(store,command(chapter))
            for item in [nextrow,chapter,main]:
                removed=remove_story_folder(store,command(item))
                self.assertEqual(removed,remove_story_folder(store,command(item)))
                self.assertFalse((Path(temp)/'stories'/item['storyId']).exists())
            with self.assertRaises(Exception):publish(main)

    def test_explicit_detach_without_an_outro_is_valid(self):
        assembly={'title':'굿상','mapId':ident('a'),'puzzles':[],'storyFlow':None,'outro':None,'cinematicTransitions':[]}
        self.assertTrue(content(assembly))
        self.assertFalse(content({k:v for k,v in assembly.items() if k!='storyFlow'}))
