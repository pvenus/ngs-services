import unittest

from workflow_decision_service.service import WorkflowDecisionService


class RetiredAssemblyPropRegistryTests(unittest.TestCase):
    def test_authoring_is_absent_from_the_live_registry(self):
        registry=WorkflowDecisionService().registry_snapshot()[0]
        self.assertFalse(any(k.startswith('prop.assembly.') for k in registry['requestTypes']))
        self.assertFalse(any(a['id'].startswith('prop.assembly.') for a in registry['actions']))
        self.assertIn('story.generate',registry['requestTypes'])
