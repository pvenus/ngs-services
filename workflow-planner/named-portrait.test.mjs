import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {canonical,sha} from './envelope.mjs';
import {PlannerStore,buildPlan} from './planner.mjs';
import {namedPortraitRef,validateNamedPortrait} from './named-portrait-contract.mjs';
import {validateOfficialSubmit,validateVerifiedSpaceSubmit} from '../request-service/request-envelope.mjs';

test('named portrait orders one document then one image and upgrades the unpublished first release',t=>{
 const payload={projectId:'binari',schemaVersion:'ngs.npc-portrait-add.v1',npcId:'npc.fixture',key:'combat',name:'전투',requirements:'검을 들고 방어 자세를 취합니다.'};
 const requestType='npc.portrait.add',idempotencyKey='fixture';
 const row={officialRequestId:'request.official.'+'a'.repeat(64),projectId:'binari',schemaVersion:payload.schemaVersion,
  payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1,requestType};
 assert.equal(validateOfficialSubmit({sourceId:'local',requestType,idempotencyKey,payload}).payload,canonical(payload));
 assert.throws(()=>validateVerifiedSpaceSubmit({sourceId:'space',requestType,idempotencyKey,payload}));
 const {tasks}=buildPlan(row);
 assert.equal(tasks.length,2);assert.equal(tasks[0].workerType,'document');assert.equal(tasks[1].workerType,'image');
 assert.equal(tasks[1].dependsOn,tasks[0].id);
 assert.equal(namedPortraitRef(tasks[1].input),'binari/npcs/npc.fixture/assets/portraits/combat/image.png');
 for(const key of ['../combat','Combat','LPT1','con','','a/b'])assert.throws(()=>validateNamedPortrait({...payload,key}));
 assert.throws(()=>validateNamedPortrait({...payload,requirements:''}));
 assert.throws(()=>validateNamedPortrait({...payload,overridePrompt:'value'}));
 const folder=mkdtempSync(join(tmpdir(),'portrait-plan-upgrade-')),db=join(folder,'plan.db');
 t.after(()=>rmSync(folder,{recursive:true,force:true}));
 let store=new PlannerStore(db);
 store.stage(row);store.acknowledge(row.officialRequestId);
 store.db.prepare("UPDATE workflow_tasks SET depends_on_task_id=NULL,status='failed',retry_count=3 WHERE task_id=?").run(tasks[1].id);
 store.db.prepare('DELETE FROM workflow_tasks WHERE task_id=?').run(tasks[0].id);
 store.db.close();store=new PlannerStore(db);t.after(()=>store.db.close());
 const migrated=store.db.prepare('SELECT * FROM workflow_tasks ORDER BY task_key').all();
 assert.equal(migrated.length,2);assert.equal(migrated[0].depends_on_task_id,tasks[0].id);
 assert.equal(migrated[0].retry_count,3);assert.equal(migrated[0].status,'pending');
});

test('8-way intake plans only raw image operations for each distinct checked, hash-pinned portrait',async()=>{
 const {eightType,eightSchema,eightDirections,eightRef,validateEight}=await import('./portrait-eight-contract.mjs');
 const payload={schemaVersion:eightSchema,projectId:'binari',npcId:'npc.fixture',portraits:[
  {id:'standard-idle',sha256:'a'.repeat(64)},{id:'named-combat',sha256:'b'.repeat(64)}]};
 const meta={officialRequestId:'request.official.'+'d'.repeat(64),registeredAt:1,requestType:eightType,schemaVersion:eightSchema,
  payload,projectId:'binari',status:'registered',payloadSha256:sha(validateEight(payload))};
 const {tasks}=buildPlan(meta);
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

test('production portrait holds exact predecessor for each of nine images, with no legacy resize profile',async()=>{
 const {productionSchema,productionType,productionDirections,productionKey,productionRef}=await import('./portrait-production-contract.mjs');
 const payload={projectId:'binari',schemaVersion:productionSchema,npcId:'npc.fixture',key:'combat-quarter',name:'전투 시험',requirements:'기존 인물의 낮은 검술 자세'};
 const officialRequestId='request.official.'+'b'.repeat(64),payloadSha256=sha(canonical(payload));
 const {tasks}=buildPlan({officialRequestId,projectId:'binari',requestType:'npc.portrait.add',schemaVersion:productionSchema,payload,payloadSha256,status:'registered',registeredAt:1});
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
