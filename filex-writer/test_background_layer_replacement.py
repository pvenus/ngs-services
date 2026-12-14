"""Selected-only detail replacements against a real canonical test store."""
import base64
import json
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

import background_layer_store as layers
from media_store import CinematicProjectStore
from server import Conflict
from test_background_layer_workflow_http import png


class BackgroundLayerReplacement(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cinematics=Path(temp.name).resolve()/'cinematics'
        cinematics.mkdir()
        self.store=CinematicProjectStore(cinematics)
        self.base='background.layers.'+'a'*64
        self.detail='background.layers.'+'b'*64
        self.original='request.official.'+'a'*64
        self.initial='request.official.'+'b'*64
        self.replacement='request.official.'+'c'*64
        md='# '+layers.MASTER_TITLES[layers.MASTER]+'\nPin'
        self.pin={'categoryId':layers.MASTER,'sha256':layers.sha(md.encode()),'markdown':md}
        for p in (self.original,self.initial,self.replacement):
            layers.call(self.store,'pin',{'officialRequestId':p,'design':self.pin})
        base_data={name:png(i,role in ('middle','near')) for i,(name,role) in enumerate(
            [('original','original'),*layers.WHOLE_SPLIT_SLOTS])}
        for i,(name,role) in enumerate([('original','original'),*layers.WHOLE_SPLIT_SLOTS]):
            self.image(self.original,self.base,i,name,role,base_data[name],
                       layers.sha(base_data['original']) if i else None)
        self.publish(self.original,self.base,layers.WHOLE_SPLIT_SLOTS)
        self.reference={'bundleId':self.base,'officialRequestId':self.original,'sha256':layers.sha(base_data['original'])}
        self.base_data=base_data
        self.image(self.initial,self.detail,0,'original','original',base_data['original'],None)
        for i,name,role in (*layers.REPLACEMENT_SLOTS['far'],*layers.REPLACEMENT_SLOTS['props']):
            img=png(10+i,i!=1) if i!=3 else self.atlas(9)
            self.image(self.initial,self.detail,i,name,role,img,layers.sha(base_data['far' if i<3 else 'whole-props']),
                       splitReference=self.reference,splitGroup='detail-prop-sheet')
        self.first=self.publish(self.initial,self.detail,layers.SPLIT_SLOTS['detail-prop-sheet'],
                                reference=self.reference,depthGroup='detail-prop-sheet')
        self.old_head=self.save_layout(self.first)

    def test_prop_reference_accepts_only_the_current_published_set_original(self):
        packet={**self.reference,'revision':1}
        result=layers.call(self.store,'prop-reference',packet)
        self.assertEqual(base64.b64decode(result['base64']),self.base_data['original'])
        for other in ({'revision':2},{'officialRequestId':self.initial},
                      {'sha256':layers.sha(self.base_data['far'])}):
            with self.assertRaises(FileNotFoundError):
                layers.call(self.store,'prop-reference',{**packet,**other})

    def test_direction_reference_composites_only_the_pinned_published_set(self):
        from background_layer_png import decode_adaptive_pixels
        hashes=[layers.sha(self.base_data[name]) for name in ('far','whole-ground','whole-props')]
        packet={**self.reference,'revision':1,'sha256':layers.hash_parts(hashes)}
        result=layers.call(self.store,'direction-reference',packet)
        image=base64.b64decode(result['base64'])
        self.assertEqual(result['sourceSha256'],packet['sha256'])
        self.assertEqual(result['sha256'],layers.sha(image))
        self.assertNotIn(result['sha256'],hashes)
        w,h,rgba=decode_adaptive_pixels(image)
        self.assertEqual((w,h),(2560,1440))
        self.assertEqual(rgba[0][:4],decode_adaptive_pixels(self.base_data['whole-props'])[2][0][:4])
        self.assertEqual(rgba[0][4:8],decode_adaptive_pixels(self.base_data['far'])[2][0][4:8])
        self.assertLessEqual(len(image),5*1024*1024)
        for change in ({'revision':2},{'officialRequestId':self.initial},{'sha256':self.reference['sha256']},
                       {'sha256':hashes[1]},{'sha256':layers.hash_parts(hashes[::-1])},
                       {'bundleId':self.detail,'officialRequestId':self.initial,'sha256':self.first['assets'][1]['sha256']}):
            with self.assertRaises(FileNotFoundError):
                layers.call(self.store,'direction-reference',{**packet,**change})

    @staticmethod
    def atlas(variant):
        w,h=2560,1440
        def chunk(kind,raw):
            return struct.pack('>I',len(raw))+kind+raw+struct.pack('>I',zlib.crc32(kind+raw))
        z=bytes(4); color=bytes([100+variant,30,78,255])
        top=b'\0'+z*300+color*1400+z*(w-1700)
        bottom=b'\0'+z*180+color*(500-variant)+z*(720+variant)+color*560+z*(w-1960)
        blank=b'\0'+z*w
        rows=blank*160+top*(420-variant)+blank*(240+variant)+bottom*(500-variant)+blank*(120+variant)
        return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))+chunk(
            b'IDAT',zlib.compress(rows))+chunk(b'IEND',b'')

    def image(self,parent,bid,i,name,role,raw,original,**extra):
        slot={'parentId':parent,'bundleId':bid,'index':i,'id':name,'role':role,
              'originalSha256':original,'masterSha256':self.pin['sha256'],**extra}
        return layers.call(self.store,'publish',{'slot':slot,'base64':base64.b64encode(raw).decode('ascii')})

    def publish(self,parent,bid,set_layers,revision=0,**extra):
        return layers.call(self.store,'set',self.packet(parent,bid,set_layers,revision,**extra))

    def packet(self,parent,bid,set_layers,revision,**extra):
        return {'parentId':parent,'bundleId':bid,'expectedRevision':revision,'title':'fixture','scene':'fixture scene',
                'layers':[{'id':name,'role':role,'direction':f'separate {name}'} for name,role in set_layers],
                'publishedAt':100,**extra}

    def save_layout(self,row):
        by_id={a['id']:a for a in [*row['assets'],*row['placementAssets']]}
        assets=[dict(id=name,sourceBundleId=self.detail,sha256=by_id[name]['sha256'],x=i+4,y=i+5,scale=110,visible=i!=2)
                for i,name in enumerate(('sky','distant-scenery','whole-ground',*layers.REPLACEMENT_PROPS))]
        assets[3]['heightBand']={'start':9,'end':55,'left':30,'right':90}
        return layers.placement_call(self.store,'metadata-update',{'bundleId':self.detail,'expected':
           {'revision':1,'officialRequestId':self.initial}, 'officialRequestId':'request.official.'+'d'*64,
           'content':{'canvas':{'width':2560,'height':1440},'assets':assets,
               'actorPerspective':{'start':{'height':100,'scale':100},'end':{'height':900,'scale':55}},'collisionOverrides':{
               'clearances':[{'x':64,'y':128,'width':60,'height':70,'angle':35}],
               'extra':[{'x':45,'y':90,'width':100,'height':160}]}}})

    def test_latest_placement_stays_single_file_and_replayable(self):
        old=self.old_head
        hit=layers.placement_call(self.store,'revision',{'bundleId':self.detail,'revision':old['revision']})
        self.assertEqual(hit,old)
        self.assertFalse(self.store.layout_path(layers.placement_receipt_path(self.detail,old['revision'])).exists())
        data={**old['content'],'assets':[dict(a) for a in old['content']['assets']]}
        data['assets'][0]['x']+=1
        packet={'bundleId':self.detail,'expected':{'revision':old['revision'],'officialRequestId':old['officialRequestId']},
            'officialRequestId':'request.official.'+'f'*64,'content':data}
        latest=layers.placement_call(self.store,'metadata-update',packet)
        self.assertEqual(latest,layers.placement_call(self.store,'metadata-update',packet))
        self.assertEqual(latest['revision'],old['revision']+1)
        self.assertEqual(layers.load(self.store,layers.placement_receipt_path(self.detail)),latest)
        self.assertFalse(self.store.layout_path(layers.placement_receipt_path(self.detail,latest['revision'])).exists())
        with self.assertRaises(FileNotFoundError):
            layers.placement_call(self.store,'revision',{'bundleId':self.detail,'revision':old['revision']})

    def prepare(self,section,names=None):
        required=layers.REPLACEMENT_SLOTS[section]
        for i,name,role in required:
            if names and name not in names:continue
            img=png(20+i,i!=1) if i!=3 else self.atlas(28)
            self.image(self.replacement,self.detail,i,name,role,img,
                layers.sha(self.base_data['far' if i<3 else 'whole-props']),**{
                'splitReference':self.reference,'splitGroup':'detail-prop-sheet','replaceSection':section})
        return self.packet(self.replacement,self.detail,[(a,b) for _,a,b in required],1,
                           reference=self.reference,depthGroup='detail-prop-sheet',replaceSection=section)

    def exists(self,d):
        return self.store.layout_path(layers.asset_path(self.detail,d)).exists()

    def check_layout(self,result):
        head=layers.load(self.store,layers.placement_receipt_path(self.detail))
        self.assertEqual(head['source']['officialRequestId'],self.replacement)
        self.assertEqual(head['source']['sha256'],layers.sha(layers.wire(result)))
        self.assertEqual(head['revision'],3)
        self.assertEqual(head['content']['collisionOverrides'], self.old_head['content']['collisionOverrides'])
        self.assertEqual(head['content']['actorPerspective'], self.old_head['content']['actorPerspective'])
        for old,new in zip(self.old_head['content']['assets'],head['content']['assets']):
            self.assertEqual({k:v for k,v in old.items() if k!='sha256'},{k:v for k,v in new.items() if k!='sha256'})
            self.assertTrue(self.exists(new['sha256']))
        self.assertIsNone(layers.load(self.store,layers.placement_receipt_path(self.detail,2)))

    def test_far_replaces_two_selected_receipts_and_keeps_props_ground_and_layout(self):
        packet=self.prepare('far')
        row=layers.call(self.store,'set',packet)
        self.assertEqual(row['assets'][0],self.first['assets'][0])
        self.assertEqual(row['assets'][3],self.first['assets'][3])
        self.assertEqual(row['placementAssets'],self.first['placementAssets'])
        self.assertEqual(row['revision'],2)
        self.assertEqual(layers.call(self.store,'set',packet),row)
        for asset in self.first['assets'][1:3]:
            self.assertFalse(self.exists(asset['sha256']))
        for i,name,_ in layers.REPLACEMENT_SLOTS['far']:
            self.assertIsNone(layers.load(self.store,layers.slot_path({
                'bundleId':self.detail,'parentId':self.initial,'index':i,'id':name})))
        self.check_layout(row)

    def test_props_replaces_atlas_and_pieces_and_keeps_far_and_ground(self):
        packet=self.prepare('props')
        row=layers.call(self.store,'set',packet)
        self.assertEqual(row['assets'][:3],self.first['assets'][:3])
        self.assertEqual(row['placementAssets'][0],self.first['placementAssets'][0])
        for asset in [self.first['assets'][3],*self.first['placementAssets'][1:]]:
            self.assertFalse(self.exists(asset['sha256']))
        self.assertFalse(self.store.layout_path(layers.replacement_pending_path(self.detail)).exists())
        self.check_layout(row)

    def test_partial_and_stale_replacement_keep_active_assets(self):
        packet=self.prepare('far',{'sky'})
        with self.assertRaises(FileNotFoundError):
            layers.call(self.store,'set',packet)
        for asset in self.first['assets']:
            self.assertTrue(self.exists(asset['sha256']))
        self.assertEqual(layers.load(self.store,layers.placement_receipt_path(self.detail)),self.old_head)
        packet={**self.prepare('far'),'expectedRevision':2}
        with self.assertRaisesRegex(Conflict,'BACKGROUND_LAYER_REVISION_CONFLICT'):
            layers.call(self.store,'set',packet)

    def test_resume_after_head_switch_does_not_acknowledge_until_retired(self):
        packet=self.prepare('far')
        with patch.object(layers,'_retire_replaced_files',side_effect=OSError('fixture')):
            with self.assertRaisesRegex(OSError,'fixture'):
                layers.call(self.store,'set',packet)
        self.assertTrue(self.exists(self.first['assets'][1]['sha256']))
        self.assertTrue(self.store.layout_path(layers.replacement_pending_path(self.detail)).exists())
        row=layers.call(self.store,'set',packet)
        self.assertFalse(self.exists(self.first['assets'][1]['sha256']))
        self.check_layout(row)

    def test_successive_sections_retire_their_original_receipts(self):
        first=layers.call(self.store,'set',self.prepare('far'))
        self.replacement='request.official.'+'e'*64
        layers.call(self.store,'pin',{'officialRequestId':self.replacement,'design':self.pin})
        packet={**self.prepare('props'),'expectedRevision':2}
        row=layers.call(self.store,'set',packet)
        self.assertEqual(row['assets'][1:3],first['assets'][1:3])
        self.assertIsNone(layers.load(self.store,layers.slot_path({
            'bundleId':self.detail,'parentId':self.initial,'index':3,'id':'prop-sheet'})))
        self.assertIsNotNone(layers.load(self.store,layers.slot_path({
            'bundleId':self.detail,'parentId':self.initial,'index':0,'id':'original'})))
        self.assertEqual(layers.load(self.store,layers.placement_receipt_path(self.detail))['revision'],4)
