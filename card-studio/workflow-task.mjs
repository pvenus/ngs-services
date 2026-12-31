// Shared Planner ledger worker claim; RS alone owns official request state.
import {DatabaseSync} from 'node:sqlite';
import {createHash} from 'node:crypto';
import {lstatSync,realpathSync} from 'node:fs';
const canonical=v=>Array.isArray(v)?'['+v.map(canonical).join(',')+']':v&&typeof v==='object'?'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}':JSON.stringify(v);
const sha=x=>createHash('sha256').update(x).digest('hex');
const exact=(r,input)=>r.task_id==='workflow.task.'+sha(canonical([r.official_request_id,r.task_key]))&&r.task_key==='card_authoring_'+input.ordinal&&Number.isInteger(input.ordinal)&&input.ordinal>=1&&input.ordinal<=input.total&&input.total===((r.worker_type==='document')?1:JSON.parse(r.payload).count)&&r.task_input===canonical({ordinal:input.ordinal,total:input.total})&&r.payload===canonical(JSON.parse(r.payload))&&r.payload_sha256===sha(r.payload)&&r.depends_on_task_id===null&&r.project_id==='card-company';
export function openCardWorkflow(dbPath){
 const st=lstatSync(dbPath);if(!st.isFile()||st.uid!==process.getuid()||(st.mode&0o077)||realpathSync(dbPath)!==dbPath)throw Error('CARD_WORKFLOW_DB_UNTRUSTED');
 const db=new DatabaseSync(dbPath);db.exec('PRAGMA busy_timeout=5000');
 const tx=f=>{db.exec('BEGIN IMMEDIATE');try{const out=f();db.exec('COMMIT');return out;}catch(e){db.exec('ROLLBACK');throw e;}};
 // Local NGS is the single owner of these isolated task types. A process
 // restart interrupts its previous claims; no unrelated workflow is touched.
 db.prepare("UPDATE workflow_tasks SET status='failed',updated_at=?,save_started_at=NULL WHERE task_type='card.authoring' AND status='running' AND EXISTS(SELECT 1 FROM workflow_runs r WHERE r.official_request_id=workflow_tasks.official_request_id AND r.project_id='card-company' AND r.state='planned')").run(Date.now());
 return {
  close:()=>db.close(),
  claim(types){
   if(!types.length)return null;
   return tx(()=>{
    const r=db.prepare(`SELECT t.*,r.project_id,r.request_type,r.schema_version,r.payload,r.payload_sha256,r.registered_at FROM workflow_tasks t JOIN workflow_runs r USING(official_request_id)
      WHERE r.project_id='card-company' AND r.state='planned' AND r.reason IS NULL AND t.task_type='card.authoring' AND t.worker_type IN (${types.map(()=>'?').join(',')})
      AND t.result_ref IS NULL AND (t.status='pending' OR (t.status='failed' AND t.retry_count<t.retry_limit AND t.updated_at<=?))
      ORDER BY r.registered_at,t.task_key LIMIT 1`).get(...types,Date.now()-60000);
    if(!r)return null;
    if(!exact(r,JSON.parse(r.task_input)))throw Error('CARD_WORKFLOW_TASK_BINDING_CHANGED');
    const stamp=Math.max(Date.now(),r.updated_at+1);
    const out=db.prepare("UPDATE workflow_tasks SET status='running',updated_at=?,retry_count=retry_count+CASE WHEN status='failed' THEN 1 ELSE 0 END WHERE task_id=? AND official_request_id=? AND updated_at=? AND status=?").run(stamp,r.task_id,r.official_request_id,r.updated_at,r.status);
    if(out.changes!==1)throw Error('CARD_WORKFLOW_CLAIM_CHANGED');
    return {...r,stamp};
   });
  },
  finish(r,resultRef){
   const out=db.prepare("UPDATE workflow_tasks SET status='completed',updated_at=?,result_ref=?,save_started_at=NULL WHERE task_id=? AND official_request_id=? AND updated_at=? AND status='running' AND task_type='card.authoring' AND result_ref IS NULL AND EXISTS(SELECT 1 FROM workflow_runs w WHERE w.official_request_id=workflow_tasks.official_request_id AND w.project_id='card-company' AND w.state='planned' AND w.reason IS NULL)").run(Math.max(Date.now(),r.stamp+1),resultRef,r.task_id,r.official_request_id,r.stamp);
   if(out.changes!==1)throw Error('CARD_WORKFLOW_CLAIM_CHANGED');
  },
  fail(r,error){
   const terminal=/REFERENCE_CHANGED|TARGET_CHANGED|HASH_MISMATCH|CONTRACT_CHANGED|DOCUMENT_BUSY|INPUT_INVALID|INVALID/.test(String(error?.message));
   const out=db.prepare("UPDATE workflow_tasks SET status='failed',updated_at=?,save_started_at=NULL,retry_count=CASE WHEN ? THEN retry_limit ELSE retry_count END WHERE task_id=? AND official_request_id=? AND updated_at=? AND status='running' AND task_type='card.authoring'").run(Math.max(Date.now(),r.stamp+1),Number(terminal),r.task_id,r.official_request_id,r.stamp);
   if(out.changes!==1)throw Error('CARD_WORKFLOW_CLAIM_CHANGED');
  }
 };
}
