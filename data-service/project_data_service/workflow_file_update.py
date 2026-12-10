from .puzzle_production_contract import TARGET as RECIPE_TARGET, SCHEMA as RECIPE_SCHEMA, catalogue as valid_recipes
"""One official full JSON metadata replacement, through typed storage adapters."""
import base64,hashlib,re,time
from .ritual_assembly_contract import TARGET as RITUAL_TARGET, SCHEMA as RITUAL_SCHEMA, valid as valid_ritual
from .title_contract import MAX_REV as TITLE_MAX_REV,result_ref as title_ref,title_meta,state as title_state
from .workflow_title import storage as title_storage
from .workflow_save_reservation import save_handoff
from .workflow_framework import PLACEMENT_WRITER,MAP_START_WRITER,background_placement_writer
from .filex_read import canonical,digest
from .workflow_cinematic import WorkflowCinematic,CinematicConflict,need,keys,match,serve as serve_workflow
from .workflow_cinematic_sequence import exact_claim,strict_json,OFFICIAL,SAFE_INT
from .filex_writer_binding import writer as connect
from .assembly_contract import content as assembly_content,MAX_REV as ASSEMBLY_MAX_REV,SPIRIT_TYPE,playable,affected_conditions_exist,definitions_preserved,state as assembly_state,story_targets
from .workflow_assembly import WRITER as ASSEMBLY_WRITER,ref as assembly_ref
from .workflow_map import WRITER as MAP_WRITER,graph_valid, preserve_perspective,changed_decoration_pins,ref as map_ref

PATH='/v1/storage/workflow-file-update'
CAP='workflow.file-update.v1'
ROUTES=(PATH,PATH+'/result',PATH+'/asset',PATH+'/read')
TYPE='file.update'
SCHEMA='ngs.file-update.v1'
KEY='file_update'
MAP_ROOT='canonical-files/binari/cinematics/maps'
ASSEMBLY_ROOT='canonical-files/binari/cinematics/assemblies'
TITLE_ROOT='canonical-files/binari/ui/titles'
SPRITE_ROOT='canonical-files/binari/npcs'
PLACEMENT_ROOT='canonical-files/binari/cinematics/background-layer-sets'
SPRITE_BATCH=r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}/spritesheets/request\.official\.[a-f0-9]{64}/(?:n|ne|e|se|s|sw|w|nw)/(?:quarter|pixel|source)/frames'
SPRITE_STAGES=('position','reorder','delete-renumber')
def stage_key(stage):return 'sprite_frames_'+stage.replace('-','_')
def private_ref(oid,stage):return 'ngs-private:npc-spritesheet/'+oid+'/'+stage

def valid_pin(p):
    return keys(p,('revision','officialRequestId')) and type(p['revision']) is int and 1<=p['revision']<SAFE_INT and match(p['officialRequestId'],OFFICIAL)

class MapMetadata:
    def accepts_id(self,mid):
        return match(mid,OFFICIAL)
    def validate(self,content):
        return graph_valid(content)
    def result_ref(self,mid,rev):
        return map_ref(mid,rev)
    def read(self,provider,mid,rev):
        return provider.storage(MAP_WRITER+'/revision',{'mapId':mid,'revision':rev})
    def logical_content(self,prior,content):
        result=preserve_perspective(prior,content)
        if 'decorations' in prior and 'decorations' not in result:result['decorations']=prior['decorations']
        return graph_valid(result)
    def write(self,provider,oid,p):
        mid=p['target']['path'];expected=p['expected'];rev=expected['revision']+1
        prior=provider.storage(MAP_WRITER+'/revision',{'mapId':mid,'revision':rev-1},missing=True)
        replay=provider.storage(MAP_WRITER+'/revision',{'mapId':mid,'revision':rev},missing=True)
        if prior is not None and prior['officialRequestId']!=expected['officialRequestId']:
            raise CinematicConflict('FILE_UPDATE_REVISION_CONFLICT')
        if replay is not None:
            # The same claimed official request can replay its currently
            # published original after its predecessor was intentionally removed.
            content=self.logical_content((prior or replay)['graph'],p['content'])
            if not self.matches(replay,oid,mid,rev,content):raise CinematicConflict('FILE_UPDATE_REVISION_CONFLICT')
            return replay
        if prior is None:raise CinematicConflict('FILE_UPDATE_REVISION_CONFLICT')
        content=self.logical_content(prior['graph'],p['content'])
        ids=list(dict.fromkeys(r['backgroundId'] for r in content['regions']))
        refs=provider.storage(MAP_WRITER+'/context',{'backgroundIds':ids})
        by_id={r['id']:r['sha256'] for r in refs['backgrounds']}
        need(all(by_id.get(r['backgroundId'])==r['imageSha256'] for r in content['regions']))
        provider.verify_prop_pins(changed_decoration_pins(prior['graph'],content),
                                 unavailable='FILE_UPDATE_MAP_DECORATION_PROP_UNAVAILABLE',decorations=True)
        result={'schemaVersion':'ngs.map-metadata.v1','projectId':'binari','mapId':mid,'revision':rev,
                'updatedAt':int(time.time()*1000),'officialRequestId':oid,'graph':content}
        return provider.storage(MAP_WRITER+'/metadata-update',{'expected':expected,'state':result})
    def matches(self,result,oid,mid,rev,content,*,provider=None):
        if provider is not None:
            if type(result) is not dict or result.get('mapId')!=mid or result.get('revision')!=rev or result.get('officialRequestId')!=oid:return False
            prior=provider.storage(MAP_WRITER+'/revision',{'mapId':mid,'revision':rev-1},missing=True)
            content=self.logical_content((prior or result)['graph'],content)
        return (type(result) is dict and result.get('mapId')==mid and result.get('revision')==rev and
                result.get('officialRequestId')==oid and result.get('graph')==content)

