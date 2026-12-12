import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {buildPlan,PlannerStore,directions,pollOnce} from './planner.mjs';
import {canonical,sha,motionSelectionSlot,isReplaceSchema} from './envelope.mjs';

const {cases}=JSON.parse(readFileSync(new URL('../contracts/npc-one-stop-motion-selection.v1.fixture.json',import.meta.url),'utf8'));
const media=new Set(['npc.animation-native-png','npc.frames-postprocess']);
const hashRow=(row,payload)=>({...row,payload,payloadSha256:sha(canonical(payload))});

test('selected create/replacement DAGs match shared golden: cross-poses share directional appearance; outputs stay preset-specific',t=>{
 const s=new PlannerStore(':memory:');t.after(()=>s.close());
 for(const {row,tasks:golden} of cases){
  const {tasks,payload}=buildPlan(row);
  assert.deepEqual(tasks,golden);assert.equal(payload,canonical(row.payload));
  assert.equal(tasks.some(x=>x.type==='npc.delete-folder'),isReplaceSchema(row.schemaVersion));
  assert(!tasks.some(x=>x.key.startsWith('portrait_combat_')));
  const byKey=Object.fromEntries(tasks.map(t=>[t.key,t]));
  const selected=row.payload.motionSelection;
  assert.equal(tasks.filter(t=>media.has(t.type)).length,selected.length*16);
  for(const direction of directions)for(const {presetId,posePreset,assetSetSha256} of selected){
   const slot=motionSelectionSlot(presetId),a=byKey['animation_motion_'+slot+'_'+direction],f=byKey['frames_motion_'+slot+'_'+direction];
   const data={npcId:row.payload.character.npcId,direction,motion:presetId,posePreset,assetSetSha256};
   assert.equal(a.dependsOn,byKey['portrait_'+direction].id);
   assert.deepEqual(a.input,{...data,output:'native-png'});
   assert.equal(f.dependsOn,a.id);assert.deepEqual(f.input,{...data,input:'native-png'});
  }
  assert.equal(s.stage(row),true);assert.equal(s.stage(row),false);
  assert.equal(s.db.prepare('SELECT count(*) AS n FROM workflow_tasks WHERE official_request_id=?').get(row.officialRequestId).n,tasks.length);
 }
});

test('selected subset is authoritative, no injected defaults; legacy supported graph does not acquire new binding fields',()=>{
 const {row}=cases[0],{motionSelection,...common}=row.payload;
 const picked=buildPlan(hashRow(row,{...common,motionSelection:[motionSelection[0]]})).tasks.filter(t=>media.has(t.type));
 assert.equal(picked.length,16);assert(picked.every(task=>task.input.motion===motionSelection[0].presetId));
 const legacySchema='ngs.npc-one-stop.v1',legacyPayload={...common,schemaVersion:legacySchema,
  includeCombat:false,motionPresets:{walk:'walk',run:'run'}};
 const legacy=buildPlan(hashRow({...row,schemaVersion:legacySchema},legacyPayload)).tasks;
 assert.deepEqual(legacy.filter(t=>t.type==='npc.animation-native-png').slice(0,2).map(t=>[t.key,t.input]),[
  ['animation_walk_n',{npcId:common.character.npcId,direction:'n',motion:'walk',output:'native-png'}],
  ['animation_run_n',{npcId:common.character.npcId,direction:'n',motion:'run',output:'native-png'}]]);
 assert.throws(()=>buildPlan(hashRow({...row,schemaVersion:legacySchema},{...legacyPayload,includeCombat:true,combatMotionPresets:['attack-flat']})),
  /WORKFLOW_COMBAT_NOT_SUPPORTED/);
 assert.throws(()=>buildPlan({...row,payload:{...row.payload,motionSelection:motionSelection.toReversed()}}),/WORKFLOW_PAYLOAD_BINDING_CHANGED/);
 const large=buildPlan(hashRow(row,{...common,motionSelection:Array.from({length:20},(_,i)=>({...motionSelection[0],presetId:'pose-'+i}))}));
 assert.equal(large.tasks.filter(task=>media.has(task.type)).length,320);
 assert(new Set(large.tasks.map(task=>task.id)).size===large.tasks.length);
});

