import tempfile,unittest
from pathlib import Path
from fenced_store import ScopedNPCStore
from npc_store import NPC_PREFIX,encoded

class ScopedNpcLayout(unittest.TestCase):
    def test_new_catalog_has_exact_legacy_logical_projection_and_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve()
            store=ScopedNPCStore(root)
            catalog={'characterOrder':['npc'],'generationEpoch':'fixture'}
            store.write(root/'meta'/'content.json',encoded(catalog))
            store.write(root/'npc'/'metadata.json',encoded({'id':'npc'}))
            self.assertFalse((root/'metadata.json').exists())
            self.assertEqual(store.path(NPC_PREFIX+'metadata.json'),root/'meta'/'content.json')
            self.assertEqual(store.safe('metadata.json'),root/'meta'/'content.json')
            self.assertEqual(store.documents_snapshot()['documents'],{'metadata.json':catalog,'npc/metadata.json':{'id':'npc'}})
            self.assertTrue((root/'.locks'/'meta.lock').is_file())
            self.assertFalse((root/'.writer.lock').exists())
