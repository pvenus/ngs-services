import base64
import contextlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

import assembly_prop_store as props
from background_layer_store import sha


def rgba_png(*,sheet=False,bad_gutter=False):
    def chunk(t,v):
        return struct.pack('>I',len(v))+t+v+struct.pack('>I',zlib.crc32(t+v))
    def visible(x):
        return 40<=x<120 or sheet and 200<=x<280 or bad_gutter and x==160
    pixels=b'\x00'+b''.join(bytes((80,50,20,255 if visible(x) else 0)) for x in range(320))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',320,320,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(pixels*320))+chunk(b'IEND',b'')


class Store:
    def __init__(self,root):self.root=Path(root)
    def lock(self):return contextlib.nullcontext()
    def layout_path(self,path):return self.root/path
    def _read(self,path,maximum):
        raw=path.read_bytes()
        assert len(raw)<=maximum
        return raw
    def write(self,path,raw):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(raw)


class AssemblyPropStoreTests(unittest.TestCase):
    def test_published_near_reference_draft_order_and_verified_sheet(self):
        with tempfile.TemporaryDirectory() as root:
            store=Store(root)
            item='prop.assembly.'+'a'*64
            parent='request.official.'+'b'*64
            near='background.layers.'+'d'*64
            tone=rgba_png()
            reference={'itemId':near,'revision':3,'artifactKind':'near-01','sha256':sha(tone)}
            source={'id':near,'revision':3,'assets':[{'id':'near-01','sha256':sha(tone)}]}
            raw=json.dumps(source).encode()
            store.write(store.layout_path(f'{props.BG}/{near}/source.json'),raw)
            store.write(store.layout_path(f'{props.BG}/{near}/{sha(tone)}.png'),tone)
            store.write(store.layout_path(props.BG_CAT),json.dumps({'entries':{near:{'sha256':sha(raw),'revision':3}}}).encode())
            self.assertEqual(base64.b64decode(props.call(store,'reference',reference)['base64']),tone)
            with self.assertRaises(FileNotFoundError):
                props.call(store,'reference',{**reference,'revision':2})
            master='# 조립 프랍 디자인 설계\n\n## Guide'
            master_sha=sha(master.encode())
            props.call(store,'pin',{'officialRequestId':parent,'design':{'categoryId':props.MASTER,'markdown':master,'sha256':master_sha}})
            metadata={'name':'한옥 지붕','propKind':'roof','requirements':'측면과 사선면','reference':reference,'publishedAt':3,'expectedRevision':0}
            target={'bundleId':item,'parentId':parent,'metadata':metadata}
            start={**target,'index':0,'id':'original','role':'original','originalSha256':None,'masterSha256':master_sha}
            end={**start,'index':1,'id':'sprite-sheet','role':'sprite-sheet','originalSha256':sha(tone)}
            def publish(slot,png):
                return props.call(store,'publish',{'slot':slot,'base64':base64.b64encode(png).decode()})['receipt']
            with self.assertRaises(FileNotFoundError):
                publish(end,rgba_png(sheet=True))
            self.assertEqual(publish(start,tone)['sha256'],sha(tone))
            self.assertEqual(props.read_head(store,item)['status'],'saving')
            with self.assertRaises(FileNotFoundError):
                props.call(store,'set',target)
            with self.assertRaises(ValueError):
                publish(end,rgba_png(sheet=True,bad_gutter=True))
            with self.assertRaises(ValueError):
                publish({**end,'originalSha256':'0'*64},rgba_png(sheet=True))
            final_image=publish(end,rgba_png(sheet=True))
            final=props.call(store,'set',target)
            self.assertEqual([a['role'] for a in final['assets']],['original','sprite-sheet'])
            self.assertEqual(final['assets'][1]['sha256'],final_image['sha256'])
            self.assertEqual(final['status'],'published')
            self.assertEqual(props.call(store,'set',target),final)
            self.assertEqual(props.read_head(store,item),final)
