"""PDS-owned Story publication, tied to the exact planned document claim."""
import hashlib
from .story_contract import PATH,CAP,WRITER,TASK,REQUEST,MAP,STATE,OFFICIAL,LIMIT,exact,match,request,state,script,empty_bindings,result_ref
from .filex_read import FilexRead, STORY_GUIDE_BODY, STORY_GUIDE_ID, TTS_GUIDE_INDEX, digest
from .filex_writer_binding import writer as connect
from .workflow_cinematic import WorkflowCinematic,CinematicConflict,need,serve as serve_workflow
from .workflow_cinematic_sequence import exact_claim,strict_json
from .workflow_save_reservation import save_handoff

ROUTES=PATH,PATH+'/result',PATH+'/guide'

def planned(db,oid):
    need(match(oid,OFFICIAL))
    r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
    need(r is not None and r['request_type'] in REQUEST and r['schema_version']==MAP[r['request_type']] and r['project_id']=='binari' and
         r['state']=='planned' and r['reason'] in (None,'RS_COMPLETED'))
    raw=r['payload'].encode();p=strict_json(raw)
    need(request(p,r['request_type']) and hashlib.sha256(raw).hexdigest()==r['payload_sha256'])
    rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(oid,)).fetchall()
    need(len(rows)==1);t=rows[0]
    need(t['task_id']=='workflow.task.'+digest([oid,TASK]) and t['task_key']==TASK and t['task_type']==r['request_type'] and
         t['worker_type']=='document' and all(t[col] is None for col in t.keys() if col.startswith('depends_on_task_id')) and
         t['task_input']==r['payload'])
    return r,t,p

class WorkflowStory(WorkflowCinematic):
    def __init__(self,planner,*,writer_factory=None,audio_factory=None,source_reader=FilexRead):
        super().__init__(planner,writer_factory=writer_factory or (lambda:connect('cinematics')))
        self.audio_factory=audio_factory or (lambda:connect('audio'))
        self.source_reader=source_reader

    def authoring_guide(self):
        with self.source_reader() as source:
            index=strict_json(source.get(TTS_GUIDE_INDEX,256*1024))
            try:
                summary=index['_markdownSections'][STORY_GUIDE_ID]
                hierarchy=index['document']['hierarchy']
                need(STORY_GUIDE_ID in index['sectionIds'] and STORY_GUIDE_ID not in hierarchy['archivedCategoryIds'] and
                     summary.get('mode')=='authored' and summary.get('title')=='스토리 작성 가이드')
                raw=source.get(STORY_GUIDE_BODY,12000)
                sha=hashlib.sha256(raw).hexdigest()
                markdown=raw.decode('utf-8')
                need(summary['sha256']==sha and bool(markdown.strip()))
            except (KeyError,TypeError,ValueError,AttributeError) as exc:
                raise CinematicConflict('STORY_AUTHORING_GUIDE_UNAVAILABLE') from exc
        return {'sha256':sha,'markdown':markdown}

    def verify_dialogues(self,story):
        bindings=story['bindings']
        if not bindings['tts']:return
        lines={beat['id']:beat for beat in story['script']['beats']}
        actors={pin['roleId']:pin['actorId'] for pin in bindings['actors']}
        with self.audio_factory() as tx:
            for pin in bindings['tts']:
                line=lines[pin['beatId']]
                actor=actors.get(line['roleId'])
                if actor is None:raise CinematicConflict('STORY_TTS_PIN_UNAVAILABLE')
                # Whole Story revision changes on binding save; match the exact line and actor.
                proof={'voiceId':pin['voiceId'],'sha256':pin['sha256'],'storyId':story['storyId'],
                       'lineId':line['id'],'lineTextSha256':hashlib.sha256(line['text'].encode()).hexdigest(),
                       'directionSha256':hashlib.sha256(line['direction'].encode()).hexdigest(),'actorId':actor}
                try:result=tx.call('POST','/v1/workflow/audio-tts/story-pin',proof,missing=True)
                except ValueError as e:
                    raise CinematicConflict('STORY_TTS_PIN_UNAVAILABLE') from e
                if result!={'ok':True}:raise CinematicConflict('STORY_TTS_PIN_UNAVAILABLE')

    def ready(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:
            caps=tx.capabilities()
            return caps.get('namespace')=='canonical-files/binari/cinematics/' and caps.get('workflowStoryV1') is True

    def storage(self,op,body,*,missing=False):
        with self.writer_factory() as tx:
            try:return tx.call('POST',WRITER+('/'+op if op else ''),body,missing=missing)
            except ValueError as e:
                if str(e)=='KNOWLEDGE_SOURCE_CHANGED':raise CinematicConflict('STORY_REVISION_OR_PIN_CONFLICT') from None
                raise

    def operate(self,op,packet):
        if op=='guide':
            need(exact(packet,('claim',)))
            with exact_claim(self.planner,packet['claim'],planned) as (_,p):
                need(p['schemaVersion']==MAP['story.generate'])
                # Filex I/O is outside the planner snapshot.
                return self.authoring_guide()
        if op=='result':
            need(exact(packet,('officialRequestId',)));oid=packet['officialRequestId']
            with self.planner.snapshot() as db:
                _,task,p=planned(db,oid)
                sid=p.get('storyId',oid)
                need(task['status']=='completed' and task['result_ref']==result_ref(sid))
            published=self.storage('result',{'storyId':sid,'officialRequestId':oid,'revision':p.get('expectedRevision',0)+1},missing=True)
            if published is None:raise FileNotFoundError('Story publication not found')
            self.verify(p,oid,published)
        else:
            need(op=='publish' and exact(packet,('claim','content')) and exact(packet['content'],('script',)) and script(packet['content']['script']))
            with exact_claim(self.planner,packet['claim'],planned) as (oid,p), save_handoff(self.planner,packet['claim'],require_reservation=True) as reserved:
                sid=p.get('storyId',oid)
                expect=None;intent=p.get('intent');title=p.get('title');bindings=empty_bindings()
                if 'storyId' in p:
                    expect={'revision':p['expectedRevision'],'officialRequestId':p['expectedOfficialRequestId']}
                    need(packet['content']['script']==p['script'])
                    prior=self.storage('result',{'storyId':sid,**expect},missing=True)
                    if prior is None:raise CinematicConflict('STORY_REVISION_OR_PIN_CONFLICT')
                    need(state(prior) and prior['storyId']==sid and all(prior[k]==v for k,v in expect.items()))
                    intent=prior['intent'];title=prior['title'];bindings=p['bindings']
                proposed={'schemaVersion':STATE,'projectId':'binari','storyId':sid,'officialRequestId':oid,
                          'revision':p.get('expectedRevision',0)+1,'title':title,'intent':intent,'script':packet['content']['script'],'bindings':bindings}
                need(state(proposed))
                self.verify_dialogues(proposed)
                published=self.storage('',{'expected':expect,'state':proposed})
                self.verify(p,oid,published)
                need(published['title']==title and published['intent']==intent)
                reserved.complete(result_ref(sid))
        return {'ok':True,'resultRef':result_ref(sid)}

    @staticmethod
    def verify(p,oid,v):
        need(state(v) and v['storyId']==p.get('storyId',oid) and v['officialRequestId']==oid and
             v['revision']==p.get('expectedRevision',0)+1 and
             (v['script']==p['script'] and v['bindings']==p['bindings'] if 'storyId' in p else
              v['title']==p['title'] and v['intent']==p['intent'] and v['bindings']==empty_bindings()))

def serve(handler):
    return serve_workflow(handler,attribute='workflow_story',path=PATH,capability=CAP,body_limits={PATH:LIMIT})
