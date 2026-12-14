from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from migrate_map_storage import stage

class MapMigrationTest(unittest.TestCase):
    def test_nested_parts_and_separate_workspace_preserve_bytes(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            old=root/'cinematics'
            oid='request.official.'+'a'*64
            values={f'maps/{oid}/1.json':b'map',
                    f'maps/{oid}/1.start.json':b'part',
                    'map-start/placement.json':b'placement',
                    'map-start/images/map.png':b'image',
                    'map-start/ritual-assembly.json':b'ritual'}
            for name,raw in values.items():
                src=old/name;src.parent.mkdir(parents=True,exist_ok=True);src.write_bytes(raw)
            dst=root/'pending'
            self.assertEqual(stage(old,dst),4)
            self.assertEqual((dst/oid/'map-start/1.start.json').read_bytes(),b'part')
            self.assertEqual((dst/'start-map-workspace/map-start/images/map.png').read_bytes(),b'image')
            self.assertFalse((dst/'start-map-workspace/map-start/ritual-assembly.json').exists())
            self.assertTrue(all((old/name).read_bytes()==raw for name,raw in values.items()))
            with self.assertRaises(FileExistsError):stage(old,dst)
