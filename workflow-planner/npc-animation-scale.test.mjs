import test from 'node:test';
import assert from 'node:assert/strict';
import {canonical,sha} from './envelope.mjs';
import {buildPlan} from './planner.mjs';
const known='request.official.'+'b'.repeat(64),from='request.official.'+'a'.repeat(64);
const scope={schemaVersion:'ngs.npc-animation-scale.v1',projectId:'binari',npcId:'npc.b09',animationId:'animation.'+'b'.repeat(64),
 expected:{officialRequestId:from,sha256:'c'.repeat(64)},pixelPostprocess:false};
const direction=['n','ne','e','se','s','sw','w','nw'];
const plan=(requestType,payload)=>buildPlan({officialRequestId:known,requestType,
 schemaVersion:payload.schemaVersion,projectId:'binari',payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1});
test('two official scale requests bind exact source and eight uniquely scoped lanes',()=>{
 for(const [op,swing,workerType,pixelPostprocess] of [['upscale','up','animation',false],['downscale','down','postprocess',false],
  ['downscale','down','postprocess',true]]){
  const tasks=plan('npc.animation.'+op,{...scope,pixelPostprocess}).tasks;
  assert.deepEqual(tasks.map(x=>x.input.direction),direction);
  assert.equal(new Set(tasks.map(x=>x.id)).size,8);
  for(const task of tasks){
   assert.deepEqual(task.input,{npcId:scope.npcId,animationId:scope.animationId,expected:scope.expected,pixelPostprocess,direction:task.input.direction});
   assert.equal(task.type,'npc.animation.scale-'+swing);assert.equal(task.workerType,workerType);assert.equal(task.dependsOn,null);
  }
 }
 assert.throws(()=>plan('npc.animation.upscale',{...scope,pixelPostprocess:true}));
 assert.throws(()=>plan('npc.animation.downscale',{...scope,expected:{sha256:scope.expected.sha256}}));
 assert.throws(()=>plan('npc.animation.downscale',{...scope,animationId:scope.animationId+'/raw'}));
 assert.throws(()=>plan('npc.animation.downscale',{...scope,width:100}));
});
