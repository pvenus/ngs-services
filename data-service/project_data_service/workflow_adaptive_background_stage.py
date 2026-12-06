"""Private durable checkpoints behind the adaptive background PDS claim."""
from contextlib import contextmanager
import base64
import os
from pathlib import Path
import re
import stat
import tempfile

from .workflow_adaptive_background_claims import bind_adaptive_claim, checkpoint, digest, exact, hex64, oid, require, TYPE
from .workflow_framework import Artifact, Route, strict_json, require_workflow_entry

SERVICE='workflow_adaptive_backgrounds'
MAX_PNG=16*1024*1024
MAX_PACKAGE=48*1024*1024

def _folder(path):
    path.mkdir(mode=0o700,exist_ok=True)
    st=path.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid==os.getuid() and st.st_mode&0o077==0 and path.resolve()==path)
    return path

def _bytes(p,limit):
    fd=os.open(str(p), os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        st=os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid==os.getuid() and st.st_size<=limit and st.st_nlink==1)
        raw=f.read(limit+1)
    require(len(raw)<=limit)
    return raw

def _encoded(raw):
    return base64.b64encode(raw).decode()

def _decode(text,limit=MAX_PNG):
    require(type(text) is str and len(text)<=4*((limit+2)//3))
    raw=base64.b64decode(text,validate=True)
    require(0<len(raw)<=limit)
    return raw

def _write(path,raw):
    if path.exists():
        require(_bytes(path,len(raw))==raw)
        return
    # Temp file on same volume. Never replace a different checkpoint.
    fd,name=tempfile.mkstemp(prefix='.staging-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as file:
            file.write(raw);file.flush();os.fsync(file.fileno())
        try:os.link(name,path)
        except FileExistsError:pass
    finally:os.unlink(name)
    require(_bytes(path,len(raw))==raw)

def sha(raw):
    from hashlib import sha256
    return sha256(raw).hexdigest()

def _wire(value):
    import json
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()

class AdaptiveCheckpoints:
    def __init__(self,root):
        self.root=_folder(Path(root))
    def dir(self,b):
        require(isinstance(b,str) and re.fullmatch(r'background\.layers\.[0-9a-f]{64}',b) is not None)
        return _folder(self.root/b)
    def stage_meta(self,b,s):
        require(s in ('source','plan','separate','publish'))
        return self.dir(b)/(s+'.json')
    def saved(self,b,s):
        try:return strict_json(_bytes(self.stage_meta(b,s),256*1024))
        except FileNotFoundError:return None
    def png(self,b,key):
        require(hex64(key))
        raw=_bytes(self.dir(b)/(key+'.png'),MAX_PNG)
        require(sha(raw)==key)
        return raw
    def put(self,b,key,raw):
        require(hex64(key) and len(raw)<=MAX_PNG and sha(raw)==key and raw[:8]==b'\x89PNG\r\n\x1a\n')
        _write(self.dir(b)/(key+'.png'),raw)
    def store(self,b,s,value):
        _write(self.stage_meta(b,s),_wire(value))

class WorkflowAdaptiveBackgrounds:
    def __init__(self,planner,checkpoints,*,activation,design,resolver,publish=None):
        self.planner=planner
        self.checkpoints=checkpoints
        self.activation=activation
        self.design=design
        self.resolver=resolver
        self.publish_package=publish
    def ready(self):
        return self.activation() is True and callable(self.publish_package)
    def binding(self,claim):
        require_workflow_entry(SERVICE)
        with self.planner.snapshot() as db:return bind_adaptive_claim(db,claim)
    def read(self,packet):
        require(exact(packet,('claim',)))
        c=self.binding(packet['claim']);b,s=c['bundleId'],c['stage']
        # Freeze the registered concept contents upon the first source read.
        if s=='source':
            src=c.pop('pinned')
            pin=self.design()
            require(exact(pin,('categoryId','sha256','markdown')) and
                    pin['categoryId']=='category.add.f32e8c81a6de299eb8dca2007545cdfc' and
                    sha(pin['markdown'].encode())==pin['sha256'])
            try:existing=strict_json(_bytes(self.checkpoints.dir(b)/'design.json',64*1024))
            except FileNotFoundError:
                _write(self.checkpoints.dir(b)/'design.json',_wire(pin))
                existing=pin
            c['design']=existing
            if src is not None:
                png=self.resolver(src)
                require(sha(png)==src['sha256'] and len(png)<=MAX_PNG)
                c['pinned']={'sha256':src['sha256'],'base64':_encoded(png)}
            return c
        original=self.checkpoints.saved(b,'source')
        require(original is not None)
        sh=original['sourceSha256']
        c['source']=dict(requestId=c['requestId'],stage='source',sha256=sh,base64=_encoded(self.checkpoints.png(b,sh)))
        if s in ('separate','publish'):
            plan=self.checkpoints.saved(b,'plan')
            require(plan is not None and plan['sourceSha256']==sh)
            c['plan']=plan
        return c
    def result(self,packet):
        require_workflow_entry(SERVICE)
        require(exact(packet,('officialRequestId',)) and oid(packet['officialRequestId']))
        rid=packet['officialRequestId'];b='background.layers.'+digest([TYPE,rid])
        row=self.checkpoints.saved(b,'publish')
        if row is None:raise FileNotFoundError('BACKGROUND_ADAPTIVE_NOT_PUBLISHED')
        require(row.get('requestId')==rid and row.get('bundleId')==b)
        return self.receipt(row)
    def reconcile(self,packet):
        require(exact(packet,('claim',)))
        c=self.binding(packet['claim']);b,s=c['bundleId'],c['stage']
        row=self.checkpoints.saved(b,s)
        if row is None:raise FileNotFoundError('BACKGROUND_ADAPTIVE_NOT_STORED')
        require(row['requestId']==c['requestId'] and row['bundleId']==b and row['stage']==s)
        return self.receipt(row)
    @staticmethod
    def receipt(row):
        if row['stage']=='publish':return row['proof']
        return dict(status='stored',officialRequestId=row['requestId'],bundleId=row['bundleId'],stage=row['stage'],
                    sourceSha256=row['sourceSha256'],resultRef=checkpoint(row['bundleId'],row['stage']))
    @contextmanager
    def claim(self,packet):
        require(exact(packet,('claim','artifact')))
        c=self.binding(packet['claim'])
        yield packet['claim'],c
    def prepare(self,packet,c):
        artifact=packet['artifact']
        key=c['stage'];b=c['bundleId'];r=c['requestId']
        require(type(artifact) is dict and artifact.get('requestId')==r and artifact.get('stage')==key)
        stored=dict(requestId=r,bundleId=b,stage=key)
        if key=='source':
            require(exact(artifact,('requestId','stage','sha256','base64')) and hex64(artifact['sha256']))
            sh=artifact['sha256'];raw=_decode(artifact['base64'])
            require(sha(raw)==sh and (c['pinned'] is None or sh==c['pinned']['sha256']))
            return c,{**stored,'sourceSha256':sh},{sh:raw}
        base=self.checkpoints.saved(b,'source')
        require(base is not None)
        sh=base['sourceSha256'];stored['sourceSha256']=sh
        if key=='plan':
            require(exact(artifact,('requestId','stage','sourceSha256','plan')) and artifact['sourceSha256']==sh)
            plan=artifact['plan']
            require(exact(plan,('schemaVersion','originalSha256','parts','groundBoundary')) and
                    plan['schemaVersion']=='ngs.background-layer-semantic-plan.v1' and plan['originalSha256']==sh and
                    type(plan['parts']) is list and 1<=len(plan['parts'])<=24)
            return c,{**stored,'plan':plan},{}
        if key=='separate':
            require(exact(artifact,('requestId','stage','sourceSha256','manifest','files')) and artifact['sourceSha256']==sh)
            manifest=artifact['manifest'];imgs=artifact['files']
            require(type(manifest) is dict and type(manifest.get('assets')) is list and 4<=len(manifest['assets'])<=27 and
                    manifest['assets'][0]['sha256']==sh and type(imgs) is dict)
            keys={a['sha256'] for a in manifest['assets']};require(set(imgs)==keys-{sh})
            payload={k:_decode(v) for k,v in imgs.items()}
            require(sum(map(len,payload.values()))<=MAX_PACKAGE and all(hex64(k) and sha(v)==k for k,v in payload.items()))
            return c,{**stored,'manifest':manifest},payload
        require(key=='publish' and exact(artifact,('requestId','stage','sourceSha256')) and artifact['sourceSha256']==sh)
        bundle=self.checkpoints.saved(b,'separate')
        require(bundle is not None and bundle['sourceSha256']==sh)
        pin=strict_json(_bytes(self.checkpoints.dir(b)/'design.json',64*1024))
        return c,{**stored,'manifest':bundle['manifest'],'masterSha256':pin['sha256']},{}
    def persist(self,prepared):
        c,row,files=prepared
        b,s=c['bundleId'],c['stage']
        for k,raw in files.items():self.checkpoints.put(b,k,raw)
        if s=='publish':
            design=strict_json(_bytes(self.checkpoints.dir(b)/'design.json',64*1024))
            row['proof']=self.publish_package(c,row,design,lambda key:self.checkpoints.png(b,key))
            expected=row['proof']
            require(expected.get('bundleId')==b and expected.get('officialRequestId')==c['requestId'] and
                    expected.get('sourceSha256')==row['sourceSha256'] and expected.get('status')=='published')
        self.checkpoints.store(b,s,row)
        return self.receipt(row)
    def verify(self,prepared,receipt):
        c,_,_=prepared
        require(self.receipt(self.checkpoints.saved(c['bundleId'],c['stage']))==receipt)
        return receipt

PATH='/v1/background-layers/adaptive-workflow'
WRITER='/v1/workflow/background-decomposition/publish'
WORKFLOW_ROUTES=(
    ((PATH+'/readiness',),Route(SERVICE,'GET','BACKGROUND_ADAPTIVE',ready_response=lambda r:{'capability':'workflow.background-layer-decompose.v1','enabled':r})),
    ((PATH+'/read',),Route(SERVICE,'POST','BACKGROUND_ADAPTIVE',limit=16*1024,action=WorkflowAdaptiveBackgrounds.read)),
    ((PATH+'/result',),Route(SERVICE,'POST','BACKGROUND_ADAPTIVE',limit=16*1024,action=WorkflowAdaptiveBackgrounds.result)),
    ((PATH+'/reconcile',),Route(SERVICE,'POST','BACKGROUND_ADAPTIVE',limit=16*1024,action=WorkflowAdaptiveBackgrounds.reconcile)),
    ((PATH+'/publish',),Route(SERVICE,'POST','BACKGROUND_ADAPTIVE',limit=4*((MAX_PACKAGE+2)//3)+256*1024,
        artifact=Artifact(WRITER,WorkflowAdaptiveBackgrounds.claim,WorkflowAdaptiveBackgrounds.prepare,
                          WorkflowAdaptiveBackgrounds.persist,WorkflowAdaptiveBackgrounds.verify))),
)
def publish_with_filex(open_writer,c,row,design,read):
    manifest=row['manifest']
    keys={a['sha256'] for a in manifest['assets']}
    files={k:read(k) for k in keys}
    require(sum(map(len,files.values()))<=MAX_PACKAGE)
    packet=dict(parentId=c['requestId'],title=c['title'],scene=c['brief'],source=c['pinned'],
                layers=manifest['layers'],assets=manifest['assets'],decomposition=manifest['decomposition'],
                masterSha256=row['masterSha256'],publishedAt=c['publishedAt'])
    with open_writer() as t:
        return t.call('POST',WRITER,{'packet':packet,'master':design,
                                    'files':{k:_encoded(raw) for k,raw in files.items()}})
