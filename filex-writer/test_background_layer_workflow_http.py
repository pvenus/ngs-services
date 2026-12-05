"""Local RS/Planner/worker/PDS/Filex integration with generated binary fixtures only."""
import hashlib
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import struct
import subprocess
from threading import Thread
from urllib.request import Request,urlopen
import zlib

from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_background_layers import WorkflowBackgroundLayers,PATH
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from test_scope_registry import UnifiedFixture

REPO=Path(__file__).resolve().parents[1]
WORKERS=REPO.parent/'workers'
NODE=('node','--input-type=module','-e')
MAIN="""
import {PlannerStore,pollOnce} from './workflow-planner/planner.mjs';
import {backgroundLayerPlannerPorts} from './workflow-planner/background-layer-pds.mjs';
import {openOfficialInbox} from './request-service/official-inbox.mjs';
import {layerCreateType,layerUpdateType} from './workflow-planner/background-layer-envelope.mjs';
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const [dbPath,inboxPath,origin,workerPath,fixtureDir]=process.argv.slice(1);
const call=async (path,body)=>{const res=await fetch(origin+path,{method:'POST',
 headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 if(!res.ok)throw Error('PDS '+path+' '+res.status+' '+await res.text());
 return res.json();
};
const parentPath='/v1/background-layers/ownership/workflow';
const redirect=(url,options)=>fetch(origin+new URL(url).pathname,options);
const ports=backgroundLayerPlannerPorts(redirect);
const store=new PlannerStore(dbPath,{backgroundLayerPorts:ports});
const inbox=openOfficialInbox(inboxPath,{backgroundLayerEnabled:true,
 verifyBackgroundLayerChild:async({child})=>(await call(parentPath+'/validate-child',{child})).ok});
const seen=[];
const rs={call:async(tool,v)=>{
 if(tool==='request_workflow_list')return inbox.workflowList(v);
 if(tool==='request_update_status')return inbox.updateStatus(v);
 if(tool==='request_background_layer_submit_image'){seen.push(v);return inbox.registerLayerChild(v);}
 throw Error(tool);
}};
const {runBackgroundLayerImage}=await import(workerPath);
let count=0;
const pds={
 readBackgroundLayer:claim=>call(parentPath+'/read',{claim}),
 publishBackgroundLayer:(claim,artifact)=>call(parentPath+'/publish',{claim,artifact}),
 reconcileBackgroundLayer:claim=>call(parentPath+'/reconcile',{claim}),
};
async function drive(requestType,payload) {
 const parent=inbox.register({sourceId:'local',requestType,idempotencyKey:'layer-fixture-'+count,payload});
 assert.equal(parent.status,'registered');
 const accepted=await pollOnce(store,rs);
 assert.equal(accepted.pollError,false);
 const batch=[];
 for(let index=0;index<=payload.layers.length;index++){
  const pending=inbox.workflowList({limit:8}).requests;
  assert.equal(pending.length,1);
  assert.equal(pending[0].payload.index,index);
  assert.equal(pending[0].payload.parentId,parent.officialRequestId);
  await pollOnce(store,rs);
  const child=pending[0];
  const task=store.db.prepare('SELECT task_id FROM workflow_tasks WHERE official_request_id=?').get(child.officialRequestId);
  assert.equal(inbox.workflowList({limit:8}).requests.length,0);
  const output=await runBackgroundLayerImage({dbPath,officialRequestId:child.officialRequestId,
   taskId:task.task_id,pds,renderBackgroundLayer:async data=>{
    assert.equal(data.role,child.payload.role);
    if(index)assert.equal(data.reference.sha256,batch[0].sha256);else assert.equal(data.reference,undefined);
    return readFileSync(fixtureDir+'/'+(count*4+index)+'.png');
   }});
  assert.equal(output.state,'completed',JSON.stringify(output));
  batch.push(await ports.readPublication({officialRequestId:child.officialRequestId}));
  const checked=await pollOnce(store,rs);
  assert.equal(checked.pollError,false);
 }
 assert.equal(inbox.list({status:'completed'}).requests.some(x=>x.officialRequestId===parent.officialRequestId),true);
 assert.equal(store.db.prepare('SELECT count(*) n FROM workflow_tasks WHERE official_request_id=?').get(parent.officialRequestId).n,0);
 count++;
 return batch[0].bundleId;
}
try{
 const source={schemaVersion:'ngs.background-layer-workflow.v1',projectId:'binari',title:'폐가 진입',
  scene:'높은 산과 어두운 초저녁',layers:[{id:'valley',role:'far',direction:'원경 산'},{id:'forest',role:'middle',direction:'솔숲'}, {id:'edge',role:'near',direction:'가장자리 돌'}]};
 const target=await drive(layerCreateType,source);
 const revised=await drive(layerUpdateType,{...source,schemaVersion:'ngs.background-layer-update.v1',
  title:'폐가 진입 수정',expectedRevision:1,targetId:target});
 assert.equal(revised,target);
 assert.equal(seen.length,8);
 console.log(JSON.stringify({target,children:seen.map(x=>x.payload.role)}));
} finally{store.close();inbox.close();}
"""

