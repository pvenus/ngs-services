"""One official full JSON metadata replacement, through typed storage adapters."""
import base64,hashlib,math,re,time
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
MAP_ROOT='canonical-files/binari/maps'
ASSEMBLY_ROOT='canonical-files/binari/assemblies'
TITLE_ROOT='canonical-files/binari/titles'
SPRITE_ROOT='canonical-files/binari/npcs'
PLACEMENT_ROOT='canonical-files/binari/background-layers'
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
        if 'outro' in content:
            if content['outro'] is None:next_state.pop('outro',None)
            else:next_state['outro']=content['outro']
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
        return f'binari/background-layers/{bid}/placement.json'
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

MAP_START_ROOT='canonical-files/binari/maps/start-map-workspace/map-start'
_RUNTIME_MAP_ROOT='canonical-files/binari/cinematics/map-start'

# Typed puzzle assembly format. Keep in the existing reviewed deploy module closure.

_puzzle_SCHEMA = 'ngs.puzzle-production-catalog'
_puzzle_DESIGN = {'id':'binari.resonance-prologue','revision':1}
_puzzle_ROLES = ('bell','candle','relay','blocker','goal')
_puzzle_REQUIRED = ('bell','candle','blocker','goal')


def _puzzle_exact(v,keys):
    return type(v) is dict and set(v)==set(keys)


def _puzzle_id_valid(v):
    return type(v) is str and re.fullmatch(r'[a-z0-9-]{1,64}',v) is not None


def _puzzle_safe_revision(v):
    return type(v) is int and 0<v<2**53


def _puzzle_asset(v):
    return v is None or (_puzzle_exact(v,('propId','revision','sha256')) and _puzzle_id_valid(v['propId']) and
           _puzzle_safe_revision(v['revision']) and type(v['sha256']) is str and re.fullmatch(r'[a-f0-9]{64}',v['sha256']) is not None)


def _puzzle_role(recipe):
    key = recipe['design']['id']
    return next((r for r in _puzzle_ROLES if key == 'binari.resonance-' + r), None)


def _puzzle_recipe(v):
    if not (_puzzle_exact(v,('id','title','design','resources')) and _puzzle_id_valid(v['id']) and type(v['title']) is str and
            1<=len(v['title'].encode('utf-16-le'))//2<=80 and v['title'].strip()==v['title'] and
            not re.search(r'[\x00-\x1f\x7f]',v['title']) and _puzzle_exact(v['design'],('id','revision')) and
            type(v['design']['id']) is str and type(v['design']['revision']) is int and v['design']['revision']==1):
        return False
    role=_puzzle_role(v)
    if not role and v['design']!=_puzzle_DESIGN:
        return False
    return _puzzle_exact(v['resources'],_puzzle_ROLES) and all(
        _puzzle_exact(s,('on','off')) and _puzzle_asset(s['on']) and _puzzle_asset(s['off']) and
        (r not in ((role,) if role else _puzzle_REQUIRED) or s['on'] is not None) and
        (not role or r==role or s['on'] is None and s['off'] is None) for r,s in v['resources'].items())


def _puzzle_catalogue(v):
    return (_puzzle_exact(v,('recipes',)) and type(v['recipes']) is list and all(_puzzle_recipe(x) for x in v['recipes']) and
            len({x['id'] for x in v['recipes']})==len(v['recipes']))


def _puzzle_production(v):
    old=_puzzle_exact(v,('catalog','recipe'))
    if not (old or _puzzle_exact(v,('catalog','recipes','bindings'))):
        return False
    pin=v['catalog']
    if not (_puzzle_exact(pin,('revision','officialRequestId')) and _puzzle_safe_revision(pin['revision']) and
            type(pin['officialRequestId']) is str and re.fullmatch(r'request\.official\.[a-f0-9]{64}',pin['officialRequestId']) is not None):
        return False
    if old:
        return _puzzle_recipe(v['recipe']) and not _puzzle_role(v['recipe'])
    if not (_puzzle_catalogue({'recipes':v['recipes']}) and v['recipes'] and all(_puzzle_role(r) for r in v['recipes']) and
            type(v['bindings']) is list and v['bindings']):
        return False
    ids={r['id'] for r in v['recipes']}
    return (all(_puzzle_exact(b,('node','recipeId')) and _puzzle_id_valid(b['node']) and
                _puzzle_id_valid(b['recipeId']) and b['recipeId'] in ids for b in v['bindings']) and
            len({b['node'] for b in v['bindings']})==len(v['bindings']) and {b['recipeId'] for b in v['bindings']}==ids)


def _puzzle_matches(v,head):
    return (_puzzle_production(v) and type(head) is dict and head.get('schemaVersion')==_puzzle_SCHEMA and _puzzle_catalogue(head.get('content')) and
            all(head.get(k)==v['catalog'][k] for k in ('revision','officialRequestId')) and
            all(r in head['content']['recipes'] for r in (v['recipes'] if 'recipes' in v else [v['recipe']])))


def _puzzle_graphics_match(assembly):
    p=assembly.get('production')
    if not p:
        return True
    recipes={r['id']:r for r in p.get('recipes',())}
    nodes={b['node']:b['recipeId'] for b in p.get('bindings',())}
    seen=set()
    for puzzle in assembly['puzzles']:
        if 'placement' not in puzzle:
            continue
        placement=puzzle['placement']
        expected=[]
        for item in placement['pieces']:
            if nodes:
                recipe=recipes.get(nodes.get(item['id']))
                if not recipe or _puzzle_role(recipe)!=item['kind'] or item['id'] in seen:
                    return False
                seen.add(item['id'])
            else:
                recipe=p['recipe']
            slot=recipe['resources'][item['kind']]
            if slot['on'] or slot['off']:
                expected.append({'node':item['id'],'on':slot['on'],'off':slot['off']})
        if placement['graphics']!=expected:
            return False
    return not nodes or seen==set(nodes)


_ritual_TYPE = 'binari.ritual-assembly'
_ritual_PUZZLE = 'binari.ritual-resonance'
_ritual_EXTERNAL = 'binari.puzzle-result'
_ritual_TARGET = 'ritual-assembly'
_ritual_SCHEMA = 'ngs.ritual-assembly-placement'
_ritual_KINDS = {'bell': ('heading', 'spread', 'strength', 'range'), 'candle': (),
         'relay': ('minInput', 'gain', 'phase'), 'goal': ('required',),
         'blocker': ('radius', 'bottom', 'propId', 'transmission')}
_ritual_FROM = ('bell', 'candle', 'relay', 'in')
_ritual_TO = ('candle', 'relay', 'goal', 'out')


def _ritual_exact(v, keys):
    return type(v) is dict and set(v) == set(keys)


def _ritual_match(v, pattern):
    return type(v) is str and re.fullmatch(pattern, v) is not None


def _ritual_num(v, lo, hi):
    return type(v) in (int, float) and lo <= v <= hi and math.isfinite(v)


def _ritual_oid(v):
    return _ritual_match(v, r'request\.official\.[a-f0-9]{64}')


def _ritual_pin(v):
    return (_ritual_exact(v, ('revision', 'officialRequestId')) and type(v['revision']) is int
            and 0 < v['revision'] < 2**53-1 and _ritual_oid(v['officialRequestId']))


def _ritual_map_pin(v):
    return (_ritual_exact(v, ('bundleId', 'placementRevision', 'placementOfficialRequestId')) and
            _ritual_match(v['bundleId'], r'background\.layers\.[a-f0-9]{64}') and
            type(v['placementRevision']) is int and 0 < v['placementRevision'] < 2**53-1 and
            _ritual_oid(v['placementOfficialRequestId']))


def _ritual_short(v):
    return _ritual_match(v, r'[a-z0-9-]{1,64}')


def _ritual_acyclic(wires):
    degrees = {x: 0 for x in wires}
    for targets in wires.values():
        for t in targets:
            degrees[t] = degrees.get(t, 0) + 1
    queue = [x for x in degrees if degrees[x] == 0]
    for node in queue:
        for t in wires.get(node, ()):
            degrees[t] -= 1
            if degrees[t] == 0:
                queue.append(t)
    return len(queue) == len(degrees)


