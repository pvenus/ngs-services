"""Official layered background orchestration, bound to exact Planner ledger rows."""
import base64
from contextlib import contextmanager
from hashlib import sha256
import json
import re

from .background_layer_png import inspect_background_layer_png,MAX_BYTES,PROP_ATLAS_MAX_BYTES,valid_layer_geometry
from .filex_writer_binding import writer as connect
from .workflow_framework import Artifact, Route, require_workflow_entry, strict_json
from .workflow_cinematic_sequence import exact_claim
from .workflow_save_reservation import fail_abandoned_artifact

PATH = '/v1/background-layers/ownership/workflow'
CAP = 'workflow.background-layer-write.v1'
WRITER = '/v1/workflow/background-layers'
OPS = ('readiness','pin','validate-child','read','publish','result','reconcile','recover','set','archive')
SKIP_ROLES={'whole-props':'no_props','middle-props':'no_architecture','near-props':'no_architecture',
            'middle-background':'no_nature','near-background':'no_nature'}
ROUTES = tuple(PATH+'/'+op for op in OPS)
CREATE,UPDATE,IMAGE = ('background.layer.workflow','background.layer.update','background.layer.image')
SCHEMA = {CREATE:'ngs.background-layer-workflow.v1',UPDATE:'ngs.background-layer-update.v1',IMAGE:'ngs.background-layer-image.v1'}
MASTER='category.add.f32e8c81a6de299eb8dca2007545cdfc'
VISION_MASTER='category.add.2cf78db06e4c4db6b3dfab058936fd7d'
MASTER_TITLES={MASTER:'배경(레이어) 디자인 설계',VISION_MASTER:'영안 배경 레이어 디자인 설계'}
VISION_GROUPS=('vision-six','vision-seven')
ROLES=('original','far','middle','near','occluder')
TASK='background_layer_render'
ATLAS_TASK='background.prop-sheet.upscale'
ATLAS_KEY='background_prop_sheet_upscale'
ATLAS_STAGE='atlasStage'
MAX_BODY=4*((MAX_BYTES+2)//3)+16*1024
FRESH_SLOTS=(('far','far'),('middle','middle'),('near','near'),('sky','far'),
             ('distant-scenery','middle'),('near-backdrop','middle'),('middle-path','middle'),
             ('middle-props','middle'),('near-path','near'),('near-props','near'))
FRESH_PROPS_FIRST=(*FRESH_SLOTS[:6],FRESH_SLOTS[7],FRESH_SLOTS[6],*FRESH_SLOTS[8:])
FRESH_DRAW=(*FRESH_SLOTS[:6],('middle-background','middle'),*FRESH_SLOTS[6:])
FRESH_WITH_BACKDROP=(*FRESH_PROPS_FIRST[:6],('middle-background','middle'),*FRESH_PROPS_FIRST[6:])
FRESH_SEQUENCE=(FRESH_SLOTS,FRESH_PROPS_FIRST,FRESH_WITH_BACKDROP)
DRAW_DEPTHS=(('far','far'),('middle','middle'),('near','near'))
STAGED_DEPTHS=(DRAW_DEPTHS[0],DRAW_DEPTHS[2],DRAW_DEPTHS[1])
GROUND_PROP_SLOTS=(('far','far'),('whole-ground','middle'),('whole-props','near'))
def is_ground_prop(p):
    return not any(k in p for k in ('depthGroup','reference')) and tuple((r['id'],r['role']) for r in p['layers'])==GROUND_PROP_SLOTS

def is_staged(p):
    return not any(k in p for k in ('depthGroup','reference')) and tuple((r['id'],r['role']) for r in p['layers'])==STAGED_DEPTHS
def fresh_source(layer_id):
    if layer_id in ('far','middle','near'):return 0
    if layer_id in ('sky','distant-scenery','near-backdrop'):return 1
    return 2 if layer_id.startswith('middle-') else 3
NATIVE_FAR_INDICES=(4,5,6)
def is_fresh(p):
    return not any(k in p for k in ('depthGroup','reference')) and tuple((r['id'],r['role']) for r in p['layers']) in FRESH_SEQUENCE

SPLIT_GROUPS=('detail-prop-sheet','regenerate-three','split-six','detail-three','detail-middle-three','split-seven','split-seven-far',*VISION_GROUPS)
def replacement_indices(p):
    section=p.get('replaceSection')
    if section is None:return ()
    need(p.get('depthGroup')=='detail-prop-sheet' and section in ('far','props') and
         bid(p.get('targetId')) and p['targetId']!=p.get('reference',{}).get('bundleId') and
         type(p.get('expectedRevision')) is int and p['expectedRevision']>=1)
    return (1,2) if section=='far' else (3,)

def split_source_index(group,index):
    if group=='detail-prop-sheet':return (0,1,1,3)[index]
    if group=='detail-eight':return (0,1,1,2,2,2,3,3,3)[index]
    if group in (*VISION_GROUPS,'regenerate-three'):return index
    if group=='detail-middle-three':return (0,1,1,2,2,2,3,3)[index]
    if group=='split-seven-far':return (0,1,1,1,2,2,3,3)[index]
    return (index+1)//2 if group in ('split-six','detail-three') else (0,1,1,2,2,2,3,3)[index]

SLOT_KEYS=('bundleId','parentId','index','id')
INPUT_KEYS=(*SLOT_KEYS,'schemaVersion','projectId','masterConceptId','masterSha256','role','title','direction','originalSha256','previousSha256')


def need(v):
    if not v:raise ValueError('BACKGROUND_LAYER_BINDING_INVALID')


def match(v,pattern):
    return type(v)is str and re.fullmatch(pattern,v)is not None


def oid(v):return match(v,r'request\.official\.[a-f0-9]{64}')
def hs(v):return match(v,'[a-f0-9]{64}')
def bid(v):return match(v,r'background\.layers\.[a-f0-9]{64}')
def exact(v,keys):return type(v)is dict and set(v)==set(keys)
def wire(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
def digest(v):return sha256(wire(v)).hexdigest()
def child_key(parent,index):return 'background.layer.'+digest([CREATE,parent,index])
def child_id(parent,index):return 'request.official.'+digest(['request.official.v1','local','binari',child_key(parent,index)])
def bundle_id(parent):return 'background.layers.'+digest([CREATE,parent])
def checkpoint_suffix(p):return '-rendered' if p.get(ATLAS_STAGE)=='render' else ''
def staged_slot(p):return {k:p[k] for k in (*SLOT_KEYS,ATLAS_STAGE) if k in p}
def matches_result_ref(path,p):
    current=result_ref(p)
    return path in (current,current.replace('binari/background-layers/','binari/cinematics/background-layer-sets/',1))

def result_ref(p):return f'binari/background-layers/{p["bundleId"]}/versions/{p["parentId"]}/{p["index"]:02d}-{p["id"]}{checkpoint_suffix(p)}.json'


def planned(db,request_id,types):
    need(oid(request_id))
    r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(request_id,)).fetchone()
    if r is None:raise FileNotFoundError('BACKGROUND_LAYER_NOT_PLANNED')
    need(r['state']=='planned' and r['reason'] in (None,'RS_COMPLETED') and r['project_id']=='binari' and
         r['request_type'] in types and r['schema_version']==SCHEMA[r['request_type']])
    raw=r['payload'].encode()
    p=strict_json(raw)
    need(p['schemaVersion']==r['schema_version'] and p['projectId']=='binari' and
         sha256(raw).hexdigest()==r['payload_sha256'] and wire(p)==raw)
    return r,p


def checked_image(db,request_id):
    r,p=planned(db,request_id,(IMAGE,))
    need(exact(p,INPUT_KEYS) and oid(p['parentId']) and type(p['index'])is int and 0<=p['index']<=7 and
         child_id(p['parentId'],p['index'])==request_id and p['masterConceptId']==MASTER and hs(p['masterSha256']))
    rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(request_id,)).fetchall()
    need(len(rows)==1)
    t=rows[0]
    need(t['task_id']=='workflow.task.'+digest([request_id,TASK]) and t['task_key']==TASK and t['task_type']==IMAGE and
         t['worker_type']=='image' and t['task_input']==r['payload'] and
         all(t[k] is None for k in t.keys() if k.startswith('depends_on_task_id')))
    return r,t,p


