import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {canonical,sha} from './envelope.mjs';
import {PlannerStore,buildPlan} from './planner.mjs';
import {namedPortraitRef,validateNamedPortrait} from './named-portrait-contract.mjs';
import {validateOfficialSubmit,validateVerifiedSpaceSubmit} from '../request-service/request-envelope.mjs';

test('the planner retires v1–v4 without rewriting historical jobs or touching running claims',async t=>{
 const {pollOnce}=await import('./planner.mjs');
 const root=mkdtempSync(join(tmpdir(),'retired-named-portrait-'));
 const store=new PlannerStore(join(root,'plan.db'));
 t.after(()=>{store.close();rmSync(root,{recursive:true,force:true});});
 const legacy=(v,char)=>{
  const schemaVersion='ngs.npc-portrait-add.v'+v;
  const payload={projectId:'binari',schemaVersion,npcId:'npc.fixture',...(v===4?{}:{key:'quiet'}),name:'차분',requirements:'같은 요청'};
  return {officialRequestId:'request.official.'+char.repeat(64),projectId:'binari',requestType:'npc.portrait.add',schemaVersion,
   payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1};
 };
 const staged=[];
 for(let v=1;v<=4;v++){
  const row=legacy(v,String(v));
  assert.throws(()=>validateOfficialSubmit({sourceId:'local',requestType:row.requestType,idempotencyKey:'old',payload:row.payload}));
  assert.throws(()=>validateVerifiedSpaceSubmit({sourceId:'space',requestType:row.requestType,idempotencyKey:'old',payload:row.payload}));
  assert.throws(()=>store.stage(row),/SCHEMA_RETIRED/);
  const {tasks,payload}=buildPlan(row,{historical:true});
  store.db.prepare("INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?,NULL)")
   .run(row.officialRequestId,row.projectId,row.requestType,row.schemaVersion,payload,row.payloadSha256,1,v===2?'awaiting_rs':'planned',1);
  for(const task of tasks)store.db.prepare("INSERT INTO workflow_tasks(task_id,official_request_id,task_key,task_type,worker_type,task_input,depends_on_task_id,updated_at,status) VALUES(?,?,?,?,?,?,?,?,?)")
   .run(task.id,row.officialRequestId,task.key,task.type,task.workerType,canonical(task.input),task.dependsOn,1,v===4?'running':'pending');
  if(v!==4)staged.push(row.officialRequestId);
 }
 const notYetStaged=legacy(3,'a');
 const affected=[];
 await pollOnce(store,{call:async(operation,args)=>{
  if(operation==='request_workflow_list')return {requests:[notYetStaged],nextCursor:null};
  assert.equal(operation,'request_update_status');
  assert.equal(args.status,'failed');affected.push(args.officialRequestId);return args;
 }});
 assert.deepEqual(affected.sort(),[...staged,notYetStaged.officialRequestId].sort());
 assert.deepEqual(store.db.prepare("SELECT reason FROM workflow_runs WHERE state='failed'").all().map(r=>r.reason),
  staged.map(()=> 'WORKFLOW_NAMED_PORTRAIT_SCHEMA_RETIRED'));
 assert.equal(store.db.prepare("SELECT COUNT(*) AS n FROM workflow_tasks WHERE status='running'").get().n,1);
});