def _ritual_valid_piece(p, regions, r):
    k = p.get('kind') if type(p) is dict else None
    if (type(k) is not str or k not in _ritual_KINDS or
        not _ritual_exact(p, ('id', 'kind', 'map', 'x', 'y', 'h', 'active', *_ritual_KINDS[k])) or
        not _ritual_short(p['id']) or type(p['map']) is not str or p['map'] not in regions or
        not _ritual_num(p['x'], 0, 1000) or not _ritual_num(p['y'], 0, 1000) or
        not _ritual_num(p['h'], r['minHeight'], r['maxHeight']) or type(p['active']) is not bool):
        return False
    if k == 'bell':
        return (_ritual_num(p['heading'], 0, 360) and type(p['spread']) is int and
                p['spread'] in (60, 120, 180, 240, 300, 360) and
                _ritual_num(p['strength'], 0, 1000) and _ritual_num(p['range'], .25, 100))
    if k == 'relay':
        return _ritual_num(p['minInput'], 0, 10000) and _ritual_num(p['gain'], 0, 8) and _ritual_num(p['phase'], -180, 180)
    if k == 'blocker':
        return _ritual_num(p['transmission'], 0, 1) and _ritual_num(p['radius'], .05, 20) and _ritual_num(p['bottom'], 0, p['h']) and _ritual_match(p['propId'], r'[a-z0-9-]{0,64}')
    return k != 'goal' or _ritual_num(p['required'], 0, 10000)


def _ritual_valid(v, start=None, portals=None):
    try:
        return _ritual__valid(v, start, portals)
    except (TypeError, KeyError, ValueError, OverflowError):
        return False


def _ritual__valid(v, start, portals):
    if (not _ritual_exact(v, ('type', 'mapStart', 'portals', 'puzzles', 'effects', *(('production',) if type(v) is dict and 'production' in v else ()))) or v['type'] != _ritual_TYPE or ('production' in v and not _puzzle_production(v['production'])) or
        not _ritual_pin(v['mapStart']) or not _ritual_pin(v['portals']) or type(v['puzzles']) is not list or
        not v['puzzles'] or type(v['effects']) is not list):
        return False
    if start is not None or portals is not None:
        if (not start or not portals or any(start[k] != v['mapStart'][k] or portals[k] != v['portals'][k]
                for k in ('revision', 'officialRequestId')) or portals['content']['startMap'] != v['mapStart']):
            return False
    puzzles, dependencies, effect_targets = {}, {}, set()
    for puzzle in v['puzzles']:
        if (not _ritual_short(puzzle['id']) or puzzle['id'] in puzzles or type(puzzle['required']) is not bool):
            return False
        if puzzle['type'] == _ritual_EXTERNAL:
            if not _ritual_exact(puzzle, ('id','type','required','runtimeId')) or not _ritual_short(puzzle['runtimeId']):
                return False
            puzzles[puzzle['id']] = {}
            dependencies[puzzle['id']] = set()
            continue
        if not _ritual_exact(puzzle, ('id', 'type', 'required', 'placement')) or puzzle['type'] != _ritual_PUZZLE:
            return False
        p = puzzle['placement']
        if (not _ritual_exact(p, ('type', 'start', 'portals', 'maps', 'rules', 'pieces', 'links', 'modifiers', 'graphics')) or
            p['type'] != _ritual_PUZZLE or p['start'] != v['mapStart'] or p['portals'] != v['portals'] or
            type(p['maps']) is not list or not p['maps'] or not all(_ritual_map_pin(x) for x in p['maps']) or
            type(p['pieces']) is not list or type(p['links']) is not list or type(p['modifiers']) is not list or type(p['graphics']) is not list):
            return False
        regions = {x['bundleId'] for x in p['maps']}
        if len(regions) != len(p['maps']) or start and not regions.issubset({x['bundleId'] for x in start['content']['layers']}):
            return False
        r = p['rules']
        if (not _ritual_exact(r, ('grid', 'loss', 'wavelength', 'minHeight', 'maxHeight')) or
            not _ritual_num(r['grid'], .25, 5) or not _ritual_num(r['loss'], 0, 1) or not _ritual_num(r['wavelength'], .1, 100) or
            not _ritual_num(r['minHeight'], 0, 6) or not _ritual_num(r['maxHeight'], r['minHeight'], 20)):
            return False
        nodes, wires = {}, {}
        for n in p['pieces']:
            if not _ritual_valid_piece(n, regions, r) or n['id'] in nodes:
                return False
            nodes[n['id']] = n
        if not any(n['kind'] == 'goal' and n['active'] for n in nodes.values()):
            return False
        if portals:
            for t in portals['content']['portals']:
                if t['from'] in regions and t['to'] in regions:
                    out, into = 'out:'+t['id'], 'in:'+t['id']
                    nodes[out], nodes[into] = {'kind': 'out', 'map': t['from']}, {'kind': 'in', 'map': t['to']}
                    wires[out] = (into,)
        for link in p['links']:
            if not _ritual_exact(link, ('from', 'to')) or link['from'] == link['to'] or link['from'] in wires:
                return False
            a, b = nodes.get(link['from']), nodes.get(link['to'])
            if not portals:
                a = a or ({'kind':'in'} if _ritual_match(link['from'], r'in:portal-[a-z0-9]{1,32}') else None)
                b = b or ({'kind':'out'} if _ritual_match(link['to'], r'out:portal-[a-z0-9]{1,32}') else None)
            if not a or not b or a['kind'] not in _ritual_FROM or b['kind'] not in _ritual_TO or (a.get('map') and b.get('map') and a['map'] != b['map']):
                return False
            wires[link['from']] = (link['to'],)
        modified = set()
        for wire in p['modifiers']:
            if not _ritual_exact(wire, ('from','to')) or wire['from'] in modified:
                return False
            a, b = nodes.get(wire['from']), nodes.get(wire['to'])
            if not a or not b or a['kind']!='blocker' or b['kind']!='bell' or a['map']!=b['map']:
                return False
            modified.add(wire['from'])
        illustrated = set()
        for row in p['graphics']:
            if (not _ritual_exact(row, ('node','on','off')) or not _ritual_short(row['node']) or row['node'] not in nodes or
                    row['node'] in illustrated or not (row['on'] or row['off'])):
                return False
            for slot in ('on','off'):
                value = row[slot]
                if value is not None and (not _ritual_exact(value, ('propId','revision','sha256')) or not _ritual_short(value['propId']) or
                    type(value['revision']) is not int or not 0 < value['revision'] < 2**53-1 or not _ritual_match(value['sha256'],r'[a-f0-9]{64}')):
                    return False
            illustrated.add(row['node'])
        if not _ritual_acyclic(wires):
            return False
        puzzles[puzzle['id']] = nodes
        dependencies[puzzle['id']] = set()
    if not any(p['required'] and p['type']==_ritual_PUZZLE for p in v['puzzles']):
        return False
    for e in v['effects']:
        if (not _ritual_exact(e, ('sources', 'mode', 'targetPuzzle', 'target', 'active')) or
            e['mode'] not in ('all', 'any') or type(e['active']) is not bool or
            type(e['sources']) is not list or not e['sources'] or not _ritual_short(e['target']) or
            not puzzles.get(e['targetPuzzle'], {}).get(e['target']) or (e['targetPuzzle'],e['target']) in effect_targets):
            return False
        effect_targets.add((e['targetPuzzle'],e['target']))
        seen = set()
        for src in e['sources']:
            if (not _ritual_exact(src, ('puzzle', 'goal')) or src['puzzle'] not in puzzles or
                src['puzzle'] == e['targetPuzzle'] or (src['puzzle'],src['goal']) in seen or
                (src['goal'] is not None and puzzles[src['puzzle']].get(src['goal'], {}).get('kind') != 'goal')):
                return False
            seen.add((src['puzzle'],src['goal']))
            dependencies[src['puzzle']].add(e['targetPuzzle'])
    return _ritual_acyclic(dependencies) and _puzzle_graphics_match(v)

RITUAL_TARGET,RITUAL_SCHEMA,valid_ritual=_ritual_TARGET,_ritual_SCHEMA,_ritual_valid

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

