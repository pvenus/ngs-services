import base64
import json
import struct
import unittest
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory

from fenced_store import ScopedNPCStore
from npc_design_store import call, migrate_legacy, portrait_key, staged
from npc_store import digest,encoded
from ownership_plan import plan
from project_data_service.workflow_npc_design import binding,profile


def image(color,alpha=True):
    def chunk(t,b):return struct.pack('>I',len(b))+t+b+struct.pack('>I',zlib.crc32(t+b))
    w=h=12;rgba=bytes((color,2,3,255));pixel=bytes((color,2,3,0)) if alpha else rgba
    body=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))+chunk(
        b'IDAT',zlib.compress((b'\0'+pixel+rgba*(w-1))*h))+chunk(b'IEND',b'')
    from hashlib import sha256
    return {'sha256':sha256(body).hexdigest(),'base64':base64.b64encode(body).decode()}

def bind(seed,inp):
    oid='request.official.'+seed*64
    return binding(oid,'workflow.task.'+digest([oid,'npc_design_generate']),inp)

class DesignTest(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup)
        self.store=ScopedNPCStore(Path(t.name).resolve())
        self.store.write(self.store.safe('metadata.json'),encoded({'characterOrder':[],'schemaVersion':1,
                         'projectId':'ProjectBS','actId':'act01','masterRevision':1,'storyRevision':1,
                         '_pdsCurrent':{'revision':1}}))
        self.art={'image':image(100,False),'cutout':image(100)}
        self.first=bind('a',{'kind':'original','intent':'이름: 명선\n전신 디자인'})
        self.npc=self.first['npcId']

    def write(self,b,artifact,stamp=1):
        p={'binding':b,'artifact':artifact,'claimStamp':stamp}
        if b['kind']=='original':p['profile']=profile(b)
        return call(self.store,'publish',p)

    def test_framed_reference_commits_exact_subject_with_five_percent_while_raw_is_unchanged(self):
        def art(width,height,x,y,color):
            def chunk(tag,data):
                return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))
            rows=[]
            for yy in range(height):
                row=bytearray(width*4)
                if y<=yy<y+54:
                    row[x*4:(x+72)*4]=bytes((color,25,49,255))*72
                rows.append(b'\0'+row)
            data=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,6,0,0,0))+chunk(
                b'IDAT',zlib.compress(b''.join(rows)))+chunk(b'IEND',b'')
            from hashlib import sha256
            return {'sha256':sha256(data).hexdigest(),'base64':base64.b64encode(data).decode()}
        source=art(110,95,25,12,95)
        framed=art(80,60,4,3,95)
        binding=self.first
        staged(self.store,'raw/publish',{'binding':binding,'artifact':{'image':source},'claimStamp':3})
        packet={'binding':binding,'claimStamp':4,'profile':profile(binding)}
        for wrong in (art(80,60,4,3,96),art(80,60,3,3,95),art(82,60,5,3,95)):
            with self.assertRaises(ValueError):
                staged(self.store,'alpha/publish',{**packet,'artifact':{'image':wrong}})
        staged(self.store,'alpha/publish',{**packet,'artifact':{'image':framed}})
        docs=self.store.documents_unlocked()[self.npc+'/design/metadata.json']
        self.assertEqual(docs['original']['sha256'],source['sha256'])
        locked=docs['variants'][0]
        self.assertEqual(locked['sha256'],framed['sha256'])
        self.assertTrue(locked['locked'])
        self.assertEqual(self.store.safe(self.npc+'/design/original/image.png').read_bytes(),base64.b64decode(source['base64']))
        self.assertEqual(self.store.safe(self.npc+'/design/variants/'+locked['id']+'/image.png').read_bytes(),base64.b64decode(framed['base64']))

    def test_original_variant_portrait_replay_and_readback(self):
        self.assertEqual(call(self.store,'read',{'binding':self.first}),{'source':None})
        base=self.write(self.first,self.art)
        self.assertEqual(self.write(self.first,self.art),base)
        self.assertTrue(base['resultRef'].endswith('/design/metadata.json'))
        body=self.store.documents_unlocked()[self.npc+'/design/metadata.json']
        self.assertEqual(body['original']['name'],'명선')
        self.assertTrue(body['variants'][0]['locked'])
        source={'id':body['variants'][0]['id'],'sha256':self.art['cutout']['sha256']}
        variant=bind('b',{'kind':'variant','intent':'이름: 겨울옷','npcId':self.npc,'source':source})
        p=call(self.store,'read',{'binding':variant})['source']
        self.assertEqual(p,{**source,'base64':self.art['cutout']['base64']})
        v=self.write(variant,{'image':image(108)})
        self.assertEqual(call(self.store,'result',{'binding':variant}),v)
        with self.assertRaises(ValueError):self.write(variant,{'image':image(108,False)})
        updated=self.store.documents_unlocked()[self.npc+'/design/metadata.json']
        source={k:updated['variants'][1][k] for k in ('id','sha256')}
        portrait=bind('c',{'kind':'portrait','intent':'이름: 등 뒤의 바람','npcId':self.npc,'source':source})
        q=self.write(portrait,{'image':image(191)})
        m=self.store.documents_unlocked()[self.npc+'/metadata.json']
        self.assertEqual(m['namedPortraits'][portrait_key(portrait['officialRequestId'])]['name'],'등 뒤의 바람')
        representative=self.store.safe(self.npc+'/assets/portraits/representative/portrait.png')
        self.assertFalse(representative.exists())
        self.assertIsNone(m.get('activePortraitId'))
        choice=bind('9',{'kind':'representative','intent':'대표 지정','npcId':self.npc,
                     'source':{'id':'named-portrait/'+portrait_key(portrait['officialRequestId']),'sha256':image(191)['sha256']}})
        selected=self.write(choice,{'image':image(191)})
        self.assertEqual(self.write(choice,{'image':image(191)}),selected)
        self.assertEqual(call(self.store,'result',{'binding':choice}),selected)
        self.assertEqual(representative.read_bytes(),base64.b64decode(image(191)['base64']))
        self.assertEqual(self.store.documents_unlocked()[self.npc+'/metadata.json']['portraitSets']['representative']['portraitAssetId'],image(191)['sha256']+'.png')
        other=bind('e',{'kind':'portrait','intent':'다른 자세','npcId':self.npc,'source':source})
        self.write(other,{'image':image(192)})
        self.assertEqual(representative.read_bytes(),base64.b64decode(image(191)['base64']))
        self.assertEqual(self.store.documents_unlocked()[self.npc+'/metadata.json']['activePortraitId'],image(191)['sha256']+'.png')
        from server import Conflict
        other_choice=bind('8',{'kind':'representative','intent':'대표 지정','npcId':self.npc,
                      'source':{'id':'named-portrait/'+portrait_key(other['officialRequestId']),'sha256':image(192)['sha256']}})
        with self.assertRaisesRegex(Conflict,'NPC_DESIGN_REPRESENTATIVE_ALREADY_SELECTED'):
            self.write(other_choice,{'image':image(192)})
        self.assertEqual(call(self.store,'reconcile',{'binding':portrait,'claimStamp':3}),{'state':'published','resultRef':q['resultRef']})
        self.assertEqual(self.store.documents_unlocked()[self.npc+'/design/metadata.json'],updated)
        self.store.verify_owner_closure(self.npc,self.store.owner_files(self.npc))

    def test_published_center_as_source_keeps_design_and_existing_portrait_unchanged(self):
        self.write(self.first,self.art)
        prefix=self.npc+'/'
        m=self.store.safe(prefix+'design/metadata.json')
        before=m.read_bytes()
        slot=json.loads(before)['variants'][0]
        portrait=bind('b',{'kind':'portrait','intent':'이름: 기준 초상','npcId':self.npc,
                            'source':{k:slot[k] for k in ('id','sha256')}})
        base=image(118,False)
        packet={'binding':portrait,'claimStamp':2,'artifact':{'image':base}}
        self.assertEqual(staged(self.store,'raw/result',{'binding':portrait}),{'state':'absent'})
        self.assertEqual(staged(self.store,'raw/reconcile',{'binding':portrait,'claimStamp':1}),{'state':'absent_fenced'})
        result=staged(self.store,'raw/publish',packet)
        self.assertEqual(staged(self.store,'raw/publish',packet),result)
        self.assertEqual(staged(self.store,'raw/result',{'binding':portrait}),{'state':'published','resultRef':result['resultRef']})
        self.assertFalse(self.store.safe('.npc-design-raw/'+portrait['officialRequestId'].split('.')[-1]).exists())
        key=portrait_key(portrait['officialRequestId'])
        pinned={'id':'named-portrait/'+key,'sha256':base['sha256']}
        next_portrait=bind('c',{'kind':'portrait','intent':'다른 표정','npcId':self.npc,'source':pinned})
        self.assertEqual(call(self.store,'read',{'binding':next_portrait})['source'],
                         {**pinned,'base64':base['base64']})
        self.write(bind('9',{'kind':'representative','intent':'대표 지정','npcId':self.npc,'source':pinned}),{'image':base})
        standard=bind('d',{'kind':'portrait','intent':'대표를 참조','npcId':self.npc,
                           'source':{**pinned,'id':'portrait/representative/portrait'}})
        self.assertEqual(call(self.store,'read',{'binding':standard})['source']['base64'],base['base64'])
        from server import Conflict
        changed=bind('e',{'kind':'portrait','intent':'잘못된 원본','npcId':self.npc,
                          'source':{**pinned,'sha256':'0'*64}})
        with self.assertRaisesRegex(Conflict,'NPC_DESIGN_SOURCE_CHANGED'):
            call(self.store,'read',{'binding':changed})
        variant=bind('f',{'kind':'variant','intent':'실패해야 함','npcId':self.npc,'source':pinned})
        with self.assertRaises(ValueError):call(self.store,'read',{'binding':variant})
        result=self.write(next_portrait,{'image':image(119)})
        self.assertTrue(result['resultRef'].endswith('/image.png'))
        self.assertEqual(m.read_bytes(),before)
        self.assertEqual(self.store.safe(prefix+'assets/portraits/'+key+'/image.png').read_bytes(),
                         base64.b64decode(base['base64']))
        self.store.verify_owner_closure(self.npc,self.store.owner_files(self.npc))

    def test_import_legacy_preserves_every_old_asset_and_protects_authored_images(self):
        path=self.store.safe('metadata.json');root=json.loads(path.read_bytes())
        legacy='npc.legacy';rid='workflow.task.'+'f'*64;art=image(25)
        aid=art['sha256']+'.png'
        new=profile({**self.first,'npcId':legacy,'name':'기존 인물'})
        new.update(portraitSets={'representative':{'portraitAssetId':aid,'requestId':rid}},
                   portraits=[{'assetId':aid,'label':'원본','sourceRef':rid}],activePortraitId=aid)
        self.store.write(path,encoded({**root,'characterOrder':[legacy]}))
        prefix=legacy+'/'
        entry=prefix+'metadata.json';original=prefix+'assets/portraits/representative/portrait.png'
        self.store.write(self.store.safe(entry),encoded(new))
        self.store.write(self.store.safe(original),base64.b64decode(art['base64']))
        self.store.write(self.store.safe(prefix+'.owned-assets.json'),encoded(plan(legacy,{'metadata.json':new})))
        self.store.write(self.store.safe(self.store.state_path(legacy)),encoded({'state':'active','npcId':legacy,'generationId':'0'*48,'leases':{}}))
        request={'entries':[{'npcId':legacy,'sha256':art['sha256'],'representativeRequestId':rid}],'apply':False}
        pin=bind('d',{'kind':'portrait','intent':'이름: 그대로','npcId':legacy,'source':{'id':'cutout-'+digest(['legacy-representative-cutout',legacy,art['sha256']]),'sha256':art['sha256']}})
        self.assertEqual(call(self.store,'read',{'binding':pin})['source']['base64'],art['base64'])
        self.assertEqual(migrate_legacy(self.store,request)['entries'][0]['status'],'ready')
        self.assertFalse(self.store.safe(prefix+'design/metadata.json').exists())
        applied={**request,'apply':True}
        self.assertEqual(migrate_legacy(self.store,applied)['entries'][0]['status'],'migrated')
        self.assertEqual(migrate_legacy(self.store,applied)['entries'][0]['status'],'preserved')
        self.assertEqual(self.store.safe(entry).read_bytes(),encoded(new))
        self.assertEqual(self.store.safe(original).read_bytes(),base64.b64decode(art['base64']))
        self.store.verify_owner_closure(legacy,self.store.owner_files(legacy))
