import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createServer} from 'node:http';
import {canonical,sha} from './envelope.mjs';
import {PlannerStore,pollOnce,buildPlan} from './planner.mjs';
import {createRSClient,makeLoopbackTransport} from './rs.mjs';

function row(key='fixture',replace=true,combat=false){
 const payload={schemaVersion:replace?'ngs.npc-one-stop.replace.v1':'ngs.npc-one-stop.v1',projectId:'binari',
  character:{npcId:'npc.fixture',name:'테스트 인물',slug:'fixture',role:'마을 주민',actId:'act1',chapterId:'ch1'},
  intent:'불투명한 치마가 무릎을 가리는 동작',sourceRefs:['story.ch1.fixture'],includeCombat:combat};
 if(combat)payload.combatMotionPresets=['attack'];
 return {officialRequestId:'request.official.'+sha(key),projectId:'binari',requestType:'npc.workflow',schemaVersion:payload.schemaVersion,
  payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1795290000000};
}
function fixture(t){
 const temp=mkdtempSync(join(tmpdir(),'workflow-planner-'));t.after(()=>rmSync(temp,{recursive:true,force:true}));
 const file=join(temp,'workflow.sqlite');
 return {file,open(){const store=new PlannerStore(file);t.after(()=>{if(store.db.isOpen)store.close();});return store;}};
}
const tasks=store=>store.db.prepare('SELECT * FROM workflow_tasks ORDER BY rowid').all();
const runs=store=>store.db.prepare('SELECT * FROM workflow_runs ORDER BY rowid').all();
const page=requests=>({requests,nextCursor:null});
const conf=()=>Object.assign(Error('fixture-conflict'),{rsStatus:409});
function service(rows,update=(id,status)=>({officialRequestId:id,status})){
 return {async call(tool,args){
  if(tool==='request_workflow_list')return page(rows);
  assert.equal(tool,'request_update_status');assert.equal(args.status,'planned');
  return update(args.officialRequestId,args.status);
 }};
}

function newNpc(key='modern'){
 const payload={schemaVersion:'ngs.npc-design-generate',projectId:'binari',kind:'original',intent:'이름: 테스트'};
 return {officialRequestId:'request.official.'+sha(key),projectId:'binari',requestType:'npc.design.generate',
  schemaVersion:payload.schemaVersion,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1795290000000};
}
test('new NPC plans raw rendering and dependent alpha; legacy preset and planning authoring never get a DAG',async t=>{
 const store=fixture(t).open(),legacy=row(),modern=newNpc(),out=[];
 assert.throws(()=>store.stage(legacy),/NPC_PLANNING_WORKFLOW_RETIRED/);
 for(const requestType of ['npc.planning.add','npc.planning.update'])assert.throws(()=>store.stage({...legacy,requestType}),/NPC_PLANNING_WORKFLOW_RETIRED/);
 const rs={async call(tool,args){if(tool==='request_workflow_list')return page([legacy,modern]);out.push(args);return args;}};
 const report=await pollOnce(store,rs);
 assert.deepEqual(out,[{officialRequestId:legacy.officialRequestId,status:'failed'},{officialRequestId:modern.officialRequestId,status:'planned'}]);
 assert.equal(report.failed,1);assert.equal(report.staged,1);
 const [raw,alpha]=tasks(store);
 assert.deepEqual(tasks(store).map(t=>[t.task_type,t.worker_type]),
  [['npc.design.generate','image'],['npc.design.remove-background','postprocess']]);
 assert.equal(alpha.depends_on_task_id,raw.task_id);
});
test('an interrupted active acknowledgment is rechecked and cannot duplicate the task',async t=>{
 const f=fixture(t);let s=f.open();const r=newNpc();
 assert.equal((await pollOnce(s,service([r],()=>{throw Error('response lost');}))).pending,1);
 s.close();s=f.open();
 assert.equal((await pollOnce(s,service([]))).acknowledged,1);
 assert.equal(tasks(s).length,2);
 assert.equal(tasks(s)[1].depends_on_task_id,tasks(s)[0].task_id);
 assert.equal(s.stage(r),false);
 assert.throws(()=>s.stage({...r,registeredAt:0}),/WORKFLOW_REPLAY_CHANGED/);
});
test('current NPC formal request works over actual local MCP transport',async t=>{
 const store=fixture(t).open(),r=newNpc(),calls=[];
 const srv=createServer(async(req,res)=>{
  let b='';for await(const part of req)b+=part;const m=JSON.parse(b);
  assert.equal(req.url,'/mcp');const {name,arguments:arg}=m.params;calls.push(name);
  const data=name==='request_workflow_list'?page([r]):{...arg};
  res.writeHead(200,{'Content-Type':'application/json'}).end(JSON.stringify({jsonrpc:'2.0',id:m.id,result:{isError:false,structuredContent:data}}));
 });
 await new Promise(resolve=>srv.listen(0,'127.0.0.1',resolve));
 t.after(()=>new Promise(resolve=>srv.close(resolve)));
 const rs=createRSClient({transport:makeLoopbackTransport(srv.address().port)});
 assert.equal((await pollOnce(store,rs)).acknowledged,1);
 assert.deepEqual(calls,['request_workflow_list','request_update_status']);
});
function historicalFixture(s,r,{pixelPortraits=false,state='planned'}={}){
 const old=buildPlan(r,{pixelPortraits,historical:true});
 s.db.prepare('INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?,?)').run(r.officialRequestId,r.projectId,r.requestType,
  r.schemaVersion,old.payload,r.payloadSha256,r.registeredAt,state,2,null);
 for(const q of old.tasks)s.db.prepare('INSERT INTO workflow_tasks(task_id,official_request_id,task_key,task_type,worker_type,task_input,depends_on_task_id,updated_at) VALUES(?,?,?,?,?,?,?,?)')
  .run(q.id,r.officialRequestId,q.key,q.type,q.workerType,canonical(q.input),q.dependsOn,3);
}
test('replay of existing 48-task original-picture DAG does not add pixel tasks or change dependencies',async t=>{
 const f=fixture(t),s=f.open(),r=row('existing-active');
 historicalFixture(s,r);
 const before=tasks(s);
 assert.equal(before.length,48);
 assert.equal(before.some(q=>q.task_type==='npc.portrait-pixel'),false);
 assert.equal(before.find(q=>q.task_key==='portrait_s').depends_on_task_id,before.find(q=>q.task_key==='portrait_idle_reference').task_id);
 s.close();
 const resumed=f.open();
 assert.equal((await pollOnce(resumed,{async call(tool,args){return tool==='request_workflow_list'?page([r]):args;}})).staged,0);
 assert.deepEqual(tasks(resumed),before);
});

