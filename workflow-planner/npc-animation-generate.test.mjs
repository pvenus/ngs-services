import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,readFileSync,realpathSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {buildPlan,directions,PlannerStore,pollOnce} from './planner.mjs';
import {openOfficialInbox} from '../request-service/official-inbox.mjs';
import {canonical,sha} from './envelope.mjs';
import {npcAnimationGenerateType,npcAnimationGenerateSchema} from './npc-animation-regenerate-envelope.mjs';
const legacy=JSON.parse(readFileSync(new URL('../contracts/npc-animation-regenerate.v1.fixture.json',import.meta.url))).row.payload;
const make=(name='한옥 걷기')=>({...legacy,schemaVersion:npcAnimationGenerateSchema,motionSelection:[legacy.motionSelection[0]],
 portrait:{sourceId:'named-idle-new',sourceSha256:'a'.repeat(64),officialRequestId:'request.official.'+'b'.repeat(64)},
 animationNames:[{presetId:legacy.motionSelection[0].presetId,name}]});
test('formal intake and planner allocate eight fresh original renders and no postprocess per new name',async t=>{
 const temp=mkdtempSync(join(realpathSync(tmpdir()),'npc-named-animation-'));
 const store=new PlannerStore(join(temp,'workflow.sqlite')),inbox=openOfficialInbox(join(temp,'request-service'));
 t.after(()=>{store.close();inbox.close();rmSync(temp,{recursive:true,force:true});});
 const submit=(key,payload)=>inbox.register({sourceId:'local',requestType:npcAnimationGenerateType,idempotencyKey:key,payload});
 const first=submit('first',make()), second=submit('second',make('한옥 걷기 2'));
 assert.notEqual(first.officialRequestId,second.officialRequestId);
 assert.throws(()=>submit('bad',make('bad/path')),/ANIMATION_GENERATE_PAYLOAD_INVALID/);
 const planFor=(request,payload)=>buildPlan({officialRequestId:request.officialRequestId,projectId:'binari',requestType:npcAnimationGenerateType,
  schemaVersion:npcAnimationGenerateSchema,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1});
 const plan=planFor(first,make()), another=planFor(second,make('한옥 걷기 2'));
 assert.equal(plan.tasks.length,8);
 assert.deepEqual(plan.tasks.map(task=>task.input.direction),[...directions]);
 for(const [i,raw] of plan.tasks.entries()){
  assert.equal(raw.workerType,'animation');assert.equal(raw.dependsOn,null);
  assert.deepEqual(raw.input.animation,{id:'animation.'+sha('한옥 걷기'),name:'한옥 걷기'});
  assert.notEqual(another.tasks[i].input.animation.id,raw.input.animation.id);
  assert.notEqual(another.tasks[i].id,raw.id);
 }
 const rs={call:async(tool,args)=>tool==='request_workflow_list'?inbox.workflowList(args):inbox.updateStatus(args)};
 assert.equal((await pollOnce(store,rs)).acknowledged,2);
 assert.equal(store.db.prepare("SELECT count(*) n FROM workflow_tasks").get().n,16);
});

for(const revision of ['v2','v3','v4'])test(revision+' takes one named motion and independently renders both input presentations',()=>{
 const payload={...make(),schemaVersion:'ngs.npc-animation.generate.'+revision};
 const row={officialRequestId:'request.official.'+'3'.repeat(64),projectId:'binari',requestType:npcAnimationGenerateType,
  schemaVersion:payload.schemaVersion,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1};
 const {tasks}=buildPlan(row);
 assert.equal(tasks.length,revision==='v4'?48:16);
 assert.equal(new Set(tasks.map(x=>x.id)).size,tasks.length);
 for(const [source,name] of [['quarter','한옥 걷기 · 축소'],['pixel','한옥 걷기 · 픽셀']]){
  const selected=tasks.filter(x=>x.workerType==='animation'&&x.input.animation.sourcePresentation===source);
  assert.deepEqual(selected.map(x=>x.input.direction),[...directions]);
  if(revision==='v4')for(const input of selected){
   const up=tasks.find(t=>t.dependsOn===input.id),finish=tasks.find(t=>t.dependsOn===up.id);
   assert.deepEqual([up.type,up.input.stage,finish.type,finish.input.stage],
    ['npc.animation-render-upscale','upscale','npc.animation-render-finish','finish']);
  }
  assert.ok(selected.every(x=>x.workerType==='animation'&&x.dependsOn===null&&x.input.output==='native-png'&&x.input.animation.name===name));
 }
 const bulk={...payload,motionSelection:legacy.motionSelection,animationNames:legacy.motionSelection.map((x,i)=>({presetId:x.presetId,name:'bulk'+i}))};
 assert.throws(()=>buildPlan({...row,payload:bulk,payloadSha256:sha(canonical(bulk))}),/ANIMATION_GENERATE_PAYLOAD_INVALID/);
});

test('v4 accepts zero legacy field, one chosen output, or both, never plans unchecked outputs',t=>{
 const root=mkdtempSync(join(realpathSync(tmpdir()),'npc-variant-intake-'));
 const inbox=openOfficialInbox(join(root,'request-service'));
 t.after(()=>{inbox.close();rmSync(root,{recursive:true,force:true});});
 const v4={...make(),schemaVersion:'ngs.npc-animation.generate.v4'};
 const register=(id,payload)=>inbox.register({sourceId:'local',idempotencyKey:id,requestType:npcAnimationGenerateType,payload});
 const plan=payload=>{
  const official=register('accepted-'+(payload.presentations?.join('-')??'legacy'),payload);
  return buildPlan({officialRequestId:official.officialRequestId,projectId:'binari',requestType:npcAnimationGenerateType,
   schemaVersion:payload.schemaVersion,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1}).tasks;
 };
 for(const styles of [undefined,['quarter'],['pixel'],['quarter','pixel']]){
  const tasks=plan(styles?{...v4,presentations:styles}:v4);
  const variants=styles??['quarter','pixel'];
  assert.equal(tasks.length,variants.length*24);
  assert.deepEqual([...new Set(tasks.map(x=>x.input.animation.sourcePresentation))],variants);
  for(const variant of variants)assert.equal(tasks.filter(x=>x.input.animation.sourcePresentation===variant&&x.workerType==='animation').length,8);
 }
 for(const [i,presentations] of [[],null,['bogus'],['pixel','pixel'],'pixel',[{}]].entries()){
  assert.throws(()=>register('rejected-'+i,{...v4,presentations}),/ANIMATION_GENERATE_PAYLOAD_INVALID/);
 }
 assert.throws(()=>register('old-choice',{...v4,schemaVersion:'ngs.npc-animation.generate.v3',presentations:['quarter']}),/ANIMATION_GENERATE_PAYLOAD_INVALID/);
});
