import unittest
from types import SimpleNamespace
from project_data_service.workflow_npc_i2v import CAP, PATH, WorkflowNpcI2v, serve

class I2vHttp(unittest.TestCase):
    def test_real_i2v_http_dispatch_accepts_i2v_service(self):
        flow = WorkflowNpcI2v(None)
        flow.ready = lambda: True
        h = SimpleNamespace(server=SimpleNamespace(workflow_npc_i2v=flow, server_port=8030),
            path=PATH, client_address=('127.0.0.1', 10101), command='GET',
            headers=SimpleNamespace(get_all=lambda _:['127.0.0.1:8030'], get=lambda _: None),
            respond=lambda status, payload:(status,payload))
        self.assertEqual(serve(h),(200,{'enabled':True,'schemaVersion':CAP}))
        h.server.workflow_npc_i2v=object()
        self.assertEqual(serve(h)[0],404)
