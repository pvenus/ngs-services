"""Exact Actor deletion through the real file worker and scoped storage."""
import json
import os
import subprocess
from threading import Thread
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from pathlib import Path
from test_actor_workflow_http import OID,REPO
from test_scope_registry import UnifiedFixture
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.actor_contract import wire
from project_data_service.single_target_delete import ACTOR_CAPABILITY,SingleTargetDelete,PATH,SCHEMA
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_file_delete import ACTOR_ROOT,storage_provider

class ActorDeleteFixture(UnifiedFixture):
    def test_existing_story_bindings_protect_actor_and_exact_unbound_folder_moves_only_once(self):
        db=self.root/'actor-delete-planner.sqlite'
        oid=OID('a');sid=OID('b')
        settings={'name':'서진','npcId':'npc.seojin','tts':None,'motions':[]}
        actor={'schemaVersion':'ngs.actor-metadata.v1','projectId':'binari','actorId':oid,'officialRequestId':oid,
               'revision':1,'settings':settings,'intent':'설정','characterNotes':'캐릭터 설명'}
        actors='/v1/scopes/cinematics/workflow/actors'
        stories='/v1/scopes/cinematics/workflow/stories'
        self.call(actors,'media',{'expected':None,'state':actor})
        story={'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':sid,'officialRequestId':sid,'revision':1,
               'title':'길잡이','intent':'마을','script':{'roles':[{'id':'guide','label':'서진','description':'길잡이'}],
               'beats':[{'id':'line','kind':'dialogue','roleId':'guide','text':'이쪽입니다.','direction':'차분히'}]},
               'bindings':{'actors':[],'tts':[],'cinematics':[]}}
        self.call(stories,'media',{'expected':None,'state':story})
        pin={'revision':1,'officialRequestId':sid}
        blocked={**story,'officialRequestId':OID('c'),'revision':2,'bindings':{**story['bindings'],'actors':[{'roleId':'guide','actorId':oid}]}}
        self.call(stories,'media',{'expected':pin,'state':blocked})
        target={'root':ACTOR_ROOT,'path':oid,'kind':'directory'}
        packet={'projectId':'binari','schemaVersion':'ngs.file-delete.v1','target':target,'expected':{'revision':1,'officialRequestId':oid}}
        worker=os.environ.get('NGS_ACTOR_DELETE_WORKERS')
        stage_script="""import {validateOfficialSubmit} from './request-service/request-envelope.mjs';
import {PlannerStore} from './workflow-planner/planner.mjs';
const [path,officialRequestId,text,claim]=process.argv.slice(1),payload=JSON.parse(text),requestType='file.delete',s=new PlannerStore(path);
const {schemaVersion,payloadSha256}=validateOfficialSubmit({sourceId:'local',idempotencyKey:officialRequestId,payload,requestType});
s.stage({officialRequestId,requestType,projectId:'binari',schemaVersion,payload,payloadSha256,registeredAt:1,status:'registered'});
s.acknowledge(officialRequestId);
const task=s.db.prepare('SELECT * FROM workflow_tasks WHERE official_request_id=?').get(officialRequestId);
if(task.task_type!==requestType||task.worker_type!=='file')throw Error('delete graph mismatch');
if(claim==='1')s.db.prepare("UPDATE workflow_tasks SET status='running',updated_at=11 WHERE task_id=?").run(task.task_id);
console.log(JSON.stringify({officialRequestId,projectId:'binari',taskId:task.task_id,payloadSha256,claimStamp:11}));s.close();"""
        def stage(c,body=packet,manual=True):
            return json.loads(subprocess.check_output(['node','--input-type=module','-e',stage_script,str(db),OID(c),json.dumps(body),str(int(manual))],cwd=REPO))
        first=stage('d');db.chmod(0o600);st=db.stat()
        planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        def bind():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,'endpoint':self.origin,
                'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.single_target_delete=SingleTargetDelete({ACTOR_ROOT:storage_provider(planner,bind,lambda:True,root=ACTOR_ROOT)},dedicated=[ACTOR_ROOT],planner=planner)
        th=Thread(target=app.serve_forever,daemon=True);th.start()
        def stop():app.shutdown();app.server_close();th.join()
        self.addCleanup(stop);origin=f'http://127.0.0.1:{app.server_port}'
        def call(route,body=None,expect=200):
            req=Request(origin+route,data=None if body is None else wire(body),headers={} if body is None else {'Content-Type':'application/json'})
            try:
                with urlopen(req,timeout=5) as r:self.assertEqual(r.status,expect);return json.load(r)
            except HTTPError as e:
                with e:self.assertEqual(e.code,expect);return json.load(e)
        self.assertEqual(call(ACTOR_CAPABILITY),{'enabled':True,'schemaVersion':SCHEMA,'roots':[ACTOR_ROOT]})
        self.assertEqual(call(PATH,{'claim':first,'target':target},409),{'error':'STORAGE_DELETE_STALE_TARGET'})
        root=self.data/'cinematics';published=self.data/'actors'/oid/'metadata.json'
        self.assertTrue(published.is_file());self.assertFalse((root/'.actor-deleted').exists())
        unbound={**story,'officialRequestId':OID('e'),'revision':3}
        self.call(stories,'media',{'expected':{'revision':2,'officialRequestId':OID('c')},'state':unbound})
        pending=self.data/'stories'/'.pending'/(sid+'.json');pending.parent.mkdir(exist_ok=True)
        buffered={**blocked,'officialRequestId':OID('f'),'revision':4}
        pending.write_bytes(wire({'expected':{'revision':3,'officialRequestId':OID('e')},'state':buffered})+b'\n')
        self.assertEqual(call(PATH,{'claim':stage('1'),'target':target},409),{'error':'STORAGE_DELETE_STALE_TARGET'})
        self.assertTrue(published.is_file());self.assertFalse((root/'.actor-deleted').exists())
        pending.unlink()
        self.assertEqual(call(PATH,{'claim':stage('2',{**packet,'expected':{'revision':2,'officialRequestId':oid}}),'target':target},409),{'error':'STORAGE_DELETE_STALE_TARGET'})
        final=stage('3',manual=not worker)
        if worker:
            script="""import {runDeleteFromPath} from './workflow-production/file/worker.mjs';
import {localPorts} from './workflow-production/file/local-ports.mjs';
const [dbPath,taskId,officialRequestId,base]=process.argv.slice(1);
const pds=localPorts({singleTarget:true,transport:async({path,method,body})=>{const response=await fetch(base+path,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});if(!response.ok)throw Error(await response.text());return response.json();}});
console.log(JSON.stringify(await runDeleteFromPath({dbPath,taskId,officialRequestId,pds,operation:'file.delete'})));"""
            worked=json.loads(subprocess.check_output(['node','--input-type=module','-e',script,str(db),final['taskId'],final['officialRequestId'],origin],cwd=worker))
            self.assertEqual(worked['state'],'completed',worked)
        else:self.assertEqual(call(PATH,{'claim':final,'target':target})['targetAbsent'],True)
        self.assertFalse(published.exists())
        live=json.loads((self.data/'stories'/sid/'overview'/'metadata.json').read_bytes())
        self.assertEqual({k:live[k] for k in ('bindings','revision','officialRequestId')},
                         {k:unbound[k] for k in ('bindings','revision','officialRequestId')})
        self.assertTrue((self.data/'actors'/'.storage-quarantine').is_dir())
        self.call(actors,'media',{'expected':None,'state':actor},status=409)
        self.call(stories,'media',{'expected':{'revision':3,'officialRequestId':OID('e')},'state':buffered},status=409)
        live=json.loads((self.data/'stories'/sid/'overview'/'metadata.json').read_bytes())
        self.assertEqual({k:live[k] for k in ('bindings','revision','officialRequestId')},
                         {k:unbound[k] for k in ('bindings','revision','officialRequestId')})
