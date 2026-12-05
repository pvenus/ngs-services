"""Claim-bound native RGB frame staging and atomic sequence publication."""
from contextlib import contextmanager, nullcontext
from hashlib import sha256
from datetime import datetime
import re
import base64
import math
import os
from urllib.parse import urlsplit

from .workflow_save_reservation import optionally_save, save_handoff
from .filex_read import digest
from .workflow_cinematic import (
    WorkflowCinematic,READY_FILE as OLD_READY_FILE,serve as serve_cinematic,
    BAD_TEXT,JS_ENDS,CLAIM,HASH,OFFICIAL,SAFE_INT,
    need,keys,match,renderer_ready,
)
from .workflow_motion_2d import strict_json

PATH='/v1/cinematics/ownership/workflow-sequence'
WRITER='/v1/workflow/cinematics-sequence'
ROUTES=(PATH,*[PATH+'/'+suffix for suffix in ('source-status','background-status','read','asset','frame','result','upscale','upscale/result','upscale-input-frame','background-upscale','background-upscale/result')])
CAPABILITY='workflow.cinematic-sequence-write.v1'
UPSCALE_TYPE='cinematic.sequence.upscale'
BACKGROUND_UPSCALE_TYPE='background.animation.upscale'
BACKGROUND_UPSCALE_SCHEMA='ngs.background-animation-upscale.v1'
BACKGROUND_UPSCALE_KEY='background_animation_upscale'
UPSCALE_SCHEMA='ngs.cinematic-sequence-upscale.v1'
UPSCALE_KEY='cinematic_sequence_upscale'
UPSCALE_FIELDS=('sequenceId','sourceSha256','expectedRevision','playback')
TYPE='cinematic.sequence.generate'
SCHEMA='ngs.cinematic-sequence-generate.v1'
RENDER='cinematic_sequence_render'
RENDER_TYPE=TYPE+'.render'
BACKGROUND_TYPE='background.animation.workflow'
BACKGROUND_SCHEMA='ngs.background-animation-workflow.v1'
BACKGROUND_STAGE_SCHEMA='ngs.background-animation-workflow.v2'
BACKGROUND_SPLIT_SCHEMA='ngs.background-animation-workflow.v4'
BACKGROUND_SPIRITUAL_SCHEMA='ngs.background-animation-workflow.v3'
SEQUENCE_OPERATIONS={'wan':'media.animation.render','upscale':'media.frames.upscale',
                     'pixel_correct':'media.frames.pixel-correct','publish':'media.sequence.publish'}
BACKGROUND_STAGES={'normal':('wan','upscale','publish'),'cinematic':('wan','upscale','publish'),'spiritual':('wan','upscale','publish'),'pixel':('wan','upscale','pixel_correct','publish')}
BACKGROUND_KEYS={variant:'background_animation_'+variant for variant in ('normal','cinematic','spiritual','pixel')}
BACKGROUND_WRITER='/v1/workflow/cinematics-background'

READY_FILE=OLD_READY_FILE.with_name('cinematic-sequence-animation-ready.json')
UPSCALE_READY_FILE=READY_FILE.with_name('cinematic-sequence-upscale-animation-ready.json')
UPSCALE_READY_SCHEMA='workflow.cinematic-sequence-upscale-renderer-ready.v1'
UPSCALE_PROVIDER='seedvr2-7b-fp16'
READY_SCHEMA='workflow.cinematic-sequence-animation-renderer-ready.v1'
MAX_FRAME=4*1024*1024
QHD_FRAME=16*1024*1024
QHD=(2560,1440)
QHD_PROOF={'method':'uniform-resize-v1','width':2560,'height':1440}
MAX_TOTAL=64*1024*1024
COUNT=45
CINEMATIC_COUNT=81
MANIFEST={'schemaVersion','projectId','officialRequestId','sourceSha256','width','height',
          'masterFps','frameCount','frames','playback'}


def ref(oid):return 'binari/cinematics/sequences/'+oid+'/manifest.json'


def playback(v):
    need(keys(v,('durationFrames','speedCurve','cameraCurve')))
    n=v['durationFrames']
    need(type(n)is int and 1<=n<=1440)
    def in_bounds(x,low,high):return type(x) in (int,float) and low<=x<=high and math.isfinite(x)
    for name,limits in (('speedCurve',{'rate':(0,4)}),('cameraCurve',{'zoom':(1,3),'x':(0,1),'y':(0,1)})):
        points=v[name]
        need(type(points)is list and 1<=len(points)<=128)
        prior=-1
        for i,pt in enumerate(points):
            need(keys(pt,('frame',*limits)) and type(pt['frame'])is int and
                 prior<pt['frame']<n and (i>0 or pt['frame']==0) and
                 all(in_bounds(pt[k],*b) for k,b in limits.items()))
            prior=pt['frame']
    return v


