import unittest

from workflow_decision_service.service import WorkflowDecisionService
from workflow_decision_service import service


class AssemblyPropRegistryTests(unittest.TestCase):
    def test_real_service_initializes_with_exact_assembly_adapters(self):
        decision=WorkflowDecisionService()
        registry=decision.registry_snapshot()[0]
        stages=['prop.assembly.original','prop.assembly.sprite-sheet']
        for suffix in ('generate','revise'):
            route=registry['requestTypes']['prop.assembly.'+suffix]
            self.assertEqual(route['stageSchemas']['ngs.prop-assembly-'+suffix+'.v1'],stages)
        actions={a['id']:a for a in registry['actions']}
        self.assertEqual(actions[stages[1]]['dependsOn'],[stages[0]])

    def test_wrong_role_stays_refused_by_strict_validator(self):
        registry=WorkflowDecisionService().registry_snapshot()[0]
        action=next(a for a in registry['actions'] if a['id']=='prop.assembly.sprite-sheet')
        action['modelCalls']=2
        with self.assertRaisesRegex(ValueError,'LAYA_ASSEMBLY_PROP_ADAPTER_CONTRACT'):
            service._contract.r.validate_active_registry(registry)
