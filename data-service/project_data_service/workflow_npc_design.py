"""Durable image rendering and independent alpha postprocess for NPC original, variation and portrait creation."""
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

TYPE='npc.design.generate'
SCHEMA='ngs.npc-design-generate'
TASK='npc_design_generate'
ALPHA_TASK='npc_design_remove_background'
ALPHA_TYPE='npc.design.remove-background'
ALPHA_CAP='workflow.npc-design-remove-background'
BASE='/v1/npcs/ownership/workflow-design'
RPC='/v1/workflow/npc-design'
CAP='workflow.npc-design-write'
PROP_PIN=('propId','revision','sha256','imageSha256')
MAX=8*1024*1024
BODY=4*((MAX+2)//3)+128*1024
OWNER=r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}'
IMAGE=r'(?:cutout|variant)-[a-f0-9]{64}'
PORTRAIT=r'named-portrait/[a-z0-9][a-z0-9_-]{0,47}|portrait/(?:representative|idle|combat)/portrait'
DIRECT_KINDS=('portrait','representative')
NEW_TITLE={'original':'', 'variant':'변형 이미지','portrait':'포트레이트','representative':'대표 포트레이트 지정'}

def design_input(p):
    core=('kind','intent')
    need(type(p)is dict and p.get('kind') in ('original','variant','portrait','representative'))
    fields=core if p['kind']=='original' else (*core,'npcId','source')
    if p['kind']=='portrait' and 'name' in p:
        fields+=('name',)
        need(valid_text(p['name'],100,True) and p['name'].strip('﻿')==p['name'])
    if p['kind']=='variant' and 'propReference' in p:
        fields+=('propReference',)
        ref=p['propReference']
        need(keys(ref,PROP_PIN) and match(ref['propId'],r'[a-z0-9]+(?:[-._][a-z0-9]+)*') and
             2<=len(ref['propId'])<=80 and type(ref['revision']) is int and 1<=ref['revision']<=2**53-2 and
             all(match(ref[k],HASH) for k in ('sha256','imageSha256')))
    need(keys(p,('schemaVersion','projectId',*fields)) and p['schemaVersion']==SCHEMA and p['projectId']=='binari' and
         valid_text(p['intent'],2000) and len(p['intent'].encode())<=6000)
    if p['kind']!='original':
        s=p['source']
        need(match(p['npcId'],OWNER) and keys(s,('id','sha256')) and match(s['id'],r'named-portrait/design-[a-f0-9]{40}' if p['kind']=='representative' else IMAGE if p['kind']=='variant' else IMAGE+'|'+PORTRAIT) and match(s['sha256'],HASH))
    return {k:p[k] for k in fields}

def owner(oid):return 'npc.design-'+oid.rsplit('.',1)[1]
def result_ref(b):
    oid=b['officialRequestId']
    return 'binari/npcs/'+b['npcId']+('/assets/portraits/design-'+oid.rsplit('.',1)[1][:40]+'/image.png'
                                     if b['kind']=='portrait' else '/assets/portraits/representative/portrait.png' if b['kind']=='representative' else '/design/metadata.json')

def binding(oid,task_id,inp):
    nid=inp.get('npcId',owner(oid));first=inp['intent'].splitlines()[0].strip()
    m=re.fullmatch(r'(?:이름|표시 이름|제목|name|title)\s*[:：]\s*(.*)',first,re.I)
    candidate=m[1].strip()[:100].rstrip() if m else None
    title=inp.get('name') or (candidate if valid_text(candidate,100,True) else NEW_TITLE[inp['kind']] or nid)
    return {'kind':inp['kind'],'npcId':nid,'source':inp.get('source'),'name':title,'officialRequestId':oid,'taskId':task_id,
            **({'propReference':inp['propReference']} if 'propReference' in inp else {})}

