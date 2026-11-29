"""Actual loopback typed Planner/PDS/scoped Filex title route with stored claim proofs."""
import base64,hashlib,json,os,sqlite3,struct,subprocess,zlib
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_file_update import WorkflowFileUpdate,PATH as UPDATE
from project_data_service.workflow_title import WorkflowTitle,PATH,CAP
from project_data_service.workflow_audio_effect import AudioEffect,PATH as EFFECT,SCHEMA as EFFECT_CAP,STAGE as EFFECT_STAGE,READ as EFFECT_READ,TRIM as EFFECT_TRIM
from test_workflow_audio_http import wav as effect_wav,audio as effect_artifact
from test_scope_registry import UnifiedFixture
REPO=Path(__file__).resolve().parents[1]
OID=lambda n:'request.official.'+n*64
def sha(raw):return hashlib.sha256(raw).hexdigest()
def rawjson(value):return json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()

def png(color):
    def chunk(code,data):
        return struct.pack('>I',len(data))+code+data+struct.pack('>I',zlib.crc32(code+data))
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',1,1,8,6,0,0,0))+
            chunk(b'IDAT',zlib.compress(bytes((0,color,50,75,255))))+chunk(b'IEND',b''))

class TitleWorkflowFixture(UnifiedFixture):
    def test_pin_generation_revision_compare_and_swap_and_readback(self):
        p=json.loads((REPO/'contracts/title-generate.v1.fixture.json').read_text())
        c=p['content'];sid=c['background']['sequence']['id'];source='1'*64
        cinema=self.data/'cinematics';loc=cinema/'scene-index'/'sequences'/(sid+'.json')
        loc.parent.mkdir(parents=True)
        loc.write_bytes(rawjson({'sourceSha256':source}))
        seq=cinema/'scenes'/source/'sequences'/sid/'manifest.json'
        seq.parent.mkdir(parents=True)
        immutable={'schemaVersion':'ngs.cinematic-sequence-result.v1','projectId':'binari','officialRequestId':sid,
                   'masterFps':24,'frameCount':2,'sourceSha256':source,'frames':[{'index':0},{'index':1}],
                   'playback':{'durationFrames':2,'speedCurve':[{'frame':0,'rate':1}]}}
        seq.write_bytes(rawjson(immutable));c['background']['sequence']['sha256']=sha(seq.read_bytes())
        bgm=c['bgm']['asset'];audio=self.data/'audio'/bgm['id'];audio.mkdir()
        # No audio parsing occurs here: the exact manifest + published raw bytes are the trust boundary.
        wav=b'RIFFxxxxxxxxWAVE';(audio/'audio.wav').write_bytes(wav)
        (audio/'metadata.json').write_bytes(rawjson({'schemaVersion':'ngs.audio-import-result.v1','id':bgm['id'],
          'projectId':'binari','audio':{'path':'audio.wav','sha256':sha(wav)}}));bgm['sha256']=sha(wav)
        for i,(kind,pin) in enumerate([('logo',c['logo']),('button',c['buttons'][0]['asset'])]):
            art=png(i+2);pin['sha256']=sha(art)
            manifest={'schemaVersion':'ngs.ui-asset-result.v1','projectId':'binari','officialRequestId':pin['id'],
                      'kind':kind,'title':'번들','sha256':pin['sha256'],'bytes':len(art),'width':1,'height':1,
                      'origin':'manual','designSha256':None}
            preexisting=self.data/'ui/assets'/pin['id']
            preexisting.mkdir(parents=True)
            (preexisting/'manifest.json').write_bytes(rawjson(manifest))
            (preexisting/'asset.png').write_bytes(art)
        db=self.root/'planner.sqlite'
        script="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {validateOfficialSubmit} from './request-service/request-envelope.mjs';
