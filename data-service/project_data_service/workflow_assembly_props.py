"""Assembly-prop planning binding on the shared PDS publication framework."""
from contextlib import contextmanager
import base64
from hashlib import sha256
import logging

from .assembly_prop_png import inspect_assembly_prop_png, MAX_BYTES
from .filex_writer_binding import writer as connect
from .workflow_background_layers import oid, hs, exact, match, wire, digest
from .workflow_cinematic_sequence import exact_claim
from .workflow_framework import Artifact, Route, require_workflow_entry, strict_json
from .workflow_save_reservation import fail_abandoned_artifact

LOG=logging.getLogger(__name__)
PATH='/v1/assembly-props/ownership/workflow'
WRITER='/v1/workflow/assembly-props'
SERVICE='workflow_assembly_props'
CAP='workflow.prop-assembly-write.v1'
CREATE='prop.assembly.generate'
REVISE='prop.assembly.revise'
IMAGE='prop.assembly.image'
SCHEMAS={CREATE:'ngs.prop-assembly-generate.v1',REVISE:'ngs.prop-assembly-revise.v1'}
MASTER='category.add.4505e48c36767b11429c5d98bb118d45'
MASTER_TITLE='조립 프랍 디자인 설계'
SLOTS=('original','sprite-sheet')
SLOT=('bundleId','parentId','index','id')
MAX_BODY=4*((MAX_BYTES+2)//3)+16*1024


def need(v):
    if not v: raise ValueError('ASSEMBLY_PROP_BINDING_INVALID')


def valid_id(v):return match(v,r'prop\.assembly\.[0-9a-f]{64}')
def result_ref(p):return f'binari/cinematics/assembly-props/{p["bundleId"]}/versions/{p["parentId"]}/{p["index"]:02d}-{p["id"]}.json'
def bundle_id(parent,official_id):return parent.get('targetId','prop.assembly.'+digest([CREATE,official_id]))


def validate_payload(p):
    need(type(p)is dict)
    keys=('schemaVersion','projectId','name','propKind','requirements','reference')
    mod=p.get('schemaVersion')==SCHEMAS[REVISE]
    need(exact(p,(*keys,'targetId','expectedRevision') if mod else keys) and
        p['schemaVersion'] in SCHEMAS.values() and p['projectId']=='binari' and p['propKind'] in ('roof','pillar','wall','house'))
    for f,width,limit in (('name',105,320),('requirements',1400,3200)):
        s=p[f]
        need(type(s)is str and s==s.strip() and 0<len(s)<=width and len(s.encode())<=limit and
            all(ord(c)>31 and not 127<=ord(c)<=159 or f=='requirements' and c in '\t\n\r' for c in s))
    if mod:need(valid_id(p['targetId']) and type(p['expectedRevision'])is int and 1<=p['expectedRevision']<2**53-1)
    ref=p['reference']
    need(exact(ref,('itemId','revision','artifactKind','sha256')) and
         match(ref['itemId'],r'background\.layers\.[0-9a-f]{64}') and hs(ref['sha256']) and
         match(ref['artifactKind'],'[a-z][a-z0-9-]{0,35}') and type(ref['revision'])is int and 1<=ref['revision']<2**53)
    return p


def graph(db,official_id):
    need(oid(official_id))
    run=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(official_id,)).fetchone()
    if run is None:raise FileNotFoundError('ASSEMBLY_PROP_REQUEST_NOT_FOUND')
    need(run['state']=='planned' and run['reason'] in (None,'RS_COMPLETED') and
         run['project_id']=='binari' and run['request_type'] in SCHEMAS and run['schema_version']==SCHEMAS[run['request_type']])
    raw=run['payload'].encode();p=validate_payload(strict_json(raw))
    need(wire(p)==raw and sha256(raw).hexdigest()==run['payload_sha256'] and p['schemaVersion']==run['schema_version'])
    exact_rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 3',(official_id,)).fetchall()
    need(len(exact_rows)==2)
    rows={r['task_id']:r for r in exact_rows};tasks=[]
    for i,role in enumerate(SLOTS):
        tid='workflow.task.'+digest([official_id,IMAGE,i,role])
        row=rows.get(tid);inp={'index':i,'id':role,'role':role}
        need(row is not None and row['task_key']==f'prop_assembly_render_{i}' and row['task_type']==IMAGE and row['worker_type']=='image' and
             row['task_input']==wire(inp).decode() and row['depends_on_task_id']==(tasks[0][0]['task_id'] if i else None) and
             all(row[k] is None for k in row.keys() if k.startswith('depends_on_task_id_')))
        tasks.append((row,{**inp,'parentId':official_id,'bundleId':bundle_id(p,official_id),
            **{k:p[k] for k in ('name','propKind','requirements')}}))
    return run,p,tasks


