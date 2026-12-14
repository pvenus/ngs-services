"""Request Service canonical intake -> Planner -> loopback PDS -> scoped Filex -> readback."""
import json
import os
from http.server import ThreadingHTTPServer
from pathlib import Path
import sqlite3
import subprocess
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from project_data_service.actor_contract import DIRECTIONS,PATH,CAP,wire
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_actor import WorkflowActor
from test_scope_registry import UnifiedFixture

REPO=Path(__file__).resolve().parents[1]
OID=lambda n:'request.official.'+n*64
SCRIPT="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {validateOfficialSubmit} from './request-service/request-envelope.mjs';
const [path,officialRequestId,body,requestType,claim]=process.argv.slice(1),payload=JSON.parse(body),s=new PlannerStore(path);
const {schemaVersion,payloadSha256}=validateOfficialSubmit({sourceId:'local',idempotencyKey:officialRequestId,payload,requestType});
s.stage({officialRequestId,requestType,projectId:'binari',schemaVersion,payload,payloadSha256,registeredAt:1,status:'registered'});
s.acknowledge(officialRequestId);
const task=s.db.prepare('SELECT * FROM workflow_tasks WHERE official_request_id=?').get(officialRequestId);
if(task.task_key!=='actor_metadata'||task.worker_type!=='document'||task.task_type!==requestType)throw Error('bad task binding');
if(claim==='1')s.db.prepare("UPDATE workflow_tasks SET status='running',updated_at=11 WHERE task_id=?").run(task.task_id);
console.log(JSON.stringify({officialRequestId,projectId:'binari',taskId:task.task_id,payloadSha256,claimStamp:11}));s.close();"""

class ActorWorkflowFixture(UnifiedFixture):
    def test_create_stale_update_and_independent_readback(self):
        db=self.root/'actor-planner.sqlite'
        worker_root=Path(os.environ['NGS_ACTOR_E2E_WORKERS']) if os.environ.get('NGS_ACTOR_E2E_WORKERS') else None
        from concept_store import ConceptStore
        from test_workflow_audio_http import audio, wav
        from workflow_audio_store import AudioResult, digest, sha
        voice_id=OID('9');voice_wav=wav(.5)
        voice_store=AudioResult(ConceptStore(self.data/'concept'),self.data/'audio',
                                split={n:self.data/n for n in ('bgm','effect','tts')})
        voice_store.migrate_layout()
        voice={'officialRequestId':voice_id,'taskId':'workflow.task.'+digest([voice_id,'tts_voice_generate']),
               'projectId':'binari','payloadSha256':'a'*64,'title':'독립 음색','model':'qwen3-tts','voiceDirection':'자연스럽게',
               'referenceText':'이리 와.','language':'ko'}
        voice_store.tts_voice_publish({'binding':voice,'artifact':audio(voice_wav)})
        self.assertNotIn('npcId',json.loads((self.data/'tts'/voice_id/'metadata.json').read_bytes()))
        npc='npc.seojin';path=f'npcs/{npc}/spritesheets/{OID("f")}/se/pixel/frames'
        settings={'name':'서진','npcId':npc,'tts':{'id':voice_id,'sha256':sha(voice_wav)},'motions':[{'key':'run','framePercent':30,'durationMs':1250,'variants':{lane:{k:None if k!='e' else {'folderPath':path} for k in DIRECTIONS} for lane in ('pixel','quarter')}}]}
        create={'schemaVersion':'ngs.actor-generate.v1','projectId':'binari','settings':settings,'intent':'달리는 Actor 구성'}
        def stage(char,p,kind='actor.generate',claim=True):
            return json.loads(subprocess.check_output(['node','--input-type=module','-e',SCRIPT,str(db),OID(char),
                json.dumps(p),kind,str(int(claim))],cwd=REPO))
        first=stage('a',create,claim=not worker_root)
        db.chmod(0o600);st=db.stat()
        planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        def bind():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,'endpoint':self.origin,
                'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.workflow_actor=WorkflowActor(planner,writer_factory=bind)
        thread=Thread(target=app.serve_forever,daemon=True);thread.start()
        def stop():app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop)
        origin=f'http://127.0.0.1:{app.server_port}'
        def call(route,packet=None,expect=200,extra=None):
            req=Request(origin+route,data=None if packet is None else wire(packet),
                headers={**({} if packet is None else {'Content-Type':'application/json'}),**(extra or {})})
            try:
                with urlopen(req,timeout=10) as r:self.assertEqual(r.status,expect);return json.load(r)
            except HTTPError as e:
                with e:self.assertEqual(e.code,expect);return json.load(e)
        self.assertEqual(call(PATH),{'enabled':True,'schemaVersion':CAP})
        notes={'characterNotes':'근육보다 보폭을 강조'}
        call(PATH,{'claim':first,'content':notes},403,{'Origin':'http://localhost'})
        call(PATH,{'claim':{**first,'claimStamp':9},'content':notes},403)
        call(PATH+'/result',{'officialRequestId':OID('a')},403)
        if worker_root:
            worker="""const [dbPath,officialRequestId,taskId,url,operation,notes]=process.argv.slice(1);
