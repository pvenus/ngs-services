"""Isolated Story TTS readiness, exact source pins, queue claim and Filex publish."""
import hashlib,json,os,sqlite3,subprocess
from contextlib import contextmanager
from urllib.parse import parse_qs,urlsplit
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest import skipUnless
from urllib.request import urlopen
from concept_store import ConceptStore
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.filex_read import FilexRead,TTS_GUIDE_ID,TTS_GUIDE_ROOT,canonical
from project_data_service.http_server import Handler
from project_data_service.workflow_audio_tts import AudioTtsDialogue,DIALOGUE_PATH,DIALOGUE_CAP,checked_inline
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from test_scope_registry import UnifiedFixture
from test_workflow_audio_http import wav
from workflow_audio_store import AudioResult

ROOT=Path(__file__).resolve().parents[1]
oid=lambda ch:'request.official.'+ch*64
sha=lambda raw:hashlib.sha256(raw).hexdigest()

class DialogueFixture(UnifiedFixture):
    @skipUnless(os.environ.get("NGS_TTS_E2E_WORKERS"),"set NGS_TTS_E2E_WORKERS to exact Workers checkout")
    def test_dialogue_exact_pin_lifecycle_and_stale_story(self):
        self.formal(False)
        self.formal(True)
        self.formal(False,direct=True)
        self.formal(False,direct=True,reused=True)
        self.formal(False,guided=True)
        self.formal(False,direct=True,guided=True,exact_cues=True)

    def test_filex_reader_allows_only_the_two_tts_concept_paths(self):
        reader=FilexRead.__new__(FilexRead)
        reader.prefix=''
        reader.call=lambda method,path,limit: parse_qs(urlsplit(path).query)['path'][0]
        allowed=[TTS_GUIDE_ROOT+'meta/content.json',TTS_GUIDE_ROOT+TTS_GUIDE_ID+'/content.md']
        for path in allowed:
            with self.subTest(path=path):self.assertEqual(reader.get(path,12000),path)
        for path in (TTS_GUIDE_ROOT+'other/content.md',TTS_GUIDE_ROOT+TTS_GUIDE_ID+'/extra.md',
                     TTS_GUIDE_ROOT+'meta/other.json',TTS_GUIDE_ROOT+'../concept/meta/content.json'):
            with self.subTest(path=path),self.assertRaisesRegex(ValueError,'FILEX_READ_KEY'):
                reader.get(path,12000)

    def formal(self,stale,direct=False,guided=False,reused=False,exact_cues=False):
        # Stale test runs after a separately pinned successful output; writes
        # should not mutate the prior result or authorize a second identity.
        store=AudioResult(ConceptStore(self.data/'concept'),self.data/'audio',split={n:self.data/n for n in ('bgm','effect','tts')})
        store.migrate_layout()
        db=self.root/('exact.sqlite' if exact_cues else 'reused.sqlite' if reused else 'guided.sqlite' if guided else 'direct.sqlite' if direct else 'stale.sqlite' if stale else 'dialogue.sqlite')
        fixture=self.root/'render.wav'
        source_wav=wav(1.25,24000,amplitude=2048);render=wav(.85,24000,amplitude=1024);fixture.write_bytes(render)
        actor_id,story_id,voice_id,request_id=oid('a'),oid('b'),oid('6' if reused else 'c'),oid('8' if exact_cues else '7' if reused else '9' if guided else 'f' if direct else 'e' if stale else 'd')
        npc='npc.seojin';text='먼저 소리를 들으십시오.';direction='두려움을 누르고 상대를 안심시킨다.'
        exact_performance='[low and round] 그리고, [thoughtful pause] [short and rising] 내 [firmly low] 손을 [softly rising] 잡아라. [gently low] 그러나, [thoughtful pause] [quick and light] 지금은 [firm and falling] 먼저 [low and clipped] 가지 [drawn out] 마라.'
        exact_direction='큐시트: '+exact_performance
        if exact_cues:text='그리고, 내 손을 잡아라. 그러나, 지금은 먼저 가지 마라.'
        reference_text='이리 오너라.'
        voice_pin={'id':voice_id,'sha256':sha(source_wav)}
        actor={'schemaVersion':'ngs.actor-metadata.v1','projectId':'binari','actorId':actor_id,
               'officialRequestId':actor_id,'revision':1,'settings':{'name':'주인공','npcId':npc,'tts':voice_pin,'motions':[]},
               'intent':'대사를 말한다','characterNotes':'침착하다.'}
        story={'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':story_id,'officialRequestId':oid('1'),
               'revision':2,'title':'굿판','intent':'튜토리얼 장면','script':{'roles':[{'id':'lead','label':'주인공','description':'후배를 돕는다.'}],
                'beats':[{'id':'prior','kind':'direction','roleId':None,'text':'','direction':'방울이 울린다.'},
                         {'id':'line-1','kind':'dialogue','roleId':'lead','text':text,'direction':direction},
                         {'id':'after','kind':'dialogue','roleId':'lead','text':'그쪽을 보세요.','direction':'점점 긴박해진다.'}]},
               'bindings':{'actors':[{'roleId':'lead','actorId':actor_id}],'cinematics':[],'tts':[]}}
        # Read through the fixture PDS snapshot but also publish the actual reference
        # to the scoped catalog so Filex's authoritative no-stale-pin check runs.
        from concept_store import digest
        from test_workflow_audio_http import audio
        voice_input={'officialRequestId':voice_id,'taskId':'workflow.task.'+digest([voice_id,'tts_voice_generate']),
                     'projectId':'binari','payloadSha256':'a'*64,'title':'Fixture voice',
                     'referenceText':reference_text,'performanceText':'[gentle] '+reference_text,
                     'voiceDirection':'Warm voice','language':'ko'}
        store.tts_voice_publish({'binding':voice_input,'artifact':audio(source_wav)})
        voice_path=self.data/'tts'/voice_id/'metadata.json'
        if reused:
            # Replay the layout of an old, already-published NPC-bound reference.
            raw=canonical({**json.loads(voice_path.read_bytes()),'npcId':'npc.original-design','planningSha256':'b'*64})
            store.store.write(voice_path,raw)
            entries=store._catalog('tts')['entries'];entries[voice_id]['sha256']=sha(raw)
            store._save_index('tts',entries)
        voice_raw=voice_path.read_bytes()
        story_path='canonical-files/binari/cinematics/stories/'+story_id+'/metadata.json'
        published=lambda v:canonical(v)+b'\n'
        files={
            'canonical-files/binari/cinematics/actors/'+actor_id+'/metadata.json':published(actor),
            story_path:published(story),
            'canonical-files/binari/tts/'+voice_id+'/metadata.json':voice_raw,
            'canonical-files/binari/tts/'+voice_id+'/audio.wav':source_wav,
        }
        guide='# TTS 연기 가이드\n\n짧은 태그를 해당 위치에 삽입한다.\n'.encode()
        if guided:
            files[TTS_GUIDE_ROOT+'meta/content.json']=published({'sectionIds':[TTS_GUIDE_ID],
             'document':{'hierarchy':{'archivedCategoryIds':[]}},
             '_markdownSections':{TTS_GUIDE_ID:{'mode':'authored','title':'TTS 연기 가이드','sha256':sha(guide)}}})
            files[TTS_GUIDE_ROOT+TTS_GUIDE_ID+'/content.md']=guide
        payload={'schemaVersion':'ngs.audio-tts-dialogue.v1','projectId':'binari','actorId':actor_id,'npcId':npc,
                 'story':{'id':story_id,'sha256':sha(files[story_path])},'lineId':'line-1',
                 'lineTextSha256':sha(text.encode()),'voice':voice_pin,'performanceRequest':'더 낮게 속삭이고 끝을 천천히.'}
        if direct:
            payload={k:v for k,v in payload.items() if k not in ('story','lineId','lineTextSha256','performanceRequest')}
            payload.update(mode='direct',text=text,direction=exact_direction if exact_cues else '')
            del files[story_path]
        if stale:files[story_path]=published({**story,'revision':2,'title':'바뀐 굿판'})
        node="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {validateOfficialSubmit} from './request-service/request-envelope.mjs';
