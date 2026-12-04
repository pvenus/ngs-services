import json
import os
from pathlib import Path
import tempfile
import unittest
from media_store import CinematicProjectStore, sha, wire

class BackgroundCreationOrder(unittest.TestCase):
    def test_backfill_pins_existing_times_and_updates_only_membership(self):
        with tempfile.TemporaryDirectory() as folder:
            r=Path(folder).resolve()
            store=CinematicProjectStore(r)
            catalog={'schemaVersion':'ngs.background-folder-catalog.v1','itemIds':[],'entries':{}}
            def item(h,stamp):
                p=store.layout_path('backgrounds/'+h+'/source.json')
                store.write(p,wire({'example':h}))
                os.utime(p,ns=(stamp*1_000_000,stamp*1_000_000))
                catalog['entries'][h]={'sha256':sha(p.read_bytes())}
                catalog['itemIds']=sorted(catalog['entries'])
                return p
            older='a'*64;newer='b'*64
            old=item(older,1700000000123);item(newer,1700000060456)
            store.write(store.layout_path(store.BACKGROUND_INDEX),wire(catalog))
            store.refresh_background_creation_order()
            out=store.layout_path(store.BACKGROUND_ORDER)
            rows=json.loads(out.read_bytes())['entries']
            self.assertEqual(rows[older]['publishedAtMs'],1700000000123)
            self.assertEqual(rows[newer]['publishedAtMs'],1700000060456)
            os.utime(old,None)
            catalog['entries'].pop(newer);catalog['itemIds']=sorted(catalog['entries'])
            store.write(store.layout_path(store.BACKGROUND_INDEX),wire(catalog))
            store.refresh_background_creation_order()
            self.assertEqual(json.loads(out.read_bytes())['entries'],{older:rows[older]})
