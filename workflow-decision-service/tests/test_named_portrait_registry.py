import unittest

from workflow_decision_service.service import SelectionError, WorkflowDecisionService


class NamedPortraitRegistryTests(unittest.TestCase):
    def test_keyless_request_selects_one_image_and_rejects_injected_key(self):
        service=WorkflowDecisionService()
        request={'schemaVersion':'ngs.npc-portrait-add','projectId':'binari',
                 'npcId':'npc.fixture','name':'표시 이름','requirements':'시선을 바꿉니다.'}
        payload={'mode':'single','requestType':'npc.portrait.add','request':request}
        result=service.select_workflow(payload)
        self.assertEqual(len(result['stages']),1)
        self.assertEqual(result['stages'][0]['id'],'npc.portrait.direct-center')
        self.assertEqual(len(result['invocations']),1)
        with self.assertRaisesRegex(SelectionError,'NPC_NAMED_PORTRAIT_REQUEST_INVALID'):
            service.select_workflow({**payload,'request':{**request,'key':'from-client'}})
        legacy={**request,'schemaVersion':'ngs.npc-portrait-add.v3','key':'legacy'}
        with self.assertRaises(SelectionError):service.select_workflow({**payload,'request':legacy})

    def test_direction_repair_uses_the_current_six_stage_branch(self):
        root='npc.portrait.regenerate-direction'
        request={'schemaVersion':'ngs.npc-portrait-regenerate-direction','projectId':'binari','npcId':'npc.fixture',
                 'portrait':{'sourceId':'standard-idle','sourceSha256':'a'*64,'officialRequestId':'request.official.'+'b'*64},
                 'target':{'direction':'n','sha256':'c'*64}}
        service=WorkflowDecisionService()
        result=service.select_workflow({'mode':'aggregate','requestType':root,'request':request})
        stages={stage['id'].removeprefix(root+'.'):stage for stage in result['stages']}
        self.assertEqual(set(stages),{'original','quarter','pixel-source','pixel','sprite-quarter','sprite-pixel'})
        for name in ('sprite-quarter','sprite-pixel'):
            self.assertEqual(stages[name]['workerId'],'postprocess')
            self.assertEqual(stages[name]['dependsOn'],[root+'.original'])
        with self.assertRaises(SelectionError):
            service.select_workflow({'mode':'aggregate','requestType':root,'request':{**request,'requirements':'override'}})
