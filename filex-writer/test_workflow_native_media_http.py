import base64
import hashlib
import json
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import unittest
import tempfile
import os
import zlib
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request,urlopen

import project_data_service.workflow_portrait_representative as portrait
from project_data_service.workflow_native_media import NativeMedia,PREFIX,SCHEMAS
from test_workflow_delete_http import Tests as HttpFixture, digest,encoded
from project_data_service.filex_npc_authority import FilexCurrentNPC
from project_data_service.filex_npc_store import FilexNPCStore
from project_data_service.pds_owned_transport import OwnedNPCTransport
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.http_server import Handler as PDSHandler
from fenced_store import FencedOwnedNPCStore,ScopedNPCStore
from server import handler

ANIM=PREFIX+'animation';FRAMES=PREFIX+'frames'


def image(w,h,value):
    def chunk(kind,data):
        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data))
    raw=(b'\0'+bytes([value,33,56,255])*w)*h
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))
            +chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b''))


def png(value):return image(3,2,value)


def b64(data):return base64.b64encode(data).decode()


class NativeFixture(unittest.TestCase):
    # Seed synthetic already-published artifacts; tests must not construct a
    # new NPC by calling any of the retired planning/preset write routes.
    start=HttpFixture.start
    post=HttpFixture.post
    scoped_seed=False

    def setUp(self):
        selected=bool(getattr(self,'picks',None))
        purpose=('selectedScoped' if selected else 'scoped') if self.scoped_seed else ('selected' if selected else 'legacy')
        corpus=json.loads(Path(__file__).with_name('npc-legacy-media.test-fixture.json').read_bytes())
        seed=corpus['fixtures'][purpose]
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        root=Path(t.name).resolve();files=root/'files';files.mkdir(mode=0o700)
        for rel,(sha,mode) in seed['files'].items():
            entry=Path(rel);self.assertFalse(entry.is_absolute() or '..' in entry.parts)
            body=base64.b64decode(corpus['objects'][sha],validate=True)
            self.assertEqual(hashlib.sha256(body).hexdigest(),sha)
            path=files/entry;path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(body);path.chmod(mode)
        self.writer=(ScopedNPCStore if self.scoped_seed else FencedOwnedNPCStore)(files)
        self.db=root/'workflow.sqlite'
        self.db.touch(mode=0o600)
        with sqlite3.connect(self.db) as db:db.executescript(seed['ledger'])
        info=self.db.stat();planner=PrivatePlannerClaim(str(self.db),info.st_dev,info.st_ino)
        self.original_token='fixture-only'*4
        token=root/'writer-token';token.write_text(self.original_token);token.chmod(0o600)
        writer,url=self.start(handler(self.writer,self.original_token,workflow_delete=True,
            workflow_portrait=True,workflow_idle_portrait=True,workflow_direction_portrait=True,
            workflow_native_media=True,workflow_npc_folder_delete=True))
        config={'schemaVersion':'pds-filex-cas.v1','projectId':'binari','scope':'npc','enabled':True,
            'endpoint':url,'tokenFile':str(token)}
        self.pds,self.base=self.start(PDSHandler)
        source=FilexCurrentNPC(FilexNPCStore(lambda:OwnedNPCTransport(config)))
        for mode in portrait.VARIANTS:
            setattr(self.pds,'workflow_portrait_'+mode,portrait.RepresentativePortrait(source,planner,mode=mode))
        self.pds.workflow_native_media=NativeMedia(source,planner)
        for key in ('art','c','idle','direction_claim'):
            setattr(self,key,seed[key])
        self.portrait_bytes=base64.b64decode(seed['portrait_bytes'])

    def claim_portrait(self,key,kind,parent,stamp,direction=None):
        task='workflow.task.'+digest([self.c['officialRequestId'],key])
        body={'npcId':self.c['npcId']}
        if direction:body['direction']=direction
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO workflow_tasks VALUES(?,?,?,?, 'image',?,NULL,?,?,'running')",
                (task,self.c['officialRequestId'],key,kind,encoded(body).decode(),stamp,parent))
        return {**self.c,'taskId':task,'claimStamp':stamp}

    def upload(self,mode,claim,view,raw):
        path,_,schema,*_=portrait.VARIANTS[mode]
        artifact={'schemaVersion':schema,'taskId':claim['taskId'],'projectId':'binari','npcId':claim['npcId'],
          'sha256':hashlib.sha256(raw).hexdigest(),'base64':b64(raw)}
        return self.post({'claim':claim,'basis':view['basis'],'artifact':artifact},path=path)

    def complete(self,claim):
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE workflow_tasks SET status='completed' WHERE task_id=?",(claim['taskId'],))

    def claim_media(self,kind,parent,*,motion='walk',direction='e'):
        key=f'{kind}_{motion}_{direction}';task='workflow.task.'+digest([self.c['officialRequestId'],key])
        worker,typ,mode=(('animation','npc.animation-native-png','output') if kind=='animation' else
                         ('postprocess','npc.frames-postprocess','input'))
        value={'npcId':self.c['npcId'],'motion':motion,'direction':direction,mode:'native-png'}
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,NULL,11,?,'running')",
                       (task,self.c['officialRequestId'],key,typ,worker,encoded(value).decode(),parent['taskId']))
        return {**self.c,'taskId':task,'claimStamp':11}

    def raw(self,claim,count=33,width=320,height=288):
        data=[image(width,height,i) for i in range(count)]
        pkt={'claim':claim,'artifact':{'fps':24,'width':width,'height':height,'frames':[b64(i) for i in data]}}
        return pkt,data

    def fetch(self,path,pkt):
        req=Request(self.base+path,data=json.dumps(pkt).encode(),headers={'Content-Type':'application/json'})
        return urlopen(req,timeout=5)

    def corrected(self,claim,raw):
        w,h=raw['width'],raw['height'];aid=claim['taskId'];fps=raw['fps']
        lineage={k:raw[k] for k in ('npcId','generationId','posePreset','presetId','direction','sourceBindingHash','frameCount','fps')}
        rawhash=digest(raw);frames=[];rows=[];assets={}
        l,t,r,b=1,1,w-1,h-1
        import math
        pad=max(4,math.ceil(max(r-l,b-t)*.1));cw,ch=r-l+2*pad,b-t+2*pad
        pw,ph=(cw+1)//2,(ch+1)//2;sx,sy=pw/cw,ph/ch
        canvas={'width':pw,'height':ph,'sourceWidth':w,'sourceHeight':h,'paddingPixels':math.ceil(pad*.5),
                'marginRatio':.1,'scale':.5,'scaleX':sx,'scaleY':sy,'sourceCanvasWidth':cw,'sourceCanvasHeight':ch,
                'offsetX':(pad-l)*sx,'offsetY':(pad-t)*sy,'unionBounds':[l,t,r,b],
                'pivot':{'x':(w/2-l+pad)*sx,'y':(b-t+pad)*sy}}
        for i,f in enumerate(raw['frames']):
            alpha_bytes=image(w,h,200);pixel_bytes=image(pw,ph,222)
            ah=hashlib.sha256(alpha_bytes).hexdigest();phash=hashlib.sha256(pixel_bytes).hexdigest()
            ap,pp=ah+'.png',phash+'.png'
            assets.update({ap:b64(alpha_bytes),pp:b64(pixel_bytes)})
            rows.append({'index':i,'rawAssetId':f['assetId'],'alphaAssetId':ap,'sha256':ah,'bytes':len(alpha_bytes),'mimeType':'image/png'})
            frames.append({'index':i,'sourceTimestamp':i/fps,'assetId':pp,'rawAssetId':f['assetId'],
                           'alphaAssetId':ap,'sourceBounds':[l,t,r,b]})
        alpha={**lineage,'schemaVersion':'ngs.animation-alpha-output.v1','requestId':aid,'rawRequestId':raw['requestId'],
               'rawManifestId':f"canonical-files/binari/npcs/{raw['npcId']}/animation-sequences/{raw['posePreset']}/{raw['presetId']}/{raw['direction']}.json",
               'rawManifestHash':rawhash,'dependencyHash':'a'*64,'width':w,'height':h,'frames':rows,
               'inferenceProvenance':{'engine':'birefnet-sam2','modelId':'approved','modelDigest':'a'*64,
                                      'policyHash':'b'*64,'inferenceRequestId':aid,'fixture':False},
               'rawRetention':'retain-native-sequence-independently'}
        from native_pixel_direction import POLICY,WORKFLOW_SCHEMA
        policy={**POLICY,'paletteScope':'all-frames-in-direction','palette':list(range(96))}
        pixel={**lineage,'schemaVersion':WORKFLOW_SCHEMA,'requestId':aid,'rawRetention':'retain-native-sequence-independently',
               'canvas':canvas,'pixelPolicy':policy,'frames':frames,'rawManifestHash':rawhash,
               'alphaManifestHash':digest(alpha),'normalizationHash':digest({'canvas':canvas,'pixelPolicy':policy})}
        return {'claim':claim,'artifact':{'alpha':alpha,'pixel':pixel,'assets':assets}}

