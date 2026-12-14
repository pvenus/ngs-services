from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from migrate_background_layer_root import migrate, OLD, NEW


class BackgroundLayerRootMigration(TestCase):
    def test_moves_bytes_and_ids_without_mutating_receipts(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            sub = Path('background.layers.' + 'a' * 64) / 'source.json'
            old, new = root / OLD / sub, root / NEW / sub
            old.parent.mkdir(parents=True)
            old.write_text('{"path":"binari/cinematics/background-layer-sets/historical.json"}')
            original = old.read_bytes()
            self.assertEqual(migrate(root), (OLD, NEW))
            self.assertTrue(old.exists())
            self.assertFalse(new.exists())
            self.assertEqual(migrate(root, apply=True), (OLD, NEW))
            self.assertFalse(old.exists())
            self.assertEqual(new.read_bytes(), original)
            self.assertIsNone(migrate(root))

    def test_refuses_nonempty_destination_and_symlinks(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / OLD).mkdir(parents=True)
            (root / NEW).mkdir()
            existing = root / NEW / 'existing'
            existing.touch()
            with self.assertRaises(ValueError):
                migrate(root, apply=True)
            existing.unlink()
            (root / OLD / 'link').symlink_to(root / NEW, target_is_directory=True)
            with self.assertRaises(ValueError):
                migrate(root)
            self.assertTrue((root / OLD).exists())

    def test_moved_receipt_validates_only_for_its_exact_original_slot(self):
        from background_layer_store import matches_slot_ref, slot_path
        slot={'bundleId':'background.layers.'+'a'*64,'parentId':'request.official.'+'b'*64,'index':1,'id':'original'}
        current='binari/'+slot_path(slot)
        old=current.replace('binari/background-layers/','binari/cinematics/background-layer-sets/',1)
        self.assertTrue(matches_slot_ref(current,slot))
        self.assertTrue(matches_slot_ref(old,slot))
        self.assertFalse(matches_slot_ref(old,{**slot,'index':2}))