def frame_meta(row,index=None,*,qhd=False):
    need(keys(row,('index','sha256','bytes')) and type(row['index'])is int and 0<=row['index']<CINEMATIC_COUNT and
         (index is None or row['index']==index) and match(row['sha256'],HASH) and
         type(row['bytes'])is int and 0<row['bytes']<=(QHD_FRAME if qhd else MAX_FRAME))
    return row


def native_short_background(p):
    return p['durationFrames']==17 and p['speedCurve']==[{'frame':0,'rate':1}] and p['cameraCurve']==[{'frame':0,'zoom':1,'x':.5,'y':.5}]


def short_background(p):
    return p['durationFrames']==84 and len(p['speedCurve'])==1 and p['speedCurve'][0]['rate']==1/6


def upscale_proof(m,compact):
    u=m.get('upscale')
    qhd=type(u)is dict and 'finalGeometry' in u
    if qhd:
        if not (compact and u['finalGeometry']==QHD_PROOF and (u.get('sourceWidth'),u.get('sourceHeight'))==(512,288)):
            return False
        u={k:v for k,v in u.items() if k!='finalGeometry'}
    base=('model','scale','sourceWidth','sourceHeight')+(() if 'group' in m else ('sourceSequenceId',))
    reduced=False
    if keys(u,(*base,'pixelCorrection')):
        c=u['pixelCorrection']
        reduced=compact and m['group']['variant']=='pixel'
        fields=('method','upscaledFramesSha256','downscale') if reduced else ('method','upscaledFramesSha256')
        if (m['group']['variant']!='pixel' or not keys(c,fields) or
                c['method']!='reference-palette-v1' or not match(c['upscaledFramesSha256'],HASH) or
                reduced and (type(c['downscale']) is not int or c['downscale']!=2)):
            return False
    elif not keys(u,base) or compact and m['group']['variant']=='pixel':return False
    scale=1 if reduced else 2
    return (u['model']=='seedvr2-7b-fp16' and type(u['scale'])is int and u['scale']==2 and
            all(type(u[k])is int and 128<=u[k]<=512 and u[k]%32==0 for k in ('sourceWidth','sourceHeight')) and
            (m['width'],m['height'])==(QHD if qhd else (u['sourceWidth']*scale,u['sourceHeight']*scale)))


def upscale_title_matches(title,original):
    if not valid_title(title):return False
    m=re.fullmatch(r'.+?( · 업스케일링 · (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) KST)',title)
    if not m:return False
    try:datetime.strptime(m[2],'%Y-%m-%d %H:%M:%S')
    except ValueError:return False
    prior=original.get('title') or 'PNG '+original['officialRequestId'][-10:]
    suffix=m[1]
    return title==prior[:120-len(suffix)].rstrip(JS_ENDS)+suffix


def background_derive_manifest(m,oid,inp,group,original=None):
    need(keys(m,MANIFEST|{'group','upscale'}) and keys(group,('requestId','variant','backgroundSha256')) and
         group['requestId']==oid and group['variant'] in BACKGROUND_KEYS and match(group['backgroundSha256'],HASH))
    u=m['upscale'];native_short=native_short_background(inp['playback']);count=17 if native_short else 8 if short_background(inp['playback']) else COUNT
    need(keys(u,('model','scale','sourceWidth','sourceHeight','sourceSequenceId')) and
         u['model']=='seedvr2-7b-fp16' and type(u['scale'])is int and u['scale']==2 and
         u['sourceSequenceId']==inp['sequenceId'] and oid!=inp['sequenceId'] and
         all(type(u[k])is int and 128<=u[k]<=2560 for k in ('sourceWidth','sourceHeight')) and
         u['sourceWidth']*9==u['sourceHeight']*16 and all(type(m[k])is int for k in ('width','height')) and
         (m['width'],m['height'])==(2*u['sourceWidth'],2*u['sourceHeight']))
    if original is not None:
        need((u['sourceWidth'],u['sourceHeight'])==(original['width'],original['height']) and
             group=={**original['group'],'requestId':oid})
    need(m['schemaVersion']=='ngs.cinematic-sequence-result.v1' and m['projectId']=='binari' and
         m['officialRequestId']==oid and m['sourceSha256']==inp['sourceSha256'] and
         type(m['masterFps'])is int and m['masterFps']==(16 if native_short else 24) and type(m['frameCount'])is int and m['frameCount']==count and
         playback(m['playback'])==inp['playback'] and type(m['frames'])is list and len(m['frames'])==count)
    need(sum(frame_meta(row,i,qhd=True)['bytes'] for i,row in enumerate(m['frames']))<=2*MAX_TOTAL)


