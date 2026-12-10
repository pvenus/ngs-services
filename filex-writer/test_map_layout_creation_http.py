"""3D layout: real Request/Planner/Document/PDS/Filex, no model or side stages."""
import json
import os
from pathlib import Path
import subprocess
from threading import Thread
from http.server import ThreadingHTTPServer
from urllib.request import Request,urlopen
from test_background_placement_store import BackgroundPlacementStore
from test_scope_registry import UnifiedFixture
from background_layer_store import placement_call
from media_store import CinematicProjectStore, cinematic_item_migrate
from map_store import get_catalog
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_map import WorkflowMap

class MapLayoutWorkflow(UnifiedFixture):
    def test_create_and_read_3d_layout_without_start_portals_or_model(self):
        store=CinematicProjectStore(self.data/'cinematics')
        BackgroundPlacementStore.seed(self,store)
        cinematic_item_migrate(store,"maps")
        saved=placement_call(store,'metadata-update',{'bundleId':self.detail_id,'expected':self.pin,
            'officialRequestId':'request.official.'+'e'*64,'content':self.content})
        repo=Path(__file__).resolve().parents[1]
        worker=Path(os.environ.get('PLACEMENT_TEST_WORKERS',repo.parent/'ngs-workers'))
        db=self.root/'planner.sqlite'; db.touch(mode=0o600)
        subprocess.check_call(['node','--input-type=module','-e',
            "import {PlannerStore} from './workflow-planner/planner.mjs';new PlannerStore(process.argv[1]).close()",str(db)],cwd=repo)
        st=db.stat(); planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        def factory():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler);app.workflow_map=WorkflowMap(planner,writer_factory=factory)
        thread=Thread(target=app.serve_forever,daemon=True);thread.start()
        def stop(): app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop)
        graph={'title':'동굴 내부 · 3D 생성 경로 검증','mode':'3d','layers':[{'bundleId':self.detail_id,
            'placementRevision':saved['revision'],'placementOfficialRequestId':saved['officialRequestId']}]}
        payload={'projectId':'binari','schemaVersion':'ngs.map-generate','graph':graph}
        script=r"""
import {PlannerStore,pollOnce} from './workflow-planner/planner.mjs';
import {createRequestService} from './request-service/request-service.mjs';
import assert from 'node:assert/strict';
const [db,inboxDir,url,workerPath,raw]=process.argv.slice(1), payload=JSON.parse(raw);
const {runMapFromPath}=await import(workerPath);
const service=createRequestService({directory:inboxDir});
await new Promise(r=>service.listen(0,'127.0.0.1',r));
const rs={call:async(name,args)=>{
 const r=await fetch('http://127.0.0.1:'+service.address().port+'/mcp',{method:'POST',headers:{
  'Content-Type':'application/json',Accept:'application/json, text/event-stream'},body:JSON.stringify({
   jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}})});
 const j=await r.json();assert.ok(j.result&&!j.result.isError,JSON.stringify(j));
 return j.result.structuredContent;
}};
const call=async(path,body)=>{
 const r=await fetch(url+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 const value=await r.json();assert.equal(r.status,200,JSON.stringify(value));return value;
};
const s=new PlannerStore(db);
try{
 const rr=await rs.call('request_submit',{sourceId:'local',requestType:'map.generate',idempotencyKey:'layout-3d-fixture',payload});
 assert.equal(rr.status,'registered');
 const run=await pollOnce(s,rs);assert.equal(run.pollError,false);
 const tasks=s.db.prepare('SELECT * FROM workflow_tasks WHERE official_request_id=?').all(rr.officialRequestId);
 assert.equal(tasks.length,1);assert.equal(tasks[0].task_key,'map_metadata');
 const unexpected=()=>assert.fail('No CLI or PNG fetch permitted');
 const value=await runMapFromPath({dbPath:db,taskId:tasks[0].task_id,officialRequestId:rr.officialRequestId,operation:'map.generate',
  render:unexpected,pds:{readMapImage:unexpected,publishMap:(claim,graph)=>call('',{claim,graph})}});
 assert.equal(value.state,'completed',JSON.stringify(value));
 assert.equal((await call('/result',{officialRequestId:rr.officialRequestId})).resultRef,value.resultRef);
 console.log(JSON.stringify(rr));
}finally{s.close();await new Promise(r=>service.close(r));}
"""
        inbox=self.root/'map-inbox';inbox.mkdir(mode=0o700)
        rr=json.loads(subprocess.check_output(['node','--input-type=module','-e',script,str(db),str(inbox),
            f'http://127.0.0.1:{app.server_port}/v1/maps/ownership/workflow-map',
            (worker/'workflow-production/document/map-worker.mjs').resolve().as_uri(),json.dumps(payload)],cwd=repo))
        mid=rr['officialRequestId']
        result=json.loads(self.call('/v1/scopes/cinematics/workflow/maps/revision','media',{'mapId':mid,'revision':1}))
        self.assertEqual(result['graph'],graph)
        self.assertNotIn('startPoint',result['graph'])
        self.assertNotIn('connections',result['graph'])
        self.assertIn(mid,get_catalog(store,'maps')['itemIds'])