MAP_PRESENTATION_TARGET='map-presentation'
MAP_PRESENTATION_SCHEMA='ngs.map-presentation'
def valid_map_presentation(value):
    def bounded(x, lo, hi):
        return type(x) in (int,float) and lo <= x <= hi
    if not keys(value, ('mode','maps')) or value['mode'] not in ('2d','3d') or type(value['maps']) is not list or len(value['maps'])>24:
        return False
    seen=set()
    for row in value['maps']:
        if not keys(row, ('bundleId','strength','depthUnits','obstacles')) or not match(row['bundleId'],r'background[.]layers[.][a-f0-9]{64}') or row['bundleId'] in seen:
            return False
        if not bounded(row['strength'],0,1) or not (bounded(row['depthUnits'],0,0) or bounded(row['depthUnits'],8,72)) or type(row['obstacles']) is not list or len(row['obstacles'])>64:
            return False
        seen.add(row['bundleId'])
        for o in row['obstacles']:
            if not keys(o, ('shape','x','y','width','height','angle')) or o['shape'] not in ('box','ellipse') or not all(bounded(o[k],a,b) for k,a,b in (('x',0,2560),('y',0,1440),('width',1,2560),('height',1,1440),('angle',-180,180))) or o['x']+o['width']>2560 or o['y']+o['height']>1440:
                return False
    return True


SPATIAL_PUZZLE_SCHEMA='ngs.map-spatial-puzzles'

def _spatial_image_scale(n):
    return type(n)is int and (n==5 or 10<=n<=100 and n%10==0)

def spatial_puzzle_target(path):
    return type(path) is str and re.fullmatch(r'spatial-puzzles[.][a-f0-9]{64}',path) is not None

def valid_spatial_puzzles(v,path):
    def coord(n):
        return type(n) in (int,float) and -(2**53-1)/2 <= n <= (2**53-1)/2 and (n*2)%1==0
    if not (_puzzle_exact(v,('mapId','pieces')) and spatial_puzzle_target(path) and
            type(v['mapId']) is str and v['mapId']=='request.official.'+path[-64:] and type(v['pieces']) is list):
        return False
    seen=set()
    for row in v['pieces']:
        if not (_puzzle_exact(row,('id','bundleId','position','recipeId','design','resources',
                 *(k for k in ('imageScalePercent','inspectPortrait') if type(row)is dict and k in row))) and
                ('imageScalePercent' not in row or _spatial_image_scale(row['imageScalePercent'])) and
                ('inspectPortrait' not in row or row['inspectPortrait'] is True and _spatial_image_scale(row.get('imageScalePercent'))) and
                _puzzle_id_valid(row['id']) and row['id'] not in seen and _puzzle_id_valid(row['recipeId']) and
                type(row['bundleId']) is str and re.fullmatch(r'background[.]layers[.][a-f0-9]{64}',row['bundleId']) and
                _puzzle_exact(row['position'],('x','y','z')) and all(coord(n) for n in row['position'].values()) and
                _puzzle_exact(row['design'],('id','revision')) and type(row['design']['revision']) is int and
                row['design']['revision']==1 and _puzzle_role(row) and
                _puzzle_exact(row['resources'],('on','off')) and row['resources']['on'] is not None and
                all(_puzzle_asset(pin) for pin in row['resources'].values())):
            return False
        seen.add(row['id'])
    return True

class MapStartMetadata:
    def __init__(self, *, runtime=False):self.runtime=runtime
    def accepts_id(self,path):
        return (path==RITUAL_TARGET or spatial_puzzle_target(path)) if self.runtime else path in ('placement','portals',MAP_PRESENTATION_TARGET)
    def validate(self,v,path='placement'):
        if spatial_puzzle_target(path):
            need(valid_spatial_puzzles(v,path))
            return
        if path==MAP_PRESENTATION_TARGET:
            need(valid_map_presentation(v))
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
    def result_ref(self,path,rev):
        root='maps/start-map-workspace/map-start' if path in ('placement','portals',MAP_PRESENTATION_TARGET) else 'cinematics/map-start'
        return f'binari/{root}/{path}.json'
    def read(self,provider,path,rev):
        route=MAP_START_WRITER+'/revision'
        with background_placement_writer(route):
            return provider.storage(route,{'revision':rev,**({'target':path} if path!='placement' else {})})
    def write(self,provider,oid,p):
        if spatial_puzzle_target(p['target']['path']):
            pins={(a['propId'],a['revision'],a['sha256']):{'prop':a} for row in p['content']['pieces']
                  for a in row['resources'].values() if a is not None}
            for row in p['content']['pieces']:
                if 'imageScalePercent' not in row:continue
                a=row['resources']['on'];n=row['imageScalePercent']
                pins[(a['propId'],a['revision'],a['sha256'],n)]={'prop':a,'imageScalePercent':n}
            unique=list(pins.values())
            for i in range(0,len(unique),128):
                provider.verify_prop_pins(unique[i:i+128],unavailable='SPATIAL_PUZZLE_RESOURCE_UNAVAILABLE',art=True)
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
        return type(result) is dict and result.get('schemaVersion')==(SPATIAL_PUZZLE_SCHEMA if spatial_puzzle_target(path) else MAP_PRESENTATION_SCHEMA if path==MAP_PRESENTATION_TARGET else RITUAL_SCHEMA if path==RITUAL_TARGET else 'ngs.map-point-portals' if path=='portals' else 'ngs.map-start-placement') and result.get('projectId')=='binari' and result.get('revision')==rev and result.get('officialRequestId')==oid and result.get('content')==content


_SCENE_GRAPH_ID=r'assembly\.scene\.[a-f0-9]{64}'
_SCENE_STATE_ID=r'state-[a-f0-9-]{36}'
def _warp_fade_fields(r):
    return ('fade',) if type(r) is dict and 'fade' in r else ()

def _valid_warp_fade(r):
    return 'fade' not in r or (keys(r['fade'],('outMs','inMs')) and
        all(type(r['fade'][k]) is int and 0<=r['fade'][k]<=30000 for k in ('outMs','inMs')))

_SCENE_PLAYER_FRAME_ID=r'actor-frame-[a-f0-9]{32}'

def _staging_keys(s):
    return tuple(k for k in ('movementLocked','onEnterActions','playerActorId','playerActorFrameId') if type(s) is dict and k in s)

def _scene_transition_shape(edge):
    if keys(edge,('from','to')):
        return True
    if not keys(edge,('from','to','trigger')):
        return False
    t=edge['trigger']
    shape={'prop-button':('slotId',),'prop-state':('propId','state'),
           'puzzle-signal':('puzzleId','signal'),'dialogue-complete':()}
    if type(t) is not dict or type(t.get('type')) is not str or t['type'] not in shape:
        return False
    params=shape[t['type']]
    return keys(t,('type',)+params) and all(match(t[k],r'[A-Za-z0-9_.-]{1,160}') and t[k] not in ('.','..') for k in params)


def _valid_scene_staging(s):
    if 'playerActorFrameId' in s and not match(s['playerActorFrameId'],_SCENE_PLAYER_FRAME_ID):return False
    if 'playerActorId' in s and not match(s['playerActorId'],r'request[.]official[.][a-f0-9]{64}'):return False
    if 'movementLocked' in s and type(s['movementLocked']) is not bool:return False
    if 'onEnterActions' not in s:return True
    rows=s['onEnterActions']
    if type(rows) is not list or len(rows)>12:return False
    for a in rows:
        if type(a) is not dict:return False
        kind=a.get('type')
        if kind in ('align','dialogue'):
            if not keys(a,('type',)):return False
        elif kind in ('walk','fadeOut','fadeIn'):
            if not (keys(a,('type','durationMs','direction') if kind=='walk' else ('type','durationMs')) and
                    type(a['durationMs']) is int and 10<=a['durationMs']<=30000 and
                    (kind!='walk' or a['direction'] in ('n','ne','e','se','s','sw','w','nw'))):return False
        else:return False
    return True

