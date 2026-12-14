from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from project_data_service.workflow_concept_category import CategoryWorkflow, Rejected


class ConceptStageTests(unittest.TestCase):
    def test_stage_persists_and_replays_only_exact_markdown(self):
        with TemporaryDirectory() as temp:
            def open_stage():
                workflow = CategoryWorkflow.__new__(CategoryWorkflow)
                workflow.stage_path = Path(temp) / 'private.sqlite3'
                return workflow
            artifact = {'content':'# Markdown','expectedSourceSha256':'a'*64}
            ref = open_stage().stage('upstream',artifact=artifact)
            self.assertEqual(open_stage().stage('upstream',artifact=artifact),ref)
            self.assertEqual(open_stage().stage('upstream',ref=ref),artifact)
            for bad in ({'artifact':{'content':'bad'}},{'ref':'invalid'}):
                with self.assertRaises(Rejected):
                    open_stage().stage('upstream',**bad)
