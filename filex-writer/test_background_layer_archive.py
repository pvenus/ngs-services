import tempfile,unittest
from pathlib import Path
from background_layer_store import CATALOG,CATALOG_SCHEMA,archive_path,call,dump,hash_parts
from media_store import CinematicProjectStore
from server import Conflict

class ArchiveTest(unittest.TestCase):
    def test_quarantines_only_partial_set_and_refuses_late_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=CinematicProjectStore(tmp)
            oid='request.official.'+'a'*64
            bundle='background.layers.'+hash_parts(['background.layer.workflow',oid])
            data={'parentId':oid,'bundleId':bundle}
            untouched=store.layout_path('background-layer-sets/unrelated.png')
            untouched.parent.mkdir()
            untouched.write_bytes(b'neighbour')
            src='background-layer-sets/'+bundle+'/a.png'
            store.write(store.layout_path(src),b'fixture')
            proof=call(store,'archive',data)
            self.assertEqual(call(store,'archive',data),proof)
            self.assertFalse(store.layout_path(src).exists())
            self.assertEqual(untouched.read_bytes(),b'neighbour')
            self.assertEqual(store.layout_path(archive_path(oid)+'/target/a.png').read_bytes(),b'fixture')
            with self.assertRaisesRegex(Conflict,'CANCELLED'):call(store,'set',data)

    def test_does_not_archive_catalogued_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=CinematicProjectStore(tmp)
            oid='request.official.'+'a'*64
            bundle='background.layers.'+hash_parts(['background.layer.workflow',oid])
            dump(store,CATALOG,{'schemaVersion':CATALOG_SCHEMA,'itemIds':[bundle],'entries':{bundle:{}}})
            with self.assertRaisesRegex(Conflict,'ALREADY_PUBLISHED'):call(store,'archive',{'parentId':oid,'bundleId':bundle})