test('registered replay after restart preserves historical 46-task DAG, progress and terminal settlement',async t=>{
 const f=fixture(t),s=f.open(),r=row('historical');
 historicalFixture(s,r);
 const oldShape=s.db.prepare('SELECT task_id FROM workflow_tasks WHERE task_key=?');
 s.db.prepare("UPDATE workflow_tasks SET depends_on_task_id=? WHERE task_key='planning_representative'").run(oldShape.get('preset').task_id);
 for(const key of ['planning_portrait_art','planning_overview']){
  s.db.prepare('DELETE FROM workflow_tasks WHERE task_key=?').run(key);
 }
 s.db.prepare("UPDATE workflow_tasks SET status='completed',updated_at=123,result_ref='preserved-ref',retry_count=1 WHERE task_key='portrait_representative'").run();
 s.db.exec("UPDATE workflow_tasks SET status='completed'");
 const before=tasks(s);
 assert.equal(before.length,46);
 s.close();
 const resumed=f.open();
 const v=await pollOnce(resumed,{async call(tool,args){return tool==='request_workflow_list'?page([r]):args;}});
 assert.equal(v.staged,0);assert.equal(v.invalid,0);assert.equal(v.acknowledged,0);
 assert.deepEqual(tasks(resumed),before);
 resumed.db.exec("UPDATE workflow_tasks SET status='completed'");
 const calls=[];
 const rs={async call(tool,args){if(tool==='request_workflow_list')return page([r]);calls.push(args);return args;}};
 assert.equal(v.completed,1);
 assert.equal((await pollOnce(resumed,rs)).completed,0);
 assert.deepEqual(calls,[]);
 assert.equal(tasks(resumed).length,46);
});

function conceptRow(mode,override={}){
 const payload={schemaVersion:'ngs.concept-category-workflow.v1',projectId:'binari',operation:mode,
  categoryId:mode==='add'?'category.add.'+'d'.repeat(32):'character',groupId:mode==='add'?'group.sound':null,
  title:'표현 기획',outline:['add','replace'].includes(mode)?'전체 문서 구성':'',requirements:mode==='update'?'내용 수정':'',...override};
 return {officialRequestId:'request.official.'+sha('concept-'+mode),projectId:'binari',requestType:'concept.category.workflow',
  schemaVersion:payload.schemaVersion,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1795290000000};
}
test('concept planner creates only exact add/update/migrate/remove task graphs and preserves existing NPC replay',async t=>{
 const store=fixture(t).open(),npc=row('prior-npc');
 historicalFixture(store,npc);
 store.db.exec("UPDATE workflow_tasks SET status='completed'; UPDATE workflow_runs SET reason='RS_COMPLETED'");
 const old=tasks(store);
 const graph={add:[['category_generate','concept.category-generate','document',null]],
  update:[['markdown_revise','concept.category-generate','document',null],['markdown_publish','markdown.revise.publish','file','markdown_revise']],
  migrate:[['category_generate','concept.category-generate','document',null]],
  remove:[['category_delete','concept.category-delete','file',null]],copy:[['category_copy','concept.category-copy','file',null]]};
 const concept=Object.keys(graph).map(mode=>conceptRow(mode,mode==='copy'?{sourceRevision:3,sourceMarkdownSha256:'a'.repeat(64)}:{}));
 const result=await pollOnce(store,service([npc,...concept]));
 assert.equal(result.staged,5);assert.equal(result.acknowledged,5);
 for(const item of concept){
  const same=tasks(store).filter(x=>x.official_request_id===item.officialRequestId);
  assert.deepEqual(same.map(x=>[x.task_key,x.task_type,x.worker_type,same.find(d=>d.task_id===x.depends_on_task_id)?.task_key??null]),graph[item.payload.operation]);
  assert(same.every(x=>x.task_input===canonical({categoryId:item.payload.categoryId})&&x.status==='pending'));
  assert.equal(store.stage(item),false);
 }
 assert.deepEqual(tasks(store).filter(x=>x.official_request_id===npc.officialRequestId),old);
});

