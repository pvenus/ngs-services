import test from 'node:test';
import assert from 'node:assert/strict';
import {validateOfficialSubmit} from '../request-service/request-envelope.mjs';
import {buildPlan,PlannerStore} from './planner.mjs';
import {audioEffectType,audioEffectSchema,audioEffectRef} from './audio-effect-envelope.mjs';

const payload={projectId:'binari',schemaVersion:audioEffectSchema,title:'비나리 · 작은 방울',
 prompt:'One soft dry bronze bell, no backing.',durationSeconds:.75};
const envelope={idempotencyKey:'sfx-fixture',sourceId:'local',requestType:audioEffectType,payload};
const id='request.official.'+'e'.repeat(64);
test('strict effect request routes to one existing audio worker, not BGM, TTS or Codex',()=>{
 const accepted=validateOfficialSubmit(envelope);
 const row={officialRequestId:id,projectId:'binari',schemaVersion:accepted.schemaVersion,payload,
  payloadSha256:accepted.payloadSha256,requestType:audioEffectType,registeredAt:1,status:'registered'};
 const plan=buildPlan(row);
 assert.equal(plan.tasks.length,1);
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
  store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE official_request_id=?").run('alternate',id);
  assert.deepEqual(store.terminalReady(),[]);
  store.db.prepare("UPDATE workflow_tasks SET result_ref=? WHERE official_request_id=?").run(audioEffectRef(id),id);
  assert.deepEqual(store.terminalReady(),[{official_request_id:id}]);
 }finally{store.close();}
});
