"""Local voice design publication. Only PDS can complete the exact audio task."""
import hashlib
import json
import os
import platform
from pathlib import Path
import stat
import re
import sqlite3
import unicodedata

from .filex_cas_transport import AudioPrewriteRejected
from .filex_read import TTS_GUIDE_BODY,TTS_GUIDE_ID,TTS_GUIDE_INDEX,canonical,digest,concept_guide_marker,read_flat_concept_guide
from .filex_writer_binding import AUDIO_NAMESPACE
from .workflow_audio import OFFICIAL,SHA,match,need,Rejected
from .workflow_delete_claim import ClaimDenied
from .workflow_save_reservation import save_handoff
from .workflow_audio_effect import decode_pcm,REJECT,UNKNOWN

PATH='/v1/audio/ownership/workflow-tts/voice'
READ=PATH+'/read'
WRITER='/v1/workflow/audio-tts/voice'
KIND='audio.tts.voice.generate'
KEY='tts_voice_generate'
ID=r'[A-Za-z0-9][A-Za-z0-9._-]{0,119}'

SCHEMA='ngs.audio-tts-voice.v1'
CAP='workflow.audio-tts-voice-write.v1'

DRAMA_REVISION='2b0c8028998533972e77359cce56b8bf1c5d6d4a'
VOICE_MODELS=('qwen3-tts','voxcpm2')
VOX_REVISION='a7fb80d9056983135a54ca3f71fcc5a637ccddf5'
QWEN_CONFIG_SHA='b91c47798e77e259e6b86987e48d7a5eca8e703205e00afb63fe08ec5251f983'
def voice_enabled(mode,audio_enabled,**platform_options):
    return any(_runtime_enabled(mode,audio_enabled,folder,marker,**platform_options) for folder,marker in (
        ('qwen3-tts-voice-design',QWEN_CONFIG_SHA),('voxcpm2-voice-design',VOX_REVISION)))

def dialogue_enabled(mode,audio_enabled,**platform_options):
    return _runtime_enabled(mode,audio_enabled,'drama3-tts-voice-design',DRAMA_REVISION,**platform_options)

def _runtime_enabled(mode, audio_enabled, folder, marker_value, *, home=None, system=None, machine=None):
    if mode not in ('0','1','auto'):
        raise ValueError('WORKFLOW_TTS_OPT_IN')
    if mode!='auto':
        return mode=='1'
    if not audio_enabled or (system or platform.system())!='Darwin' or (machine or platform.machine())!='arm64':
        return False
    # Owner-prepared offline runtime marker, not a GPU or task availability check.
    root=(home or Path.home())/'Workspaces/Workers/runtime'/folder
    marker=root/'verified.offline'
    try:
        parent=root.lstat()
        st=marker.lstat()
        if (root.resolve()!=root or not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=os.getuid() or
            parent.st_mode&0o077 or not stat.S_ISREG(st.st_mode) or st.st_size!=len(marker_value)+1 or
            st.st_uid!=os.getuid() or st.st_mode&0o022):
            return False
        with os.fdopen(os.open(marker,os.O_RDONLY|os.O_NOFOLLOW)) as src:
            return src.read(len(marker_value)+2)==marker_value+'\n'
    except (OSError,UnicodeError):
        return False

def valid_text(v,limit):
    return (type(v) is str and 0<len(v.encode('utf-8'))<=limit and v==v.strip()
            and unicodedata.normalize('NFC',v)==v and not any(ord(c) in (*range(0,9),11,12,*range(14,32),127) for c in v))