test('invalid concept scope increments invalid count without blocking ordinary NPC staging',async t=>{
 const store=fixture(t).open();
 const malformed=[conceptRow('add',{groupId:null}),conceptRow('migrate',{outline:'skip formal conversion'}),conceptRow('remove',{categoryId:'../all'})];
 const result=await pollOnce(store,service([...malformed,newNpc()]));
 assert.equal(result.invalid,3);assert.equal(result.staged,1);assert.equal(result.pollError,false);
 assert.equal(runs(store).length,1);
});

test('new planner refuses a destructive legacy admission; existing persisted workflow replays unchanged',async t=>{
 const s=fixture(t).open(),row=conceptRow('replace');
 const result=await pollOnce(s,service([row],()=>assert.fail('no status ACK for unstaged destructive replace')));
 assert.equal(result.staged,0);assert.equal(result.invalid,1);assert.equal(tasks(s).length,0);
 const plan=buildPlan(row);
 s.db.prepare("INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,'awaiting_rs',?,?)").run(row.officialRequestId,row.projectId,row.requestType,
  row.schemaVersion,plan.payload,row.payloadSha256,row.registeredAt,2,null);
 for(const q of plan.tasks)s.db.prepare('INSERT INTO workflow_tasks(task_id,official_request_id,task_key,task_type,worker_type,task_input,depends_on_task_id,updated_at) VALUES(?,?,?,?,?,?,?,?)').run(q.id,row.officialRequestId,q.key,q.type,q.workerType,canonical(q.input),q.dependsOn,3);
 const persisted=tasks(s);
 const replay=await pollOnce(s,service([row]));
 assert.equal(replay.staged,0);assert.equal(replay.invalid,0);assert.equal(replay.acknowledged,1);
 assert.deepEqual(tasks(s),persisted);
});

test('fresh add section list is immutable intake data and creates only one document task',t=>{
 const s=fixture(t).open(),r=conceptRow('add',{requiredSections:['범위','규칙']});
 assert.equal(s.stage(r),true);
 assert.equal(tasks(s).length,1);
 assert.equal(tasks(s)[0].task_type,'concept.category-generate');
 assert.deepEqual(JSON.parse(runs(s)[0].payload).requiredSections,['범위','규칙']);
 const changed={...r.payload,requiredSections:['규칙','범위']};
 assert.throws(()=>s.stage({...r,payload:changed,payloadSha256:sha(canonical(changed))}),/WORKFLOW_REPLAY_CHANGED/);
});

test('new document and image have 30 retries; other lanes remain capped at three',async t=>{
 const {open}=fixture(t),s=open();
 await pollOnce(s,service([newNpc(),conceptRow('add'),conceptRow('remove')]));
 const rows=tasks(s);
 for(const role of ['document','image','file']){
  const task=rows.find(x=>x.worker_type===role);
  assert.ok(task);
  const cap=['document','image'].includes(role)?30:3;
  assert.equal(task.retry_limit,cap);
  s.db.prepare('UPDATE workflow_tasks SET retry_count=? WHERE task_id=?').run(cap,task.task_id);
  assert.throws(()=>s.db.prepare('UPDATE workflow_tasks SET retry_count=? WHERE task_id=?').run(cap+1,task.task_id),/CHECK constraint/);
 }
});

test('3D map creation plans one deterministic publication task',t=>{
 const f=fixture(t);let s=f.open();
 const schemaVersion='ngs.map-generate';
 const payload={schemaVersion,projectId:'binari',graph:{title:'Map',mode:'3d',
  layers:[{bundleId:'background.layers.'+'a'.repeat(64),placementRevision:1,placementOfficialRequestId:'request.official.'+'b'.repeat(64)}]}};
 const row={officialRequestId:'request.official.'+'e'.repeat(64),projectId:'binari',
  requestType:'map.generate',schemaVersion,payload,payloadSha256:sha(canonical(payload)),registeredAt:1,status:'registered'};
 assert.equal(s.stage(row),true);s.acknowledge(row.officialRequestId);
 const id='workflow.task.'+sha(canonical([row.officialRequestId,'map_metadata']));
 assert.deepEqual(tasks(s).map(x=>[x.task_key,x.task_id,x.depends_on_task_id,x.worker_type]),[['map_metadata',id,null,'document']]);
 s.close();s=f.open();assert.equal(s.stage(row),false);
 const ref='binari/cinematics/maps/'+row.officialRequestId+'/1.json';
 s.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?").run(ref,id);
 assert.equal(s.terminalReady()[0].publication.resultRef,ref);
});
