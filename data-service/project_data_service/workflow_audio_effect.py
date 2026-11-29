"""Exact short sound-effect publication; final state is owned by PDS."""
import json
import sqlite3

from .filex_cas_transport import AudioPrewriteRejected
from .filex_read import canonical,digest
from .filex_writer_binding import AUDIO_NAMESPACE
from .workflow_audio import OFFICIAL,SHA,CONTROL,JS_TRIM,match,need,Rejected
from .workflow_delete_claim import ClaimDenied
from .workflow_save_reservation import save_handoff

PATH='/v1/audio/ownership/workflow-effect'
WRITER_PATH='/v1/workflow/audio-effect'
SCHEMA='workflow.audio-effect-write.v1'
KIND='audio.effect.generate'
PAYLOAD='ngs.audio-effect-generate.v1'
KEY='audio_effect_generate'
PREFIX='canonical-files/binari/audio/effect/'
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

    def selected(self,claim):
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
            p=payload(json.loads(row['payload']))
            need(row['payload']==canonical(p).decode() and digest(p)==claim['payloadSha256']
                 and row['task_input']==canonical({'durationSeconds':p['durationSeconds']}).decode())
        return {**{k:claim[k] for k in ('officialRequestId','taskId','projectId','payloadSha256')},
                'kind':'effect','title':p['title'],'durationSeconds':p['durationSeconds']}

    def publish(self,body,started):
        need(type(body) is dict and set(body)=={'claim','artifact'})
        claim,a=body['claim'],body['artifact']
        binding=self.selected(claim)
        need(type(a) is dict and set(a)=={'mimeType','sha256','bytes','base64'} and a['mimeType']=='audio/wav'
             and match(a['sha256'],SHA) and type(a['bytes']) is int and 44<=a['bytes']<=MAX_WAV
             and type(a['base64']) is str and len(a['base64'])==((a['bytes']+2)//3)*4)
        result_ref=PREFIX+binding['officialRequestId']+'/metadata.json'
        with save_handoff(self.verifier,claim,require_reservation=True) as save:
            started.append(True)
            with self.writer_factory() as writer:
                result=writer.call('POST',WRITER_PATH,{'binding':binding,'artifact':a})
            if result!={'ok':True,'resultRef':result_ref}:raise ValueError(UNKNOWN)
            save.complete(result_ref)
        return result

def serve(handler):
    service=getattr(handler.server,'workflow_audio_effect',None)
    if not isinstance(service,AudioEffect):return handler.respond(404,{'error':'WORKFLOW_AUDIO_EFFECT_DISABLED'})
    if (handler.server.server_address[0]!='127.0.0.1' or handler.client_address[0]!='127.0.0.1'
        or handler.headers.get_all('Host')!=['127.0.0.1:'+str(handler.server.server_port)]
        or handler.headers.get('Origin') is not None or handler.headers.get('Transfer-Encoding') is not None
        or handler.path!=PATH or handler.command not in ('GET','POST')):
        return handler.respond(403,{'error':'WORKFLOW_AUDIO_INTERNAL_ONLY'})
    started=[]
    try:
        if handler.command=='GET':return handler.respond(200,service.capability())
        handler.connection.settimeout(15)
        return handler.respond(200,service.publish(handler.read_json(max_body=MAX_BODY),started))
    except (Rejected,ClaimDenied,AudioPrewriteRejected):
        return handler.respond(409,{'error':UNKNOWN}) if started else handler.respond(422,{'error':REJECT})
    except (OSError,sqlite3.Error,ValueError,KeyError,TypeError):
        return handler.respond(503,{'error':UNKNOWN})