def scene_graph_layout_valid(v):
    def text(x,limit):
        return type(x) is str and 0<len(x.encode('utf-16-le',errors='surrogatepass'))//2<=limit and x==x.strip() and not __import__('re').search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]',x)
    if not (keys(v,('title','initialStateId','states','transitions','references')) and text(v['title'],100) and
            type(v['states']) is list and len(v['states'])<=80 and type(v['transitions']) is list and len(v['transitions'])<=240):
        return False
    if not all(type(s) is dict and keys(s,('id','title','x','y')+tuple(k for k in ('parentId','entryStateId','exitStateId') if k in s)+_staging_keys(s)) and _valid_scene_staging(s) and match(s['id'],_SCENE_STATE_ID) and text(s['title'],80) and
               type(s['x']) is int and type(s['y']) is int and abs(s['x'])<=1_000_000 and abs(s['y'])<=1_000_000 for s in v['states']):
        return False
    by_id={s['id']:s for s in v['states']}
    ids=set(by_id)
    for s in v['states']:
        endpoint_keys=[k for k in ('entryStateId','exitStateId') if k in s]
        if 'parentId' in s:
            parent=s['parentId']
            if not match(parent,_SCENE_STATE_ID) or parent not in by_id or 'parentId' in by_id[parent] or endpoint_keys:
                return False
        elif any(not match(s[k],_SCENE_STATE_ID) or by_id.get(s[k],{}).get('parentId')!=s['id'] for k in endpoint_keys):
            return False
    if len(ids)!=len(v['states']) or (not ids and v['initialStateId'] is not None) or (ids and (type(v['initialStateId']) is not str or v['initialStateId'] not in ids or 'parentId' in by_id[v['initialStateId']])):
        return False
    refs=v['references']
    if type(refs) is not list or len(refs)>240 or not all(keys(r,('stateId','kind','id')) and type(r['stateId']) is str and
        r['stateId'] in ids and r['kind'] in ('scene','prop','cinematic','map','warp') and
        match(r['id'],r'[A-Za-z0-9][A-Za-z0-9._:-]{0,239}') for r in refs):
        return False
    if len({(r['stateId'],r['kind'],r['id']) for r in refs})!=len(refs):return False
    edges=set()
    for e in v['transitions']:
        if not _scene_transition_shape(e) or not all(type(e[k]) is str and e[k] in ids for k in ('from','to')) or e['from']==e['to'] or by_id[e['from']].get('parentId')!=by_id[e['to']].get('parentId') or (e['from'],e['to']) in edges:
            return False
        edges.add((e['from'],e['to']))
    return True

def scene_actor_bindings_valid(rows):
    import re
    def label(v,limit):
        return (type(v) is str and v==v.strip() and 0<len(v.encode('utf-16-le',errors='surrogatepass'))//2<=limit and
                not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]',v))
    if type(rows) is not list or len(rows)>80:return False
    speakers=set();total=0
    for row in rows:
        if not (keys(row,('speaker','characterId','portraits')) and label(row['speaker'],60) and
                row['speaker'] not in speakers and match(row['characterId'],r'request\.official\.[a-f0-9]{64}') and type(row['portraits']) is list):
            return False
        speakers.add(row['speaker']);total+=len(row['portraits'])
        if total>240:return False
        moods=set()
        for p in row['portraits']:
            if not (keys(p,('emotion','npcId','media','sha256')) and label(p['emotion'],80) and p['emotion'] not in moods and
                    match(p['npcId'],r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}') and
                    match(p['media'],r'(?:(?:portrait|named-portrait|portrait-production)(?:/[A-Za-z0-9][A-Za-z0-9_-]{0,63}){1,4}|design/(?:original|variant/(?:cutout|variant)-[a-f0-9]{64}))') and
                    match(p['sha256'],r'[a-f0-9]{64}')):
                return False
            moods.add(p['emotion'])
    return True

def scene_cinematic_bindings_valid(bindings, ids):
    import re
    if type(bindings) is not list or len(bindings)>32:return False
    seen=set()
    def number(v, lo, hi):return type(v) is int and lo<=v<=hi
    def sha(v):return match(v,r'[a-f0-9]{64}')
    def official(v):return match(v,r'request\.official\.[a-f0-9]{64}')
    for row in bindings:
        if type(row) is not dict:return False
        optional=tuple(k for k in ('bgm','effect') if k in row)
        if not (keys(row,('stateId','fadeInMs','fadeOutMs','crossfadeMs','cuts','subtitles')+optional) and
                type(row['stateId']) is str and row['stateId'] in ids and row['stateId'] not in seen and
                all(number(row[k],0,30000) for k in ('fadeInMs','fadeOutMs','crossfadeMs')) and
                type(row['cuts']) is list and 1<=len(row['cuts'])<=12 and
                type(row['subtitles']) is list and len(row['subtitles'])<=32):
            return False
        seen.add(row['stateId']);cut_ids=set();total=0
        for cut in row['cuts']:
            if not (keys(cut,('directionId','sha256','durationMs','framing','pushPercent')) and
                    official(cut['directionId']) and cut['directionId'] not in cut_ids and sha(cut['sha256']) and
                    number(cut['durationMs'],650,30000) and cut['framing'] in ('fit','cover-to-fit','push-in') and
                    number(cut['pushPercent'],0,24)):
                return False
            cut_ids.add(cut['directionId']);total+=cut['durationMs']
        cuts=row['cuts']
        if (row['fadeInMs']>cuts[0]['durationMs'] or row['fadeOutMs']>cuts[-1]['durationMs'] or
                row['fadeInMs']+row['fadeOutMs']>total or
                len(cuts)>1 and row['crossfadeMs']>min(c['durationMs'] for c in cuts)):
            return False
        previous_end=0
        for cue in row['subtitles']:
            if not (keys(cue,('startMs','endMs','text')) and number(cue['startMs'],previous_end,total) and
                    number(cue['endMs'],cue['startMs']+1,total) and type(cue['text']) is str and
                    cue['text']==cue['text'].strip() and 0<len(cue['text'].encode('utf-16-le',errors='surrogatepass'))//2<=240 and
                    not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]',cue['text'])):
                return False
            previous_end=cue['endMs']
        if 'bgm' in row:
            b=row['bgm']
            if not (keys(b,('id','sha256','gainPercent','afterGainPercent','fadeInMs','fadeOutMs','loop','loopEndMs','loopBlendMs')) and
                    (official(b['id']) or match(b['id'],r'audio\.import\.[a-f0-9]{64}')) and sha(b['sha256']) and
                    number(b['gainPercent'],1,100) and number(b['afterGainPercent'],0,b['gainPercent']) and
                    all(number(b[k],0,10000) for k in ('fadeInMs','fadeOutMs')) and type(b['loop']) is bool and
                    (number(b['loopEndMs'],0,0) and number(b['loopBlendMs'],0,0) or b['loop'] and
                     number(b['loopBlendMs'],50,3000) and number(b['loopEndMs'],4*b['loopBlendMs']+1,9007199254740991))):
                return False
        if 'effect' in row:
            e=row['effect']
            if not (keys(e,('id','sha256','minGainPercent','maxGainPercent','cycleMs')) and official(e['id']) and
                    sha(e['sha256']) and number(e['minGainPercent'],0,100) and
                    number(e['maxGainPercent'],e['minGainPercent'],100) and number(e['cycleMs'],250,15000)):
                return False
    return True


def _puzzle_authored_key(value):
    return match(value,r'[A-Za-z0-9_.-]{1,160}') and value not in ('.','..')


def _puzzle_button_index(value):
    return type(value) is int and 1<=value<=9999


def _inspection_button_states_valid(plan, in_market=False):
    rows=plan.get('buttons') if type(plan) is dict else None
    if type(rows) is not list:return True
    for row in rows:
        if type(row) is not dict:continue
        a=row.get('action')
        set_state=type(a) is dict and a.get('type')=='set-button-state'
        if not set_state and 'initialState' not in row:continue
        if not (in_market and _puzzle_button_index(row.get('index')) and _puzzle_authored_key(row.get('initialState')) and
                set_state and keys(a,('type','stateId')) and _puzzle_authored_key(a['stateId']) and
                a['stateId']!=row['initialState']):
            return False
    return True


def _memory_button_states_valid(params):
    if type(params) is not dict:return True
    bridge=params.get('stateBridge'); unlock=bridge.get('unlock') if type(bridge) is dict else None
    children=params.get('props')
    return (_inspection_button_states_valid(params.get('inspection'),True) and
            (type(children) is not list or all(type(p) is not dict or
             _inspection_button_states_valid(p.get('inspection'),True) for p in children)) and
            (type(unlock) is not dict or 'buttonState' not in unlock or _puzzle_authored_key(unlock['buttonState'])))


