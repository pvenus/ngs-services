import test from 'node:test';
import assert from 'node:assert/strict';
import {canonical,sha} from './envelope.mjs';
import {buildPlan} from './planner.mjs';
import {validateOfficialSubmit} from '../request-service/request-envelope.mjs';
import {npcI2vType,npcI2vSchema,npcI2vKey,npcI2vResultRef,validateNpcI2v} from './npc-i2v-contract.mjs';

const payload={schemaVersion:npcI2vSchema,projectId:'binari',npcId:'character.seojin',name:'검술 시안',
 portrait:{referencePath:'npcs/character.seojin/assets/portraits/production/combat/ne/quarter.png',sha256:'a'.repeat(64)},seed:281474976710655,motionPrompt:'One forward sweep.\nKeep the camera fixed.'};
test('formal I2V request keeps the exact prompt and pins one original directional portrait',()=>{
 const registered=validateOfficialSubmit({sourceId:'local',requestType:npcI2vType,idempotencyKey:'i2v-fixture-one',payload});
 assert.equal(registered.payload,canonical(payload));assert.equal(registered.payloadSha256,sha(canonical(payload)));
 const officialRequestId='request.official.'+'1'.repeat(64);
 const row={officialRequestId,projectId:'binari',requestType:npcI2vType,schemaVersion:npcI2vSchema,payload,payloadSha256:registered.payloadSha256,status:'registered',registeredAt:1};
 assert.deepEqual(buildPlan(row).tasks,[{id:'workflow.task.'+sha(canonical([officialRequestId,npcI2vKey])),
  key:npcI2vKey,type:'npc.animation.i2v.render',workerType:'animation',dependsOn:null,input:payload}]);
 assert.equal(npcI2vResultRef(payload.npcId,officialRequestId),
  'binari/npcs/character.seojin/i2v-animations/'+officialRequestId+'/metadata.json');
 for(const portrait of [{sourceId:'named-combat',direction:'ne',stage:'quarter',sha256:'a'.repeat(64)}, {...payload.portrait,sha256:'abc'}, {...payload.portrait,url:'file:///fixture'}])
  assert.throws(()=>validateNpcI2v({...payload,portrait}),/INVALID/);
 for(const seed of [-1,0.25,2**48,'1',true])assert.throws(()=>validateNpcI2v({...payload,seed}),/INVALID/);
 assert.throws(()=>validateNpcI2v({...payload,motionPrompt:'embedding:local'}),/INVALID/);
});

test('canonical path and sha are preserved without reconstructing the PNG path',()=>{
 const {npcId}=payload;
 const pin={referencePath:'npcs/'+npcId+'/assets/portraits/production/combat/ne/quarter.png',sha256:'a'.repeat(64)};
 const request={...payload,portrait:pin,fps:24,steps:20,frameCount:29};
 const submitted=validateOfficialSubmit({sourceId:'local',requestType:npcI2vType,idempotencyKey:'i2v-path-fixture',payload:request});
 assert.deepEqual(JSON.parse(submitted.payload),request);
 for(const invalid of [{fps:17},{fps:"24"},{steps:5},{steps:24},{frameCount:28},{frameCount:85},{frameCount:13}])assert.throws(()=>validateNpcI2v({...request,...invalid}),/INVALID/);
 for(const referencePath of ['/'+pin.referencePath,pin.referencePath.replace(npcId,'character.other'),pin.referencePath.replace('/combat/','/../')])
  assert.throws(()=>validateNpcI2v({...request,portrait:{...pin,referencePath}}),/INVALID/);
});
