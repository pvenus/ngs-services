import base64
import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import patch
from project_data_service.workflow_cinematic import CinematicConflict, Denied
from project_data_service.workflow_cinematic_project import SOURCE, WorkflowCinematicProject, validate_input
from project_data_service.story_contract import empty_bindings

OID = 'request.official.'+'1'*64
NPC = 'npc.seojin'
RAW = b'\x89PNG\r\n\x1a\n'+b'x'*40
SHA = hashlib.sha256(RAW).hexdigest()
BEATS = [{'id':bid,'kind':'direction','roleId':None,'text':'','direction':'The water ripples.'} for bid in ('one','two')]
NPC_REC = {'id':NPC,'name':'서진','portraitSets':{'representative':{'portraitAssetId':SHA+'.png'}},'portraits':[{'assetId':SHA+'.png'}]}
STORY = {'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':OID,'officialRequestId':OID,
         'revision':1,'title':'우물','intent':'Test scene','script':{'roles':[],'beats':BEATS},'bindings':empty_bindings()}

class Reader:
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def get(self,path,limit):
        if path.endswith('portrait.png'):return RAW
        return json.dumps(STORY if '/stories/' in path else NPC_REC).encode()

class PropEnvironmentReferenceTest(unittest.TestCase):
    def test_prop_loads_only_exact_published_environment_image(self):
        from types import SimpleNamespace
        from project_data_service.workflow_prop_stage import RealPropAuthority, ReferenceChanged
        auth=object.__new__(RealPropAuthority)
        auth.planner=SimpleNamespace(claim=None)
        p={'backgroundSha256':SHA}
        content=base64.b64encode(RAW).decode('ascii')
        with patch.object(WorkflowCinematicProject,'scene_reference',return_value={'sha256':SHA,'base64':content}) as read:
            self.assertEqual(auth.reference_artifact(p),{'pin':p,'assetId':SHA+'.png','sha256':SHA,'base64':content})
            read.assert_called_once_with(SHA)
        with patch.object(WorkflowCinematicProject,'scene_reference',return_value={'sha256':SHA,'base64':'eA=='}):
            with self.assertRaises(ReferenceChanged):auth.reference_artifact(p)
        with patch.object(WorkflowCinematicProject,'scene_reference',side_effect=FileNotFoundError('archived')):
            with self.assertRaises(ReferenceChanged):auth.reference_artifact(p)

class ReferencesTest(unittest.TestCase):
    def setUp(self):
        self.obj=WorkflowCinematicProject(None,SOURCE,source_reader=Reader)
        self.pin={'backgroundSha256':SHA,'characters':[{'npcId':NPC,'portraitSha256':SHA}],
                  'story':{'storyId':OID,'revision':1,'beatIds':['two']}}

    def test_legacy_and_exact_contract(self):
        old={'title':'Test','prompt':'Stage the shot.'}
        self.assertEqual(validate_input(SOURCE,old),old)
        self.assertEqual(validate_input(SOURCE,{**old,'references':self.pin})['references'],self.pin)
        with self.assertRaises(Denied):
            validate_input(SOURCE,{**old,'references':{**self.pin,'characters':self.pin['characters']*2}})

    def test_published_identity_story_selection_and_revision(self):
        data=base64.b64encode(RAW).decode()
        with patch.object(self.obj,'scene_reference',return_value={'sha256':SHA,'base64':data}),patch(
            'project_data_service.workflow_cinematic_project.WorkflowStory.npc_context',
            return_value=[{'npcId':NPC,'profile':{'name':'서진'},'overview':'조심스럽게 움직인다.'}]):
            ctx=self.obj.source_reference_context(self.pin)
            self.assertEqual([(x['kind'],x['sha256']) for x in ctx['images']],[('background',SHA),('character',SHA)])
            self.assertEqual(ctx['story']['beats'],BEATS[1:])
            self.assertIn('조심스럽게',ctx['characters'][0]['planning'])
            with self.assertRaisesRegex(CinematicConflict,'CINEMATIC_STORY_REFERENCE_REVISION'):
                self.obj.source_reference_context({**self.pin,'story':{**self.pin['story'],'revision':2}})
            with self.assertRaisesRegex(CinematicConflict,'CINEMATIC_NPC_PORTRAIT_REFERENCE'):
                self.obj.source_reference_context({**self.pin,'characters':[{'npcId':NPC,'portraitSha256':'f'*64}]})