def scene_playback_valid(v):
    """Bound plain JSON at this boundary; the Unity compiler owns semantics."""
    import math,re
    budgets={'actions':384,'propRecipes':160,'audioCues':160}
    if not keys(v,('schemaVersion',*budgets)) or v['schemaVersion']!='ngs.scene-playback.v1':
        return False
    nodes=0
    unsafe_key=re.compile(r'(?:__proto__|constructor|prototype|localFile|fileName|filename|.*(?:path|url|uri))',re.I|re.ASCII)
    key_shape=re.compile(r'[A-Za-z_][A-Za-z0-9_.-]{0,63}')
    controls=re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f/\\\ud800-\udfff]')
    scheme=re.compile(r'^(?:[a-z]:|(?:file|https?|ftps?|sftp|smb|data|blob|ipfs):|~(?:[.\s]|$))',re.I|re.ASCII)
    resource=re.compile(r'(?:%(?:2f|5c)|\.(?:json|xml|asset|unity|bundle|png|jpe?g|svg|webp|gif|ogg|mp3|mp4|wav|m4a|mov|webm|zip|txt|csv|md|sh|ps1|bat|exe|dll|so|dylib)\s*$)',re.I)
    def value(x,depth):
        nonlocal nodes
        nodes+=1
        if depth>14 or nodes>24000:return False
        if x is None or type(x) is bool:return True
        if type(x) is int:return abs(x)<=9007199254740991
        if type(x) is float:return math.isfinite(x) and abs(x)<=9007199254740991
        if type(x) is str:
            return (len(x.encode('utf-16-le',errors='surrogatepass'))//2<=2048 and
                    not controls.search(x) and not scheme.search(x.strip()) and not resource.search(x))
        if type(x) is list:return len(x)<=384 and all(value(y,depth+1) for y in x)
        if type(x) is dict:
            return len(x)<=384 and all(type(k) is str and key_shape.fullmatch(k) and not unsafe_key.fullmatch(k) and
                                        value(y,depth+1) for k,y in x.items())
        return False
    return (all(type(v[k]) is list and len(v[k])<=limit and
                all(type(row) is dict and value(row,2) for row in v[k]) for k,limit in budgets.items()) and
            all(type(row.get('params')) is not dict or
                _inspection_button_states_valid(row['params'].get('inspectionPuzzles')) for row in v['propRecipes']) and
            all(row.get('type')!='memory' or _memory_button_states_valid(row.get('params')) for row in v['actions']))


def _scene_player_frames_valid(graph,states):
    if 'playerActorFrames' not in graph:
        return 'defaultPlayerActorFrameId' not in graph and all('playerActorFrameId' not in s for s in states)
    rows=graph['playerActorFrames'];ids=set()
    if type(rows) is not list or len(rows)>160 or 'playerActorId' in graph:return False
    for row in rows:
        if not (keys(row,('id','title','actorId')) and match(row['id'],_SCENE_PLAYER_FRAME_ID) and row['id'] not in ids and
                type(row['title']) is str and 1<=len(row['title'].encode('utf-16-le',errors='surrogatepass'))//2<=100 and
                row['title']==row['title'].strip('\u0009\u000a\u000b\u000c\u000d\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff') and not __import__('re').search(r'[\x00-\x1f\x7f\ud800-\udfff]',row['title']) and
                (row['actorId'] is None or match(row['actorId'],r'request[.]official[.][a-f0-9]{64}'))):return False
        ids.add(row['id'])
    default=graph.get('defaultPlayerActorFrameId')
    return (default is None or match(default,_SCENE_PLAYER_FRAME_ID) and default in ids) and all(
        'playerActorId' not in s and ('playerActorFrameId' not in s or
        match(s['playerActorFrameId'],_SCENE_PLAYER_FRAME_ID) and s['playerActorFrameId'] in ids) for s in states)


def _scene_dialogue_lines_valid(lines):
    if not (type(lines) is list and 1<=len(lines)<=240 and
            all(keys(l,('dialogueId','revision','officialRequestId','lineId')) and
                match(l['dialogueId'],r'request\.official\.[a-f0-9]{64}') and type(l['revision']) is int and
                1<=l['revision']<9007199254740991 and match(l['officialRequestId'],r'request\.official\.[a-f0-9]{64}') and
                match(l['lineId'],r'(?:line-[1-9][0-9]{0,4}|beat-[a-z][a-z0-9_-]{0,63})') for l in lines)):
        return False
    first=lines[0]
    if len({l['lineId'] for l in lines})!=len(lines):return False
    for i,l in enumerate(lines):
        if any(l[k]!=first[k] for k in ('dialogueId','revision','officialRequestId')):return False
        if first['lineId'].startswith('line-'):
            if l['lineId']!='line-'+str(int(first['lineId'][5:])+i):return False
        elif not l['lineId'].startswith('beat-'):return False
    return True


def _puzzle_scene_reactions_valid(scope, local, reaction_ids, key):
    rows=scope.get('reactions',[])
    if type(rows) is not list:return False
    inputs=set()
    for r in rows:
        if not (keys(r,('id','title','stateId','trigger','dialogue')) and key(r['id']) and
                r['id'] not in reaction_ids and type(r['title']) is str and 0<len(r['title'])<=100 and
                r['title'].strip()==r['title'] and not re.search(r'[\x00-\x1f\x7f\ud800-\udfff]',r['title']) and
                r['stateId'] in local and r['stateId']!=scope['completionStateId']):
            return False
        t=r['trigger'];d=r['dialogue']
        if type(t) is not dict or not key(t.get('propId')):return False
        fields=('type','propId','buttonIndex')
        if 'propState' in t: fields+=('propState',)
        if t.get('type')=='prop-state' and keys(t,('type','propId','state')) and key(t['state']):
            target=t['state']
        elif (t.get('type')=='prop-button' and keys(t,fields) and _puzzle_button_index(t['buttonIndex']) and
              ('propState' not in t or key(t['propState']))):
            target=(t['buttonIndex'],t.get('propState'))
        elif (t.get('type')=='prop-button-state' and keys(t,('type','propId','buttonIndex','state')) and
              _puzzle_button_index(t['buttonIndex']) and key(t['state'])):
            target=(t['buttonIndex'],t['state'])
        else:return False
        signature=(r['stateId'],t['type'],t['propId'],target)
        if (signature in inputs or not keys(d,('presentation','lines')) or d['presentation']!='portrait' or
                not _scene_dialogue_lines_valid(d['lines'])):
            return False
        inputs.add(signature);reaction_ids.add(r['id'])
    return True


