import test from 'node:test';
import assert from 'node:assert/strict';
import {canonical,sha} from './envelope.mjs';
import {buildPlan,PlannerStore} from './planner.mjs';
import {validateOfficialSubmit,validateVerifiedSpaceSubmit} from '../request-service/request-envelope.mjs';
import {spriteType,spriteSchema,spriteTask,spriteKey,spriteDirections,spriteResultRef} from './npc-spritesheet-contract.mjs';
const payload={schemaVersion:spriteSchema,projectId:'binari',npcId:'npc.fixture',name:'달리는 서진',portraitName:'named-combat',variants:['quarter','pixel'],motionPrompt:'Move once.\nFixed camera.'};
const cmd={sourceId:'local',requestType:spriteType,idempotencyKey:'sprite-fixture',payload};
const officialRequestId='request.official.'+'a'.repeat(64);
const row={officialRequestId,projectId:'binari',requestType:spriteType,schemaVersion:spriteSchema,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1};
test('SpriteSheet accepts selected local editions and plans precisely eight serial image tasks',()=>{
 assert.equal(validateOfficialSubmit(cmd).payload,canonical(payload));
 assert.equal(validateOfficialSubmit({...cmd,payload:{...payload,variants:['pixel']}}).projectId,'binari');
 assert.throws(()=>validateVerifiedSpaceSubmit({...cmd,sourceId:'space'}),/INVALID/);
 const sourceKey='sprite-fixture';
 const site={...row,sourceId:'space',sourceKey,officialRequestId:'request.official.'+sha(canonical(['request.official.v1','space','binari',sourceKey]))};
 assert.throws(()=>buildPlan(site),/INVALID/);
 let previous=null;
 assert.deepEqual(buildPlan(row).tasks,spriteDirections.map(direction=>{
  const key=spriteKey(direction),id='workflow.task.'+sha(canonical([officialRequestId,key]));
  const t={id,key,type:spriteTask,workerType:'image',dependsOn:previous,input:{...payload,direction}};
  previous=id;return t;
 }));
 for(const x of [{variants:[]},{variants:['pixel','pixel']},{variants:['full']},{portraitName:'../../bad'},{name:'bad\nname'},{motionPrompt:'한'.repeat(800)},{motionPrompt:' run'}])
  assert.throws(()=>validateOfficialSubmit({...cmd,payload:{...payload,...x}}),/INVALID/);
});
test('SpriteSheet completion requires the exact 8 publication receipts and terminal Filex readback',async()=>{
 const s=new PlannerStore(':memory:',{readCinematicPublication:async out=>({ok:true,resultRef:out.resultRef})}); 
 s.stage(row);s.acknowledge(officialRequestId);
 assert.deepEqual(s.terminalReady(),[]);
 for(const d of spriteDirections)s.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_key=?").run(spriteResultRef(payload.npcId,officialRequestId,d),spriteKey(d));
 const terminal=s.terminalReady();
 assert.deepEqual(terminal,[{official_request_id:officialRequestId,publication:{family:spriteType,officialRequestId,resultRef:spriteResultRef(payload.npcId,officialRequestId)}}]);
 assert.equal(await s.verifyCompletion(terminal[0]),true);
 s.db.prepare("UPDATE workflow_tasks SET result_ref='wrong' WHERE task_key=?").run(spriteKey('w'));
 assert.deepEqual(s.terminalReady(),[]);s.close();
});
