import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {buildPlan,PlannerStore,pollOnce} from './planner.mjs';
import {canonical,sha} from './envelope.mjs';

const load=name=>JSON.parse(readFileSync(new URL('../contracts/motion-preset-convert-2d.'+name+'.fixture.json',import.meta.url),'utf8'));
const fixture=load('split'),historical=load('v1');
const directions=['n','ne','e','se','s','sw','w','nw'];
const invalidId='request.official.'+'0'.repeat(64);
const rows=store=>store.db.prepare('SELECT * FROM workflow_tasks ORDER BY rowid').all();
const stages=store=>Object.fromEntries(rows(store).map(t=>[t.task_key,t]));
const setup=t=>{const s=new PlannerStore(':memory:');t.after(()=>s.close());return s;};
const setCompleted=s=>s.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_key=?");
const ref=(type,direction,letter)=>'motion.2d.'+type+'.'+(direction?direction+'.':'')+letter.repeat(64);

test('formal motion split matches immutable golden rows and unchanged request envelope',()=>{
 const {row,tasks:golden}=fixture,{payload,tasks}=buildPlan(row,{historical:true});
 assert.deepEqual(row,historical.row);
 assert.deepEqual(tasks,golden);assert.equal(payload,canonical(row.payload));
 const [image,...rest]=tasks,final=rest.pop();
 const frame=rest.slice(0,8),encode=rest.slice(8);
 assert.deepEqual([image.key,image.type,image.workerType,image.dependsOn],
  ['motion_2d_image','motion-preset.convert-2d.image','image',null]);
 assert.deepEqual([final.key,final.type,final.workerType,final.dependsOn],
  ['motion_2d_finalize','motion-preset.convert-2d.finalize','postprocess',null]);
 assert.deepEqual(frame.map(x=>x.input.direction),directions);
 assert.deepEqual(encode.map(x=>x.input.direction),directions);
 for(const [i,d] of directions.entries()){
  assert.deepEqual([frame[i].key,frame[i].type,frame[i].workerType,frame[i].dependsOn],
   ['motion_2d_frames_'+d,'motion-preset.convert-2d.frames','animation',image.id]);
  assert.deepEqual([encode[i].key,encode[i].type,encode[i].workerType,encode[i].dependsOn],
   ['motion_2d_encode_'+d,'motion-preset.convert-2d.encode','postprocess',frame[i].id]);
 }
 assert.deepEqual(final.input.dependsOnTaskIds,encode.map(t=>t.id));
 assert.equal(new Set(tasks.map(t=>t.id)).size,18);
});

test('retired conversion cannot be planned or staged from a known legacy registration',t=>{
 const s=setup(t),{row}=fixture;
 assert.throws(()=>buildPlan(row),/WORKFLOW_ROW_INVALID/);
 assert.throws(()=>s.stage(row),/WORKFLOW_ROW_INVALID/);
 assert.deepEqual(rows(s),[]);
});

test('persisted historical v1 graph is not rewritten on replay and exact receipts still project completion',t=>{
 const s=setup(t),{row,tasks}=historical;
 s.db.prepare("INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,'planned',?,NULL)")
  .run(row.officialRequestId,row.projectId,row.requestType,row.schemaVersion,canonical(row.payload),row.payloadSha256,row.registeredAt,1);
 const insert=s.db.prepare(`INSERT INTO workflow_tasks
  (task_id,official_request_id,task_key,task_type,worker_type,task_input,depends_on_task_id,updated_at)
  VALUES(?,?,?,?,?,?,?,1)`);
 for(const task of tasks)insert.run(task.id,row.officialRequestId,task.key,task.type,task.workerType,
  canonical(task.input),task.dependsOn);
 s.db.prepare("UPDATE workflow_tasks SET status='running',updated_at=99 WHERE task_key='motion_2d_n'").run();
 const before=rows(s);
 assert.throws(()=>s.stage(row),/WORKFLOW_ROW_INVALID/);
 assert.deepEqual(rows(s),before);
 assert.deepEqual(s.terminalReady(),[]);
 const complete=setCompleted(s);
 complete.run(ref('image',null,'1'),'motion_2d_image');
 for(const d of directions)complete.run(ref('clip',d,'2'),'motion_2d_'+d);
 complete.run(ref('published',null,'4'),'motion_2d_finalize');
 assert.deepEqual(s.terminalReady(),[{official_request_id:row.officialRequestId}]);
 assert.equal(rows(s).length,10);
});

test('request and planner envelope validators remain byte-identical',()=>{
 const name='motion-preset-convert-2d-envelope.mjs';
 assert.deepEqual(readFileSync(new URL(name,import.meta.url)),readFileSync(new URL('../request-service/'+name,import.meta.url)));
});