const {runActorFromPath}=await import('./workflow-production/document/actor-worker.mjs');
const publishActor=(claim,content)=>fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({claim,content})}).then(async r=>{if(r.ok)return r.json();throw Error(await r.text())});
const result=await runActorFromPath({dbPath,officialRequestId,taskId,operation,pds:{publishActor},render:async()=>JSON.parse(notes)});
console.log(JSON.stringify(result));"""
            worked=json.loads(subprocess.check_output(['node','--input-type=module','-e',worker,str(db),OID('a'),first['taskId'],origin+PATH,
                'actor.generate',json.dumps(notes)],cwd=worker_root))
            self.assertEqual(worked['state'],'completed',worked)
            published={'ok':True,'resultRef':worked['resultRef']}
        else:
            published=call(PATH,{'claim':first,'content':notes})
        ref=f'binari/actors/{OID("a")}/metadata.json'
        self.assertEqual(published,{'ok':True,'resultRef':ref})
        self.assertEqual(call(PATH+'/result',{'officialRequestId':OID('a')}),published)
        self.call('/v1/scopes/ui/workflow/actors','media',{},status=404)
        f=self.data/'actors'/OID('a')/'metadata.json'
        record=json.loads(f.read_bytes())
        self.assertEqual(record,{'schemaVersion':'ngs.actor-metadata.v1','projectId':'binari','actorId':OID('a'),
                         'officialRequestId':OID('a'),'revision':1,'settings':settings,'intent':create['intent'],**notes})
        update={'schemaVersion':'ngs.actor-update.v1','projectId':'binari','settings':{**settings,'name':'서진 수정','movement':{'walkSpeed':80,'runSpeed':160},'displayScalePercent':75},
                'actorId':OID('a'),'expectedRevision':1,'expectedOfficialRequestId':OID('a'),'characterNotes':'확정 설명'}
        next_=stage('b',update,'actor.update')
        call(PATH,{'claim':next_,'content':notes},403)
        # Invalid write does not replace the originally published Actor.
        self.assertEqual(json.loads(f.read_bytes()),record)
        next_=stage('c',update,'actor.update')
        self.assertEqual(call(PATH,{'claim':next_,'content':{'characterNotes':update['characterNotes']}}),published)
        current=json.loads(f.read_bytes())
        self.assertEqual(current,{**record,'settings':update['settings'],'revision':2,'officialRequestId':OID('c'),
                                  'characterNotes':update['characterNotes']})
        self.assertEqual(call(PATH+'/result',{'officialRequestId':OID('c')}),published)
        self.assertEqual(call(PATH+'/result',{'officialRequestId':OID('a')}),published)
        verify_planner="""import {PlannerStore} from './workflow-planner/planner.mjs';