def verify_manifest(m,oid,inp,group=None,original=None,stored_derivative=False,*,native81=None):
    upscale=type(m)is dict and 'upscale' in m
    native_short=group is not None and native_short_background(inp['playback'])
    compact=group is not None and (short_background(inp['playback']) or native_short)
    fps=16 if native_short else 24;count=17 if native_short else 8 if compact else COUNT
    if group is None:
        if 'fps' in inp:fps,count=inp['fps'],inp['frameCount']
        elif original is not None:fps,count=original['masterFps'],original['frameCount']
        elif native81 is True:fps,count=16,CINEMATIC_COUNT
        elif native81 is None and type(m)is dict:fps,count=m.get('masterFps'),m.get('frameCount')
        need(type(fps)is int and type(count)is int and fps in (16,24) and count in range(17,82,4))
    need((not upscale or group is not None or original is not None) and (not compact or upscale) and (original is None or upscale))
    fields=MANIFEST if group is None else MANIFEST|{'group'}
    if upscale:fields=fields|{'upscale'}
    if 'seed' in inp:
        fields=fields|{'generation'}
        need(m.get('generation')=={k:inp[k] for k in ('seed','steps','motionPrompt')})
    if original is not None:
        # Published legacy derivatives did not have a timestamp. Read their
        # stored title as-is; new writes must bind the name to the source.
        if stored_derivative:
            if 'title' in m:
                fields=fields|{'title'}
                need(valid_title(m['title']))
        else:
            fields=fields|{'title'}
            need(upscale_title_matches(m.get('title'),original))
    elif 'title' in inp:
        fields=fields|{'title'}
        need(valid_title(inp['title']) and m.get('title')==inp['title'])
    if original is not None:
        u=m['upscale']
        need(keys(u,('model','scale','sourceWidth','sourceHeight','sourceSequenceId')) and
             u['sourceSequenceId']==inp['sequenceId']==original['officialRequestId'] and oid!=u['sourceSequenceId'] and
             (u['sourceWidth'],u['sourceHeight'])==(original['width'],original['height']))
    need(keys(m,fields) and
         (group is None or m['group']==group) and m['schemaVersion']=='ngs.cinematic-sequence-result.v1' and
         m['projectId']=='binari' and m['officialRequestId']==oid and m['sourceSha256']==inp['sourceSha256'] and
         type(m['masterFps'])is int and m['masterFps']==fps and type(m['frameCount'])is int and m['frameCount']==count and
         all(type(m[k])is int for k in ('width','height')) and
         (upscale_proof(m,compact) if upscale else all(128<=m[k]<=512 and m[k]%32==0 for k in ('width','height'))) and
         type(m['frames'])is list and len(m['frames'])==count and playback(m['playback'])==inp['playback'])
    need(sum(frame_meta(row,i,qhd=(m['width'],m['height'])==QHD)['bytes'] for i,row in enumerate(m['frames']))<=MAX_TOTAL*(2 if upscale else 1))


def upscale_graph(db,oid):
    r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
    background=r is not None and r['request_type']==BACKGROUND_UPSCALE_TYPE
    typ,schema,key=(BACKGROUND_UPSCALE_TYPE,BACKGROUND_UPSCALE_SCHEMA,BACKGROUND_UPSCALE_KEY) if background else (UPSCALE_TYPE,UPSCALE_SCHEMA,UPSCALE_KEY)
    need(r is not None and r['request_type']==typ and r['schema_version']==schema and
         r['project_id']=='binari' and r['state']=='planned' and r['reason'] in (None,'RS_COMPLETED'))
    raw=r['payload'].encode('utf-8');p=strict_json(raw)
    need(keys(p,('schemaVersion','projectId',*UPSCALE_FIELDS)) and p['schemaVersion']==schema and
         p['projectId']=='binari' and sha256(raw).hexdigest()==r['payload_sha256'] and
         match(p['sequenceId'],OFFICIAL) and p['sequenceId']!=oid and match(p['sourceSha256'],HASH) and
         type(p['expectedRevision']) is int and 0<=p['expectedRevision']<SAFE_INT)
    playback(p['playback'])
    rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(oid,)).fetchall()
    need(len(rows)==1);t=rows[0]
    inp={k:p[k] for k in UPSCALE_FIELDS}
    need(t['task_id']=='workflow.task.'+digest([oid,key]) and t['task_key']==key and t['task_type']==typ and
         t['worker_type']=='animation' and t['depends_on_task_id'] is None and strict_json(t['task_input'].encode('utf-8'))==inp)
    return r,t,inp


NAMED_SCHEMA='ngs.cinematic-sequence-generate.v2'
NATIVE_81_SCHEMA='ngs.cinematic-sequence-generate.v3'
SETTINGS_SCHEMA='ngs.cinematic-sequence-generate.v4'
SETTINGS_FIELDS=('fps','steps','frameCount')
NATIVE_PLAYBACK={'durationFrames':45,'speedCurve':[{'frame':0,'rate':1}],
                 'cameraCurve':[{'frame':0,'zoom':1,'x':.5,'y':.5}]}

def valid_title(t):
    return (type(t)is str and 1<=len(t)<=120 and len(t.encode('utf-8'))<=480 and
            t.strip(JS_ENDS)==t and BAD_TEXT.search(t) is None and all(ord(c)>=32 and ord(c)!=127 for c in t))

