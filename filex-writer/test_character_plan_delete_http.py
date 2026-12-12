"""Character-plan deletion over the common official intake and real File worker."""
import hashlib
import json
import os
import sqlite3
import subprocess
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request,urlopen

from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.single_target_delete import CHARACTER_PLAN_CAPABILITY,PATH,SCHEMA,SingleTargetDelete
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_file_delete import CHARACTER_PLAN_ROOT,storage_provider
from story_contract import wire
from test_actor_workflow_http import OID,REPO
from test_scope_registry import UnifiedFixture

class CharacterPlanDeleteFixture(UnifiedFixture):
    def test_published_plan_deletion_blocks_references_and_preserves_overview_and_other_plan(self):
        db=self.root/'plan-delete-planner.sqlite'
        owner,pid,sid,sibling=map(OID,'abcd')
        stories='/v1/scopes/cinematics/workflow/stories'
        writer_delete='/v1/scopes/cinematics/storage/delete-target'
        def row(ident,name,**extra):
            return {'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':ident,'officialRequestId':ident,
                'revision':1,'title':name,'intent':'원문 테스트','markdown':'# '+name+'\n\n문서 본문',**extra}
        def publish(state,expected=None,status=200):
            return self.call(stories,'media',{'expected':expected,'state':state},status=status)
        character={'kind':'overview','category':None,'base':None,'sourceNpcId':None}
        overview=row(owner,'명선',character=character)
        plan=row(pid,'명선 말투 01',character={**character,'kind':'plan','base':{'id':owner,'officialRequestId':owner,'revision':1}})
        other=row(sibling,'명선 말투 02',character=plan['character'])
        story=row(sid,'참조 스토리',references=[{'kind':'character-plan','id':pid}])
        for out in (overview,plan,other,story):publish(out)
        target={'root':CHARACTER_PLAN_ROOT,'path':f'{owner}/plans/{pid}','kind':'directory'}
        expected={'officialRequestId':pid,'revision':1}
        envelope={'schemaVersion':'ngs.file-delete.v1','projectId':'binari','target':target,'expected':expected}
        stage_script="""import {validateOfficialSubmit} from './request-service/request-envelope.mjs';
import {PlannerStore} from './workflow-planner/planner.mjs';
const [path,officialRequestId,text,claim,requestType]=process.argv.slice(1),payload=JSON.parse(text),s=new PlannerStore(path);
const {schemaVersion,payloadSha256}=validateOfficialSubmit({sourceId:'local',idempotencyKey:officialRequestId,payload,requestType});
s.stage({officialRequestId,requestType,projectId:'binari',schemaVersion,payload,payloadSha256,registeredAt:1,status:'registered'});
s.acknowledge(officialRequestId);
const task=s.db.prepare('SELECT * FROM workflow_tasks WHERE official_request_id=?').get(officialRequestId);
if(task.task_type!==requestType||requestType==='file.delete'&&task.worker_type!=='file')throw Error('delete graph mismatch');
if(claim==='1')s.db.prepare("UPDATE workflow_tasks SET status='running',updated_at=11 WHERE task_id=?").run(task.task_id);
console.log(JSON.stringify({officialRequestId,projectId:'binari',taskId:task.task_id,payloadSha256,claimStamp:11}));s.close();"""
        def stage(ch,body=envelope,manual=True,request_type='file.delete'):
            return json.loads(subprocess.check_output(['node','--input-type=module','-e',stage_script,str(db),OID(ch),json.dumps(body),
              str(int(manual)),request_type],cwd=REPO))
        first=stage('e');db.chmod(0o600);st=db.stat()
        planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        def bind():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,'endpoint':self.origin,
                'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        def ready():
            with bind() as tx:return tx.capabilities().get('workflowPinnedCharacterPlanDelete') is True
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.single_target_delete=SingleTargetDelete({CHARACTER_PLAN_ROOT:storage_provider(planner,bind,ready,root=CHARACTER_PLAN_ROOT)},
            dedicated=[CHARACTER_PLAN_ROOT],planner=planner)
        thread=Thread(target=app.serve_forever,daemon=True);thread.start()
        def stop():app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop);origin=f'http://127.0.0.1:{app.server_port}'
        def pds(route,body=None,expect=200):
            req=Request(origin+route,data=None if body is None else wire(body),headers={} if body is None else {'Content-Type':'application/json'})
            try:
                with urlopen(req,timeout=6) as r:self.assertEqual(r.status,expect);return json.load(r)
            except HTTPError as e:
                with e:self.assertEqual(e.code,expect);return json.load(e)
        def reject(claim,target=target):
            self.assertEqual(pds(PATH,{'claim':claim,'target':target},409),{'error':'STORAGE_DELETE_STALE_TARGET'})
        self.assertEqual(pds(CHARACTER_PLAN_CAPABILITY),{'enabled':True,'schemaVersion':SCHEMA,'roots':[CHARACTER_PLAN_ROOT]})
        reject(first)
        root=self.data/'character-plans';published=root/target['path']
        original={p.name:p.read_bytes() for p in published.iterdir()}
        siblings={p:p.read_bytes() for path in (root/owner/'overview',root/owner/'plans'/sibling) for p in path.iterdir()}
        self.assertFalse((root/'.versions').exists())
        except_ref={k:v for k,v in story.items() if k!='references'}|{'officialRequestId':OID('f'),'revision':2}
        publish(except_ref,{'officialRequestId':sid,'revision':1})
        active=stage('0',{'schemaVersion':'ngs.character-design','projectId':'binari','action':'regenerate-plan',
            'title':plan['title'],'intent':'수정','source':{'id':pid,**expected},'sourceNpcId':None,'parentId':owner},
            manual=False,request_type='character.design')
        reject(stage('1'))
        with sqlite3.connect(db) as cx:
            cx.execute("UPDATE workflow_runs SET state='not_claimable' WHERE official_request_id=?",(active['officialRequestId'],))
        reject(stage('2',{**envelope,'expected':{**expected,'revision':2}}))
        wrong={**target,'path':f'{sibling}/plans/{pid}'}
        reject(stage('3',{**envelope,'target':wrong}),wrong)
        self.assertEqual({p.name:p.read_bytes() for p in published.iterdir()},original)
        worker=os.environ.get('NGS_CHARACTER_PLAN_DELETE_WORKERS')
        final=stage('4',manual=not worker)
        if worker:
            script="""import {runDeleteFromPath} from './workflow-production/file/worker.mjs';
import {localPorts} from './workflow-production/file/local-ports.mjs';
const [dbPath,taskId,officialRequestId,base]=process.argv.slice(1);
const pds=localPorts({singleTarget:true,transport:async({path,method,body})=>{const response=await fetch(base+path,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});if(!response.ok)throw Error(await response.text());return response.json();}});
console.log(JSON.stringify(await runDeleteFromPath({dbPath,taskId,officialRequestId,pds,operation:'file.delete'})));"""
            result=json.loads(subprocess.check_output(['node','--input-type=module','-e',script,str(db),final['taskId'],final['officialRequestId'],origin],cwd=worker))
            self.assertEqual(result['state'],'completed',result)
        else:self.assertTrue(pds(PATH,{'claim':final,'target':target})['targetAbsent'])
        self.assertFalse(published.exists())
        self.assertEqual({p:p.read_bytes() for p in siblings},siblings)
        recovery=hashlib.sha256(json.dumps([CHARACTER_PLAN_ROOT,final['taskId']],separators=(',',':')).encode()).hexdigest()
        slot,=list((root/'.versions').iterdir())
        backup=slot/'target'
        self.assertRegex(slot.name,r'^\d{8}T\d{6}\.\d{3}Z$')
        self.assertFalse((root/'.storage-quarantine').exists())
        self.assertEqual({p.name:p.read_bytes() for p in backup.iterdir()},original)
        direct={'operationId':final['taskId'],'target':target,'expected':expected}
        replay=json.loads(self.call(writer_delete,'media',direct))
        self.assertEqual(replay['recoveryId'],recovery)
        self.assertTrue(replay['targetAbsent'])
        self.assertEqual(list((root/'.versions').iterdir()),[slot])
        publish(plan,status=409)
