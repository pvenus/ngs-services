import json
import unittest
from workflow_decision_service.service import WorkflowDecisionService,SelectionError

class ActorWorkflowRegistration(unittest.TestCase):
 def test_generation_and_metadata_update_are_distinct_single_document_contracts(self):
  service=WorkflowDecisionService()
  registry,source=service.registry_snapshot()
  assert source['sha256']
  settings={'name':'서진','npcId':'npc.seojin','tts':None,'motions':[]}
  for mode,n in [('generate',1),('update',0)]:
   t='actor.'+mode
   aid='request.official.'+'a'*64
   specific={'intent':'장면 설명'} if n else {'actorId':aid,'expectedRevision':1,'expectedOfficialRequestId':aid,'characterNotes':'수정 설명'}
   p={'schemaVersion':f'ngs.actor-{mode}.v1','projectId':'binari','settings':settings,**specific}
   selected=service.select_workflow({'requestType':t,'mode':'single','request':p})
   self.assertEqual([(x['id'],x['workerId']) for x in selected['stages']],[(t,'document')])
   self.assertEqual(next(x for x in registry['actions'] if x['id']==t)['modelCalls'],n)
   with self.assertRaises(SelectionError):
    service.select_workflow({'requestType':t,'mode':'single','request':{**p,'settings':{**settings,'tts':{'id':'../bad','sha256':'c'*64}}}})