class AudioTtsVoice:
    def __init__(self,verifier,writer_factory):
        self.verifier,self.writer_factory=verifier,writer_factory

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
            row=db.execute("""SELECT r.payload,r.registered_at,t.task_input FROM workflow_runs r JOIN workflow_tasks t USING(official_request_id)
                WHERE official_request_id=? AND r.project_id='binari' AND r.state='planned' AND r.reason IS NULL
                AND r.request_type=? AND r.schema_version=? AND r.payload_sha256=?
                AND t.task_id=? AND t.task_key=? AND t.task_type=? AND t.worker_type='audio'
                AND t.status='running' AND t.updated_at=? AND t.result_ref IS NULL AND t.depends_on_task_id IS NULL
                 """,(c['officialRequestId'],KIND,SCHEMA,c['payloadSha256'],
                    c['taskId'],KEY,KIND,c['claimStamp'])).fetchone()
            need(row is not None and 0<=row['registered_at']<=c['claimStamp'])
        p=json.loads(row['payload'])
        need(type(p) is dict and set(p)=={'schemaVersion','projectId','label','referenceText','voiceDirection','model'}
             and p['model'] in VOICE_MODELS and canonical({'language':'ko','model':p['model']}).decode()==row['task_input']
             and p['schemaVersion']==SCHEMA and p['projectId']=='binari' and valid_text(p['label'],160)
             and valid_text(p['referenceText'],1100) and re.search('[가-힣]',p['referenceText'])
             and valid_text(p['voiceDirection'],3200) and canonical(p).decode()==row['payload'] and digest(p)==c['payloadSha256'])
        return {**{k:c[k] for k in ('officialRequestId','taskId','projectId','payloadSha256')},
                'title':p['label'],'voiceDirection':p['voiceDirection'],'referenceText':p['referenceText'],'language':'ko','model':p['model']}

    def read(self,body):
        need(type(body) is dict and set(body)=={'claim'})
        binding=self.selected(body['claim'])
        return {k:binding[k] for k in ('title','voiceDirection','referenceText','model')}

    def publish(self,body,started):
        need(type(body) is dict and set(body)=={'claim','artifact'})
        c,a=body['claim'],body['artifact'];binding=self.selected(c)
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

DIALOGUE_PATH='/v1/audio/ownership/workflow-tts/dialogue'
DIALOGUE_READ=DIALOGUE_PATH+'/read'
DIALOGUE_ASSET=DIALOGUE_PATH+'/asset'
DIALOGUE_WRITER='/v1/workflow/audio-tts/dialogue'
DIALOGUE_KIND='audio.tts.dialogue.generate'
DIALOGUE_KEY='tts_dialogue_generate'
DIALOGUE_SCHEMA='ngs.audio-tts-dialogue.v1'
DIALOGUE_CAP='workflow.audio-tts-dialogue-write.v2'
DIRECTION_CUE=re.compile(r"[A-Za-z][A-Za-z ,.'-]{0,94}[A-Za-z.]")

def line_text(v):
    return valid_text(v,3200) and '[' not in v and ']' not in v and '\n' not in v and '\r' not in v and '\t' not in v

EXACT_CUE_PREFIX='큐시트: '
INLINE_TAG=re.compile(r'(?<!\S)\[([A-Za-z]+(?:[ -][A-Za-z]+){0,3})\] ')

def checked_inline(text,tagged):
    need(type(tagged) is str and len(tagged.encode())<=16384)
    tags=INLINE_TAG.findall(tagged)
    need(len(tags)>=1 and all(len(t)<=32 for t in tags) and INLINE_TAG.sub('',tagged)==text)
    return tags[0]

