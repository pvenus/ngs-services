"""Exact short sound-effect publication; final state is owned by PDS."""
import base64
import hashlib
import json
import os
import sqlite3
import struct
import tempfile

from .filex_cas_transport import AudioPrewriteRejected
from .filex_read import canonical,digest
from .filex_writer_binding import AUDIO_NAMESPACE
from .workflow_audio import OFFICIAL,SHA,CONTROL,JS_TRIM,match,need,Rejected
from .workflow_delete_claim import ClaimDenied
from .workflow_save_reservation import save_handoff
from .prop_stage_store import _fsync, _read

PATH='/v1/audio/ownership/workflow-effect'
STAGE=PATH+'/stage'
TRIM=PATH+'/trim'
READ=TRIM+'/read'
ROUTES=(PATH,STAGE,TRIM,READ)
TRIM_KEY='audio_effect_trim'
TRIM_KIND='audio.effect.trim'
PROFILE='edge-silence-v1'
RAW_PREFIX='workflow-stage/audio-effect/'
WRITER_PATH='/v1/workflow/audio-effect'
SCHEMA='workflow.audio-effect-write.v1'
KIND='audio.effect.generate'
PAYLOAD='ngs.audio-effect-generate.v1'
KEY='audio_effect_generate'
PREFIX='canonical-files/binari/audio/effect/'
CANONICAL_PREFIX='canonical-files/binari/effect/'

def effect_result_refs(oid):
    return tuple(prefix+oid+'/metadata.json' for prefix in (CANONICAL_PREFIX,PREFIX))
