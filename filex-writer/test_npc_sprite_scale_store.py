import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from npc_i2v_store import SCALE_FILES as FILES, SCALE_TIERS as TIERS, scale_commit as commit, scale_write_asset as write_asset


class TestStore:
    def write(self, file, data):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)


from test_npc_spritesheet_http import png

def fixture_png(size):
    return png(b'\x09\x14\x33\xff',size,size)


class ScaleStoreTest(unittest.TestCase):
    def test_partial_is_not_published_and_exact_replay_is_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage, public = Path(tmp) / '.pending', Path(tmp) / 'quarter'
            store = TestStore()
            levels = []
            for scale in TIERS:
                frame = 256 * scale
                files = {}
                for name in FILES:
                    data = fixture_png(1024 if name == 'preview' else frame)
                    digest = hashlib.sha256(data).hexdigest()
                    info = {'sha256': digest, 'bytes': len(data)}
                    files[name] = info
                    if (scale, name) != (8, 'frame-15'):
                        write_asset(store, stage, public, scale=scale, name=name, digest=digest, content=data)
                levels.append({'scale': scale, 'width': frame, 'height': frame, 'preview': files['preview'],
                               'frames': [files[f'frame-{i}'] for i in range(16)]})
            artifact = {'columns': 4, 'rows': 4, 'frameCount': 16, 'sourceWidth': 1024,
                        'sourceHeight': 1024, 'scaleLevels': levels}
            record = {'artifacts': {'quarter': artifact}}
            ser = lambda data: json.dumps(data).encode()
            with self.assertRaisesRegex(ValueError, 'MISSING'):
                commit(store, stage, public, record, ser)
            self.assertFalse(public.exists())
            png = fixture_png(2048)
            digest = hashlib.sha256(png).hexdigest()
            write_asset(store, stage, public, scale=8, name='frame-15', digest=digest, content=png)
            commit(store, stage, public, record, ser)
            self.assertEqual(len(list(public.glob('scales/*/*.png'))), 68)
            self.assertFalse(stage.exists())
            commit(store, stage, public, record, ser)
            with self.assertRaisesRegex(ValueError, 'PUBLISHED_CONFLICT'):
                commit(store, stage, public, {**record, 'unexpected': True}, ser)
            write_asset(store, stage, public, scale=8, name='frame-15', digest=digest, content=png)
            self.assertFalse(stage.exists())
            with self.assertRaisesRegex(ValueError, 'ADDRESS'):
                write_asset(store, stage, public, scale=16, name='frame-15', digest=digest, content=png)
            with self.assertRaisesRegex(ValueError, 'ADDRESS'):
                write_asset(store, stage, public, scale=8, name='../frame-15', digest=digest, content=png)


if __name__ == '__main__':
    unittest.main()