def _valid_mechanics_scope(scope,local,placements,mechanic_ids):
    p=scope['puzzle']['params']
    if type(p) is not dict or not keys(p,('mechanics',)+tuple(k for k in ('propEffects','placements') if k in p)):return False
    if type(p['mechanics']) is not list or not 1<=len(p['mechanics'])<=64:return False
    effects=p.get('propEffects',[])
    overrides=p.get('placements',[])
    if type(overrides) is not list or len(overrides)>64:return False
    if type(effects) is not list or len(effects)>64:return False
    def values(v,depth=0):
        if depth>6:return False
        if v is None or type(v) is bool:return True
        if type(v) in (int,float):return abs(v)<=1000000
        if type(v) is str:return len(v.encode('utf-16-le',errors='surrogatepass'))//2<=1024 and not __import__('re').search(r'[\x00-\x1f\x7f\ud800-\udfff]',v)
        if type(v) is list:return len(v)<=64 and all(values(x,depth+1) for x in v)
        return type(v) is dict and len(v)<=32 and all(match(k,r'[A-Za-z][A-Za-z0-9_-]{0,63}') and
            k not in ('constructor','prototype') and values(x,depth+1) for k,x in v.items())
    key=_puzzle_authored_key
    local_mechanics={};locations=set();effect_keys=set()
    for m in p['mechanics']:
        failed=type(m) is dict and 'failedSignal' in m
        if not (keys(m,('id','stateId','placementId','kind','settings','completedSignal')+(('failedSignal',) if failed else ())) and
                key(m['id']) and m['id'] not in mechanic_ids and m['stateId'] in local and m['stateId']!=scope['completionStateId'] and
                m['placementId'] in placements and m['kind'] in ('cut','paint','assemble','connect','kite-flight') and
                type(m['settings']) is dict and values(m['settings']) and key(m['completedSignal']) and
                (not failed or key(m['failedSignal']) and m['failedSignal']!=m['completedSignal'])):return False
        location=(m['stateId'],m['placementId'])
        if location in locations:return False
        locations.add(location);mechanic_ids.add(m['id']);local_mechanics[m['id']]=m
    allowed_placements={m['placementId'] for m in p['mechanics']};statuses={}
    for placement in overrides:
        if not (keys(placement,('placementId','size','collision','initialState','states')) and
                placement['placementId'] in allowed_placements and placement['placementId'] not in statuses and
                keys(placement['size'],('width','height')) and all(type(x) in (int,float) and 0<x<=1000 for x in placement['size'].values()) and
                placement['collision'] in ('none','box') and key(placement['initialState']) and
                type(placement['states']) is list and 1<=len(placement['states'])<=32):return False
        known=set()
        for row in placement['states']:
            if not (keys(row,('id','disabled')) and key(row['id']) and row['id'] not in known and type(row['disabled']) is bool):return False
            known.add(row['id'])
        if placement['initialState'] not in known:return False
        statuses[placement['placementId']]=known
    for effect in effects:
        if not (keys(effect,('stateId','placementId','propState')) and effect['stateId'] in local and
            effect['placementId'] in placements and key(effect['propState']) and
            (effect['placementId'] not in statuses or effect['propState'] in statuses[effect['placementId']])):return False
        pair=(effect['stateId'],effect['placementId'])
        if pair in effect_keys:return False
        effect_keys.add(pair)
    supplied=set()
    for e in scope['transitions']:
        t=e['trigger']
        if t['type']=='dialogue-complete':continue
        m=local_mechanics.get(t.get('puzzleId'))
        if t['type']!='puzzle-signal' or not m or e['from']!=m['stateId'] or t.get('signal') not in (m['completedSignal'],m.get('failedSignal')):return False
        pair=(t['puzzleId'],t['signal'])
        if pair in supplied:return False
        supplied.add(pair)
    return all((m['id'],m['completedSignal']) in supplied and ('failedSignal' not in m or (m['id'],m['failedSignal']) in supplied)
               for m in p['mechanics'])


def _project_independent_puzzle_scenes(graph):
    from copy import deepcopy
    if type(graph) is not dict or type(graph.get('puzzleScenes')) is not list or len(graph['puzzleScenes'])>80:
        return None
    try:
        outer=deepcopy(graph)
        scopes=outer.pop('puzzleScenes')
        mounts=outer.pop('puzzleMounts',[])
        if type(mounts) is not list or len(mounts)>80:return None
        placements={p['id'] for p in outer.get('mapObjects',{}).get('props',[])}
        mechanic_ids=set()
        if not (type(outer['mainStates']) is list and type(outer['dialogueBindings']) is list and scene_playback_valid(outer['playback'])):
            return None
        main_states=outer['mainStates']
        ids={m['id'] for m in main_states};owners={}
        for m in main_states:
            for s in m['subStates']:
                if s['id'] in ids:return None
                ids.add(s['id']);owners[s['id']]=m
        for m in main_states:
            if not all(owners.get(e['from']) is m and owners.get(e['to']) is m for e in m['subTransitions']):return None
        catalog={};reaction_ids=set()
        key=_puzzle_authored_key
        for scope in scopes:
            if not (keys(scope,('id','title','entryStateId','completionStateId','states','transitions','dialogueBindings','puzzle')+
                         (('reactions',) if 'reactions' in scope else ())) and
                    key(scope['id']) and scope['id'] not in catalog and type(scope['title']) is str and 0<len(scope['title'])<=80 and
                    type(scope['states']) is list and len(scope['states'])<=80 and type(scope['transitions']) is list and
                    len(scope['transitions'])<=240 and type(scope['dialogueBindings']) is list and len(scope['dialogueBindings'])<=240 and
                    keys(scope['puzzle'],('type','params')) and scope['puzzle']['type'] in ('market','mechanics') and
                    (scope['puzzle']['type']!='market' or
                        keys(scope['puzzle']['params'],('graphControl','coins','props','inspection','stateBridge','noticeStates')) and
                        scope['puzzle']['params']['graphControl'] is True)):
                return None
            local=set()
            for s in scope['states']:
                if not match(s['id'],_SCENE_STATE_ID) or s['id'] in ids or 'parentId' in s:return None
                local.add(s['id']);ids.add(s['id'])
            if (scope['entryStateId']==scope['completionStateId'] or not {scope['entryStateId'],scope['completionStateId']}<=local or
                not all(_scene_transition_shape(e) and 'trigger' in e and {e['from'],e['to']}<=local for e in scope['transitions']) or
                not all(d['stateId'] in local for d in scope['dialogueBindings']) or
                not _puzzle_scene_reactions_valid(scope,local,reaction_ids,key)):
                return None
            if scope['puzzle']['type']=='mechanics' and ('reactions' in scope or not _valid_mechanics_scope(scope,local,placements,mechanic_ids)):return None
            catalog[scope['id']]=scope
        if reaction_ids & (ids|set(catalog)) or not all(d['stateId'] in owners for d in outer['dialogueBindings']):return None
        used=set()
        for action in outer['playback']['actions']:
            if action.get('type')!='memory' or 'puzzleSceneId' not in action.get('params',{}):continue
            p=action['params']; scope_id=p['puzzleSceneId'];scope=catalog.get(scope_id);main=owners.get(action['stateId'])
            fields=('id','puzzleSceneId','triggerProp','returnStateId','continuationStateId')
            if 'gatedPortals' in p:fields+=('gatedPortals',)
            if not (keys(action,('type','stateId','params')) and keys(p,fields) and scope and scope['puzzle']['type']=='market' and main and scope_id not in used and
                    p['id']==scope_id and key(p['triggerProp']) and owners.get(p['returnStateId']) is main and
                    owners.get(p['continuationStateId']) is main and len({action['stateId'],p['returnStateId'],p['continuationStateId']})==3 and
                    (any(e['from']==p['returnStateId'] and e['to']==p['continuationStateId'] for e in main['subTransitions']) or
                     any(type(m) is dict and m.get('stateId')==p['returnStateId'] and m.get('continuationStateId')==p['continuationStateId'] for m in mounts))):
                return None
            used.add(scope_id)
            main['subStates']+=scope['states']
            main['subTransitions']+=scope['transitions']+[{'from':action['stateId'],'to':scope['entryStateId']},
                {'from':scope['completionStateId'],'to':p['returnStateId']}]
            outer['dialogueBindings']+=scope['dialogueBindings']
            mount={k:v for k,v in p.items() if k!='puzzleSceneId'}
            action['params']={**mount,**scope['puzzle']['params'],'entryStateId':scope['entryStateId'],'completionStateId':scope['completionStateId']}
        mount_ids=set()
        for m in mounts:
            if not (keys(m,('id','puzzleSceneId','stateId','triggerProp','returnStateId','continuationStateId')) and
                    key(m['id']) and m['id'] not in mount_ids and m['triggerProp'] in placements):return None
            scope=catalog.get(m['puzzleSceneId']);main=owners.get(m['stateId'])
            if not (scope and scope['puzzle']['type']=='mechanics' and scope['id'] not in used and main and
                    owners.get(m['returnStateId']) is main and owners.get(m['continuationStateId']) is main and
                    len({m['stateId'],m['returnStateId'],m['continuationStateId']})==3 and
                    any(e['from']==m['returnStateId'] and e['to']==m['continuationStateId'] for e in main['subTransitions'])):return None
            mount_ids.add(m['id']);used.add(scope['id'])
            main['subStates']+=scope['states']
            main['subTransitions']+=scope['transitions']+[{'from':m['stateId'],'to':scope['entryStateId']},
                {'from':scope['completionStateId'],'to':m['returnStateId']}]
            outer['dialogueBindings']+=scope['dialogueBindings']
        return outer if used==set(catalog) else None
    except (KeyError,TypeError,ValueError,AttributeError):
        return None