def design(snapshot):
    sections=snapshot.get('document',{}).get('sections',[])
    matches=[s for s in sections if s.get('id')==MASTER and s.get('title')==MASTER_TITLE]
    if not matches:raise FileNotFoundError('ASSEMBLY_PROP_MASTER_NOT_PUBLISHED')
    need(len(matches)==1)
    values=[f['value'] for f in matches[0].get('fields',[]) if f.get('id')=='content']
    need(len(values)==1 and type(values[0])is str and 0<len(values[0].encode())<=24000)
    md=values[0]
    need(md.startswith('# '+MASTER_TITLE+'\n'))
    return {'categoryId':MASTER,'markdown':md,'sha256':sha256(md.encode()).hexdigest()}


class WorkflowAssemblyProps:
    def __init__(self,planner,concept_reader,*,writer_factory=None,activation=lambda:False):
        self.planner=planner
        self.concept_reader=concept_reader
        self.writer_factory=writer_factory or (lambda:connect('cinematics'))
        self.activation=activation

    def ready(self):
        if not self.activation():return False
        with self.planner.snapshot():pass
        with self.writer_factory() as writer:
            caps=writer.capabilities()
            if caps.get('namespace')!='canonical-files/binari/cinematics/' or caps.get('workflowAssemblyPropV1') is not True:return False
        try:return bool(design(self.concept_reader()))
        except FileNotFoundError:return False

    def store(self,op,p,*,missing=False):
        with self.writer_factory() as writer:
            return writer.call('POST',WRITER+'/'+op,p,missing=missing)

    def pin(self,parent):
        got=self.store('pinned',{'officialRequestId':parent},missing=True)
        if got is None:
            try:got=self.store('pin',{'officialRequestId':parent,'design':design(self.concept_reader())})
            except OSError:got=self.store('pinned',{'officialRequestId':parent})
        need(exact(got,('categoryId','sha256','markdown')) and got['categoryId']==MASTER and
             sha256(got['markdown'].encode()).hexdigest()==got['sha256'])
        return got

    def proof(self,p):
        saved=self.store('result',{k:p[k] for k in SLOT},missing=True)
        if saved is None:raise FileNotFoundError('ASSEMBLY_PROP_RESULT_MISSING')
        m=saved.get('receipt')
        need(exact(m,('schemaVersion','status','parentId','bundleId','index','path','sha256','originalSha256','masterSha256','width','height','alpha')) and
             m['schemaVersion']=='ngs.prop-assembly-published.v1' and m['status']=='published' and m['alpha']=='transparency' and
             all(m[k]==p[k] for k in ('parentId','bundleId','index','masterSha256','originalSha256')) and
             m['path']==result_ref(p) and hs(m['sha256']) and m['sha256']!=p['originalSha256'])
        return m

    @contextmanager
    def bound(self,packet):
        require_workflow_entry(SERVICE)
        claim=packet['claim']
        def identify(db,official_id):
            run,parent,tasks=graph(db,official_id)
            selected=[(t,inp) for t,inp in tasks if t['task_id']==claim['taskId']]
            need(len(selected)==1)
            t,p=selected[0]
            return run,t,(parent,p,tasks[0],run['registered_at'])
        with exact_claim(self.planner,claim,identify) as (_,bound):
            parent,p,(first,orig),reg=bound
            pinned=self.pin(p['parentId'])
            orig={**orig,'masterSha256':pinned['sha256'],'originalSha256':None}
            original=None
            if p['index']:
                need(first['status']=='completed' and first['result_ref']==result_ref(orig))
                original=self.proof(orig)['sha256']
            meta={k:parent[k] for k in ('name','propKind','requirements','reference')}
            meta.update(expectedRevision=parent.get('expectedRevision',0),publishedAt=max(1,reg))
            yield claim,({**p,'masterSha256':pinned['sha256'],'originalSha256':original},orig,meta,pinned)

    def operate(self,op,packet):
        require_workflow_entry(SERVICE)
        if op=='validate':
            need(exact(packet,('payload',)))
            p=validate_payload(packet['payload'])
            need(self.store('reference-check',p['reference']).get('ok') is True)
            if 'targetId' in p:
                item=self.store('head',{'bundleId':p['targetId']})
                need(item['status']=='published' and item['revision']==p['expectedRevision'] and item['propKind']==p['propKind'])
            return {'ok':True}
        if op=='set':
            need(exact(packet,('officialRequestId',)))
            official=packet['officialRequestId']
            with self.planner.snapshot() as db:
                run,parent,tasks=graph(db,official)
            pinned=self.pin(official);original=None;proofs=[]
            for task,stage in tasks:
                p={**stage,'masterSha256':pinned['sha256'],'originalSha256':original}
                need(task['status']=='completed' and task['result_ref']==result_ref(p))
                proof=self.proof(p);proofs.append(proof)
                if stage['index']==0:original=proof['sha256']
            meta={k:parent[k] for k in ('name','propKind','requirements','reference')}
            meta.update(expectedRevision=parent.get('expectedRevision',0),publishedAt=max(1,run['registered_at']))
            b=bundle_id(parent,official);v=meta['expectedRevision']+1
            row=self.store('set',{'bundleId':b,'parentId':official,'metadata':meta})
            need(row['status']=='published' and row['id']==b and row['officialRequestId']==official and row['revision']==v and
                 [a['sha256'] for a in row['assets']]==[p['sha256'] for p in proofs])
            return {'ok':True,'bundleId':b,'revision':v,'count':2,'originalSha256':original}
        need(op in ('read','reconcile','recover') and exact(packet,('claim',)))
        with self.bound(packet) as (claim,(p,orig,meta,pin)):
            if op=='read':
                if p['index']:
                    raw=self.store('source',{k:orig[k] for k in SLOT})
                    need(raw['receipt']['sha256']==p['originalSha256'])
                    ref={'sha256':p['originalSha256'],'assetId':p['originalSha256']+'.png','base64':raw['base64']}
                else:
                    ref=self.store('reference',meta['reference'])
                need(hs(ref['sha256']) and sha256(base64.b64decode(ref['base64'],validate=True)).hexdigest()==ref['sha256'])
                return {'input':p,'design':pin,'reference':ref}
            if op=='reconcile':return self.proof(p)
            def receipt():
                try:return self.proof(p)
                except FileNotFoundError as exc:
                    if str(exc)!='ASSEMBLY_PROP_RESULT_MISSING':raise
                    return None
            return fail_abandoned_artifact(self.planner,claim,receipt)

    def claim(self,packet):
        need(exact(packet,('claim','artifact')))
        return self.bound(packet)

    def validate(self,packet,binding):
        p,_,meta,_=binding
        encoded=packet['artifact'];need(exact(encoded,('sha256','base64')) and hs(encoded['sha256']) and
            type(encoded['base64'])is str and 0<len(encoded['base64'])<=4*((MAX_BYTES+2)//3))
        image=base64.b64decode(encoded['base64'],validate=True)
        need(sha256(image).hexdigest()==encoded['sha256'] and encoded['sha256']!=p['originalSha256'])
        inspect_assembly_prop_png(image,p['id'])
        slot={k:p[k] for k in (*SLOT,'role','masterSha256','originalSha256')}
        return p,encoded,{'slot':{**slot,'metadata':meta},'base64':encoded['base64']}

    def persist(self,prepared):return self.store('publish',prepared[2])
    def verify(self,prepared,saved):
        p,encoded,_=prepared
        proof=self.proof(p)
        need(saved['receipt']==proof and proof['sha256']==encoded['sha256'])
        return proof


def _op(op):
    return lambda service, packet:service.operate(op,packet)

WORKFLOW_ROUTES=(
    ((PATH+'/readiness',),Route(SERVICE,'GET','ASSEMBLY_PROP',ready_response=lambda ready:
        {'capability':CAP,'createEnabled':ready,'updateEnabled':ready})),
    ((PATH+'/publish',),Route(SERVICE,'POST','ASSEMBLY_PROP',limit=MAX_BODY,
        artifact=Artifact(WRITER+'/publish',WorkflowAssemblyProps.claim,WorkflowAssemblyProps.validate,
                          WorkflowAssemblyProps.persist,WorkflowAssemblyProps.verify))),
    *(((PATH+'/'+op,),Route(SERVICE,'POST','ASSEMBLY_PROP',limit=16384,action=_op(op)))
      for op in ('validate','read','reconcile','recover','set')),
)