class AudioTtsDialogue:
    def __init__(self,verifier,writer_factory,source_reader):
        self.verifier,self.writer_factory,self.source_reader=verifier,writer_factory,source_reader

    def capability(self):
        with self.verifier.snapshot():pass
        with self.writer_factory() as writer:
            c=writer.capabilities()
        need(c.get('namespace')==AUDIO_NAMESPACE and c.get('workflowAudioTtsDialogueV2') is True)
        return {'enabled':True,'schemaVersion':DIALOGUE_CAP}

    def selected(self,c):
        def pin(p):return type(p) is dict and set(p)=={'id','sha256'} and match(p['id'],OFFICIAL) and match(p['sha256'],SHA)
        need(type(c) is dict and set(c)=={'officialRequestId','taskId','projectId','payloadSha256','claimStamp'}
             and c['projectId']=='binari' and match(c['officialRequestId'],OFFICIAL) and match(c['payloadSha256'],SHA)
             and type(c['claimStamp']) is int and 0<=c['claimStamp']<2**53
             and c['taskId']=='workflow.task.'+digest([c['officialRequestId'],DIALOGUE_KEY]))
        with self.verifier.snapshot() as db:
            row=db.execute("""SELECT r.payload,r.registered_at FROM workflow_runs r JOIN workflow_tasks t USING(official_request_id)
             WHERE official_request_id=? AND r.project_id='binari' AND r.state='planned' AND r.reason IS NULL
             AND r.request_type=? AND r.schema_version=? AND r.payload_sha256=?
             AND t.task_id=? AND t.task_key=? AND t.task_type=? AND t.worker_type='audio'
             AND t.status='running' AND t.updated_at=? AND t.result_ref IS NULL AND t.depends_on_task_id IS NULL
             AND t.task_input='{"language":"ko"}' """,(c['officialRequestId'],DIALOGUE_KIND,DIALOGUE_SCHEMA,c['payloadSha256'],
                c['taskId'],DIALOGUE_KEY,DIALOGUE_KIND,c['claimStamp'])).fetchone()
            need(row is not None and 0<=row['registered_at']<=c['claimStamp'])
        p=json.loads(row['payload'])
        fields={'schemaVersion','projectId','actorId','npcId','voice'}
        direct=type(p) is dict and p.get('mode')=='direct'
        extra={'performanceRequest'} if not direct and type(p) is dict and 'performanceRequest' in p else set()
        need(type(p) is dict and set(p)==fields|({'mode','text','direction'} if direct else {'story','lineId','lineTextSha256'}|extra)
             and p['schemaVersion']==DIALOGUE_SCHEMA and p['projectId']=='binari' and match(p['actorId'],OFFICIAL)
             and type(p['npcId']) is str and re.fullmatch(ID,p['npcId']) and pin(p['voice'])
             and canonical(p).decode()==row['payload'] and digest(p)==c['payloadSha256'])
        if direct:
            need(line_text(p['text']) and re.search(r'[가-힣]',p['text']) and (p['direction']=='' or valid_text(p['direction'],16384 if type(p['direction']) is str and p['direction'].startswith(EXACT_CUE_PREFIX) else 3200)))
            if p['direction'].startswith(EXACT_CUE_PREFIX):checked_inline(p['text'],p['direction'][len(EXACT_CUE_PREFIX):])
        else:need(type(p['lineId']) is str and re.fullmatch(ID,p['lineId']) and match(p['lineTextSha256'],SHA) and pin(p['story'])
                  and (not extra or valid_text(p['performanceRequest'],3200)))
        return p

    def source(self,claim,*,asset=False):
        from hashlib import sha256
        from .actor_contract import state as valid_actor
        from .story_contract import read_story_source,state as valid_story
        p=self.selected(claim)
        aid,vid=p['actorId'],p['voice']['id']
        direct=p.get('mode')=='direct'
        try:
            with self.source_reader() as src:
                actor=json.loads(src.get('canonical-files/binari/cinematics/actors/'+aid+'/metadata.json',65536))
                voice=json.loads(src.get('canonical-files/binari/tts/'+vid+'/metadata.json',65536))
                need(valid_actor(actor) and actor['actorId']==aid and actor['settings']['npcId']==p['npcId']
                     and actor['settings']['tts']==p['voice'])
                if direct:
                    text,direction=p['text'],p['direction']; story_context=None
                    title=actor['settings']['name']+' · 직접 입력 대사'
                else:
                    sid=p['story']['id']
                    story,story_raw=read_story_source(src.get,sid,with_metadata=True)
                    need(valid_story(story) and story['storyId']==sid and sha256(story_raw).hexdigest()==p['story']['sha256'])
                    lines=[line for line in story['script']['beats'] if line['id']==p['lineId'] and line['kind']=='dialogue']
                    need(len(lines)==1);line=lines[0]
                    text,direction=line['text'],line['direction']
                    need(line_text(text) and valid_text(direction,12000) and sha256(text.encode()).hexdigest()==p['lineTextSha256'])
                    bindings=[bind for bind in story['bindings']['actors'] if bind['roleId']==line['roleId']]
                    need(bindings==[{'roleId':line['roleId'],'actorId':aid}])
                    story_context={**p['story'],**{k:story[k] for k in ('title','intent','script')}}
                    title=story['title']+' · '+p['lineId']
                # The Actor's exact saved pin authorizes using this project voice.
                # The voice NPC is the provenance, not the Actor's speaking form.
                a=voice.get('audio',{})
                need(voice.get('schemaVersion')=='ngs.audio-tts-voice-result.v1' and voice.get('projectId')=='binari'
                     and voice.get('ttsKind')=='voice' and voice.get('officialRequestId')==vid
                     and valid_text(voice.get('referenceText'),3200) and a.get('path')=='audio.wav'
                     and a.get('mimeType')=='audio/wav' and a.get('sha256')==p['voice']['sha256']
                     and type(a.get('bytes')) is int and 46<=a['bytes']<=4*1024*1024)
                if asset:
                    raw=src.get('canonical-files/binari/tts/'+vid+'/audio.wav',4*1024*1024)
                    need(len(raw)==a['bytes'] and sha256(raw).hexdigest()==a['sha256'])
                    return raw
                title=' '.join(title.split()).encode('utf-8')[:160].decode('utf-8','ignore').strip()
                need(valid_text(title,160))
                return {'text':text,'direction':direction,'referenceText':voice['referenceText'],
                        'referenceBytes':a['bytes'],'title':title,'settings':p,
                        'context':{'selectedBeatId':p.get('lineId'),'story':story_context,
                                   **({'performanceRequest':p['performanceRequest']} if 'performanceRequest' in p else {}),
                                   'voice':{**p['voice'],'actorId':aid,'npcId':p['npcId'],'actorName':actor['settings']['name'],
                                            'characterNotes':actor['characterNotes']}}}
        except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            raise Rejected('tts dialogue pinned source invalid') from exc

    def acting_guide(self):
        try:
            with self.source_reader() as src:
                targets=getattr(src,'concept_targets',{})
                if targets:
                    result=read_flat_concept_guide(src,targets[TTS_GUIDE_ID],None)
                    return {**result,'markdown':result['markdown'].strip()}
                try:
                    index=json.loads(src.get(TTS_GUIDE_INDEX,256*1024))
                except FileNotFoundError:
                    result=read_flat_concept_guide(src,TTS_GUIDE_ID,TTS_GUIDE_BODY)
                    return {**result,'markdown':result['markdown'].strip()}
                summary=concept_guide_marker(src,index,TTS_GUIDE_ID)
                hierarchy=index['document']['hierarchy']
                need(TTS_GUIDE_ID in index['sectionIds'] and TTS_GUIDE_ID not in hierarchy['archivedCategoryIds']
                     and summary.get('mode')=='authored' and summary.get('title')=='TTS 연기 가이드')
                raw=src.get(TTS_GUIDE_BODY,12000)
                digest=hashlib.sha256(raw).hexdigest()
                need(summary['sha256']==digest)
                content=raw.decode('utf-8').strip()
                need(bool(content))
                return {'sha256':digest,'markdown':content}
        except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            raise Rejected('tts acting guide unavailable') from exc

    def read(self,body,*,asset=False):
        guided=not asset and type(body) is dict and set(body)=={'claim','guide'} and body['guide'] is True
        need(guided or type(body) is dict and set(body)=={'claim'})
        base=self.source(body['claim'],asset=asset)
        if asset:return base
        return {**{k:base[k] for k in ('text','direction','referenceText','referenceBytes','context')},
                **({'guide':self.acting_guide()} if guided else {})}

    def publish(self,body,started):
        guided=type(body) is dict and set(body)=={'claim','artifact','performanceText','guideSha256'}
        need(guided or type(body) is dict and set(body)=={'claim','artifact','cue'})
        c,a=body['claim'],body['artifact']
        source=self.source(c);p=source['settings']
        if guided:
            cue=checked_inline(source['text'],body['performanceText'])
            if p.get('mode')=='direct' and source['direction'].startswith(EXACT_CUE_PREFIX):
                need(source['direction'][len(EXACT_CUE_PREFIX):]==body['performanceText'])
            need(body['guideSha256']==self.acting_guide()['sha256'])
        else:
            need(p.get('mode')!='direct' or not source['direction'].startswith(EXACT_CUE_PREFIX))
            cue=body['cue']
            need(type(cue) is str and DIRECTION_CUE.fullmatch(cue))
        _,hz,align,frames=decode_pcm(a)
        need(align==2 and .25<=frames/hz<=60)
        binding={**{k:c[k] for k in ('officialRequestId','taskId','projectId','payloadSha256')},
                 **{k:p[k] for k in ('actorId','npcId','voice')},
                 **({'mode':'direct'} if p.get('mode')=='direct' else {k:p[k] for k in ('story','lineId','lineTextSha256')}),
                 **({'performanceRequest':p['performanceRequest']} if 'performanceRequest' in p else {}),
                 **({k:body[k] for k in ('performanceText','guideSha256')} if guided else {}),
                 'title':source['title'],'spokenText':source['text'],'direction':source['direction'],'cue':cue,'language':'ko'}
        expected={'ok':True,'resultRef':'canonical-files/binari/tts/'+c['officialRequestId']+'/metadata.json'}
        with save_handoff(self.verifier,c,require_reservation=True) as save:
            started.append(True)
            with self.writer_factory() as writer:
                result=writer.call('POST',DIALOGUE_WRITER,{'binding':binding,'artifact':a})
            if result!=expected:raise ValueError(UNKNOWN)
            save.complete(result['resultRef'])
        return result

