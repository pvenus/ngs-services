"""Real Request validation, Planner, audio claim, PDS and Filex fixture; model mocked only."""
import json,os,sqlite3,subprocess
from unittest import skipUnless
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from concept_store import ConceptStore
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_audio_tts import AudioTtsVoice,PATH,CAP,SAMPLE,DRAMA_REVISION,QWEN_CONFIG_SHA,voice_enabled,dialogue_enabled
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from test_scope_registry import UnifiedFixture
from test_workflow_audio_http import wav
from workflow_audio_store import AudioResult,sha

REPO=Path(__file__).resolve().parents[1]

class TtsVoiceFixture(UnifiedFixture):
    def test_macos_auto_activation_requires_verified_local_runtime(self):
        options=dict(home=self.root,system='Darwin',machine='arm64')
        for folder,pin,ready,other in (
            ('qwen3-tts-voice-design',QWEN_CONFIG_SHA,voice_enabled,dialogue_enabled),
            ('drama3-tts-voice-design',DRAMA_REVISION,dialogue_enabled,voice_enabled),
        ):
            root=self.root/'Workspaces/Workers/runtime'/folder
            root.mkdir(parents=True,mode=0o700)
            self.assertFalse(ready('auto',True,**options))
            marker=root/'verified.offline'
            marker.write_text(pin+'\n'); marker.chmod(0o600)
            self.assertTrue(ready('auto',True,**options))
            self.assertFalse(other('auto',True,**options))
            self.assertFalse(ready('0',True,**options))
            self.assertFalse(ready('auto',False,**options))
            self.assertFalse(ready('auto',True,**{**options,'system':'Linux'}))
            untrusted=self.root/(folder+'-untrusted')
            marker.rename(untrusted); marker.symlink_to(untrusted)
            self.assertFalse(ready('auto',True,**options))

    @skipUnless(os.environ.get("NGS_TTS_E2E_WORKERS"),"set NGS_TTS_E2E_WORKERS to the exact Workers checkout")
    def test_formal_voice_request_claim_output_and_exact_lifecycle(self):
        self._formal_voice_lifecycle(False)

    @skipUnless(os.environ.get("NGS_TTS_E2E_WORKERS"),"set NGS_TTS_E2E_WORKERS to the exact Workers checkout")
    def test_model_oom_records_actual_failure_without_publishing(self):
        self._formal_voice_lifecycle(True)

    def _formal_voice_lifecycle(self, oom):
        store=AudioResult(ConceptStore(self.data/'concept'),self.data/'audio',
                         split={n:self.data/n for n in ('bgm','effect','tts')})
        store.migrate_layout()
        db=self.root/'planner.sqlite'
        fixture=self.root/'fixture.wav'
        raw=wav(1.25,24000,amplitude=2048);fixture.write_bytes(raw)
        node="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {validateOfficialSubmit,validateVerifiedSpaceSubmit} from './request-service/request-envelope.mjs';
const [path]=process.argv.slice(1), store=new PlannerStore(path);
const requestType='audio.tts.voice.generate',officialRequestId='request.official.'+'c'.repeat(64),projectId='binari';
const payload={projectId,schemaVersion:'ngs.audio-tts-voice.v1',npcId:'npc.seojin-fixture',label:'서진 기준 음성',voiceDirection:'낮고 차분한 중년의 목소리'};
const env={sourceId:'local',idempotencyKey:'seojin-tts-fixture',requestType,payload};
const accepted=validateOfficialSubmit(env);
for(const p of [{...payload,provider:'external'},{...payload,referenceUrl:'https://example.com/a.wav'}]){
 let bad=false;try{validateOfficialSubmit({...env,payload:p})}catch{bad=true}if(!bad)throw Error('unsafe override accepted');
}
const hosted=validateVerifiedSpaceSubmit({...env,sourceId:'space'});
if(hosted.payloadSha256!==accepted.payloadSha256)throw Error('verified Space contract diverged');
let bad=false;try{validateOfficialSubmit({...env,sourceId:'space'})}catch{bad=true}if(!bad)throw Error('unverified Space accepted');
store.stage({officialRequestId,projectId,requestType,schemaVersion:payload.schemaVersion,payload,payloadSha256:accepted.payloadSha256,status:'registered',registeredAt:1});
store.acknowledge(officialRequestId);
console.log(JSON.stringify({officialRequestId,taskId:store.db.prepare('select task_id from workflow_tasks').get().task_id}));
store.close();"""
        target=json.loads(subprocess.check_output(['node','--input-type=module','-e',node,str(db)],cwd=REPO))
        db.chmod(0o600);st=db.stat()
        verifier=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        def bind():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'concept'/'writer_token'),'writerScope':'audio'})
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.workflow_audio_tts_voice=AudioTtsVoice(verifier,bind,lambda:{'characters':[
          {'id':'npc.seojin-fixture','name':'서진','planningCategories':[
             {'name':'인물 기획','planningRole':'overview','content':'살아 있는 자를 지킨다.'},
             {'name':'삭제된 계획','content':'이전 음성','lifecycleState':'deleted'}]},
          {'id':'npc.other','name':'다른 인물','planningCategories':[{'content':'다른 자료'}]}]})
        thread=Thread(target=app.serve_forever,daemon=True);thread.start()
        def stop():app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop)
        url=f'http://127.0.0.1:{app.server_port}{PATH}'
        with urlopen(url) as r:self.assertEqual(json.load(r),{'enabled':True,'schemaVersion':CAP})
        q=Request(url,data=b'{}',headers={'Content-Type':'application/json','Origin':'https://example.com'})
        with self.assertRaises(HTTPError) as e:urlopen(q)
        self.assertEqual(e.exception.code,403)
        workers=Path(os.environ['NGS_TTS_E2E_WORKERS'])
        worker="""import {readFileSync} from 'node:fs';
