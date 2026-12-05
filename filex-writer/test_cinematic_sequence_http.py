import base64
import hashlib
import json
from pathlib import Path
import sqlite3
import struct
import subprocess
import unittest
import zlib
from urllib.error import HTTPError
from urllib.request import Request,urlopen

from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.project_folders import ProjectFolders
from project_data_service.recursive_folders import compare,fetch
from project_data_service.workflow_cinematic_sequence import WorkflowCinematicSequence,PATH
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_cinematic_playback import WorkflowCinematicPlayback,PATH as PLAYBACK_PATH
from test_scope_registry import UnifiedFixture
from project_data_service.workflow_cinematic_project import WorkflowCinematicProject,ORIGIN as PROJECT_ORIGIN,SOURCE,CROP,BACKGROUND,ORIGINAL,SPIRITUAL,DRAFT,PIXEL

REPO=Path(__file__).resolve().parents[1]
OID='request.official.'+'4'*64
PLAYBACK={'durationFrames':132,'speedCurve':[{'frame':0,'rate':1/3},{'frame':90,'rate':0.0000001}],
          'cameraCurve':[{'frame':0,'x':.5,'y':.5,'zoom':1},{'frame':110,'x':.2,'y':.4,'zoom':2}]}

def sha(raw):return hashlib.sha256(raw).hexdigest()
def png(i,width=128,height=128,pattern=False):
    h=struct.pack('>IIBBBBB',width,height,8,2,0,0,0);frame=(b'\0'+bytes([30+i,180,70])*width)*height
    if pattern:
        frame=b''.join(bytes([0])+b''.join(bytes([x,y,70]) for x in range(width)) for y in range(height))
    def chunk(name,raw):return struct.pack('>I',len(raw))+name+raw+struct.pack('>I',zlib.crc32(name+raw))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',h)+chunk(b'IDAT',zlib.compress(frame))+chunk(b'IEND',b'')

class SequenceFixture(UnifiedFixture):
    def sequence(self,source_job=False,background=False,crop=False):
        root=self.data/'cinematics';folder=root/'sources';folder.mkdir();still=png(0,pattern=crop);source=sha(still)
        (folder/(source+'.png')).write_bytes(still)
        payload={'schemaVersion':'ngs.cinematic-sequence-generate.v1','projectId':'binari','sourceSha256':source,
                 'motionPrompt':'저고리 주변의 먹 번짐', 'playback':PLAYBACK}
        if crop:
            payload={'schemaVersion':'ngs.cinematic-source-crop.v1','projectId':'binari','title':'정확한 자르기',
                     'sourceSha256':source,'width':128,'height':128,'left':0,'top':64,'right':128,'bottom':128}
        if source_job:
            payload={'schemaVersion':'ngs.cinematic-source-generate.v1','projectId':'binari',
                     'title':'영적인 문','prompt':'밤의 종이문 틈으로 들어오는 그림자.'}
        if background:
            payload={'schemaVersion':'ngs.background-pixel-workflow.v1','projectId':'binari','title':'빈 한옥','timeOfDay':'해질녘','season':'늦가을','mood':'고요함','color':'먹색','location':'한옥 안채','requirements':'마루와 문턱이 보이게','additionalNotes':''}
        db=self.root/'planner.sqlite'
        js="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {canonical,sha} from './workflow-planner/envelope.mjs';
const [file,oid,raw]=process.argv.slice(1),payload=JSON.parse(raw),s=new PlannerStore(file,{cinematicEnabled:true});
const payloadSha256=sha(canonical(payload));
s.stage({officialRequestId:oid,projectId:'binari',requestType:payload.schemaVersion==='ngs.cinematic-source-crop.v1'?'cinematic.source.crop':payload.schemaVersion==='ngs.background-pixel-workflow.v1'?'background.pixel.workflow':payload.schemaVersion==='ngs.cinematic-source-generate.v1'?'cinematic.source.generate':'cinematic.sequence.generate',
 schemaVersion:payload.schemaVersion,payload,payloadSha256,registeredAt:1,status:'registered'});
s.acknowledge(oid);
const taskId=s.db.prepare('SELECT task_id FROM workflow_tasks').get().task_id;
if(payload.schemaVersion!=='ngs.cinematic-source-crop.v1')s.db.prepare('UPDATE workflow_tasks SET status=?,updated_at=?').run('running',5);
console.log(JSON.stringify({officialRequestId:oid,projectId:'binari',taskId,payloadSha256,claimStamp:5}));
s.close();"""
        claim=json.loads(subprocess.run(['node','--input-type=module','-e',js,str(db),OID,json.dumps(payload)],
                         cwd=REPO,check=True,capture_output=True).stdout)
        db.chmod(0o600);st=db.stat()
        from http.server import ThreadingHTTPServer
        from threading import Thread
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        writer={'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'}
        planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        app.workflow_cinematic_sequence=WorkflowCinematicSequence(
            planner,writer_factory=lambda:FilexCASTransport(writer),readiness=lambda:True,
            upscale_readiness=lambda:__import__('os').environ.get('TEST_SEEDVR2_READY')=='1')
        app.workflow_cinematic_playback=WorkflowCinematicPlayback(planner,writer_factory=lambda:FilexCASTransport(writer))
        app.workflow_cinematic_source=WorkflowCinematicProject(planner,SOURCE,writer_factory=lambda:FilexCASTransport(writer))
        app.workflow_cinematic_source_crop=WorkflowCinematicProject(planner,CROP,writer_factory=lambda:FilexCASTransport(writer))
        for mode in (ORIGINAL,SPIRITUAL,DRAFT,PIXEL):
            setattr(app,'workflow_cinematic_'+mode.replace('-','_'),WorkflowCinematicProject(
                planner,mode,writer_factory=lambda:FilexCASTransport(writer)))
        from project_data_service.workflow_file_delete import BACKGROUND_ROOT,storage_provider
        from project_data_service.single_target_delete import SingleTargetDelete
        app.single_target_delete=SingleTargetDelete({BACKGROUND_ROOT:storage_provider(
            planner,lambda:FilexCASTransport(writer),lambda:True,root=BACKGROUND_ROOT)},dedicated=[BACKGROUND_ROOT])
        t=Thread(target=app.serve_forever,daemon=True);t.start()
        def stop():app.shutdown();app.server_close();t.join()
        self.addCleanup(stop)
        def call(suffix,body,expected=200,binary=False,base=PATH):
            q=Request(f'http://127.0.0.1:{app.server_port}'+base+suffix,data=None if body is None else json.dumps(body).encode(),
                      headers={} if body is None else {'Content-Type':'application/json'})
            try:
                with urlopen(q,timeout=10) as r:
                    self.assertEqual(r.status,expected);return r.read() if binary else json.load(r)
            except HTTPError as e:
                with e:self.assertEqual(e.code,expected);return json.load(e)
        if crop:return root,db,claim,call,payload,still,app.server_port
        return root,db,claim,call,payload,still

    def test_cinematic_crop_uses_existing_postprocess_worker_and_keeps_original(self):
        import os
        worker=os.environ.get('NGS_CROP_TEST_WORKER')
        config=os.environ.get('NGS_CROP_TEST_CONFIG')
        if not worker or not config:self.skipTest('external checked-out worker and Pillow required')
        root,db,claim,call,payload,still,port=self.sequence(crop=True)
        js="""import {createCinematicCropRenderer,runCinematicCrop,cinematicCropPorts} from 'file://WORKER';
