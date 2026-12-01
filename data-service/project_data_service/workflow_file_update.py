"""One official full JSON metadata replacement, through typed storage adapters."""
import base64,hashlib,re,time
from .title_contract import MAX_REV as TITLE_MAX_REV,result_ref as title_ref,title_meta,state as title_state
from .workflow_title import storage as title_storage
from .workflow_save_reservation import save_handoff
from .filex_read import canonical,digest
from .workflow_cinematic import WorkflowCinematic,CinematicConflict,need,keys,match,serve as serve_workflow
from .workflow_cinematic_sequence import exact_claim,strict_json,OFFICIAL,SAFE_INT
from .filex_writer_binding import writer as connect
from .assembly_contract import content as assembly_content,MAX_REV as ASSEMBLY_MAX_REV,SPIRIT_TYPE,playable,affected_conditions_exist,definitions_preserved,state as assembly_state
from .workflow_assembly import WRITER as ASSEMBLY_WRITER,ref as assembly_ref
from .workflow_map import WRITER as MAP_WRITER,graph_valid, preserve_perspective,changed_decoration_pins,ref as map_ref

PATH='/v1/storage/workflow-file-update'
CAP='workflow.file-update.v1'
ROUTES=(PATH,PATH+'/result',PATH+'/asset')
TYPE='file.update'
SCHEMA='ngs.file-update.v1'
KEY='file_update'
MAP_ROOT='canonical-files/binari/cinematics/maps'
ASSEMBLY_ROOT='canonical-files/binari/cinematics/assemblies'
TITLE_ROOT='canonical-files/binari/ui/titles'
SPRITE_ROOT='canonical-files/binari/npcs'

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
                result['map']['mapId']==content['mapId'] and result['puzzles']==content['puzzles'])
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
        unique={tuple(sorted(pin.items())):pin for x in rows if x['type']!=SPIRIT_TYPE for pin in x['bindings'].values()}
        provider.verify_prop_pins(list(unique.values()))
        prior_spirit={x['id']:x['bindings']['spirit'] for x in prior['puzzles'] if x['type']==SPIRIT_TYPE}
        changed={tuple(sorted(x['bindings']['spirit'].items())):x['bindings']['spirit'] for x in rows
                 if x['type']==SPIRIT_TYPE and prior_spirit.get(x['id'])!=x['bindings']['spirit']}
        provider.verify_prop_pins([{'prop':{k:v for k,v in pin.items() if k!='imageScalePercent'},'visibility':'both',
                                   **({'imageScalePercent':pin['imageScalePercent']} if 'imageScalePercent' in pin else {})}
                                  for pin in changed.values()],
                                 unavailable='FILE_UPDATE_ASSEMBLY_SPIRIT_PROP_UNAVAILABLE',decorations=True)
        next_state={**prior,'revision':rev,'updatedAt':int(time.time()*1000),'officialRequestId':oid,'puzzles':rows}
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

class SpriteSheet:
    def accepts_id(self,mid):
        return type(mid)is str and re.fullmatch(r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}/spritesheets/request\.official\.[a-f0-9]{64}/(?:n|ne|e|se|s|sw|w|nw)/(?:quarter|pixel)',mid) is not None
    def validate(self,content):
        need(keys(content,('sha256','offsets')) and match(content['sha256'],r'[a-f0-9]{64}'))
        offsets=content['offsets']
        need(type(offsets)is list and len(offsets)==9 and all(keys(o,('x','y')) and type(o['x'])is int and type(o['y'])is int
            and abs(o['x'])<=448 and abs(o['y'])<=352 for o in offsets) and any(o['x'] or o['y'] for o in offsets))
    def result_ref(self,mid,rev):
        return 'binari/npcs/'+mid+'/metadata.json'
    def transact(self,provider,oid,p,op,artifact=None):
        npc,_,sheet,direction,variant=p['target']['path'].split('/')
        packet={'npcId':npc,'officialRequestId':sheet,'direction':direction,'variant':variant,'editRequestId':oid,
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

ADAPTERS={MAP_ROOT:MapMetadata(),ASSEMBLY_ROOT:AssemblyMetadata(),TITLE_ROOT:TitleMetadata(),SPRITE_ROOT:SpriteSheet()}

def planned(db,oid):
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
         target['kind']==('spritesheet' if target['root']==SPRITE_ROOT else 'metadata') and target['path']!=oid and valid_pin(p['expected']))
    adapter=ADAPTERS[target['root']]
    is_title=target['root']==TITLE_ROOT
    need(is_title or canonical(p)==raw and digest(p)==run['payload_sha256'])
    need(adapter.accepts_id(target['path']) and
         (target['root']!=ASSEMBLY_ROOT or p['expected']['revision']<ASSEMBLY_MAX_REV) and
         (not is_title or p['expected']['revision']<TITLE_MAX_REV))
    adapter.validate(p['content'])
    tasks=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(oid,)).fetchall()
    need(len(tasks)==1);task=tasks[0]
    need(task['task_id']=='workflow.task.'+digest([oid,KEY]) and task['task_key']==KEY and
         task['task_type']==TYPE and task['worker_type']==('postprocess' if target['root']==SPRITE_ROOT else 'file') and
         all(task[col] is None for col in task.keys() if col.startswith('depends_on_task_id')) and
         (strict_json(task['task_input'].encode())=={k:p[k] for k in ('target','expected','content')} if is_title else
          task['task_input'].encode()==canonical({k:p[k] for k in ('target','expected','content')})))
    return run,task,(p,adapter)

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
                _,task,(p,adapter)=planned(db,oid)
                mid=p['target']['path'];rev=p['expected']['revision']+1
                result_ref=adapter.result_ref(mid,rev)
                need(task['status']=='completed' and task['result_ref']==result_ref)
            if isinstance(adapter,SpriteSheet):return adapter.transact(self,oid,p,'edit-read')
            result=adapter.read(self,mid,rev)
        elif op=='asset':
            need(keys(packet,('claim',)))
            with exact_claim(self.planner,packet['claim'],planned) as (oid,(p,adapter)):
                need(isinstance(adapter,SpriteSheet))
                return adapter.transact(self,oid,p,'edit-source')
        else:
            need(op=='publish' and (keys(packet,('claim',)) or keys(packet,('claim','artifact'))))
            with exact_claim(self.planner,packet['claim'],planned) as (oid,(p,adapter)):
                mid=p['target']['path'];rev=p['expected']['revision']+1
                result_ref=adapter.result_ref(mid,rev)
                need(('artifact' in packet)==isinstance(adapter,SpriteSheet))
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
    return serve_workflow(handler,attribute='workflow_file_update',path=PATH,capability=CAP,body_limits={PATH:8*1024*1024})
