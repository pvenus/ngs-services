"""PDS-owned Story publication, tied to the exact planned document claim."""
import hashlib
from .story_contract import PATH,CAP,WRITER,TASK,REQUEST,MAP,STATE,OFFICIAL,LIMIT,NPC,exact,match,request,state,script,markdown,dialogue_markdown,legacy_main_markdown,legacy_character_markdown,link_references,empty_bindings,result_ref,request_identity,character_parent,wire
from .filex_read import FilexRead, STORY_GUIDE_BODY, STORY_GUIDE_ID, TTS_GUIDE_INDEX, STORY_NPC_ROOT, STORY_NPC_INDEX, concept_guide_marker, read_flat_concept_guide, digest
from .filex_writer_binding import writer as connect
from .workflow_cinematic import WorkflowCinematic,CinematicConflict,need,serve as serve_workflow
from .workflow_cinematic_sequence import exact_claim,strict_json
from .workflow_save_reservation import save_handoff
from .workflow_markdown_stage import markdown_stage

ROUTES=PATH,PATH+'/result',PATH+'/guide',PATH+'/context'

def is_revision(p):
    return (p['schemaVersion']==MAP['story.revise'] or
            p['schemaVersion']==MAP['character.design'] and p.get('action') in ('regenerate','regenerate-plan') or
            p['schemaVersion']==MAP['prop.document'] and p.get('action')=='regenerate')

def planned(db,oid,*,historical=False,publishing=False):
    need(match(oid,OFFICIAL))
    r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
    need(r is not None and r['request_type'] in REQUEST and r['schema_version']==MAP[r['request_type']] and r['project_id']=='binari' and
         r['state']=='planned' and r['reason'] in (None,'RS_COMPLETED'))
    raw=r['payload'].encode();p=strict_json(raw)
    need(hashlib.sha256(raw).hexdigest()==r['payload_sha256'])
    need(request(p,r['request_type'],historical=historical))
    revise=is_revision(p)
    rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 3',(oid,)).fetchall()
    bykey={row['task_key']:row for row in rows}
    old=historical and revise and len(rows)==1 and TASK in bykey and bykey[TASK]['status']=='completed'
    staged=revise and not old
    need(len(rows)==(2 if staged else 1) and (not publishing or staged))
    key='markdown_revise' if staged else TASK
    doc=bykey.get(key)
    need(doc and doc['task_id']=='workflow.task.'+digest([oid,key]) and doc['task_type']==r['request_type'] and
         doc['worker_type']=='document' and all(doc[col] is None for col in doc.keys() if col.startswith('depends_on_task_id')) and
         doc['task_input']==r['payload'])
    t=doc
    if staged:
        output=bykey.get('markdown_publish')
        need(output and output['task_id']=='workflow.task.'+digest([oid,'markdown_publish']) and
             output['task_type']=='markdown.revise.publish' and output['worker_type']=='file' and output['task_input']==r['payload'] and
             output['depends_on_task_id']==doc['task_id'] and
             all(output[col] is None for col in output.keys() if col.startswith('depends_on_task_id_')))
        if publishing or historical:
            need(doc['status']=='completed' and match(doc['result_ref'],r'markdown[.]transient[.][a-f0-9]{64}'))
            t=output
        else:need(output['status']=='pending')
    return r,t,p

