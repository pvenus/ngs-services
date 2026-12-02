import json
import unittest
from workflow_decision_service.service import WorkflowDecisionService,SelectionError

class StoryWorkflowRegistration(unittest.TestCase):
 def test_generation_and_metadata_update_are_distinct_single_document_contracts(self):
  service=WorkflowDecisionService()
  registry,source=service.registry_snapshot()
  assert source['sha256']
  script={'roles':[{'id':'guide','label':'서진','description':'길잡이'}],'beats':[{'id':'entry','kind':'dialogue','roleId':'guide','text':'이쪽입니다.','direction':'차분하게'}]}
  for mode,n in [('generate',1),('update',0),('revise',1)]:
   t='story.'+mode
   aid='request.official.'+'a'*64
   cast=[{**script['roles'][0],'npcId':'npc.seojin'}]
   specific={'title':'첫 장면','intent':'장면 설명','cast':cast} if mode=='generate' else {'storyId':aid,'expectedRevision':1,'expectedOfficialRequestId':aid}
   if mode=='update':specific.update(script=script,bindings={'actors':[],'cinematics':[],'tts':[]})
   if mode=='revise':specific.update(instructions='대답 대신 침묵을 둔다.',cast=cast)
   p={'schemaVersion':f'ngs.story-{mode}.v1','projectId':'binari',**specific}
   selected=service.select_workflow({'requestType':t,'mode':'single','request':p})
   self.assertEqual([(x['id'],x['workerId']) for x in selected['stages']],[(t,'document')])
   self.assertEqual(next(x for x in registry['actions'] if x['id']==t)['modelCalls'],n)
   with self.assertRaises(SelectionError):
    service.select_workflow({'requestType':t,'mode':'single','request':{**p,'unexpected':'not allowed'}})
