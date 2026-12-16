"""Request Service canonical intake -> Planner -> loopback PDS -> scoped Filex -> readback."""
import json
import os
from http.server import ThreadingHTTPServer
from pathlib import Path
import sqlite3
import subprocess
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from project_data_service.story_contract import PATH,CAP,wire
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_story import WorkflowStory
from test_scope_registry import UnifiedFixture

REPO=Path(__file__).resolve().parents[1]
OID=lambda n:'request.official.'+n*64
SCRIPT="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {validateOfficialSubmit} from './request-service/request-envelope.mjs';
const [path,officialRequestId,body,requestType,claim]=process.argv.slice(1),payload=JSON.parse(body),s=new PlannerStore(path);
const {schemaVersion,payloadSha256}=validateOfficialSubmit({sourceId:'local',idempotencyKey:officialRequestId,payload,requestType});
s.stage({officialRequestId,requestType,projectId:'binari',schemaVersion,payload,payloadSha256,registeredAt:1,status:'registered'});
s.acknowledge(officialRequestId);
const task=s.db.prepare("SELECT * FROM workflow_tasks WHERE official_request_id=? AND worker_type='document'").get(officialRequestId);
if(!['story_script','markdown_revise'].includes(task.task_key)||task.worker_type!=='document'||task.task_type!==requestType)throw Error('bad task binding');
if(claim==='1')s.db.prepare("UPDATE workflow_tasks SET status='running',updated_at=11 WHERE task_id=?").run(task.task_id);
console.log(JSON.stringify({officialRequestId,projectId:'binari',taskId:task.task_id,payloadSha256,claimStamp:11}));s.close();"""

def claim_publish(db,doc):
    with sqlite3.connect(db) as conn:
        key,=conn.execute("SELECT task_id FROM workflow_tasks WHERE official_request_id=? AND task_key='markdown_publish'",
                          (doc['officialRequestId'],)).fetchone()
        conn.execute("UPDATE workflow_tasks SET status='running',updated_at=11 WHERE task_id=?",(key,))
    return {**doc,'taskId':key,'claimStamp':11}

class StoryWorkflowFixture(UnifiedFixture):
    def test_create_stale_update_and_independent_readback(self):
        db=self.root/'story-planner.sqlite'
        worker_root=Path(os.environ['NGS_STORY_E2E_WORKERS']) if os.environ.get('NGS_STORY_E2E_WORKERS') else None
        script={'roles':[{'id':'guide','label':'서진','description':'길잡이'}],
                'beats':[{'id':'entry','kind':'dialogue','roleId':'guide','text':'이쪽입니다.','direction':'차분하게'},
                         {'id':'camera','kind':'cinematic','roleId':None,'text':'','direction':'마을을 비춘다.'}]}
        create={'schemaVersion':'ngs.story-generate.v1','projectId':'binari','title':'첫 장면','intent':'마을로 들어선다.'}
        def unique(name):
            import hashlib
            return 'request.official.'+hashlib.sha256(name.encode()).hexdigest()
        def stage(char,p,kind='story.generate',claim=True):
            return json.loads(subprocess.check_output(['node','--input-type=module','-e',SCRIPT,str(db),OID(char) if len(char)==1 else unique(char),
                json.dumps(p),kind,str(int(claim))],cwd=REPO))
        first=stage('a',create,claim=not worker_root)
        db.chmod(0o600);st=db.stat()
        planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        def bind():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,'endpoint':self.origin,
                'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        def audio_bind():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,'endpoint':self.origin,
                'tokenFile':str(self.secret/'concept'/'writer_token'),'writerScope':'audio'})
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        from project_data_service.filex_read import FilexRead, STORY_NPC_INDEX, STORY_NPC_ROOT, STORY_GUIDE_ID, STORY_GUIDE_BODY, TTS_GUIDE_INDEX
        class NPCReader(FilexRead):
            def __init__(self):self.prefix='Files://fixture/'
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def call(self,method,path,body=None,limit=None):
                from urllib.parse import urlsplit,parse_qs
                key=parse_qs(urlsplit(path).query)['path'][0].removeprefix(self.prefix)
                from hashlib import sha256
                guide='단서를 남기고 의미를 설명하지 않는다.'.encode()
                if key==STORY_GUIDE_BODY:return guide
                if key==TTS_GUIDE_INDEX:return wire({'sectionIds':[STORY_GUIDE_ID],'document':{'hierarchy':{'archivedCategoryIds':[]}},
                    '_markdownSections':{STORY_GUIDE_ID:{'mode':'authored','title':'스토리 작성 가이드','sha256':sha256(guide).hexdigest()}}})
                return wire({STORY_NPC_INDEX:{'characterOrder':['npc.seojin','npc.seojin-stage2']},
                    STORY_NPC_ROOT+'npc.seojin-stage2/metadata.json':{'id':'npc.seojin-stage2','name':'2단계 서진'},
                    STORY_NPC_ROOT+'npc.seojin/metadata.json':{'id':'npc.seojin','name':'서진','voice':'필요한 말만 한다.',
                       'planningCategoryOrder':['overview-fixture']},
                    STORY_NPC_ROOT+'npc.seojin/planning/overview-fixture.json':{'id':'overview-fixture','planningRole':'overview','content':'위험 앞에서도 딸을 먼저 생각한다.'}}[key])
        app.workflow_story=WorkflowStory(planner,writer_factory=bind,audio_factory=audio_bind,source_reader=NPCReader,stage_path=self.root/'markdown.sqlite')
        thread=Thread(target=app.serve_forever,daemon=True);thread.start()
        def stop():app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop)
        origin=f'http://127.0.0.1:{app.server_port}'
        def call(route,packet=None,expect=200,extra=None):
            req=Request(origin+route,data=None if packet is None else wire(packet),
                headers={**({} if packet is None else {'Content-Type':'application/json'}),**(extra or {})})
            try:
                with urlopen(req,timeout=10) as r:self.assertEqual(r.status,expect);return json.load(r)
            except HTTPError as e:
                with e:self.assertEqual(e.code,expect);return json.load(e)
        self.assertEqual(call(PATH),{'enabled':True,'schemaVersion':CAP})
        notes={'script':script}
        call(PATH,{'claim':first,'content':notes},403,{'Origin':'http://localhost'})
        call(PATH,{'claim':{**first,'claimStamp':9},'content':notes},403)
        call(PATH+'/result',{'officialRequestId':OID('a')},403)
        worker="""const [dbPath,officialRequestId,taskId,url,operation,notes]=process.argv.slice(1);
