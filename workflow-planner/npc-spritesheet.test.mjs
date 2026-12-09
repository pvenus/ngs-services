import test from 'node:test';
import assert from 'node:assert/strict';
import {canonical,sha} from './envelope.mjs';
import {buildPlan,PlannerStore} from './planner.mjs';
import {validateOfficialSubmit,validateVerifiedSpaceSubmit} from '../request-service/request-envelope.mjs';
import {spriteType,spriteSchema,spriteTask,spriteFinish,spritePixel,spriteUpscale,spritePrepare,spriteSheet,spriteSheetUpscale,spriteAssemble,spriteKey,spriteDirections,spriteResultRef,spriteUpscaleType,spriteUpscaleSchema,spriteUpscaleKey} from './npc-spritesheet-contract.mjs';
const payload={schemaVersion:spriteSchema,projectId:'binari',npcId:'npc.fixture',name:'달리는 서진',portraitName:'named-combat',variants:['quarter','pixel'],motionPrompt:'Move once.\nFixed camera.'};
const cmd={sourceId:'local',requestType:spriteType,idempotencyKey:'sprite-fixture',payload};
const officialRequestId='request.official.'+'a'.repeat(64);
const row={officialRequestId,projectId:'binari',requestType:spriteType,schemaVersion:spriteSchema,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1};
test('SpriteSheet accepts selected editions from Local and verified Space and plans 16 independent image tasks and 8 pixel tasks and 16 split tasks',()=>{
 assert.equal(validateOfficialSubmit(cmd).payload,canonical(payload));
 assert.equal(validateOfficialSubmit({...cmd,payload:{...payload,variants:['pixel']}}).projectId,'binari');
 assert.equal(validateVerifiedSpaceSubmit({...cmd,sourceId:'space'}).payload,canonical(payload));
 const sourceKey='sprite-fixture';
 const site={...row,sourceId:'space',sourceKey,officialRequestId:'request.official.'+sha(canonical(['request.official.v1','space','binari',sourceKey]))};
 assert.deepEqual(buildPlan(site).tasks.map(t=>t.key),buildPlan(row).tasks.map(t=>t.key));
 assert.throws(()=>buildPlan({...site,officialRequestId:row.officialRequestId}),/INVALID/);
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

test('one SpriteSheet batch can translate, reorder and delete only via three exact claims',async()=>{
 const requestType='file.update',schemaVersion='ngs.file-update.v1';
 const path=`npc.fixture/spritesheets/${officialRequestId}/n/quarter/frames`;
 const submitted={schemaVersion,projectId:'binari',target:{root:'canonical-files/binari/npcs',kind:'spritesheet',path},
  expected:{revision:1,officialRequestId},content:{basis:['b'.repeat(64),'c'.repeat(64),'d'.repeat(64)],
   frames:[{index:2,x:4,y:-1},{index:0,x:0,y:0}]}};
 const row={officialRequestId:'request.official.'+'e'.repeat(64),projectId:'binari',requestType,schemaVersion,
  payload:submitted,payloadSha256:sha(canonical(submitted)),status:'registered',registeredAt:1};
 const command={sourceId:'local',requestType,idempotencyKey:'batch-fixture',payload:submitted};
 assert.equal(validateOfficialSubmit(command).payload,canonical(submitted));
 for(const frames of [[],[submitted.content.frames[0],submitted.content.frames[0]],[{index:3,x:0,y:0}],[{index:1,x:1025,y:0}]])
  assert.throws(()=>validateOfficialSubmit({...command,payload:{...submitted,content:{...submitted.content,frames}}}),/INVALID/);
 assert.equal(validateVerifiedSpaceSubmit({...command,sourceId:'space'}).payload,canonical(submitted));
 const tasks=buildPlan(row).tasks;
 assert.deepEqual(tasks.map(t=>t.key),['sprite_frames_position','sprite_frames_reorder','sprite_frames_delete_renumber']);
 assert.deepEqual(tasks.map(t=>t.dependsOn),[null,tasks[0].id,tasks[1].id]);
 assert.ok(tasks.every(t=>t.workerType==='postprocess'&&t.type==='file.update'));
 const store=new PlannerStore(':memory:',{readCinematicPublication:async x=>({ok:true,resultRef:x.resultRef})});
 store.stage(row);store.acknowledge(row.officialRequestId);
 const done=(i,ref)=>store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?").run(ref,tasks[i].id);
 const privatePrefix=`ngs-private:npc-spritesheet/${row.officialRequestId}`;
 done(0,privatePrefix+'/position');done(1,privatePrefix+'/reorder');
 assert.deepEqual(store.terminalReady(),[]);
 const finalRef='binari/npcs/'+path;
 done(2,finalRef);
 const terminal=store.terminalReady();
 assert.equal(terminal.length,1);
 assert.equal(terminal[0].publication.resultRef,finalRef);
 done(1,privatePrefix+'/bogus');
 assert.deepEqual(store.terminalReady(),[]);
 store.close();
});

test('formal V2V planning yields eight independent four-task lanes',()=>{
 const {variants,motionPrompt,...common}=payload;
 const v2v={...common,portraitName:'standard-representative',v2vItemId:'animation.'+'b'.repeat(64)};
 assert.equal(validateOfficialSubmit({...cmd,payload:v2v}).payload,canonical(v2v));
 assert.equal(validateVerifiedSpaceSubmit({...cmd,sourceId:'space',payload:v2v}).payload,canonical(v2v));
 for(const bad of [{variants},{motionPrompt},{v2vItemId:'animation.fixture'},{portraitName:'standard-idle'},{portraitName:'named-../../x'}])
  assert.throws(()=>validateOfficialSubmit({...cmd,payload:{...v2v,...bad}}),/INVALID/);
 const run={...row,payload:v2v,payloadSha256:sha(canonical(v2v))};
 const jobs=buildPlan(run).tasks;
 assert.equal(jobs.length,32);
 const sourceKey='sprite-v2v-fixture';
 const space={...run,sourceId:'space',sourceKey,officialRequestId:'request.official.'+sha(canonical(['request.official.v1','space','binari',sourceKey]))};
 assert.deepEqual(buildPlan(space).tasks.map(({key,type,workerType,input})=>({key,type,workerType,input})),
                  jobs.map(({key,type,workerType,input})=>({key,type,workerType,input})));
 const store=new PlannerStore(':memory:');
 store.stage(run);store.acknowledge(officialRequestId);
 const complete=(id,ref)=>store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?").run(ref,id);
 const privateRef='sprite.transient.'+'f'.repeat(64);
 for(const [i,d] of spriteDirections.entries()){
  const [prep,render,upscale,finish]=jobs.slice(i*4,i*4+4);
  const input={...v2v,direction:d,variant:'quarter'};
  assert.deepEqual([prep,render,upscale,finish].map(t=>t.key),['prepare','render-sheet','upscale-sheet','assemble'].map(stage=>spriteKey(d,'quarter',stage)));
  assert.deepEqual([prep,render,upscale,finish].map(t=>t.type),[spritePrepare,spriteSheet,spriteSheetUpscale,spriteAssemble]);
  assert.deepEqual([prep,render,upscale,finish].map(t=>t.workerType),['postprocess','image','upscale','postprocess']);
  assert.deepEqual([prep,render,upscale,finish].map(t=>t.input),[input,input,input,input]);
  assert.deepEqual([prep,render,upscale,finish].map(t=>t.dependsOn),[null,prep.id,render.id,upscale.id]);
  assert.deepEqual(finish.additionalDependencies,undefined);
  assert.equal(store.db.prepare('SELECT depends_on_task_id_2 id FROM workflow_tasks WHERE task_id=?').get(finish.id).id,null);
  complete(prep.id,privateRef);complete(render.id,privateRef);
  if(d==='nw'){
   store.db.prepare("UPDATE workflow_tasks SET status='failed',retry_count=retry_limit WHERE task_id=?").run(upscale.id);
   assert.equal(store.terminalReady().length,0);
   assert.equal(store.terminalFailures().length,1);
   store.db.prepare("UPDATE workflow_tasks SET status='pending',retry_count=0 WHERE task_id=?").run(upscale.id);
   assert.equal(store.db.prepare('SELECT status FROM workflow_tasks WHERE task_id=?').get(render.id).status,'completed');
   assert.equal(store.terminalFailures().length,0);
  }
  complete(upscale.id,privateRef);
  complete(finish.id,spriteResultRef(v2v.npcId,officialRequestId,d,'quarter'));
 }
 assert.equal(store.terminalReady().length,1);
 store.close();
});

test('completed two-task native V2V remains readable but replay does not replan',()=>{
 const {variants,motionPrompt,...common}=payload;
 const v2v={...common,portraitName:'standard-representative',v2vItemId:'animation.'+'b'.repeat(64)};
 const run={...row,payload:v2v,payloadSha256:sha(canonical(v2v))};
 const store=new PlannerStore(':memory:');
 store.stage(run);store.acknowledge(officialRequestId);
 for(const task of buildPlan(run).tasks.reverse())store.db.prepare('DELETE FROM workflow_tasks WHERE task_id=?').run(task.id);
 const previous=buildPlan(run,{historicalV2vGraph:true}).tasks;
 const add=store.db.prepare(`INSERT INTO workflow_tasks(task_id,official_request_id,task_key,task_type,worker_type,task_input,depends_on_task_id,updated_at,status,result_ref)
   VALUES(?,?,?,?,?,?,?,?,?,?)`);
 for(const job of previous){
  const ref=job.type===spriteFinish?spriteResultRef(v2v.npcId,officialRequestId,job.input.direction,'quarter'):'sprite.transient.'+'f'.repeat(64);
  add.run(job.id,officialRequestId,job.key,job.type,job.workerType,canonical(job.input),job.dependsOn,1,'completed',ref);
 }
 assert.equal(store.stage(run),false);
 assert.equal(store.db.prepare('SELECT count(*) n FROM workflow_tasks').get().n,16);
 assert.equal(store.terminalReady().length,1);
 store.db.prepare("UPDATE workflow_tasks SET status='pending',result_ref=NULL WHERE task_key=?").run(spriteKey('nw','quarter',true));
 assert.equal(store.terminalReady().length,0);
 store.close();
});

test('old automatic V2V upscale DAGs cannot restart; completed ones retain exact publication proof',()=>{
 const {variants,motionPrompt,...common}=payload;
 const v2v={...common,portraitName:'standard-representative',v2vItemId:'animation.'+'b'.repeat(64)};
 const run={...row,payload:v2v,payloadSha256:sha(canonical(v2v))};
 const store=new PlannerStore(':memory:');
 store.stage(run);store.acknowledge(officialRequestId);
 for(const task of buildPlan(run).tasks.reverse())store.db.prepare('DELETE FROM workflow_tasks WHERE task_id=?').run(task.id);
 const historical=buildPlan(run,{historicalV2vGraph:true}).tasks;
 for(const job of historical){
  const key=job.type===spriteFinish?spriteKey(job.input.direction,'quarter','upscale'):job.key;
  const id='workflow.task.'+sha(canonical([officialRequestId,key]));
  store.db.prepare("INSERT INTO workflow_tasks(task_id,official_request_id,task_key,task_type,worker_type,task_input,depends_on_task_id,updated_at) VALUES(?,?,?,?,?,?,?,?)")
   .run(id,officialRequestId,key,job.type===spriteFinish?spriteUpscale:job.type,job.type===spriteFinish?'upscale':'image',canonical(job.input),job.dependsOn,1);
 }
 assert.equal(store.stage(run),false,'replay cannot replace old graph');
 assert.equal(store.terminalReady().length,0);
 assert.deepEqual(store.terminalFailures().map(x=>({...x})),[{official_request_id:officialRequestId,request_type:spriteType}]);
 const final=store.db.prepare("SELECT task_id FROM workflow_tasks WHERE task_type=? LIMIT 1").get(spriteUpscale).task_id;
 store.db.prepare("UPDATE workflow_tasks SET status='running' WHERE task_id=?").run(final);
 assert.equal(store.terminalFailures().length,0,'do not interrupt exact in-flight work');
 store.db.prepare("UPDATE workflow_tasks SET status='pending' WHERE task_id=?").run(final);
 const done=store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_key=?");
 for(const direction of spriteDirections) {
  done.run('sprite.transient.'+'f'.repeat(64),spriteKey(direction,'quarter'));
  done.run(spriteResultRef(v2v.npcId,officialRequestId,direction,'quarter'),spriteKey(direction,'quarter','upscale'));
 }
 assert.equal(store.terminalReady().length,1);
 assert.equal(store.terminalFailures().length,0);
 store.db.prepare("UPDATE workflow_tasks SET status='pending',result_ref=NULL WHERE task_id=?").run(final);
 assert.equal(store.terminalFailureAcknowledged(officialRequestId,spriteType),1);
 assert.equal(store.db.prepare('SELECT reason FROM workflow_runs').get().reason,'WORKFLOW_NPC_SPRITESHEET_AUTOMATIC_SCALE_RETIRED');
 assert.equal(store.db.prepare("SELECT count(*) n FROM workflow_tasks WHERE worker_type='postprocess'").get().n,0);
 store.close();
});


test('explicit V2V upscale accepts both channels, pins edited frame order, and plans one new direction only',()=>{
 const sourceItemId='request.official.'+'b'.repeat(64);
 const p={schemaVersion:spriteUpscaleSchema,projectId:'binari',npcId:'npc.fixture',name:'Upscale',sourceItemId,direction:'se',
  sourceVariant:'quarter',sourceFrameSha256:Array.from({length:16},(_,i)=>sha(String(i)))};
 const args={...cmd,payload:p,requestType:spriteUpscaleType};
 assert.equal(validateOfficialSubmit(args).payload,canonical(p));
 assert.equal(validateVerifiedSpaceSubmit({...args,sourceId:'space'}).payload,canonical(p));
 assert.throws(()=>validateOfficialSubmit({...args,payload:{...p,sourceFrameSha256:p.sourceFrameSha256.slice(1)}}),/INVALID/);
 assert.throws(()=>validateOfficialSubmit({...args,payload:{...p,sourceVariant:'pixel'}}),/INVALID/);
 const run={...row,requestType:spriteUpscaleType,schemaVersion:spriteUpscaleSchema,payload:p,payloadSha256:sha(canonical(p))};
 const jobs=buildPlan(run).tasks;
 assert.equal(jobs.length,1);
 assert.deepEqual(jobs[0],{id:'workflow.task.'+sha(canonical([officialRequestId,spriteUpscaleKey])),key:spriteUpscaleKey,type:spriteUpscaleType,
  workerType:'upscale',dependsOn:null,input:p});
 const store=new PlannerStore(':memory:');store.stage(run);store.acknowledge(officialRequestId);
 const resultRef=spriteResultRef(p.npcId,officialRequestId,'se','quarter');
 store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?").run(resultRef,jobs[0].id);
 assert.deepEqual(store.terminalReady(),[{official_request_id:officialRequestId,publication:{family:spriteUpscaleType,officialRequestId,resultRef}}]);
 store.close();
});

test('one official request is the exact same directional subgraph for portrait and V2V',()=>{
 const {variants,motionPrompt,...base}=payload;
 for(const full of [{...payload,variants:['quarter']},{...base,portraitName:'standard-representative',v2vItemId:'animation.'+'9'.repeat(64)}]){
  const selected={...full,selectedDirection:'nw',replaceItemId:'request.official.'+'6'.repeat(64),expectedFrameSha256:['b'.repeat(64)]};
  assert.equal(validateOfficialSubmit({...cmd,payload:selected}).payload,canonical(selected));
  assert.equal(validateVerifiedSpaceSubmit({...cmd,sourceId:'space',payload:selected}).payload,canonical(selected));
  const plan=p=>buildPlan({...row,payload:p,payloadSha256:sha(canonical(p))}).tasks;
  assert.deepEqual(plan(selected),plan(full).filter(t=>t.input.direction==='nw'));
  assert.equal(plan(selected).length,full.v2vItemId?4:2);
  for(const selectedDirection of [null,'bad',['n','s']])assert.throws(()=>validateOfficialSubmit({...cmd,payload:{...full,selectedDirection}}),/INVALID/);
 }
});

test('V2V sampling selectors use one admitted chain in all supported layouts',()=>{
 const {variants,motionPrompt,...common}=payload;
 for(const v2vFrameCount of [16,12,9]){
  const v2v={...common,portraitName:'standard-representative',v2vItemId:'animation.'+'b'.repeat(64),v2vFrameCount};
  assert.equal(validateOfficialSubmit({...cmd,payload:v2v}).payload,canonical(v2v));
  assert.equal(validateVerifiedSpaceSubmit({...cmd,sourceId:'space',payload:v2v}).payload,canonical(v2v));
  const taskList=buildPlan({...row,payload:v2v,payloadSha256:sha(canonical(v2v))}).tasks;
  assert.equal(taskList.length,32);
  for(const worker of ['image','upscale'])
   assert.equal(taskList.filter(t=>t.workerType===worker).length,8);
  assert.ok(taskList.every(t=>t.input.v2vFrameCount===v2vFrameCount));
  assert.throws(()=>validateOfficialSubmit({...cmd,payload:{...v2v,v2vFrameCount:8}}),/INVALID/);
 }
});
