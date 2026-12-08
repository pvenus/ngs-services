"""Completed historical multi-tier sheets remain readable; no public write path."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from npc_i2v_store import SCALE_FILES, SCALE_TIERS, scale_verify_levels
from test_npc_spritesheet_http import png


class PublishedScaleStoreTest(unittest.TestCase):
    def test_historical_manifest_keeps_all_68_asset_pins(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            levels=[]
            for scale in SCALE_TIERS:
                frame_size=256*scale
                frame=png(b'\x09\x14\x33\xff',frame_size,frame_size)
                preview=png(b'\x02\x04\x05\xff',1024,1024)
                tier=folder/'scales'/str(scale)
                tier.mkdir(parents=True)
                files={}
                for name in SCALE_FILES:
                    data=preview if name=='preview' else frame
                    digest=hashlib.sha256(data).hexdigest()
                    files[name]={'sha256':digest,'bytes':len(data)}
                    (tier/f'{name}-{digest}.png').write_bytes(data)
                levels.append({'scale':scale,'width':frame_size,'height':frame_size,'preview':files['preview'],
                               'frames':[files[f'frame-{i}'] for i in range(16)]})
            artifact={'columns':4,'rows':4,'frameCount':16,'sourceWidth':1024,'sourceHeight':1024,'scaleLevels':levels}
            scale_verify_levels(folder,artifact)
            self.assertEqual(len(list(folder.glob('scales/*/*.png'))),68)
            (folder/'scales'/'8'/('frame-15-'+levels[-1]['frames'][-1]['sha256']+'.png')).unlink()
            with self.assertRaisesRegex(ValueError,'MISSING'):
                scale_verify_levels(folder,artifact)