const [dbPath,configPath,officialRequestId,taskId,port]=process.argv.slice(1);
const transport=async(path,{type,body})=>{
 const response=await fetch('http://127.0.0.1:'+port+path,{...(body?{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)}:{})});
 if(!response.ok)throw Error('HTTP_'+response.status);
 return Buffer.from(await response.arrayBuffer());
};
const render=await createCinematicCropRenderer({configPath});
console.log(JSON.stringify(await runCinematicCrop({dbPath,pds:cinematicCropPorts({transport}),render,officialRequestId,taskId,signal:new AbortController().signal})));
""".replace('WORKER',worker)
        proc=subprocess.run(['node','--input-type=module','-e',js,str(db),config,OID,claim['taskId'],str(port)],capture_output=True,text=True,timeout=45)
        self.assertEqual(proc.returncode,0,proc.stderr)
        result=json.loads(proc.stdout)
        self.assertEqual(result['state'],'completed',result)
        digest=result['resultRef'].split('/')[-1].split('.')[0]
        receipt=call('/result',{'officialRequestId':OID},base=PROJECT_ORIGIN+CROP)
        self.assertEqual(receipt['resultRef'],result['resultRef'])
        crop_path=root/'scenes'/digest/'source.png'
        cropped=crop_path.read_bytes()
        py=json.loads(Path(config).read_text())['FRAME_ALPHA_PYTHON']
        subprocess.run([py,'-I','-B','-c',
            'import sys; from PIL import Image; im=Image.open(sys.argv[1]); assert im.getpixel((0,0))==(0,64,70); assert im.getpixel((127,63))==(127,127,70)',
            str(crop_path)],check=True)
        self.assertEqual(struct.unpack_from('>II',cropped,16),(128,64))
        self.assertEqual((root/'sources'/(payload['sourceSha256']+'.png')).read_bytes(),still)

    def test_upscale_uses_exact_published_input_and_commits_only_after_45_frames(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from project_data_service.filex_read import digest
        root,db,original,call,p,still=self.sequence()
        original_id=original['officialRequestId']
        original_ref='binari/cinematics/sequences/'+original_id+'/manifest.json'
        orig_frames=[]
        for i in range(45):
            raw=png(i);m={'index':i,'bytes':len(raw),'sha256':sha(raw)}
            orig_frames.append(m)
            call('/frame',{'claim':original,'frame':{**m,'base64':base64.b64encode(raw).decode()}})
        orig={'schemaVersion':'ngs.cinematic-sequence-result.v1','projectId':'binari','officialRequestId':original_id,
              'sourceSha256':p['sourceSha256'],'width':128,'height':128,'masterFps':24,'frameCount':45,
              'frames':orig_frames,'playback':PLAYBACK}
        call('',{'claim':original,'manifest':orig})
        dest='request.official.'+'6'*64
        ref='binari/cinematics/sequences/'+dest+'/manifest.json'
        manifest_file=root/'sequences'/original_id/'manifest.json'
        saved=manifest_file.read_bytes()
        j='cinematic.sequence.upscale';k='cinematic_sequence_upscale';schema='ngs.cinematic-sequence-upscale.v1'
        inp={'sequenceId':original_id,'sourceSha256':p['sourceSha256'],'expectedRevision':0,'playback':PLAYBACK}
        wire=json.dumps({'schemaVersion':schema,'projectId':'binari',**inp},sort_keys=True,separators=(',',':'))
        c={'officialRequestId':dest,'taskId':'workflow.task.'+digest([dest,k]),'projectId':'binari',
           'claimStamp':8,'payloadSha256':sha(wire.encode())}
        with sqlite3.connect(db) as q:
            q.execute("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE official_request_id=?",(original_ref,original_id))
            q.execute("""INSERT INTO workflow_runs (official_request_id,project_id,request_type,schema_version,payload,payload_sha256,registered_at,state,updated_at,reason)
                     VALUES(?,?,?,?,?,?,1,'planned',1,NULL)""",(dest,'binari',j,schema,wire,c['payloadSha256']))
            q.execute("""INSERT INTO workflow_tasks (task_id,official_request_id,task_key,task_type,worker_type,task_input,result_ref,updated_at,depends_on_task_id,status)
                     VALUES(?,?,?,?,'animation',?,NULL,8,NULL,'running')""",(c['taskId'],dest,k,j,json.dumps(inp)))
        def current():
            with sqlite3.connect(db) as q:
                return q.execute('SELECT status,save_started_at,result_ref FROM workflow_tasks WHERE task_id=?',(c['taskId'],)).fetchone()
        call('/upscale',None,503)
        with patch.dict('os.environ',{'TEST_SEEDVR2_READY':'1'}):
            self.assertEqual(call('/upscale',None)['schemaVersion'],'workflow.cinematic-sequence-upscale.v1')
            with patch.dict('os.environ',{'WORKFLOW_CINEMATIC_SEQUENCE_UPSCALE':'0'}):
                call('/upscale',None,503)
            self.assertEqual(call('/read',{'claim':c}),{'input':inp,'original':orig})
            self.assertEqual(base64.b64decode(call('/upscale-input-frame',{'claim':c,'index':7})['base64']),png(7))
            call('/upscale-input-frame',{'claim':c,'index':45},403)
            self.assertEqual(current(),('running',None,None))
            up=[]
            for i in range(45):
                raw=png(i,256,256);m={'index':i,'bytes':len(raw),'sha256':sha(raw)};up.append(m)
                with patch('project_data_service.workflow_save_reservation.time',SimpleNamespace(time=lambda: 100+i)):
                    call('/frame',{'claim':c,'frame':{**m,'base64':base64.b64encode(raw).decode()}})
                self.assertEqual(current(),('running',100000,None))
            m={**orig,'officialRequestId':dest,'width':256,'height':256,'frames':up,
               'title':'PNG '+original_id[-10:]+' · 업스케일링 · 2026-11-29 03:12:42 KST',
               'upscale':{'model':'seedvr2-7b-fp16','scale':2,'sourceWidth':128,'sourceHeight':128,'sourceSequenceId':original_id}}
            from media_store import CinematicProjectStore, Conflict
            with self.assertRaisesRegex(Conflict,'playback revision changed'):
                CinematicProjectStore(root).cinematic_sequence_publish(
                    {'manifest':m,'claimStamp':c['claimStamp'],'expectedRevision':1})
            self.assertFalse((root/'sequences'/dest).exists())
            from project_data_service.workflow_cinematic_sequence import upscale_title_matches
            self.assertTrue(upscale_title_matches(m['title'],orig))
            self.assertFalse(upscale_title_matches('다른 원본 · 업스케일링 · 2026-11-29 03:12:42 KST',orig))
            self.assertFalse(upscale_title_matches(m['title'].replace('11-29','11-31'),orig))
            with patch('project_data_service.workflow_save_reservation.time',SimpleNamespace(time=lambda: 200)):
                self.assertEqual(call('',{'claim':c,'manifest':m}),{'ok':True,'resultRef':ref})
            self.assertEqual(current(),('completed',None,ref))
            self.assertEqual(call('/upscale/result',{'officialRequestId':dest})['manifest'],m)
            call('/frame',{'claim':c,'frame':{}},403)
            self.assertEqual(manifest_file.read_bytes(),saved)

    def test_background_upscale_maintains_16_9_and_separate_source_and_result(self):
        from unittest.mock import patch
        from project_data_service.filex_read import digest
        from media_store import CinematicProjectStore
        root,db,_,call,p,_=self.sequence()
        store=CinematicProjectStore(root)
        anchor='request.official.'+'1'*64
        original_id='request.official.'+digest([anchor,'background_animation_pixel'])
        dest='request.official.'+'7'*64
        ref='binari/cinematics/sequences/'+dest+'/manifest.json'
        loop={'durationFrames':84,'speedCurve':[{'frame':0,'rate':1/6}],
              'cameraCurve':[{'frame':0,'zoom':1,'x':.5,'y':.5}]}
        group={'requestId':anchor,'variant':'pixel','backgroundSha256':p['sourceSha256']}
        def load_frame(i,width,height):
            raw=png(i,width,height)
            meta={'index':i,'bytes':len(raw),'sha256':sha(raw)}
            return meta,{**meta,'base64':base64.b64encode(raw).decode()}
        frames=[]
        for i in range(8):
            meta,packet=load_frame(i,2560,1440);frames.append(meta)
            store.cinematic_sequence_frame({'officialRequestId':original_id,'frame':packet})
        orig={'schemaVersion':'ngs.cinematic-sequence-result.v1','projectId':'binari','officialRequestId':original_id,
              'sourceSha256':p['sourceSha256'],'width':2560,'height':1440,'masterFps':24,'frameCount':8,
              'frames':frames,'playback':loop,'group':group,
              'upscale':{'model':'seedvr2-7b-fp16','scale':2,'sourceWidth':512,'sourceHeight':288,
                         'finalGeometry':{'method':'uniform-resize-v1','width':2560,'height':1440},
                         'pixelCorrection':{'method':'reference-palette-v1','upscaledFramesSha256':'b'*64,'downscale':2}}}
        store.cinematic_sequence_publish({'manifest':orig})
        j='background.animation.upscale';k='background_animation_upscale';schema='ngs.background-animation-upscale.v1'
        inp={'sequenceId':original_id,'sourceSha256':p['sourceSha256'],'expectedRevision':0,'playback':loop}
        wire=json.dumps({'schemaVersion':schema,'projectId':'binari',**inp},sort_keys=True,separators=(',',':'))
        claim={'officialRequestId':dest,'taskId':'workflow.task.'+digest([dest,k]),'projectId':'binari',
           'claimStamp':8,'payloadSha256':sha(wire.encode())}
        with sqlite3.connect(db) as q:
            q.execute("""INSERT INTO workflow_runs (official_request_id,project_id,request_type,schema_version,payload,payload_sha256,registered_at,state,updated_at,reason)
                     VALUES(?,?,?,?,?,?,1,'planned',1,NULL)""",(dest,'binari',j,schema,wire,claim['payloadSha256']))
            q.execute("""INSERT INTO workflow_tasks (task_id,official_request_id,task_key,task_type,worker_type,task_input,result_ref,updated_at,depends_on_task_id,status)
                     VALUES(?,?,?,?,'animation',?,NULL,8,NULL,'running')""",(claim['taskId'],dest,k,j,json.dumps(inp)))
        with patch.dict('os.environ',{'TEST_SEEDVR2_READY':'1'}):
            self.assertEqual(call('/background-upscale',None)['schemaVersion'],'workflow.background-animation-upscale.v1')
            self.assertEqual(call('/read',{'claim':claim}),{'input':inp,'original':orig})
            self.assertEqual(call('/upscale-input-frame',{'claim':claim,'index':7})['sha256'],frames[7]['sha256'])
            final=[]
            for i in range(8):
                meta,packet=load_frame(i,5120,2880);final.append(meta)
                call('/frame',{'claim':claim,'frame':packet})
            m={**orig,'officialRequestId':dest,'width':5120,'height':2880,'group':{**group,'requestId':dest},'frames':final,
               'upscale':{'model':'seedvr2-7b-fp16','scale':2,'sourceWidth':2560,'sourceHeight':1440,'sourceSequenceId':original_id}}
            with sqlite3.connect(db) as q:
                self.assertEqual(q.execute('SELECT status FROM workflow_tasks WHERE task_id=?',(claim['taskId'],)).fetchone(),('running',))
            self.assertEqual(call('',{'claim':claim,'manifest':m}),{'ok':True,'resultRef':ref})
            self.assertEqual(call('/background-upscale/result',{'officialRequestId':dest})['manifest'],m)
            self.assertEqual(store.cinematic_sequence_result({'officialRequestId':original_id}),orig)

    def test_background_animation_group_keeps_pinned_sources_and_exact_independent_sequence_results(self):
        self.background_graph_test(staged=False)

    def test_background_stage_graph_rejects_premature_or_wrong_publication_claim(self):
        self.background_graph_test(staged=True)

    def background_graph_test(self,staged):
        from project_data_service.filex_read import digest
        from media_store import CinematicProjectStore
        root,db,_,call,_,_=self.sequence()
        store=CinematicProjectStore(root)
        O='request.official.'+'9'*64
        raws={v:png(i,1536,1024) for i,v in enumerate(('cinematic','pixel','draft'),1)}
        refs={v:sha(raw) for v,raw in raws.items()}
        (root/'backgrounds').mkdir()
        for v,suffix,key in (('cinematic','시네마틱 원본','background_cinematic_source'),
                             ('pixel','픽셀 보정',None),('draft','픽셀 생성본','background_pixel_generate')):
            oid='request.official.'+digest([O,key]) if key else O
            meta={'schemaVersion':'ngs.background-source-result.v1','projectId':'binari','officialRequestId':oid,
                  'title':'안채 · '+suffix,'sha256':refs[v],'bytes':len(raws[v]),'width':1536,'height':1024}
            store.cinematic_source_generate({'manifest':meta,'base64':base64.b64encode(raws[v]).decode(),
                  'claimStamp':55},background=True)
        selected={'cinematic':refs['cinematic'],'pixel':refs['pixel']}
        pin={'backgroundSha256':refs['pixel'],'references':selected}
        self.assertEqual(call('/background-status',None),{'enabled':True,'schemaVersion':'workflow.background-animation-write.v1'})
        self.assertEqual(call('/background-status',pin),{'ok':True})
        call('/background-status',{**pin,'references':{'cinematic':refs['draft']}},403)
        call('/background-status',{'backgroundSha256':refs['draft'],'references':{'cinematic':refs['draft']}},403)
        playback={'durationFrames':84,'speedCurve':[{'frame':0,'rate':1/6}],'cameraCurve':[{'frame':0,'zoom':1,'x':.5,'y':.5}]} if staged else PLAYBACK
        count=8 if staged else 45
        payload={'schemaVersion':'ngs.background-animation-workflow.'+('v2' if staged else 'v1'),'projectId':'binari',**pin,
                 'motionPrompt':'장지문 뒤 그림자가 흔들린다','playback':playback}
        parent='request.official.'+'8'*64
        js="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {canonical,sha} from './workflow-planner/envelope.mjs';
const [file,oid,raw]=process.argv.slice(1),payload=JSON.parse(raw),s=new PlannerStore(file,{cinematicEnabled:true});
const payloadSha256=sha(canonical(payload));
s.stage({officialRequestId:oid,projectId:'binari',requestType:'background.animation.workflow',schemaVersion:payload.schemaVersion,
 payload,payloadSha256,registeredAt:1,status:'registered'});s.acknowledge(oid);
s.db.prepare("UPDATE workflow_tasks SET status='running',updated_at=5 WHERE official_request_id=?").run(oid);
console.log(payloadSha256);s.close();"""
        payload_sha=subprocess.run(['node','--input-type=module','-e',js,str(db),parent,json.dumps(payload)],
                         cwd=REPO,check=True,capture_output=True,text=True).stdout.strip()
        for v in selected:
            key='background_animation_'+v
            sid='request.official.'+digest([parent,key])
            tid='workflow.task.'+digest([parent,key+('_publish' if staged else '')])
            claim={'officialRequestId':parent,'projectId':'binari','taskId':tid,'payloadSha256':payload_sha,'claimStamp':5}
            if staged:
                call('/read',{'claim':claim},403)
                producer={**claim,'taskId':'workflow.task.'+digest([parent,key+'_wan'])}
                call('/frame',{'claim':producer,'frame':{}},403)
                with sqlite3.connect(db) as conn:
                    conn.execute("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE official_request_id=? AND task_key LIKE ? AND task_key<>?",
                      ('background.transient.'+'b'*64,parent,key+'_%',key+'_publish'))
            inp=call('/read',{'claim':claim})
            self.assertEqual(inp,{'sourceSha256':refs[v],'motionPrompt':payload['motionPrompt'],'playback':playback})
            self.assertEqual(call('/asset',{'claim':claim},binary=True),raws[v])
            final=128 if staged and v=='pixel' else 256
            raw=png(10 if v=='pixel' else 12,final,final);f={'bytes':len(raw),'sha256':sha(raw)}
            for i in range(count):
                call('/frame',{'claim':claim,'frame':{**f,'index':i,'base64':base64.b64encode(raw).decode()}})
            group={'requestId':parent,'variant':v,'backgroundSha256':refs['pixel']}
            m={'schemaVersion':'ngs.cinematic-sequence-result.v1','projectId':'binari','officialRequestId':sid,
               'sourceSha256':refs[v],'group':group,'width':final,'height':final,'masterFps':24,'frameCount':count,
               'upscale':{'model':'seedvr2-7b-fp16','scale':2,'sourceWidth':128,'sourceHeight':128},
               'frames':[{**f,'index':i} for i in range(count)],'playback':playback}
            call('',{'claim':claim,'manifest':{**m,'sourceSha256':refs['draft']}},403)
            call('',{'claim':claim,'manifest':{**m,'upscale':{**m['upscale'],'scale':1}}},403)
            if v=='pixel':
                call('',{'claim':claim,'manifest':m},403)
                m['upscale']['pixelCorrection']={'method':'reference-palette-v1','upscaledFramesSha256':'b'*64,**({'downscale':2} if staged else {})}
            low={k:v for k,v in m.items() if k!='upscale'}
            call('',{'claim':claim,'manifest':{**low,'width':128,'height':128}},403)
            ref='binari/cinematics/sequences/'+sid+'/manifest.json'
            self.assertEqual(call('',{'claim':claim,'manifest':m}),{'ok':True,'resultRef':ref})
            with sqlite3.connect(db) as conn:conn.execute("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?",(ref,tid))
            self.assertEqual(call('/result',{'officialRequestId':sid,'group':group}),{'ok':True,'resultRef':ref,'manifest':m})

    def test_split_background_reference_roles_are_pinned(self):
        from project_data_service.filex_read import digest
        from media_store import CinematicProjectStore
        root,_,_,call,_,_=self.sequence()
        store=CinematicProjectStore(root)
        parent='request.official.'+'7'*64
        raws={v:png(i,2560,1440) for i,v in enumerate(('original','spiritual'),25)}
        refs={v:sha(raw) for v,raw in raws.items()}
        for v,title in (('original','비영안'),('spiritual','영적 시야')):
            raw=raws[v]
            meta={'schemaVersion':'ngs.background-source-result.v2','projectId':'binari','title':'안채 · '+title,
                  'officialRequestId':'request.official.'+digest([parent,'background_'+v]),'parentRequestId':parent,
                  'variant':v,'sourceSha256':None if v=='original' else refs['original'],
                  'sha256':refs[v],'bytes':len(raw),'width':2560,'height':1440}
            store.cinematic_source_generate({'manifest':meta,'base64':base64.b64encode(raw).decode(),
                  'claimStamp':55},background=True)
        anchor=refs['original']
        status={'backgroundSha256':anchor,'schemaVersion':'ngs.background-animation-workflow.v4','nativeShort':True}
        call('/background-status',{**status,'references':{'normal':anchor,'spiritual':refs['spiritual']}},403)
        call('/background-status',{**status,'references':{'normal':refs['spiritual']}},403)
        call('/background-status',{**status,'references':{'spiritual':anchor}},403)
        self.assertEqual(call('/background-status',{**status,'references':{'normal':anchor}}),{'ok':True})
        self.assertEqual(call('/background-status',{**status,'references':{'spiritual':refs['spiritual']}}),{'ok':True})

    def test_background_standalone_http_route_is_retired(self):
        _,_,_,call,_,_=self.sequence()
        call('',None,404,base=PROJECT_ORIGIN+BACKGROUND)

    def test_background_v2_branches_share_original_and_only_final_variants_can_animate(self):
        import base64
        from project_data_service.filex_read import digest,canonical
        root,db,_,call,prior,_=self.sequence(background=True)
        p={**prior,'schemaVersion':'ngs.background-pixel-workflow.v2','spiritualRequirements':'붉은 안개만 추가'}
        lead='request.official.'+'2'*64
        old_job='request.official.'+'3'*64
        # Exact already published background, not style. An unrelated cinematic
        # (seeded by the fixture) would not resolve from the background source route.
        width,height=1536,1024
        make=lambda raw:{'base64':base64.b64encode(raw).decode(),'sha256':sha(raw),'width':width,'height':height,'bytes':len(raw)}
        sample=png(1,width,height);sample_art=make(sample)
        args={'schemaVersion':'ngs.background-source-result.v1','projectId':'binari',
              'officialRequestId':old_job,'title':'기존 배경',**{k:v for k,v in sample_art.items() if k!='base64'}}
        self.call('/v1/scopes/cinematics/workflow/cinematics-background','media',
                  {'manifest':args,'base64':sample_art['base64'],'claimStamp':2})
        p['sourceSceneSha256']=sample_art['sha256']
        js="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {canonical,sha} from './workflow-planner/envelope.mjs';