test('request and planner one-stop envelopes have identical wire validators',()=>{
 assert.deepEqual(readFileSync(new URL('./envelope.mjs',import.meta.url)),
  readFileSync(new URL('../request-service/one-stop-envelope.mjs',import.meta.url)));
});

test('legacy full replacement plans only the exact character owner and new creation cannot use it',()=>{
 const {row}=cases.find(test=>isReplaceSchema(test.row.schemaVersion));
 const payload={...row.payload,character:{...row.payload.character,npcId:'character.yeonwoo',slug:'yeonwoo',actId:'act01',chapterId:'chapter01'}};
 const {tasks}=buildPlan(hashRow(row,payload));
 assert.equal(tasks[0].type,'npc.delete-folder');
 assert.equal(tasks[1].dependsOn,tasks[0].id);
 assert(tasks.every(t=>t.input.npcId==='character.yeonwoo'));
 assert.throws(()=>buildPlan(hashRow(row,{...payload,character:{...payload.character,slug:'seojin'}})),/ONE_STOP_PAYLOAD_INVALID/);
 const create={...payload,schemaVersion:'ngs.npc-one-stop.selection.v1'};
 assert.throws(()=>buildPlan(hashRow({...row,schemaVersion:create.schemaVersion},create)),/ONE_STOP_PAYLOAD_INVALID/);
});

test('zero selected motions keep full planning and portrait DAG only',()=>{
 const {row}=cases[0];
 const selected=buildPlan(row).tasks.filter(t=>!media.has(t.type));
 const payload={...row.payload,motionSelection:[]};
 const result=buildPlan(hashRow(row,payload)).tasks;
 assert.deepEqual(result,selected);
 assert.equal(result.length,24);
 assert(result.some(t=>t.key==='portrait_representative'));
 assert.equal(result.filter(t=>t.key.match(/^portrait_(n|ne|e|se|s|sw|w|nw)$/)).length,8);
 assert(result.every(t=>!media.has(t.type)&&t.type!=='npc.delete-folder'));
 const v2={...payload,schemaVersion:'ngs.npc-one-stop.selection.v2'};
 const v2Tasks=buildPlan(hashRow({...row,schemaVersion:v2.schemaVersion},v2)).tasks;
 assert.equal(v2Tasks.filter(t=>t.type==='npc.portrait-pixel').length,9);
 assert(v2Tasks.every(t=>!media.has(t.type)));
});

test('separate basic schema builds originals only with independent combat opt-in',()=>{
 const {row}=cases[0],{motionSelection,...common}=row.payload;
 const schemaVersion='ngs.npc-one-stop.basic.v1';
 const make=(includeCombat,extra={})=>{const payload={...common,schemaVersion,includeCombat,character:{...common.character,actId:'act01'},...extra};
   return buildPlan(hashRow({...row,schemaVersion},payload));};
 for(const combat of [false,true]){
  const tasks=make(combat).tasks;
  assert.deepEqual(tasks.map(t=>t.key),['preset','planning_overview','planning_portrait_art','planning_representative',
    'portrait_representative','planning_idle','portrait_idle_reference',
    ...(combat?['planning_combat','portrait_combat_reference']:[])]);
  assert(tasks.every(t=>!t.input.imageStyle&&!t.input.direction));
  assert.deepEqual(tasks[0].input,{npcId:common.character.npcId,mode:'new',noOldDataReuse:true});
 }
 assert.deepEqual(make(true,{combatRequirements:'오른손 환도'}).tasks,make(true).tasks);
 assert.throws(()=>make(false,{combatRequirements:'오른손 환도'}));
 assert.throws(()=>make(true,{combatRequirements:' '}));
 assert.throws(()=>make(true,{combatRequirements:'가'.repeat(901)}));
 assert.throws(()=>make(false,{motionSelection})); assert.throws(()=>make(undefined));
 assert.throws(()=>make(false,{character:{...common.character,npcId:'npc.wrong'}}));
});