def sequence_graph(db,oid):
    need(match(oid,OFFICIAL))
    r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
    need(r is not None and r['request_type']==TYPE and r['schema_version'] in (SCHEMA,NAMED_SCHEMA,NATIVE_81_SCHEMA,SETTINGS_SCHEMA) and r['project_id']=='binari' and
         r['state']=='planned' and r['reason'] in (None,'RS_COMPLETED'))
    payload=r['payload'].encode('utf-8')
    # Bind the exact Planner bytes. Python and JS spell some IEEE doubles
    # differently (e.g. small exponent values); validate semantics separately.
    p=strict_json(payload)
    custom=r['schema_version']==SETTINGS_SCHEMA
    named=custom or r['schema_version'] in (NAMED_SCHEMA,NATIVE_81_SCHEMA)
    need(keys(p,('schemaVersion','projectId','sourceSha256','motionPrompt','title' if named else 'playback',*(SETTINGS_FIELDS if custom else ()),*(('seed',) if custom and 'seed' in p else ()))) and p['schemaVersion']==r['schema_version'] and
         p['projectId']=='binari' and match(p['sourceSha256'],HASH) and sha256(payload).hexdigest()==r['payload_sha256'])
    inp={k:p[k] for k in ('sourceSha256','motionPrompt')}
    inp['playback']={**NATIVE_PLAYBACK,'durationFrames':CINEMATIC_COUNT} if r['schema_version']==NATIVE_81_SCHEMA else NATIVE_PLAYBACK if named else p['playback']
    if custom:
        need(all(type(p[k]) is int for k in SETTINGS_FIELDS) and p['fps'] in (16,24) and p['steps'] in (4,8,12,16,20) and
             p['frameCount'] in range(17,82,4))
        inp.update({k:p[k] for k in SETTINGS_FIELDS})
        if 'seed' in p:
            need(type(p['seed']) is int and 0<=p['seed']<2**48)
            inp['seed']=p['seed']
        inp['playback']={**NATIVE_PLAYBACK,'durationFrames':p['frameCount']}
    if named:
        need(valid_title(p['title']))
        inp['title']=p['title']
    validate_input(inp)
    rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(oid,)).fetchall()
    need(len(rows)==1);t=rows[0]
    actual=strict_json(t['task_input'].encode('utf-8'))
    need(keys(actual,tuple(inp)) and validate_input(actual)==actual)
    need(t['task_id']=='workflow.task.'+digest([oid,RENDER]) and t['task_key']==RENDER and t['task_type']==RENDER_TYPE and
         t['worker_type']=='animation' and t['depends_on_task_id'] is None and actual==inp)
    return r,t,inp


def validate_input(value):
    prompt=value['motionPrompt']
    need(match(value['sourceSha256'],HASH) and type(prompt)is str and 1<=len(prompt)<=1000 and
         len(prompt.encode('utf-8'))<=2000 and prompt.strip(JS_ENDS)==prompt and BAD_TEXT.search(prompt) is None)
    playback(value['playback'])
    return value


def background_graph(db,oid,task_id):
    need(match(oid,OFFICIAL))
    r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
    need(r is not None and r['request_type']==BACKGROUND_TYPE and r['schema_version'] in (BACKGROUND_SCHEMA,BACKGROUND_STAGE_SCHEMA,BACKGROUND_SPIRITUAL_SCHEMA,BACKGROUND_SPLIT_SCHEMA) and
         r['project_id']=='binari' and r['state']=='planned' and r['reason'] in (None,'RS_COMPLETED','RS_FAILED'))
    raw=r['payload'].encode('utf-8');p=strict_json(raw)
    need(keys(p,('schemaVersion','projectId','backgroundSha256','references','motionPrompt','playback')) and
         p['schemaVersion']==r['schema_version'] and p['projectId']=='binari' and
         sha256(raw).hexdigest()==r['payload_sha256'])
    validate_references(p['backgroundSha256'],p['references'])
    v3=p['schemaVersion']==BACKGROUND_SPIRITUAL_SCHEMA
    split=p['schemaVersion']==BACKGROUND_SPLIT_SCHEMA
    need(not (set(p['references'])-({'normal','spiritual'} if split else {'spiritual','pixel'} if v3 else {'cinematic','pixel'})))
    if split:need(len(p['references'])==1 and native_short_background(p['playback']))
    staged=p['schemaVersion'] in (BACKGROUND_STAGE_SCHEMA,BACKGROUND_SPIRITUAL_SCHEMA,BACKGROUND_SPLIT_SCHEMA)
    rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 8',(oid,)).fetchall()
    need(len(rows)==sum(len(BACKGROUND_STAGES[v]) if staged else 1 for v in p['references']))
    by_id={t['task_id']:t for t in rows}
    chosen=None
    for variant,source in p['references'].items():
        base=BACKGROUND_KEYS[variant]
        inp=validate_input(dict(sourceSha256=source,motionPrompt=p['motionPrompt'],playback=p['playback']))
        group=dict(requestId=oid,variant=variant,backgroundSha256=p['backgroundSha256'])
        prior=None;ancestors=[]
        for stage in BACKGROUND_STAGES[variant] if staged else ('publish',):
            key=base+'_'+stage if staged else base;tid='workflow.task.'+digest([oid,key])
            t=by_id.get(tid)
            task_in={**inp,'variant':variant,'backgroundSha256':p['backgroundSha256']}
            if staged:task_in['stage']=stage
            need(t is not None and t['task_key']==key and t['task_type']==(SEQUENCE_OPERATIONS[stage] if staged else BACKGROUND_TYPE) and
                 t['worker_type']=='animation' and t['depends_on_task_id']==(prior['task_id'] if prior else None) and
                 strict_json(t['task_input'].encode('utf-8'))==task_in)
            if tid==task_id:
                if staged:
                    need(all(x['status']=='completed' and match(x['result_ref'],r'background\.transient\.[a-f0-9]{64}') for x in ancestors))
                chosen=(r,t,inp,'request.official.'+digest([oid,base]),group,p['references'],stage if staged else None)
            prior=t;ancestors.append(t)
    need(chosen is not None)
    return chosen


