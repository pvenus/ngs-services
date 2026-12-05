"""Any new Filex /publish operation requires the shared lifecycle."""
from unittest import TestCase
from project_data_service.filex_cas_transport import FilexCASTransport


class PublishBoundary(TestCase):
    def test_unregistered_save_cannot_reach_filex(self):
        # Deliberately no endpoint or token: the guard must run before I/O.
        gateway = object.__new__(FilexCASTransport)
        for artifact in ('background-layers', 'future-single-artifact'):
            with self.subTest(artifact=artifact):
                with self.assertRaisesRegex(ValueError, '^WORKFLOW_FILE_SAVE_HANDOFF_REQUIRED$'):
                    gateway.call('POST', f'/v1/workflow/{artifact}/publish', {})