test('multi-dependency rollout pins independent same-request planning and representative edges',t=>{
 const {row}=cases[0],{motionSelection,...common}=row.payload;
 const schemaVersion='ngs.npc-one-stop.basic.v1';
 const request=hashRow({...row,schemaVersion},{...common,schemaVersion,includeCombat:true,character:{...common.character,actId:'act01'}});
 const old=new PlannerStore(':memory:'), enabled=new PlannerStore(':memory:',{multiDependencies:true});
 t.after(()=>{old.close();enabled.close();});
 old.stage(request);enabled.stage(request);
 const query=(s,key)=>s.db.prepare('SELECT * FROM workflow_tasks WHERE task_key=? AND official_request_id=?').get(key,request.officialRequestId);
 const rep=query(enabled,'portrait_representative');
 for(const pose of ['idle','combat']){
  const key='portrait_'+pose+'_reference', parent=query(enabled,'planning_'+pose);
  assert.equal(query(old,key).depends_on_task_id_2,null);
  assert.equal(query(enabled,key).depends_on_task_id,parent.task_id);
  assert.equal(query(enabled,key).depends_on_task_id_2,rep.task_id);
  assert.equal(query(enabled,key).depends_on_task_id_3,null);
  const update=enabled.db.prepare('UPDATE workflow_tasks SET depends_on_task_id_2=? WHERE task_id=?');
  const id=query(enabled,key).task_id;
  assert.throws(()=>update.run(parent.task_id,id),/CHECK/);
  assert.throws(()=>update.run(id,id),/CHECK/);
  assert.throws(()=>update.run('bad',id),/CHECK|WORKFLOW_DEPENDENCY_FOREIGN_KEY/);
  assert.throws(()=>update.run('workflow.task.'+'f'.repeat(64),id),/WORKFLOW_DEPENDENCY_FOREIGN_KEY/);
 }
 const neighbor={...request,officialRequestId:'request.official.'+'f'.repeat(64)};
 enabled.stage(neighbor);
 const neighborRep=enabled.db.prepare("SELECT task_id FROM workflow_tasks WHERE task_key='portrait_representative' AND official_request_id=?").get(neighbor.officialRequestId);
 assert.throws(()=>enabled.db.prepare('UPDATE workflow_tasks SET depends_on_task_id_2=? WHERE task_id=?')
   .run(neighborRep.task_id,query(enabled,'portrait_idle_reference').task_id),/WORKFLOW_DEPENDENCY_FOREIGN_KEY/);
});

test('representative-only basic v2 plans exactly the five core stages and forbids implicit or explicit extra poses', t=>{
 const schemaVersion='ngs.npc-one-stop.basic.v2';
 const {row:{payload:prior,...base}}=cases[0];
 const {motionSelection,...common}=prior;
 const payload={...common,schemaVersion,character:{...common.character,actId:'act01',chapterId:'chapter01'}};
 const row=hashRow({...base,schemaVersion},payload),store=new PlannerStore(':memory:');t.after(()=>store.close());
 const {tasks}=buildPlan(row);
 assert.deepEqual(tasks.map(x=>x.key),['preset','planning_overview','planning_portrait_art','planning_representative','portrait_representative']);
 assert.deepEqual(tasks.map(x=>x.workerType),['document','document','document','document','image']);
 assert.deepEqual(tasks.map(x=>x.dependsOn),[null,...tasks.slice(0,-1).map(x=>x.id)]);
 assert.equal(store.stage(row),true);
 for(const extra of [{includeCombat:false},{includeCombat:true},{combatRequirements:'sword'},{motionSelection:[]}])
  assert.throws(()=>buildPlan(hashRow(row,{...payload,...extra})),/NGS_ONE_STOP_PAYLOAD_INVALID/);
 const oldSchema='ngs.npc-one-stop.basic.v1';
 const old=buildPlan(hashRow({...row,schemaVersion:oldSchema},{...payload,schemaVersion:oldSchema,includeCombat:true}));
 assert(old.tasks.some(x=>x.key==='portrait_idle_reference'));
 assert(old.tasks.some(x=>x.key==='portrait_combat_reference'));
});