test('8-way intake plans only raw image operations for each distinct checked, hash-pinned portrait',async()=>{
 const {eightType,eightSchema,eightDirections,eightRef,validateEight}=await import('./portrait-eight-contract.mjs');
 const payload={schemaVersion:eightSchema,projectId:'binari',npcId:'npc.fixture',portraits:[
  {id:'standard-idle',sha256:'a'.repeat(64)},{id:'named-combat',sha256:'b'.repeat(64)}]};
 const meta={officialRequestId:'request.official.'+'d'.repeat(64),registeredAt:1,requestType:eightType,schemaVersion:eightSchema,
  payload,projectId:'binari',status:'registered',payloadSha256:sha(validateEight(payload))};
 assert.throws(()=>buildPlan(meta),/POSTPROCESS_RETIRED/);
 const {tasks}=buildPlan(meta,{historical:true});
 assert.equal(tasks.length,16);assert.equal(new Set(tasks.map(t=>t.id)).size,16);
 assert.ok(tasks.every(t=>t.workerType==='image'&&t.dependsOn===null));
 for(const source of payload.portraits){
  assert.deepEqual(tasks.filter(t=>t.input.source.id===source.id).map(t=>t.input.direction),eightDirections);
 }
 assert.match(eightRef(tasks.at(-1).input),/named-combat\/nw\.png$/u);
 assert.throws(()=>validateEight({...payload,portraits:[payload.portraits[0],payload.portraits[0]]}));
 assert.throws(()=>validateEight({...payload,prompt:'unsupported'}));
 assert.throws(()=>validateEight({...payload,portraits:[{id:'../portrait',sha256:'a'.repeat(64)}]}));
});

test('historical production proof keeps exact predecessor for each of nine images, with no legacy resize profile',async()=>{
 const {productionSchema,productionType,productionDirections,productionKey,productionRef}=await import('./portrait-production-contract.mjs');
 const payload={projectId:'binari',schemaVersion:productionSchema,npcId:'npc.fixture',key:'combat-quarter',name:'전투 시험',requirements:'기존 인물의 낮은 검술 자세'};
 const officialRequestId='request.official.'+'b'.repeat(64),payloadSha256=sha(canonical(payload));
 const {tasks}=buildPlan({officialRequestId,projectId:'binari',requestType:'npc.portrait.add',schemaVersion:productionSchema,payload,payloadSha256,status:'registered',registeredAt:1},{historical:true});
 const stage=tasks.filter(t=>t.type===productionType);
 assert.equal(tasks.length,37);assert.equal(stage.length,35);
 const byKey=new Map(tasks.map(x=>[x.key,x]));
 for(const d of productionDirections){
  const raw=d==='center'?byKey.get('npc_portrait_add'):byKey.get(productionKey('original',d)),
        quarter=byKey.get(productionKey('quarter',d)),paint=byKey.get(productionKey('pixel-source',d)),clean=byKey.get(productionKey('pixel',d));
  assert.equal(raw.workerType,'image');assert.equal(quarter.workerType,'postprocess');assert.equal(paint.workerType,'image');assert.equal(clean.workerType,'postprocess');
  assert.equal(quarter.dependsOn,raw.id);assert.equal(paint.dependsOn,quarter.id);assert.equal(clean.dependsOn,paint.id);
  assert.match(productionRef(clean.input),/\/pixel\.png$/u);
 }
});

