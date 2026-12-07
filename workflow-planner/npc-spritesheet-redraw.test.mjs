import test from 'node:test';
import assert from 'node:assert/strict';
import {validateOfficialSubmit,validateVerifiedSpaceSubmit} from '../request-service/request-envelope.mjs';
import {buildPlan,PlannerStore} from './planner.mjs';
import {redrawType,redrawRef,redrawTask,redrawKey} from './npc-spritesheet-redraw.mjs';

const hash=c=>c.repeat(64),oid=c=>'request.official.'+hash(c);
const initial={schemaVersion:'ngs.npc-spritesheet-frame-redraw.v1',projectId:'binari',
 target:{root:'canonical-files/binari/npcs',kind:'spritesheet',path:`npc.seojin/spritesheets/${oid('a')}/ne/pixel/frames/pixel-4.png`},
 expected:{revision:1,officialRequestId:oid('a')},content:{sha256:hash('e'),previousSha256:hash('f'),motionPrompt:'Lift the blade.'}};
const submit=(payload=initial)=>({sourceId:'local',requestType:redrawType,idempotencyKey:'redraw-fixture',payload});
test('redraw only admits one exact published target and an adjacent frame pin',()=>{
 for(const p of [
  {...initial,content:{...initial.content,previousSha256:null}},
  {...initial,content:{...initial.content,other:true}},
  {...initial,target:{...initial.target,path:initial.target.path.replace('pixel-4','raw-4')}},
  {...initial,target:{...initial.target,path:initial.target.path.replace('/ne/','/../')}},
  {...initial,target:{...initial.target,path:initial.target.path.replace('pixel-4','pixel-0')}},
 ])assert.throws(()=>validateOfficialSubmit(submit(p)),/REDRAW_PAYLOAD_INVALID/);
 const first={...initial,target:{...initial.target,path:initial.target.path.replace('pixel-4','pixel-0')},content:{...initial.content,previousSha256:null}};
 assert.doesNotThrow(()=>validateOfficialSubmit(submit(first)));
 assert.equal(validateVerifiedSpaceSubmit({...submit(),sourceId:'space'}).payload,validateOfficialSubmit(submit()).payload);
});

test('redraw plans one image stage, and completion needs the exact PDS proof',async()=>{
 const registered=validateOfficialSubmit(submit());
 const row={officialRequestId:oid('b'),projectId:'binari',requestType:redrawType,schemaVersion:initial.schemaVersion,payload:initial,payloadSha256:registered.payloadSha256,status:'registered',registeredAt:1};
 const p=buildPlan(row),id=row.officialRequestId,ref=redrawRef(initial),proof={ok:true,resultRef:ref};
 assert.equal(p.tasks.length,1);assert.deepEqual(p.tasks[0],{id:p.tasks[0].id,key:redrawKey,type:redrawTask,workerType:'image',dependsOn:null,input:initial});
 let response=proof;
 const s=new PlannerStore(':memory:',{readCinematicPublication:async()=>response});
 try {
  s.stage(row);s.acknowledge(id);
  s.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=?").run(ref);
  const first=s.terminalReady().find(r=>r.official_request_id===id);
  assert.equal(first.publication.resultRef,ref);
  assert.equal(await s.verifyCompletion(first),true);
  response={...proof,wrong:42};assert.equal(await s.verifyCompletion(first),false);
 } finally {s.close();}
});