test('NPC request becomes officially failed only after exact retry exhaustion and status ACK',async t=>{
 const schemaVersion='ngs.npc-one-stop.basic.v2';
 const {row:{payload:prior,...base}}=cases[0];
 const {motionSelection,...common}=prior;
 const row=hashRow({...base,schemaVersion},{...common,schemaVersion,character:{...common.character,actId:'act01',chapterId:'chapter01'}});
 const store=new PlannerStore(':memory:');t.after(()=>store.close());
 store.stage(row);store.acknowledge(row.officialRequestId);
 const db=store.db,id=row.officialRequestId;
 const portrait=(status,retries,ref=null)=>db.prepare(`UPDATE workflow_tasks SET status=?,retry_count=?,result_ref=?
   WHERE official_request_id=? AND task_key='portrait_representative'`).run(status,retries,ref,id);
 db.prepare(`UPDATE workflow_tasks SET status='completed',result_ref='fixture.retained'
   WHERE official_request_id=? AND task_key<>'portrait_representative'`).run(id);
 portrait('failed',29);assert.deepEqual(store.terminalFailures(),[]);
 portrait('running',30);assert.deepEqual(store.terminalFailures(),[]);
 portrait('failed',30,'fixture.unresolved-publication');assert.deepEqual(store.terminalFailures(),[]);
 portrait('running',30);
 db.prepare("UPDATE workflow_tasks SET save_started_at=updated_at WHERE official_request_id=? AND task_key='portrait_representative'").run(id);
 assert.deepEqual(store.terminalFailures(),[],'an open save reservation blocks terminal status');
 db.prepare("UPDATE workflow_tasks SET save_started_at=NULL WHERE official_request_id=? AND task_key='portrait_representative'").run(id);
 portrait('failed',30);
 assert.deepEqual(store.terminalFailures(),[{official_request_id:id,request_type:'npc.workflow'}]);
 const rows=()=>db.prepare('SELECT * FROM workflow_tasks WHERE official_request_id=? ORDER BY task_key').all(id);
 const snapshot=rows();
 const run=()=>db.prepare('SELECT state,reason FROM workflow_runs WHERE official_request_id=?').get(id);
 let sent=0;
 const rs={async call(tool,args){
  if(tool==='request_workflow_list')return {requests:[],nextCursor:null};
  assert.equal(tool,'request_update_status');
  assert.deepEqual(args,{officialRequestId:id,status:'failed'});
  if(++sent===1)throw Error('lost response');
  return args;
 }};
 assert.equal((await pollOnce(store,rs)).failed,0);
 assert.equal(run().state,'planned');
 assert.equal((await pollOnce(store,rs)).failed,1);
 assert.equal(run().state,'failed');
 assert.equal(run().reason,'WORKFLOW_TASK_RETRIES_EXHAUSTED');
 assert.deepEqual(rows(),snapshot);
 assert.equal((await pollOnce(store,rs)).failed,0);
 assert.equal(sent,2);
});

test('NPC exhausted stage blocks exact downstream work, not independent branches or malformed graphs',t=>{
 const {row}=cases[0],store=new PlannerStore(':memory:',{multiDependencies:true});t.after(()=>store.close());
 const db=store.db,id=row.officialRequestId;store.stage(row);store.acknowledge(id);
 const update=(key,status,retries=0)=>db.prepare('UPDATE workflow_tasks SET status=?,retry_count=? WHERE official_request_id=? AND task_key=?').run(status,retries,id,key);
 for(const key of ['preset','planning_overview','planning_portrait_art','planning_representative'])update(key,'completed');
 update('portrait_representative','failed',30);
 assert.deepEqual(store.terminalFailures(),[],'independent pose planning is still runnable');
 for(const x of buildPlan(row,{multiDependencies:true}).tasks)if(x.key.startsWith('planning_'))update(x.key,'completed');
 assert.deepEqual(store.terminalFailures(),[{official_request_id:id,request_type:'npc.workflow'}]);
 const match=buildPlan(row,{multiDependencies:true}).tasks.find(x=>x.key==='portrait_idle_reference');
 db.prepare('UPDATE workflow_tasks SET task_input=? WHERE task_id=?').run('{}',match.id);
 assert.deepEqual(store.terminalFailures(),[],'mismatched persisted task inputs are never finalized');
});