def valid_world_actor_frames(graph):
    rows=graph.get('worldActorFrames',[])
    if type(rows) is not list or len(rows)>160:return False
    ids=set()
    for row in rows:
        if not (keys(row,('id','title','actorId','placement')) and
                match(row['id'],r'world-actor-frame-[a-f0-9]{32}') and row['id'] not in ids and
                type(row['title']) is str and 1<=len(row['title'].encode('utf-16-le',errors='surrogatepass'))//2<=100 and
                row['title']==row['title'].strip() and not __import__('re').search(r'[\x00-\x1f\x7f\ud800-\udfff]',row['title']) and
                (row['actorId'] is None or match(row['actorId'],r'request[.]official[.][a-f0-9]{64}'))):return False
        ids.add(row['id'])
        point=row['placement']
        if point is None:continue
        if not (keys(point,('mapId','x','y','facing','memoryId')) and
                match(point['mapId'],r'map[.]instance[.][a-f0-9]{64}') and
                all(type(point[k]) is int and 0<=point[k]<=1000 for k in ('x','y')) and
                point['facing'] in ('n','ne','e','se','s','sw','w','nw') and
                (point['memoryId'] is None or match(point['memoryId'],r'[-a-zA-Z0-9_.]{1,160}') and point['memoryId'] not in ('.','..'))):return False
    return True


def scene_graph_valid(v):
    if type(v) is dict and ('puzzleScenes' in v or 'puzzleMounts' in v):
        view=_project_independent_puzzle_scenes(v)
        return view is not None and scene_graph_valid(view)
    fields=('title','initialMainStateId','mainStates','mainTransitions','references','dialogueBindings','storyId','actorBindings','mapBindings')
    if not (type(v) is dict and keys(v,fields+tuple(k for k in ('maps','mapArrivals','mapWarps','mapObjects','cinematicBindings','playerActorId','playerActorFrames','defaultPlayerActorFrameId','worldActorFrames','playback') if k in v)) and
            scene_actor_bindings_valid(v['actorBindings']) and
            valid_world_actor_frames(v) and
            ('playback' not in v or scene_playback_valid(v['playback'])) and
            ('playerActorId' not in v or match(v['playerActorId'],r'request[.]official[.][a-f0-9]{64}')) and
            match(v['storyId'],r'request\.official\.[a-f0-9]{64}') and
            type(v['mainStates']) is list and len(v['mainStates'])<=80 and
            type(v['mainTransitions']) is list and len(v['mainTransitions'])<=240):
        return False
    mains=v['mainStates']
    if not all(keys(s,('id','title','x','y','entryStateId','exitStateId','subStates','subTransitions')+_staging_keys(s)) and
               match(s['id'],_SCENE_STATE_ID) for s in mains):
        return False
    def scoped(edges, ids):
        return all(_scene_transition_shape(e) and all(type(e[k]) is str and e[k] in ids for k in ('from','to')) for e in edges)
    states=[];edges=v['mainTransitions'].copy()
    if not scoped(edges,{s['id'] for s in mains}):return False
    for main in mains:
        subs,links=main['subStates'],main['subTransitions']
        if not (type(subs) is list and len(states)+len(subs)+1<=80 and type(links) is list and len(edges)+len(links)<=240 and
                all(keys(s,('id','title','x','y')+_staging_keys(s)) and match(s['id'],_SCENE_STATE_ID) for s in subs)):
            return False
        ids={s['id'] for s in subs}
        p={k:main[k] for k in ('id','title','x','y')+_staging_keys(main)}
        for k in ('entryStateId','exitStateId'):
            val=main[k]
            if val is not None:
                if type(val) is not str or val not in ids:return False
                p[k]=val
        if not scoped(links,ids):return False
        states.append(p);states.extend(dict(s,parentId=p['id']) for s in subs);edges.extend(links)
    if not _scene_player_frames_valid(v,states):return False
    logical='maps' in v
    field='mapId' if logical else 'backgroundId'
    map_pattern=r'map[.]instance[.][a-f0-9]{64}' if logical else r'background[.]layers[.][a-f0-9]{64}'
    art_fields=('backgroundId','bundleId','sourceSha256','placementRevision','placementOfficialRequestId')
    def valid_background(row):
        return (all(match(row[k],r'background[.]layers[.][a-f0-9]{64}') for k in ('backgroundId','bundleId')) and
                row['backgroundId']!=row['bundleId'] and match(row['sourceSha256'],r'[a-f0-9]{64}') and
                type(row['placementRevision']) is int and 1<=row['placementRevision']<9007199254740991 and
                match(row['placementOfficialRequestId'],r'request[.]official[.][a-f0-9]{64}'))
    if logical:
        definitions=v['maps'];seen=set()
        if type(definitions) is not list or len(definitions)>80:return False
        for row in definitions:
            if not (keys(row,('id','title','background')) and match(row['id'],map_pattern) and row['id'] not in seen and
                    type(row['title']) is str and 0<len(row['title'].encode('utf-16-le',errors='surrogatepass'))//2<=80 and
                    row['title']==row['title'].strip('\u0009\u000a\u000b\u000c\u000d\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff') and not __import__('re').search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]',row['title']) and
                    keys(row['background'],art_fields) and valid_background(row['background'])):return False
            seen.add(row['id'])
    bindings=v['mapBindings']
    if type(bindings) is not list or len(bindings)>80:return False
    ids={s['id'] for s in states};mapped=set()
    if 'cinematicBindings' in v and not scene_cinematic_bindings_valid(v['cinematicBindings'],ids):return False
    base=('stateId','mapId') if logical else ('stateId',)+art_fields
    for row in bindings:
        if not (keys(row,base) and type(row['stateId']) is str and row['stateId'] in ids and
                row['stateId'] not in mapped and
                (match(row['mapId'],map_pattern) if logical else valid_background(row))):return False
        mapped.add(row['stateId'])
    slots=set();has_start=False;arrivals=v.get('mapArrivals',[])
    if type(arrivals) is not list or len(arrivals)>80:return False
    for row in arrivals:
        if not (keys(row,('stateId',field,'kind','x','y','facing')+_warp_fade_fields(row)) and _valid_warp_fade(row) and
                (row['kind']!='start' or 'fade' not in row) and type(row['stateId']) is str and row['stateId'] in ids and
                match(row[field],map_pattern) and row['kind'] in ('start','travel') and
                row['facing'] in ('n','ne','e','se','s','sw','w','nw') and
                all(type(row[k]) is int and 0<=row[k]<=1000 for k in ('x','y'))):return False
        slot=(row['stateId'],row['kind'])
        if slot in slots or row['kind']=='start' and has_start:return False
        slots.add(slot);has_start=has_start or row['kind']=='start'
    if 'mapObjects' in v:
        obj=v['mapObjects']; kinds={'inspect':('interact','close'),'switch':('interact',),'puzzle':('complete',)}
        object_fields=('props','zones','events')+(('stateWarps',) if type(obj) is dict and 'stateWarps' in obj else ())
        if not keys(obj,object_fields) or not all(type(obj[k]) is list and len(obj[k])<=64 for k in object_fields):return False
        def xy(n):return type(n) is int and 0<=n<=1000
        def general(r):return match(r[field],map_pattern) and type(r['title']) is str and 0<len(r['title'])<=80 and r['title']==r['title'].strip() and xy(r['x']) and xy(r['y'])
        warp_ids=set()
        for r in obj.get('stateWarps',[]):
            snap=('snapFacing',) if type(r) is dict and 'snapFacing' in r else ()
            if not (keys(r,('id',field,'title','x','y','endsStateId')+_warp_fade_fields(r)+snap) and _valid_warp_fade(r) and
                    (not snap or r['snapFacing'] in ('n','ne','e','se','s','sw','w','nw')) and general(r) and
                    match(r['id'],r'state-warp-[a-f0-9]{32}') and r['id'] not in warp_ids and
                    match(r['endsStateId'],_SCENE_STATE_ID)):return False
            warp_ids.add(r['id'])
        sources={};end_keys=set()
        for r in obj['props']:
            boundaries=tuple(k for k in ('activationStateId','deactivationStateId') if type(r) is dict and k in r)
            ends=('endSceneOn',) if type(r) is dict and 'endSceneOn' in r else ()
            images=('images',) if type(r) is dict and 'images' in r else ()
            if not (keys(r,('id','propDocumentId',field,'title','x','y','behavior')+boundaries+ends+images+tuple(k for k in ('heightMm','collisionDisabled','collisionByState','scalePercent') if type(r) is dict and k in r)) and
                    ('collisionDisabled' not in r or type(r['collisionDisabled']) is bool) and
                    ('scalePercent' not in r or type(r['scalePercent']) is int and 25<=r['scalePercent']<=400) and
                    ('collisionByState' not in r or type(r['collisionByState']) is dict and r['collisionByState'] and
                     set(r['collisionByState'])<= {'start','complete'} and all(type(v) is bool for v in r['collisionByState'].values())) and
                    ('heightMm' not in r or type(r['heightMm']) is int and 0<=r['heightMm']<=10000) and
                    all(match(r[k],r'state-[a-f0-9-]{36}') for k in boundaries) and
                    ('activationStateId' not in r or r['activationStateId']!=r.get('deactivationStateId')) and general(r) and match(r['id'],r'prop-[a-f0-9]{32}') and r['id'] not in sources and
                    match(r['propDocumentId'],r'request[.]official[.][a-f0-9]{64}') and type(r['behavior']) is str and r['behavior'] in kinds):return False
            if images:
                slots=r['images']
                if not (type(slots) is dict and slots and set(slots)<= {'detail','start','complete','placement'} and
                        all(keys(p,('propId','revision','sha256','imageSha256')) and
                            type(p['propId']) is str and 2<=len(p['propId'])<=80 and match(p['propId'],r'[a-z0-9]+(?:[-._][a-z0-9]+)*') and
                            type(p['revision']) is int and 1<=p['revision']<9007199254740991 and
                            all(match(p[k],r'[a-f0-9]{64}') for k in ('sha256','imageSha256')) for p in slots.values())):return False
            if ends:
                trigger=r['endSceneOn']
                if not (keys(trigger,('stateId','when')) and match(trigger['stateId'],_SCENE_STATE_ID) and
                        trigger['when'] in kinds[r['behavior']]):return False
                end_keys.add((r['id'],trigger['stateId'],trigger['when']))
            sources[r['id']]=kinds[r['behavior']]
        for r in obj['zones']:
            if not (keys(r,('id',field,'title','x','y','width','height')) and general(r) and match(r['id'],r'zone-[a-f0-9]{32}') and r['id'] not in sources and
                    xy(r['width']) and xy(r['height']) and r['width']>0 and r['height']>0 and r['x']+r['width']<=1000 and r['y']+r['height']<=1000):return False
            sources[r['id']]=('enter',)
        available={(e['from'],e['to']) for e in edges};event_keys=set()
        for r in obj['events']:
            if not (keys(r,('sourceId','from','to','when')) and all(type(r[k]) is str for k in ('sourceId','from','to','when')) and
                    (r['from'],r['to']) in available and r['sourceId'] in sources and r['when'] in sources[r['sourceId']]):return False
            k=(r['sourceId'],r['from'],r['when'])
            if k in event_keys or k in end_keys:return False
            event_keys.add(k)
    warps=v.get('mapWarps',[]);warp_ids=set()
    if type(warps) is not list or len(warps)>96:return False
    def point(p):return keys(p,('x','y')) and all(type(p[k]) is int and 0<=p[k]<=1000 for k in ('x','y'))
    for row in warps:
        if not (keys(row,('id','from','to','point','arrival','range','facing')+_warp_fade_fields(row)) and _valid_warp_fade(row) and match(row['id'],r'portal-[a-z0-9]{1,32}') and row['id'] not in warp_ids and
                all(match(row[k],map_pattern) for k in ('from','to')) and row['from']!=row['to'] and
                point(row['point']) and point(row['arrival']) and type(row['range']) is int and 8<=row['range']<=360 and
                row['facing'] in ('n','ne','e','se','s','sw','w','nw')):return False
        warp_ids.add(row['id'])
    bindings=v['dialogueBindings']
    if type(bindings) is not list or len(bindings)>80:return False
    state_ids={s['id'] for s in states};seen=set();total=0
    for b in bindings:
        if not (keys(b,('id','stateId','trigger','presentation','lines')) and type(b['stateId']) is str and
                b['id']=='dialogue-'+b['stateId'] and
                b['stateId'] in state_ids and b['stateId'] not in seen and b['trigger']=='onEnter' and
                b['presentation'] in ('portrait','billboard') and type(b['lines']) is list and b['lines']):
            return False
        seen.add(b['stateId']);total+=len(b['lines'])
        if total>240 or not _scene_dialogue_lines_valid(b['lines']):return False
    return scene_graph_layout_valid({'title':v['title'],'initialStateId':v['initialMainStateId'],
                                     'states':states,'transitions':edges,'references':v['references']})

