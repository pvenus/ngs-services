"""One claim-bound deterministic File worker render and Filex motion preset publication."""
import base64
import binascii
from contextlib import contextmanager
import json
import math
import os
import stat
from pathlib import Path
import re
import subprocess
import tempfile

from .filex_read import canonical, digest
from .motion_presets import DIRECTION_ORDER, PREFIX, MotionPresets, validate
from .workflow_delete_claim import ClaimDenied, PrivatePlannerClaim
from .filex_cas_transport import FilexCASTransport
from .filex_writer_binding import scope_config
from .workflow_framework import Route
from .workflow_motion_2d import FFProbe, FFPROBE, OFFICIAL, CLAIM, HASH, require, match, sha, task_id
from .workflow_save_reservation import save_handoff

PATH='/v1/workflow/motion-preset-fbx'
KIND='motion-preset.generate'
SCHEMA='ngs.motion-preset-generate'
KEY='motion_preset_generate'
MAX_FBX=768*1024
MAX_CLIP=2*1024*1024
INPUT_KEYS=('fbxSha256','label','posePreset','presetId')
CLIP_KEYS={'base64','sha256'}
PRESET_ID=re.compile(r'[a-z][a-z0-9-]{1,63}')

def decode(raw, max_size, expected):
    require(type(raw)is str and len(raw)<=4*((max_size+2)//3) and match(expected,HASH))
    try: data=base64.b64decode(raw,validate=True)
    except binascii.Error: raise ValueError('MOTION_FBX_BASE64_INVALID') from None
    require(12<len(data)<=max_size and sha(data)==expected and base64.b64encode(data).decode()==raw)
    return data

def request_binding(p):
    require(type(p)is dict and set(p)==set(INPUT_KEYS)|{'schemaVersion','projectId','fbxBase64'}
            and p['schemaVersion']==SCHEMA and p['projectId']=='binari'
            and match(p['presetId'],PRESET_ID) and p['presetId'] not in ('meta','assets','presets')
            and p['posePreset'] in ('idle','combat','representative')
            and type(p['label'])is str and 1<=len(p['label'])<=120
            and not re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff\u2028\u2029]',p['label']))
    require(decode(p['fbxBase64'],MAX_FBX,p['fbxSha256']).startswith(b'Kaydara FBX Binary  \x00\x1a\x00'))
    return {k:p[k] for k in INPUT_KEYS}

def verified_fbx_claim(db,claim):
    require(type(claim)is dict and set(claim)==CLAIM and match(claim['officialRequestId'],OFFICIAL) and
            claim['projectId']=='binari' and match(claim['payloadSha256'],HASH) and
            type(claim['claimStamp'])is int and claim['claimStamp']>0)
    oid=claim['officialRequestId']
    require(claim['taskId']==task_id(oid,KEY))
    r=db.execute('''SELECT payload,registered_at FROM workflow_runs
        WHERE official_request_id=? AND project_id='binari' AND request_type=? AND schema_version=?
        AND reason IS NULL AND state='planned' AND payload_sha256=?''',
        (oid,KIND,SCHEMA,claim['payloadSha256'])).fetchone()
    rows=db.execute('''SELECT task_id,task_input FROM workflow_tasks WHERE official_request_id=? AND
        task_key=? AND worker_type='file' AND task_type=? AND status='running' AND updated_at=?
        AND result_ref IS NULL AND depends_on_task_id IS NULL LIMIT 2''',
        (oid,KEY,KIND,claim['claimStamp'])).fetchall()
    if r is None or len(rows)!=1 or rows[0]['task_id']!=claim['taskId'] or not 0<=r['registered_at']<=claim['claimStamp']:
        raise ClaimDenied('MOTION_FBX_CLAIM')
    p=json.loads(r['payload'])
    require(canonical(p).decode()==r['payload'] and digest(p)==claim['payloadSha256'] and
            canonical(request_binding(p)).decode()==rows[0]['task_input'])
    require(db.execute('SELECT count(*) FROM workflow_tasks WHERE official_request_id=?',(oid,)).fetchone()[0]==1)
    return p

def output_rows(clips,probe):
    require(type(clips)is dict and set(clips)==set(DIRECTION_ORDER))
    rows=[];assets={};timing=None
    with tempfile.TemporaryDirectory(prefix='ngs-motion-fbx-probe-') as scratch:
        for d in DIRECTION_ORDER:
            clip=clips[d];require(type(clip)is dict and set(clip)==CLIP_KEYS)
            raw=decode(clip['base64'],MAX_CLIP,clip['sha256'])
            require(raw[4:8]==b'ftyp')
            path=Path(scratch)/(d+'.mp4');path.write_bytes(raw)
            try:info=probe(path)
            except subprocess.SubprocessError:raise ValueError('MOTION_FBX_VIDEO_PROBE_FAILED') from None
            require(type(info['frames'])is int and 2<=info['frames']<=240 and 0<info['fps']<=30 and
                    0<info['duration']<=10.01 and math.isclose(info['duration'],info['frames']/info['fps'],abs_tol=.01) and
                    all(type(info[k])is int and 2<=info[k]<=1024 and info[k]%2==0 for k in ('width','height')))
            # MP4 edit lists may round duration to the container's millisecond clock.
            # Use identical decoded frame count/rate/geometry, not exact edit-list decimals.
            proof=tuple(info[k] for k in ('frames','fps','width','height'))
            if timing is None:timing=proof
            require(timing==proof)
            aid=clip['sha256']+'.mp4';assets[aid]=clip['base64']
            rows.append({'direction':d,'assetId':aid,'sha256':clip['sha256'],'bytes':len(raw),
                         'frameCount':info['frames'],'fps':info['fps'],'durationSeconds':info['frames']/info['fps'],
                         'width':info['width'],'height':info['height'],'cycleCount':1})
    return rows,assets

def preset_body(p,rows):
    return validate({'schemaVersion':'ngs.motion-preset.v1','presetId':p['presetId'],'label':p['label'],
      'posePreset':p['posePreset'],'policy':{
        'framingPolicy':{'schemaVersion':'ngs.animation-motion-safe-frame.v1','maxHeightRatio':.9,
                         'maxWidthRatio':.9,'offsetY':0,'allowUpscale':False},
        'equipmentPolicy':{'heldItems':'','weaponState':'','excludedItems':[]},
        'motionInstruction':'Follow the supplied motion clip for one cycle. Preserve timing and camera-facing direction.'},
      'directions':rows})

class MotionFbx:
    def __init__(self,motion,planner,probe=None):
        self.motion,self.planner,self.probe=motion,planner,probe
    def ready(self):
        return self.motion is not None and self.planner is not None and self.probe is not None
    @contextmanager
    def authorized(self,claim):
        with self.planner.snapshot() as db:
            p=verified_fbx_claim(db,claim)
        yield p
    def read(self,body):
        require(type(body)is dict and set(body)=={'claim'})
        claim=body['claim']
        with self.authorized(claim) as p:
            key='presets/'+p['presetId']+'.json'
            document=self.motion.snapshot()['documents'].get(key)
            if document is None:return {'fbxBase64':p['fbxBase64'],'fbxSha256':p['fbxSha256']}
            with self.motion.factory() as connection:
                receipt=connection.receipt(claim['officialRequestId'])
            if receipt is None:return {'presetExists':True}
            require(receipt.get('status')=='committed' and
                    receipt.get('inputHash')==digest([KIND,claim['payloadSha256']]) and
                    receipt.get('hashes')=={PREFIX+key:digest(document)})
            with save_handoff(self.planner,claim,require_reservation=True) as reservation:
                ref=PREFIX+key;reservation.complete(ref)
            return {'ok':True,'resultRef':ref}
    def publish(self,body):
        require(type(body)is dict and set(body)=={'claim','clips'})
        claim=body['claim']
        with self.authorized(claim) as p:
            rows,assets=output_rows(body['clips'],self.probe)
            doc=preset_body(p,rows)
            ref=PREFIX+'presets/'+p['presetId']+'.json'
            with save_handoff(self.planner,claim,require_reservation=True) as reservation:
                def guard():return self.authorized(claim)
                self.motion.register({'requestId':claim['officialRequestId'],'expectedHash':None,'preset':doc,'assets':assets},
                    guarded_commit=guard,input_hash=digest([KIND,claim['payloadSha256']]))
                reservation.complete(ref)
        return {'ok':True,'resultRef':ref}

WORKFLOW_ROUTES=(
    ((PATH,),Route('workflow_motion_fbx','GET','MOTION_FBX',ready_response=lambda ready:{'enabled':ready})),
    ((PATH+'/read',),Route('workflow_motion_fbx','POST','MOTION_FBX',limit=4096,action=MotionFbx.read)),
    ((PATH+'/publish',),Route('workflow_motion_fbx','POST','MOTION_FBX',limit=8*4*((MAX_CLIP+2)//3)+8192,action=MotionFbx.publish)),
)

def configured(planner,host):
    if host!='127.0.0.1' or not isinstance(planner,PrivatePlannerClaim):return None
    try:
        st=FFPROBE.resolve(strict=True).lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_uid in (0,os.getuid()) and st.st_nlink==1 and not st.st_mode&0o022)
        with FilexCASTransport(scope_config('motion')):pass
        motion=MotionPresets(lambda:FilexCASTransport(scope_config('motion')))
        return MotionFbx(motion,planner,FFProbe(FFPROBE,require_h264=True))
    except (OSError,ValueError,KeyError,TypeError):
        return None