class AssemblyMetadata:
    def accepts_id(self,aid):
        return match(aid,OFFICIAL)
    def validate(self,content):
        need(assembly_content(content))
    def result_ref(self,aid,rev):
        return assembly_ref(aid,rev)
    def read(self,provider,aid,rev):
        return provider.storage(ASSEMBLY_WRITER+'/revision',{'assemblyId':aid,'revision':rev})
    def matches(self,result,oid,aid,rev,content,*,provider=None):
        return (assembly_state(result) and result['assemblyId']==aid and result['revision']==rev and
                result['officialRequestId']==oid and result['title']==content['title'] and
                result['map']['mapId']==content['mapId'] and result['puzzles']==content['puzzles'] and all(k not in content or result.get(k)==content[k] for k in ('storyFlow','bgm','outro','cinematicTransitions')))
    def write(self,provider,oid,p):
        aid=p['target']['path'];expected=p['expected'];content=p['content'];rev=expected['revision']+1
        prior=provider.storage(ASSEMBLY_WRITER+'/revision',{'assemblyId':aid,'revision':expected['revision']},missing=True)
        replay=provider.storage(ASSEMBLY_WRITER+'/revision',{'assemblyId':aid,'revision':rev},missing=True)
        if prior is not None and prior['officialRequestId']!=expected['officialRequestId']:
            raise CinematicConflict('FILE_UPDATE_REVISION_CONFLICT')
        if replay is not None:
            if not self.matches(replay,oid,aid,rev,content) or prior is not None and replay['map']!=prior['map']:
                raise CinematicConflict('FILE_UPDATE_REVISION_CONFLICT')
            return replay
        if prior is None:raise CinematicConflict('FILE_UPDATE_REVISION_CONFLICT')
        if content['title']!=prior['title'] or content['mapId']!=prior['map']['mapId']:
            raise CinematicConflict('FILE_UPDATE_ASSEMBLY_IDENTITY_IMMUTABLE')
        rows=content['puzzles'];mid=content['mapId']
        if not definitions_preserved(prior['puzzles'],rows):
            raise CinematicConflict('FILE_UPDATE_ASSEMBLY_DEFINITION_IMMUTABLE')
        graph=provider.storage(ASSEMBLY_WRITER+'/map',{'mapId':mid})['graph']
        if not affected_conditions_exist(prior['puzzles'],rows,graph):
            raise CinematicConflict('FILE_UPDATE_ASSEMBLY_PORTAL_MISSING')
        if not playable(graph,rows):raise CinematicConflict('FILE_UPDATE_ASSEMBLY_ROUTE_NOT_PLAYABLE')
        flow=content.get('storyFlow',prior.get('storyFlow'))
        if not story_targets(flow,graph,rows):raise CinematicConflict('ASSEMBLY_STORY_TRIGGER_TARGET_MISSING')
        def reveal_ids(puzzles,story_flow):
            sprinkle_milestones={p['sprinkle']['id'] for p in puzzles
                                 if p.get('sprinkle',{}).get('afterOfferingTriggerId')}
            return ({p['trail']['afterTriggerId'] for p in puzzles if 'trail' in p}|
                    {p['trail']['epilogue']['afterTriggerId'] for p in puzzles if 'epilogue' in p.get('trail',{})}|
                    {t['id'] for t in (story_flow or {}).get('triggers',[]) if t['kind']=='puzzle.completed' and
                     t['targetId'] in sprinkle_milestones})
        trails=reveal_ids(rows,flow)
        prior_trails=reveal_ids(prior['puzzles'],prior.get('storyFlow'))
        transitions=content.get('cinematicTransitions',prior.get('cinematicTransitions',[]))
        story_transitions=[r for r in transitions if r['scopeId']!='outro']
        if flow is not None and (flow!=prior.get('storyFlow') or trails!=prior_trails or
                                 ('cinematicTransitions' in content and story_transitions)):
            from .assembly_contract import cinematic_story_edges
            from .story_contract import WRITER as STORY_WRITER,state as story_state
            try:
                story=provider.storage(STORY_WRITER+'/result',{'storyId':flow['storyId'],'revision':flow['storyRevision'],
                    'officialRequestId':flow['storyOfficialId'],'current':True},missing=True)
            except ValueError as e:
                if str(e) not in ('FILEX_CAS_HTTP_400','FILE_UPDATE_REVISION_CONFLICT'):raise
                raise CinematicConflict('ASSEMBLY_STORY_PIN_STALE') from e
            if not story_state(story):raise CinematicConflict('ASSEMBLY_STORY_PIN_STALE')
            by_beat={b['id']:i for i,b in enumerate(story['script']['beats'])}
            last=-1
            cinematic_beats={by_beat[t['beatId']] for t in story['bindings']['cinematics']}
            for t in flow['triggers']:
                start,end=by_beat.get(t['fromBeatId'],-1),by_beat.get(t['toBeatId'],-1)
                if start<=last or end<start:raise CinematicConflict('ASSEMBLY_STORY_BEAT_RANGE_INVALID')
                if t['id'] in trails and not any(start<=beat<=end for beat in cinematic_beats):
                    raise CinematicConflict('ASSEMBLY_TRAIL_REVEAL_CINEMATIC_MISSING')
                last=end
            allowed=cinematic_story_edges(flow,story)
            if any((r['scopeId'],r['fromSequenceId'],r['toSequenceId']) not in allowed for r in story_transitions):
                raise CinematicConflict('ASSEMBLY_CINEMATIC_TRANSITION_NOT_ADJACENT')
        unique={tuple(sorted(pin.items())):pin for x in rows if x['type']!=SPIRIT_TYPE for pin in x['bindings'].values()}
        provider.verify_prop_pins(list(unique.values()))
        sprinkle_pins={tuple(sorted(pin.items())):pin for p in rows if 'binding' in p.get('sprinkle',{}) for pin in (p['sprinkle']['binding'],)}
        if sprinkle_pins:
            provider.verify_prop_pins(list(sprinkle_pins.values()),unavailable='FILE_UPDATE_ASSEMBLY_SPRINKLE_PROP_UNAVAILABLE')
        trail_pins={}
        for p in rows:
            trail=p.get('trail',{})
            for pt in trail.get('points',[])+([trail['epilogue']] if 'epilogue' in trail else []):
                if 'binding' not in pt:continue
                pin=pt['binding']
                trail_pins[tuple(sorted(pin.items()))]=pin
        trail_pins=list(trail_pins.values())
        for start in range(0,len(trail_pins),128):
            provider.verify_prop_pins(trail_pins[start:start+128],unavailable='FILE_UPDATE_ASSEMBLY_TRAIL_PROP_UNAVAILABLE')
        prior_spirit={x['id']:x['bindings']['spirit'] for x in prior['puzzles'] if x['type']==SPIRIT_TYPE}
        changed={tuple(sorted(x['bindings']['spirit'].items())):x['bindings']['spirit'] for x in rows
                 if x['type']==SPIRIT_TYPE and prior_spirit.get(x['id'])!=x['bindings']['spirit']}
        provider.verify_prop_pins([{'prop':{k:v for k,v in pin.items() if k!='imageScalePercent'},'visibility':'both',
                                   **({'imageScalePercent':pin['imageScalePercent']} if 'imageScalePercent' in pin else {})}
                                  for pin in changed.values()],
                                 unavailable='FILE_UPDATE_ASSEMBLY_SPIRIT_PROP_UNAVAILABLE',decorations=True)
        next_state={**prior,'revision':rev,'updatedAt':int(time.time()*1000),'officialRequestId':oid,'puzzles':rows}
        if 'storyFlow' in content:next_state['storyFlow']=flow
        if 'bgm' in content:next_state['bgm']=content['bgm']
        if 'outro' in content:next_state['outro']=content['outro']
        if 'cinematicTransitions' in content:next_state['cinematicTransitions']=transitions
        return provider.storage(ASSEMBLY_WRITER+'/metadata-update',{'expected':expected,'state':next_state})

