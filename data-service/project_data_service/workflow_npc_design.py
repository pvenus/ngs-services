"""Single image-generation task for NPC original, variation and portrait creation."""
import re
from contextlib import contextmanager
from hashlib import sha256
from .filex_read import canonical,digest
from .workflow_cinematic import WorkflowCinematic,keys,match,need,OFFICIAL,HASH
from .workflow_cinematic_sequence import exact_claim,strict_json
from .workflow_save_reservation import inspect_save
from .workflow_framework import Route,Artifact
from .workflow_named_portrait import valid_text
from .domain_contracts.legacy_http import NPC_TEXT_FIELDS
from .domain_contracts.profile_model import TRAIT_GROUPS,blank_profile

TYPE='npc.design.generate'
SCHEMA='ngs.npc-design-generate'
TASK='npc_design_generate'
BASE='/v1/npcs/ownership/workflow-design'
ROUTES=(BASE,BASE+'/read',BASE+'/reconcile',BASE+'/result')
RPC='/v1/workflow/npc-design'
CAP='workflow.npc-design-write'
MAX=8*1024*1024
BODY=2*4*((MAX+2)//3)+128*1024
OWNER=r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}'
IMAGE=r'(?:cutout|variant)-[a-f0-9]{64}'
PORTRAIT=r'named-portrait/[a-z0-9][a-z0-9_-]{0,47}|portrait/(?:representative|idle|combat)/portrait'
NEW_TITLE={'original':'', 'variant':'변형 이미지','portrait':'포트레이트'}

def design_input(p):
    core=('kind','intent')
    need(type(p)is dict and p.get('kind') in ('original','variant','portrait'))
    fields=core if p['kind']=='original' else (*core,'npcId','source')
    need(keys(p,('schemaVersion','projectId',*fields)) and p['schemaVersion']==SCHEMA and p['projectId']=='binari' and
         valid_text(p['intent'],2000) and len(p['intent'].encode())<=6000)
    if p['kind']!='original':
        s=p['source']
        need(match(p['npcId'],OWNER) and keys(s,('id','sha256')) and match(s['id'],IMAGE if p['kind']=='variant' else IMAGE+'|'+PORTRAIT) and match(s['sha256'],HASH))
    return {k:p[k] for k in fields}

def owner(oid):return 'npc.design-'+oid.rsplit('.',1)[1]
def result_ref(b):
    oid=b['officialRequestId']
    return 'binari/npcs/'+b['npcId']+('/assets/portraits/design-'+oid.rsplit('.',1)[1][:40]+'/image.png'
                                     if b['kind']=='portrait' else '/design/metadata.json')

def binding(oid,task_id,inp):
    nid=inp.get('npcId',owner(oid));first=inp['intent'].splitlines()[0].strip()
    m=re.fullmatch(r'(?:이름|표시 이름|제목|name|title)\s*[:：]\s*(.*)',first,re.I)
    candidate=m[1].strip()[:100].rstrip() if m else None
    title=candidate if valid_text(candidate,100,True) else NEW_TITLE[inp['kind']] or nid
    return {'kind':inp['kind'],'npcId':nid,'source':inp.get('source'),'name':title,'officialRequestId':oid,'taskId':task_id}

def profile(b):
    row=dict.fromkeys(NPC_TEXT_FIELDS,'')
    return {**row,'id':b['npcId'],'slug':b['npcId'].split('.',1)[1],'name':b['name'],'kind':'npc','status':'proposal',
            'chapters':[],'sourceRefs':[],'portraits':[],'activePortraitId':None,'planningCategoryOrder':[],
            'traits':{k:dict.fromkeys(fields) for k,fields in TRAIT_GROUPS.items()},'numericProfile':blank_profile(),
            'creationBasis':{'requestId':b['taskId'],'profileState':'uninitialized'}}

