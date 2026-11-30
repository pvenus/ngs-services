"""Local voice design publication. Only PDS can complete the exact audio task."""
import json
import os
import platform
from pathlib import Path
import stat
import re
import sqlite3
import unicodedata

from .filex_cas_transport import AudioPrewriteRejected
from .filex_read import canonical,digest
from .filex_writer_binding import AUDIO_NAMESPACE
from .workflow_audio import OFFICIAL,SHA,match,need,Rejected
from .workflow_delete_claim import ClaimDenied
from .workflow_save_reservation import save_handoff
from .workflow_audio_effect import decode_pcm,REJECT,UNKNOWN

PATH='/v1/audio/ownership/workflow-tts/voice'
READ=PATH+'/read'
WRITER='/v1/workflow/audio-tts/voice'
ID=r'[A-Za-z0-9][A-Za-z0-9._-]{0,119}'
KIND='audio.tts.voice.generate'
KEY='tts_voice_generate'
SCHEMA='ngs.audio-tts-voice.v1'
CAP='workflow.audio-tts-voice-write.v1'
SAMPLE='쉿, 잠깐. 저 문 너머에서 들었느냐? … 괜찮다. 내 손을 잡아라. 내가 먼저 가마.'

DRAMA_REVISION='2b0c8028998533972e77359cce56b8bf1c5d6d4a'
def voice_enabled(mode, audio_enabled, *, home=None, system=None, machine=None):
    if mode not in ('0','1','auto'):
        raise ValueError('WORKFLOW_TTS_OPT_IN')
    if mode!='auto':
        return mode=='1'
    if not audio_enabled or (system or platform.system())!='Darwin' or (machine or platform.machine())!='arm64':
        return False
    # Owner-prepared offline runtime marker, not a GPU or task availability check.
    root=(home or Path.home())/'Workspaces/Workers/runtime/drama3-tts-voice-design'
    marker=root/'verified.offline'
    try:
        parent=root.lstat()
        st=marker.lstat()
        if (root.resolve()!=root or not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=os.getuid() or
            parent.st_mode&0o077 or not stat.S_ISREG(st.st_mode) or st.st_size!=41 or
            st.st_uid!=os.getuid() or st.st_mode&0o022):
            return False
        with os.fdopen(os.open(marker,os.O_RDONLY|os.O_NOFOLLOW)) as src:
            return src.read(42)==DRAMA_REVISION+'\n'
    except (OSError,UnicodeError):
        return False

def valid_text(v,limit):
    return (type(v) is str and 0<len(v.encode('utf-8'))<=limit and v==v.strip()
            and unicodedata.normalize('NFC',v)==v and not any(ord(c) in (*range(0,9),11,12,*range(14,32),127) for c in v))

CUE=re.compile(r"\[[A-Za-z][A-Za-z ,.'-]{0,94}[A-Za-z.]\] ")
SPEECH=re.compile(r"[가-힣0-9 .,?!…·’'“”„「」]+")
def performance_fields(v):
    need(type(v) is dict and set(v)=={'spokenText','taggedText'} and valid_text(v.get('spokenText'),1100)
         and valid_text(v.get('taggedText'),1800))
    spoken,tagged=v['spokenText'],v['taggedText']
    need(SPEECH.fullmatch(spoken) and re.search('[가-힣]',spoken) and CUE.match(tagged)
         and 1<=len(CUE.findall(tagged))<=6 and CUE.sub('',tagged)==spoken)
    return {'referenceText':spoken,'performanceText':tagged}