class TitleMetadata:
    def accepts_id(self,aid):return match(aid,OFFICIAL)
    def validate(self,content):need(title_meta(content))
    def result_ref(self,aid,rev):return title_ref(aid,rev)
    def read(self,provider,aid,rev):
        return title_storage(provider.title_factory,'read',{'id':aid,'revision':rev})
    def matches(self,result,oid,aid,rev,content,*,provider=None):
        return title_state(result) and result=={'id':aid,'officialRequestId':oid,'revision':rev,'content':content}
    def write(self,provider,oid,p):
        aid=p['target']['path'];rev=p['expected']['revision']+1
        return title_storage(provider.title_factory,'publish',{'expected':p['expected'],'state':
            {'id':aid,'officialRequestId':oid,'revision':rev,'content':p['content']}})

def sprite_transform_fields(f):
    return keys(f,('index','x','y')) or (keys(f,('index','x','y','scaleX','scaleY')) and
        all(type(f[k]) is int and 25<=f[k]<=400 for k in ('scaleX','scaleY')))

def sprite_transform_changed(f):
    return f['x'] or f['y'] or f.get('scaleX',100)!=100 or f.get('scaleY',100)!=100

class SpriteSheet:
    def accepts_id(self,mid):
        return match(mid,SPRITE_BATCH) or type(mid)is str and re.fullmatch(r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}/spritesheets/request\.official\.[a-f0-9]{64}/(?:n|ne|e|se|s|sw|w|nw)/(?:(?:quarter|source)/frames/raw|pixel/frames/pixel)-(?:[0-9]|1[0-5])\.png',mid) is not None
    def validate(self,content,*,batch=False):
        if batch:
            need(keys(content,('basis','frames')) and type(content['basis'])is list and 1<=len(content['basis'])<=16 and
                 all(match(h,r'[a-f0-9]{64}') for h in content['basis']) and type(content['frames'])is list and
                 1<=len(content['frames'])<=len(content['basis']))
            frames=content['frames']
            need(all(sprite_transform_fields(f) and type(f['index'])is int and 0<=f['index']<len(content['basis']) and
                     all(type(f[k])is int and abs(f[k])<=1024 for k in ('x','y')) for f in frames))
            idx=[f['index'] for f in frames]
            need(len(set(idx))==len(idx) and (idx!=list(range(len(content['basis']))) or any(sprite_transform_changed(f) for f in frames)))
            return
        need(keys(content,('sha256','x','y')) and match(content['sha256'],r'[a-f0-9]{64}') and
             type(content['x'])is int and type(content['y'])is int and abs(content['x'])<=1024 and abs(content['y'])<=1024 and (content['x'] or content['y']))
    def result_ref(self,mid,rev):
        return 'binari/npcs/'+mid
    def transact(self,provider,oid,p,op,artifact=None):
        npc,_,sheet,direction,variant,_,filename=p['target']['path'].split('/')
        packet={'npcId':npc,'officialRequestId':sheet,'direction':direction,'variant':variant,'frame':int(filename.rsplit('-',1)[1][:-4]),'editRequestId':oid,
                'expected':p['expected'],'content':p['content']}
        if op=='edit':need(type(artifact)is dict);packet['artifact']=artifact
        with provider.npc_factory() as tx:
            try:proof=tx.call('POST','/v1/workflow/npc-spritesheet/'+op,packet)
            except ValueError as error:
                if str(error)=='KNOWLEDGE_SOURCE_CHANGED':raise CinematicConflict('FILE_UPDATE_REVISION_CONFLICT') from None
                raise
        if op=='edit-source':
            raw=base64.b64decode(proof['base64'],validate=True)
            need(hashlib.sha256(raw).hexdigest()==p['content']['sha256']);return raw
        need(type(proof)is dict and proof.get('status')=='committed' and proof.get('inputSha256')==digest({k:v for k,v in packet.items() if k!='artifact'}) and match(proof.get('sha256'),r'[a-f0-9]{64}'))
        return {'ok':True,'resultRef':self.result_ref(p['target']['path'],0)}
    def sequence(self,provider,oid,p,op,argument=None):
        npc,_,sheet,direction,variant,_=p['target']['path'].split('/')
        basis={'npcId':npc,'officialRequestId':sheet,'direction':direction,'variant':variant,'editRequestId':oid,
               'expected':p['expected'],'content':p['content']}
        binding={**basis}
        if op=='asset':binding['index']=argument
        if op=='position':binding['artifact']=argument
        with provider.npc_factory() as tx:
            try:proof=tx.call('POST','/v1/workflow/npc-spritesheet/sequence-'+op,binding)
            except ValueError as error:
                if str(error)=='KNOWLEDGE_SOURCE_CHANGED':raise CinematicConflict('FILE_UPDATE_REVISION_CONFLICT') from None
                raise
        if op=='context':
            need(keys(proof,('width','height')) and all(type(v)is int and 1<=v<=1024 for v in proof.values()))
            return proof
        if op=='asset':
            raw=base64.b64decode(proof['base64'],validate=True)
            need(hashlib.sha256(raw).hexdigest()==p['content']['basis'][argument]);return raw
        need(type(proof)is dict and proof.get('inputSha256')==digest(basis))
        if op in ('position','reorder'):
            need(proof.get('status')=='staged' and proof.get('stage')==op)
            ref=private_ref(oid,op)
        else:
            need(proof.get('status')=='committed' and proof.get('frameCount')==len(p['content']['frames']) and
                 match(proof.get('metadataSha256'),r'[a-f0-9]{64}'))
            ref=self.result_ref(p['target']['path'],0)
        return {'ok':True,'resultRef':ref}


