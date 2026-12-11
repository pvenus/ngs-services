import test from 'node:test';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {join} from 'node:path';
import {mkdtempSync,realpathSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {PlannerStore} from './planner.mjs';
import {createWorkflowTasksSql,migrateWorkflowAudioTask} from './audio-task-schema.mjs';
import {canonical,sha} from './envelope.mjs';

const runs=`CREATE TABLE workflow_runs(
 official_request_id TEXT PRIMARY KEY NOT NULL, project_id TEXT NOT NULL,
 request_type TEXT NOT NULL, schema_version TEXT NOT NULL, payload TEXT NOT NULL,
 payload_sha256 TEXT NOT NULL, registered_at INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('awaiting_rs','planned','failed','not_claimable')),
 updated_at INTEGER NOT NULL, reason TEXT
) STRICT;`;
const old=createWorkflowTasksSql.replace(",'audio'",'');
const fixture=(t,mod=x=>x)=>{
 const dir=realpathSync(mkdtempSync(join(tmpdir(),'workflow-audio-migration-')));
 t.after(()=>rmSync(dir,{recursive:true,force:true}));
 const path=join(dir,'old.sqlite'),db=new DatabaseSync(path);
 db.exec(`PRAGMA foreign_keys=ON; ${runs}${mod(old)};`);
 db.exec(`INSERT INTO workflow_runs VALUES('base','binari','npc.workflow','old','{}','old-hash',1,'planned',2,NULL);
 INSERT INTO workflow_tasks(rowid,task_id,official_request_id,task_key,task_type,worker_type,task_input,result_ref,
   updated_at,depends_on_task_id,status,retry_count) VALUES
   (9,'a','base','delete','npc.delete-folder','file','{}','old-receipt',7,NULL,'completed',2),
   (26,'b','base','preset','npc.preset','document','{}',NULL,17,'a','running',0),
   (41,'c','base','animation','npc.animation-native-png','animation','{}',NULL,12,'b','failed',3);`);
 return {db,path};
};
const rows=db=>db.prepare('SELECT rowid,* FROM workflow_tasks ORDER BY rowid').all();
const runRows=db=>db.prepare('SELECT rowid,* FROM workflow_runs ORDER BY rowid').all();

test('legacy audio worker CHECK upgrade preserves exact historical rows, statuses, retry and self FK across restart',t=>{
 const {db,path}=fixture(t),before=rows(db),parents=runRows(db);
 db.close();
 const upgraded=new PlannerStore(path);
 assert.deepEqual(rows(upgraded.db).map(({portrait_read_owner_pid,retry_limit,depends_on_task_id_2,depends_on_task_id_3,depends_on_task_id_4,depends_on_task_id_5,map_part_json,save_started_at,...r})=>r),before.map(r=>({...r})));
 assert.ok(rows(upgraded.db).every(r=>r.portrait_read_owner_pid===null&&r.map_part_json===null&&r.save_started_at===null));assert.deepEqual(runRows(upgraded.db),parents);
 assert.deepEqual(upgraded.db.prepare('PRAGMA foreign_key_check').all(),[]);
 assert.throws(()=>upgraded.db.exec("UPDATE workflow_tasks SET depends_on_task_id='missing' WHERE task_id='b'"),/FOREIGN KEY/);
 assert.throws(()=>upgraded.db.exec("UPDATE workflow_tasks SET worker_type='unknown' WHERE task_id='b'"),/CHECK/);
 assert.equal(migrateWorkflowAudioTask(upgraded.db),false);
 const payload={schemaVersion:'ngs.audio-generate.v1',projectId:'binari',kind:'bgm',title:'fixture',
  conceptId:'sound',brief:'fixture brief',text:'',durationSeconds:20};
 assert(upgraded.stage({officialRequestId:'request.official.'+sha('audio'),projectId:'binari',requestType:'audio.generate',
  schemaVersion:payload.schemaVersion,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1}));
 assert.equal(rows(upgraded.db).at(-1).worker_type,'audio');upgraded.close();
 const resumed=new PlannerStore(path);
 t.after(()=>resumed.close());
 assert.deepEqual(rows(resumed.db).slice(0,3).map(({portrait_read_owner_pid,retry_limit,depends_on_task_id_2,depends_on_task_id_3,depends_on_task_id_4,depends_on_task_id_5,map_part_json,save_started_at,...r})=>r),before.map(r=>({...r})));
 assert.ok(rows(resumed.db).every(r=>r.portrait_read_owner_pid===null&&r.map_part_json===null&&r.save_started_at===null));
 assert.equal(rows(resumed.db).at(-1).worker_type,'audio');
});

test('unknown worker check or unexpected attached schema fails transaction without copying rows',t=>{
 for(const mod of [s=>s.replace("'postprocess'","'postprocess','runtime-unknown'"),s=>s]){
  const {db}=fixture(t,mod);t.after(()=>db.close());
  if(mod(old)===old)db.exec('CREATE INDEX unrelated_index ON workflow_tasks(status)');
  const before=rows(db),schema=db.prepare('SELECT * FROM sqlite_schema').all();
  assert.throws(()=>migrateWorkflowAudioTask(db),/WORKFLOW_AUDIO_TASK_SCHEMA_UNKNOWN/);
  assert.deepEqual(rows(db),before);assert.deepEqual(db.prepare('SELECT * FROM sqlite_schema').all(),schema);
 }
});

test('Planner restarts with exact worker Blocked diagnostics and retains reason and unrelated task fields',t=>{
 const {db,path}=fixture(t);db.close();
 let s=new PlannerStore(path);
 s.db.exec("ALTER TABLE workflow_tasks ADD COLUMN blocked_at INTEGER; UPDATE workflow_tasks SET blocked_at=12 WHERE task_id='c';");
 s.close();
 s=new PlannerStore(path);
 assert.equal(rows(s.db).at(-1).blocked_at,12);
 s.db.exec("ALTER TABLE workflow_tasks ADD COLUMN blocked_detail TEXT; UPDATE workflow_tasks SET blocked_detail='12:source_conflict' WHERE task_id='c';");
 const before=rows(s.db),beforeRuns=runRows(s.db);s.close();
 s=new PlannerStore(path);
 assert.deepEqual(rows(s.db),before);
 assert.deepEqual(runRows(s.db),beforeRuns);
 assert.deepEqual(s.db.prepare('PRAGMA foreign_key_check').all(),[]);
 s.db.exec("ALTER TABLE workflow_tasks ADD COLUMN blocked_image_prompt TEXT; UPDATE workflow_tasks SET blocked_image_prompt='Edit the supplied reference' WHERE task_id='c';");
 const withPrompt=rows(s.db);s.close();
 s=new PlannerStore(path);
 assert.deepEqual(rows(s.db),withPrompt);
 assert.deepEqual(runRows(s.db),beforeRuns);
 assert.deepEqual(s.db.prepare('PRAGMA foreign_key_check').all(),[]);
 s.db.exec('ALTER TABLE workflow_tasks ADD COLUMN unknown_diagnostic TEXT');
 s.close();
 assert.throws(()=>new PlannerStore(path),/WORKFLOW_AUDIO_TASK_SCHEMA_UNKNOWN/);
});

test('retire pre-design voice requests without moving existing active or completed work',async t=>{
 const {buildPlan,pollOnce}=await import('./planner.mjs');
 const {ttsRef,ttsVoiceType,ttsTask}=await import('./audio-tts-envelope.mjs');
 const dir=realpathSync(mkdtempSync(join(tmpdir(),'workflow-retired-voice-')));
 t.after(()=>rmSync(dir,{recursive:true,force:true}));
 const planner=new PlannerStore(join(dir,'planner.sqlite'));
 t.after(()=>planner.close());
 const schemaVersion='ngs.audio-tts-voice.v1',projectId='binari',requestType=ttsVoiceType;
 const legacy={projectId,schemaVersion,label:'명선',referenceText:'그래, 왔구나.',voiceDirection:'쇤 목소리'};
 const valid={...legacy,model:'voxcpm2'};
 const make=(digit,payload)=>({officialRequestId:'request.official.'+digit.repeat(64),projectId,requestType,schemaVersion,
  payload,payloadSha256:sha(canonical(payload)),registeredAt:1,status:'registered'});
 const row=make('a',legacy);
 assert.throws(()=>planner.stage(row),/WORKFLOW_TTS_VOICE_MODEL_AND_SAMPLE_REQUIRED/);
 for(const [ch,state] of [['b','queued'],['c','running'],['d','completed']]){
  const r=make(ch,valid);
  planner.stage(r);planner.acknowledge(r.officialRequestId);
  planner.db.prepare('UPDATE workflow_runs SET payload=?,payload_sha256=? WHERE official_request_id=?')
   .run(canonical(legacy),sha(canonical(legacy)),r.officialRequestId);
  planner.db.prepare('UPDATE workflow_tasks SET task_input=? WHERE official_request_id=?').run(canonical({language:'ko'}),r.officialRequestId);
  if(state!=='queued')planner.db.prepare('UPDATE workflow_tasks SET status=?,result_ref=? WHERE official_request_id=?')
   .run(state,state==='completed'?ttsRef(r.officialRequestId):null,r.officialRequestId);
 }
 const clean=make('e',valid);planner.stage(clean);planner.acknowledge(clean.officialRequestId);
 assert.deepEqual(buildPlan(clean).tasks.map(t=>t.input),[{language:'ko',model:'voxcpm2'}]);
 assert.doesNotThrow(()=>planner.stage(make('c',legacy)));
 assert.deepEqual(planner.terminalFailures().map(x=>x.official_request_id),[make('b',legacy).officialRequestId]);
 assert.deepEqual(planner.terminalReady(),[{official_request_id:make('d',legacy).officialRequestId}]);
 const seen=[];
 const result=await pollOnce(planner,{call:async(tool,args)=>{
  if(tool==='request_workflow_list')return {requests:[row,make('c',legacy)],nextCursor:null};
  seen.push([args.officialRequestId,args.status]);return args;
 }});
 assert.equal(result.failed,2);
 assert.deepEqual(seen,[[row.officialRequestId,'failed'],[make('d',legacy).officialRequestId,'completed'],[make('b',legacy).officialRequestId,'failed']]);
 assert.deepEqual({...planner.db.prepare("SELECT state,reason FROM workflow_runs WHERE official_request_id=?").get(make('b',legacy).officialRequestId)},
  {state:'failed',reason:'WORKFLOW_TTS_VOICE_MODEL_AND_SAMPLE_REQUIRED'});
 assert.equal(planner.db.prepare("SELECT state FROM workflow_runs WHERE official_request_id=?").get(make('c',legacy).officialRequestId).state,'planned');
 assert.throws(()=>buildPlan(row),/WORKFLOW_TTS_VOICE_MODEL_AND_SAMPLE_REQUIRED/);
 assert.equal(buildPlan(row,{historical:true}).tasks[0].key,ttsTask[ttsVoiceType]);
});