import {nextAudioFromPath,runAudioFromPath} from './workflow-production/candidate-audio-resident/audio-worker.mjs';
import {audioPorts,requestLocalJson} from './workflow-production/candidate-audio-resident/audio-ports.mjs';
const [dbPath,port,fixture,mode]=process.argv.slice(1);
if(nextAudioFromPath(dbPath,{generate:false})!==null)throw Error('ordinary audio claimed TTS');
const target=nextAudioFromPath(dbPath,{generate:false,ttsVoice:true});
const pds=audioPorts({transport:options=>requestLocalJson({...options,port:Number(port)})});
if(!await pds.capabilityTtsVoice())throw Error('missing capability');
const cues=[{cue:'low calm Korean voice',text:'쉿, 숨을 죽여라.'},{cue:'quiet reassurance',text:'내 손을 놓지 마라.'}];
const result=await runAudioFromPath({dbPath,...target,pds,composeTts:({voiceDirection,planning})=>{
 if(!voiceDirection.startsWith('낮고')||!planning.includes('살아 있는 자')||planning.includes('이전 음성')||planning.includes('다른 자료'))throw Error('wrong context');
 return cues;
},adapters:{ttsVoice:({text,instruct,language})=>{
 if(language!=='ko'||text!=='쉿, 숨을 죽여라. 내 손을 놓지 마라.'||
  !instruct.includes('low calm Korean voice')||!instruct.includes('낮고 차분한 중년의 목소리'))throw Error('wrong Qwen input');
 if(mode==='oom')throw Error('AUDIO_TTS_MEMORY_EXHAUSTED');
 return {wav:readFileSync(fixture)};
}}});
console.log(JSON.stringify(result));"""
        result=json.loads(subprocess.check_output(['node','--input-type=module','-e',worker,str(db),str(app.server_port),str(fixture),"oom" if oom else "success"],cwd=workers))
        root=self.data/'tts'/target['officialRequestId']
        expected='canonical-files/binari/tts/'+target['officialRequestId']+'/metadata.json'
        if oom:
            self.assertEqual(result,{'state':'failed','taskId':target['taskId'],'code':'AUDIO_TTS_RENDER_FAILED',
                                     'providerPhase':'render','providerCode':'AUDIO_TTS_MEMORY_EXHAUSTED'})
            self.assertFalse(root.exists())
            with sqlite3.connect(db) as conn:
                status, ref=conn.execute('select status,result_ref from workflow_tasks').fetchone()
                self.assertEqual((status,ref),('failed',None))
            return
        self.assertEqual(result,{'state':'handed_off','taskId':target['taskId'],'resultRef':expected})
        with sqlite3.connect(db) as conn:
            self.assertEqual(conn.execute('select status,result_ref,save_started_at from workflow_tasks').fetchone(),('completed',expected,None))
        meta=json.loads((root/'metadata.json').read_bytes())
        self.assertEqual((meta['ttsKind'],meta['referenceText'],meta['audio']['sha256']),('voice','쉿, 숨을 죽여라. 내 손을 놓지 마라.',sha(raw)))
        self.assertEqual(meta['performanceText'],'[low calm Korean voice] 쉿, 숨을 죽여라. [quiet reassurance] 내 손을 놓지 마라.')
        self.assertNotEqual(meta['referenceText'],SAMPLE)
        self.assertEqual((root/'audio.wav').read_bytes(),raw)
        self.assertEqual(store._catalog('tts')['entries'],{target['officialRequestId']:{'sha256':sha((root/'metadata.json').read_bytes())}})
        check="import {PlannerStore} from './workflow-planner/planner.mjs';const s=new PlannerStore(process.argv[1]);console.log(JSON.stringify(s.terminalReady()));s.close();"
        ready=json.loads(subprocess.check_output(['node','--input-type=module','-e',check,str(db)],cwd=REPO))
        self.assertEqual(ready,[{'official_request_id':target['officialRequestId']}])