class WorkflowNPCDesign(WorkflowCinematic):
    def __init__(self,planner,npcs):
        super().__init__(planner,writer_factory=npcs.store.factory)

    def ready(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:return tx.capabilities().get('workflowNPCDesign') is True

    def graph(self,db,oid):
        r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
        need(r is not None and r['request_type']==TYPE and r['schema_version']==SCHEMA and r['project_id']=='binari'
             and r['state']=='planned' and r['reason'] in (None,'RS_COMPLETED'))
        raw=r['payload'].encode();p=strict_json(raw);inp=design_input(p)
        need(canonical(p)==raw and sha256(raw).hexdigest()==r['payload_sha256'])
        tasks=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(oid,)).fetchall()
        need(len(tasks)==1);t=tasks[0]
        need(t['task_key']==TASK and t['task_type']==TYPE and t['worker_type']=='image' and
             t['task_id']=='workflow.task.'+digest([oid,TASK]) and t['depends_on_task_id'] is None and
             strict_json(t['task_input'].encode())==inp)
        return r,t,inp

    def operate(self,op,p):
        if op=='result':
            need(keys(p,('officialRequestId',)) and match(p['officialRequestId'],OFFICIAL))
            oid=p['officialRequestId']
            with self.planner.snapshot() as db:
                _,t,inp=self.graph(db,oid)
                need(t['status']=='completed')
            b=binding(oid,t['task_id'],inp);expected={'ok':True,'resultRef':result_ref(b)}
            with self.writer_factory() as tx:out=tx.call('POST',RPC+'/result',{'binding':b},missing=True)
            if out is None:raise FileNotFoundError('NPC_DESIGN_RESULT_MISSING')
            need(out==expected and t['result_ref']==expected['resultRef'])
            return expected
        need(op in ('read','reconcile') and keys(p,('claim',)))
        claim=p['claim']
        with exact_claim(self.planner,claim,self.graph) as (oid,inp):
            b=binding(oid,claim['taskId'],inp)
            if op=='read':
                with self.writer_factory() as tx:out=tx.call('POST',RPC+'/read',{'binding':b},missing=True)
                if out is None:raise FileNotFoundError('NPC_DESIGN_REFERENCE_MISSING')
                need(keys(out,('source',)) and (out['source'] is None if b['source'] is None else
                    keys(out['source'],('id','sha256','base64')) and all(out['source'][k]==b['source'][k] for k in ('id','sha256'))))
                return {'kind':b['kind'],'intent':inp['intent'],'npcId':b['npcId'],**out}
            expect=result_ref(b)
            packet={'binding':b,'claimStamp':claim['claimStamp']}
            # Recovery and live publishing share the reservation lock. Do
            # not acquire a new save marker when merely checking a receipt.
            with inspect_save(claim['taskId']):
                with self.writer_factory() as tx:out=tx.call('POST',RPC+'/reconcile',packet)
            if out=={'state':'absent_fenced'}:return out
            need(out=={'state':'published','resultRef':expect})
            return out

    @contextmanager
    def publish_claim(self,p):
        need(keys(p,('claim','artifact')))
        claim=p['claim']
        with exact_claim(self.planner,claim,self.graph) as (oid,inp):
            yield claim,binding(oid,claim['taskId'],inp)

    def prepare_publish(self,p,b):
        need(keys(p['artifact'],('image','cutout') if b['kind']=='original' else ('image',)))
        packet={'binding':b,'claimStamp':p['claim']['claimStamp'],'artifact':p['artifact']}
        if b['kind']=='original':packet['profile']=profile(b)
        return packet

    def persist_publish(self,p):
        with self.writer_factory() as tx:return tx.call('POST',RPC+'/publish',p)

    def verify_publish(self,p,out):
        expect={'ok':True,'resultRef':result_ref(p['binding'])}
        need(out==expect)
        return expect

_SERVICE='workflow_npc_design'
_ERRORS='NPC_DESIGN'
WORKFLOW_ROUTES=(
    ((BASE+'/readiness',),Route(_SERVICE,'GET',_ERRORS,ready_response=lambda ready:{'enabled':bool(ready),'schemaVersion':CAP})),
    ((BASE,),Route(_SERVICE,'POST',_ERRORS,limit=BODY,artifact=Artifact(
        RPC+'/publish',WorkflowNPCDesign.publish_claim,WorkflowNPCDesign.prepare_publish,
        WorkflowNPCDesign.persist_publish,WorkflowNPCDesign.verify_publish))),
    *(((BASE+'/'+op,),Route(_SERVICE,'POST',_ERRORS,limit=4096,action=lambda obj,p,mode=op:obj.operate(mode,p)))
      for op in ('read','result','reconcile')),
)
