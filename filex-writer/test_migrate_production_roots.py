import unittest,tempfile
from pathlib import Path
from migrate_production_roots import migrate,ROOTS

class ProductionRootMigration(unittest.TestCase):
    def test_exact_roots_move_bytes_and_preserve_other_domains(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()
            files=['metadata.json','.revisions/3.json','meta/content.json','.requests/history.json']
            for old,new in ROOTS.items():
                (root/new).mkdir()
                for f in files:
                    p=root/old/f;p.parent.mkdir(parents=True,exist_ok=True)
                    p.write_text(f'{old}:{f}')
            sibling=root/'cinematics/maps/live';sibling.parent.mkdir();sibling.write_text('unrelated')
            self.assertEqual(len(list(migrate(root,apply=False))),3)
            self.assertTrue((root/'ui/titles').exists())
            self.assertEqual(len(list(migrate(root,apply=True))),3)
            self.assertEqual(list(migrate(root,apply=True)),[])
            for old,new in ROOTS.items():
                self.assertFalse((root/old).exists())
                for f in files:self.assertEqual((root/new/f).read_text(),f'{old}:{f}')
            self.assertEqual(sibling.read_text(),'unrelated')

    def test_conflict_and_pending_abort_before_any_move(self):
        for kind in ('collision','pending','symlink'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as d:
                root=Path(d).resolve()
                (root/'ui/titles').mkdir(parents=True)
                (root/'cinematics/assemblies').mkdir(parents=True)
                if kind=='collision':
                    (root/'assemblies').mkdir()
                    (root/'assemblies/item').touch()
                elif kind=='pending':
                    (root/'cinematics/assemblies/.catalog-txn.json').touch()
                else:
                    (root/'cinematics/assemblies/link').symlink_to(root/'ui/titles')
                with self.assertRaises(ValueError):list(migrate(root,apply=True))
                self.assertTrue((root/'ui/titles').is_dir())
                self.assertFalse((root/'titles').exists())