const [path,officialRequestId,raw]=process.argv.slice(1),store=new PlannerStore(path),payload=JSON.parse(raw);
const requestType='audio.tts.dialogue.generate',projectId='binari';
const validated=validateOfficialSubmit({sourceId:'local',idempotencyKey:'story-tts-fixture',requestType,payload});
store.stage({officialRequestId,projectId,requestType,schemaVersion:payload.schemaVersion,payload,
 payloadSha256:validated.payloadSha256,status:'registered',registeredAt:1});store.acknowledge(officialRequestId);store.close();"""
        subprocess.check_call(['node','--input-type=module','-e',node,str(db),request_id,json.dumps(payload)],cwd=ROOT)
        db.chmod(0o600);st=db.stat();verifier=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        def bind():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'concept'/'writer_token'),'writerScope':'audio'})
        class Reader(FilexRead):
            def __init__(self):self.prefix=""
            def call(self,method,path,body=None,limit=None):
                raw=files[parse_qs(urlsplit(path).query)["path"][0]]
                if len(raw)>limit:raise ValueError('bounded fixture')
                return raw
        @contextmanager
        def source():yield Reader()
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        server.workflow_audio_tts_dialogue=AudioTtsDialogue(verifier,bind,source)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(lambda:(server.shutdown(),server.server_close(),thread.join()))
        with urlopen(f'http://127.0.0.1:{server.server_port}{DIALOGUE_PATH}') as r:
            self.assertEqual(json.load(r),{'enabled':True,'schemaVersion':DIALOGUE_CAP})
        worker="""import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {nextAudioFromPath,runAudioFromPath} from './workflow-production/candidate-audio-resident/audio-worker.mjs';