def validate_references(anchor,references):
    need(match(anchor,HASH) and type(references)is dict and 1<=len(references)<=2 and
         set(references)<=set(BACKGROUND_KEYS) and all(match(s,HASH) for s in references.values()) and
         len(set(references.values()))==len(references))


@contextmanager
def exact_claim(planner,claim,graph):
    need(keys(claim,CLAIM) and claim['projectId']=='binari' and match(claim['officialRequestId'],OFFICIAL) and
         match(claim['taskId'],r'workflow\.task\.[a-f0-9]{64}') and match(claim['payloadSha256'],HASH) and
         type(claim['claimStamp'])is int and 0<claim['claimStamp']<=SAFE_INT)
    oid=claim['officialRequestId']
    with planner.snapshot() as db:
        r,t,inp=graph(db,oid)
        need(r['reason'] is None and r['payload_sha256']==claim['payloadSha256'] and t['task_id']==claim['taskId'] and
             t['status']=='running' and t['result_ref'] is None and t['updated_at']==claim['claimStamp'] and
             0<=r['registered_at']<=claim['claimStamp'])
    yield oid,inp


class WorkflowCinematicSequence(WorkflowCinematic):
    def __init__(self,planner,*,writer_factory=None,readiness=None,upscale_readiness=None):
        super().__init__(planner,writer_factory=writer_factory,readiness=readiness or (lambda:renderer_ready(
            os.environ.get('WORKFLOW_CINEMATIC_SEQUENCE_ANIMATION_READY_FILE',READY_FILE),schema=READY_SCHEMA)))
        self.upscale_readiness=upscale_readiness or (lambda:renderer_ready(
            os.environ.get('WORKFLOW_CINEMATIC_SEQUENCE_UPSCALE_READY_FILE',UPSCALE_READY_FILE),
            schema=UPSCALE_READY_SCHEMA,provider=UPSCALE_PROVIDER))
    def capabilities(self):
        with self.writer_factory() as tx:
            caps=tx.capabilities()
            return (type(caps)is dict and caps.get('namespace')=='canonical-files/binari/cinematics/' and
                    caps.get('workflowCinematicSequenceV1') is True)
    def ready(self):
        if self.readiness() is not True:return False
        with self.planner.snapshot():pass
        return self.capabilities()
    def seq_call(self,path,body,*,missing=False):
        need(path in ('','/frame','/result','/upscale-input'))
        with self.writer_factory() as tx:
            r=tx.call('POST',WRITER+path,body,missing=missing)
        if r is None:raise FileNotFoundError('cinematic sequence not found')
        return r
    def background_ready(self):
        if not self.ready():return False
        with self.writer_factory() as tx:
            caps=tx.capabilities()
            return type(caps)is dict and caps.get('workflowBackgroundAnimationV1') is True

    def background_call(self,suffix,packet):
        with self.writer_factory() as tx:
            r=tx.call('POST',BACKGROUND_WRITER+suffix,packet,missing=True)
        if r is None:raise FileNotFoundError('background reference not found')
        return r

    def background_status(self,p):
        fields=('backgroundSha256','references')
        native=keys(p,(*fields,'schemaVersion','nativeShort')) and p['nativeShort'] is True
        v3=native or keys(p,(*fields,'schemaVersion'))
        split=v3 and p['schemaVersion']==BACKGROUND_SPLIT_SCHEMA
        need(keys(p,fields) or v3 and p['schemaVersion'] in (BACKGROUND_SPIRITUAL_SCHEMA,BACKGROUND_SPLIT_SCHEMA))
        anchor=p['backgroundSha256'];refs=p['references'];validate_references(anchor,refs)
        identity=self.background_call('/identity',{'sourceSha256':anchor})
        title=identity['title']
        if split:
            parent=identity.get('parentRequestId')
            need(identity.get('schemaVersion')=='ngs.background-source-result.v2' and identity.get('variant')=='original' and
                 identity.get('title','').endswith(' · 비영안') and identity.get('sha256')==anchor and
                 (identity['width'],identity['height'])==QHD and match(parent,OFFICIAL) and len(refs)==1 and
                 identity.get('officialRequestId')=='request.official.'+digest([parent,'background_original']))
            variant,source=next(iter(refs.items()))
            if variant=='normal':need(source==anchor)
            else:
                need(variant=='spiritual')
                linked=self.background_call('/identity',{'sourceSha256':source})
                need(linked.get('schemaVersion')=='ngs.background-source-result.v2' and linked.get('variant')=='spiritual' and
                     linked.get('parentRequestId')==parent and linked.get('sourceSha256')==anchor and linked.get('sha256')==source and
                     linked.get('officialRequestId')=='request.official.'+digest([parent,'background_spiritual']) and
                     linked.get('title')==title.removesuffix(' · 비영안')+' · 영적 시야' and (linked['width'],linked['height'])==QHD)
            return {'ok':True}
        if v3:need(identity.get('schemaVersion')=='ngs.background-source-result.v2')
        if identity.get('schemaVersion')=='ngs.background-source-result.v2':
            parent=identity.get('parentRequestId')
            need(not native or (identity['width'],identity['height'])==QHD)
            need(identity.get('variant') in ('spiritual','pixel') and identity.get('sha256')==anchor and
                 match(parent,OFFICIAL) and set(refs)<={'spiritual','pixel'})
            for variant,source in refs.items():
                if source==anchor:linked=identity
                else:linked=self.background_call('/identity',{'sourceSha256':source})
                need(not native or (linked['width'],linked['height'])==QHD)
                need(linked.get('schemaVersion')=='ngs.background-source-result.v2' and linked.get('parentRequestId')==parent and
                     linked.get('variant')==variant and linked.get('sha256')==source)
            return {'ok':True}
        need('spiritual' not in refs)
        if title.endswith(' · 픽셀 보정'):
            original_id='request.official.'+digest([identity['officialRequestId'],'background_cinematic_source'])
            if 'cinematic' in refs:
                original=self.background_call('/result',{'officialRequestId':original_id})
                need(original['sha256']==refs['cinematic'] and original['title']==title.removesuffix(' · 픽셀 보정')+' · 시네마틱 원본')
            if 'pixel' in refs:need(anchor==refs['pixel'])
        else:
            # Legacy standalone backgrounds may be animated; never accept the intermediate output.
            need(not title.endswith(' · 픽셀 생성본') and refs=={'cinematic':anchor})
        return {'ok':True}

    @contextmanager
    def render_claim(self,claim):
        need(keys(claim,CLAIM) and claim['projectId']=='binari' and match(claim['officialRequestId'],OFFICIAL) and
             match(claim['taskId'],r'workflow\.task\.[a-f0-9]{64}') and match(claim['payloadSha256'],HASH) and
             type(claim['claimStamp'])is int and 0<claim['claimStamp']<=SAFE_INT)
        oid=claim['officialRequestId']
        with self.planner.snapshot() as db:
            run=db.execute('SELECT request_type FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
            if run is not None and run['request_type']==BACKGROUND_TYPE:
                r,t,inp,save_id,group,refs,stage=background_graph(db,oid,claim['taskId'])
            else:
                r,t,inp=sequence_graph(db,oid);save_id=oid;group=None;refs=None;stage=None
            need(r['reason'] is None and r['payload_sha256']==claim['payloadSha256'] and t['task_id']==claim['taskId'] and
                 t['status']=='running' and t['result_ref'] is None and t['updated_at']==claim['claimStamp'] and
                 0<=r['registered_at']<=claim['claimStamp'])
        if group is not None and r['schema_version'] in (BACKGROUND_SPIRITUAL_SCHEMA,BACKGROUND_SPLIT_SCHEMA):
            # Check anchor and selected own stage before either input reading or a final write.
            # Pixel-only v3 cannot be smuggled through the legacy title-based branch.
            self.background_status({'backgroundSha256':group['backgroundSha256'],'references':refs,'schemaVersion':r['schema_version'],
                                    **({'nativeShort':True} if native_short_background(inp['playback']) else {})})
        yield save_id,inp,group,refs,stage

    def upscale_ready(self):
        # Shared replicas must support derivative manifests before allowing writes.
        if os.environ.get('WORKFLOW_CINEMATIC_SEQUENCE_UPSCALE')=='0' or self.upscale_readiness() is not True or not self.ready():return False
        with self.writer_factory() as tx:return tx.capabilities().get('workflowCinematicUpscaleV1') is True

    def background_upscale_ready(self):
        if not self.upscale_ready():return False
        with self.writer_factory() as tx:return tx.capabilities().get('workflowBackgroundAnimationUpscaleV1') is True

    def upscale_source(self,inp,background=False):
        source=self.seq_call('/upscale-input',{'sequenceId':inp['sequenceId'],'expectedRevision':inp['expectedRevision'],**({'background':True} if background else {})},missing=True)
        need(keys(source,('manifest','playback')) and source['playback']==inp['playback'])
        m=source['manifest']
        group=m.get('group') if background else None
        if background:need(type(group)is dict and m['width']*9==m['height']*16 and 'sourceSequenceId' not in m.get('upscale',{}))
        verify_manifest(m,inp['sequenceId'],{'sourceSha256':inp['sourceSha256'],'playback':m['playback'],**({'title':m['title']} if 'title' in m else {})},group=group)
        return m

    def upscale_operate(self,op,packet,background=False):
        need(os.environ.get('WORKFLOW_CINEMATIC_SEQUENCE_UPSCALE')!='0' and op in ('read','upscale-input-frame','frame','publish') and
             keys(packet,('claim','index') if op=='upscale-input-frame' else ('claim','frame') if op=='frame'
                  else ('claim','manifest') if op=='publish' else ('claim',)))
        c=packet['claim']
        with exact_claim(self.planner,c,upscale_graph) as (oid,inp), (save_handoff(
                self.planner,c,continuation=True,require_reservation=True) if op in ('frame','publish') else nullcontext()) as reservation:
            if op=='read':return {'input':inp,'original':self.upscale_source(inp,background)}
            if op=='upscale-input-frame':
                i=packet['index'];need(type(i)is int and 0<=i<CINEMATIC_COUNT)
                if not background:need(i<self.upscale_source(inp,False)['frameCount'])
                else:need(i<COUNT)
                return self.seq_call('/upscale-input',{'sequenceId':inp['sequenceId'],'expectedRevision':inp['expectedRevision'],'index':i,**({'background':True} if background else {})},missing=True)
            if op=='frame':
                f=packet['frame']
                need(keys(f,('index','sha256','bytes','base64')) and type(f['base64'])is str and
                     0<len(f['base64'])<=4*(((QHD_FRAME if background else MAX_FRAME)+2)//3))
                frame_meta({k:v for k,v in f.items() if k!='base64'},qhd=background)
                out=self.seq_call('/frame',{'officialRequestId':oid,'frame':f,'claimStamp':c['claimStamp']})
                need(out=={'ok':True,'index':f['index'],'sha256':f['sha256']})
                return out
            original=self.upscale_source(inp,background)
            manifest=packet['manifest']
            if background:background_derive_manifest(manifest,oid,inp,manifest.get('group'),original)
            else:verify_manifest(manifest,oid,inp,original=original)
            need(self.seq_call('',{'manifest':manifest,'claimStamp':c['claimStamp'],'expectedRevision':inp['expectedRevision']})==manifest)
            reservation.complete(ref(oid))
            return {'ok':True,'resultRef':ref(oid)}

    def operate(self,op,packet):
        if op=='background-status':return self.background_status(packet)
        if op=='source-status':return self.source_status(packet)
        if op=='result':return self.result(packet)
        c=packet.get('claim') if isinstance(packet,dict) else None
        if type(c)is dict and match(c.get('officialRequestId'),OFFICIAL):
            with self.planner.snapshot() as db:
                r=db.execute('SELECT request_type FROM workflow_runs WHERE official_request_id=?',(c['officialRequestId'],)).fetchone()
            if r is not None and r['request_type'] in (UPSCALE_TYPE,BACKGROUND_UPSCALE_TYPE):return self.upscale_operate(op,packet,r['request_type']==BACKGROUND_UPSCALE_TYPE)
        need(op in ('read','asset','frame','publish') and keys(packet,
             ('claim','frame') if op=='frame' else ('claim','manifest') if op=='publish' else ('claim',)))
        with self.render_claim(packet['claim']) as (oid,inp,group,refs,stage), optionally_save(
                self.planner,packet['claim'],op in ('frame','publish'),continuation=True):
            if stage is not None and op in ('frame','publish'):need(stage=='publish')
            if op=='read':
                if group is None:self.source_status({'sourceSha256':inp['sourceSha256']})
                elif group['variant']!='normal' and group['variant']!='spiritual':self.background_status({'backgroundSha256':group['backgroundSha256'],
                    'references':{group['variant']:inp['sourceSha256']} if stage is not None else refs})
                return inp
            if op=='asset':
                if group is None:return self.asset_bytes(inp['sourceSha256'])
                row=self.background_call('/asset',{'sourceSha256':inp['sourceSha256']})
                need(row['sourceSha256']==inp['sourceSha256'] and type(row['base64'])is str and
                     len(row['base64'])<=4*((QHD_FRAME+2)//3))
                raw=base64.b64decode(row['base64'],validate=True)
                need(raw.startswith(b'\x89PNG\r\n\x1a\n') and len(raw)<=QHD_FRAME and
                     sha256(raw).hexdigest()==inp['sourceSha256'])
                return raw
            if op=='frame':
                f=packet['frame'];qhd=group is not None and (short_background(inp['playback']) or native_short_background(inp['playback']))
                need(keys(f,('index','sha256','bytes','base64')) and type(f['base64'])is str and
                     0<len(f['base64'])<=4*(((QHD_FRAME if qhd else MAX_FRAME)+2)//3))
                frame_meta({k:v for k,v in f.items() if k!='base64'},qhd=qhd)
                out=self.seq_call('/frame',{'officialRequestId':oid,'frame':f})
                need(out=={'ok':True,'index':f['index'],'sha256':f['sha256']})
                return out
            manifest=packet['manifest'];verify_manifest(manifest,oid,inp,group,native81=group is None and 'title' in inp and inp['playback']['durationFrames']==CINEMATIC_COUNT)
            if group is not None:
                need('upscale' in manifest and (group['variant']!='pixel' or 'pixelCorrection' in manifest['upscale']))
            if group is not None and group['variant'] not in ('normal','spiritual'):self.background_status({'backgroundSha256':group['backgroundSha256'],
                'references':{group['variant']:inp['sourceSha256']}})
            need(self.seq_call('',{'manifest':manifest})==manifest)
            return {'ok':True,'resultRef':ref(oid)}
    def result(self,packet):
        if keys(packet,('officialRequestId','group')):
            group=packet['group']
            need(keys(group,('requestId','variant','backgroundSha256')) and match(group['requestId'],OFFICIAL) and
                 type(group['variant'])is str and group['variant'] in BACKGROUND_KEYS and match(group['backgroundSha256'],HASH))
            with self.planner.snapshot() as db:
                run=db.execute('SELECT schema_version FROM workflow_runs WHERE official_request_id=?',(group['requestId'],)).fetchone()
                need(run is not None)
                key=BACKGROUND_KEYS[group['variant']]+('_publish' if run['schema_version'] in (BACKGROUND_STAGE_SCHEMA,BACKGROUND_SPIRITUAL_SCHEMA,BACKGROUND_SPLIT_SCHEMA) else '')
                tid='workflow.task.'+digest([group['requestId'],key])
                _,task,inp,oid,expected,_,_=background_graph(db,group['requestId'],tid)
                need(group==expected and packet['officialRequestId']==oid and task['status']=='completed' and task['result_ref']==ref(oid))
            m=self.seq_call('/result',{'officialRequestId':oid},missing=True)
            verify_manifest(m,oid,inp,group)
            return {'ok':True,'resultRef':ref(oid),'manifest':m}
        need(keys(packet,('officialRequestId',)) and match(packet['officialRequestId'],OFFICIAL))
        oid=packet['officialRequestId']
        with self.planner.snapshot() as db:
            r=db.execute('SELECT request_type,schema_version FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
            derived=r is not None and r['request_type'] in (UPSCALE_TYPE,BACKGROUND_UPSCALE_TYPE)
            background=derived and r['request_type']==BACKGROUND_UPSCALE_TYPE
            _,t,inp=(upscale_graph if derived else sequence_graph)(db,oid)
            need(t['status']=='completed' and t['result_ref']==ref(oid))
        m=self.seq_call('/result',packet,missing=True)
        # The original was verified at publication. Do not invalidate an already
        # published derivative if the user edits the original's playback later.
        u=m.get('upscale',{})
        original={'officialRequestId':inp['sequenceId'],'width':u.get('sourceWidth'),'height':u.get('sourceHeight'),'masterFps':m.get('masterFps'),'frameCount':m.get('frameCount')} if derived else None
        if background:background_derive_manifest(m,oid,inp,m.get('group'))
        else:verify_manifest(m,oid,inp,original=original,stored_derivative=derived,native81=None if derived else r['schema_version']==NATIVE_81_SCHEMA)
        return {'ok':True,'resultRef':ref(oid),'manifest':m}


def serve(handler):
    ready=(PATH+'/upscale','workflow.cinematic-sequence-upscale.v1','upscale_ready') if urlsplit(handler.path).path==PATH+'/upscale' else (PATH+'/background-status','workflow.background-animation-write.v1')
    if urlsplit(handler.path).path==PATH+'/background-upscale':
        ready=(PATH+'/background-upscale','workflow.background-animation-upscale.v1','background_upscale_ready')
    return serve_cinematic(handler,attribute='workflow_cinematic_sequence',path=PATH,capability=CAPABILITY,
                           body_limits={PATH:64*1024,PATH+'/frame':24*1024*1024},
                           additional_ready=ready)
