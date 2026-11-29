"""Claim-bound additional NPC reference portrait; PDS owns terminal save."""
import hashlib
import re
from .filex_read import canonical,digest
from .workflow_cinematic import MAX_BODY,WorkflowCinematic,keys,match,need,serve as serve_internal
from .workflow_cinematic_sequence import exact_claim,strict_json
from .workflow_save_reservation import save_handoff

BASE='/v1/npcs/ownership/workflow-portrait-add'
RPC='/v1/workflow/npc-portrait-add'
ROUTES=(BASE,BASE+'/read')
TYPE='npc.portrait.add'
SCHEMA='ngs.npc-portrait-add.v1'
TASK='npc_portrait_add'
PLAN='planning_add'
def category(oid):return 'category.add.'+digest([oid,'named-portrait-plan'])[:32]
FIELDS=('npcId','key','name','requirements')
CAP='workflowNamedPortraitV1'
def valid_text(v,n,single=False):
    return type(v)is str and 1<=len(v)<=n and v==v.strip() and not re.search(
        r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]' if not single else
        r'[\x00-\x1f\x7f-\x9f\ud800-\udfff\u2028\u2029]',v)

class WorkflowNamedPortrait(WorkflowCinematic):
    def __init__(self,planner,source):
        super().__init__(planner,writer_factory=source.store.factory)

    def ready(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:return tx.capabilities().get(CAP)is True

    def graph(self,db,oid):
        r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
        need(r is not None and r['request_type']==TYPE and r['schema_version']==SCHEMA and r['project_id']=='binari'
             and r['state']=='planned' and r['reason'] is None)
        raw=r['payload'].encode();p=strict_json(raw)
        need(keys(p,('schemaVersion','projectId',*FIELDS)) and p['schemaVersion']==SCHEMA and p['projectId']=='binari'
             and hashlib.sha256(raw).hexdigest()==r['payload_sha256'] and canonical(p)==raw
             and match(p['npcId'],r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}')
             and match(p['key'],r'[a-z0-9][a-z0-9_-]{0,47}') and not match(p['key'],r'con|prn|aux|nul|com[1-9]|lpt[1-9]')
             and valid_text(p['name'],100,True) and valid_text(p['requirements'],3500))
        inp={k:p[k] for k in FIELDS}
        tasks=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(oid,)).fetchall()
        need(len(tasks)==2)
        doc=next((q for q in tasks if q['task_key']==PLAN),None)
        t=next((q for q in tasks if q['task_key']==TASK),None)
        docid='workflow.task.'+digest([oid,PLAN])
        need(doc is not None and t is not None and doc['task_id']==docid and doc['task_type']=='npc.planning.add'
             and doc['worker_type']=='document' and doc['depends_on_task_id'] is None and doc['status']=='completed'
             and strict_json(doc['task_input'].encode())=={'npcId':p['npcId'],'categoryId':category(oid)})
        need(t['task_id']=='workflow.task.'+digest([oid,TASK]) and t['task_key']==TASK and t['task_type']==TYPE
             and t['worker_type']=='image' and t['depends_on_task_id']==docid and strict_json(t['task_input'].encode())==inp)
        return r,t,inp

    def operate(self,op,p):
        need(op in ('read','publish') and keys(p,('claim','artifact') if op=='publish' else ('claim',)))
        with exact_claim(self.planner,p['claim'],self.graph) as (oid,inp):
            binding={**{k:inp[k] for k in ('npcId','key','name')},'officialRequestId':oid,'categoryId':category(oid)}
            if op=='read':
                with self.writer_factory() as tx: return {**inp,**tx.call('POST',RPC+'/read',{'binding':binding})}
            need(keys(p['artifact'],('basis','base64','sha256')))
            result={'ok':True,'resultRef':f"binari/npcs/{inp['npcId']}/assets/portraits/{inp['key']}/image.png"}
            with save_handoff(self.planner,p['claim'],require_reservation=True) as reservation:
                with self.writer_factory() as tx:need(tx.call('POST',RPC,{'binding':binding,'artifact':p['artifact']})==result)
                reservation.complete(result['resultRef'])
            return result

def serve(handler):
    return serve_internal(handler,attribute='workflow_named_portrait',path=BASE,
                          capability='workflow.npc-portrait-add.v1',body_limits={BASE:MAX_BODY})