class Tests(NativeFixture):
    def test_actual_raw_and_corrected_33_frame_route_keeps_original_and_other_files(self):
        for kind in SCHEMAS:
            with urlopen(self.base+PREFIX+kind,timeout=5) as r:
                self.assertEqual(json.load(r),{'enabled':True,'schemaVersion':SCHEMAS[kind]})
        animation=self.claim_media('animation',self.direction_claim)
        self.assertEqual(self.post({'claim':animation},path=ANIM+'/read')[0],403)
        self.complete(self.direction_claim)
        code,view=self.post({'claim':animation},path=ANIM+'/read')
        self.assertEqual((code,view['motion'],view['direction']),(200,'walk','e'))
        with self.fetch(ANIM+'/asset',{'claim':animation,'assetId':view['portraitAssetId']}) as r:
            self.assertEqual(r.headers['content-type'],'image/png')
            self.assertEqual(r.read(),self.portrait_bytes)
        other=self.writer.owner_files('npc.other');pkt,buffers=self.raw(animation)
        prior=self.db.read_bytes()
        with patch.object(self.writer,'receipt_path',side_effect=AssertionError('no receipt')), \
             patch.object(self.writer,'admit',side_effect=AssertionError('no lease')):
            self.assertEqual(self.post(pkt,path=ANIM),(200,{'ok':True}))
            self.assertEqual(self.post(pkt,path=ANIM)[0],409)
        self.assertEqual(self.db.read_bytes(),prior)
        self.complete(animation)
        frames=self.claim_media('frames',animation)
        code,view=self.post({'claim':frames},path=FRAMES+'/read')
        self.assertEqual(code,200);raw=view['sequence']
        self.assertEqual((raw['requestId'],raw['frameCount'],raw['fps']),(animation['taskId'],33,24))
        with self.fetch(FRAMES+'/asset',{'claim':frames,'assetId':raw['frames'][17]['assetId']}) as r:
            self.assertEqual(r.read(),buffers[17])
        with self.assertRaises(HTTPError) as err:self.fetch(FRAMES+'/asset',{'claim':frames,'assetId':'0'*64+'.png'})
        self.assertEqual(err.exception.code,409);err.exception.close()
        malformed=self.corrected(frames,raw);malformed['artifact']['pixel']['rawManifestHash']='0'*64
        self.assertEqual(self.post(malformed,path=FRAMES)[0],409)
        before=self.writer.owner_files('npc.fresh');db=self.db.read_bytes()
        form=self.corrected(frames,raw)
        with patch.object(self.writer,'receipt_path',side_effect=AssertionError('no receipt')):
            self.assertEqual(self.post(form,path=FRAMES),(200,{'ok':True}))
        after=self.writer.owner_files('npc.fresh')
        self.assertEqual({k for k,v in before.items() if after.get(k)!=v},{'npc.fresh/.owned-assets.json'})
        self.assertEqual(self.writer.owner_files('npc.other'),other);self.assertEqual(self.db.read_bytes(),db)
        self.assertEqual(self.writer.generation('npc.fresh')['activeLeases'],0)
        self.assertFalse(any(k.endswith('.mp4') for k in after))
        for i in range(33):
            self.assertTrue(f'npc.fresh/assets/animation-alpha/idle/walk/e/alpha-{i}.png' in after)
            self.assertTrue(f'npc.fresh/assets/animation-processed-directions/idle/walk/e/pixel-{i}.png' in after)

    def test_claim_released_before_filex_http_and_wrong_direction_or_invalid_png_rejected(self):
        self.complete(self.direction_claim)
        wrong=self.claim_media('animation',self.direction_claim,direction='n')
        self.assertEqual(self.post({'claim':wrong},path=ANIM+'/read')[0],403)
        a=self.claim_media('animation',self.direction_claim)
        packet,_=self.raw(a,count=2,width=16,height=16);packet['artifact']['frames'][0]=b64(b'mp4')
        self.assertEqual(self.post(packet,path=ANIM)[0],409)
        from project_data_service.pds_owned_transport import OwnedNPCTransport
        call=OwnedNPCTransport.workflow_media
        def transfer(tx,*args):
            # Exclusive SQLite lock must succeed even during publication transport.
            with sqlite3.connect(self.db,timeout=.2) as db:
                db.execute('BEGIN EXCLUSIVE')
            return call(tx,*args)
        packet,_=self.raw(a,count=2,width=16,height=16)
        with patch.object(OwnedNPCTransport,'workflow_media',transfer):
            self.assertEqual(self.post(packet,path=ANIM),(200,{'ok':True}))

    def test_static_pixel_same_run_chain_with_final_center_reference_preserves_raw(self):
        static=PREFIX+'portrait-pixel'
        npc=self.c['npcId'];prefix=npc+'/';oid=self.c['officialRequestId']
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE workflow_tasks SET status='running',task_input=? WHERE task_id=?",
                       (encoded({'npcId':npc,'imageStyle':'pixel-sprite.v1'}).decode(),self.idle['taskId']))
        _,basis=self.post({'claim':self.idle},path=portrait.IDLE_PATH+'/read')
        center_raw=image(280,256,105)
        self.assertEqual(self.upload('idle',self.idle,basis,center_raw),(200,{'ok':True}))
        self.complete(self.idle)
        def claim_pixel(direction,parent):
            key='portrait_pixel_idle_'+(direction or 'reference')
            tid='workflow.task.'+digest([oid,key])
            inp={'npcId':npc,'posePreset':'idle','direction':direction}
            with sqlite3.connect(self.db) as db:
                db.execute("INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,NULL,13,?,'running')",
                           (tid,oid,key,'npc.portrait-pixel','postprocess',encoded(inp).decode(),parent['taskId']))
            return {**self.c,'taskId':tid,'claimStamp':13}
        center=claim_pixel(None,self.idle)
        wrong={**center,'taskId':'workflow.task.'+digest([oid,'portrait_pixel_combat_reference'])}
        self.assertEqual(self.post({'claim':wrong},path=static+'/read')[0],403)
        wrong={**center,'taskId':'workflow.task.'+digest([oid,'portrait_pixel_representative_reference'])}
        self.assertEqual(self.post({'claim':wrong},path=static+'/read')[0],403)
        code,data=self.post({'claim':center},path=static+'/read')
        self.assertEqual(code,200);self.assertEqual(data['direction'],None)
        aid=data['source']['assetId'];self.assertEqual(aid,hashlib.sha256(center_raw).hexdigest()+'.png')
        with self.fetch(static+'/asset',{'claim':center,'assetId':aid}) as r:
            self.assertEqual(r.headers['content-type'],'image/png');self.assertEqual(r.read(),center_raw)
        center_final=image(128,128,106);center_aid=hashlib.sha256(center_final).hexdigest()+'.png'
        packet={'claim':center,'artifact':{'sourceAssetId':aid,'base64':b64(center_final)}}
        self.assertEqual(self.post({**packet,'artifact':{**packet['artifact'],'sourceAssetId':'0'*64+'.png'}},path=static)[0],409)
        self.assertEqual(self.post({**packet,'artifact':{**packet['artifact'],'base64':b64(image(129,128,106))}},path=static)[0],409)
        before=self.writer.owner_files(npc);other=self.writer.owner_files('npc.other')
        self.assertEqual(self.post(packet,path=static),(200,{'ok':True}))
        self.assertEqual(self.post(packet,path=static)[0],409)
        after=self.writer.owner_files(npc)
        self.assertEqual(after[prefix+'assets/portraits/idle/portrait.png'],center_raw)
        self.assertEqual(after[prefix+'assets/portraits/idle/pixel.png'],center_final)
        self.assertEqual(after[prefix+'assets/portraits/idle/pixel-source.png'],center_raw)
        self.assertEqual({k for k,v in before.items() if after[k]!=v},{prefix+'metadata.json',prefix+'.owned-assets.json'})
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE workflow_tasks SET depends_on_task_id=?, task_input=? WHERE task_id=?",
                       (center['taskId'],encoded({'npcId':npc,'direction':'e','imageStyle':'pixel-sprite.v1'}).decode(),
                        self.direction_claim['taskId']))
        self.assertEqual(self.post({'claim':self.direction_claim},path=portrait.DIRECTION_PATH+'/read')[0],403)
        self.complete(center)
        code,view=self.post({'claim':self.direction_claim},path=portrait.DIRECTION_PATH+'/read')
        self.assertEqual(code,200)
        self.assertEqual(view['basis']['referenceAssetId'],center_aid)
        self.assertEqual(view['basis']['referenceStage'],'portrait_pixel_idle_reference')
        self.assertEqual(base64.b64decode(view['reference']['base64']),center_final)
        bad={**view,'basis':{**view['basis'],'referenceAssetId':aid}}
        directional=image(250,300,111)
        self.assertEqual(self.upload('direction',self.direction_claim,bad,directional)[0],409)
        self.assertEqual(self.upload('direction',self.direction_claim,view,directional),(200,{'ok':True}))
        self.complete(self.direction_claim)
        anim=self.claim_media('animation',self.direction_claim)
        code,view=self.post({'claim':anim},path=ANIM+'/read');self.assertEqual(code,200)
        with self.fetch(ANIM+'/asset',{'claim':anim,'assetId':view['portraitAssetId']}) as r:
            self.assertEqual(r.read(),directional)
        directional_pixel=claim_pixel('e',self.direction_claim)
        code,source=self.post({'claim':directional_pixel},path=static+'/read');self.assertEqual(code,200)
        predecessor=source['source']['assetId'];self.assertEqual(predecessor,view['portraitAssetId'])
        final=image(128,128,112)
        self.assertEqual(self.post({'claim':directional_pixel,'artifact':{'sourceAssetId':predecessor,'base64':b64(final)}},path=static),(200,{'ok':True}))
        after=self.writer.owner_files(npc)
        self.assertEqual(after[prefix+'assets/pose-views/idle/portrait/e/image.png'],directional)
        self.assertEqual(after[prefix+'assets/pose-views/idle/pixel/e/image.png'],final)
        self.assertEqual(after[prefix+'assets/pose-views/idle/pixel/e/source.png'],directional)
        m=json.loads(after[prefix+'pose-views/idle/pixel/e.json'])
        self.assertEqual((m['sourceArtifactId'],m['referenceArtifactId']),(predecessor,center_aid))
        self.assertEqual(self.writer.owner_files('npc.other'),other)


