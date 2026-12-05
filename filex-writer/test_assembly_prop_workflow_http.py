"""Formal Request Service, Planner, real worker, PDS, and authenticated Filex."""
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
from threading import Thread
from urllib.request import urlopen

from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_assembly_props import MASTER, MASTER_TITLE, PATH, WorkflowAssemblyProps
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from test_scope_registry import UnifiedFixture
from test_assembly_prop_store import rgba_png
from assembly_prop_store import BG, BG_CAT, BASE
from background_layer_store import sha


REPO=Path(__file__).resolve().parents[1]
WORKERS=REPO.parent/'workers'
NODE=('node','--input-type=module','-e')
CHAIN="""
import {PlannerStore,pollOnce} from './workflow-planner/planner.mjs';
import {openOfficialInbox} from './request-service/official-inbox.mjs';
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const [dbPath,inboxPath,origin,path,workerPath,fixtureDir,ref]=process.argv.slice(1);
const call=async(route,body)=>{
 const res=await fetch(origin+path+'/'+route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 if(!res.ok)throw Error(route+' '+res.status+' '+await res.text());
 return res.json();
};
const store=new PlannerStore(dbPath,{assemblyPropPublish:p=>call('set',p)});
const inbox=openOfficialInbox(inboxPath);
const rs={call:(tool,v)=>tool==='request_workflow_list'?inbox.workflowList(v):
 tool==='request_update_status'?inbox.updateStatus(v):assert.fail(tool)};
const {runAssemblyPropImage,nextAssemblyPropImage}=await import(workerPath);
const workerPds={
 readAssemblyProp:claim=>call('read',{claim}),
 publishAssemblyProp:(claim,artifact)=>call('publish',{claim,artifact}),
 reconcileAssemblyProp:claim=>call('reconcile',{claim}),
 recoverAssemblyProp:claim=>call('recover',{claim})
};
try{
 const reference=JSON.parse(ref);
 const payload={schemaVersion:'ngs.prop-assembly-generate.v1',projectId:'binari',name:'한옥 지붕',propKind:'roof',
   requirements:'왼쪽 박공, 오른쪽 입체 지붕',reference};
 assert.equal((await call('validate',{payload})).ok,true);
 const {officialRequestId}=inbox.register({sourceId:'local',requestType:'prop.assembly.generate',idempotencyKey:'fixture-prop-roof',payload});
 assert.equal((await pollOnce(store,rs)).pollError,false);
 const tasks=store.db.prepare('SELECT task_id,task_key,depends_on_task_id FROM workflow_tasks ORDER BY task_key').all();
 assert.equal(tasks.length,2);
 assert.equal(tasks[1].depends_on_task_id,tasks[0].task_id);
 const invoke=(index,renderAssemblyProp)=>runAssemblyPropImage({dbPath,officialRequestId,taskId:tasks[index].task_id,pds:workerPds,renderAssemblyProp});
 assert.equal((await invoke(1,()=>assert.fail('premature generation'))).state,'not_claimable');
 const getHead=()=>JSON.parse(readFileSync(fixtureDir+'/cinematics/assembly-props/meta/content.json'));
 let itemId,original;
 for(const [i,role] of ['original','sprite-sheet'].entries()){
   assert.equal(nextAssemblyPropImage(dbPath).taskId,tasks[i].task_id);
   const result=await invoke(i,data=>{
      assert.equal(data.role,role);
      assert.equal(data.reference.sha256,i?original:reference.sha256);
      assert.ok(data.design.markdown.startsWith('# 조립 프랍 디자인 설계\\n'));
      return readFileSync(fixtureDir+'/'+i+'.png');
   });
   assert.equal(result.state,'completed',JSON.stringify(result));
   if(!i){
     itemId=getHead().itemIds[0];
     const head=JSON.parse(readFileSync(fixtureDir+'/cinematics/assembly-props/'+itemId+'/source.json'));
     original=head.assets[0].sha256;
     assert.equal(head.status,'saving');
     assert.equal(head.assets.length,1);
   }
   assert.equal((await pollOnce(store,rs)).pollError,false);
 }
 assert.ok(inbox.list({status:'completed'}).requests.some(x=>x.officialRequestId===officialRequestId));
 const final=JSON.parse(readFileSync(fixtureDir+'/cinematics/assembly-props/'+itemId+'/source.json'));
 assert.equal(final.status,'published');
 assert.equal(final.name,'한옥 지붕');
 assert.deepEqual(final.assets.map(x=>x.id),['original','sprite-sheet']);
}finally{inbox.close();store.close();}
"""


class AssemblyPropChain(UnifiedFixture):
    def test_formal_roof_rows_flow_through_exact_worker(self):
        worker=WORKERS/'workflow-production/image/assembly-prop-worker.mjs'
        if not worker.is_file():
            self.skipTest('matching assembly prop worker checkout needed')
        db=self.root/'assembly-prop-planner.sqlite'
        db.touch(mode=0o600)
        subprocess.run([*NODE,"import {PlannerStore} from './workflow-planner/planner.mjs';new PlannerStore(process.argv[1]).close()",
                        str(db)],check=True,cwd=REPO)
        st=db.stat()
        planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        def writer():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        def concept():
            return {'document':{'sections':[{'id':MASTER,'title':MASTER_TITLE,
                'fields':[{'id':'content','value':'# 조립 프랍 디자인 설계\n\n## 조립 프랍 제작 기준'}]}]}}
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.workflow_assembly_props=WorkflowAssemblyProps(planner,concept,writer_factory=writer,activation=lambda:True)
        thread=Thread(target=app.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(lambda:(app.shutdown(),app.server_close(),thread.join()))
        origin=f'http://127.0.0.1:{app.server_port}'
        with urlopen(origin+PATH+'/readiness') as response:
            self.assertTrue(json.load(response)['createEnabled'])
        near='background.layers.'+'d'*64
        tone=rgba_png(sheet=True,bad_gutter=True)
        ref={'itemId':near,'revision':3,'artifactKind':'near-01','sha256':sha(tone)}
        source={'id':near,'revision':3,'assets':[{'id':'near-01','sha256':sha(tone)}]}
        raw=json.dumps(source).encode()
        folder=self.data/'cinematics'/BG/near
        folder.mkdir(parents=True,exist_ok=True)
        (folder/'source.json').write_bytes(raw)
        (folder/(sha(tone)+'.png')).write_bytes(tone)
        cat=self.data/'cinematics'/BG_CAT
        cat.parent.mkdir(parents=True,exist_ok=True)
        cat.write_bytes(json.dumps({'entries':{near:{'sha256':sha(raw),'revision':3}}}).encode())
        for i,raw in enumerate((rgba_png(),rgba_png(sheet=True))):
            (self.data/f'{i}.png').write_bytes(raw)
        result=subprocess.run([*NODE,CHAIN,str(db),str(self.root/'inbox'),origin,PATH,worker.as_uri(),str(self.data),json.dumps(ref)],
            cwd=REPO,capture_output=True,text=True,timeout=60)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