const [path,officialRequestId,body,requestType,claim]=process.argv.slice(1),payload=JSON.parse(body),s=new PlannerStore(path);
const {schemaVersion,payloadSha256}=validateOfficialSubmit({sourceId:'local',idempotencyKey:officialRequestId,payload,requestType});
s.stage({officialRequestId,requestType,projectId:'binari',schemaVersion,payload,payloadSha256,registeredAt:1,status:'registered'});
s.acknowledge(officialRequestId);
if(claim==='1')s.db.prepare("UPDATE workflow_tasks SET status='running',updated_at=11 WHERE official_request_id=? AND depends_on_task_id IS NULL").run(officialRequestId);
console.log(JSON.stringify({officialRequestId,projectId:'binari',taskId:s.db.prepare('SELECT task_id FROM workflow_tasks WHERE official_request_id=? AND depends_on_task_id IS NULL').get(officialRequestId).task_id,payloadSha256,claimStamp:11}));s.close();"""
        def stage(char,body,kind,claim=True):
            return json.loads(subprocess.check_output(['node','--input-type=module','-e',script,str(db),OID(char),json.dumps(body),kind,str(int(claim))],cwd=REPO))
        worker_root=Path(os.environ['NGS_TITLE_E2E_WORKERS']) if os.environ.get('NGS_TITLE_E2E_WORKERS') else None
        generated=stage('b',p,'title.generate',claim=not worker_root)
        db.chmod(0o600);st=db.stat()
        planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        def bind():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,'endpoint':self.origin,
              'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'ui'})
        def bind_audio():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,'endpoint':self.origin,
              'tokenFile':str(self.secret/'concept'/'writer_token'),'writerScope':'audio'})
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.workflow_audio_effect=AudioEffect(planner,bind_audio)
        app.workflow_title=WorkflowTitle(planner,writer_factory=bind)
        app.workflow_file_update=WorkflowFileUpdate(planner,title_factory=bind)
        thread=Thread(target=app.serve_forever,daemon=True);thread.start()
        def stop():app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop)
        origin=f'http://127.0.0.1:{app.server_port}'
        def call(route,packet=None,expect=200):
            req=Request(origin+route,data=None if packet is None else rawjson(packet),
                headers={} if packet is None else {'Content-Type':'application/json'})
            try:
                with urlopen(req,timeout=5) as r:self.assertEqual(r.status,expect);return json.load(r)
            except HTTPError as e:
                with e:self.assertEqual(e.code,expect);return json.load(e)
        self.assertEqual(call(PATH),{'enabled':True,'schemaVersion':CAP})
        call(PATH,{'claim':{**generated,'claimStamp':10},'content':c},403)
        def run_agent(claim,update=False):
            pds_route=UPDATE if update else PATH
            if worker_root:
                spec="""const [dbPath,officialRequestId,taskId,url,update]=process.argv.slice(1);
 const local=(packet)=>fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(packet)}).then(async r=>{if(r.ok)return r.json();throw Error(await r.text())});
 const params={dbPath,officialRequestId,taskId};
 const result=update==='1'?await (await import('./workflow-production/file/cinematic-playback-worker.mjs')).runManifestMutationFromPath({...params,operation:'file.update',pds:{updateExactMetadata:claim=>local({claim})}}):
    await (await import('./workflow-production/document/title-worker.mjs')).runTitleFromPath({...params,pds:{publishTitle:(claim,content)=>local({claim,content})}});
 console.log(JSON.stringify(result));"""
                result=json.loads(subprocess.check_output(['node','--input-type=module','-e',spec,str(db),claim['officialRequestId'],
                    claim['taskId'],origin+pds_route,str(int(update))],cwd=worker_root))
                self.assertEqual(result['state'],'completed',result)
                return {'ok':True,'resultRef':result['resultRef']}
            return call(pds_route,{'claim':claim,**({} if update else {'content':c})})
        first=run_agent(generated);aid=generated['officialRequestId']
        self.assertEqual(call(PATH+'/result',{'officialRequestId':aid}),first)
        root=self.data/'ui'/'titles'/aid
        self.assertEqual(json.loads((root/'metadata.json').read_text()),
                         {'id':aid,'revision':1,'officialRequestId':aid,'content':c})
        self.call('/v1/scopes/cinematics/workflow/ui/titles','media',{},status=404)
        update={'schemaVersion':'ngs.file-update.v1','projectId':'binari',
                'target':{'root':'canonical-files/binari/ui/titles','path':aid,'kind':'metadata'},
                'expected':{'revision':1,'officialRequestId':aid},'content':{**c,'background':{**c['background'],'framePercent':30}}}
        self.assertEqual(call(EFFECT),{'enabled':True,'schemaVersion':EFFECT_CAP})
        request={'schemaVersion':'ngs.audio-effect-generate.v1','projectId':'binari','title':'작은 방울',
                 'prompt':'A single bronze bell click','durationSeconds':.75}
        cue=stage('e',request,'audio.effect.generate',claim=not worker_root)
        active=effect_wav(seconds=.25,hz=8000,amplitude=200)
        cue_wav=effect_wav(seconds=.75,hz=8000,amplitude=0)
        cue_wav=cue_wav[:44+4000]+active[44:]+cue_wav[-4000:]
        cue_body={'claim':cue,'artifact':effect_artifact(cue_wav)}
        rejected=call(EFFECT_STAGE,{'claim':{**cue,'claimStamp':1},'artifact':cue_body['artifact']},422)
        self.assertEqual(rejected,{'error':'WORKFLOW_AUDIO_REJECTED_BEFORE_WRITE'})
        cue_id=cue['officialRequestId'];expected='canonical-files/binari/audio/effect/'+cue_id+'/metadata.json'
        call(EFFECT,cue_body,422)  # two-stage plans cannot bypass postprocessing
        raw_ref='workflow-stage/audio-effect/'+cue_id+'/'+sha(cue_wav)+'.wav'
        if worker_root:
            js_audio="""const [dbPath,officialRequestId,taskId,url,blob]=process.argv.slice(1);
