import unittest

from workflow_decision_service.service import SelectionError, WorkflowDecisionService


class NamedPortraitRegistryTests(unittest.TestCase):
    def test_keyless_request_selects_one_image_and_rejects_injected_key(self):
        service=WorkflowDecisionService()
        request={'schemaVersion':'ngs.npc-portrait-add.v4','projectId':'binari',
                 'npcId':'npc.fixture','name':'표시 이름','requirements':'시선을 바꿉니다.'}
        payload={'mode':'single','requestType':'npc.portrait.add','request':request}
        result=service.select_workflow(payload)
        self.assertEqual(len(result['stages']),1)
        self.assertEqual(result['stages'][0]['id'],'npc.portrait.direct-center')
        self.assertEqual(len(result['invocations']),1)
        with self.assertRaisesRegex(SelectionError,'NPC_NAMED_PORTRAIT_REQUEST_INVALID'):
            service.select_workflow({**payload,'request':{**request,'key':'from-client'}})
        legacy={**request,'schemaVersion':'ngs.npc-portrait-add.v3','key':'legacy'}
        self.assertEqual(service.select_workflow({**payload,'request':legacy})['stages'][0]['id'],'npc.portrait.direct-center')
