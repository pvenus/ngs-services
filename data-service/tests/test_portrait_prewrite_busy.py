from contextlib import contextmanager
import io
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from project_data_service.filex_cas_transport import FilexCASTransport, PortraitPrewriteBusy
from project_data_service.workflow_named_portrait import PROD_RPC, portrait_filex_call

class PortraitPrewriteBusyTests(unittest.TestCase):
    def test_only_exact_prewrite_lock_failure_is_retried(self):
        tx=object.__new__(FilexCASTransport)
        tx.endpoint='http://127.0.0.1:8030'
        tx.writer_scope=None
        tx.token='fixture'
        tx.op=unittest.mock.Mock()
        for body,kind in [(b'{"error":"FILEX_WRITE_BUSY"}',PortraitPrewriteBusy),
                          (b'{"error":"STORAGE_FAILURE"}',ValueError),
                          (b'{"error":"FILEX_WRITE_BUSY","extra":true}',ValueError)]:
            tx.op.open.side_effect=HTTPError(tx.endpoint,503,'test',{},io.BytesIO(body))
            with self.assertRaises(kind) as raised:tx.call('POST',PROD_RPC,{})
            self.assertIs(type(raised.exception),kind)

    def test_keeps_identical_packet_and_bounds_retry(self):
        tx=unittest.mock.Mock()
        packet={'artifact': {'sha256':'fixture'}}
        @contextmanager
        def factory():
            yield tx
        with patch('project_data_service.workflow_named_portrait.time.sleep') as pause:
            tx.call.side_effect=[PortraitPrewriteBusy(),PortraitPrewriteBusy(),{'ok':True}]
            self.assertEqual(portrait_filex_call(factory,PROD_RPC,packet),{'ok':True})
            self.assertEqual(pause.call_count,2)
            self.assertTrue(all(c.args[2] is packet for c in tx.call.call_args_list))
            tx.call.reset_mock()
            pause.reset_mock()
            tx.call.side_effect=ValueError('FILEX_CAS_HTTP_503')
            with self.assertRaises(ValueError):portrait_filex_call(factory,PROD_RPC,packet)
            self.assertEqual(tx.call.call_count,1)
            pause.assert_not_called()
            tx.call.reset_mock()
            tx.call.side_effect=PortraitPrewriteBusy()
            with self.assertRaises(PortraitPrewriteBusy):portrait_filex_call(factory,PROD_RPC,packet)
            self.assertEqual(tx.call.call_count,6)

if __name__=='__main__':
    unittest.main()