def single_graph(db,request_id,*,include_atlas_render=False):
    run,parent=planned(db,request_id,(CREATE,UPDATE))
    rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 13',(request_id,)).fetchall()
    desired=[{'id':'original','role':'original','direction':parent['scene']},*parent['layers']]
    group=parent.get('depthGroup')
    replacement=replacement_indices(parent)
    variation=group=='regenerate-three' and not any(r['task_key']==TASK+'_0' for r in rows)
    independent=group=='detail-middle-three' and len(rows)==len(desired)+1
    if independent:
        child=next((r for r in rows if r['task_key']==TASK+'_6'),None)
        need(child is not None)
        art=strict_json(child['task_input'].encode())
        need(exact(art,('index','id','role','direction')) and art['index']==6 and art['id']=='near-background' and art['role']=='near' and
             type(art['direction']) is str and 0<len(art['direction'])<=650)
        desired.insert(6,{k:art[k] for k in ('id','role','direction')})
    jobs=(('far','far',2),('middle','middle',4),('near','near',6)) if group=='detail-three' else (
          ('far','far',2),('middle-path','middle',3),('middle-background','middle',4),('middle-props','middle',5),('near','near',7)
          ) if group=='detail-middle-three' and not independent else ()
    atlas=[r for r in rows if r['task_type']==ATLAS_TASK]
    has_atlas=bool(atlas)
    if has_atlas:need(len(atlas)==1 and group=='detail-prop-sheet' and replacement!=(1,2))
    need(len(rows)==(len(replacement) if replacement else len(jobs) if jobs else len(desired)-int(variation))+int(has_atlas))
    by_id={r['task_id']:r for r in rows}
    graph=[]
    for i,layer in enumerate(desired):
        if replacement and i not in replacement or variation and i==0:continue
        job=next(j for j,(_,_,last) in enumerate(jobs) if i<=last) if jobs else i
        if jobs:
            depth,role,_=jobs[job]
            make_id=lambda depth:'workflow.task.'+digest([request_id,'background.layer.detail-depth',depth])
            tid=make_id(depth)
            input_={'index':job,'id':depth,'role':role,'batch':True}
            predecessor=make_id(jobs[job-1][0]) if job else None
        else:
            tid='workflow.task.'+digest([request_id,'background.layer.render-image',i,layer['id']])
            input_={'index':i,'id':layer['id'],'role':layer['role'],**({'direction':layer['direction']} if independent and i==6 else {})}
            predecessor=graph[0 if independent or group=='detail-prop-sheet' or is_ground_prop(parent) else -1][0]['task_id'] if i and not replacement and not variation else None
        t=by_id.get(tid)
        need(t is not None and t['task_key']==TASK+'_'+str(job) and t['task_type']==IMAGE and t['worker_type']=='image' and
             t['task_input']==wire(input_).decode() and
             t['depends_on_task_id']==predecessor and
             all(t[k] is None for k in t.keys() if k.startswith('depends_on_task_id_')))
        original_task=t
        is_atlas=has_atlas and i==3
        if is_atlas:
            tid_up='workflow.task.'+digest([request_id,ATLAS_TASK,3,'prop-sheet'])
            t=by_id.get(tid_up)
            need(t is atlas[0] and t['task_key']==ATLAS_KEY and t['worker_type']=='upscale' and
                 t['task_input']==wire(input_).decode() and t['depends_on_task_id']==tid and
                 all(t[k] is None for k in t.keys() if k.startswith('depends_on_task_id_')))
        graph.append((t,{**layer,**({ATLAS_STAGE:'upscale'} if is_atlas else {}),'index':i,'schemaVersion':SCHEMA[IMAGE],'parentId':request_id,
                      'bundleId':parent.get('targetId',bundle_id(request_id)), 'projectId':'binari',
                      'masterConceptId':VISION_MASTER if parent.get('depthGroup') in VISION_GROUPS else MASTER,'title':parent['title'],
                      **({'aspectRatio':parent['aspectRatio']} if i and 'aspectRatio' in parent else {})}))
        if is_atlas and include_atlas_render:graph.append((original_task,{**graph[-1][1],ATLAS_STAGE:'render'}))
    return run,graph


