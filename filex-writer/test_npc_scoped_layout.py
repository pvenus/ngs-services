import tempfile,unittest
from pathlib import Path
from fenced_store import ScopedNPCStore
from npc_store import NPC_PREFIX,encoded
from server import Conflict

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

    def test_snapshot_follows_catalog_and_indexed_documents_without_opening_independent_media(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve()
            store=ScopedNPCStore(root)
            catalog={'characterOrder':['npc.source','npc.second']}
            store.write(root/'meta'/'content.json',encoded(catalog))
            meta={'id':'npc.source','planningCategoryOrder':['overview'],'poseViewKeys':['idle/portrait/ne']}
            store.write(root/'npc.source'/'metadata.json',encoded(meta))
            store.write(root/'npc.second'/'metadata.json',encoded({'id':'npc.second'}))
            store.write(root/'npc.source'/'planning'/'overview.json',encoded({'id':'overview','content':'fixture'}))
            store.write(root/'npc.source'/'pose-views'/'idle'/'portrait'/'ne.json',encoded({'fixture':True}))
            native='npc.source/animation-sequences/idle/walk/ne.json'
            store.write(root/native,encoded({'fixture':True}))
            extras=('npc.source/i2v-animations/fixture/metadata.json',
                    'npc.source/spritesheets/fixture/ne/pixel/metadata.json',
                    'npc.source/planning/not-indexed.json','npc.unindexed/metadata.json')
            for rel in extras:store.write(root/rel,b'not a JSON document')
            snapshot=store.documents_snapshot()
            self.assertEqual(set(snapshot['documents']),{'metadata.json','npc.source/metadata.json','npc.second/metadata.json',
                'npc.source/planning/overview.json','npc.source/pose-views/idle/portrait/ne.json',native})
            self.assertEqual(set(store.documents_unlocked('npc.second')),{'metadata.json','npc.second/metadata.json'})
            for rel in extras:
                store.write(root/rel,b'changed separately')
            self.assertEqual(store.documents_snapshot()['sourceVersion'],snapshot['sourceVersion'])
            store.write(root/'npc.source'/'planning'/'overview.json',encoded({'id':'overview','content':'changed'}))
            self.assertNotEqual(store.documents_snapshot()['sourceVersion'],snapshot['sourceVersion'])

    def test_refuses_write_reads_until_old_physical_catalog_is_moved(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve()
            (root/'metadata.json').write_text('{}')
            with self.assertRaisesRegex(Conflict,'catalog layout cutover pending'):
                ScopedNPCStore(root).documents_snapshot()

    def test_two_owner_preparations_do_not_hold_catalog_lock(self):
        import hashlib, threading
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as folder:
            store=ScopedNPCStore(Path(folder))
            barrier=threading.Barrier(2)
            def work(owner):
                payload=owner.encode()
                sha=hashlib.sha256(payload).hexdigest()
                with store.owner_preparation(owner):
                    store.stage_workflow_assets({sha+'.png':payload})
                    # Both independent preparations must finish before either publishes.
                    barrier.wait(timeout=3)
                    with store.lock():
                        store.commit_owned(None,None,{owner+'/assets/frame.png':payload})
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs=[pool.submit(work,owner) for owner in ('character.a','character.b')]
                for job in jobs:job.result(timeout=8)
            for owner in ('character.a','character.b'):
                self.assertEqual(store.safe(owner+'/assets/frame.png').read_bytes(),owner.encode())
            self.assertFalse(store.safe('.owned-tx.json').exists())

    def test_interruption_after_atomic_rename_recovers_without_stage_file(self):
        import hashlib
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);store=ScopedNPCStore(root)
            owner='character.a';raw=b'scoped bytes';sha=hashlib.sha256(raw).hexdigest()
            dest=owner+'/assets/frame.png'
            apply=store.publish_prepared_file
            def interrupted(source,target):
                apply(source,target)
                raise OSError('interrupted')
            with store.owner_preparation(owner):
                store.stage_workflow_assets({sha+'.png':raw})
                with store.lock(), patch.object(store,'publish_prepared_file',interrupted):
                    with self.assertRaisesRegex(OSError,'interrupted'):
                        store.commit_owned(None,None,{dest:raw,'metadata.json':b'{"version":1}'})
            self.assertTrue(store.safe('.owned-tx.json').exists())
            self.assertEqual(store.safe(dest).read_bytes(),raw)
            with ScopedNPCStore(root).lock():pass
            self.assertFalse(store.safe('.owned-tx.json').exists())
            self.assertEqual(store.safe('metadata.json').read_bytes(),b'{"version":1}')