class BackgroundPlacement:
    ids=('sky','distant-scenery','whole-ground','scene-props','left-foreground-props','right-foreground-props')
    @staticmethod
    def accepts_id(bid):
        return match(bid,r'background\.layers\.[a-f0-9]{64}')
    @staticmethod
    def coordinate(v,low=-16384,high=16384):
        return type(v) is int and low<=v<=high
    def validate(self,content):
        need(type(content) is dict and {'assets','canvas'} <= set(content) <= {'assets','canvas','collisionOverrides','actorPerspective','hillZones'} and
             keys(content['canvas'],('width','height')) and
             all(type(n) is int for n in content['canvas'].values()) and content['canvas']=={'width':2560,'height':1440})
        if 'actorPerspective' in content:
            profile=content['actorPerspective']
            need(keys(profile,('start','end')) and all(
                keys(endpoint,('height','scale')) and type(endpoint['height']) is int and 0<=endpoint['height']<=1440 and
                type(endpoint['scale']) is int and 1<=endpoint['scale']<=400 for endpoint in profile.values()) and
                profile['start']['height']!=profile['end']['height'])
        for name,fields in (('collisionOverrides',('clearances','extra')),('hillZones',('left','right'))):
            if name not in content: continue
            regions=content[name]
            need(keys(regions,fields))
            for group in regions.values():
                need(type(group) is list and len(group)<=16)
                for r in group:
                    need((keys(r,('x','y','width','height')) or keys(r,('x','y','width','height','angle'))) and
                         all(type(v) is int for v in r.values()) and -180<=r.get('angle',0)<=180 and
                         0<=r['x'] and 0<=r['y'] and 0<r['width'] and 0<r['height'] and
                         r['x']+r['width']<=2560 and r['y']+r['height']<=1440)
        assets=content['assets']
        need(type(assets) is list and len(assets)==len(self.ids))
        seen=set()
        for a in assets:
            fields=('id','sourceBundleId','sha256','x','y','scale','visible')
            need((keys(a,fields) or keys(a,(*fields,'heightBand'))) and
                 type(a['id']) is str and a['id'] in self.ids and a['id'] not in seen and
                 self.accepts_id(a['sourceBundleId']) and match(a['sha256'],r'[a-f0-9]{64}') and
                 self.coordinate(a['x']) and self.coordinate(a['y']) and self.coordinate(a['scale'],1,400) and
                 type(a['visible']) is bool)
            if 'heightBand' in a:
                b=a['heightBand']
                angle=('angle',) if type(b) is dict and 'angle' in b else ()
                need(a['id'].endswith('-props') and type(b) is dict and all(type(n) is int for n in b.values()) and abs(b.get('angle',0))<=180 and (keys(b,('start','end',*angle)) or keys(b,('start','end','left','right',*angle)) and 0<=b['left']<b['right']<=5120) and
                     0<=b['start']<b['end']<=2880)
            seen.add(a['id'])
    def result_ref(self,bid,rev):
        return f'binari/cinematics/background-layer-sets/{bid}/placement.json'
    def read(self,provider,bid,rev):
        path=PLACEMENT_WRITER+'/revision'
        with background_placement_writer(path):
            return provider.storage(path,{'bundleId':bid,'revision':rev})
    def write(self,provider,oid,p):
        bid=p['target']['path']
        need(all(a['sourceBundleId']==bid for a in p['content']['assets']))
        path=PLACEMENT_WRITER+'/metadata-update'
        with background_placement_writer(path):
            return provider.storage(path,{'bundleId':bid,'expected':p['expected'],
                                         'officialRequestId':oid,'content':p['content']})
    def matches(self,result,oid,bid,rev,content,*,provider=None):
        return (type(result) is dict and result.get('schemaVersion')=='ngs.background-layer-placement.v1' and
                result.get('projectId')=='binari' and result.get('bundleId')==bid and result.get('revision')==rev and
                result.get('officialRequestId')==oid and result.get('content')==content)