class SceneGraphMetadata:
    route=ASSEMBLY_WRITER+'/scene-graph'
    def accepts_id(self,aid):return aid=='new' or match(aid,_SCENE_GRAPH_ID)
    def validate(self,content):need(scene_graph_valid(content))
    def target_id(self,aid,oid):return 'assembly.scene.'+oid[-64:] if aid=='new' else aid
    def result_ref(self,aid,rev):return 'binari/assemblies/'+aid+'/metadata.json'
    def read(self,provider,aid,rev):return provider.storage(self.route+'/revision',{'id':aid,'revision':rev})
    def write(self,provider,oid,p):
        aid=self.target_id(p['target']['path'],oid)
        return provider.storage(self.route,{'id':aid,'expected':p['expected'],'officialRequestId':oid,'content':p['content']})
    def matches(self,result,oid,mid,rev,content,*,provider=None):
        return type(result) is dict and result.get('schemaVersion')=='ngs.scene-assembly' and result.get('projectId')=='binari' and result.get('id')==mid and result.get('revision')==rev and result.get('officialRequestId')==oid and result.get('content')==content

ADAPTERS={MAP_START_ROOT:MapStartMetadata(),_RUNTIME_MAP_ROOT:MapStartMetadata(runtime=True),MAP_ROOT:MapMetadata(),ASSEMBLY_ROOT:AssemblyMetadata(),TITLE_ROOT:TitleMetadata(),SPRITE_ROOT:SpriteSheet(),PLACEMENT_ROOT:BackgroundPlacement()}

def planned(db,oid,taskid=None):
    need(match(oid,OFFICIAL))
    run=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
    need(run is not None and run['request_type']==TYPE and run['schema_version']==SCHEMA and
         run['project_id']=='binari' and run['state']=='planned' and run['reason'] in (None,'RS_COMPLETED'))
    raw=run['payload'].encode()
    p=strict_json(raw)
    need(keys(p,('schemaVersion','projectId','target','expected','content')) and
         p['schemaVersion']==SCHEMA and p['projectId']=='binari' and hashlib.sha256(raw).hexdigest()==run['payload_sha256'])
    target=p['target']
    scene=type(target) is dict and target.get('root')==ASSEMBLY_ROOT and target.get('kind')=='scene-graph'
    need(keys(target,('root','path','kind')) and type(target['root']) is str and target['root'] in ADAPTERS and
         target['kind']==('scene-graph' if scene else 'spritesheet' if target['root']==SPRITE_ROOT else 'metadata') and target['path']!=oid and ((valid_pin(p['expected']) and not (scene and target['path']=='new')) or
         (target['root'] in (MAP_START_ROOT,_RUNTIME_MAP_ROOT) or scene and target['path']=='new') and keys(p['expected'],('revision','officialRequestId')) and
         type(p['expected']['revision']) is int and p['expected']['revision']==0 and p['expected']['officialRequestId'] is None))
    need(scene or len(raw)<=60*1024)
    adapter=SceneGraphMetadata() if scene else ADAPTERS[target['root']]
    if scene and target['path']!='new':need(valid_pin(p['expected']))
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
    def verify_prop_pins(self,pins,*,unavailable='FILE_UPDATE_ASSEMBLY_PROP_UNAVAILABLE',decorations=False,art=False):
        if not pins:return
        with self.prop_factory() as tx:
            out=tx.call('POST','/v1/workflow/props/assembly-bindings',{'decorationPins' if decorations else 'artPins' if art else 'pins':pins},missing=True)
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
                if isinstance(adapter,SceneGraphMetadata):mid=adapter.target_id(mid,oid)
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
                if isinstance(adapter,SceneGraphMetadata):mid=adapter.target_id(mid,oid)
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
