"""PDS-owned Actor publication, tied to the exact planned document claim."""
import hashlib
from .actor_contract import PATH,CAP,WRITER,TASK,REQUEST,MAP,STATE,OFFICIAL,LIMIT,exact,match,text,request,state,result_ref
from .filex_read import digest
from .filex_writer_binding import writer as connect
from .workflow_cinematic import WorkflowCinematic,CinematicConflict,need,serve as serve_workflow
from .workflow_cinematic_sequence import exact_claim,strict_json
from .workflow_save_reservation import save_handoff

ROUTES=PATH,PATH+'/result'

def planned(db,oid):
    need(match(oid,OFFICIAL))
    r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
    need(r is not None and r['request_type'] in REQUEST and r['schema_version']==MAP[r['request_type']] and r['project_id']=='binari' and
         r['state']=='planned' and r['reason'] in (None,'RS_COMPLETED'))
    raw=r['payload'].encode();p=strict_json(raw)
    need(request(p,r['request_type']) and hashlib.sha256(raw).hexdigest()==r['payload_sha256'])
    rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(oid,)).fetchall()
    need(len(rows)==1);t=rows[0]
    need(t['task_id']=='workflow.task.'+digest([oid,TASK]) and t['task_key']==TASK and t['task_type']==r['request_type'] and
         t['worker_type']=='document' and all(t[col] is None for col in t.keys() if col.startswith('depends_on_task_id')) and
         t['task_input']==r['payload'])
    return r,t,p

class WorkflowActor(WorkflowCinematic):
    def __init__(self,planner,*,writer_factory=None):
        super().__init__(planner,writer_factory=writer_factory or (lambda:connect('cinematics')))

    def ready(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:
            caps=tx.capabilities()
            return caps.get('namespace')=='canonical-files/binari/cinematics/' and caps.get('workflowActorV1') is True

    def storage(self,op,body,*,missing=False):
        with self.writer_factory() as tx:
            try:return tx.call('POST',WRITER+('/'+op if op else ''),body,missing=missing)
            except ValueError as e:
                if str(e)=='KNOWLEDGE_SOURCE_CHANGED':raise CinematicConflict('ACTOR_REVISION_OR_PIN_CONFLICT') from None
                raise

    def operate(self,op,packet):
        if op=='result':
            need(exact(packet,('officialRequestId',)));oid=packet['officialRequestId']
            with self.planner.snapshot() as db:
                _,task,p=planned(db,oid)
                aid=p.get('actorId',oid)
                need(task['status']=='completed' and task['result_ref']==result_ref(aid))
            published=self.storage('result',{'actorId':aid,'officialRequestId':oid,'revision':p.get('expectedRevision',0)+1},missing=True)
            if published is None:raise FileNotFoundError('Actor publication not found')
            self.verify(p,oid,published)
        else:
            need(op=='publish' and exact(packet,('claim','content')) and exact(packet['content'],('characterNotes',)) and text(packet['content']['characterNotes'],4000))
            with exact_claim(self.planner,packet['claim'],planned) as (oid,p), save_handoff(self.planner,packet['claim'],require_reservation=True) as reserved:
                aid=p.get('actorId',oid)
                expect=None;intent=p.get('intent')
                if 'actorId' in p:
                    expect={'revision':p['expectedRevision'],'officialRequestId':p['expectedOfficialRequestId']}
                    need(packet['content']['characterNotes']==p['characterNotes'])
                    prior=self.storage('result',{'actorId':aid,**expect},missing=True)
                    if prior is None:raise CinematicConflict('ACTOR_REVISION_OR_PIN_CONFLICT')
                    need(state(prior) and prior['actorId']==aid and all(prior[k]==v for k,v in expect.items()))
                    intent=prior['intent']
                proposed={'schemaVersion':STATE,'projectId':'binari','actorId':aid,'officialRequestId':oid,
                          'revision':p.get('expectedRevision',0)+1,'settings':p['settings'],'intent':intent,
                          'characterNotes':packet['content']['characterNotes']}
                need(state(proposed))
                published=self.storage('',{'expected':expect,'state':proposed})
                self.verify(p,oid,published)
                need(published['intent']==intent)
                reserved.complete(result_ref(aid))
        return {'ok':True,'resultRef':result_ref(aid)}

    @staticmethod
    def verify(p,oid,v):
        need(state(v) and v['actorId']==p.get('actorId',oid) and v['officialRequestId']==oid and
             v['revision']==p.get('expectedRevision',0)+1 and v['settings']==p['settings'] and
             (v['characterNotes']==p['characterNotes'] if 'actorId' in p else v['intent']==p['intent']))

def serve(handler):
    return serve_workflow(handler,attribute='workflow_actor',path=PATH,capability=CAP,body_limits={PATH:LIMIT})