MAP_START_ROOT='canonical-files/binari/cinematics/map-start'

def valid_map_portals(value):
    if not keys(value, ('startMap','portals')) or not valid_pin(value['startMap']):
        return False
    rows=value['portals']
    if type(rows) is not list or len(rows)>96:
        return False
    ids=set()
    def point(p):
        return keys(p,('x','y')) and all(type(p[k]) is int and 0<=p[k]<=1000 for k in ('x','y'))
    for row in rows:
        if not (keys(row,('id','from','to','point','arrival','range')) and type(row['id']) is str and
                re.fullmatch(r'portal-[a-z0-9]{1,32}',row['id']) and row['id'] not in ids and
                match(row['from'],r'background[.]layers[.][a-f0-9]{64}') and match(row['to'],r'background[.]layers[.][a-f0-9]{64}') and row['from']!=row['to'] and
                point(row['point']) and point(row['arrival']) and type(row['range']) is int and 8<=row['range']<=360):
            return False
        ids.add(row['id'])
    return True

class MapStartMetadata:
    def accepts_id(self,path): return path in ('placement','portals',RITUAL_TARGET,RECIPE_TARGET)
    def validate(self,v,path='placement'):
        if path==RECIPE_TARGET:
            need(valid_recipes(v))
            return
        if path==RITUAL_TARGET:
            need(valid_ritual(v) and 'production' in v)
            return
        if path=='portals':
            need(valid_map_portals(v))
            return
        need(keys(v,('layers','start')) and type(v['layers']) is list and len(v['layers'])<=24)
        ids=set()
        for row in v['layers']:
            need(keys(row,('bundleId','placementRevision','placementOfficialRequestId')) and
                 match(row['bundleId'],r'background[.]layers[.][a-f0-9]{64}') and row['bundleId'] not in ids and
                 type(row['placementRevision']) is int and 0<row['placementRevision']<SAFE_INT and match(row['placementOfficialRequestId'],OFFICIAL))
            ids.add(row['bundleId'])
        start=v['start']
        need(start is None if not ids else keys(start,('bundleId','x','y')) and type(start['bundleId']) is str and
             start['bundleId'] in ids and all(type(start[k]) is int and 0<=start[k]<=1000 for k in ('x','y')))
    def result_ref(self,path,rev):return f'binari/cinematics/map-start/{path}.json'
    def read(self,provider,path,rev):
        route=MAP_START_WRITER+'/revision'
        with background_placement_writer(route):
            return provider.storage(route,{'revision':rev,**({'target':path} if path!='placement' else {})})
    def write(self,provider,oid,p):
        if p['target']['path']==RECIPE_TARGET:
            pins={}
            for recipe in p['content']['recipes']:
                for row in recipe['resources'].values():
                    for slot in ('on','off'):
                        art=row[slot]
                        if art:
                            pins[(art['propId'],art['revision'],art['sha256'])]=art
            unique=list(pins.values())
            for i in range(0,len(unique),128):
                provider.verify_prop_pins(unique[i:i+128],unavailable='PUZZLE_RECIPE_GRAPHIC_UNAVAILABLE')
        if p['target']['path']==RITUAL_TARGET:
            pins={}
            for puzzle in p['content']['puzzles']:
                for row in puzzle.get('placement',{}).get('graphics',[]):
                    for slot in ('on','off'):
                        art=row[slot]
                        if art:
                            pins[(art['propId'],art['revision'],art['sha256'])]=art
            unique=list(pins.values())
            for i in range(0,len(unique),128):
                provider.verify_prop_pins(unique[i:i+128],unavailable='RITUAL_GRAPHIC_PIN_UNAVAILABLE')
        route=MAP_START_WRITER+'/metadata-update'
        with background_placement_writer(route):
            return provider.storage(route,{'expected':p['expected'],'officialRequestId':oid,'content':p['content'],
                                           **({'target':p['target']['path']} if p['target']['path']!='placement' else {})})
    def matches(self,result,oid,path,rev,content,*,provider=None):
        return type(result) is dict and result.get('schemaVersion')==(RITUAL_SCHEMA if path==RITUAL_TARGET else RECIPE_SCHEMA if path==RECIPE_TARGET else 'ngs.map-point-portals' if path=='portals' else 'ngs.map-start-placement') and result.get('projectId')=='binari' and result.get('revision')==rev and result.get('officialRequestId')==oid and result.get('content')==content