MAX_WAV=4*1024*1024
MAX_BODY=((MAX_WAV+2)//3)*4+8192
REJECT='WORKFLOW_AUDIO_REJECTED_BEFORE_WRITE'
UNKNOWN='WORKFLOW_AUDIO_OUTCOME_UNCONFIRMED'

def payload(p):
    need(type(p) is dict and set(p)=={'schemaVersion','projectId','title','prompt','durationSeconds'}
         and p['schemaVersion']==PAYLOAD and p['projectId']=='binari')
    def valid(v,bound):
        return type(v) is str and 0<len(v)<=bound and bool(v.strip(JS_TRIM)) and v==v.strip(JS_TRIM) and not CONTROL.search(v)
    need(valid(p['prompt'],2000) and valid(p['title'],120) and
         not any(ord(c)<32 or c in '\u2028\u2029' for c in p['title'])
         and type(p['durationSeconds']) in (int,float) and .25<=p['durationSeconds']<=8)
    return p

class AudioEffect:
    def __init__(self,verifier,writer_factory):
        self.verifier,self.writer_factory=verifier,writer_factory

    def capability(self):
        with self.verifier.snapshot():pass
        with self.writer_factory() as writer:
            c=writer.capabilities()
        need(c.get('namespace')==AUDIO_NAMESPACE and c.get('workflowAudioEffectV1') is True)
        return {'enabled':True,'schemaVersion':SCHEMA}

    def selected(self,claim,*,staged=False):
        need(type(claim) is dict and set(claim)=={'officialRequestId','taskId','projectId','payloadSha256','claimStamp'}
             and match(claim['officialRequestId'],OFFICIAL)
             and claim['taskId']=='workflow.task.'+digest([claim['officialRequestId'],KEY])
             and claim['projectId']=='binari' and match(claim['payloadSha256'],SHA)
             and type(claim['claimStamp']) is int and 0<=claim['claimStamp']<=2**53-1)
        with self.verifier.snapshot() as db:
            row=db.execute("""SELECT r.*,t.task_input,t.updated_at AS stamp FROM workflow_tasks t
                JOIN workflow_runs r USING(official_request_id)
                WHERE t.task_id=? AND r.official_request_id=? AND r.state='planned' AND r.reason IS NULL
                AND t.status='running' AND t.result_ref IS NULL AND t.depends_on_task_id IS NULL
                AND t.task_key=? AND t.task_type=? AND t.worker_type='audio'""",
                (claim['taskId'],claim['officialRequestId'],KEY,KIND)).fetchone()
            need(row is not None and row['project_id']=='binari' and row['request_type']==KIND
                 and row['schema_version']==PAYLOAD and row['stamp']==claim['claimStamp']
                 and type(row['registered_at']) is int and 0<=row['registered_at']<=row['stamp']
                 and row['payload_sha256']==claim['payloadSha256'])
            oid=claim['officialRequestId']
            child=db.execute("SELECT * FROM workflow_tasks WHERE official_request_id=? AND task_key=?",(oid,TRIM_KEY)).fetchone()
            if staged:
                need(child is not None and child['task_id']=='workflow.task.'+digest([oid,TRIM_KEY]) and
                     child['worker_type']=='postprocess' and child['task_type']==TRIM_KIND and
                     child['depends_on_task_id']==claim['taskId'] and child['task_input']==canonical({'profile':PROFILE}).decode())
            else:
                need(child is None)
            p=payload(json.loads(row['payload']))
            need(row['payload']==canonical(p).decode() and digest(p)==claim['payloadSha256']
                 and row['task_input']==canonical({'durationSeconds':p['durationSeconds']}).decode())
        return {**{k:claim[k] for k in ('officialRequestId','taskId','projectId','payloadSha256')},
                'kind':'effect','title':p['title'],'durationSeconds':p['durationSeconds']}

    def _stage_file(self,oid,h,*,create=False):
        self.verifier.check_path()
        root=self.verifier.path.parent/'audio-effect-stage'
        if create:root.mkdir(mode=0o700,exist_ok=True)
        st=root.lstat()
        need(root.resolve(strict=True)==root and root.is_dir() and st.st_uid==os.getuid() and st.st_mode&0o777==0o700)
        need(match(oid,OFFICIAL) and match(h,SHA))
        return root/(oid+'.'+h+'.wav')

    def stage(self,body,started):
        need(type(body) is dict and set(body)=={'claim','artifact'})
        claim=body['claim']
        binding=self.selected(claim,staged=True)
        raw,hz,_,frames=decode_pcm(body['artifact'])
        need(abs(frames/hz-binding['durationSeconds'])<=.025)
        h=body['artifact']['sha256'];oid=claim['officialRequestId']
        ref=RAW_PREFIX+oid+'/'+h+'.wav'
        with save_handoff(self.verifier,claim,require_reservation=True) as save:
            started.append(True)
            path=self._stage_file(oid,h,create=True)
            fd,temp=tempfile.mkstemp(prefix='.effect-stage-',dir=path.parent)
            try:
                with os.fdopen(fd,'wb') as stream:
                    stream.write(raw);stream.flush();os.fsync(stream.fileno())
                try:os.link(temp,path,follow_symlinks=False)
                except FileExistsError:need(_read(path,MAX_WAV)==raw)
            finally:
                os.unlink(temp)
            _fsync(path.parent)
            save.complete(ref)
        return {'ok':True,'resultRef':ref}

    def select_trim(self,claim):
        need(type(claim) is dict and set(claim)=={'officialRequestId','taskId','projectId','payloadSha256','claimStamp'}
             and match(claim['officialRequestId'],OFFICIAL) and claim['projectId']=='binari' and match(claim['payloadSha256'],SHA)
             and type(claim['claimStamp']) is int and 1<=claim['claimStamp']<2**53-1)
        oid=claim['officialRequestId'];parent='workflow.task.'+digest([oid,KEY])
        need(claim['taskId']=='workflow.task.'+digest([oid,TRIM_KEY]))
        with self.verifier.snapshot() as db:
            row=db.execute("""SELECT r.*,t.task_input,p.task_input AS parent_input,p.result_ref AS raw_ref
                FROM workflow_tasks t JOIN workflow_runs r USING(official_request_id)
                JOIN workflow_tasks p ON p.task_id=t.depends_on_task_id AND p.official_request_id=t.official_request_id
                WHERE r.official_request_id=? AND r.state='planned' AND r.reason IS NULL
                AND t.task_id=? AND t.status='running' AND t.result_ref IS NULL AND t.updated_at=?
                AND t.task_key=? AND t.task_type=? AND t.worker_type='postprocess'
                AND p.task_id=? AND p.task_key=? AND p.task_type=? AND p.worker_type='audio'
                AND p.depends_on_task_id IS NULL AND p.status='completed'""",
                (oid,claim['taskId'],claim['claimStamp'],TRIM_KEY,TRIM_KIND,parent,KEY,KIND)).fetchone()
            need(row is not None and row['project_id']=='binari' and row['request_type']==KIND and row['schema_version']==PAYLOAD and
                 row['payload_sha256']==claim['payloadSha256'] and row['task_input']==canonical({'profile':PROFILE}).decode())
            p=payload(json.loads(row['payload']))
            need(row['payload']==canonical(p).decode() and digest(p)==claim['payloadSha256'] and
                 row['parent_input']==canonical({'durationSeconds':p['durationSeconds']}).decode())
            prefix=RAW_PREFIX+oid+'/'
            ref=row['raw_ref'];need(type(ref) is str and ref.startswith(prefix) and ref.endswith('.wav'))
            h=ref[len(prefix):-4];need(match(h,SHA))
        raw=_read(self._stage_file(oid,h),MAX_WAV)
        need(hashlib.sha256(raw).hexdigest()==h)
        binding={**{k:claim[k] for k in ('officialRequestId','taskId','projectId','payloadSha256')},
                 'kind':'effect','title':p['title'],'durationSeconds':p['durationSeconds']}
        return raw,h,binding

    def read_trim(self,body):
        need(type(body) is dict and set(body)=={'claim'})
        raw,h,_=self.select_trim(body['claim'])
        return {'mimeType':'audio/wav','sha256':h,'bytes':len(raw),'base64':base64.b64encode(raw).decode('ascii')}

    def publish_trim(self,body,started):
        need(type(body) is dict and set(body)=={'claim','artifact','startFrame','sourceSha256'})
        claim=body['claim']
        original,h,binding=self.select_trim(claim)
        artifact=body['artifact']
        raw,hz,align,frames=decode_pcm(artifact)
        start=body['startFrame']
        # A worker may remove only edge frames. No resampling, normalization or edits of the retained bytes.
        need(body['sourceSha256']==h and type(start) is int and 0<=start and
             original[8:40]==raw[8:40] and 44+(start+frames)*align<=len(original) and
             original[44+start*align:44+(start+frames)*align]==raw[44:])
        for removed in (original[44:44+start*align],original[44+(start+frames)*align:]):
            need(all(abs(sample)<58 for (sample,) in struct.iter_unpack('<h',removed)))
        result_refs=effect_result_refs(binding['officialRequestId'])
        with save_handoff(self.verifier,claim,require_reservation=True) as save:
            started.append(True)
            with self.writer_factory() as writer:
                result=writer.call('POST',WRITER_PATH,{'binding':{**binding,'trimmedDurationSeconds':frames/hz},'artifact':artifact})
            if not any(result=={'ok':True,'resultRef':ref} for ref in result_refs):raise ValueError(UNKNOWN)
            save.complete(result['resultRef'])
        return result

    def publish(self,body,started):
        need(type(body) is dict and set(body)=={'claim','artifact'})
        claim,a=body['claim'],body['artifact']
        binding=self.selected(claim)
        need(type(a) is dict and set(a)=={'mimeType','sha256','bytes','base64'} and a['mimeType']=='audio/wav'
             and match(a['sha256'],SHA) and type(a['bytes']) is int and 44<=a['bytes']<=MAX_WAV
             and type(a['base64']) is str and len(a['base64'])==((a['bytes']+2)//3)*4)
        result_refs=effect_result_refs(binding['officialRequestId'])
        with save_handoff(self.verifier,claim,require_reservation=True) as save:
            started.append(True)
            with self.writer_factory() as writer:
                result=writer.call('POST',WRITER_PATH,{'binding':binding,'artifact':a})
            if not any(result=={'ok':True,'resultRef':ref} for ref in result_refs):raise ValueError(UNKNOWN)
            save.complete(result['resultRef'])
        return result

def decode_pcm(a):
    need(type(a) is dict and set(a)=={'mimeType','sha256','bytes','base64'} and a['mimeType']=='audio/wav'
         and match(a['sha256'],SHA) and type(a['bytes']) is int and 46<=a['bytes']<=MAX_WAV
         and type(a['base64']) is str and len(a['base64'])==((a['bytes']+2)//3)*4)
    try:raw=base64.b64decode(a['base64'],validate=True)
    except (TypeError,ValueError):need(False)
    need(len(raw)==a['bytes'] and hashlib.sha256(raw).hexdigest()==a['sha256'] and
         raw[:4]==b'RIFF' and raw[8:20]==b'WAVEfmt \x10\0\0\0' and raw[36:40]==b'data')
    size,=struct.unpack_from('<I',raw,40)
    codec,channels,hz,bps,align,bits=struct.unpack_from('<HHIIHH',raw,20)
    need(struct.unpack_from('<I',raw,4)[0]==len(raw)-8 and size==len(raw)-44 and codec==1 and
         channels in (1,2) and 8000<=hz<=96000 and bits==16 and align==channels*2 and
         bps==hz*align and size>0 and size%align==0)
    return raw,hz,align,size//align

def serve(handler):
    service=getattr(handler.server,'workflow_audio_effect',None)
    if not isinstance(service,AudioEffect):return handler.respond(404,{'error':'WORKFLOW_AUDIO_EFFECT_DISABLED'})
    if (handler.server.server_address[0]!='127.0.0.1' or handler.client_address[0]!='127.0.0.1'
        or handler.headers.get_all('Host')!=['127.0.0.1:'+str(handler.server.server_port)]
        or handler.headers.get('Origin') is not None or handler.headers.get('Transfer-Encoding') is not None
        or handler.path not in ROUTES or handler.command not in ('GET','POST')):
        return handler.respond(403,{'error':'WORKFLOW_AUDIO_INTERNAL_ONLY'})
    started=[]
    try:
        if handler.command=='GET':
            if handler.path==READ:return handler.respond(405,{'error':REJECT})
            return handler.respond(200,service.capability())
        handler.connection.settimeout(15)
        body=handler.read_json(max_body=8192 if handler.path==READ else MAX_BODY)
        if handler.path==READ:return handler.respond(200,service.read_trim(body))
        perform={PATH:service.publish,STAGE:service.stage,TRIM:service.publish_trim}[handler.path]
        return handler.respond(200,perform(body,started))
    except (Rejected,ClaimDenied,AudioPrewriteRejected):
        return handler.respond(409,{'error':UNKNOWN}) if started else handler.respond(422,{'error':REJECT})
    except (OSError,sqlite3.Error,ValueError,KeyError,TypeError):
        return handler.respond(503,{'error':UNKNOWN})