const [path,route]=process.argv.slice(1);
const configured=await import('./workflow-planner/cinematic-readback.mjs');
const original=globalThis.fetch;
globalThis.fetch=(u,opts)=>original(route+new URL(u).pathname,opts);
const s=new PlannerStore(path,{readCinematicPublication:configured.readCinematicPublication});
const rows=s.terminalReady();
console.log(JSON.stringify(await Promise.all(rows.map(async r=>[r.official_request_id,await s.verifyCompletion(r)]))));
s.close();"""
        settled=json.loads(subprocess.check_output(['node','--input-type=module','-e',verify_planner,str(db),origin],cwd=REPO))
        self.assertEqual(sorted(settled),[[OID('a'),True],[OID('c'),True]])
        stale=stage('d',update,'actor.update')
        call(PATH,{'claim':stale,'content':{'characterNotes':update['characterNotes']}},409)
        self.assertEqual(json.loads(f.read_bytes()),current)
        with sqlite3.connect(db) as q:
            successful=q.execute("SELECT COUNT(*) FROM workflow_tasks WHERE task_key='actor_metadata' AND status='completed' AND result_ref=?",(ref,)).fetchone()[0]
        self.assertEqual(successful,2)

    def test_actor_journal_recovers_only_a_committed_proposal_and_replays_exactly(self):
        from unittest.mock import patch
        from actor_store import call as storage
        from media_store import CinematicProjectStore
        from server import Conflict
        root=self.data/'cinematics';s=CinematicProjectStore(root)
        s.production_roots={'actors':self.data/'actors'}
        aid=OID('a');head=self.data/'actors'/aid/'metadata.json';pending=root/'.actor-pending'/(aid+'.json')
        initial={'schemaVersion':'ngs.actor-metadata.v1','projectId':'binari','actorId':aid,'officialRequestId':aid,
                 'revision':1,'settings':{'name':'서진','npcId':'npc.seojin','tts':None,'motions':[]},
                 'intent':'Actor 설정','characterNotes':'먼저 받은 설명'}
        proof={'actorId':aid,'officialRequestId':aid,'revision':1}
        write=s.write
        def interrupted(path,value):
            if path==head:raise OSError('fixture cut before head')
            return write(path,value)
        with patch.object(s,'write',side_effect=interrupted),self.assertRaises(OSError):
            storage(s,'publish',{'expected':None,'state':initial})
        self.assertTrue(pending.is_file())
        with self.assertRaises(FileNotFoundError):storage(s,'result',proof)
        retried=storage(s,'publish',{'expected':None,'state':{**initial,'characterNotes':'재시도 결과'}})
        self.assertEqual(retried,initial)
        self.assertEqual(storage(s,'result',proof),initial)
        self.assertFalse(pending.exists())
        updated={**initial,'officialRequestId':OID('b'),'revision':2,'characterNotes':'메모 수정'}
        expected={'revision':1,'officialRequestId':aid}
        def interrupted_after_head(path,value):
            if path.parent.parent.name=='.actor-receipts':raise OSError('fixture cut after head')
            return write(path,value)
        with patch.object(s,'write',side_effect=interrupted_after_head),self.assertRaises(OSError):
            storage(s,'publish',{'expected':expected,'state':updated})
        newer_proof={'actorId':aid,'officialRequestId':OID('b'),'revision':2}
        self.assertEqual(json.loads(head.read_bytes()),updated)
        with self.assertRaises(FileNotFoundError):storage(s,'result',newer_proof)
        with self.assertRaises(Conflict):
            storage(s,'publish',{'expected':expected,'state':{**updated,'officialRequestId':OID('c')}})
        self.assertFalse(pending.exists())
        self.assertEqual(storage(s,'result',newer_proof),updated)
        self.assertEqual(storage(s,'result',proof),initial)