ADAPTERS={MAP_START_ROOT:MapStartMetadata(),MAP_ROOT:MapMetadata(),ASSEMBLY_ROOT:AssemblyMetadata(),TITLE_ROOT:TitleMetadata(),SPRITE_ROOT:SpriteSheet(),PLACEMENT_ROOT:BackgroundPlacement()}

def planned(db,oid,taskid=None):
    need(match(oid,OFFICIAL))
    run=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
    need(run is not None and run['request_type']==TYPE and run['schema_version']==SCHEMA and
         run['project_id']=='binari' and run['state']=='planned' and run['reason'] in (None,'RS_COMPLETED'))
    raw=run['payload'].encode()
    p=strict_json(raw)
    need(len(raw)<=60*1024 and keys(p,('schemaVersion','projectId','target','expected','content')) and
         p['schemaVersion']==SCHEMA and p['projectId']=='binari' and hashlib.sha256(raw).hexdigest()==run['payload_sha256'])
    target=p['target']
    need(keys(target,('root','path','kind')) and type(target['root']) is str and target['root'] in ADAPTERS and
         target['kind']==('spritesheet' if target['root']==SPRITE_ROOT else 'metadata') and target['path']!=oid and (valid_pin(p['expected']) or
         target['root']==MAP_START_ROOT and keys(p['expected'],('revision','officialRequestId')) and
         type(p['expected']['revision']) is int and p['expected']['revision']==0 and p['expected']['officialRequestId'] is None))
    adapter=ADAPTERS[target['root']]
    is_title=target['root']==TITLE_ROOT
    need(is_title or canonical(p)==raw and digest(p)==run['payload_sha256'])
    need(adapter.accepts_id(target['path']) and
         (target['root']!=ASSEMBLY_ROOT or p['expected']['revision']<ASSEMBLY_MAX_REV) and
         (not is_title or p['expected']['revision']<TITLE_MAX_REV))
    batch=target['root']==SPRITE_ROOT and match(target['path'],SPRITE_BATCH)
    if isinstance(adapter,SpriteSheet):adapter.validate(p['content'],batch=batch)
    elif isinstance(adapter,MapStartMetadata):adapter.validate(p['content'],target['path'])
    else:adapter.validate(p['content'])
    tasks=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 4',(oid,)).fetchall()
    stages=SPRITE_STAGES if batch else (None,)
    need(len(tasks)==len(stages))
    by_key={t['task_key']:t for t in tasks}
    previous=None;selected=None;selected_stage=None
    for i,stage in enumerate(stages):
        key=stage_key(stage) if stage else KEY
        task=by_key.get(key);need(task is not None and
             task['task_id']=='workflow.task.'+digest([oid,key]) and task['task_type']==TYPE and
             task['worker_type']==('postprocess' if target['root']==SPRITE_ROOT else 'file') and
             task['depends_on_task_id']==(previous['task_id'] if previous else None) and
             all(task[col] is None for col in task.keys() if col.startswith('depends_on_task_id_')) and
             (strict_json(task['task_input'].encode())=={k:p[k] for k in ('target','expected','content')} if is_title else
              task['task_input'].encode()==canonical({k:p[k] for k in ('target','expected','content')})))
        if taskid==task['task_id'] or taskid is None and i==len(stages)-1:
            if previous:
                need(all(by_key[stage_key(x)]['status']=='completed' and by_key[stage_key(x)]['result_ref']==private_ref(oid,x)
                         for x in stages[:i]))
            selected=task;selected_stage=stage
        previous=task
    need(selected is not None)
    return run,selected,(p,adapter,selected_stage)

