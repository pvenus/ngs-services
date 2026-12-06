"""Adaptive background claim binding. Never authorize from worker-supplied paths."""
from hashlib import sha256
import json
import re
from .workflow_framework import strict_json

TYPE='background.layer.decompose'
SCHEMA='ngs.background-layer-decompose.v1'
STAGES=(('source','image'),('plan','image'),('separate','image'),('publish','image'))
def require(ok):
    if not ok:raise ValueError('BACKGROUND_ADAPTIVE_CLAIM_INVALID')
def oid(v):
    return isinstance(v,str) and re.fullmatch(r'request\.official\.[a-f0-9]{64}',v) is not None
def digest(v):
    return sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def hex64(v):
    return isinstance(v,str) and re.fullmatch('[a-f0-9]{64}',v) is not None
def exact(v,fields):
    return type(v) is dict and set(v)==set(fields)
def check_pin(x):
    return (exact(x,('bundleId','officialRequestId','sha256')) and oid(x['officialRequestId']) and hex64(x['sha256']) and
            isinstance(x['bundleId'],str) and re.fullmatch(r'background\.layers\.[a-f0-9]{64}',x['bundleId']))
def stage_key(s):
    return 'background_layer_adaptive_'+s
def checkpoint(bundle,s):
    return 'ngs-private:background-layer-decompose/'+bundle+'/'+s

def bind_adaptive_claim(db,claim):
    require(exact(claim,('officialRequestId','taskId','projectId','payloadSha256','claimStamp')) and
            oid(claim['officialRequestId']) and claim['projectId']=='binari' and hex64(claim['payloadSha256']) and
            type(claim['claimStamp']) is int)
    request=claim['officialRequestId']
    r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(request,)).fetchone()
    require(r is not None and r['state']=='planned' and r['reason'] is None and r['project_id']=='binari' and
            r['request_type']==TYPE and r['schema_version']==SCHEMA and r['payload_sha256']==claim['payloadSha256'] and
            sha256(r['payload'].encode()).hexdigest()==claim['payloadSha256'])
    p=strict_json(r['payload'].encode())
    require(exact(p,('schemaVersion','projectId','title','scene','source')) and
            p['schemaVersion']==SCHEMA and p['projectId']=='binari' and
            type(p['title']) is str and 1<=len(p['title'])<=105 and type(p['scene']) is str and 1<=len(p['scene'])<=1400 and
            (p['source'] is None or check_pin(p['source'])) and digest(p)==claim['payloadSha256'])
    bundle='background.layers.'+digest([TYPE,request])
    rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 5',(request,)).fetchall()
    require(len(rows)==len(STAGES))
    parsed={r['task_key']:r for r in rows}
    require(len(parsed)==len(rows))
    prior=None;found=None
    for i,(stage,role) in enumerate(STAGES):
        key=stage_key(stage)
        tid='workflow.task.'+digest([request,TYPE,key]);t=parsed.get(key)
        expected={'stage':stage,'bundleId':bundle}
        if stage=='source':expected['reuse']=p['source']
        require(t is not None and t['task_id']==tid and t['worker_type']==role and t['task_type']==TYPE+'.'+stage and
                t['depends_on_task_id']==prior and all(t[k] is None for k in t.keys() if k.startswith('depends_on_task_id_')) and
                strict_json(t['task_input'].encode())==expected)
        if tid==claim['taskId']:
            require(t['status']=='running' and t['result_ref'] is None and t['updated_at']==claim['claimStamp'])
            for (prev,_role) in STAGES[:i]:
                a=parsed[stage_key(prev)]
                require(a['status']=='completed' and a['result_ref']==checkpoint(bundle,prev))
            found=dict(requestId=request,bundleId=bundle,stage=stage,brief=p['scene'],title=p['title'],pinned=p['source'],publishedAt=r['registered_at'])
        prior=tid
    require(found is not None)
    return found