test('8-way v2 builds all 35 pinned staged outputs per center with exact parents',async()=>{
 const {eightType,eightExpansionSchema}=await import('./portrait-eight-contract.mjs');
 const {productionRef}=await import('./portrait-production-contract.mjs');
 const payload={schemaVersion:eightExpansionSchema,projectId:'binari',npcId:'npc.fixture',portraits:[
  {id:'standard-representative',sha256:'a'.repeat(64)},{id:'named-happy',sha256:'b'.repeat(64)}]};
 const officialRequestId='request.official.'+'c'.repeat(64),payloadSha256=sha(canonical(payload));
 assert.throws(()=>validateOfficialSubmit({sourceId:'local',requestType:eightType,idempotencyKey:'test',payload}),/SIX_WAY_REQUIRED/);
 const {tasks}=buildPlan({officialRequestId,projectId:'binari',requestType:eightType,schemaVersion:eightExpansionSchema,payload,payloadSha256,status:'registered',registeredAt:1},{historical:true});
 assert.equal(tasks.length,70);
 assert.equal(new Set(tasks.map(t=>t.id)).size,70);
 for(const [i,pin] of payload.portraits.entries()){
  const scoped=tasks.filter(t=>t.input.sourceId===pin.id);
  assert.equal(scoped.length,35);assert.equal(scoped.filter(t=>t.workerType==='image').length,17);
  assert.equal(scoped.filter(t=>t.dependsOn===null).length,9);
  assert.ok(scoped.every(t=>t.input.sourceSha256===pin.sha256));
  const byKey=new Map(scoped.map(t=>[t.key,t]));
  for(const t of scoped){
   const deps={'original':null,quarter:t.input.direction==='center'?null:'original','pixel-source':'quarter',pixel:'pixel_source'};
   assert.equal(t.dependsOn,deps[t.input.stage]===null?null:byKey.get('portrait8p_'+i+'_'+deps[t.input.stage]+'_'+t.input.direction).id);
   assert.match(productionRef(t.input),/assets\/portraits\/expansions\//u);
  }
 }
});

test('8-way v2 accepts exact terminal proof and fails a chain with multiple blocked descendants',async t=>{
 const {eightType,eightExpansionSchema}=await import('./portrait-eight-contract.mjs');
 const {productionRef}=await import('./portrait-production-contract.mjs');
 const payload={schemaVersion:eightExpansionSchema,projectId:'binari',npcId:'npc.fixture',portraits:[{id:'standard-idle',sha256:'a'.repeat(64)}]};
 const folder=mkdtempSync(join(tmpdir(),'portrait-expansion-terminal-')),db=join(folder,'plan.db');
 const store=new PlannerStore(db);t.after(()=>{store.db.close();rmSync(folder,{recursive:true,force:true});});
 const row=(ch)=>({officialRequestId:'request.official.'+ch.repeat(64),projectId:'binari',requestType:eightType,schemaVersion:eightExpansionSchema,payload,
  payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1});
 const setup=(ch,block)=>{
  const r=row(ch),{tasks,payload}=buildPlan(r,{historical:true});
  store.db.prepare("INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?,NULL)").run(r.officialRequestId,r.projectId,r.requestType,r.schemaVersion,payload,r.payloadSha256,1,'planned',1);
  for(const task of tasks)store.db.prepare("INSERT INTO workflow_tasks(task_id,official_request_id,task_key,task_type,worker_type,task_input,depends_on_task_id,updated_at,status) VALUES(?,?,?,?,?,?,?,?,?)")
   .run(task.id,r.officialRequestId,task.key,task.type,task.workerType,canonical(task.input),task.dependsOn,1,'pending');
  for(const task of tasks){
   if(block&&task.input.direction==='e'){
    if(task.input.stage==='original')store.db.prepare("UPDATE workflow_tasks SET status='failed',retry_count=retry_limit WHERE task_id=?").run(task.id);
    continue;
   }
   store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?").run(productionRef(task.input),task.id);
  }
  return {r,tasks};
 };
 const completed=setup('d',false);const failed=setup('e',true);
 assert.deepEqual(store.terminalReady().map(x=>x.official_request_id),[completed.r.officialRequestId]);
 assert.deepEqual(store.terminalFailures().map(x=>x.official_request_id),[failed.r.officialRequestId]);
});

test('unpinned named portrait is retired in both intakes while its old saved graph is readable',t=>{
 const payload={projectId:'binari',schemaVersion:'ngs.npc-portrait-add',npcId:'npc.fixture',name:'차분',requirements:'기준 이미지에서 시선과 어깨만 조정합니다.'};
 const requestType='npc.portrait.add',row={officialRequestId:'request.official.'+'f'.repeat(64),projectId:'binari',
  schemaVersion:payload.schemaVersion,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:10,requestType};
 const command={sourceId:'local',requestType,idempotencyKey:'direct-fixture',payload};
 assert.throws(()=>validateOfficialSubmit(command),/NPC_DESIGN_REFERENCE_REQUIRED/);
 assert.throws(()=>validateVerifiedSpaceSubmit({...command,sourceId:'space'}),/NPC_DESIGN_REFERENCE_REQUIRED/);
 assert.throws(()=>buildPlan(row),/SCHEMA_RETIRED/);
 const {tasks:[t0,...extra]}=buildPlan(row,{historical:true});
 assert.equal(extra.length,0);assert.equal(t0.workerType,'image');assert.equal(t0.dependsOn,null);
 assert.equal(t0.input.requirements,payload.requirements);
});

test('one direction repair rejects new intake on all surfaces but preserves the historical proof graph',async()=>{
 const {directionRepairType:requestType,directionRepairSchema:schemaVersion,expansionGraph,sixExpansionSchema}=await import('./portrait-eight-contract.mjs');
 const payload={schemaVersion,projectId:'binari',npcId:'npc.fixture',
  portrait:{sourceId:'standard-idle',sourceSha256:'b'.repeat(64),officialRequestId:'request.official.'+'a'.repeat(64)},
  target:{direction:'e',sha256:'c'.repeat(64)}};
 const command={sourceId:'local',requestType,idempotencyKey:'fixture-repair',payload};
 assert.throws(()=>validateOfficialSubmit(command),/DIRECTION_REPAIR_RETIRED/);
 assert.throws(()=>validateVerifiedSpaceSubmit({...command,sourceId:'space'}),/DIRECTION_REPAIR_RETIRED/);
 const current={...payload,target:{...payload.target,direction:'ne'}};
 assert.throws(()=>validateVerifiedSpaceSubmit({...command,sourceId:'space',payload:current}),/DIRECTION_REPAIR_RETIRED/);
 for(const invalid of [{requirements:'임의 수정'},{reference:payload.target},{target:{...payload.target,direction:'center'}},{preset:'ignored'}])
   assert.throws(()=>validateOfficialSubmit({...command,payload:{...payload,...invalid}}));
 const plan=buildPlan({officialRequestId:'request.official.'+'f'.repeat(64),projectId:'binari',schemaVersion,
  payload:current,payloadSha256:sha(canonical(current)),status:'registered',registeredAt:1,requestType},{historical:true});
 const branch=expansionGraph({schemaVersion:sixExpansionSchema,npcId:payload.npcId,
  portraits:[{id:payload.portrait.sourceId,sha256:payload.portrait.sourceSha256}]}).filter(t=>t.input.direction==='ne');
 assert.equal(plan.tasks.length,6);
 assert.deepEqual(plan.tasks.map(t=>{const {repair,...input}=t.input;return {key:t.key,input,workerType:t.workerType,
  depends:plan.tasks.find(task=>task.id===t.dependsOn)?.key??null};}),branch);
 assert.ok(plan.tasks.every(t=>t.input.repair.targetSha256===payload.target.sha256&&t.input.repair.portraitRequestId===payload.portrait.officialRequestId));
});

test('new six-way official intake plans only six exact original image tasks; old paths remain historical',async t=>{
 const {eightType,sixRawSchema,sixExpansionSchema}=await import('./portrait-eight-contract.mjs');
 const {productionRef}=await import('./portrait-production-contract.mjs');
 const payload={schemaVersion:sixRawSchema,projectId:'binari',npcId:'npc.fixture',
  portraits:[{id:'standard-idle',sha256:'a'.repeat(64)}]};
 const sourceKey='ngs.space.12345678-1234-4234-8234-123456789abc',sourceId='space';
 assert.equal(validateVerifiedSpaceSubmit({sourceId,requestType:eightType,idempotencyKey:sourceKey,payload}).payload,canonical(payload));
 assert.equal(validateOfficialSubmit({sourceId:'local',requestType:eightType,idempotencyKey:'test',payload}).payload,canonical(payload));
 assert.throws(()=>validateOfficialSubmit({sourceId:'local',requestType:eightType,idempotencyKey:'test',
  payload:{...payload,schemaVersion:sixExpansionSchema}}),/SIX_WAY_REQUIRED/);
 const officialRequestId='request.official.'+sha(canonical(['request.official.v1',sourceId,'binari',sourceKey]));
 const plan={officialRequestId,sourceId,sourceKey,projectId:'binari',requestType:eightType,
  schemaVersion:sixRawSchema,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1};
 const {tasks}=buildPlan(plan);
 assert.deepEqual(tasks.map(t=>t.input.direction),['n','ne','se','s','sw','nw']);
 assert.ok(tasks.every(t=>t.dependsOn===null&&t.input.stage==='original'&&t.input.raw===true&&t.workerType==='image'));
 const folder=mkdtempSync(join(tmpdir(),'portrait-raw-terminal-')),db=join(folder,'plan.db');
 const store=new PlannerStore(db);t.after(()=>{store.db.close();rmSync(folder,{recursive:true,force:true});});
 store.stage(plan);store.acknowledge(officialRequestId);
 for(const task of tasks)
   store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?").run(productionRef(task.input,officialRequestId),task.id);
 assert.deepEqual(store.terminalReady().map(x=>x.official_request_id),[officialRequestId]);
});

test('legacy named portrait readback keeps a distinct exact result for each historical request',async t=>{
 const {namedPortraitWorkerKey}=await import('./named-portrait-contract.mjs');
 const payload={projectId:'binari',schemaVersion:'ngs.npc-portrait-add',npcId:'npc.fixture',name:'같은 이름',requirements:'시선만 옆으로'};
 const requestType='npc.portrait.add',command={sourceId:'local',requestType,idempotencyKey:'same-label',payload};
 assert.throws(()=>validateOfficialSubmit(command),/NPC_DESIGN_REFERENCE_REQUIRED/);
 assert.throws(()=>validateVerifiedSpaceSubmit({...command,sourceId:'space'}),/NPC_DESIGN_REFERENCE_REQUIRED/);
 assert.throws(()=>validateOfficialSubmit({...command,payload:{...payload,key:'user-supplied'}}));
 const folder=mkdtempSync(join(tmpdir(),'named-keyless-'));
 const store=new PlannerStore(join(folder,'plan.db'));t.after(()=>{store.db.close();rmSync(folder,{recursive:true,force:true});});
 const ids=[];
 for (const char of ['a','b']){
  const row={officialRequestId:'request.official.'+char.repeat(64),projectId:'binari',
   schemaVersion:payload.schemaVersion,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:10,requestType};
  const {tasks:[task,...rest]}=buildPlan(row,{historical:true});assert.deepEqual(rest,[]);
  assert.deepEqual(task.input,{npcId:payload.npcId,name:payload.name,requirements:payload.requirements});
  assert.equal(task.dependsOn,null);
  store.db.prepare("INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?,NULL)").run(row.officialRequestId,row.projectId,row.requestType,row.schemaVersion,canonical(payload),row.payloadSha256,10,'planned',10);
  store.db.prepare("INSERT INTO workflow_tasks(task_id,official_request_id,task_key,task_type,worker_type,task_input,depends_on_task_id,updated_at,status) VALUES(?,?,?,?,?,?,?,?,?)")
   .run(task.id,row.officialRequestId,task.key,task.type,task.workerType,canonical(task.input),task.dependsOn,10,'pending');
  const key=namedPortraitWorkerKey(task.id),ref=namedPortraitRef({...task.input,key});
  assert.match(key,/^np-[a-f0-9]{40}$/);
  store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?").run(char==='a'?ref:'invalid',task.id);
  ids.push({oid:row.officialRequestId,key});
 }
 assert.notEqual(ids[0].key,ids[1].key);
 assert.deepEqual(store.terminalReady().map(r=>r.official_request_id),[ids[0].oid]);
});