def profile(b):
    row=dict.fromkeys(NPC_TEXT_FIELDS,'')
    return {**row,'id':b['npcId'],'slug':b['npcId'].split('.',1)[1],'name':b['name'],'kind':'npc','status':'proposal',
            'chapters':[],'sourceRefs':[],'portraits':[],'activePortraitId':None,'planningCategoryOrder':[],
            'creationBasis':{'requestId':b['taskId'],'profileState':'uninitialized'}}

class WorkflowNPCDesign(WorkflowCinematic):
    def __init__(self,planner,npcs):
        super().__init__(planner,writer_factory=npcs.store.factory)

    def ready(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:return tx.capabilities().get('workflowNPCDesignStaged') is True


    def graph(self,db,oid,stage='raw'):
        r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
        need(r is not None and r['request_type']==TYPE and r['schema_version']==SCHEMA and r['project_id']=='binari'
             and r['state']=='planned' and r['reason'] in (None,'RS_COMPLETED'))
        raw=r['payload'].encode();p=strict_json(raw);inp=design_input(p)
        need(canonical(p)==raw and sha256(raw).hexdigest()==r['payload_sha256'])
        tasks=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 3',(oid,)).fetchall()
        by={t['task_key']:t for t in tasks}
        single=len(tasks)==1 and set(by)=={TASK}
        staged=len(tasks)==2 and set(by)=={TASK,ALPHA_TASK}
        direct=inp['kind'] in DIRECT_KINDS
        need((single or staged) if stage=='result' else (single and stage=='raw') if direct else staged)
        img=by[TASK];alpha=by.get(ALPHA_TASK)
        need(img['task_type']==TYPE and img['worker_type']=='image' and img['task_id']==task_id(oid,TASK) and
             img['depends_on_task_id'] is None and strict_json(img['task_input'].encode())==inp)
        if staged:
            need(alpha['task_type']==ALPHA_TYPE and alpha['worker_type']=='postprocess' and alpha['task_id']==task_id(oid,ALPHA_TASK)
                 and alpha['depends_on_task_id']==img['task_id'] and strict_json(alpha['task_input'].encode())==inp)
            if stage!='raw':
                need(img['status']=='completed' and img['result_ref']==raw_ref(oid))
        return r,img if stage=='raw' or single else alpha,inp

    @contextmanager
    def scoped(self,claim,stage):
        with exact_claim(self.planner,claim,lambda db,oid:self.graph(db,oid,stage)) as (oid,inp):
            # Durable raw and final storage use the original deterministic
            # render identity. Only Planner claims are specific to each stage.
            yield binding(oid,task_id(oid,TASK),inp),inp

    def operate(self,op,p):
        if op=='result':
            need(keys(p,('officialRequestId',)) and match(p['officialRequestId'],OFFICIAL))
            oid=p['officialRequestId']
            with self.planner.snapshot() as db:
                _,t,inp=self.graph(db,oid,'result')
                need(t['status']=='completed')
            b=binding(oid,task_id(oid,TASK),inp);expected={'ok':True,'resultRef':result_ref(b)}
            with self.writer_factory() as tx:out=tx.call('POST',RPC+'/result',{'binding':b},missing=True)
            if out is None:raise FileNotFoundError('NPC_DESIGN_RESULT_MISSING')
            need(out==expected and t['result_ref']==expected['resultRef'])
            return expected
        need(keys(p,('claim',)))
        claim=p['claim'];stage='alpha' if op.startswith('alpha/') else 'raw'
        with self.scoped(claim,stage) as (b,inp):
            packet={'binding':b}
            if op=='read':
                with self.writer_factory() as tx:out=tx.call('POST',RPC+'/read',packet,missing=True)
                if out is None:raise FileNotFoundError('NPC_DESIGN_REFERENCE_MISSING')
                ref=b.get('propReference')
                need(keys(out,('source','propReference') if ref is not None else ('source',)) and (out['source'] is None if b['source'] is None else
                    keys(out['source'],('id','sha256','base64')) and all(out['source'][k]==b['source'][k] for k in ('id','sha256'))))
                if ref is not None:
                    image=out['propReference']
                    need(keys(image,(*PROP_PIN,'base64')) and all(image[k]==ref[k] for k in PROP_PIN) and
                         type(image['base64']) is str and 0<len(image['base64'])<=4*((MAX+2)//3))
                return {'kind':b['kind'],'intent':inp['intent'],'npcId':b['npcId'],**out,
                        **({'name':inp['name']} if 'name' in inp else {})}
            direct=stage=='raw' and b['kind'] in DIRECT_KINDS
            expect=raw_ref(b['officialRequestId']) if stage=='raw' and not direct else result_ref(b)
            if op.endswith('/reconcile'):packet['claimStamp']=claim['claimStamp']
            with inspect_save(claim['taskId']):
                with self.writer_factory() as tx:out=tx.call('POST',RPC+'/'+op,packet,missing=True)
            if out is None:raise FileNotFoundError('NPC_DESIGN_STAGE_MISSING')
            if op=='alpha/read':
                need(keys(out,('sha256','base64')) and match(out['sha256'],HASH) and
                     type(out['base64'])is str and 0<len(out['base64'])<=4*((MAX+2)//3))
            else:
                absence='absent' if op=='raw/result' else 'absent_fenced'
                need(out=={'state':absence} or out=={'state':'published','resultRef':expect})
            return out

    @contextmanager
    def publish_claim(self,p,stage):
        need(keys(p,('claim','artifact')))
        with self.scoped(p['claim'],stage) as (b,_):
            yield p['claim'],b

    def prepare_publish(self,p,b,stage):
        need(keys(p['artifact'],('image',)))
        packet={'binding':b,'claimStamp':p['claim']['claimStamp'],'artifact':p['artifact']}
        if stage=='alpha' and b['kind']=='original':packet['profile']=profile(b)
        return packet

    def persist_publish(self,p,stage):
        with self.writer_factory() as tx:return tx.call('POST',RPC+'/'+stage+'/publish',p)

    def verify_publish(self,p,out,stage):
        b=p['binding']
        expect={'ok':True,'resultRef':raw_ref(b['officialRequestId']) if stage=='raw' and b['kind'] not in DIRECT_KINDS else result_ref(b)}
        need(out==expect)
        return expect

def task_id(oid,key):return 'workflow.task.'+digest([oid,key])
def raw_ref(oid):return 'ngs-private:npc-design/'+oid+'/raw'

_SERVICE='workflow_npc_design'
_ERRORS='NPC_DESIGN'
def publish_route(stage):
    return Route(_SERVICE,'POST',_ERRORS,limit=BODY,artifact=Artifact(
        RPC+'/'+stage+'/publish',
        lambda obj,p:obj.publish_claim(p,stage),
        lambda obj,p,b:obj.prepare_publish(p,b,stage),
        lambda obj,p:obj.persist_publish(p,stage),
        lambda obj,p,out:obj.verify_publish(p,out,stage)))

WORKFLOW_ROUTES=(
    ((BASE+'/readiness',),Route(_SERVICE,'GET',_ERRORS,ready_response=lambda ready:{'enabled':bool(ready),'schemaVersion':CAP})),
    ((BASE+'/alpha/readiness',),Route(_SERVICE,'GET',_ERRORS,ready_response=lambda ready:{'enabled':bool(ready),'schemaVersion':ALPHA_CAP})),
    *(((BASE+'/'+stage,),publish_route(stage)) for stage in ('raw','alpha')),
    *(((BASE+'/'+op,),Route(_SERVICE,'POST',_ERRORS,limit=4096,action=lambda obj,p,mode=op:obj.operate(mode,p)))
      for op in ('read','result','raw/result','raw/reconcile','alpha/read','alpha/reconcile')),
)