class WorkflowStory(WorkflowCinematic):
    def __init__(self,planner,*,writer_factory=None,audio_factory=None,source_reader=FilexRead,stage_path=None):
        super().__init__(planner,writer_factory=writer_factory or (lambda:connect('cinematics')))
        self.audio_factory=audio_factory or (lambda:connect('audio'))
        self.source_reader=source_reader
        self.stage_path=stage_path

    def authoring_guide(self):
        with self.source_reader() as source:
            try:
                targets=getattr(source,'concept_targets',{})
                if targets:return read_flat_concept_guide(source,targets[STORY_GUIDE_ID],None)
                try:
                    index=strict_json(source.get(TTS_GUIDE_INDEX,256*1024))
                except FileNotFoundError:
                    return read_flat_concept_guide(source,STORY_GUIDE_ID,STORY_GUIDE_BODY)
                summary=concept_guide_marker(source,index,STORY_GUIDE_ID)
                hierarchy=index['document']['hierarchy']
                need(STORY_GUIDE_ID in index['sectionIds'] and STORY_GUIDE_ID not in hierarchy['archivedCategoryIds'] and
                     summary.get('mode')=='authored' and summary.get('title')=='스토리 작성 가이드')
                raw=source.get(STORY_GUIDE_BODY,12000)
                sha=hashlib.sha256(raw).hexdigest()
                markdown=raw.decode('utf-8')
                need(summary['sha256']==sha and bool(markdown.strip()))
            except (OSError,KeyError,TypeError,ValueError,AttributeError) as exc:
                raise CinematicConflict('STORY_AUTHORING_GUIDE_UNAVAILABLE') from exc
        return {'sha256':sha,'markdown':markdown}

    def npc_context(self,cast):
        ids=list(dict.fromkeys(r['npcId'] for r in cast if r['npcId'] is not None))
        if not ids:return []
        try:
            with self.source_reader() as source:
                root=strict_json(source.get(STORY_NPC_INDEX,1024*1024))
                order=root['characterOrder']
                need(type(order)is list and all(npc in order and match(npc,NPC) for npc in ids))
                result=[]
                for npc in ids:
                    base=STORY_NPC_ROOT+npc+'/'
                    record=strict_json(source.get(base+'metadata.json',1024*1024))
                    need(record.get('id')==npc and type(record.get('name'))is str and record.get('status') not in ('deleted','archived'))
                    fields=('name','role','summary','publicFace','actualTruth','desire','fear','values','belief','behavior','voice','arc','relationships')
                    profile={k:record[k][:600] for k in fields if type(record.get(k))is str and record[k].strip()}
                    category_ids=record.get('planningCategoryOrder',[])
                    need(type(category_ids)is list and len(category_ids)<=128)
                    # Overview usually comes first; never read other planning markdown or media.
                    overview=None
                    for cid in category_ids:
                        need(match(cid,NPC))
                        row=strict_json(source.get(base+'planning/'+cid+'.json',128*1024))
                        if row.get('id')!=cid or row.get('planningRole')!='overview' or row.get('lifecycleState')=='deleted':continue
                        if row.get('contentFormat')=='markdown.v1':
                            raw=source.get(base+'planning/'+cid+'/content.md',64000)
                            need(hashlib.sha256(raw).hexdigest()==row.get('contentSha256'))
                            overview=raw.decode('utf-8')
                        else:overview=row.get('content')
                        need(type(overview)is str and bool(overview.strip()))
                        break
                    result.append({'npcId':npc,'profile':profile,**({'overview':overview[:3200]} if overview else {})})
                return result
        except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            raise CinematicConflict('STORY_NPC_PLAN_UNAVAILABLE') from exc

    def current_base(self,p):
        expected={'revision':p['expectedRevision'],'officialRequestId':p['expectedOfficialRequestId']}
        prior=self.storage('result',{'storyId':p['storyId'],**expected,'current':True},missing=True)
        if not state(prior) or prior['storyId']!=p['storyId'] or any(prior[k]!=v for k,v in expected.items()):
            raise CinematicConflict('STORY_REVISION_OR_PIN_CONFLICT')
        return expected,prior

    def read_design_pin(self,pin,is_character=False,is_prop=False):
        v=self.storage('result',{'storyId':pin['id'],'revision':pin['revision'],
                                 'officialRequestId':pin['officialRequestId'],'current':True,**({'character':True} if is_character else {'propDocument':True} if is_prop else {})},missing=True)
        if not state(v) or any(v[k]!=pin[p] for k,p in [('storyId','id'),('revision','revision'),('officialRequestId','officialRequestId')]):
            raise CinematicConflict('STORY_REVISION_OR_PIN_CONFLICT')
        return v
    def ordered_references(self,refs):
        result=[]
        for pin in refs:
            if pin['kind']=='story':
                bundle=self.storage('result',{'storyId':pin['id'],'revision':pin['revision'],
                                               'officialRequestId':pin['officialRequestId'],'bundle':True},missing=True)
                need(exact(bundle,('main','chapters','dialogues')) and state(bundle['main']))
                v=bundle['main']
                need('design' not in v and all(v[k]==pin[p] for k,p in [('storyId','id'),('revision','revision'),('officialRequestId','officialRequestId')]))
                item={'kind':'story','title':v['title'],'markdown':v['markdown'] if 'markdown' in v else legacy_main_markdown(v)}
                for kind,group in (('chapter','chapters'),('dialogue','dialogues')):
                    need(type(bundle[group]) is list)
                    item[group]=[]
                    for child in bundle[group]:
                        need(state(child) and child['design']['kind']==kind and child['design']['story']['id']==v['storyId'])
                        row={'id':child['storyId'],'title':child['title']}
                        if kind=='dialogue':row['chapterId']=child['design']['chapter']['id']
                        row.update({'markdown':child['markdown']} if 'markdown' in child else {'script':child['script']})
                        item[group].append(row)
                result.append(item)
                continue
            v=self.read_design_pin(pin,pin['kind'].startswith('character-'))
            found='character-'+v['character']['kind'] if v.get('character') else v.get('design',{}).get('kind','story')
            need(pin['kind']==found)
            item={'kind':pin['kind'],'title':v['title']}
            if found=='story':
                item['markdown']=v['markdown'] if 'markdown' in v else legacy_main_markdown(v)
            elif found.startswith('character-'):
                item['markdown']=v['markdown'] if 'markdown' in v else legacy_character_markdown(v)
            elif 'markdown' in v:item['markdown']=v['markdown']
            else:item['script']=v['script']
            result.append(item)
        if len(wire(result))>450*1024:raise CinematicConflict('STORY_CONTINUITY_TOO_LARGE')
        return result

    def design_sources(self,design):
        parent=self.read_design_pin(design['story'])
        need('design' not in parent)
        chapter=self.read_design_pin(design['chapter']) if design['chapter'] else None
        if chapter:
            need(chapter.get('design',{}).get('kind')=='chapter' and chapter['design']['story']['id']==parent['storyId'])
        return {'mainStory':{'title':parent['title'],'markdown':parent['markdown'] if 'markdown' in parent else legacy_main_markdown(parent)},
                'chapter':{'title':chapter['title'],**({'markdown':chapter['markdown']} if 'markdown' in chapter else {'script':chapter['script']})} if chapter else None}

    def derived_context(self,p):
        context=self.design_sources(p['design'])
        if p['design']['kind']=='chapter':
            if 'storyId' not in p:return {'mainStory':context['mainStory'],'priorMarkdown':None}
            _,prior=self.current_base(p)
            need(prior.get('design',{}).get('kind')=='chapter' and prior['design']['story']['id']==p['design']['story']['id'] and prior['title']==p['title'])
            return {'mainStory':context['mainStory'],'priorMarkdown':prior['markdown'] if 'markdown' in prior else legacy_main_markdown(prior)}
        need(context['chapter'] is not None and 'markdown' in context['chapter'])
        pin=p['design']['story']
        cast=self.storage('result',{'storyId':pin['id'],'revision':pin['revision'],
                                    'officialRequestId':pin['officialRequestId'],'dialogueCharacters':True})
        def valid_doc(doc):
            return exact(doc,('title','markdown')) and isinstance(doc['title'],str) and bool(doc['title'].strip()) and markdown(doc['markdown'])
        need(exact(cast,('characters',)) and type(cast['characters']) is list and
             all(exact(row,('overview','plans')) and valid_doc(row['overview']) and type(row['plans']) is list and
                 all(valid_doc(doc) for doc in row['plans']) for row in cast['characters']))
        result={**context,'characters':cast['characters']}
        need(len(wire(result))<512*1024)
        return result

    def require_image_npcs(self, npc_ids):
        if not npc_ids:return
        try:
            with self.source_reader() as source:
                index=strict_json(source.get(STORY_NPC_INDEX,1024*1024))
                need(type(index['characterOrder']) is list and set(npc_ids)<=set(index['characterOrder']))
                for npc_id in npc_ids:
                    npc=strict_json(source.get(STORY_NPC_ROOT+npc_id+'/metadata.json',1024*1024))
                    need(npc['id']==npc_id and npc.get('status') not in ('deleted','archived'))
        except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            raise CinematicConflict('STORY_NPC_PLAN_UNAVAILABLE') from exc

    def character_context(self,p):
        source=self.read_design_pin(p['source'],True) if p['source'] else None
        if source:
            subject=source.get('character',{})
            if p['action']=='regenerate-plan':
                need(subject.get('kind')=='plan' and subject['base']['id']==p['parentId'])
            else:need(subject.get('kind')=='overview')
        prior={'title':source['title'],'markdown':source['markdown'] if 'markdown' in source else legacy_character_markdown(source),'intent':source['intent']} if source else None
        seed=p['sourceNpcId']
        npc=self.npc_context([{'npcId':seed}])[0] if seed else None
        return {'priorCharacter':prior,'seedNpc':npc},source

    @staticmethod
    def revised_bindings(prior,updated):
        roles={r['id'] for r in updated['roles']}
        before={b['id']:b for b in prior['script']['beats']}
        after={b['id']:b for b in updated['beats']}
        old=prior['bindings']
        return {'actors':[pin for pin in old['actors'] if pin['roleId'] in roles],
                'cinematics':[pin for pin in old['cinematics'] if after.get(pin['beatId'],{}).get('kind')=='cinematic'],
                'tts':[pin for pin in old['tts'] if before[pin['beatId']]==after.get(pin['beatId'])]}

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
                need(p['schemaVersion'] in (MAP['story.generate'],MAP['story.revise'],MAP['story.derive'],MAP['character.design']) and p.get('action')!='link-npc')
                # Filex I/O is outside the planner snapshot.
                return self.authoring_guide()
        if op=='context':
            need(exact(packet,('claim',)))
            with exact_claim(self.planner,packet['claim'],planned) as (_,p):
                if p['schemaVersion']==MAP['prop.document']:
                    need(p['action'] in ('generate','regenerate'))
                    prior=self.read_design_pin(p['source'],is_prop=True) if p['source'] else None
                    need(prior is None or 'propDocument' in prior and 'markdown' in prior)
                    return {'priorMarkdown':prior['markdown'] if prior else None}
                if p['schemaVersion']==MAP['character.design']:
                    need(p['action']!='link-npc')
                    return self.character_context(p)[0]
                refs={'continuity':self.ordered_references(p['references'])} if 'references' in p else {}
                if p['schemaVersion']==MAP['story.derive']:
                    return {**self.derived_context(p),**refs}
                revise=p['schemaVersion']==MAP['story.revise']
                need(revise or p['schemaVersion']==MAP['story.generate'] and ('cast' in p or 'references' in p))
                context={'npcs':self.npc_context(p.get('cast',[])),**refs}
                if revise:
                    _,prior=self.current_base(p)
                    need('design' not in prior and 'character' not in prior)
                    context['priorMarkdown']=prior['markdown'] if 'markdown' in prior else legacy_main_markdown(prior)
                    context['title']=p.get('title',prior['title'])
                    context['intent']=prior['intent']
                return context
        if op=='result':
            need(exact(packet,('officialRequestId',)));oid=packet['officialRequestId']
            with self.planner.snapshot() as db:
                _,task,p=planned(db,oid,historical=True)
                is_character,sid,revision=request_identity(p,oid)
                parent=character_parent(p)
                is_prop=p['schemaVersion']==MAP['prop.document']
                expected_ref=result_ref(sid,is_character,parent,p.get('design'),is_prop)
                stored_result_ref=task['result_ref']
                # Old completed task rows are immutable; prove them at the relocated head.
                legacy_kind='character-designs' if is_character else 'stories'
                historical_ref=f'binari/cinematics/{legacy_kind}/{sid}/metadata.json'
                need(task['status']=='completed' and stored_result_ref in ((expected_ref,) if is_prop else (expected_ref,historical_ref,*(() if is_character else (f'binari/stories/{sid}/metadata.json',)))))
            published=self.storage('result',{'storyId':sid,'officialRequestId':oid,'revision':revision+1,**({'character':True} if is_character else {'propDocument':True} if is_prop else {})},missing=True)
            if published is None:raise FileNotFoundError('Story publication not found')
            if exact(published,('storyId','officialRequestId','revision','sha256')):
                need(published['storyId']==sid and published['officialRequestId']==oid and
                     published['revision']==revision+1 and match(published['sha256'],r'[a-f0-9]{64}'))
            else:self.verify(p,oid,published)
        else:
            publishing=op=='publish' and exact(packet,('claim',))
            need((publishing and exact(packet,('claim',))) or
                 (op=='publish' and exact(packet,('claim','content')) and type(packet['content'])is dict))
            claim=packet['claim']
            graph=(lambda db,oid:planned(db,oid,publishing=True)) if publishing else planned
            if not publishing:
                with exact_claim(self.planner,claim,planned) as (_,p):
                    if is_revision(p):
                        content=packet['content']
                        need(exact(content,('markdown',)) and markdown(content['markdown']))
                        with save_handoff(self.planner,claim,require_reservation=True) as reserved:
                            ref=markdown_stage(self.stage_path,claim['taskId'],artifact=content)
                            reserved.complete(ref)
                        return {'ok':True,'resultRef':ref}
            with exact_claim(self.planner,claim,graph) as (oid,p), save_handoff(self.planner,claim,require_reservation=True) as reserved:
                if publishing:
                    with self.planner.snapshot() as db:
                        t=db.execute('SELECT task_id,result_ref FROM workflow_tasks WHERE official_request_id=? AND task_key=?',
                                     (oid,'markdown_revise')).fetchone()
                    packet={**packet,'content':markdown_stage(self.stage_path,t['task_id'],ref=t['result_ref'])}
                is_character,sid,revision=request_identity(p,oid)
                is_prop=p['schemaVersion']==MAP['prop.document']
                if publishing:
                    prior_receipt=self.storage('result',{'storyId':sid,'officialRequestId':oid,'revision':revision+1,'current':True,
                                              **({'character':True} if is_character else {'propDocument':True} if is_prop else {})},missing=True)
                    if prior_receipt is not None:
                        self.verify(p,oid,prior_receipt)
                        need(prior_receipt.get('markdown')==packet['content']['markdown'])
                        ref=result_ref(sid,is_character,character_parent(p),p.get('design'),is_prop)
                        reserved.complete(ref)
                        return {'ok':True,'resultRef':ref}
                expect=None;intent=p.get('intent');title=p.get('title');bindings=empty_bindings();previous_title=None
                md=None;authored=None;cast=None
                main=p['schemaVersion'] in (MAP['story.generate'],MAP['story.revise'])
                chapter_md=p.get('design',{}).get('kind')=='chapter'
                dialogue_md=p.get('design',{}).get('kind')=='dialogue'
                resource_edit=any(k in p for k in ('propReferences','backgroundReferences','propDocumentReferences'))
                reference_edit=resource_edit or 'characterReferences' in p or 'storyReferences' in p
                content=packet['content']
                link_edit=(is_character and p['action']=='link-npc') or (is_prop and p['action']=='link-images')
                if link_edit:need(exact(content,()))
                elif main or is_character or is_prop or chapter_md or dialogue_md:
                    need(exact(content,('markdown',)) and (dialogue_markdown(content['markdown']) if dialogue_md else markdown(content['markdown'])))
                    md=content['markdown']
                elif reference_edit:need(exact(content,()))
                else:
                    need(exact(content,('script',)) and script(content['script']))
                    authored=content['script'];cast=p.get('cast')
                if is_character:
                    if link_edit:
                        base=self.read_design_pin(p['source'],True)
                        need(base['character']['kind']=='overview' and 'markdown' in base)
                        self.require_image_npcs([npc for npc in p['imageNpcIds'] if npc not in base['character'].get('imageNpcIds',[])])
                        md=base['markdown']
                    else:_,base=self.character_context(p)
                    if p['action'] in ('regenerate','regenerate-plan','link-npc'):
                        expect={'revision':base['revision'],'officialRequestId':base['officialRequestId']}
                        need(p['title']==base['title'])
                        title=base['title'];intent=base['intent']
                if is_prop:
                    base=self.read_design_pin(p['source'],is_prop=True) if p['source'] else None
                    if base:
                        need('propDocument' in base and 'markdown' in base and base['title']==p['title'])
                        expect={'revision':base['revision'],'officialRequestId':base['officialRequestId']}
                        title=base['title'];intent=base['intent']
                    if link_edit:md=base['markdown']
                if 'storyId' in p:
                    expect,prior=self.current_base(p)
                    intent=prior['intent'];title=prior['title']
                    if p['schemaVersion']==MAP['story.revise'] and p.get('title',title)!=title:
                        previous_title=title
                        title=p['title']
                    if reference_edit:
                        need('design' not in prior and 'character' not in prior and (not resource_edit or 'markdown' in prior))
                        if 'markdown' in prior:md=prior['markdown']
                        else:authored=prior['script'];bindings=prior['bindings'];cast=prior.get('cast')
                    elif chapter_md:need(prior.get('design',{}).get('kind')=='chapter')
                    elif main:
                        need('design' not in prior and 'character' not in prior and prior.get('bindings',empty_bindings())==empty_bindings()
                             and not any(b['kind']=='dialogue' for b in prior.get('script',{}).get('beats',[])))
                    else:
                        need(authored==p['script'] and 'script' in prior)
                        bindings=p['bindings']
                        if 'cast' in prior:
                            roles={r['id'] for r in authored['roles']}
                            cast=[line for line in prior['cast'] if line['id'] in roles]
                proposed={'schemaVersion':STATE,'projectId':'binari','storyId':sid,'officialRequestId':oid,
                          'revision':revision+1,'title':title,'intent':intent,
                          **({'markdown':md} if md is not None else {'script':authored,'bindings':bindings})}
                if is_character:
                    if link_edit:
                        proposed['character']={k:v for k,v in base['character'].items() if k!='imageNpcIds'}
                        if p['imageNpcIds']:proposed['character']['imageNpcIds']=p['imageNpcIds']
                    elif p['action']=='regenerate-plan':
                        proposed['character']=base['character']
                    else:
                        proposed['character']={'kind':'plan' if p['action']=='plan' else 'overview','category':None,
                                               'base':p['source'] if p['action']=='plan' else None,
                                               'sourceNpcId':p['sourceNpcId'] or (base['character']['sourceNpcId'] if base else None)}
                        if p['action']=='regenerate' and 'imageNpcIds' in base['character']:
                            proposed['character']['imageNpcIds']=base['character']['imageNpcIds']
                if is_prop:proposed['propDocument']={'imagePropIds':p['imagePropIds'] if link_edit else base['propDocument']['imagePropIds'] if base else []}
                if cast is not None:proposed['cast']=cast
                if 'storyId' in p and not chapter_md:
                    for key in ('propReferences','backgroundReferences','propDocumentReferences'):
                        links=p[key] if key in p else prior.get(key)
                        if links:proposed[key]=links
                if 'characterReferences' in p:
                    old=prior.get('references',[])
                    selected=p['characterReferences']
                    merged=[r for r in old if not r['kind'].startswith('character-')]+selected
                    if merged:proposed['references']=merged
                elif 'storyReferences' in p:
                    merged=[r for r in prior.get('references',[]) if r['kind'].startswith('character-')]+[
                        {'kind':'story','id':sid} for sid in p['storyReferences']]
                    if merged:proposed['references']=merged
                elif 'references' in p:
                    if p['references']:
                        # Full context is read for rendering; publication checks the
                        # selected heads without downloading their child narratives again.
                        for ref in p['references']:self.read_design_pin(ref,ref['kind'].startswith('character-'))
                        proposed['references']=link_references(p['references']) if main else p['references']
                elif 'storyId' in p and p['schemaVersion'] in (MAP['story.update'],MAP['story.revise']) and 'references' in prior:
                    proposed['references']=link_references(prior['references'])
                if p['schemaVersion']==MAP['story.derive']:
                    self.derived_context(p)
                    proposed['design']=p['design']
                    need(md is not None and authored is None and cast is None)
                need(state(proposed))
                if 'script' in proposed:self.verify_dialogues(proposed)
                # The verified request is the title authority; the document worker submits Markdown only.
                publication={'expected':expect,'state':proposed}
                if previous_title is not None:publication['previousTitle']=previous_title
                published=self.storage('',publication)
                self.verify(p,oid,published)
                need(published['title']==title and published['intent']==intent)
                parent=character_parent(p)
                stored_result_ref=result_ref(sid,is_character,parent,p.get('design'),is_prop)
                reserved.complete(stored_result_ref)
        return {'ok':True,'resultRef':stored_result_ref}

    @staticmethod
    def verify(p,oid,v):
        is_character,sid,revision=request_identity(p,oid)
        if p['schemaVersion']==MAP['prop.document']:
            need(state(v) and v['storyId']==sid and v['officialRequestId']==oid and v['revision']==revision+1 and
                 'propDocument' in v and 'markdown' in v and v['title']==p['title'] and
                 (p['action']!='link-images' or v['propDocument']['imagePropIds']==p['imagePropIds']))
            return
        if is_character:
            need(state(v) and v['storyId']==sid and v['officialRequestId']==oid and v['revision']==revision+1 and
                 v['character']['kind']==('plan' if p['action'] in ('plan','regenerate-plan') else 'overview') and
                 (v['character']['base']['id']==p['parentId'] if p['action']=='regenerate-plan' else
                  v['character']['category'] is None and v['character']['base']==(p['source'] if p['action']=='plan' else None)))
            if p['action']=='link-npc':
                need(v['character'].get('imageNpcIds',[])==p['imageNpcIds'] and 'markdown' in v)
            return
        need(state(v) and v['storyId']==sid and v['officialRequestId']==oid and
             v['revision']==revision+1 and
             (p['schemaVersion']!=MAP['story.revise'] or 'title' not in p or v['title']==p['title']) and
             ('backgroundReferences' not in p or 'markdown' in v and v.get('backgroundReferences',[])==p['backgroundReferences']) and
             ('propDocumentReferences' not in p or 'markdown' in v and v.get('propDocumentReferences',[])==p['propDocumentReferences']) and
             ('propReferences' not in p or 'markdown' in v and v.get('propReferences',[])==p['propReferences']) and
             ('characterReferences' not in p or [r for r in v.get('references',[]) if r['kind'].startswith('character-')]==p['characterReferences']) and
             ('storyReferences' not in p or [r['id'] for r in v.get('references',[]) if r['kind']=='story']==p['storyReferences']) and
             ('markdown' in v or 'cast' not in p or v.get('cast')==p['cast']) and v.get('design')==p.get('design') and ('references' not in p or v.get('references',[])==(link_references(p['references']) if 'markdown' in v else p['references'])) and
             (v.get('script')==p['script'] and v.get('bindings')==p['bindings'] if p['schemaVersion']==MAP['story.update'] and 'characterReferences' not in p and 'propReferences' not in p and 'backgroundReferences' not in p and 'propDocumentReferences' not in p and 'storyReferences' not in p else
              'storyId' in p or v['title']==p['title'] and v['intent']==p['intent'] and v.get('bindings',empty_bindings())==empty_bindings()))

def serve(handler):
    return serve_workflow(handler,attribute='workflow_story',path=PATH,capability=CAP,body_limits={PATH:LIMIT})