const {runStoryFromPath}=await import('./workflow-production/document/story-worker.mjs');
const call=(suffix,body)=>fetch(url+suffix,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(async r=>{if(r.ok)return r.json();throw Error(await r.text())});
const pds={publishStory:(claim,content)=>call('',{claim,content}),readStoryGuide:claim=>call('/guide',{claim})};
const result=await runStoryFromPath({dbPath,officialRequestId,taskId,operation,pds,render:async()=>JSON.parse(notes)});
console.log(JSON.stringify(result));"""
        # Preserve readback and binding tests for a preexisting playable document.
        from media_store import CinematicProjectStore
        from story_store import call as canonical_storage
        ref=f'binari/stories/{OID("a")}/overview/metadata.json'
        empty={'actors':[],'cinematics':[],'tts':[]}
        record={'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':OID('a'),
                'officialRequestId':OID('a'),'revision':1,'title':create['title'],'intent':create['intent'],'bindings':empty,**notes}
        canonical_storage(CinematicProjectStore(self.data/'cinematics'),'publish',{'expected':None,'state':record})
        with sqlite3.connect(db) as c:
            c.execute("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE official_request_id=?",(ref,OID('a')))
        published={'ok':True,'resultRef':ref}
        self.assertEqual(call(PATH+'/result',{'officialRequestId':OID('a')}),published)
        self.call('/v1/scopes/ui/workflow/stories','media',{},status=404)
        f=self.data/'stories'/OID('a')/'overview'/'metadata.json'
        from story_store import read_story
        load_main=lambda:read_story(CinematicProjectStore(self.data/'cinematics'),OID('a'))
        main_pin={'id':OID('a'),'revision':1,'officialRequestId':OID('a')}
        role={'id':'guide','label':'서진','description':'길잡이','npcId':'npc.seojin'}
        chapter_payload={'schemaVersion':'ngs.story-derive','projectId':'binari','title':'챕터 하나','intent':'앞뒤 연결',
                         'design':{'kind':'chapter','story':main_pin,'chapter':None}}
        chap=stage('chapter-one',chapter_payload,'story.derive')
        chapter_md='# 챕터 하나\n\n서진이 마을을 바라본다.'
        from project_data_service.story_contract import legacy_main_markdown
        self.assertEqual(call(PATH+'/context',{'claim':chap})['mainStory']['markdown'],legacy_main_markdown(record))
        chapter_result=call(PATH,{'claim':chap,'content':{'markdown':chapter_md}})
        self.assertEqual(call(PATH+'/result',{'officialRequestId':unique('chapter-one')}),chapter_result)
        chapter_pin={'id':unique('chapter-one'),'revision':1,'officialRequestId':unique('chapter-one')}
        dialogue_payload={**chapter_payload,'title':'대사 하나','design':{'kind':'dialogue','story':main_pin,'chapter':chapter_pin}}
        dialogue_md='- **서진** [감정: 경계]: 불부터 내려놓고 와요.'
        dclaim=stage('dialogue-one',dialogue_payload,'story.derive',claim=not worker_root)
        if worker_root:
            derived_worker=worker.replace("readStoryGuide:claim=>call('/guide',{claim})","readStoryGuide:claim=>call('/guide',{claim}),readStoryContext:claim=>call('/context',{claim})").replace('render:async()=>JSON.parse(notes)',"""render:async input=>{
                if(input.designMode!=='dialogue'||!input.mainStory.markdown.includes('##')||
                     !input.chapter.markdown.includes('서진이 마을을 바라본다.')||input.cast||input.npcs||input.continuity||input.authoringGuide||input.characters.length)throw Error('wrong prompt');
                return JSON.parse(notes);
            }""")
            derived=json.loads(subprocess.check_output(['node','--input-type=module','-e',derived_worker,str(db),unique('dialogue-one'),
                dclaim['taskId'],origin+PATH,'story.derive',json.dumps({'markdown':dialogue_md})],cwd=worker_root))
            self.assertEqual(derived['state'],'completed',derived)
        else:
            ctx=call(PATH+'/context',{'claim':dclaim})
            self.assertEqual(set(ctx),{'mainStory','chapter','characters'})
            self.assertEqual(ctx['characters'],[])
            self.assertEqual(ctx['chapter']['markdown'],chapter_md)
            invalid=stage('dialogue-invalid-format',dialogue_payload,'story.derive')
            call(PATH,{'claim':invalid,'content':{'script':script}},403)
            call(PATH,{'claim':dclaim,'content':{'markdown':dialogue_md}})
        child=f.parent.parent/'dialogues'/unique('dialogue-one')/'metadata.json'
        meta=json.loads(child.read_bytes())
        self.assertEqual(meta['design'],dialogue_payload['design'])
        for runtime in ('script','bindings','cast','markdown','references'):
            self.assertNotIn(runtime,meta)
        self.assertEqual(child.with_name('dialogue.md').read_text(),dialogue_md)
        revised={**script,'beats':[dict(script['beats'][0],text='이 길을 따라오세요.'),script['beats'][1]]}
        from base64 import b64encode
        from hashlib import sha256
        from struct import pack
        from concept_store import ConceptStore
        from test_workflow_audio_http import wav
        from test_workflow_native_media_http import image
        from workflow_audio_store import AudioResult,wav_info,digest
        actor={'schemaVersion':'ngs.actor-metadata.v1','projectId':'binari','actorId':OID('f'),'officialRequestId':OID('f'),
            'revision':1,'settings':{'name':'서진','npcId':'npc.seojin','tts':None,'motions':[]},'intent':'가이드','characterNotes':'마을 길잡이'}
        self.call('/v1/scopes/cinematics/workflow/actors','media',{'expected':None,'state':actor})
        root=self.data/'cinematics';still=image(32,32,37);source=sha256(still).hexdigest()
        (root/'sources').mkdir()
        (root/'sources'/f'{source}.png').write_bytes(still)
        def box(kind,data):return pack('>I4s',len(data)+8,kind)+data
        raw=box(b'ftyp',b'isom'+b'\0'*4)+box(b'moov',b'meta')+box(b'mdat',b'video')
        clip={'schemaVersion':'ngs.cinematic-result.v1','projectId':'binari','officialRequestId':OID('e'),'sourceSha256':source,
            'sha256':sha256(raw).hexdigest(),'bytes':len(raw),'mimeType':'video/mp4','width':512,'height':352,'fps':24,'frameCount':45}
        self.call('/v1/scopes/cinematics/workflow/cinematics','media',{'manifest':clip,'base64':b64encode(raw).decode()})
        audio=AudioResult(ConceptStore(self.data/'concept'),self.data/'audio',split={n:self.data/n for n in ('bgm','effect','tts')})
        audio.migrate_layout()
        voice=wav(1,24000,amplitude=200);voice_info=wav_info(voice,None,tts=True)
        with audio.store.lock():
            audio.publish_locked(self.data/'tts'/OID('9'),{'schemaVersion':'ngs.audio-tts-voice-result.v1','projectId':'binari',
                'kind':'tts','ttsKind':'voice','officialRequestId':OID('9'),'audio':{'path':'audio.wav',**voice_info}},voice)
        spoken=revised['beats'][0]['text']
        direction=revised['beats'][0]['direction']
        generated=wav(.8,24000,amplitude=600);generated_sha=sha256(generated).hexdigest()
        dialogue={'officialRequestId':OID('0'),'taskId':'workflow.task.'+digest([OID('0'),'tts_dialogue_generate']),
                  'projectId':'binari','payloadSha256':'1'*64,'title':'굿판 · entry','language':'ko',
                  'actorId':OID('f'),'npcId':'npc.seojin','story':{'id':OID('a'),'sha256':sha256(f.read_bytes()).hexdigest()},
                  'lineId':'entry','lineTextSha256':sha256(spoken.encode()).hexdigest(),'spokenText':spoken,
                  'direction':direction,'cue':'calm reassurance','voice':{'id':OID('9'),'sha256':voice_info['sha256']}}
        audio.tts_dialogue_publish({'binding':dialogue,'artifact':{'mimeType':'audio/wav','sha256':generated_sha,
                                   'bytes':len(generated),'base64':b64encode(generated).decode()}})
        bindings={'actors':[{'roleId':'guide','actorId':OID('f')}],
                  'cinematics':[{'beatId':'camera','cinematicId':OID('e')}],
                  'tts':[{'beatId':'entry','voiceId':OID('0'),'sha256':generated_sha}]}
        update={'schemaVersion':'ngs.story-update.v1','projectId':'binari','storyId':OID('a'),'expectedRevision':1,
                'expectedOfficialRequestId':OID('a'),'script':revised,'bindings':bindings}
        next_=stage('b',update,'story.update')
        call(PATH,{'claim':next_,'content':notes},403)
        self.assertEqual(load_main(),record)
        for idx,changed in [('6',{**bindings,'actors':[dict(bindings['actors'][0],actorId=OID('5'))]}),
                            ('7',{**bindings,'cinematics':[dict(bindings['cinematics'][0],cinematicId=OID('5'))]}),
                            ('8',{**bindings,'tts':[dict(bindings['tts'][0],sha256='6'*64)]})]:
            bad=stage(idx,{**update,'bindings':changed},'story.update')
            call(PATH,{'claim':bad,'content':{'script':revised}},409)
            self.assertEqual(load_main(),record)
        for idx,changes in [('2',{'bindings':{**bindings,'tts':[dict(bindings['tts'][0],voiceId=OID('9'),sha256=voice_info['sha256'])]}}),
                            ('3',{'script':{**revised,'beats':[dict(revised['beats'][0],text='저쪽입니다.'),revised['beats'][1]]}}),
                            ('4',{'script':{**revised,'beats':[dict(revised['beats'][0],direction='다급하게'),revised['beats'][1]]}}),
                            ('5',{'bindings':{**bindings,'actors':[]}})]:
            bad_update={**update,**changes}
            claim=stage(idx,bad_update,'story.update')
            call(PATH,{'claim':claim,'content':{'script':bad_update['script']}},409)
            self.assertEqual(load_main(),record)
        next_=stage('c',update,'story.update')
        self.assertEqual(call(PATH,{'claim':next_,'content':{'script':revised}}),published)
        current=load_main()
        self.assertEqual(current,{**record,'revision':2,'officialRequestId':OID('c'),'script':revised,'bindings':bindings})
        self.assertEqual(call(PATH+'/result',{'officialRequestId':OID('c')}),published)
        self.assertEqual(call(PATH+'/result',{'officialRequestId':OID('a')}),published)
        verify_planner="""import {PlannerStore} from './workflow-planner/planner.mjs';
const [path,route]=process.argv.slice(1);
const configured=await import('./workflow-planner/cinematic-readback.mjs');
const original=globalThis.fetch;
globalThis.fetch=(u,opts)=>original(route+new URL(u).pathname,opts);
const s=new PlannerStore(path,{readCinematicPublication:configured.readCinematicPublication});
const rows=s.terminalReady();
console.log(JSON.stringify(await Promise.all(rows.map(async r=>[r.official_request_id,await s.verifyCompletion(r)]))));
s.close();"""
        settled=json.loads(subprocess.check_output(['node','--input-type=module','-e',verify_planner,str(db),origin],cwd=REPO))
        self.assertEqual(sorted(settled),sorted([[i,True] for i in [OID('a'),OID('c'),unique('chapter-one'),unique('dialogue-one')]]))
        stale=stage('d',update,'story.update')
        call(PATH,{'claim':stale,'content':{'script':revised}},409)
        self.assertEqual(load_main(),current)
        new_cast=[{'id':'guide','label':'서진','description':'먼저 위험을 살핀다.','npcId':'npc.seojin'}]
        request={'schemaVersion':'ngs.story-revise.v1','projectId':'binari','storyId':OID('a'),'expectedRevision':2,
                 'expectedOfficialRequestId':OID('c'),'instructions':'더 짧고 무거운 말투로 바꾼다.','cast':new_cast}
        claim=stage('e',request,'story.revise')
        ctx=call(PATH+'/context',{'claim':claim})
        self.assertEqual(ctx['priorMarkdown'],legacy_main_markdown(current))
        self.assertEqual(ctx['npcs'][0]['profile']['voice'],'필요한 말만 한다.')
        self.assertIn('딸을 먼저',ctx['npcs'][0]['overview'])
        # Bound playable content cannot be silently changed into a planning document.
        call(PATH,{'claim':claim,'content':{'markdown':'# 교체\n'}})
        call(PATH,{'claim':claim_publish(db,claim)},403)
        self.assertEqual(load_main(),current)
        self.assertEqual(set(f.parent.iterdir()),{f,f.with_name('story.md')})
        mk={'schemaVersion':'ngs.character-design','projectId':'binari','action':'generate','title':'서진',
            'intent':'아버지이자 무당인 주인공.','source':None,'sourceNpcId':'npc.seojin'}
        subj='# 서진\n\n## 성격\n필요한 말만 한다.\n'
        overview_id=unique('character-overview')
        create_doc=stage('character-overview',mk,'character.design',claim=not worker_root)
        if worker_root:
            char_worker=worker.replace("readStoryGuide:claim=>call('/guide',{claim})","readStoryGuide:claim=>call('/guide',{claim}),readStoryContext:claim=>call('/context',{claim})").replace('render:async()=>JSON.parse(notes)',"""render:async input=>{
                if(input.designMode!=='character-overview'||input.seedNpc.profile.name!=='서진')throw Error('wrong character prompt');
                return JSON.parse(notes);
            }""")
            out=json.loads(subprocess.check_output(['node','--input-type=module','-e',char_worker,str(db),overview_id,
                create_doc['taskId'],origin+PATH,'character.design',json.dumps({'markdown':subj})],cwd=worker_root))
            self.assertEqual(out['state'],'completed',out)
        else:
            self.assertEqual(call(PATH+'/context',{'claim':create_doc})['seedNpc']['profile']['name'],'서진')
            call(PATH,{'claim':create_doc,'content':{'markdown':subj}})
        overview=call(PATH+'/result',{'officialRequestId':overview_id})
        self.assertEqual(overview['resultRef'],f'binari/character-plans/{overview_id}/overview/metadata.json')
        char_dir=self.data/'character-plans'
        first_pin={'id':overview_id,'revision':1,'officialRequestId':overview_id}
        head_path=char_dir/overview_id/'overview'/'metadata.json'
        original_bytes=head_path.read_bytes()
        source_path=head_path.with_name('overview.md')
        self.assertEqual(source_path.read_text(),subj)
        for name in ('plan-a','plan-b'):
            pkg={**mk,'title':name,'action':'plan','source':first_pin,'sourceNpcId':None}
            c=stage(name,pkg,'character.design')
            self.assertEqual(call(PATH+'/context',{'claim':c})['priorCharacter']['markdown'],subj)
            call(PATH,{'claim':c,'content':{'markdown':subj}})
            row=json.loads((char_dir/overview_id/'plans'/unique(name)/'metadata.json').read_bytes())
            self.assertEqual((row['character']['category'],row['character']['base']),(None,first_pin))
            self.assertNotIn('script',row)
            self.assertEqual((char_dir/overview_id/'plans'/unique(name)/'plan.md').read_text(),subj)
        self.assertEqual(head_path.read_bytes(),original_bytes)
        self.assertEqual(source_path.read_text(),subj)
        regen={**mk,'action':'regenerate','source':first_pin,'intent':'말투만 더 구체화.'}
        rp=stage('char-revision',regen,'character.design')
        call(PATH,{'claim':rp,'content':{'markdown':subj}})
        self.assertEqual(head_path.read_bytes(),original_bytes)
        call(PATH,{'claim':claim_publish(db,rp)})
        head=char_dir/overview_id/'overview'/'metadata.json'
        self.assertEqual({x.name for x in head.parent.iterdir()},{'metadata.json','overview.md'})
        self.assertEqual(json.loads(head.read_bytes())['revision'],2)
        stale_doc=stage('stale-char-plan',{**mk,'action':'plan','title':'구버전','source':first_pin,'sourceNpcId':None},'character.design')
        call(PATH+'/context',{'claim':stale_doc},409)
        writer_id=unique('character-story')
        fresh={'id':overview_id,'revision':2,'officialRequestId':unique('char-revision'),'kind':'character-overview'}
        plan_refs=[{'id':unique(name),'officialRequestId':unique(name),'revision':1,'kind':'character-plan'} for name in ('plan-a','plan-b')]
        use=stage('character-story',create,'story.generate')
        text='# 인물의 선택\n\n서진은 제자리를 지킨다.\n'
        call(PATH,{'claim':use,'content':{'markdown':text}})
        self.assertEqual(call(PATH+'/result',{'officialRequestId':writer_id})['ok'],True)
        previous={'id':OID('a'),'officialRequestId':OID('c'),'revision':2,'kind':'story'}
        result_story=stage('story-with-continuity',{**create,'references':[previous,fresh]},'story.generate')
        ctx=call(PATH+'/context',{'claim':result_story})
        self.assertEqual([item['kind'] for item in ctx['continuity']],['story','character-overview'])
        package=ctx['continuity'][0]
        self.assertIn('##',package['markdown'])
        self.assertEqual([(c['id'],c['markdown']) for c in package['chapters']],[(unique('chapter-one'),chapter_md)])
        self.assertEqual([(d['id'],d['chapterId'],d['markdown']) for d in package['dialogues']],
                         [(unique('dialogue-one'),unique('chapter-one'),dialogue_md)])
        call(PATH,{'claim':result_story,'content':{'markdown':text}})
        parent_id=unique('story-with-continuity')
        links=[{'kind':r['kind'],'id':r['id']} for r in [fresh,*plan_refs]]
        patch={'schemaVersion':'ngs.story-update.v1','projectId':'binari','storyId':parent_id,
               'expectedRevision':1,'expectedOfficialRequestId':parent_id,'characterReferences':links}
        attach=stage('attach-global-cast',patch,'story.update',claim=not worker_root)
        if worker_root:
            no_model=worker.replace('render:async()=>JSON.parse(notes)',"render:async()=>{throw Error('reference edit must not generate')}")
            out=json.loads(subprocess.check_output(['node','--input-type=module','-e',no_model,str(db),
                unique('attach-global-cast'),attach['taskId'],origin+PATH,'story.update','null'],cwd=worker_root))
            self.assertEqual(out['state'],'completed',out)
        else:
            call(PATH,{'claim':attach,'content':{}})
        attached=json.loads((self.data/'stories'/parent_id/'overview'/'metadata.json').read_bytes())
        self.assertEqual((attached['references'],attached['revision']),([{'kind':'story','id':OID('a')},*links],2))
        self.assertTrue(call(PATH+'/result',{'officialRequestId':unique('attach-global-cast')})['ok'])
        linked_pin={'id':parent_id,'revision':2,'officialRequestId':unique('attach-global-cast')}
        linked_chapter=stage('linked-chapter',{**chapter_payload,'design':{'kind':'chapter','story':linked_pin,'chapter':None}},'story.derive')
        call(PATH,{'claim':linked_chapter,'content':{'markdown':chapter_md}})
        linked_chapter_id=unique('linked-chapter')
        linked_dialogue={**dialogue_payload,'design':{'kind':'dialogue','story':linked_pin,
            'chapter':{'id':linked_chapter_id,'revision':1,'officialRequestId':linked_chapter_id}}}
        linked=stage('linked-dialogue',linked_dialogue,'story.derive',claim=not worker_root)
        expected_characters=[{'overview':{'title':'서진','markdown':subj},'plans':sorted(
            [{'title':name,'markdown':subj} for name in ('plan-a','plan-b')],key=lambda doc:unique(doc['title']))}]
        if worker_root:
            linked_worker=worker.replace('{runStoryFromPath}','{runStoryFromPath,createStoryRenderer}')
            linked_worker=linked_worker.replace("readStoryGuide:claim=>call('/guide',{claim})",
                "readStoryGuide:claim=>call('/guide',{claim}),readStoryContext:claim=>call('/context',{claim})")
            linked_worker=linked_worker.replace('render:async()=>JSON.parse(notes)',"""render:createStoryRenderer({execute:async ({prompt,outputSchema})=>{
                const {deepStrictEqual}=await import('node:assert/strict');
                const expected=JSON.parse(notes);
                const input=JSON.parse(prompt.split('\\n\\n').at(-1));
                if(input.designMode!=='dialogue'||input.mainStory.markdown!==expected.story||
                   input.chapter.markdown!==expected.chapter||
                   JSON.stringify(outputSchema.required)!=='["markdown"]')throw Error('wrong linked dialogue prompt');
                deepStrictEqual(input.characters,expected.characters);
                return {markdown:expected.output};
            }})""")
            notes_json=json.dumps({'story':text,'chapter':chapter_md,'characters':expected_characters,'output':dialogue_md},sort_keys=True)
            out=json.loads(subprocess.check_output(['node','--input-type=module','-e',linked_worker,str(db),unique('linked-dialogue'),
                linked['taskId'],origin+PATH,'story.derive',notes_json],cwd=worker_root))
            self.assertEqual(out['state'],'completed',out)
        else:
            ctx=call(PATH+'/context',{'claim':linked})
            self.assertEqual(ctx['mainStory']['markdown'],text)
            self.assertEqual(ctx['chapter']['markdown'],chapter_md)
            self.assertEqual(ctx['characters'],expected_characters)
            call(PATH,{'claim':linked,'content':{'markdown':dialogue_md}})
        linked_result=self.data/'stories'/parent_id/'dialogues'/unique('linked-dialogue')
        self.assertEqual((linked_result/'dialogue.md').read_text(),dialogue_md)
        self.assertNotIn('characters',json.loads((linked_result/'metadata.json').read_bytes()))
        future={'schemaVersion':'ngs.story-revise.v1','projectId':'binari','storyId':parent_id,
                'expectedRevision':2,'expectedOfficialRequestId':unique('attach-global-cast'),'instructions':'말투 반영',
                'cast':[],'references':[previous,fresh,*plan_refs]}
        use_cast=stage('use-global-cast',future,'story.revise')
        self.assertEqual([r['kind'] for r in call(PATH+'/context',{'claim':use_cast})['continuity']],
                         ['story','character-overview','character-plan','character-plan'])
        clear=stage('clear-global-cast',{**patch,'expectedRevision':2,'expectedOfficialRequestId':unique('attach-global-cast'),
                    'characterReferences':[]},'story.update')
        call(PATH,{'claim':clear,'content':{}})
        detached=json.loads((self.data/'stories'/parent_id/'overview'/'metadata.json').read_bytes())
        self.assertEqual((detached['references'],detached['revision']),([{'kind':'story','id':OID('a')}],3))
        self.assertEqual((self.data/'stories'/parent_id/'overview'/'story.md').read_text(),text)
        detach_story=stage('detach-story-reference',{'schemaVersion':'ngs.story-update.v1','projectId':'binari',
            'storyId':parent_id,'expectedRevision':3,'expectedOfficialRequestId':unique('clear-global-cast'),
            'storyReferences':[]},'story.update')
        call(PATH,{'claim':detach_story,'content':{}})
        self.assertNotIn('references',json.loads((self.data/'stories'/parent_id/'overview'/'metadata.json').read_bytes()))
        self.assertTrue(child.exists())
        self.assertEqual((self.data/'stories'/parent_id/'overview'/'story.md').read_text(),text)
        # The plan keeps the old overview as creation provenance even after that overview is regenerated.
        plan_id=unique('plan-a');plan_dir=char_dir/overview_id/'plans'/plan_id
        before=json.loads((plan_dir/'metadata.json').read_bytes());overview_bytes=head.read_bytes()
        plan_request={**mk,'action':'regenerate-plan','title':'plan-a','intent':'말투의 호흡만 보완.',
                      'sourceNpcId':None,'parentId':overview_id,'source':{'id':plan_id,'revision':1,'officialRequestId':plan_id}}
        wrong=stage('plan-regen-wrong',{**plan_request,'parentId':unique('wrong-parent')},'character.design')
        call(PATH+'/context',{'claim':wrong},403)
        revised=stage('plan-regen',plan_request,'character.design',claim=not worker_root)
        next_plan='# plan-a\n\n쉼을 두되 말끝은 단단히 한다.\n'
        if worker_root:
            regen_worker=worker.replace("readStoryGuide:claim=>call('/guide',{claim})","readStoryGuide:claim=>call('/guide',{claim}),readStoryContext:claim=>call('/context',{claim})").replace('render:async()=>JSON.parse(notes)',"""render:async input=>{
              if(input.designMode!=='character-plan-revise'||!input.priorCharacter.markdown.includes('필요한 말만 한다.')||
                 input.intent!=='말투의 호흡만 보완.')throw Error('old plan did not reach the prompt');
              return JSON.parse(notes);
            }""")
            out=json.loads(subprocess.check_output(['node','--input-type=module','-e',regen_worker,str(db),unique('plan-regen'),
                revised['taskId'],origin+PATH,'character.design',json.dumps({'markdown':next_plan})],cwd=worker_root))
            self.assertEqual(out['state'],'completed',out)
        else:
            self.assertEqual(call(PATH+'/context',{'claim':revised})['priorCharacter']['markdown'],subj)
            call(PATH,{'claim':revised,'content':{'markdown':next_plan}})
        self.assertEqual((plan_dir/'plan.md').read_text(),subj)
        call(PATH,{'claim':claim_publish(db,revised)})
        newest=json.loads((plan_dir/'metadata.json').read_bytes())
        self.assertEqual(newest['character'],before['character'])
        self.assertEqual(newest['storyId'],plan_id)
        self.assertEqual(newest['revision'],2)
        self.assertEqual((plan_dir/'plan.md').read_text(),next_plan)
        self.assertEqual(head.read_bytes(),overview_bytes)
        self.assertEqual(call(PATH+'/result',{'officialRequestId':unique('plan-regen')})['resultRef'],
                         f'binari/character-plans/{overview_id}/plans/{plan_id}/metadata.json')
        old_request=stage('plan-regen-stale',plan_request,'character.design')
        call(PATH+'/context',{'claim':old_request},409)




        current=json.loads(head.read_bytes())
        preserved=source_path.read_bytes()
        source_mtime=source_path.stat().st_mtime_ns
        before_links={'id':overview_id,'revision':current['revision'],'officialRequestId':current['officialRequestId']}
        link={**mk,'action':'link-npc','source':before_links,'sourceNpcId':None,
              'imageNpcIds':['npc.seojin-stage2','npc.seojin']}
        missing=stage('npc-link-missing',{**link,'imageNpcIds':['npc.missing']},'character.design')
        call(PATH,{'claim':missing,'content':{}},409)
        self.assertEqual(head.read_bytes(),overview_bytes)
        submitted=stage('npc-link',link,'character.design',claim=not worker_root)
        if worker_root:
            link_worker=worker.replace('render:async()=>JSON.parse(notes)','render:async()=>{throw Error("metadata edit must not render");}')
            out=json.loads(subprocess.check_output(['node','--input-type=module','-e',link_worker,str(db),unique('npc-link'),
                submitted['taskId'],origin+PATH,'character.design','{}'],cwd=worker_root))
            self.assertEqual(out['state'],'completed',out)
        else:call(PATH,{'claim':submitted,'content':{}})
        self.assertEqual(call(PATH+'/result',{'officialRequestId':unique('npc-link')})['resultRef'],overview['resultRef'])
        current=json.loads(head.read_bytes())
        self.assertEqual(current['character']['imageNpcIds'],['npc.seojin-stage2','npc.seojin'])
        self.assertEqual(current['character']['sourceNpcId'],'npc.seojin')
        self.assertEqual(source_path.read_bytes(),preserved)
        self.assertEqual(source_path.stat().st_mtime_ns,source_mtime)
        stale_link=stage('npc-link-stale',link,'character.design')
        call(PATH,{'claim':stale_link,'content':{}},409)
        pin={'id':overview_id,'revision':current['revision'],'officialRequestId':current['officialRequestId']}
        regenerate=stage('npc-link-regeneration',{**regen,'source':pin},'character.design')
        call(PATH,{'claim':regenerate,'content':{'markdown':preserved.decode()}})
        current=json.loads(head.read_bytes())
        self.assertEqual(current['character']['imageNpcIds'],link['imageNpcIds'])
        pin={'id':overview_id,'revision':current['revision'],'officialRequestId':current['officialRequestId']}
        unlink=stage('npc-unlink',{**link,'source':pin,'imageNpcIds':[]},'character.design')
        call(PATH,{'claim':unlink,'content':{}})
        self.assertNotIn('imageNpcIds',json.loads(head.read_bytes())['character'])
        self.assertEqual(source_path.read_bytes(),preserved)
        self.assertEqual(source_path.stat().st_mtime_ns,source_mtime)
        self.assertEqual((plan_dir/'plan.md').read_text(),next_plan)


    def test_dialogue_markdown_format_requires_speaker_and_emotion(self):
        from project_data_service.story_contract import dialogue_markdown
        self.assertTrue(dialogue_markdown('- **명선** [감정: 망설임]: 잠깐 여기 있으마.'))
        for bad in ('- **명선**: 어서 가자.', '- **명선** [감정:  ]: 어서 가자.',
                    '- ** ** [감정: 침착]: 어서 가자.', '# 대사\n- **명선** [감정: 침착]: 어서 가자.'):
            self.assertFalse(dialogue_markdown(bad))

    def test_recovers_exact_staged_script_before_accepting_a_regenerated_retry(self):
        from unittest.mock import patch
        from story_store import call as storage
        from media_store import CinematicProjectStore
        root=self.data/'cinematics';s=CinematicProjectStore(root)
        sid=OID('a');head=self.data/'stories'/sid/'overview'/'metadata.json';pending=self.data/'stories'/'.pending'/(sid+'.json')
        script={'roles':[],'beats':[{'id':'opening','kind':'direction','roleId':None,'text':'','direction':'문을 연다.'}]}
        record={'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':sid,'officialRequestId':sid,
                'revision':1,'title':'첫 장면','intent':'길 안내','script':script,
                'bindings':{'actors':[],'cinematics':[],'tts':[]}}
        proof={'storyId':sid,'officialRequestId':sid,'revision':1}
        write=s.write
        def interrupted(path,value):
            if path==head:raise OSError('fixture interrupted after durable Story proposal')
            return write(path,value)
        with patch.object(s,'write',side_effect=interrupted),self.assertRaises(OSError):
            storage(s,'publish',{'expected':None,'state':record})
        self.assertTrue(pending.is_file())
        with self.assertRaises(FileNotFoundError):storage(s,'result',proof)
        other={**script,'beats':[dict(script['beats'][0],direction='다른 화면')]}
        self.assertEqual(storage(s,'publish',{'expected':None,'state':{**record,'script':other}}),record)
        self.assertEqual(storage(s,'result',proof),record)
        self.assertFalse(pending.exists())

    def test_markdown_source_is_separate_exact_and_reference_edits_leave_it_unchanged(self):
        from unittest.mock import patch
        from hashlib import sha256
        from story_store import call as storage
        from media_store import CinematicProjectStore
        s=CinematicProjectStore(self.data/'cinematics')
        sid=OID('b')
        folder=self.data/'stories'/sid/'overview'
        path=folder/'story.md';head=folder/'metadata.json'
        md='# 첫 장면\n\n## 등장인물\n명선이 문을 연다.\n'
        record={'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':sid,'officialRequestId':sid,
                'revision':1,'title':'첫 장면','intent':'길 안내','markdown':md}
        with patch.object(s,'write',side_effect=lambda p,v: (_ for _ in ()).throw(OSError('interrupt')) if p==head else write(p,v)):
            write=type(s).write.__get__(s)
            with self.assertRaises(OSError):storage(s,'publish',{'expected':None,'state':record})
        self.assertEqual(path.read_bytes(),md.encode())
        self.assertFalse(head.exists())
        self.assertEqual(storage(s,'publish',{'expected':None,'state':record}),record)
        meta=json.loads(head.read_bytes())
        self.assertEqual(set(meta),set(record)-{'markdown'}|{'markdownSha256'})
        self.assertEqual(meta['markdownSha256'],sha256(md.encode()).hexdigest())
        old=path.stat()
        newer={**record,'officialRequestId':OID('c'),'revision':2}
        self.assertEqual(storage(s,'publish',{'expected':{'revision':1,'officialRequestId':sid},'state':newer}),newer)
        self.assertEqual(path.stat().st_ino,old.st_ino)
        self.assertEqual(path.stat().st_mtime_ns,old.st_mtime_ns)
        self.assertEqual(storage(s,'result',{'storyId':sid,'officialRequestId':OID('c'),'revision':2}),newer)
        path.write_text('corrupted')
        with self.assertRaises(ValueError):storage(s,'result',{'storyId':sid,'officialRequestId':OID('c'),'revision':2})

    def test_main_markdown_workflow_revises_exact_source_and_updates_metadata_only(self):
        db=self.root/'markdown-planner.sqlite'
        def stage(mark,p,kind):
            return json.loads(subprocess.check_output(['node','--input-type=module','-e',SCRIPT,str(db),OID(mark),
                json.dumps(p),kind,'1'],cwd=REPO))
        create={'schemaVersion':'ngs.story-generate.v1','projectId':'binari','title':'첫 장면','intent':'문을 연다.'}
        claim=stage('a',create,'story.generate')
        db.chmod(0o600);st=db.stat()
        planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        def writer():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,'endpoint':self.origin,
                'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        service=WorkflowStory(planner,writer_factory=writer,stage_path=self.root/'markdown.sqlite')
        raw='# 초안\n\n## 등장인물\n명선\n'
        head=self.data/'stories'/OID('a')/'overview'/'metadata.json'
        source=head.with_name('story.md')
        service.operate('publish',{'claim':claim,'content':{'markdown':raw}})
        self.assertEqual(source.read_bytes(),raw.encode())
        self.assertNotIn('script',json.loads(head.read_text()))
        self.assertEqual(json.loads(head.read_text())['title'],create['title'])
        base={'projectId':'binari','storyId':OID('a'),'expectedRevision':1,'expectedOfficialRequestId':OID('a')}
        claim=stage('b',{**base,'schemaVersion':'ngs.story-revise.v1','title':'입력한 제목','instructions':'본문만 고친다.','cast':[]},'story.revise')
        ctx=service.operate('context',{'claim':claim})
        self.assertEqual(ctx['priorMarkdown'],raw)
        self.assertEqual(ctx['title'],'입력한 제목')
        self.assertNotIn('priorScript',ctx)
        updated=raw.replace('초안','개정')
        service.operate('publish',{'claim':claim,'content':{'markdown':updated}})
        self.assertEqual(source.read_bytes(),raw.encode())
        service.operate('publish',{'claim':claim_publish(db,claim)})
        published=json.loads(head.read_text())
        self.assertEqual(published['title'],'입력한 제목')
        self.assertEqual(published['storyId'],OID('a'))
        self.assertEqual(published['revision'],2)
        self.assertEqual(source.read_bytes(),updated.encode())
        self.assertEqual(set(p.name for p in head.parent.iterdir()),{'story.md','metadata.json'})
        stat=source.stat()
        stale=stage('0',{**base,'schemaVersion':'ngs.story-revise.v1','title':'덮어쓰지 말 것','instructions':'낡은 요청','cast':[]},'story.revise')
        service.operate('publish',{'claim':stale,'content':{'markdown':raw}})
        with self.assertRaisesRegex(ValueError,'STORY_REVISION_OR_PIN_CONFLICT'):
            service.operate('publish',{'claim':claim_publish(db,stale)})
        self.assertEqual(json.loads(head.read_text())['title'],'입력한 제목')
        claim=stage('c',{**base,'expectedRevision':2,'expectedOfficialRequestId':OID('b'),'schemaVersion':'ngs.story-update.v1',
                         'characterReferences':[]},'story.update')
        service.operate('publish',{'claim':claim,'content':{}})
        self.assertEqual(source.read_bytes(),updated.encode())
        self.assertEqual(source.stat().st_mtime_ns,stat.st_mtime_ns)
        self.assertEqual(json.loads(head.read_text())['revision'],3)
        self.assertEqual(json.loads(head.read_text())['title'],'입력한 제목')
        self.assertEqual(service.operate('result',{'officialRequestId':OID('c')})['resultRef'],f"binari/stories/{OID('a')}/overview/metadata.json")

        props=self.data/'props'
        for lid in ('ritual-jar','bell-tool','oil-lamp'):
            folder=props/lid
            folder.mkdir(parents=True)
            (folder/'metadata.json').write_bytes(wire({'schemaVersion':'ngs.prop-pointer.v1','projectId':'binari',
                'propId':lid,'title':lid,'revision':1,'sha256':'a'*64}))
        update={**base,'schemaVersion':'ngs.story-update.v1'}
        claim=stage('d',{**update,'expectedRevision':3,'expectedOfficialRequestId':OID('c'),
                         'propReferences':['ritual-jar','bell-tool','oil-lamp']},'story.update')
        service.operate('publish',{'claim':claim,'content':{}})
        self.assertEqual(json.loads(head.read_text())['propReferences'],['ritual-jar','bell-tool','oil-lamp'])
        claim=stage('e',{**update,'expectedRevision':4,'expectedOfficialRequestId':OID('d'),
                         'characterReferences':[]},'story.update')
        service.operate('publish',{'claim':claim,'content':{}})
        self.assertEqual(json.loads(head.read_text())['propReferences'],['ritual-jar','bell-tool','oil-lamp'])
        claim=stage('f',{**update,'expectedRevision':5,'expectedOfficialRequestId':OID('e'),
                         'propReferences':['oil-lamp']},'story.update')
        service.operate('publish',{'claim':claim,'content':{}})
        self.assertEqual(json.loads(head.read_text())['propReferences'],['oil-lamp'])
        self.assertEqual(source.read_bytes(),updated.encode())
        self.assertEqual(source.stat().st_mtime_ns,stat.st_mtime_ns)
        self.assertTrue(all((props/lid/'metadata.json').exists() for lid in ('ritual-jar','bell-tool','oil-lamp')))
        from project_data_service.workflow_cinematic import CinematicConflict
        missing=stage('7',{**update,'expectedRevision':6,'expectedOfficialRequestId':OID('f'),
                         'propReferences':['not-published']},'story.update')
        with self.assertRaises(CinematicConflict):
            service.operate('publish',{'claim':missing,'content':{}})
        self.assertEqual(json.loads(head.read_text())['propReferences'],['oil-lamp'])

        from background_layer_store import BASE,CATALOG,CATALOG_SCHEMA
        from hashlib import sha256
        layers=self.data/'cinematics'
        ids=['background.layers.'+n*64 for n in ('1','2','3')]
        entries={}
        for bid in ids:
            f=layers/BASE/bid/'source.json'
            f.parent.mkdir(parents=True)
            raw=wire({'id':bid});f.write_bytes(raw)
            entries[bid]={'sha256':sha256(raw).hexdigest()}
        catalog=layers/CATALOG;catalog.parent.mkdir(parents=True)
        catalog.write_bytes(wire({'schemaVersion':CATALOG_SCHEMA,'itemIds':ids,'entries':entries}))
        claim=stage('8',{**update,'expectedRevision':6,'expectedOfficialRequestId':OID('f'),
                         'backgroundReferences':ids},'story.update')
        service.operate('publish',{'claim':claim,'content':{}})
        meta=json.loads(head.read_text())
        self.assertEqual(meta['backgroundReferences'],ids)
        self.assertEqual(meta['propReferences'],['oil-lamp'])
        claim=stage('9',{**update,'expectedRevision':7,'expectedOfficialRequestId':OID('8'),
                         'backgroundReferences':[ids[2]]},'story.update')
        service.operate('publish',{'claim':claim,'content':{}})
        self.assertEqual(json.loads(head.read_text())['backgroundReferences'],[ids[2]])
        self.assertEqual(json.loads(head.read_text())['propReferences'],['oil-lamp'])
        self.assertEqual(source.stat().st_mtime_ns,stat.st_mtime_ns)
        missing=stage('1',{**update,'expectedRevision':8,'expectedOfficialRequestId':OID('9'),
                         'backgroundReferences':['background.layers.'+'f'*64]},'story.update')
        with self.assertRaises(CinematicConflict):
            service.operate('publish',{'claim':missing,'content':{}})
        self.assertTrue(all((layers/BASE/bid/'source.json').exists() for bid in ids))
        derived='background.layers.'+'4'*64
        target=layers/BASE/derived/'source.json';target.parent.mkdir(parents=True)
        derived_bytes=wire({'id':derived,'depthGroup':'regenerate-three','reference':{'bundleId':ids[0]}})
        target.write_bytes(derived_bytes)
        entries[derived]={'sha256':sha256(derived_bytes).hexdigest()}
        catalog.write_bytes(wire({'schemaVersion':CATALOG_SCHEMA,'itemIds':[ *ids, derived ],'entries':entries}))
        variant=stage('2',{**update,'expectedRevision':8,'expectedOfficialRequestId':OID('9'),
                         'backgroundReferences':[ids[2],derived]},'story.update')
        with self.assertRaises(CinematicConflict):
            service.operate('publish',{'claim':variant,'content':{}})
        self.assertEqual(json.loads(head.read_text())['backgroundReferences'],[ids[2]])


    def test_chapter_single_source_and_regeneration(self):
        from hashlib import sha256
        from project_data_service.workflow_cinematic import CinematicConflict
        db=self.root/'chapter-planner.sqlite'
        def stage(mark,p,kind='story.derive'):
            return json.loads(subprocess.check_output(['node','--input-type=module','-e',SCRIPT,str(db),OID(mark),
                json.dumps(p),kind,'1'],cwd=REPO))
        main={'schemaVersion':'ngs.story-generate.v1','projectId':'binari','title':'명선 오프닝','intent':'한 세대의 숙명'}
        claim=stage('a',main,'story.generate')
        db.chmod(0o600);st=db.stat()
        def writer():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,'endpoint':self.origin,
                'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        service=WorkflowStory(PrivatePlannerClaim(str(db),st.st_dev,st.st_ino),writer_factory=writer)
        story='# 명선 오프닝\n\n굿판에 선 명선.\n'
        service.operate('publish',{'claim':claim,'content':{'markdown':story}})
        pp={'id':OID('a'),'revision':1,'officialRequestId':OID('a')}
        chapter={**main,'schemaVersion':'ngs.story-derive','title':'아이를 받던 새벽','intent':'태항아리의 역할',
                 'design':{'kind':'chapter','story':pp,'chapter':None}}
        first=stage('b',chapter)
        self.assertEqual(service.operate('context',{'claim':first}),
                         {'mainStory':{'title':main['title'],'markdown':story},'priorMarkdown':None})
        text='# 아이를 받던 새벽\n\n## 필수 프랍\n태항아리는 기억을 여는 매개다.\n'
        service.operate('publish',{'claim':first,'content':{'markdown':text}})
        folder=self.data/'stories'/OID('a')/'chapters'/OID('b')
        source=folder/'chapter.md'; meta=folder/'metadata.json'
        self.assertEqual(source.read_bytes(),text.encode())
        pin={'storyId':OID('b'),'expectedRevision':1,'expectedOfficialRequestId':OID('b')}
        revision={**chapter,**pin,'intent':'기억의 시작을 더 명확하게'}
        second=stage('c',revision)
        self.assertEqual(service.operate('context',{'claim':second})['priorMarkdown'],text)
        new=text.replace('매개다','유일한 매개다')
        ack=service.operate('publish',{'claim':second,'content':{'markdown':new}})
        self.assertEqual(source.read_bytes(),new.encode())
        self.assertEqual(sorted(p.name for p in folder.iterdir()),['chapter.md','metadata.json'])
        stored=json.loads(meta.read_text())
        self.assertEqual((stored['storyId'],stored['revision'],stored['officialRequestId']), (OID('b'),2,OID('c')))
        self.assertEqual(stored['markdownSha256'],sha256(new.encode()).hexdigest())
        self.assertFalse({'script','markdown','bindings','cast','references'}&stored.keys())
        self.assertEqual(service.operate('result',{'officialRequestId':OID('c')}),ack)
        alternative=stage('e',{**chapter,'intent':'같은 제목의 별도 콘셉트'})
        service.operate('publish',{'claim':alternative,'content':{'markdown':text}})
        self.assertEqual((folder.parent/OID('e')/'chapter.md').read_bytes(),text.encode())
        self.assertEqual(source.read_bytes(),new.encode())
        stale=stage('d',revision)
        with self.assertRaises(CinematicConflict):
            service.operate('context',{'claim':stale})
        self.assertEqual(source.read_bytes(),new.encode())

    def test_existing_main_migration_preserves_id_revision_references_and_renders_exactly(self):
        from unittest.mock import patch
        from story_markdown_migration import migrate
        from story_store import call as storage, publication_proof
        from story_contract import legacy_main_markdown
        from media_store import CinematicProjectStore
        s=CinematicProjectStore(self.data/'cinematics')
        def row(sid):
            return {'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':sid,'officialRequestId':sid,
                    'revision':1,'title':'초반','intent':'마을로 들어선다.',
                    'script':{'roles':[{'id':'guide','label':'명선','description':'가문의 선대'}],
                              'beats':[{'id':'entry','kind':'direction','roleId':None,'text':'','direction':'## 입구\n문이 열린다.'}]},
                    'bindings':{'actors':[],'cinematics':[],'tts':[]}}
        prior=row(OID('a'))
        storage(s,'publish',{'expected':None,'state':prior})
        original={**row(OID('b')),'references':[{'kind':'story','id':OID('a'),'revision':1,'officialRequestId':OID('a')}]}
        storage(s,'publish',{'expected':None,'state':original})
        proof={'storyId':OID('b'),'officialRequestId':OID('b'),'revision':1}
        folder=self.data/'stories'/OID('b')
        head=folder/'overview'
        (head/'story.md').unlink()
        (head/'metadata.json').unlink()
        head.rmdir()
        s.write(folder/'metadata.json',wire(original)+b'\n')
        self.assertEqual(migrate(s,OID('b'))['state'],'ready')
        self.assertFalse((folder/'story.md').exists())
        self.assertEqual(storage(s,'result',proof),original)
        original_proof=publication_proof(original)
        receipt=self.data/'stories'/'.receipts'/OID('b')/(OID('b')+'.json')
        write=s.write
        with patch.object(s,'write',side_effect=lambda p,v: (_ for _ in ()).throw(OSError('interrupt')) if p==receipt else write(p,v)):
            with self.assertRaises(OSError):migrate(s,OID('b'),apply=True)
        self.assertEqual(migrate(s,OID('b'))['state'],'ready_to_finish')
        self.assertEqual(migrate(s,OID('b'),apply=True)['state'],'already_markdown')
        self.assertEqual(migrate(s,OID('b'))['state'],'already_markdown')
        self.assertEqual((folder/'story.md').read_bytes(),legacy_main_markdown(original).encode())
        current=storage(s,'result',proof)
        self.assertEqual(current['references'],original['references'])
        self.assertEqual(current['markdown'],legacy_main_markdown(original))
        self.assertNotIn('script',json.loads((folder/'metadata.json').read_bytes()))
        history=json.loads((self.data/'stories'/'.markdown-migrations'/(OID('b')+'.json')).read_bytes())
        self.assertEqual(history['before'],original_proof)

    def test_character_markdown_migration_preserves_source_and_turns_story_references_into_links(self):
        from character_markdown_migration import migrate
        from story_contract import legacy_character_markdown
        from story_store import call as storage
        from media_store import CinematicProjectStore
        s=CinematicProjectStore(self.data/'cinematics')
        def identity(i):
            return {'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':OID(i),
                    'officialRequestId':OID(i),'revision':1,'title':'명선','intent':'요청'}
        story_body='# 스토리\n\n원문.'
        old={'id':OID('a'),'kind':'character-overview','revision':1,'officialRequestId':OID('a')}
        published={'kind':'overview','category':None,'sourceNpcId':None,'base':None}
        cast={'roles':[{'id':'ms','label':'명선','description':'선대'}],
              'beats':[{'id':'setup','kind':'direction','roleId':None,'text':'','direction':'## 성격\n인자하다.'}]}
        char={**identity('a'),'character':published,'script':cast,'bindings':{'actors':[],'cinematics':[],'tts':[]}}
        plan={**identity('c'),'character':{**published,'kind':'plan','base':{k:v for k,v in old.items() if k!='kind'}},
              'script':cast,'bindings':char['bindings']}
        story={**identity('b'),'markdown':story_body,'references':[old]}
        for row in (char,plan,story):storage(s,'publish',{'expected':None,'state':row})
        for row, head in ((char,self.data/'character-plans'/OID('a')/'overview'),
                          (plan,self.data/'character-plans'/OID('a')/'plans'/OID('c'))):
            for source in head.glob('*.md'):source.unlink()
            s.write(head/'metadata.json',wire(row)+b'\n')
        scope=self.data/'stories'/OID('b')
        for filename in ('story.md','metadata.json'):
            (scope/'overview'/filename).rename(scope/filename)
        (scope/'overview').rmdir()
        before=(scope/'story.md').stat()
        self.assertEqual(migrate(s,[OID('a'),OID('c')],OID('b'))['changed'],3)
        self.assertEqual(migrate(s,[OID('a'),OID('c')],OID('b'),apply=True)['changed'],3)
        self.assertEqual(migrate(s,[OID('a'),OID('c')],OID('b'),apply=True)['changed'],0)
        root=self.data/'character-plans'/OID('a')
        self.assertEqual((root/'overview'/'overview.md').read_text(),legacy_character_markdown(char))
        self.assertEqual((root/'plans'/OID('c')/'plan.md').read_text(),legacy_character_markdown(plan))
        self.assertEqual((scope/'story.md').stat().st_mtime_ns,before.st_mtime_ns)
        self.assertEqual(json.loads((scope/'metadata.json').read_text())['references'],[{'kind':'character-overview','id':OID('a')}])
        latest={**identity('a'),'character':published,'revision':2,'officialRequestId':OID('d'),'markdown':'# 명선\n\n개요 갱신'}
        storage(s,'publish',{'expected':{'revision':1,'officialRequestId':OID('a')},'state':latest})
        ref=storage(s,'result',{'storyId':OID('b'),'officialRequestId':OID('b'),'revision':1})['references'][0]
        self.assertEqual(ref,{'kind':'character-overview','id':OID('a')})
        self.assertEqual((root/'overview'/'overview.md').read_text(),latest['markdown'])
        wrong={**identity('e'),'markdown':'# 문서','references':[{'kind':'character-overview','id':OID('f')}]}
        from server import Conflict
        with self.assertRaises(Conflict):storage(s,'publish',{'expected':None,'state':wrong})
