"""Exact Story direction deletion through the real file worker and scoped storage."""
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
from project_data_service.single_target_delete import STORY_CAPABILITY,SingleTargetDelete,PATH,SCHEMA
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_file_delete import STORY_ROOT,storage_provider

from base64 import b64encode
from hashlib import sha256
from media_store import CinematicProjectStore
from story_store import call as story_call, story_path, direction_retirement
from test_story_design_lifecycle import ident, pin, row
from test_workflow_native_media_http import image

class StoryDirectionDeleteFixture(UnifiedFixture):
    def test_real_file_worker_removes_one_published_story_direction(self):
        db=self.root/'story-direction-delete.sqlite'
        store=CinematicProjectStore(self.data/'cinematics')
        story=story_call(store,'publish',{'expected':None,'state':row('a','스토리')})
        chapter=story_call(store,'publish',{'expected':None,'state':{
            **row('b','챕터'),'design':{'kind':'chapter','story':pin(story),'chapter':None}}})
        raw=image(24,24,12)
        source=sha256(raw).hexdigest()
        def publish(ident):
            return store.cinematic_source_generate({'manifest':{
                'schemaVersion':'ngs.cinematic-source-result.v1','projectId':'binari','title':'연출 원본',
                'officialRequestId':ident,'sha256':source,'bytes':len(raw),'width':24,'height':24,
                'storyOwnerId':story['storyId'],'storyDirection':{'storyId':chapter['storyId'],
                    'revision':1,'beatIds':['opening']}},'base64':b64encode(raw).decode(),'claimStamp':21})
        oid,sibling=OID('c'),OID('d')
        publish(oid);publish(sibling)
        target={'root':STORY_ROOT,'path':story['storyId']+'/directions/'+oid,'kind':'directory'}
        packet={'projectId':'binari','schemaVersion':'ngs.file-delete.v1','target':target,'expected':{'sha256':source,'officialRequestId':oid}}
        worker=os.environ.get('NGS_STORY_DIRECTION_DELETE_WORKERS')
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
        app.single_target_delete=SingleTargetDelete({STORY_ROOT:storage_provider(planner,bind,lambda:True,root=STORY_ROOT)},dedicated=[STORY_ROOT],planner=planner)
        th=Thread(target=app.serve_forever,daemon=True);th.start()
        def stop():app.shutdown();app.server_close();th.join()
        self.addCleanup(stop);origin=f'http://127.0.0.1:{app.server_port}'
        def call(route,body=None,expect=200):
            req=Request(origin+route,data=None if body is None else wire(body),headers={} if body is None else {'Content-Type':'application/json'})
            try:
                with urlopen(req,timeout=5) as r:self.assertEqual(r.status,expect);return json.load(r)
            except HTTPError as e:
                with e:self.assertEqual(e.code,expect);return json.load(e)
        self.assertEqual(call(STORY_CAPABILITY),{'enabled':True,'schemaVersion':SCHEMA,'roots':[STORY_ROOT]})
        self.assertEqual(call(PATH,{'claim':first,'target':target|{'path':story['storyId']+'/directions/'+sibling}},403),
                         {'error':'STORAGE_DELETE_CLAIM_DENIED'})
        published=story_path(store,story['storyId'],'directions',oid,'metadata.json')
        self.assertTrue(published.is_file())
        self.assertFalse(direction_retirement(store,oid).exists())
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
        self.assertTrue(story_path(store,story['storyId'],'directions',sibling,'source.png').is_file())
        self.assertEqual(store.cinematic_source_result({'officialRequestId':sibling})['sha256'],source)
        slots=list(story_path(store,'.versions').iterdir())
        self.assertEqual(len(slots),1)
        self.assertEqual((slots[0]/'target'/'source.png').read_bytes(),raw)
