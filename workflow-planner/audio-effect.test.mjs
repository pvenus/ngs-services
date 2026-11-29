import test from 'node:test';
import assert from 'node:assert/strict';
import {validateOfficialSubmit} from '../request-service/request-envelope.mjs';
import {buildPlan,PlannerStore} from './planner.mjs';
import {audioEffectType,audioEffectSchema,audioEffectRef,audioEffectStageRef} from './audio-effect-envelope.mjs';

const payload={projectId:'binari',schemaVersion:audioEffectSchema,title:'비나리 · 작은 방울',
 prompt:'One soft dry bronze bell, no backing.',durationSeconds:.75};
const envelope={idempotencyKey:'sfx-fixture',sourceId:'local',requestType:audioEffectType,payload};
const id='request.official.'+'e'.repeat(64);
test('strict effect request uses audio generation then CPU postprocessing before publication',()=>{
 const accepted=validateOfficialSubmit(envelope);
 const row={officialRequestId:id,projectId:'binari',schemaVersion:accepted.schemaVersion,payload,
  payloadSha256:accepted.payloadSha256,requestType:audioEffectType,registeredAt:1,status:'registered'};
 const plan=buildPlan(row);
 assert.equal(plan.tasks.length,2);
 assert.deepEqual(plan.tasks[1],{id:plan.tasks[1].id,key:"audio_effect_trim",type:"audio.effect.trim",workerType:"postprocess",dependsOn:plan.tasks[0].id,input:{profile:"edge-silence-v1"}});
 const [{key,type,workerType,dependsOn,input}]=plan.tasks;
 assert.deepEqual({key,type,workerType,dependsOn,input},{key:'audio_effect_generate',type:audioEffectType,
  workerType:'audio',dependsOn:null,input:{durationSeconds:.75}});
 for(const bad of [{durationSeconds:.1},{durationSeconds:9},{durationSeconds:'1'},{projectId:'outside'},
   {kind:'bgm'},{prompt:''},{title:'\nwrong'}]){
  assert.throws(()=>validateOfficialSubmit({...envelope,payload:{...payload,...bad}}),/NGS_AUDIO_EFFECT_PAYLOAD_INVALID/);
 }
 const store=new PlannerStore(':memory:');
 try{
  store.stage(row);store.acknowledge(id);
  store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?").run(audioEffectStageRef(id,"a".repeat(64)),plan.tasks[0].id);
  assert.deepEqual(store.terminalReady(),[]);
  store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?").run(audioEffectRef(id),plan.tasks[1].id);
  assert.deepEqual(store.terminalReady(),[{official_request_id:id}]);
 }finally{store.close();}
});

test('older one-stage run settles unchanged and new terminal trim failure is reported normally',()=>{
 const accepted=validateOfficialSubmit(envelope);
 const row={officialRequestId:id,projectId:'binari',schemaVersion:accepted.schemaVersion,payload,
  payloadSha256:accepted.payloadSha256,requestType:audioEffectType,registeredAt:1,status:'registered'};
 for(const legacy of [true,false]){
  const store=new PlannerStore(':memory:');
  try{
   store.stage(row);store.acknowledge(id);
   const gen=store.db.prepare("SELECT task_id FROM workflow_tasks WHERE task_key='audio_effect_generate'").get().task_id;
   if(legacy)store.db.prepare("DELETE FROM workflow_tasks WHERE task_key='audio_effect_trim'").run();
   assert.equal(store.stage(row),false,'registered-feed replay must not replace the persisted graph');
   store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?")
    .run(legacy?audioEffectRef(id):audioEffectStageRef(id,'1'.repeat(64)),gen);
   if(legacy){assert.deepEqual(store.terminalReady(),[{official_request_id:id}]);continue;}
   store.db.prepare("UPDATE workflow_tasks SET status='failed',retry_count=retry_limit WHERE task_key='audio_effect_trim'").run();
   assert.deepEqual(store.terminalReady(),[]);
   assert.deepEqual(store.terminalFailures(),[{official_request_id:id,request_type:audioEffectType}]);
  }finally{store.close();}
 }
});
