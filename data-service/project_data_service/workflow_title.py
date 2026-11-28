"""PDS bridge for exact title publication from the document worker."""
import hashlib
from .filex_read import digest
from .filex_writer_binding import writer as connect
from .title_contract import LIMIT,OFFICIAL,SCHEMA,REQUEST,TASK,payload,result_ref,state,keys,match
from .workflow_cinematic import WorkflowCinematic,CinematicConflict,need,serve as serve_workflow
from .workflow_cinematic_sequence import exact_claim,strict_json
from .workflow_save_reservation import save_handoff

PATH='/v1/titles/ownership/workflow-title'
CAP='workflow.title.v1'
ROUTES=PATH,PATH+'/result'
WRITER='/v1/workflow/ui/titles'

def planned(db,oid):
    need(match(oid,OFFICIAL))
    r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
    need(r is not None and r['request_type']==REQUEST and r['schema_version']==SCHEMA and r['project_id']=='binari' and
         r['state']=='planned' and r['reason'] in (None,'RS_COMPLETED'))
    raw=r['payload'].encode();p=strict_json(raw)
    need(len(raw)<=LIMIT and payload(p) and hashlib.sha256(raw).hexdigest()==r['payload_sha256'])
    rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(oid,)).fetchall()
    need(len(rows)==1);t=rows[0]
    need(t['task_id']=='workflow.task.'+digest([oid,TASK]) and t['task_key']==TASK and t['task_type']==REQUEST and
         t['worker_type']=='document' and all(t[col] is None for col in t.keys() if col.startswith('depends_on_task_id')) and
         t['task_input']==r['payload'])
    return r,t,p

def storage(factory,op,data,*,missing=False):
    with factory() as tx:
        try:return tx.call('POST',WRITER+('/revision' if op=='read' else ''),data,missing=missing)
        except ValueError as e:
            if str(e)=='KNOWLEDGE_SOURCE_CHANGED':
                raise CinematicConflict('TITLE_REVISION_OR_PIN_CONFLICT') from None
            raise

class WorkflowTitle(WorkflowCinematic):
    def __init__(self,planner,*,writer_factory=None):
        super().__init__(planner,writer_factory=writer_factory or (lambda:connect('ui')))
    def ready(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:
            caps=tx.capabilities()
            return caps.get('namespace')=='canonical-files/binari/ui/' and caps.get('workflowTitleV1') is True
    def operate(self,op,packet):
        if op=='result':
            need(keys(packet,('officialRequestId',)));oid=packet['officialRequestId']
            with self.planner.snapshot() as db:
                _,task,p=planned(db,oid)
                need(task['status']=='completed' and task['result_ref']==result_ref(oid,1))
            v=storage(self.writer_factory,'read',{'id':oid,'revision':1})
        else:
            need(op=='publish' and keys(packet,('claim','content')))
            with exact_claim(self.planner,packet['claim'],planned) as (oid,p), save_handoff(self.planner,packet['claim'],require_reservation=True) as reservation:
                need(packet['content']==p['content'])
                v=storage(self.writer_factory,'publish',{'expected':None,'state':{'id':oid,'revision':1,'officialRequestId':oid,'content':p['content']}})
                need(state(v) and v['officialRequestId']==oid and v['content']==p['content'])
                reservation.complete(result_ref(oid,1))
        need(state(v) and v=={'id':oid,'revision':1,'officialRequestId':oid,'content':p['content']})
        return {'ok':True,'resultRef':result_ref(oid,1)}

def serve(handler):
    return serve_workflow(handler,attribute='workflow_title',path=PATH,capability=CAP,body_limits={PATH:LIMIT})