def png(index,transparent):
    w,h=2560,1440
    rgb=bytes((70+index,30,77));colors=rgb+b'\xff' if transparent else rgb
    row=bytes([0])+colors+((rgb+b'\x00') if transparent else rgb)*(w-1)
    def chunk(kind,raw):
        return struct.pack('>I',len(raw))+kind+raw+struct.pack('>I',zlib.crc32(kind+raw))
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6 if transparent else 2,0,0,0))
            +chunk(b'IDAT',zlib.compress(row*h))+chunk(b'IEND',b''))


class BackgroundLayerFixture(UnifiedFixture):
    def test_create_then_revision_independent_filex_publications(self):
        workers=Path(os.environ.get('NGS_LAYER_E2E_WORKERS',str(WORKERS)))
        if not (workers/'workflow-production/image/background-layer-worker.mjs').is_file():
            self.skipTest('matching worker checkout needed')
        db=self.root/'layer-planner.sqlite';db.touch(mode=0o600)
        subprocess.run([*NODE,"import {PlannerStore} from './workflow-planner/planner.mjs';new PlannerStore(process.argv[1]).close()",str(db)],
                       check=True,cwd=REPO)

        st=db.stat();planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        def bind():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
              'endpoint':self.origin,'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        def concept():
            return {'document':{'sections':[{'id':'category.add.f32e8c81a6de299eb8dca2007545cdfc','title':'배경(레이어) 디자인 설계',
                     'fields':[{'id':'content','value':'# 배경(레이어) 디자인 설계\n원본을 보존한다.'}]}]}}
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.workflow_background_layers=WorkflowBackgroundLayers(planner,concept,writer_factory=bind,activation=lambda:True)
        thread=Thread(target=app.serve_forever,daemon=True);thread.start()
        def stop():app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop)
        origin=f'http://127.0.0.1:{app.server_port}'
        with urlopen(origin+PATH+'/readiness') as r:self.assertEqual(json.load(r).get('createEnabled'),True)
        original_operate=app.workflow_background_layers.operate
        for i in range(8):(self.root/f'{i}.png').write_bytes(png(i,i%4>=2))
        result=subprocess.run([*NODE,MAIN,str(db),str(self.root/'inbox'),origin,
            (workers/'workflow-production/image/background-layer-worker.mjs').as_uri(),str(self.root)],
            cwd=REPO,capture_output=True,timeout=180,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        summary=json.loads(result.stdout)
        target=summary['target'];root=self.data/'cinematics'/'background-layer-sets'
        catalog=json.loads((root/'meta'/'content.json').read_bytes())
        self.assertEqual(catalog['schemaVersion'],'ngs.background-layer-folder-catalog.v1')
        self.assertEqual(catalog['itemIds'],[target])
        head=(root/target/'source.json').read_bytes()
        self.assertEqual(catalog['entries'][target]['sha256'],hashlib.sha256(head).hexdigest())
        row=json.loads(head);self.assertEqual(row['revision'],2)
        self.assertEqual(len(list((root/target/'versions').iterdir())),2)
        self.assertEqual(len(list((root/target).glob('*.png'))),8)
        self.assertEqual(summary['children'],['original','far','middle','near']*2)