class WorkflowFileUpdate(WorkflowCinematic):
    def __init__(self,planner,*,writer_factory=None,prop_factory=None,title_factory=None,npc_factory=None):
        super().__init__(planner,writer_factory=writer_factory)
        self.prop_factory=prop_factory or (lambda:connect('props'))
        self.title_factory=title_factory or (lambda:connect('ui'))
        self.npc_factory=npc_factory or (lambda:connect('npc'))
    def verify_prop_pins(self,pins,*,unavailable='FILE_UPDATE_ASSEMBLY_PROP_UNAVAILABLE',decorations=False):
        if not pins:return
        with self.prop_factory() as tx:
            out=tx.call('POST','/v1/workflow/props/assembly-bindings',{'decorationPins' if decorations else 'pins':pins},missing=True)
        if out is None:raise CinematicConflict(unavailable)
        need(out=={'ok':True})
    def storage(self,path,data,*,missing=False):
        with self.writer_factory() as tx:
            try:return tx.call('POST',path,data,missing=missing) if missing else tx.call('POST',path,data)
            except ValueError as e:
                if str(e)=='KNOWLEDGE_SOURCE_CHANGED':raise CinematicConflict('FILE_UPDATE_REVISION_CONFLICT') from None
                raise
    def ready(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:return tx.capabilities().get('workflowFileUpdateV1') is True
    def operate(self,op,packet):
        if op=='result':
            need(keys(packet,('officialRequestId',)))
            oid=packet['officialRequestId']
            with self.planner.snapshot() as db:
                _,task,(p,adapter,stage)=planned(db,oid)
                mid=p['target']['path'];rev=p['expected']['revision']+1
                result_ref=adapter.result_ref(mid,rev)
                need(task['status']=='completed' and task['result_ref']==result_ref)
            if stage:return adapter.sequence(self,oid,p,'result')
            if isinstance(adapter,SpriteSheet):return adapter.transact(self,oid,p,'edit-read')
            result=adapter.read(self,mid,rev)
        elif op in ('asset','read'):
            need(keys(packet,('claim',)) or op=='asset' and keys(packet,('claim','index')))
            c=packet['claim'];need(type(c)is dict)
            with exact_claim(self.planner,c,lambda db,oid:planned(db,oid,c.get('taskId'))) as (oid,(p,adapter,stage)):
                need(isinstance(adapter,SpriteSheet))
                if stage:
                    need(stage=='position' and ('index' in packet)==(op=='asset'))
                    if op=='read':return adapter.sequence(self,oid,p,'context')
                    idx=packet['index']
                    need(type(idx)is int and any(f['index']==idx and sprite_transform_changed(f) for f in p['content']['frames']))
                    return adapter.sequence(self,oid,p,'asset',idx)
                need(op=='asset' and 'index' not in packet)
                return adapter.transact(self,oid,p,'edit-source')
        else:
            need(op=='publish' and (keys(packet,('claim',)) or keys(packet,('claim','artifact'))))
            c=packet['claim'];need(type(c)is dict)
            with exact_claim(self.planner,c,lambda db,oid:planned(db,oid,c.get('taskId'))) as (oid,(p,adapter,stage)):
                mid=p['target']['path'];rev=p['expected']['revision']+1
                result_ref=adapter.result_ref(mid,rev)
                need(('artifact' in packet)==(stage=='position' if stage else isinstance(adapter,SpriteSheet)))
                if stage:
                    with save_handoff(self.planner,c,require_reservation=False):
                        return adapter.sequence(self,oid,p,stage,packet.get('artifact'))
                owns_completion=p['target']['root']==TITLE_ROOT
                with save_handoff(self.planner,packet['claim'],require_reservation=owns_completion) as reservation:
                    if isinstance(adapter,SpriteSheet):return adapter.transact(self,oid,p,'edit',packet['artifact'])
                    result=adapter.write(self,oid,p)
                    if owns_completion:
                        need(adapter.matches(result,oid,mid,rev,p['content'],provider=self))
                        reservation.complete(result_ref)
        need(adapter.matches(result,oid,mid,rev,p['content'],provider=self))
        return {'ok':True,'resultRef':result_ref}

def serve(handler):
    return serve_workflow(handler,attribute='workflow_file_update',path=PATH,capability=CAP,body_limits={PATH:96*1024*1024})