class AudioTtsVoice:
    def __init__(self,verifier,writer_factory,npc_reader):
        self.verifier,self.writer_factory,self.npc_reader=verifier,writer_factory,npc_reader

    def capability(self):
        with self.verifier.snapshot():pass
        with self.writer_factory() as writer:
            c=writer.capabilities()
        need(c.get('namespace')==AUDIO_NAMESPACE and c.get('workflowAudioTtsVoiceV1') is True)
        return {'enabled':True,'schemaVersion':CAP}

    def selected(self,c):
        need(type(c) is dict and set(c)=={'officialRequestId','taskId','projectId','payloadSha256','claimStamp'}
             and c['projectId']=='binari' and match(c['officialRequestId'],OFFICIAL) and match(c['payloadSha256'],SHA)
             and type(c['claimStamp']) is int and 0<=c['claimStamp']<2**53
             and c['taskId']=='workflow.task.'+digest([c['officialRequestId'],KEY]))
        with self.verifier.snapshot() as db:
            row=db.execute("""SELECT r.payload,r.registered_at FROM workflow_runs r JOIN workflow_tasks t USING(official_request_id)
                WHERE official_request_id=? AND r.project_id='binari' AND r.state='planned' AND r.reason IS NULL
                AND r.request_type=? AND r.schema_version=? AND r.payload_sha256=?
                AND t.task_id=? AND t.task_key=? AND t.task_type=? AND t.worker_type='audio'
                AND t.status='running' AND t.updated_at=? AND t.result_ref IS NULL AND t.depends_on_task_id IS NULL
                AND t.task_input='{"language":"ko"}' """,(c['officialRequestId'],KIND,SCHEMA,c['payloadSha256'],
                    c['taskId'],KEY,KIND,c['claimStamp'])).fetchone()
            need(row is not None and 0<=row['registered_at']<=c['claimStamp'])
        p=json.loads(row['payload'])
        need(type(p) is dict and set(p)=={'schemaVersion','projectId','npcId','label','voiceDirection'}
             and p['schemaVersion']==SCHEMA and p['projectId']=='binari' and isinstance(p['npcId'],str)
             and re.fullmatch(ID,p['npcId']) and valid_text(p['label'],160)
             and valid_text(p['voiceDirection'],3200) and canonical(p).decode()==row['payload'] and digest(p)==c['payloadSha256'])
        return {**{k:c[k] for k in ('officialRequestId','taskId','projectId','payloadSha256')},
                'title':p['label'],'npcId':p['npcId'],'voiceDirection':p['voiceDirection'],'referenceText':SAMPLE,'language':'ko'}

    def planning(self,npc_id):
        rows=[row for row in self.npc_reader()['characters'] if row.get('id')==npc_id]
        need(len(rows)==1)
        npc=rows[0]
        sections=[row for row in npc.get('planningCategories',[]) if row.get('lifecycleState')!='deleted'
                  and isinstance(row.get('content'),str) and row['content'].strip()]
        need(bool(sections))
        # Prioritise the current overview / identity; omit visual-only pose prompts
        # unless no other usable planning remains.
        relevant=[r for r in sections if not str(r.get('planningRole','')).startswith('portrait.')]
        focus=sorted(relevant or sections,key=lambda r:r.get('planningRole')!='overview')
        def bounded(value, limit):
            clean=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', ' ',value).strip()
            return clean.encode('utf-8')[:limit].decode('utf-8','ignore').strip()
        lines=[]
        for key,label in [('name','이름'),('role','역할'),('occupation','직업'),('behavior','행동'),('publicFace','겉모습')]:
            if isinstance(npc.get(key),str) and (value:=bounded(npc[key],500)):lines.append(label+': '+value)
        lines.extend(bounded(str(r.get('name','')),160)+'\n'+bounded(r['content'],3600) for r in focus[:8])
        excerpt=bounded('\n\n'.join(lines),7600)
        return excerpt,digest({'id':npc_id,'excerpt':excerpt})

    def read(self,body):
        need(type(body) is dict and set(body)=={'claim'})
        binding=self.selected(body['claim'])
        excerpt,sha=self.planning(binding['npcId'])
        return {'npcId':binding['npcId'],'planning':excerpt,'planningSha256':sha}

    def publish(self,body,started):
        need(type(body) is dict and set(body)=={'claim','artifact','planningSha256','performance'})
        c,a=body['claim'],body['artifact'];binding=self.selected(c)
        _,current=self.planning(binding['npcId'])
        need(body['planningSha256']==current)
        binding.update(performance_fields(body['performance']))
        binding['planningSha256']=current
        _,hz,align,frames=decode_pcm(a)
        need(align==2 and .25<=frames/hz<=60)
        expected={'ok':True,'resultRef':'canonical-files/binari/tts/'+c['officialRequestId']+'/metadata.json'}
        with save_handoff(self.verifier,c,require_reservation=True) as save:
            started.append(True)
            with self.writer_factory() as writer:
                result=writer.call('POST',WRITER,{'binding':binding,'artifact':a})
            if result!=expected:raise ValueError(UNKNOWN)
            save.complete(result['resultRef'])
        return result

def serve(handler):
    service=getattr(handler.server,'workflow_audio_tts_voice',None)
    if not isinstance(service,AudioTtsVoice):return handler.respond(404,{'error':'WORKFLOW_AUDIO_TTS_DISABLED'})
    if (handler.server.server_address[0]!='127.0.0.1' or handler.client_address[0]!='127.0.0.1'
        or handler.headers.get_all('Host')!=['127.0.0.1:'+str(handler.server.server_port)]
        or handler.headers.get('Origin') is not None or handler.headers.get('Transfer-Encoding') is not None
        or handler.path not in (PATH,READ) or handler.command not in ('GET','POST')):
        return handler.respond(403,{'error':'WORKFLOW_AUDIO_INTERNAL_ONLY'})
    started=[]
    try:
        if handler.command=='GET':
            if handler.path!=PATH:return handler.respond(405,{'error':REJECT})
            return handler.respond(200,service.capability())
        handler.connection.settimeout(15)
        if handler.path==READ:return handler.respond(200,service.read(handler.read_json(max_body=8192)))
        return handler.respond(200,service.publish(handler.read_json(max_body=5596500),started))
    except (Rejected,ClaimDenied,AudioPrewriteRejected):
        return handler.respond(409,{'error':UNKNOWN}) if started else handler.respond(422,{'error':REJECT})
    except (OSError,sqlite3.Error,ValueError,KeyError,TypeError):
        return handler.respond(503,{'error':UNKNOWN})
