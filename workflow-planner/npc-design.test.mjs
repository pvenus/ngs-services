import {test} from 'node:test';
import assert from 'node:assert/strict';
import {validateOfficialSubmit,validateVerifiedSpaceSubmit} from '../request-service/request-envelope.mjs';
import {buildPlan} from './planner.mjs';
import {canonical,sha} from './envelope.mjs';
import {designType,designSchema,designTask,designAlphaType,designAlphaTask,designResultRef} from './npc-design-contract.mjs';
const base={schemaVersion:designSchema,projectId:'binari',kind:'original',intent:'이름: 명선'};
const oid='request.official.'+'a'.repeat(64);
function request(p){return {officialRequestId:oid,requestType:designType,projectId:'binari',schemaVersion:designSchema,
 registeredAt:1,status:'registered',payload:p,payloadSha256:sha(canonical(p))};}
test('official Local and verified Space use direct image publication for portraits only',()=>{
 for(const payload of [base,...['variant','portrait'].map(kind=>({...base,kind,npcId:'npc.seojin',source:{id:'cutout-'+'f'.repeat(64),sha256:'d'.repeat(64)}}))]){
  assert.doesNotThrow(()=>validateOfficialSubmit({sourceId:'local',requestType:designType,idempotencyKey:'design-'+payload.kind,payload}));
  assert.doesNotThrow(()=>validateVerifiedSpaceSubmit({sourceId:'space',requestType:designType,idempotencyKey:'design-'+payload.kind,payload}));
  const {schemaVersion,projectId,...input}=payload;
  const plan=buildPlan(request(payload));
  assert.equal(plan.tasks.length,payload.kind==='portrait'?1:2);
  assert.deepEqual(plan.tasks[0],{id:'workflow.task.'+sha(canonical([oid,designTask])),key:designTask,type:designType,workerType:'image',dependsOn:null,input});
  if(payload.kind!=='portrait')assert.deepEqual(plan.tasks[1],{id:'workflow.task.'+sha(canonical([oid,designAlphaTask])),key:designAlphaTask,
   type:designAlphaType,workerType:'postprocess',dependsOn:plan.tasks[0].id,input});
  assert.match(designResultRef(oid,input),new RegExp(payload.kind==='portrait'?'/assets/portraits/design-a+/image[.]png$':'/design/metadata[.]json$'));
 }
 for(const payload of [{...base,npcId:'npc.other'},{...base,kind:'variant',npcId:'npc.other',source:{id:'../../orig',sha256:'a'.repeat(64)}},{...base,kind:'portrait'},{...base,kind:'portrait',npcId:'npc.other',source:{id:'original',sha256:'a'.repeat(64)}}]){
  assert.throws(()=>buildPlan(request(payload)));
 }
});

test('formal portrait intake and planning allow existing center portrait pins, not processed images',()=>{
 const check=(kind,id)=>({...base,kind,npcId:'npc.seojin',source:{id,sha256:'d'.repeat(64)}});
 const registered=(payload,sourceId)=>({sourceId,requestType:designType,idempotencyKey:'portrait-source',payload});
 for(const id of ['named-portrait/test','portrait/representative/portrait']){
  const payload=check('portrait',id);
  assert.doesNotThrow(()=>validateOfficialSubmit(registered(payload,'local')));
  assert.doesNotThrow(()=>validateVerifiedSpaceSubmit(registered(payload,'space')));
  assert.equal(buildPlan(request(payload)).tasks[0].input.source.id,id);
  assert.throws(()=>buildPlan(request(check('variant',id))));
 }
 assert.throws(()=>buildPlan(request(check('portrait','portrait/idle/pixel'))));
});

test('representative selection binds only the named candidate and resolves to the canonical alias',async()=>{
 const {validateNPCDesign,designResultRef}=await import('./npc-design-contract.mjs');
 const npcId='npc.design-'+'a'.repeat(64),source={id:'named-portrait/design-'+'e'.repeat(40),sha256:'8'.repeat(64)};
 const payload={schemaVersion:'ngs.npc-design-generate',projectId:'binari',kind:'representative',intent:'대표 지정',npcId,source};
 assert.deepEqual(JSON.parse(validateNPCDesign(payload,'binari')),payload);
 assert.deepEqual(buildPlan(request(payload)).tasks.map(t=>t.key),[designTask]);
 assert.equal(designResultRef('request.official.'+'1'.repeat(64),payload),'binari/npcs/'+npcId+'/assets/portraits/representative/portrait.png');
 assert.throws(()=>validateNPCDesign({...payload,source:{...source,id:'portrait/representative/portrait'}},'binari'));
});

test('only a variant can carry an optional exact prop image pin, unchanged through intake and planning',()=>{
 const propReference={propId:'prologue-oni-market-swaddle-soft-04-wrap-01',revision:2,sha256:'1'.repeat(64),imageSha256:'0'.repeat(64)};
 const payload={...base,kind:'variant',npcId:'npc.yeonju',intent:'연주가 천을 안는다',
  source:{id:'cutout-'+'a'.repeat(64),sha256:'b'.repeat(64)},propReference};
 for(const [intake,sourceId] of [[validateOfficialSubmit,'local'],[validateVerifiedSpaceSubmit,'space']]){
  const cmd=(p)=>({sourceId,requestType:designType,idempotencyKey:'npc-prop-test',payload:p});
  assert.doesNotThrow(()=>intake(cmd(payload)));
  for(const reference of [null,{...propReference,propId:'../props'},{...propReference,revision:0},
     {...propReference,revision:Number.MAX_SAFE_INTEGER},{...propReference,imageSha256:'a'},
     {...propReference,prompt:'always hold this'}]){
   const invalid={...payload,propReference:reference};
   assert.throws(()=>intake(cmd(invalid)));
   assert.throws(()=>buildPlan(request(invalid)));
  }
  assert.throws(()=>intake(cmd({...payload,kind:'portrait'})));
  assert.throws(()=>intake(cmd({...base,propReference})));
 }
 const plan=buildPlan(request(payload));
 assert.equal(plan.payload,canonical(payload));
 assert.equal(plan.tasks.length,2);
 for(const task of plan.tasks){
  assert.deepEqual(task.input.propReference,propReference);
  assert.equal(task.input.intent,payload.intent);
 }
});

test('portrait display name survives both authorized intake channels and exact task planning',()=>{
 const payload={...base,kind:'portrait',npcId:'npc.yeonju',intent:'시선 아래로',name:'연주 · 걱정',
  source:{id:'named-portrait/test',sha256:'b'.repeat(64)}};
 const {schemaVersion,projectId,...input}=payload;
 const plan=buildPlan(request(payload));
 assert.equal(plan.payload,canonical(payload));
 assert.deepEqual(plan.tasks.map(t=>t.input),[input]);
 for(const [sourceId,validate] of [['local',validateOfficialSubmit],['space',validateVerifiedSpaceSubmit]]){
  const accept=p=>validate({sourceId,requestType:designType,idempotencyKey:'center-portrait-name',payload:p});
  assert.doesNotThrow(()=>accept(payload));
  for(const name of ['  ', 'trim me ', 'line\nbreak', '가'.repeat(101), null]){
   assert.throws(()=>accept({...payload,name}));
   assert.throws(()=>buildPlan(request({...payload,name})));
  }
  assert.throws(()=>accept({...payload,kind:'variant',source:{...payload.source,id:'cutout-'+'c'.repeat(64)}}));
 }
});
