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

    def test_even_reservation_alone_cannot_open_workflow_publication(self):
        from unittest.mock import patch
        gateway = object.__new__(FilexCASTransport)
        with patch('project_data_service.filex_cas_transport.require_filex_publish_handoff'):
            for path in ('/v1/workflow/background-layers/publish',
                         '/v1/workflow/future-single-artifact/publish',
                         '/v1/workflow/future-single-artifact/alternate-write'):
                with self.subTest(path=path):
                    with self.assertRaisesRegex(ValueError, '^WORKFLOW_FRAMEWORK_PUBLICATION_REQUIRED$'):
                        gateway.call('POST',path,{})

    def test_layer_operations_cannot_be_started_as_standalone_pds_commands(self):
        from project_data_service.workflow_background_layers import WorkflowBackgroundLayers
        layer = object.__new__(WorkflowBackgroundLayers)
        for op in ('read','publish','pin','result','set','archive'):
            with self.subTest(op=op):
                with self.assertRaisesRegex(ValueError,'^WORKFLOW_FRAMEWORK_ENTRY_REQUIRED$'):
                    layer.operate(op,{})

    def test_new_compatibility_handlers_and_duplicate_paths_fail_admission(self):
        from project_data_service.workflow_framework import Registry,Route
        from project_data_service.workflow_registry import workflows
        route=Route('example','POST','EXAMPLE',limit=16,action=lambda service,payload:None)
        with self.assertRaisesRegex(ValueError,'WORKFLOW_LEGACY_PATH_FROZEN'):
            Registry([],[(('/future-ad-hoc',),lambda handler:None)])
        with self.assertRaisesRegex(ValueError,'WORKFLOW_HTTP_ROUTE_DUPLICATE'):
            Registry([(('/a',),route),(('/a',),route)])
        self.assertGreater(len(workflows()._routes),190)

    def test_framework_uses_only_the_configured_writer_and_revokes_it(self):
        from contextlib import contextmanager
        from email.message import Message
        from io import BytesIO
        from types import SimpleNamespace
        from unittest.mock import patch
        from project_data_service.workflow_framework import Artifact,Registry,Route,require_registered_artifact_writer
        expected='/v1/workflow/fixture/publish'
        other='/v1/workflow/other/publish'
        events=[]
        @contextmanager
        def claim(obj,payload):
            events.append('claim')
            yield {'taskId':'fixture'},payload['value']
        def validate(obj,payload,binding):
            events.append('validate')
            with self.assertRaisesRegex(ValueError,'WORKFLOW_FRAMEWORK_PUBLICATION_REQUIRED'):
                require_registered_artifact_writer('POST',expected)
            return binding
        def write(obj,payload):
            events.append('write')
            with self.assertRaisesRegex(ValueError,'WORKFLOW_FRAMEWORK_PUBLICATION_REQUIRED'):
                require_registered_artifact_writer('POST',other)
            require_registered_artifact_writer('POST',expected)
            return {'ok':payload}
        def verify(obj,prepared,receipt):
            events.append('verify')
            with self.assertRaisesRegex(ValueError,'WORKFLOW_FRAMEWORK_PUBLICATION_REQUIRED'):
                require_registered_artifact_writer('POST',expected)
            return receipt
        def handoff(planner,claim,action):
            events.append('handoff')
            return action()
        service=SimpleNamespace(ready=lambda:True,planner=None)
        host='127.0.0.1';body=b'{"value":42}';headers=Message()
        for k,v in [('Host',host+':8030'),('Content-Type','application/json'),('Content-Length',str(len(body)))]:
            headers[k]=v
        handler=SimpleNamespace(path='/internal/fixture',server=SimpleNamespace(server_port=8030,fixture=service),
            command='POST',client_address=(host,123),headers=headers,rfile=BytesIO(body),
            connection=SimpleNamespace(settimeout=lambda _:None),respond=lambda code,result:events.append((code,result)))
        registry=Registry([(('/internal/fixture',),Route('fixture','POST','FIXTURE',limit=100,
                artifact=Artifact(expected,claim,validate,write,verify)))])
        with patch('project_data_service.workflow_framework.publish_claimed_artifact',side_effect=handoff):
            self.assertTrue(registry.dispatch(handler))
        self.assertEqual(events,['claim','handoff','validate','write','verify',(200,{'ok':42})])
        with self.assertRaisesRegex(ValueError,'WORKFLOW_FRAMEWORK_PUBLICATION_REQUIRED'):
            require_registered_artifact_writer('POST',expected)
