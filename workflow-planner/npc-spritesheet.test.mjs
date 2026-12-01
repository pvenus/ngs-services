import test from 'node:test';
import assert from 'node:assert/strict';
import {canonical,sha} from './envelope.mjs';
import {buildPlan,PlannerStore} from './planner.mjs';
import {validateOfficialSubmit,validateVerifiedSpaceSubmit} from '../request-service/request-envelope.mjs';
import {spriteType,spriteSchema,spriteTask,spriteFinish,spritePixel,spriteKey,spriteDirections,spriteResultRef} from './npc-spritesheet-contract.mjs';
const payload={schemaVersion:spriteSchema,projectId:'binari',npcId:'npc.fixture',name:'달리는 서진',portraitName:'named-combat',variants:['quarter','pixel'],motionPrompt:'Move once.\nFixed camera.'};
const cmd={sourceId:'local',requestType:spriteType,idempotencyKey:'sprite-fixture',payload};
const officialRequestId='request.official.'+'a'.repeat(64);
const row={officialRequestId,projectId:'binari',requestType:spriteType,schemaVersion:spriteSchema,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1};
test('SpriteSheet accepts selected local editions and plans 16 independent image tasks and 8 pixel tasks and 16 split tasks',()=>{
 assert.equal(validateOfficialSubmit(cmd).payload,canonical(payload));
 assert.equal(validateOfficialSubmit({...cmd,payload:{...payload,variants:['pixel']}}).projectId,'binari');
 assert.throws(()=>validateVerifiedSpaceSubmit({...cmd,sourceId:'space'}),/INVALID/);
 const sourceKey='sprite-fixture';
 const site={...row,sourceId:'space',sourceKey,officialRequestId:'request.official.'+sha(canonical(['request.official.v1','space','binari',sourceKey]))};
 assert.throws(()=>buildPlan(site),/INVALID/);
 const jobs=buildPlan(row).tasks;
 assert.equal(jobs.length,40);
 for(const d of spriteDirections)for(const v of payload.variants){
  const gen=jobs.find(x=>x.key===spriteKey(d,v));
  const post=jobs.find(x=>x.key===spriteKey(d,v,true));
  assert.deepEqual(gen.input,{...payload,direction:d,variant:v});
  assert.equal(gen.type,spriteTask);
  assert.equal(gen.workerType,'image');
  assert.equal(gen.dependsOn,null);
  const pix=jobs.find(x=>x.key===spriteKey(d,v,'pixel'));
  if(v==='pixel'){assert.equal(pix.dependsOn,gen.id);assert.equal(pix.type,spritePixel);}
  else assert.equal(pix,undefined);
  assert.equal(post.dependsOn,pix?.id??gen.id);
  assert.equal(post.type,spriteFinish);
  assert.equal(post.workerType,'postprocess');
 }
 const single={...payload,variants:['pixel']};
 assert.equal(buildPlan({...row,payload:single,payloadSha256:sha(canonical(single))}).tasks.length,24);
 for(const x of [{variants:[]},{variants:['pixel','pixel']},{variants:['full']},{portraitName:'../../bad'},{name:'bad\nname'},{motionPrompt:'한'.repeat(800)},{motionPrompt:' run'}])
  assert.throws(()=>validateOfficialSubmit({...cmd,payload:{...payload,...x}}),/INVALID/);
});
test('SpriteSheet completion requires the each publication receipt and terminal Filex readback',async()=>{
 const s=new PlannerStore(':memory:',{readCinematicPublication:async out=>({ok:true,resultRef:out.resultRef})}); 
 s.stage(row);s.acknowledge(officialRequestId);
 assert.deepEqual(s.terminalReady(),[]);
 for(const d of spriteDirections)for(const v of payload.variants){
  const q=s.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_key=?");
  q.run('sprite.transient.'+'f'.repeat(64),spriteKey(d,v));
  if(v==='pixel')q.run('sprite.transient.'+'a'.repeat(64),spriteKey(d,v,'pixel'));
  q.run(spriteResultRef(payload.npcId,officialRequestId,d,v),spriteKey(d,v,true));
 }
 const terminal=s.terminalReady();
 assert.deepEqual(terminal,[{official_request_id:officialRequestId,publication:{family:spriteType,officialRequestId,resultRef:spriteResultRef(payload.npcId,officialRequestId)}}]);
 assert.equal(await s.verifyCompletion(terminal[0]),true);
 s.db.prepare("UPDATE workflow_tasks SET result_ref='wrong' WHERE task_key=?").run(spriteKey('w','pixel',true));
 assert.deepEqual(s.terminalReady(),[]);s.close();
});