def get_design(snapshot, master=MASTER):
    title=MASTER_TITLES[master]
    archived=snapshot.get('document',{}).get('hierarchy',{}).get('archivedCategoryIds',[])
    rows=snapshot.get('document',{}).get('sections',[])
    matches=[s for s in rows if s.get('id')==master and s.get('title')==title and master not in archived]
    need(len(matches)==1)
    fields=[f for f in matches[0].get('fields',[]) if f.get('id')=='content']
    need(len(fields)==1)
    md=fields[0]['value']
    need(type(md)is str and md.startswith('# '+title+'\n') and 0<len(md.encode())<=24000)
    return {'categoryId':master,'markdown':md,'sha256':sha256(md.encode()).hexdigest()}


class WorkflowBackgroundLayers:
    def __init__(self,planner,concept_reader,*,writer_factory=None,activation=lambda:False):
        self.planner=planner;self.concept_reader=concept_reader
        self.writer_factory=writer_factory or (lambda:connect('cinematics'))
        self.activation=activation

    def ready(self):
        if not self.activation():return False
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:
            caps=tx.capabilities()
            if caps.get('namespace')!='canonical-files/binari/cinematics/' or caps.get('workflowBackgroundLayerV1') is not True:
                return False
        snapshot=self.concept_reader()
        get_design(snapshot)
        try:
            get_design(snapshot,VISION_MASTER)
            vision=True
        except ValueError:
            vision=False
        return {'createEnabled':True,'updateEnabled':True,'visionEnabled':vision}

    def store(self,op,p,*,missing=False):
        with self.writer_factory() as tx:
            return tx.call('POST',WRITER+'/'+op,p,missing=missing)

    def parent(self,request_id):
        with self.planner.snapshot() as db:
            return planned(db,request_id,(CREATE,UPDATE))

    def current_pin(self,parent):
        _,payload=self.parent(parent)
        master=VISION_MASTER if payload.get('depthGroup') in VISION_GROUPS else MASTER
        row=self.store('pinned',{'officialRequestId':parent},missing=True)
        if row is None:raise FileNotFoundError('BACKGROUND_LAYER_PIN_MISSING')
        need(exact(row,('categoryId','sha256','markdown')) and row['categoryId']==master and
             hs(row['sha256']) and sha256(row['markdown'].encode()).hexdigest()==row['sha256'])
        return row

    def pin(self,request_id):
        _,payload=self.parent(request_id)
        master=VISION_MASTER if payload.get('depthGroup') in VISION_GROUPS else MASTER
        try:return self.current_pin(request_id)
        except FileNotFoundError:
            if master==VISION_MASTER:
                self.split_source_proofs(payload)
            design=self.store('pin',{'officialRequestId':request_id,'design':get_design(self.concept_reader(),master)})
            need(design==self.current_pin(request_id))
            return design

    def single_inputs(self,request_id,index,atlas_stage=None):
        with self.planner.snapshot() as db:
            _,graph=single_graph(db,request_id)
            _,parent=planned(db,request_id,(CREATE,UPDATE))
        direct_variation=parent.get('depthGroup')=='regenerate-three' and all(x['index'] for _,x in graph)
        subset=self.split_source_proofs(parent) if parent.get('depthGroup') in SPLIT_GROUPS and not (direct_variation and index==0) else None
        master=self.pin(request_id)['sha256']
        if direct_variation:
            if index==0:
                # A sealed variation still exposes an exact immutable baseline.
                # This is synthesized by Filex during set publication, not a task.
                return {'id':'original','role':'original','index':0,'parentId':request_id,
                        'bundleId':bundle_id(request_id),'masterSha256':master,'originalSha256':None,'previousSha256':None}
            slot=next((x for _,x in graph if x['index']==index),None)
            need(slot is not None)
            pinned=subset[index][1]['sha256']
            return {**slot,'masterSha256':master,'originalSha256':pinned,'previousSha256':pinned}
        if parent.get('depthGroup') in ('detail-prop-sheet','detail-three','detail-middle-three'):
            slot=next((x for _,x in graph if x['index']==index),None)
            need(slot is not None)
            pinned=subset[split_source_index('detail-eight' if len(graph)==9 else parent['depthGroup'],index)][1]['sha256'] if index else None
            return {**slot,**({ATLAS_STAGE:atlas_stage} if atlas_stage else {}),'masterSha256':master,'originalSha256':pinned,'previousSha256':pinned,**({'splitGroupInternal':'detail-eight'} if len(graph)==9 else {})}
        if is_ground_prop(parent) and index:
            src,proof=self.prior(request_id,0)
            return {**graph[index][1],'masterSha256':master,'originalSha256':proof['sha256'],'previousSha256':proof['sha256']}
        original=previous=None
        known=[];fresh=is_fresh(parent)
        for task,slot in graph[:index+1]:
            i=slot['index']
            pinned_hash=known[fresh_source(slot["id"])] if fresh and i else subset[split_source_index(parent['depthGroup'],i)][1]['sha256'] if subset and i else original
            prior_hash=pinned_hash if subset and i==1 else previous
            inp={**slot,'masterSha256':master,'originalSha256':pinned_hash,'previousSha256':prior_hash,
                 **({'nativeFar':True} if fresh and i in NATIVE_FAR_INDICES else {})}
            if i==index:return inp
            need(task['status']=='completed' and matches_result_ref(task['result_ref'],inp))
            proof=self.image_proof(inp)
            if i==0:original=proof['sha256']
            previous=proof['sha256']
            known.append(previous)
        raise ValueError('BACKGROUND_LAYER_INDEX_INVALID')

    def split_source_proofs(self,parent):
        pin=parent['reference']
        run,source=self.parent(pin['officialRequestId'])
        need(run['reason']=='RS_COMPLETED')
        source_whole=is_ground_prop(source) or (source.get('depthGroup')=='regenerate-three' and
            tuple((x['id'],x['role']) for x in source['layers'])==GROUND_PROP_SLOTS)
        if parent['depthGroup']=='regenerate-three' and source_whole:
            need(tuple((x['id'],x['role']) for x in parent['layers'])==GROUND_PROP_SLOTS)
            count=4
        elif parent['depthGroup']=='detail-prop-sheet':
            need(source_whole)
            count=4
        elif parent['depthGroup'] in VISION_GROUPS:
            need(source.get('depthGroup') in (('split-seven','split-seven-far') if parent['depthGroup']=='vision-seven' else ('split-six',)) and
                 [(x['id'],x['role']) for x in source['layers']]==[(x['id'],x['role']) for x in parent['layers']])
            count=len(source['layers'])+1
        else:
            need((parent['depthGroup']!='regenerate-three' or tuple((x['id'],x['role']) for x in parent['layers'])==DRAW_DEPTHS) and
                 source.get('depthGroup') in (None,'regenerate-three') and
                 (tuple((x['id'],x['role']) for x in source['layers']) in (DRAW_DEPTHS,STAGED_DEPTHS) or is_fresh(source)))
            count=4
        indices=(0,1,3,2) if is_staged(source) else range(count)
        proofs=[self.prior(pin['officialRequestId'],index) for index in indices]
        need(all(slot['bundleId']==pin['bundleId'] for slot,_ in proofs) and proofs[0][1]['sha256']==pin['sha256'])
        return proofs

    def reference_bytes(self,source,proof):
        raw=self.store('source',staged_slot(source))
        digest_value=proof['sha256']
        need(raw['receipt']==proof and sha256(base64.b64decode(raw['base64'],validate=True)).hexdigest()==digest_value)
        return {'sha256':digest_value,'assetId':digest_value+'.png','base64':raw['base64']}

    def shared_reference(self,parent):
        pin=parent.get('reference')
        need(exact(pin,('bundleId','officialRequestId','sha256')) and bid(pin['bundleId']) and
             oid(pin['officialRequestId']) and hs(pin['sha256']))
        run,_=self.parent(pin['officialRequestId'])
        need(run['reason']=='RS_COMPLETED')
        source,proof=self.prior(pin['officialRequestId'],0)
        need(source['bundleId']==pin['bundleId'] and proof['sha256']==pin['sha256'])
        return self.reference_bytes(source,proof)

    def valid_alpha(self, p, alpha):
        if p['id']=='middle-props' and p['role']=='middle':
            _,parent=self.parent(p['parentId'])
            if parent.get('depthGroup') not in VISION_GROUPS:
                return alpha in ('opaque','transparency')
        return alpha==('opaque' if p['role'] in ('original','far') else 'transparency')

    def image_proof(self,p):
        saved=self.store('result',staged_slot(p),missing=True)
        if saved is None:raise FileNotFoundError('BACKGROUND_LAYER_RESULT_MISSING')
        m=saved.get('receipt')
        if isinstance(m,dict) and m.get('status')=='skipped':
            need((p.get('splitGroupInternal')=='detail-eight' or p['id']=='whole-props' and is_ground_prop(self.parent(p['parentId'])[1])) and p['id'] in SKIP_ROLES and
                 exact(m,('schemaVersion','status','reason','childKey','parentId','bundleId','index','path','originalSha256','masterSha256')) and
                 m['schemaVersion']=='ngs.background-layer-published.v1' and m['reason']==SKIP_ROLES[p['id']] and
                 m['childKey']==child_key(p['parentId'],p['index']) and matches_result_ref(m['path'],p) and
                 all(m[k]==p[k] for k in ('parentId','bundleId','index','masterSha256','originalSha256')))
            return m
        need(exact(m,('schemaVersion','status','childKey','parentId','bundleId','index','path','sha256','originalSha256','masterSha256','width','height','alpha')) and
             m['schemaVersion']=='ngs.background-layer-published.v1' and m['status']=='published' and
             m['childKey']==child_key(p['parentId'],p['index']) and all(m[k]==p[k] for k in ('parentId','bundleId','index','masterSha256','originalSha256')) and
             matches_result_ref(m['path'],p) and hs(m['sha256']) and m['sha256']!=p['originalSha256'] and
             valid_layer_geometry(m['width'],m['height'],p.get('aspectRatio'),native_far=p.get('nativeFar') is True,prop_atlas=p.get(ATLAS_STAGE)=='upscale') and self.valid_alpha(p,m['alpha']))
        return m

    def prior(self,parent_id,index):
        with self.planner.snapshot() as db:
            single=db.execute('SELECT 1 FROM workflow_tasks WHERE official_request_id=?',(parent_id,)).fetchone()
            if single:
                owner,graph=single_graph(db,parent_id)
                if index==0 and all(x['index'] for _,x in graph) and strict_json(owner['payload'].encode()).get('depthGroup')=='regenerate-three':
                    need(owner['reason']=='RS_COMPLETED')
                    original_at_publish=True
                else:original_at_publish=False
                match_slot=next(((t,x) for t,x in graph if x['index']==index),None)
                need(match_slot is not None or original_at_publish)
                if match_slot is not None:task,_=match_slot
            else:
                _,task,inp=checked_image(db,child_id(parent_id,index))
        if single:inp=self.single_inputs(parent_id,index)
        if single and original_at_publish:return inp,self.image_proof(inp)
        terminal=inp
        if single and strict_json(task['task_input'].encode()).get('batch') is True:
            terminal=next(x for t,x in reversed(graph) if t['task_id']==task['task_id'])
        need(task['status']=='completed' and matches_result_ref(task['result_ref'],terminal))
        return inp,self.image_proof(inp)

    def validate_child(self,p):
        need(exact(p,INPUT_KEYS) and p['projectId']=='binari' and p['schemaVersion']==SCHEMA[IMAGE] and
             p['masterConceptId']==MASTER and type(p['index'])is int and 0<=p['index']<=7)
        row,parent=self.parent(p['parentId'])
        need(row['reason'] is None and self.current_pin(p['parentId'])['sha256']==p['masterSha256'] and
             p['bundleId']==parent.get('targetId',bundle_id(p['parentId'])) and p['title']==parent['title'])
        expected={'id':'original','role':'original','direction':parent['scene']} if p['index']==0 else parent['layers'][p['index']-1]
        need(all(p[k]==expected[k] for k in ('id','role','direction')))
        if p['index']==0:need(p['originalSha256'] is None and p['previousSha256'] is None)
        else:
            _,first=self.prior(p['parentId'],0)
            previous=first if p['index']==1 else self.prior(p['parentId'],p['index']-1)[1]
            need(first['sha256']==p['originalSha256'] and previous['sha256']==p['previousSha256'] and
                 first['masterSha256']==p['masterSha256'] and previous['masterSha256']==p['masterSha256'])
        return True

    def operate(self,op,p):
        require_workflow_entry(_SERVICE)
        if op=='archive':
            need(exact(p,('officialRequestId',)) and oid(p['officialRequestId']))
            parent_id=p['officialRequestId']
            with self.planner.snapshot() as db:
                row=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(parent_id,)).fetchone()
                need(row is not None and row['state']=='not_claimable' and row['reason']=='WORKFLOW_CANCELLED_BY_OWNER' and
                    row['project_id']=='binari' and row['request_type']==CREATE and row['schema_version']==SCHEMA[CREATE] and
                    sha256(row['payload'].encode()).hexdigest()==row['payload_sha256'])
                active=db.execute("SELECT 1 FROM workflow_tasks WHERE official_request_id=? AND (status='running' OR save_started_at IS NOT NULL)",(parent_id,)).fetchone()
                need(active is None)
            return self.store('archive',{'parentId':parent_id,'bundleId':bundle_id(parent_id)})
        if op=='validate-child':
            need(exact(p,('child',)))
            with self.planner.snapshot() as db:
                need(db.execute('SELECT 1 FROM workflow_tasks WHERE official_request_id=?',(p['child']['parentId'],)).fetchone() is None)
            return {'ok':self.validate_child(p['child'])}
        if op in ('pin','result','set'):
            need(exact(p,('officialRequestId',)));request_id=p['officialRequestId']
            if op=='pin':
                return {'masterSha256':self.pin(request_id)['sha256']}
            if op=='result':
                with self.planner.snapshot() as db:
                    _,task,inp=checked_image(db,request_id)
                    need(task['status']=='completed' and matches_result_ref(task['result_ref'],inp))
                return self.image_proof(inp)
            row,parent=self.parent(request_id)
            with self.planner.snapshot() as db:
                _,graph=single_graph(db,request_id)
            layers=[{k:x[k] for k in ('id','role','direction')} for _,x in graph if x['index']]
            count=len(graph)
            receipts=[self.prior(request_id,x['index'])[1] for _,x in graph]
            bundle=parent.get('targetId',bundle_id(request_id));prior=parent.get('expectedRevision',0)
            grouped={k:parent[k] for k in ('depthGroup','reference','aspectRatio','replaceSection') if k in parent}
            if parent.get('depthGroup')=='detail-middle-three' and count==9:grouped['depthGroup']='detail-eight'
            proof=self.store('set',{**grouped,'parentId':request_id,'bundleId':bundle,'expectedRevision':prior,
                'title':parent['title'],'scene':parent['scene'],'layers':layers,'publishedAt':max(1,row['registered_at'])})
            if replacement_indices(parent):
                actual={asset['id']:asset['sha256'] for asset in proof['assets']}
                original=parent['reference']['sha256']
                need(proof['id']==bundle and proof['officialRequestId']==request_id and proof['revision']==prior+1 and
                     actual.get('original')==original and all(r['status']=='published' and
                     actual.get(x['id'])==r['sha256'] for (_,x),r in zip(graph,receipts)))
                return {'ok':True,'bundleId':bundle,'revision':prior+1,'originalSha256':original,'count':count}
            variant_without_original=parent.get('depthGroup')=='regenerate-three' and all(x['index'] for _,x in graph)
            first_sha=parent['reference']['sha256'] if variant_without_original else receipts[0]['sha256']
            expected_hashes=[r['sha256'] for r in receipts if r['status']!='skipped']
            if variant_without_original:expected_hashes.insert(0,first_sha)
            expected_skips={x['id']:r['reason'] for (_,x),r in zip(graph,receipts) if r['status']=='skipped'}
            need(proof.get('skippedLayers',{})==expected_skips)
            if is_fresh(parent):
                # Composition order is independent of the exact sequential execution graph.
                by_id={layer['id']:receipt['sha256'] for layer,receipt in zip(parent['layers'],receipts[1:])}
                expected_hashes=[receipts[0]['sha256'],*(by_id[id_] for id_,_ in FRESH_DRAW if id_ in by_id)]
            if is_staged(parent):expected_hashes=[receipts[i]['sha256'] for i in (0,1,3,2)]
            need(proof['id']==bundle and proof['officialRequestId']==request_id and proof['revision']==prior+1 and
                 ([proof['assets'][0]['sha256'],*[a['sha256'] for a in proof.get('previewAssets',[])],*[a['sha256'] for a in proof['assets'][1:]]]
                  ==expected_hashes))
            return {'ok':True,'bundleId':bundle,'revision':prior+1,'originalSha256':first_sha,'count':count}
        if op=='recover':
            need(exact(p,('claim',)))
            with self.bound_claim(p) as (claim,binding):
                _,inp,_=binding
                def receipt():
                    if isinstance(inp,list):
                        proofs=[self.optional_image_proof(x) for x in inp]
                        return {'receipts':proofs} if all(proofs) else None
                    try:return self.image_proof(inp)
                    except FileNotFoundError as exc:
                        if str(exc)!='BACKGROUND_LAYER_RESULT_MISSING':raise
                        return None
                return fail_abandoned_artifact(self.planner,claim,receipt)
        need(op in ('read','reconcile') and exact(p,('claim',)))
        with self.bound_claim(p) as (_,binding):
            request_id,inp,reuse=binding
            if isinstance(inp,list):
                slots=inp
                if op=='read':
                    _,parent=self.parent(request_id)
                    band=split_source_index(parent['depthGroup'],slots[-1]['index'])
                    src,proof=self.split_source_proofs(parent)[band]
                    return {'batch':slots,'reference':self.reference_bytes(src,proof),'design':self.current_pin(request_id),
                            'saved':[self.optional_image_proof(x) for x in slots]}
                if op=='reconcile':return {'receipts':[self.image_proof(x) for x in slots]}
                raise ValueError('BACKGROUND_LAYER_BATCH_OPERATION_INVALID')
            if op=='read':
                out={'input':{k:v for k,v in inp.items() if k not in ('nativeFar','splitGroupInternal',ATLAS_STAGE)},'design':self.current_pin(inp['parentId'])}
                if inp.get(ATLAS_STAGE)=='upscale':
                    with self.planner.snapshot() as db:
                        _,graph=single_graph(db,request_id,include_atlas_render=True)
                        task,slot=next((t,x) for t,x in graph if x.get(ATLAS_STAGE)=='render')
                    draft={**inp,ATLAS_STAGE:'render'}
                    need(task['status']=='completed' and matches_result_ref(task['result_ref'],draft))
                    proof=self.image_proof(draft)
                    out['reference']={**self.reference_bytes(draft,proof),'width':proof['width'],'height':proof['height']}
                elif inp['index']:
                    _,owner=self.parent(inp['parentId'])
                    if owner.get('depthGroup') in SPLIT_GROUPS:
                        slot,proof=self.split_source_proofs(owner)[split_source_index(inp.get('splitGroupInternal',owner['depthGroup']),inp['index'])]
                    else:
                        slot,proof=self.prior(inp['parentId'],fresh_source(inp["id"]) if is_fresh(owner) else 0)
                    need(proof['sha256']==inp['originalSha256'])
                    out['reference']=self.reference_bytes(slot,proof)
                    if (is_fresh(owner) or is_staged(owner)) and inp['index'] in (2,3):
                        prior=[self.prior(inp['parentId'],j) for j in range(1,inp['index'])]
                        need(prior[-1][1]['sha256']==inp['previousSha256'] and
                             len({proof['sha256'],*(r['sha256'] for _,r in prior)})==len(prior)+1)
                        out['excludedReferences']=[self.reference_bytes(src,receipt) for src,receipt in prior]
                elif reuse:out['reference']=self.shared_reference(reuse)
                else:
                    _,owner=self.parent(inp['parentId'])
                    if 'sceneReference' in owner:
                        ref=owner['sceneReference']
                        need(is_ground_prop(owner) and exact(ref,('bundleId','officialRequestId','sha256','viewpoint')) and
                             oid(ref['officialRequestId']) and ref['officialRequestId']!=inp['parentId'] and
                             type(ref['viewpoint']) is str and 0<len(ref['viewpoint'])<=650 and ref['viewpoint']==ref['viewpoint'].strip())
                        out['reference']=self.shared_reference({'reference':{k:ref[k] for k in ('bundleId','officialRequestId','sha256')}})
                return out
            if op=='reconcile':return self.image_proof(inp)

    @contextmanager
    def bound_claim(self,p):
        require_workflow_entry(_SERVICE)
        claim=p['claim']
        def graph(db,request_id):
            row=db.execute('SELECT request_type FROM workflow_runs WHERE official_request_id=?',(request_id,)).fetchone()
            if row is None or row['request_type']==IMAGE:return checked_image(db,request_id)
            run,tasks=single_graph(db,request_id,include_atlas_render=True)
            if run['request_type']==CREATE:
                parent=strict_json(run['payload'].encode())
                need('depthGroup' in parent or is_ground_prop(parent))
            matches=[(t,x) for t,x in tasks if t['task_id']==claim.get('taskId')]
            need(bool(matches))
            task,inp=matches[0]
            if strict_json(task['task_input'].encode()).get('batch') is True:return run,task,[x for _,x in matches]
            need(len(matches)==1)
            return run,task,inp
        with exact_claim(self.planner,claim,graph) as (request_id,inp):
            reuse=None
            if isinstance(inp,list):
                yield claim,(request_id,[self.single_inputs(request_id,x['index']) for x in inp],None)
                return
            if inp['parentId']==request_id:
                inp=self.single_inputs(request_id,inp['index'],inp.get(ATLAS_STAGE))
                if inp['index']==0:
                    _,parent=self.parent(request_id)
                    if 'reference' in parent:reuse=parent
            else:self.validate_child(inp)
            yield claim,(request_id,inp,reuse)

    def publication_claim(self,p):
        need(exact(p,('claim','artifact')))
        return self.bound_claim(p)

    def prepare_publication(self,p,binding):
        request_id,inp,reuse=binding
        if isinstance(inp,list):
            data=p['artifact']
            need(type(data) is list and len(data)==sum(slot['index']!=0 for slot in inp))
            _,parent=self.parent(request_id)
            prepared=[]
            artifact_index=0
            for slot in inp:
                current=self.optional_image_proof(slot)
                if slot['index']==0:
                    if not current:
                        ref=self.shared_reference(parent);prepared.append(self.prepare_publication({'artifact':{'base64':ref['base64'],'sha256':ref['sha256']}},(request_id,slot,parent)))
                else:
                    candidate=data[artifact_index]
                    artifact_index+=1
                    if current:need(candidate is None or type(candidate)is dict and candidate.get('sha256')==current['sha256'])
                    else:prepared.append(self.prepare_publication({'artifact':candidate},(request_id,slot,None)))
            return {'slots':inp,'prepared':prepared}
        data=p['artifact']
        if exact(data,('skipped','originalSha256')):
            need(inp['id'] in SKIP_ROLES and data['skipped']==SKIP_ROLES[inp['id']] and
                 data['originalSha256']==inp['originalSha256'] and not reuse)
            _,parent=self.parent(inp['parentId'])
            need(inp.get('splitGroupInternal')=='detail-eight' or inp['id']=='whole-props' and is_ground_prop(parent))
            slot={k:inp[k] for k in (*SLOT_KEYS,'role','masterSha256','originalSha256')}
            return (slot if inp['id']=='whole-props' else {**slot,'splitReference':parent['reference'],'splitGroup':'detail-eight'}),inp,data
        need(exact(data,('base64','sha256')) and hs(data['sha256']) and
            type(data['base64'])is str and 0<len(data['base64'])<=4*(((PROP_ATLAS_MAX_BYTES if inp.get(ATLAS_STAGE)=='upscale' else MAX_BYTES)+2)//3))
        raw=base64.b64decode(data['base64'],validate=True)
        stage_source=self.parent(inp['parentId'])[1].get('sceneReference') if inp['index']==0 and not reuse else None
        need(sha256(raw).hexdigest()==data['sha256'] and data['sha256']!=inp['originalSha256'] and
             (not stage_source or stage_source['sha256']!=data['sha256']) and
             (not reuse or self.shared_reference(reuse)['sha256']==data['sha256']))
        if inp['index'] in (2,3) and any(f(self.parent(inp['parentId'])[1]) for f in (is_fresh,is_staged)):
            need(all(data['sha256']!=self.prior(inp['parentId'],j)[1]['sha256'] for j in range(1,inp['index'])))
        if not self.valid_alpha(inp, inspect_background_layer_png(raw,inp.get('aspectRatio'),native_far=inp.get('nativeFar') is True,prop_atlas=inp.get(ATLAS_STAGE)=='upscale')['alpha']):
            raise ValueError('BACKGROUND_LAYER_ALPHA_MISMATCH')
        slot={k:inp[k] for k in (*SLOT_KEYS,'role','masterSha256','originalSha256','aspectRatio',ATLAS_STAGE) if k in inp}
        if inp['index']:
            _,parent=self.parent(inp['parentId'])
            if is_fresh(parent) and inp['index']>=4:
                slot['sourceSlot']=fresh_source(inp['id'])
            if inp.get('nativeFar') is True:
                slot['nativeFar']=True
            if parent.get('depthGroup') in SPLIT_GROUPS:
                slot['splitReference']=parent['reference']
                if parent['depthGroup']!='split-six':slot['splitGroup']=inp.get('splitGroupInternal',parent['depthGroup'])
                if replacement_indices(parent):slot['replaceSection']=parent['replaceSection']
        return slot,inp,data

    def optional_image_proof(self,slot):
        try:return self.image_proof(slot)
        except FileNotFoundError as exc:
            if str(exc)!='BACKGROUND_LAYER_RESULT_MISSING':raise
            return None

    def persist_publication(self,prepared):
        if isinstance(prepared,dict):return [self.persist_publication(item) for item in prepared['prepared']]
        slot,inp,data=prepared
        return self.store('publish',{'slot':slot,**({'skipped':data['skipped']} if 'skipped' in data else {'base64':data['base64']})})

    def verify_publication(self,prepared,saved):
        if isinstance(prepared,dict):
            need(len(saved)==len(prepared['prepared']))
            for item,receipt in zip(prepared['prepared'],saved):self.verify_publication(item,receipt)
            return {'receipts':[self.image_proof(slot) for slot in prepared['slots']]}
        _,inp,data=prepared
        proof=self.image_proof(inp)
        need(saved['receipt']==proof and (proof.get('reason')==data['skipped'] if 'skipped' in data else proof['sha256']==data['sha256']))
        return proof


_SERVICE='workflow_background_layers'
_ERRORS='BACKGROUND_LAYER'
def _operate(op):
    return lambda service, packet: service.operate(op,packet)


WORKFLOW_ROUTES=(
    ((PATH+'/readiness',),Route(_SERVICE,'GET',_ERRORS,ready_response=lambda ready:
        {'capability':CAP,'createEnabled':bool(ready),'updateEnabled':bool(ready),
         **({'regenerateEnabled':True,'detailSplitEnabled':True,'replaceEnabled':True} if ready else {}),
         **({'visionEnabled':True} if ready and ready['visionEnabled'] else {})})),
    ((PATH+'/publish',),Route(_SERVICE,'POST',_ERRORS,limit=max(2*MAX_BODY,4*((PROP_ATLAS_MAX_BYTES+2)//3)+16*1024),
        artifact=Artifact(WRITER+'/publish',WorkflowBackgroundLayers.publication_claim,
                          WorkflowBackgroundLayers.prepare_publication,
                          WorkflowBackgroundLayers.persist_publication,
                          WorkflowBackgroundLayers.verify_publication))),
    *(( (PATH+'/'+op,),Route(_SERVICE,'POST',_ERRORS,limit=16*1024,action=_operate(op)))
      for op in OPS if op not in ('readiness','publish')),
)