const [file,oid,raw,type]=process.argv.slice(1),payload=JSON.parse(raw),s=new PlannerStore(file,{cinematicEnabled:true});
s.stage({officialRequestId:oid,projectId:'binari',requestType:type,schemaVersion:payload.schemaVersion,
 payload,payloadSha256:sha(canonical(payload)),registeredAt:1,status:'registered'});
s.acknowledge(oid);s.db.prepare("UPDATE workflow_tasks SET status='running',updated_at=5 WHERE official_request_id=?").run(oid);s.close();
"""
        def register(oid,payload,kind):
            subprocess.run(['node','--input-type=module','-e',js,str(db),oid,json.dumps(payload),kind],cwd=REPO,check=True)
        def claim(oid,payload,key):
            tid='workflow.task.'+digest([oid,key])
            return {'claim':{'officialRequestId':oid,'projectId':'binari','taskId':tid,'claimStamp':5,'payloadSha256':digest(payload)}}
        register(lead,p,'background.pixel.workflow')
        modes=((ORIGINAL,'background_original','original'),(SPIRITUAL,'background_spiritual','spiritual'),
               (DRAFT,'background_pixel_generate','pixel-draft'),(PIXEL,'background_pixel_postprocess','pixel'))
        tickets={mode:claim(lead,p,k) for mode,k,v in modes}
        read=lambda mode,status=200:call('/read',tickets[mode],status,base=PROJECT_ORIGIN+mode)
        read(SPIRITUAL,403);read(DRAFT,403)
        self.assertEqual(base64.b64decode(read(ORIGINAL)['sceneReference']['base64']),sample)
        self.assertEqual(read(ORIGINAL)['spiritualRequirements'],p['spiritualRequirements'])
        results={}
        # Deliberately publish corrected pixel before spiritual to prove no
        # branch dependency and that final verification waits for both.
        for number,mode in enumerate((ORIGINAL,DRAFT,PIXEL,SPIRITUAL),2):
            raw=png(number,width,height);artifact=make(raw)
            if mode in (SPIRITUAL,DRAFT):
                self.assertEqual(read(mode)['sourceSha256'],results[ORIGINAL]['sha256'])
                self.assertEqual(base64.b64decode(read(mode)['base64']),results[ORIGINAL]['raw'])
            elif mode==PIXEL:
                self.assertEqual(read(mode)['sourceSha256'],results[DRAFT]['sha256'])
                self.assertEqual(call('/asset',tickets[mode],binary=True,base=PROJECT_ORIGIN+mode),results[DRAFT]['raw'])
            result=call('',{**tickets[mode],'artifact':artifact},base=PROJECT_ORIGIN+mode)
            with sqlite3.connect(db) as cx:
                cx.execute("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?",
                           (result['resultRef'],tickets[mode]['claim']['taskId']))
            results[mode]={'raw':raw,'sha256':artifact['sha256']}
            if mode==ORIGINAL:
                # A kept PNG alone is not sufficient for a new request.
                alt='request.official.'+'7'*64
                variant_request={**p,'sourceSceneSha256':results[ORIGINAL]['sha256']}
                register(alt,variant_request,'background.pixel.workflow')
                call('/read',claim(alt,variant_request,'background_original'),403,base=PROJECT_ORIGIN+ORIGINAL)
            if mode==PIXEL:call('/result',{'officialRequestId':lead},403,base=PROJECT_ORIGIN+PIXEL)
        full=call('/result',{'officialRequestId':lead},base=PROJECT_ORIGIN+PIXEL)
        self.assertEqual(full['manifest']['variant'],'pixel')
        self.assertEqual(full['manifest']['sourceSha256'],results[DRAFT]['sha256'])
        self.assertEqual(full['manifest']['parentRequestId'],lead)
        read_variant=call('/read',claim(alt,variant_request,'background_original'),base=PROJECT_ORIGIN+ORIGINAL)
        self.assertEqual(read_variant['sceneReference']['sha256'],results[ORIGINAL]['sha256'])
        self.assertEqual(base64.b64decode(read_variant['sceneReference']['base64']),results[ORIGINAL]['raw'])
        derivative_claim=claim(alt,variant_request,'background_original')
        rendered=make(png(11,width,height))
        posted=call('',{**derivative_claim,'artifact':rendered},base=PROJECT_ORIGIN+ORIGINAL)
        self.assertTrue(posted['ok'])
        self.assertEqual(call('/reconcile',derivative_claim,base=PROJECT_ORIGIN+ORIGINAL)['resultRef'],posted['resultRef'])
        invalid='request.official.'+'8'*64
        draft_ref={**p,'sourceSceneSha256':results[DRAFT]['sha256']}
        register(invalid,draft_ref,'background.pixel.workflow')
        call('/read',claim(invalid,draft_ref,'background_original'),403,base=PROJECT_ORIGIN+ORIGINAL)
        slots={x[0]:x[2] for x in modes}
        visible={slots[m]:results[m]['sha256'] for m in (SPIRITUAL,PIXEL)}
        anchor=visible['pixel']
        self.assertEqual(call('/background-status',{'backgroundSha256':anchor,'references':visible}),{'ok':True})
        call('/background-status',{'backgroundSha256':results[ORIGINAL]['sha256'],'references':visible},403)
        call('/background-status',{'backgroundSha256':anchor,'references':{'spiritual':results[DRAFT]['sha256']}},403)
        call('/background-status',{'backgroundSha256':anchor,'references':{'spiritual':sample_art['sha256']}},403)
        animation={'schemaVersion':'ngs.background-animation-workflow.v3','projectId':'binari', 'backgroundSha256':anchor,
                   'references':visible,'motionPrompt':'창문 너머 안개가 지나간다','playback':{'durationFrames':84,'speedCurve':[{'frame':0,'rate':1/6}], 'cameraCurve':[{'frame':0,'x':.5,'y':.5,'zoom':1}]}}
        mid='request.official.'+'6'*64;register(mid,animation,'background.animation.workflow')
        req=claim(mid,animation,'background_animation_spiritual_wan')
        self.assertEqual(call('/read',req)['sourceSha256'],visible['spiritual'])
        self.assertEqual(call('/asset',req,binary=True),results[SPIRITUAL]['raw'])
        with sqlite3.connect(db) as cx:
            cx.execute("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE official_request_id=? AND task_key IN (?,?)",
                ('background.transient.'+'b'*64,mid,'background_animation_spiritual_wan','background_animation_spiritual_upscale'))
        pub=claim(mid,animation,'background_animation_spiritual_publish')
        frame=png(20,256,256);proof={'bytes':len(frame),'sha256':sha(frame)}
        frames=[]
        for i in range(8):
            row={**proof,'index':i}
            call('/frame',{**pub,'frame':{**row,'base64':base64.b64encode(frame).decode()}})
            frames.append(row)
        sid='request.official.'+digest([mid,'background_animation_spiritual'])
        group={'requestId':mid,'variant':'spiritual','backgroundSha256':anchor}
        manifest={'schemaVersion':'ngs.cinematic-sequence-result.v1','projectId':'binari','officialRequestId':sid,
            'sourceSha256':visible['spiritual'],'group':group,'width':256,'height':256,'masterFps':24,
            'frameCount':8,'upscale':{'model':'seedvr2-7b-fp16','scale':2,'sourceWidth':128,'sourceHeight':128},
            'frames':frames,'playback':animation['playback']}
        result=call('',{**pub,'manifest':manifest})
        self.assertEqual(result['resultRef'],'binari/cinematics/sequences/'+sid+'/manifest.json')
        with sqlite3.connect(db) as cx:
            cx.execute("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?",(result['resultRef'],pub['claim']['taskId']))
        self.assertEqual(call('/result',{'officialRequestId':sid,'group':group})['manifest'],manifest)

    def test_background_two_independent_pinned_deletes_and_no_resurrection(self):
        from project_data_service.workflow_file_delete import BACKGROUND_ROOT
        from project_data_service.single_target_delete import PATH as DELETE_PATH
        from project_data_service.filex_read import canonical,digest
        root,db,claim,call,_,_=self.sequence(background=True)
        raw=png(1,1536,1024); h=sha(raw)
        artifact={'sha256':h,'bytes':len(raw),'width':1536,'height':1024,'base64':base64.b64encode(raw).decode()}
        generation={'claim':claim,'artifact':artifact}
        base=PROJECT_ORIGIN+BACKGROUND
        call('',generation,base=base)
        self.assertEqual(call('/background',None,base=DELETE_PATH)['roots'],[BACKGROUND_ROOT])
        self.assertEqual(call('',None,base=DELETE_PATH)['roots'],[])
        def offer(label,suffix,source=OID):
            oid='request.official.'+label*64
            tid='workflow.task.'+digest([oid,'file_delete'])
            t={'root':BACKGROUND_ROOT,'path':h+suffix,'kind':'file'}
            inp={'target':t,'expected':{'sourceRequestId':source}}
            p={'schemaVersion':'ngs.file-delete.v1','projectId':'binari',**inp}
            with sqlite3.connect(db) as conn:
                conn.execute("INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,1,'planned',1,NULL)",
                             (oid,'binari','file.delete',p['schemaVersion'],canonical(p).decode(),digest(p)))
                conn.execute("INSERT INTO workflow_tasks (task_id,official_request_id,task_key,task_type,worker_type,task_input,depends_on_task_id,updated_at,result_ref,status) VALUES(?,?,'file_delete','file.delete','file',?,NULL,20,NULL,'running')",
                             (tid,oid,canonical(inp).decode()))
            return {'target':t,'claim':{'officialRequestId':oid,'taskId':tid,'projectId':'binari',
                                       'payloadSha256':digest(p),'claimStamp':20}}
        call('',offer('5','.json','request.official.'+'6'*64),409,base=DELETE_PATH)
        image=root/'backgrounds'/(h+'.png'); metadata=root/'backgrounds'/(h+'.json')
        self.assertTrue(image.exists() and metadata.exists())
        meta_delete=offer('7','.json')
        meta_result=call('',meta_delete,base=DELETE_PATH)
        self.assertTrue(meta_result['targetAbsent'])
        self.assertFalse(metadata.exists())
        self.assertEqual(image.read_bytes(),raw)
        self.assertEqual(call('',meta_delete,base=DELETE_PATH),meta_result)
        self.assertTrue(call('',offer('8','.png'),base=DELETE_PATH)['targetAbsent'])
        self.assertFalse(image.exists())
        call('',generation,503,base=base)
        self.assertFalse(metadata.exists() or image.exists())

    def test_background_directory_delete_publication_via_pds_and_no_resurrection(self):
        from project_data_service.workflow_file_delete import BACKGROUND_ROOT
        from project_data_service.single_target_delete import PATH as DELETE_PATH
        from project_data_service.filex_read import canonical,digest
        root,db,claim,call,_,_=self.sequence(background=True)
        raw=png(1,1536,1024); h=sha(raw)
        artifact={'sha256':h,'bytes':len(raw),'width':1536,'height':1024,'base64':base64.b64encode(raw).decode()}
        generation={'claim':claim,'artifact':artifact}
        base=PROJECT_ORIGIN+BACKGROUND
        call('',generation,base=base)
        from media_store import CinematicProjectStore
        CinematicProjectStore(root).migrate_background_layout()
        self.assertEqual(call('/background',None,base=DELETE_PATH)['roots'],[BACKGROUND_ROOT])
        self.assertEqual(call('',None,base=DELETE_PATH)['roots'],[])
        def offer(label,source=OID):
            oid='request.official.'+label*64
            tid='workflow.task.'+digest([oid,'file_delete'])
            t={'root':BACKGROUND_ROOT,'path':h,'kind':'directory'}
            inp={'target':t,'expected':{'sourceRequestId':source}}
            p={'schemaVersion':'ngs.file-delete.v1','projectId':'binari',**inp}
            with sqlite3.connect(db) as conn:
                conn.execute("INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,1,'planned',1,NULL)",
                             (oid,'binari','file.delete',p['schemaVersion'],canonical(p).decode(),digest(p)))
                conn.execute("INSERT INTO workflow_tasks (task_id,official_request_id,task_key,task_type,worker_type,task_input,depends_on_task_id,updated_at,result_ref,status) VALUES(?,?,'file_delete','file.delete','file',?,NULL,20,NULL,'running')",
                             (tid,oid,canonical(inp).decode()))
            return {'target':t,'claim':{'officialRequestId':oid,'taskId':tid,'projectId':'binari',
                                       'payloadSha256':digest(p),'claimStamp':20}}
        call('',offer('5','request.official.'+'6'*64),409,base=DELETE_PATH)
        folder=root/'backgrounds'/h
        self.assertEqual((folder/'source.png').read_bytes(),raw)
        deletion=offer('7')
        receipt=call('',deletion,base=DELETE_PATH)
        self.assertTrue(receipt['targetAbsent'])
        self.assertFalse(folder.exists())
        self.assertEqual(call('',deletion,base=DELETE_PATH),receipt)
        archives=list((root/'backgrounds'/'.versions').glob('*/target/'+h+'/source.png'))
        self.assertEqual(len(archives),1)
        self.assertEqual(archives[0].read_bytes(),raw)
        call('',generation,503,base=base)
        self.assertFalse(folder.exists())

    def test_source_reconcile_fences_late_publish_and_preserves_already_stored_png(self):
        root,db,claim,call,_,_=self.sequence(source_job=True)
        base=PROJECT_ORIGIN+SOURCE
        raw=png(1,1536,768)
        artifact={'sha256':sha(raw),'bytes':len(raw),'width':1536,'height':768,'base64':base64.b64encode(raw).decode()}
        offer={'claim':claim,'artifact':artifact}
        receipt=root/'.source-receipts'/(OID+'.json')
        path=root/'scenes'/artifact['sha256']/'source.png'
        ref='binari/cinematics/sources/'+artifact['sha256']+'.json'
        call('/reconcile',{'claim':{**claim,'claimStamp':4}},403,base=base)
        self.assertEqual(call('/reconcile',{'claim':claim},base=base),{'state':'absent_fenced'})
        self.assertEqual(call('/reconcile',{'claim':claim},base=base),{'state':'absent_fenced'})
        call('',offer,503,base=base)
        self.assertFalse(receipt.exists())
        self.assertFalse(path.exists())
        with sqlite3.connect(db) as conn:conn.execute('UPDATE workflow_tasks SET updated_at=6')
        current={**claim,'claimStamp':6}
        self.assertEqual(call('',{**offer,'claim':current},base=base),{'ok':True,'resultRef':ref})
        self.assertEqual(call('/reconcile',{'claim':current},base=base),{'state':'published','resultRef':ref})
        self.assertEqual(path.read_bytes(),raw)
        # An intent with a missing artifact is not a no-write proof.
        path.unlink()
        self.assertEqual(call('/reconcile',{'claim':current},503,base=base),{'error':'WORKFLOW_CINEMATIC_OUTCOME_UNCERTAIN'})
        self.assertTrue(receipt.exists())
        self.assertEqual(call('',{**offer,'claim':current},base=base),{'ok':True,'resultRef':ref})
        self.assertEqual(call('/reconcile',{'claim':current},base=base),{'state':'published','resultRef':ref})
        self.assertEqual(path.read_bytes(),raw)

    def test_claim_stages_frames_off_catalog_then_commits_exact_full_png_folder(self):
        root,db,claim,call,payload,still=self.sequence()
        self.assertEqual(call('',None),{'schemaVersion':'workflow.cinematic-sequence-write.v1','enabled':True})
        self.assertEqual(call('/read',{'claim':claim}),{k:payload[k] for k in ('sourceSha256','motionPrompt','playback')})
        self.assertEqual(call('/asset',{'claim':claim},binary=True),still)
        frames=[png(i) for i in range(45)]
        metas=[{'index':i,'bytes':len(raw),'sha256':sha(raw)} for i,raw in enumerate(frames)]
        manifest={'schemaVersion':'ngs.cinematic-sequence-result.v1','projectId':'binari','officialRequestId':OID,
                  'sourceSha256':payload['sourceSha256'],'width':128,'height':128,'masterFps':24,'frameCount':45,
                  'frames':metas,'playback':PLAYBACK}
        offer={'claim':claim,'manifest':manifest}
        def put(i,override=None,expected=200):
            raw=frames[i] if override is None else override
            return call('/frame',{'claim':claim,'frame':{'index':i,'bytes':len(raw),'sha256':sha(raw),'base64':base64.b64encode(raw).decode()}},expected)
        final=root/'sequences'/OID
        self.assertEqual(put(0),{'ok':True,'index':0,'sha256':metas[0]['sha256']})
        self.assertEqual(put(0),{'ok':True,'index':0,'sha256':metas[0]['sha256']})
        self.assertFalse(final.exists())
        call('',offer,503)
        self.assertFalse(final.exists())
        call('',{**offer,'claim':{**claim,'claimStamp':6}},403)
        put(0,png(47),503)
        for i in range(1,len(frames)):put(i)
        self.assertFalse(final.exists())
        call('',{**offer,'manifest':{**manifest,'playback':{**PLAYBACK,'durationFrames':140}}},403)
        ack=call('',offer)
        ref='binari/cinematics/sequences/'+OID+'/manifest.json'
        self.assertEqual(ack,{'ok':True,'resultRef':ref})
        self.assertEqual(call('',offer),ack)
        self.assertEqual(put(0),{'ok':True,'index':0,'sha256':metas[0]['sha256']})
        self.assertEqual(json.loads((final/'manifest.json').read_bytes()),manifest)
        self.assertFalse(list((root/'sequences').glob('.staged-*')))
        call('/result',{'officialRequestId':OID},403)
        with sqlite3.connect(db) as conn:conn.execute("UPDATE workflow_tasks SET status='completed',result_ref=?",(ref,))
        self.assertEqual(call('/result',{'officialRequestId':OID}),{'ok':True,'resultRef':ref,'manifest':manifest})
        for f,original in zip(sorted((final/'frames').glob('*.png')),frames):
            self.assertEqual(f.read_bytes(),original)
        self.assertEqual((root/'sources'/(payload['sourceSha256']+'.png')).read_bytes(),still)
        before=(final/'manifest.json').read_bytes()
        self.assertEqual(call('',None,base=PLAYBACK_PATH),{'enabled':True,'schemaVersion':'workflow.cinematic-playback-write.v1'})
        self.assertEqual(call('/target-status',{'sequenceId':OID,'expectedRevision':0},base=PLAYBACK_PATH),
                         {'ok':True,'sequenceId':OID,'revision':0})
        def stage_update(suffix,expected):
            original={'schemaVersion':'ngs.cinematic-playback-update.v1','projectId':'binari','sequenceId':OID,
                      'expectedRevision':expected,'playback':{**PLAYBACK,'durationFrames':200+expected}}
            edit_id='request.official.'+suffix*64
            js="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {canonical,sha} from './workflow-planner/envelope.mjs';
const [file,oid,raw]=process.argv.slice(1),payload=JSON.parse(raw),s=new PlannerStore(file,{cinematicEnabled:true});
const payloadSha256=sha(canonical(payload));
s.stage({officialRequestId:oid,projectId:'binari',requestType:'cinematic.playback.update',
 schemaVersion:payload.schemaVersion,payload,payloadSha256,registeredAt:1,status:'registered'});
s.acknowledge(oid);
const taskId=s.db.prepare('SELECT task_id FROM workflow_tasks WHERE official_request_id=?').get(oid).task_id;
s.db.prepare('UPDATE workflow_tasks SET status=?,updated_at=? WHERE task_id=?').run('running',6,taskId);
console.log(JSON.stringify({officialRequestId:oid,projectId:'binari',taskId,payloadSha256,claimStamp:6}));
s.close();"""
            cl=json.loads(subprocess.run(['node','--input-type=module','-e',js,str(db),edit_id,json.dumps(original)],
                          cwd=REPO,check=True,capture_output=True).stdout)
            return original,cl
        update,selected=stage_update('5',0)
        path='binari/cinematics/sequences/'+OID+'/timeline.json'
        run={'claim':selected}
        self.assertFalse((final/'timeline.json').exists())
        self.assertEqual(call('',run,base=PLAYBACK_PATH),{'ok':True,'resultRef':path})
        self.assertEqual(call('',run,base=PLAYBACK_PATH),{'ok':True,'resultRef':path})
        state=json.loads((final/'timeline.json').read_bytes())
        self.assertEqual(state,{'schemaVersion':'ngs.cinematic-playback-state.v1','projectId':'binari','sequenceId':OID,
                               'revision':1,'playback':update['playback']})
        _,conflicting=stage_update('6',0)
        self.assertEqual(call('',{'claim':conflicting},409,base=PLAYBACK_PATH),{'error':'WORKFLOW_CINEMATIC_PLAYBACK_CONFLICT'})
        self.assertEqual(call('/target-status',{'sequenceId':OID,'expectedRevision':0},409,base=PLAYBACK_PATH),
                         {'error':'WORKFLOW_CINEMATIC_PLAYBACK_CONFLICT'})
        with sqlite3.connect(db) as conn:conn.execute("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?",(path,selected['taskId']))
        self.assertEqual(call('/result',{'officialRequestId':selected['officialRequestId']},base=PLAYBACK_PATH),
                         {'ok':True,'resultRef':path,'state':state})
        _,next_edit=stage_update('7',1)
        self.assertEqual(call('',{'claim':next_edit},base=PLAYBACK_PATH),{'ok':True,'resultRef':path})
        self.assertEqual(call('/result',{'officialRequestId':selected['officialRequestId']},base=PLAYBACK_PATH),
                         {'ok':True,'resultRef':path,'state':state})
        self.assertEqual(json.loads((final/'timeline.json').read_bytes())['revision'],2)
        self.assertEqual((final/'manifest.json').read_bytes(),before)
        self.assertEqual(len(list((final/'frames').iterdir())),45)
        for f,original in zip(sorted((final/'frames').glob('*.png')),frames):self.assertEqual(f.read_bytes(),original)
        damaged=final/'frames'/'0044.png';damaged.write_bytes(png(18))
        call('/result',{'officialRequestId':OID},503)

if __name__=='__main__':unittest.main()