import {audioPorts,requestLocalJson} from './workflow-production/candidate-audio-resident/audio-ports.mjs';
const [dbPath,port,fixture,voiceSha,mode,exactPerformance]=process.argv.slice(1);
const direct=mode==='direct'||mode==='exact',guidedDialogue=mode==='guided'||mode==='exact';
const target=nextAudioFromPath(dbPath,{generate:false,ttsDialogue:true});
const pds=audioPorts({transport:options=>requestLocalJson({...options,port:Number(port)})});
if(!await pds.capabilityTtsDialogue())throw Error('missing capability');
const result=await runAudioFromPath({dbPath,...target,pds,guidedDialogue,composeDialogue:({text,direction,story,voice,selectedBeatId,performanceRequest,actingGuide})=>{
 if(mode==='exact')throw Error('exact sheet must not invoke composer');
 if(performanceRequest!==(direct?undefined:'더 낮게 속삭이고 끝을 천천히.'))throw Error('wrong variation');
 if(text!=='먼저 소리를 들으십시오.'||direction!==(direct?'':'두려움을 누르고 상대를 안심시킨다.')||
    voice.actorName!=='주인공'||voice.characterNotes!=='침착하다.'||voice.referenceText!=='이리 오너라.')throw Error('wrong source');
 if(direct?(story!==null||selectedBeatId!==null):
    (selectedBeatId!=='line-1'||story.title!=='굿판'||story.script.roles[0].id!=='lead'||story.script.beats.length!==3||
      story.script.beats[0].direction!=='방울이 울린다.'||story.script.beats[2].text!=='그쪽을 보세요.'))throw Error('missing pinned whole story');
 if(guidedDialogue&&(!actingGuide?.markdown.includes('짧은 태그')||!/^[a-f0-9]{64}$/.test(actingGuide.sha256)))throw Error('missing pinned guide');
 return guidedDialogue?'먼저 [pause] 소리를 들으십시오.':'gentle reassurance';
},adapters:{ttsDialogue:args=>{
 if(Object.keys(args).sort().join(',')!=='language,referenceText,referenceWav,taggedText')throw Error('leaked context');
 const {taggedText,referenceText,referenceWav}=args;
 if(taggedText!==(mode==='exact'?exactPerformance:guidedDialogue?'먼저 [pause] 소리를 들으십시오.':'[gentle reassurance] 먼저 소리를 들으십시오.')||referenceText!=='이리 오너라.'||
  createHash('sha256').update(referenceWav).digest('hex')!==voiceSha)throw Error('wrong rendering input');
 return {wav:readFileSync(fixture)};
}}});
console.log(JSON.stringify(result));"""
        result=json.loads(subprocess.check_output(['node','--input-type=module','-e',worker,str(db),str(server.server_port),
            str(fixture),voice_pin['sha256'],'exact' if exact_cues else 'guided' if guided else 'direct' if direct else 'story',exact_performance],cwd=os.environ['NGS_TTS_E2E_WORKERS']))
        folder=self.data/'tts'/voice_id/'dialogues'/request_id
        expected='canonical-files/binari/tts/'+request_id+'/metadata.json'
        if stale:
            self.assertEqual((result['state'],result['code']),('failed','AUDIO_TTS_SOURCE_INVALID'))
            self.assertFalse(folder.exists())
        else:
            self.assertEqual((result['state'],result['resultRef']),('handed_off',expected))
            meta=json.loads((folder/'metadata.json').read_bytes())
            self.assertEqual((meta['spokenText'],meta['direction'],meta['cue'],meta['voice']),
                             (text,exact_direction if exact_cues else '' if direct else direction,'low and round' if exact_cues else 'pause' if guided else 'gentle reassurance',voice_pin))
            if guided:self.assertEqual((meta['performanceText'],meta['guideSha256']),(exact_performance if exact_cues else '먼저 [pause] 소리를 들으십시오.',sha(guide)))
            self.assertEqual(meta['ttsKind'],'dialogue-direct' if direct else 'dialogue')
            self.assertNotIn('context',meta)
            if direct:
                self.assertEqual(meta['mode'],'direct')
                self.assertNotIn('story',meta)
                self.assertNotIn('lineId',meta)
            else:
                self.assertEqual(meta['story'],payload['story'])
                self.assertEqual(meta['performanceRequest'],payload['performanceRequest'])
            self.assertEqual((folder/'audio.wav').read_bytes(),render)
            with sqlite3.connect(db) as q:self.assertEqual(q.execute('select status,result_ref from workflow_tasks').fetchone(),('completed',expected))