def serve_dialogue(handler):
    service=getattr(handler.server,'workflow_audio_tts_dialogue',None)
    if not isinstance(service,AudioTtsDialogue):return handler.respond(404,{'error':'WORKFLOW_AUDIO_TTS_DISABLED'})
    if (handler.server.server_address[0]!='127.0.0.1' or handler.client_address[0]!='127.0.0.1'
        or handler.headers.get_all('Host')!=['127.0.0.1:'+str(handler.server.server_port)]
        or handler.headers.get('Origin') is not None or handler.headers.get('Transfer-Encoding') is not None
        or handler.path not in (DIALOGUE_PATH,DIALOGUE_READ,DIALOGUE_ASSET) or handler.command not in ('GET','POST')):
        return handler.respond(403,{'error':'WORKFLOW_AUDIO_INTERNAL_ONLY'})
    started=[]
    try:
        if handler.command=='GET':
            if handler.path!=DIALOGUE_PATH:return handler.respond(405,{'error':REJECT})
            return handler.respond(200,service.capability())
        handler.connection.settimeout(20)
        if handler.path==DIALOGUE_READ:return handler.respond(200,service.read(handler.read_json(max_body=8192)))
        if handler.path==DIALOGUE_ASSET:
            raw=service.read(handler.read_json(max_body=8192),asset=True)
            handler.send_response(200);handler.send_header('Content-Type','audio/wav');handler.send_header('Content-Length',str(len(raw)))
            handler.send_header('Cache-Control','no-store');handler.end_headers();handler.wfile.write(raw)
            return
        return handler.respond(200,service.publish(handler.read_json(max_body=5596500),started))
    except (Rejected,ClaimDenied,AudioPrewriteRejected):
        return handler.respond(409,{'error':UNKNOWN}) if started else handler.respond(422,{'error':REJECT})
    except (OSError,sqlite3.Error,ValueError,KeyError,TypeError):
        return handler.respond(503,{'error':UNKNOWN})