class SelectedTests(NativeFixture):
    def setUp(self):
        self.picks=[]
        self.references={}
        for preset_id,pose in (('sword-attack','combat'),('sword-attack-2d','combat'),('walk-tiny','idle')):
            clips={d:b'\0\0\0\x18ftypmp42'+f'{preset_id}:{d}'.encode() for d in DIRS}
            preset={'schemaVersion':'ngs.motion-preset.v1','presetId':preset_id,'posePreset':pose,'label':preset_id,
                'policy':{'motionInstruction':'Exact motion','framingPolicy':{'schemaVersion':'ngs.animation-motion-safe-frame.v1',
                    'maxHeightRatio':0.8,'maxWidthRatio':0.8,'offsetY':0,'allowUpscale':False},
                    'equipmentPolicy':{'heldItems':'','weaponState':'','excludedItems':[]}},
                'directions':[{'direction':d,'assetId':sha(v)+'.mp4','sha256':sha(v),'bytes':len(v),
                               'frameCount':2,'fps':24,'cycleCount':1} for d,v in clips.items()]}
            self.references[preset_id]=(preset,clips)
            self.picks.append({'presetId':preset_id,'posePreset':pose,
                               'assetSetSha256':digest(['ngs.motion-assets.v1',preset_id,pose,
                                                      [[d,sha(clips[d])] for d in DIRS]])})
        super().setUp()
        root=Path(self.writer.root).parent
        path=root/'motion-fixture'
        path.mkdir(mode=0o700)
        token=root/'motion-token'
        token.write_text('fixture-only'*4+'\n')
        token.chmod(0o600)
        script="""from server import handler,ThreadingHTTPServer
from motion_store import MotionStore
import pathlib,sys
s=ThreadingHTTPServer(('127.0.0.1',0),handler(MotionStore(sys.argv[1]),pathlib.Path(sys.argv[2]).read_text().strip()))
print(s.server_port,flush=True)
s.serve_forever()
"""
        proc=subprocess.Popen([sys.executable,'-B','-c',script,str(path),str(token)],
                cwd=Path(__file__).resolve().parents[1]/'filex-writer',
                stdout=subprocess.PIPE,text=True)
        def clean():
            proc.terminate()
            proc.wait(timeout=5)
            proc.stdout.close()
        self.addCleanup(clean)
        port=int(proc.stdout.readline())
        from project_data_service.motion_presets import MotionPresets
        from project_data_service.filex_cas_transport import FilexCASTransport
        cfg={'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
             'tokenFile':str(token),'endpoint':f'http://127.0.0.1:{port}'}
        self.motion=MotionPresets(lambda:FilexCASTransport(cfg))
        self.pds.workflow_native_media.motion=self.motion
        for i,(preset,clips) in enumerate(self.references.values()):
            if preset['presetId']=='sword-attack-2d':
                source,origin=self.references['sword-attack']
                variant={**preset,'variant':{'kind':'2d','sourcePresetId':source['presetId'],'sourcePresetHash':digest(source)}}
                from contextlib import nullcontext
                self.motion.publish_2d('request.official.'+'e'*64,source,variant,clips.__getitem__,nullcontext)
                self.references[preset['presetId']]=(variant,clips)
            else:
                self.seed(preset,clips,f'fixture-{i:02d}')

    def seed(self,preset,clips,rid,expected=None):
        self.motion.register({'requestId':rid,'expectedHash':expected,'preset':preset,
                              'assets':{sha(v)+'.mp4':b64(v) for v in clips.values()}})

    def selected_media(self,kind,parent,pick,d='e'):
        oid=self.c['officialRequestId']
        key=f"{kind}_motion_{sha(pick['presetId'].encode())[:16]}_{d}"
        ident='workflow.task.'+digest([oid,key])
        role,typ,io=('animation','npc.animation-native-png','output') if kind=='animation' else (
                    'postprocess','npc.frames-postprocess','input')
        inp={'npcId':self.c['npcId'],'direction':d,'motion':pick['presetId'],'posePreset':pick['posePreset'],
             'assetSetSha256':pick['assetSetSha256'],io:'native-png'}
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,NULL,11,?,'running')",
                       (ident,oid,key,typ,role,encoded(inp).decode(),parent['taskId']))
        return {**self.c,'taskId':ident,'claimStamp':11}

    def test_real_selected_roundtrip_has_independent_idle_and_combat_variant_scopes(self):
        self.complete(self.direction_claim)
        original=self.motion.snapshot()
        unrelated=self.writer.owner_files('npc.other')
        prior_appearance=self.writer.owner_files('npc.fresh')
        owner='npc.fresh';d='e'
        for pick in self.picks:
            pid,pose=pick['presetId'],pick['posePreset']
            source,mp4=self.references[pid]
            anim=self.selected_media('animation',self.direction_claim,pick)
            self.assertEqual(self.post({'claim':{**anim,'posePreset':'idle'}},path=ANIM+'/read')[0],403)
            code,view=self.post({'claim':anim},path=ANIM+'/read')
            self.assertEqual(code,200,view)
            self.assertEqual(view,{'direction':d,'motion':pid,'posePreset':pose,'assetSetSha256':pick['assetSetSha256'],
                 'portraitAssetId':sha(self.portrait_bytes)+'.png','referenceSha256':sha(mp4[d]),'referencePresetHash':digest(source)})
            with self.fetch(ANIM+'/asset',{'claim':anim,'assetId':view['portraitAssetId']}) as r:
                self.assertEqual(r.read(),self.portrait_bytes)
            self.assertEqual(self.motion.get(pid,d,expected_preset_hash=view['referencePresetHash'])['base64'],b64(mp4[d]))
            packet,raw_buffers=self.raw(anim,count=2,width=48,height=32)
            self.assertEqual(self.post(packet,path=ANIM),(200,{'ok':True}))
            frames=self.selected_media('frames',anim,pick)
            self.assertEqual(self.post({'claim':frames},path=FRAMES+'/read')[0],403)
            self.complete(anim)
            code,read=self.post({'claim':frames},path=FRAMES+'/read')
            self.assertEqual(code,200);raw=read['sequence']
            self.assertEqual({k:v for k,v in read.items() if k!='sequence'},
                {'direction':d,'motion':pid,'posePreset':pose,'assetSetSha256':pick['assetSetSha256']})
            self.assertEqual(raw['sourceBindingHash'],digest([anim['officialRequestId'],'portrait_e',pid,pose,pick['assetSetSha256']]))
            self.assertEqual((raw['posePreset'],raw['presetId'],raw['direction'],raw['requestId']),(pose,pid,d,anim['taskId']))
            processed=self.corrected(frames,raw)
            self.assertEqual(self.post(processed,path=FRAMES),(200,{'ok':True}))
            output=self.writer.owner_files(owner)
            suffix=f'{pose}/{pid}/{d}'
            self.assertEqual(output[f'{owner}/assets/animation-sequences/{suffix}/raw-0.png'],raw_buffers[0])
            for folder in ('animation-sequences','animation-alpha','animation-processed-directions'):
                stored=json.loads(output[f'{owner}/{folder}/{suffix}.json'])
                self.assertEqual((stored['posePreset'],stored['presetId'],stored['direction']),(pose,pid,d))
        self.assertEqual(self.motion.snapshot(),original)
        self.assertEqual(self.writer.owner_files('npc.other'),unrelated)
        for key,value in prior_appearance.items():
            if '/pose-views/' in key or '/portraits/' in key:
                self.assertEqual(output[key],value)

    def test_selected_payload_preserves_idle_static_pixel_authority(self):
        self.complete(self.direction_claim)
        key='portrait_pixel_idle_reference'
        oid=self.c['officialRequestId']
        tid='workflow.task.'+digest([oid,key])
        with sqlite3.connect(self.db) as db:
            db.execute('UPDATE workflow_tasks SET task_input=? WHERE task_id=?',
                (encoded({'npcId':self.c['npcId'],'imageStyle':'pixel-sprite.v1'}).decode(),self.idle['taskId']))
            db.execute("INSERT INTO workflow_tasks VALUES(?,?,?,'npc.portrait-pixel','postprocess',?,NULL,12,?,'running')",
                (tid,oid,key,encoded({'npcId':self.c['npcId'],'posePreset':'idle','direction':None}).decode(),self.idle['taskId']))
        claim={**self.c,'taskId':tid,'claimStamp':12}
        code,view=self.post({'claim':claim},path=PREFIX+'portrait-pixel/read')
        self.assertEqual(code,200)
        self.assertEqual((view['posePreset'],view['direction']),('idle',None))
        self.assertEqual(set(view['source']),{'assetId','sha256','bytes','mimeType'})

    def test_wrong_task_input_and_changed_nw_source_reject_e_publication(self):
        self.complete(self.direction_claim)
        pick=self.picks[0]
        anim=self.selected_media('animation',self.direction_claim,pick)
        self.assertEqual(self.post({'claim':anim},path=ANIM+'/read')[0],200)
        def update(pose):
            inp={'npcId':self.c['npcId'],'direction':'e','motion':pick['presetId'],'posePreset':pose,
                 'assetSetSha256':pick['assetSetSha256'],'output':'native-png'}
            with sqlite3.connect(self.db) as db:
                db.execute('UPDATE workflow_tasks SET task_input=? WHERE task_id=?',
                           (encoded(inp).decode(),anim['taskId']))
        update('idle')
        self.assertEqual(self.post({'claim':anim},path=ANIM+'/read')[0],403)
        update('combat')
        self.drift_nw(pick)
        before=self.writer.owner_files('npc.fresh')
        self.assertEqual(self.post({'claim':anim},path=ANIM+'/read')[0],409)
        packet,_=self.raw(anim,count=2,width=48,height=32)
        self.assertEqual(self.post(packet,path=ANIM)[0],409)
        self.assertEqual(before,self.writer.owner_files('npc.fresh'))

    def drift_nw(self,pick):
        original,clips=self.references[pick['presetId']]
        clips={**clips,'nw':clips['nw']+b' changed'}
        updated={**original,'directions':[
            {**row,'assetId':sha(clips['nw'])+'.mp4','sha256':sha(clips['nw']),'bytes':len(clips['nw'])}
            if row['direction']=='nw' else row for row in original['directions']]}
        self.seed(updated,clips,'drift-nw-1',digest(original))

    def replacement(self):
        from project_data_service.single_target_delete import SingleTargetDelete
        from project_data_service.workflow_delete import WorkflowDelete,NPC_ROOT
        from project_data_service.workflow_delete_claim import SELECTION_REPLACE
        oid='request.official.'+'9'*64
        tid='workflow.task.'+digest([oid,'delete'])
        owner='npc.test'
        payload={'schemaVersion':SELECTION_REPLACE,'projectId':'binari','intent':'exact selected replacement',
                 'character':{**self.art['character'],'npcId':owner},'sourceRefs':['fixture'],
                 'motionSelection':self.picks}
        claim={'officialRequestId':oid,'taskId':tid,'projectId':'binari','npcId':owner,
               'payloadSha256':digest(payload),'claimStamp':20}
        value={'npcId':owner,'scope':'exact-npc-folder','preserveRequestHistory':True,'noOldDataReuse':True}
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,1,'planned',1,NULL)",
                       (oid,'binari','npc.workflow',SELECTION_REPLACE,encoded(payload).decode(),digest(payload)))
            db.execute("INSERT INTO workflow_tasks VALUES(?,?,'delete','npc.delete-folder','file',?,NULL,20,NULL,'running')",
                       (tid,oid,encoded(value).decode()))
        media=self.pds.workflow_native_media
        self.pds.workflow_delete=WorkflowDelete(media.source,media.verifier,self.motion)
        self.pds.single_target_delete=SingleTargetDelete({NPC_ROOT:self.pds.workflow_delete.storage_provider()})
        return claim,{'root':NPC_ROOT,'path':owner,'kind':'directory'}

    def test_both_delete_entrypoints_refuse_even_one_stale_selection_before_npc_change(self):
        from project_data_service.single_target_delete import PATH as STORAGE
        from project_data_service.workflow_delete import PATH as DELETE
        claim,target=self.replacement()
        before=self.writer.snapshot()
        owner=self.writer.owner_files(claim['npcId'])
        self.drift_nw(self.picks[-1])
        self.assertEqual(self.post({'claim':claim},path=DELETE)[0],410)
        self.assertEqual(self.post({'claim':claim,'target':target},path=STORAGE)[0],409)
        self.assertEqual(self.writer.snapshot(),before)
        self.assertEqual(self.writer.owner_files(claim['npcId']),owner)
        self.assertFalse(self.writer.receipt_path(claim['taskId']).exists())

    def test_matching_selected_replacement_backup_and_receipt_replay_after_catalog_moves(self):
        from project_data_service.single_target_delete import PATH as STORAGE
        claim,target=self.replacement()
        code,receipt=self.post({'claim':claim,'target':target},path=STORAGE)
        self.assertEqual(code,200,receipt)
        self.assertTrue(receipt['targetAbsent'])
        self.assertEqual(receipt['operationId'],claim['taskId'])
        state=self.writer.receipt(claim['taskId'])
        self.assertTrue(state['backupVerified'])
        self.assertEqual(self.writer.verified_restorable_backup(state['backupId'])[0]['characterId'],claim['npcId'])
        self.drift_nw(self.picks[-1])
        self.assertEqual(self.post({'claim':claim,'target':target},path=STORAGE),(200,receipt))


DIRS=('n','ne','e','se','s','sw','w','nw')

def sha(data):return hashlib.sha256(data).hexdigest()


class ScopedStoreNativeTests(NativeFixture):
    scoped_seed=True

    def test_scoped_store_publishes_through_real_http(self):
        Tests.test_actual_raw_and_corrected_33_frame_route_keeps_original_and_other_files(self)
        for owner in ('npc.fresh',):
            self.assertTrue(self.writer.safe('.locks/owner-'+owner+'.lock').is_file())
            self.assertFalse(self.writer.safe('.locks/stage-'+owner).exists())
        self.assertFalse(self.writer.safe('.owned-tx.json').exists())