const {runAudioFromPath}=await import('./workflow-production/candidate-audio-resident/audio-worker.mjs');
const stageEffect=async(claim,artifact)=>{const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({claim,artifact})});if(r.ok)return r.json();throw Error(await r.text());};
console.log(JSON.stringify(await runAudioFromPath({dbPath,officialRequestId,taskId,pds:{stageEffect},adapters:{effect:()=>({wav:Buffer.from(blob,'base64')})}})));"""
            reported=json.loads(subprocess.check_output(['node','--input-type=module','-e',js_audio,str(db),cue_id,cue['taskId'],
                origin+EFFECT_STAGE,cue_body['artifact']['base64']],cwd=worker_root))
            self.assertEqual((reported['state'],reported['resultRef']),('handed_off',raw_ref))
        else:
            self.assertEqual(call(EFFECT_STAGE,cue_body),{'ok':True,'resultRef':raw_ref})
        cue_path=self.data/'audio'/'effect'/cue_id
        self.assertFalse(cue_path.exists())
        with sqlite3.connect(db) as sql:
            trim=sql.execute("SELECT task_id FROM workflow_tasks WHERE official_request_id=? AND task_key='audio_effect_trim'",(cue_id,)).fetchone()[0]
            if not worker_root:sql.execute("UPDATE workflow_tasks SET status='running',updated_at=13 WHERE task_id=?",(trim,))
        if worker_root:
            js="""const [dbPath,officialRequestId,taskId,url]=process.argv.slice(1);
const {runEffectTrim,nextEffectTrim}=await import('./workflow-production/postprocess/effect-silence-worker.mjs');
const send=(suffix,body)=>fetch(url+suffix,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(async r=>{if(r.ok)return r.json();throw Error(await r.text())});
const next=nextEffectTrim(dbPath);
if(next?.officialRequestId!==officialRequestId||next.taskId!==taskId)throw Error('trim not selected');
console.log(JSON.stringify(await runEffectTrim({dbPath,officialRequestId,taskId,pds:{read:claim=>send('/read',{claim}),publish:body=>send('',body)}})));"""
            reported=json.loads(subprocess.check_output(['node','--input-type=module','-e',js,str(db),cue_id,trim,origin+EFFECT_TRIM],cwd=worker_root))
            self.assertEqual(reported['state'],'completed',reported)
        else:
            claim={**cue,'taskId':trim,'claimStamp':13}
            self.assertEqual(call(EFFECT_READ,{'claim':claim}),cue_body['artifact'])
            call(EFFECT_TRIM,{'claim':claim,'artifact':effect_artifact(active),'sourceSha256':sha(cue_wav),'startFrame':0},422)
            self.assertEqual(call(EFFECT_TRIM,{'claim':claim,'artifact':effect_artifact(active),'sourceSha256':sha(cue_wav),'startFrame':2000}),
                             {'ok':True,'resultRef':expected})
        cue_wav=(cue_path/'audio.wav').read_bytes()
        stored=json.loads((cue_path/'metadata.json').read_bytes())
        self.assertEqual((stored['kind'],stored['durationSeconds'],stored['audio']['sha256']),('effect',.75,sha(cue_wav)))
        self.assertEqual(stored['audio']['frames'],2048 if worker_root else 2000)
        self.assertEqual(stored['taskId'],trim)
        self.assertFalse((self.data/'audio'/cue_id).exists())
        call(EFFECT_STAGE,cue_body,422)  # cannot overwrite a completed claim
        update['content']['buttons']=[{**c['buttons'][0],'sound':{'asset':{'id':cue_id,'sha256':sha(cue_wav)},'volume':.7}},*c['buttons'][1:]]
        changed=stage('a',update,'file.update',claim=not worker_root)
        second=run_agent(changed,update=True)
        self.assertEqual(call(UPDATE+'/result',{'officialRequestId':changed['officialRequestId']}),second)
        self.assertEqual(call(PATH+'/result',{'officialRequestId':aid}),first)
        current=json.loads((root/'metadata.json').read_text())['content']
        self.assertEqual(current['background']['framePercent'],30)
        self.assertEqual(current['buttons'][0]['sound'],update['content']['buttons'][0]['sound'])
        self.assertEqual(json.loads((root/'.revisions'/'1.json').read_text())['content']['background']['framePercent'],0)
        stale=stage('9',update,'file.update')
        self.assertEqual(call(UPDATE,{'claim':stale},409),{'error':'TITLE_REVISION_OR_PIN_CONFLICT'})
        dirty={**p,'content':{**c,'background':{**c['background'],'sequence':{**c['background']['sequence'],'sha256':'0'*64}}}}
        bad=stage('8',dirty,'title.generate')
        self.assertEqual(call(PATH,{'claim':bad,'content':dirty['content']},409),{'error':'TITLE_REVISION_OR_PIN_CONFLICT'})
        self.assertFalse((self.data/'ui'/'titles'/bad['officialRequestId']).exists())
        with sqlite3.connect(db) as sql:
            rows=sql.execute('SELECT status,save_started_at FROM workflow_tasks ORDER BY official_request_id').fetchall()
        self.assertEqual(rows,[('failed',None),('failed',None),('completed',None),('completed',None),('completed',None),('completed',None)])
