"""Scoped source-image publication and non-destructive sequence removal."""
import base64
import struct
import json
from hashlib import sha256
from .workflow_save_reservation import optionally_save, save_handoff
from .filex_read import digest, FilexRead, STORY_NPC_ROOT, STORY_NPC_INDEX
from .story_contract import read_story_source,NPC, SLUG, revision, state as story_state, LIMIT as STORY_LIMIT
from .workflow_story import WorkflowStory
from .filex_writer_binding import writer as scoped_writer
from .workflow_framework import DIRECTION_BACKGROUND_REFERENCE_READ, direction_background_reference_reader
from .prop_package_contract import manifest as prop_manifest, prop_id, title as prop_title
from .workflow_prop_package import WRITER as PROP_WRITER
from .workflow_cinematic import (WorkflowCinematic, CinematicConflict, Denied, BAD_TEXT, JS_ENDS, HASH, OFFICIAL, need, keys, match,
                                 serve as serve_cinematic)
from .workflow_cinematic_sequence import exact_claim, strict_json, sequence_graph, ref as sequence_ref

ORIGIN='/v1/cinematics/ownership/workflow-'
WRITER='/v1/workflow/cinematics-'
SOURCE='source'
CROP='source-crop'
CROP_FIELDS=('title','sourceSha256','width','height','left','top','right','bottom')
BACKGROUND='background'
BACKGROUND_QHD=(2560,1440)
BACKGROUND_PNG_BYTES=16*1024*1024
BACKGROUND_BODY=24*1024*1024
PIXEL='background-pixel'
CINE_BG='background-cinematic-source'
DRAFT='background-pixel-draft'
PIXEL_MODES=(CINE_BG,DRAFT,PIXEL)
ORIGINAL='background-original'
SPIRITUAL='background-spiritual'
V2_MODES=(ORIGINAL,SPIRITUAL,DRAFT,PIXEL)
ALL_PIXEL_MODES=tuple(dict.fromkeys((*PIXEL_MODES,*V2_MODES)))
V2_SCHEMA='ngs.background-pixel-workflow.v2'
VISION_TYPE='background.vision.workflow'
VISION_SCHEMA='ngs.background-vision-workflow.v1'
VISION_MODES=(ORIGINAL,SPIRITUAL)
V2_VARIANT={ORIGINAL:'original',SPIRITUAL:'spiritual',DRAFT:'pixel-draft',PIXEL:'pixel'}
V2_PARENT={SPIRITUAL:ORIGINAL,DRAFT:ORIGINAL,PIXEL:DRAFT}
SOURCE_MODES=(SOURCE,CROP,*ALL_PIXEL_MODES)
PIXEL_FIELDS=('title','timeOfDay','season','mood','color','location','requirements','additionalNotes')
PIXEL_SUFFIX={ORIGINAL:' · 원본',SPIRITUAL:' · 영적 시야',CINE_BG:' · 시네마틱 원본',DRAFT:' · 픽셀 생성본',PIXEL:' · 픽셀 보정'}
ARCHIVE='sequence-remove'
CONFIG={
 SOURCE:{'type':'cinematic.source.generate','schema':'ngs.cinematic-source-generate.v1',
         'key':'cinematic_source_generate','worker':'image','input':('title','prompt'),
         'capability':'workflow.cinematic-source-write.v1','filex':'workflowCinematicSourceV1'},
 CROP:{'type':'cinematic.source.crop','schema':'ngs.cinematic-source-crop.v1','key':'cinematic_source_crop','worker':'postprocess',
       'input':CROP_FIELDS,'capability':'workflow.cinematic-source-crop.v1','filex':'workflowCinematicSourceV1'},
 **{mode:{'type':'background.pixel.workflow','schema':'ngs.background-pixel-workflow.v1','key':key,'worker':worker,
          'input':PIXEL_FIELDS,'capability':'workflow.background-pixel-write.v1','filex':'workflowBackgroundPixelV1'}
    for mode,key,worker in zip(PIXEL_MODES,('background_cinematic_source','background_pixel_generate','background_pixel_postprocess'),
                               ('image','image','postprocess'))},
 **{mode:{'type':'background.pixel.workflow','schema':V2_SCHEMA,'key':key,'worker':'image',
          'input':PIXEL_FIELDS,'capability':'workflow.background-pixel-write.v1','filex':'workflowBackgroundPixelV1'}
    for mode,key in ((ORIGINAL,'background_original'),(SPIRITUAL,'background_spiritual'))},
 ARCHIVE:{'type':'cinematic.sequences.remove','schema':'ngs.cinematic-sequences-remove.v1',
          'key':'cinematic_sequences_remove','worker':'file','input':('sequenceIds',),
          'capability':'workflow.cinematic-sequence-remove.v1','filex':'workflowCinematicSequenceRemoveV1'},
}
RESULT_ARCHIVE='binari/cinematics/sequence-archive.json'
ROUTES=(ORIGIN+SOURCE,ORIGIN+SOURCE+'/read',ORIGIN+SOURCE+'/result',ORIGIN+SOURCE+'/reconcile',
        *(ORIGIN+CROP+suffix for suffix in ('','/read','/asset','/result','/reconcile')),
        *(ORIGIN+mode+suffix for mode in ALL_PIXEL_MODES for suffix in ('','/read','/asset','/result','/reconcile')),
        ORIGIN+ARCHIVE,ORIGIN+ARCHIVE+'/result')


def clean(v,chars,bytes_max):
    return (type(v)is str and 1<=len(v)<=chars and len(v.encode('utf-8'))<=bytes_max and
            v.strip(JS_ENDS)==v and BAD_TEXT.search(v) is None)


REFERENCE_IMAGE_MAX=5*1024*1024
REFERENCE_TOTAL_MAX=22*1024*1024
REFERENCE_POSE=r'(?:representative|idle|combat|named-[a-z0-9][a-z0-9_-]{0,47})'
REFERENCE_FIELDS={
    'background-composite':('bundleId','revision','officialRequestId','sha256'),
    'prop':('propId','revision','sha256','assetSha256'),
    'portrait':('npcId','posePreset','sha256'),
    'story-direction':('storyOwnerId','officialRequestId','sha256'),
}

def valid_image_pin(pin):
    if type(pin)is not dict or type(pin.get('kind'))is not str:return False
    kind=pin['kind']
    if kind not in REFERENCE_FIELDS or not keys(pin,('kind',*REFERENCE_FIELDS[kind])) or not match(pin['sha256'],HASH):
        return False
    if kind=='portrait':return match(pin['npcId'],NPC) and match(pin['posePreset'],REFERENCE_POSE)
    if kind=='story-direction':return match(pin['storyOwnerId'],OFFICIAL) and match(pin['officialRequestId'],OFFICIAL) and pin['storyOwnerId']!=pin['officialRequestId']
    if not revision(pin['revision']):return False
    if kind=='prop':return prop_id(pin['propId']) and match(pin['assetSha256'],HASH)
    return match(pin['bundleId'],r'background[.]layers[.][a-f0-9]{64}') and match(pin['officialRequestId'],OFFICIAL)


def valid_references(v):
    typed=type(v)is dict and 'images' in v
    if not keys(v,('backgroundSha256','characters','story','images') if typed else ('backgroundSha256','characters','story')):return False
    bg,chars,story=v['backgroundSha256'],v['characters'],v['story']
    if (bg is not None and not match(bg,HASH) or type(chars)is not list or len(chars)>4 or
        not all(keys(c,('npcId','portraitSha256')) and match(c['npcId'],NPC) and match(c['portraitSha256'],HASH) for c in chars) or
        len({c['npcId'] for c in chars})!=len(chars)):return False
    if story is not None:
        if not (keys(story,('storyId','revision','beatIds')) and match(story['storyId'],OFFICIAL) and revision(story['revision']) and
                type(story['beatIds'])is list and len(story['beatIds'])<=24 and
                all(match(b,SLUG) for b in story['beatIds']) and len(set(story['beatIds']))==len(story['beatIds'])):return False
    if typed:
        images=v['images']
        if not (bg is None and not chars and story is not None and len(story['beatIds'])==1 and
                type(images)is list and 1<=len(images)<=12 and all(valid_image_pin(p) for p in images) and
                (not any(p['kind']=='story-direction' for p in images) or len(images)==1 and images[0]['storyOwnerId']!=story['storyId']) and
                len({p.get('assetSha256',p['sha256']) for p in images})==len(images)):
            return False
    return bg is not None or bool(chars) or story is not None

def validate_input(mode,v,v2=False):
    split=v2 and type(v) is dict and 'spiritualRequirements' in v
    refs=mode==SOURCE and type(v) is dict and 'references' in v
    need(keys(v,(*CONFIG[mode]['input'],'sourceSceneSha256',*(('spiritualRequirements',) if split else ())) if v2 else (*CONFIG[mode]['input'],*(('references',) if refs else ()))))
    if refs:need(valid_references(v['references']))
    if split:need(clean(v['spiritualRequirements'],900,3600))
    if v2:need(v['sourceSceneSha256'] is None or match(v['sourceSceneSha256'],HASH))
    if mode==SOURCE:need(clean(v['title'],120,480) and clean(v['prompt'],2000,4000))
    elif mode==CROP:
        need(clean(v['title'],120,480) and match(v['sourceSha256'],HASH) and
             all(type(v[k])is int and 0<=v[k]<=4096 for k in CROP_FIELDS[2:]) and
             v['width']*v['height']<=8388608 and v['width']!=2*v['height'] and
             v['left']<v['right']<=v['width'] and v['top']<v['bottom']<=v['height'] and
             v['right']-v['left']==2*(v['bottom']-v['top']))
    elif mode in ALL_PIXEL_MODES:
        limits={'title':105,'timeOfDay':80,'season':80,'mood':160,'color':120,'location':160,'requirements':900,'additionalNotes':900}
        need(all((k=='additionalNotes' and v[k]=='') or clean(v[k],n,n*4) for k,n in limits.items()))
    else:
        ids=v['sequenceIds']
        need(type(ids)is list and 1<=len(ids)<=30 and all(match(x,OFFICIAL) for x in ids) and len(set(ids))==len(ids))
    return v


def graph(mode,db,oid):
    need(match(oid,OFFICIAL));c=CONFIG[mode]
    r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
    vision=r is not None and r['request_type']==VISION_TYPE and r['schema_version']==VISION_SCHEMA
    need(r is not None and (r['request_type']==c['type'] or vision and mode in VISION_MODES) and r['project_id']=='binari'
         and r['state']=='planned' and r['reason'] in (None,'RS_COMPLETED'))
    v2=mode in ALL_PIXEL_MODES and (vision or r['schema_version']==V2_SCHEMA)
    modes=VISION_MODES if vision else V2_MODES if v2 else PIXEL_MODES if mode in ALL_PIXEL_MODES else (mode,)
    need(mode in modes and (v2 or r['schema_version']==c['schema']))
    raw=r['payload'].encode('utf8');p=strict_json(raw)
    if vision:need('spiritualRequirements' in p)
    input_fields=(*c['input'],*(('references',) if mode==SOURCE and 'references' in p else ()))
    fields=('schemaVersion','projectId',*input_fields)
    need(keys(p,(*fields,*(k for k in ('sourceSceneSha256','spiritualRequirements') if k in p)) if v2 else fields) and
         p['schemaVersion']==r['schema_version'] and p['projectId']=='binari' and sha256(raw).hexdigest()==r['payload_sha256'])
    inp={k:p[k] for k in input_fields}
    if v2:
        need('sourceSceneSha256' not in p or match(p['sourceSceneSha256'],HASH))
        inp['sourceSceneSha256']=p.get('sourceSceneSha256')
        if 'spiritualRequirements' in p:inp['spiritualRequirements']=p['spiritualRequirements']
    validate_input(mode,inp,v2)
    tasks=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 5',(oid,)).fetchall()
    need(len(tasks)==len(modes))
    by_key={t['task_key']:t for t in tasks};previous=None
    for stage in modes:
        spec=CONFIG[stage];key=spec['key'];t=by_key.get(key)
        parent=V2_PARENT.get(stage) if v2 else None
        dependency=('workflow.task.'+digest([oid,CONFIG[parent]['key']]) if parent else None) if v2 else previous
        need(t is not None and t['task_id']=='workflow.task.'+digest([oid,key]) and
             t['task_type']==r['request_type'] and t['worker_type']==spec['worker'] and
             t['depends_on_task_id']==dependency and validate_input(stage,strict_json(t['task_input'].encode('utf8')),v2)==inp)
        previous=t['task_id']
    return r,by_key[c['key']],inp


def source_result(m,oid,title,mode=SOURCE,*,parent=None,source=None):
    background=mode in ALL_PIXEL_MODES
    raw_draft=parent is not None and mode==DRAFT
    limit=BACKGROUND_PNG_BYTES if background and type(m)is dict and (raw_draft or (m.get('width'),m.get('height'))==BACKGROUND_QHD) else 8*1024*1024
    base=('schemaVersion','projectId','officialRequestId','title','sha256','bytes','width','height')
    if parent is not None:
        need(keys(m,(*base,'variant','parentRequestId','sourceSha256')) and m['variant']==V2_VARIANT[mode] and
             m['parentRequestId']==parent and m['sourceSha256']==source)
    elif mode==SOURCE and type(m)is dict and 'storyDirection' in m:
        need(keys(m,(*base,'storyDirection','storyOwnerId')) and match(m['storyOwnerId'],OFFICIAL) and valid_references({'backgroundSha256':None,'characters':[],'story':m['storyDirection']}) and
             m['storyDirection'] is not None and len(m['storyDirection']['beatIds'])==1)
    else:need(keys(m,base))
    need(m['schemaVersion']==('ngs.background-source-result.v2' if parent is not None else
         'ngs.background-source-result.v1' if background else 'ngs.cinematic-source-result.v1') and m['projectId']=='binari' and m['officialRequestId']==oid and
         m['title']==title and match(m['sha256'],HASH) and type(m['bytes'])is int and 0<m['bytes']<=limit and
         type(m['width'])is int and type(m['height'])is int and
         ((m['width'],m['height']) in ((1536,1024),BACKGROUND_QHD) if background and not raw_draft else
          1<=m['width']<=4096 and 1<=m['height']<=4096 and m['width']*m['height']<=8388608 and
          (not raw_draft or abs(m['width']*9-m['height']*16)<=8 or (m['width'],m['height'])==(1536,1024))))
    if 'storyDirection' in m:
        return f"binari/stories/{m['storyOwnerId']}/directions/{oid}/metadata.json"
    return 'binari/cinematics/'+('backgrounds' if (mode in ALL_PIXEL_MODES) else 'sources')+'/'+m['sha256']+'.json'


class WorkflowCinematicProject(WorkflowCinematic):
    def __init__(self,planner,mode,*,writer_factory=None,source_reader=FilexRead):
        need(mode in CONFIG)
        super().__init__(planner,writer_factory=writer_factory)
        self.mode=mode
        self.source_reader=source_reader
    def ready(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:
            c=tx.capabilities()
            return type(c)is dict and c.get('namespace')=='canonical-files/binari/cinematics/' and c.get(CONFIG[self.mode]['filex']) is True
    def provider(self,endpoint,p,missing=False):
        need(endpoint in ('','/result','/reconcile'))
        with self.writer_factory() as tx:
            r=tx.call('POST',WRITER+(BACKGROUND if self.mode in ALL_PIXEL_MODES else SOURCE if self.mode==CROP else self.mode)+endpoint,p,missing=missing)
        if r is None:raise FileNotFoundError('cinematic project result not found')
        return r
    def graph(self,db,oid):return graph(self.mode,db,oid)
    @staticmethod
    def publication_id(oid,mode):
        return 'request.official.'+digest([oid,CONFIG[mode]['key']]) if mode in (CINE_BG,DRAFT,ORIGINAL,SPIRITUAL) else oid
    def title_suffix(self,oid,mode=None):
        mode=mode or self.mode
        if mode==ORIGINAL:
            with self.planner.snapshot() as db:
                run=db.execute('SELECT request_type FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
            if run and run['request_type']==VISION_TYPE:return ' · 비영안'
        return PIXEL_SUFFIX.get(mode,'')
    def predecessor(self,oid,inp,mode=None):
        mode=mode or self.mode
        v2='sourceSceneSha256' in inp
        if mode==ORIGINAL:return inp['sourceSceneSha256']
        if v2:stage=V2_PARENT[mode]
        else:stage=PIXEL_MODES[PIXEL_MODES.index(mode)-1]
        with self.planner.snapshot() as db:
            _,task,_=graph(stage,db,oid)
            need(task['status']=='completed')
        source_id=self.publication_id(oid,stage)
        m=self.provider('/result',{'officialRequestId':source_id},missing=True)
        prior=self.predecessor(oid,inp,stage) if v2 else None
        need(task['result_ref']==source_result(m,source_id,inp['title']+self.title_suffix(oid,stage),stage,
            parent=oid if v2 else None,source=prior))
        return m['sha256']

    def scene_reference(self,digest,include_bytes=True):
        with self.writer_factory() as tx:
            item=tx.call('POST',WRITER+BACKGROUND+'/identity',{'sourceSha256':digest},missing=True)
        need(type(item)is dict and item.get('sha256')==digest and
             (item.get('variant') in ('spiritual','pixel','original') if item.get('schemaVersion')=='ngs.background-source-result.v2'
              else item.get('schemaVersion')=='ngs.background-source-result.v1' and not item['title'].endswith(' · 픽셀 생성본')))
        if item.get('variant')=='original':
            # Resolve only a completed canonical same-project family, including
            # both visible branches and the pixel draft that links to this original.
            parent=item['parentRequestId']
            original_id=self.publication_id(parent,ORIGINAL)
            need(item['officialRequestId']==original_id and item.get('projectId')=='binari')
            checker=WorkflowCinematicProject(self.planner,SPIRITUAL if item['title'].endswith(' · 비영안') else PIXEL,writer_factory=self.writer_factory)
            checker.result({'officialRequestId':parent})
            with self.planner.snapshot() as db:
                _,old_task,old_inp=graph(ORIGINAL,db,parent)
                need(old_task['status']=='completed' and old_task['result_ref']==source_result(
                    item,original_id,old_inp['title']+self.title_suffix(parent,ORIGINAL),ORIGINAL,
                    parent=parent,source=old_inp['sourceSceneSha256']))
        if include_bytes:return {'sha256':digest,'base64':base64.b64encode(self.pixel_source(digest,True)).decode('ascii')}
    def direction_image(self,pin):
        kind=pin['kind'];image_sha=pin.get('assetSha256',pin['sha256'])
        try:
            if kind=='background-composite':
                with direction_background_reference_reader(),self.writer_factory() as tx:
                    row=tx.call('POST',DIRECTION_BACKGROUND_REFERENCE_READ,
                                {k:pin[k] for k in REFERENCE_FIELDS[kind]},missing=True)
                need(keys(row,('sourceSha256','sha256','base64','title')) and row['sourceSha256']==image_sha and
                     match(row['sha256'],HASH) and prop_title(row['title']))
                return ('background',row['sha256'],base64.b64decode(row['base64'],validate=True),
                        f"{row['title']} (레이어 합성본)",image_sha)
            if kind=='prop':
                package={k:pin[k] for k in ('propId','revision','sha256')}
                with scoped_writer('props') as tx:
                    row=tx.call('POST',PROP_WRITER+'/read',package,missing=True)
                    need(type(row)is dict and type(row.get('manifest'))is dict)
                    meta=row['manifest']
                    need(prop_manifest(meta) and digest(meta)==package['sha256'] and
                         all(meta[k]==package[k] for k in ('propId','revision')))
                    members=[a for a in (meta.get('renderOriginal'),meta['media']['detail']) if a and a['sha256']==image_sha]
                    need(bool(members) and members[0]['bytes']<=REFERENCE_IMAGE_MAX)
                    receipt=tx.call('POST',PROP_WRITER+'/asset',{'pin':package,'assetId':members[0]['assetId']},missing=True)
                need(keys(receipt,('assetId','sha256','bytes','base64')) and
                     receipt['assetId']==members[0]['assetId'] and receipt['sha256']==image_sha)
                raw=base64.b64decode(receipt['base64'],validate=True)
                need(len(raw)==members[0]['bytes']==receipt['bytes'])
                return 'prop',image_sha,raw,meta['title']
            npc,pose=pin['npcId'],pin['posePreset'];prefix=STORY_NPC_ROOT+npc+'/'
            with self.source_reader() as fs:
                index=strict_json(fs.get(STORY_NPC_INDEX,1024*1024))
                record=strict_json(fs.get(prefix+'metadata.json',1024*1024))
                need(type(index['characterOrder'])is list and npc in index['characterOrder'] and record['id']==npc and
                     record.get('status') not in ('deleted','archived') and clean(record['name'],120,480))
                if pose.startswith('named-'):
                    key=pose.removeprefix('named-');item=record['namedPortraits'][key]
                    aid=item['assetId'];file='image.png';label=item['name']
                else:
                    key=pose;aid=record['portraitSets'][key]['portraitAssetId'];file='portrait.png';label=pose
                    need(any(p.get('assetId')==aid for p in record['portraits']))
                need(aid==image_sha+'.png' and clean(label,120,480))
                raw=fs.get(prefix+'assets/portraits/'+key+'/'+file,REFERENCE_IMAGE_MAX)
            return 'character',image_sha,raw,f"{record['name']} ({label})"
        except (OSError,KeyError,TypeError,ValueError,AttributeError) as exc:
            code={'background-composite':'BACKGROUND_LAYER','prop':'PROP','portrait':'NPC_PORTRAIT'}[kind]
            raise CinematicConflict(f'CINEMATIC_{code}_REFERENCE_UNAVAILABLE') from exc

    def published_direction(self,pin,story_pin,owner):
        oid=pin['officialRequestId']
        prefix=f'canonical-files/binari/stories/{owner}/directions/{oid}/'
        try:
            need(pin['storyOwnerId']==owner)
            with self.source_reader() as fs:
                meta=strict_json(fs.get(prefix+'metadata.json',8192))
                source_result(meta,oid,meta['title'])
                need(meta.get('storyDirection')==story_pin and meta.get('storyOwnerId')==owner and meta['sha256']==pin['sha256'])
                raw=fs.get(prefix+'source.png',8*1024*1024)
                need(len(raw)==meta['bytes'])
            return 'story-direction',pin['sha256'],raw,meta['title']
        except (OSError,KeyError,TypeError,ValueError,AttributeError) as exc:
            raise CinematicConflict('CINEMATIC_DIRECTION_SOURCE_UNAVAILABLE_OR_CHANGED') from exc

    def source_reference_context(self,references):
        """Resolve only published scoped assets; keep storage authority inside PDS."""
        images=[];characters=[];story=None;size=0
        def add(kind,pin,raw,label,source=None):
            nonlocal size
            if not (33<=len(raw)<=(8*1024*1024 if kind=='story-direction' else REFERENCE_IMAGE_MAX) and raw[:8]==b'\x89PNG\r\n\x1a\n' and
                    sha256(raw).hexdigest()==pin and size+len(raw)<=REFERENCE_TOTAL_MAX and
                    all(image['sha256']!=pin for image in images)):
                raise CinematicConflict('CINEMATIC_REFERENCE_IMAGE_MISMATCH_OR_TOO_LARGE')
            size+=len(raw)
            images.append({'kind':kind,'sha256':pin,'base64':base64.b64encode(raw).decode('ascii'),'label':label,
                           **({'sourceSha256':source} if source else {})})
        bg=references['backgroundSha256']
        if bg is not None:
            try:
                row=self.scene_reference(bg)
                add('background',bg,base64.b64decode(row['base64'],validate=True),'배경 참조')
            except (Denied,FileNotFoundError,KeyError,ValueError) as exc:
                raise CinematicConflict('CINEMATIC_BACKGROUND_REFERENCE_UNAVAILABLE') from exc
        picks=references['characters']
        if picks:
            info=WorkflowStory(self.planner,source_reader=self.source_reader).npc_context(picks)
            with self.source_reader() as fs:
                for pin,context in zip(picks,info,strict=True):
                    npc=pin['npcId'];image_sha=pin['portraitSha256']
                    prefix=STORY_NPC_ROOT+npc+'/'
                    record=strict_json(fs.get(prefix+'metadata.json',1024*1024))
                    asset=image_sha+'.png'
                    try:
                        need(context['npcId']==npc and record['id']==npc and record['portraitSets']['representative']['portraitAssetId']==asset and
                             any(p.get('assetId')==asset for p in record['portraits']))
                        name=record['name'];need(clean(name,120,480))
                        raw=fs.get(prefix+'assets/portraits/representative/portrait.png',REFERENCE_IMAGE_MAX)
                    except (Denied,FileNotFoundError,KeyError,TypeError,ValueError) as exc:
                        raise CinematicConflict('CINEMATIC_NPC_PORTRAIT_REFERENCE_UNAVAILABLE') from exc
                    add('character',image_sha,raw,name)
                    planning=json.dumps({'profile':context['profile'],'overview':context.get('overview','')},ensure_ascii=False,separators=(',',':'))
                    characters.append({'npcId':npc,'name':name,'planning':planning.encode()[:16384].decode('utf-8','ignore')})
        pin=references['story']
        basis=next((ref for ref in references.get('images',()) if ref['kind']=='story-direction'),None)
        if basis:
            # Whole-frame editing derives continuity from the immutable publication,
            # not from a chapter that might have been revised after this still.
            add(*self.published_direction(basis,pin,basis['storyOwnerId']))
            return {'images':images,'characters':[],'story':{'title':images[0]['label'],
                'parentStoryId':basis['storyOwnerId'],'casting':'referenced','beats':[
                    {'id':pin['beatIds'][0],'kind':'direction','roleId':None,'text':'','direction':'Edit only the selected published frame.'}]}}
        if pin is not None:
            try:
                with self.source_reader() as fs:
                    data=read_story_source(fs.get,pin['storyId'])
                need(story_state(data) and data['storyId']==pin['storyId'] and data['revision']==pin['revision'])
                selected=set(pin['beatIds'])
                source_beats=data['script']['beats'] if 'script' in data else [{'id':'chapter-source','kind':'direction','roleId':None,'text':'','direction':data['markdown'].strip()}]
                beats=[b for b in source_beats if not selected or b['id'] in selected]
                need(not selected or len(beats)==len(selected))
                story={'title':data['title'],'beats':beats}
                if data.get('design',{}).get('kind')=='chapter':
                    need(not picks and bg is None and len(selected)==1)
                    story['casting']='referenced' if references.get('images') else 'uncast'
                    story['parentStoryId']=data['design']['story']['id']
                elif references.get('images'):
                    need(False)
            except (Denied,FileNotFoundError,KeyError,TypeError,ValueError) as exc:
                raise CinematicConflict('CINEMATIC_STORY_REFERENCE_REVISION_OR_BEATS_UNAVAILABLE') from exc
        for image in references.get('images',()):
            add(*self.direction_image(image))
        return {'images':images,'story':story,'characters':characters}

    def pixel_source(self,digest,include_bytes=False):
        with self.writer_factory() as tx:
            row=tx.call('POST',WRITER+BACKGROUND+('/asset' if include_bytes else '/source-status'),{'sourceSha256':digest},missing=True)
        if row is None:raise FileNotFoundError('background pixel source not found')
        need(keys(row,('title','sourceSha256','base64') if include_bytes else ('title','sourceSha256')) and row['sourceSha256']==digest
             and clean(row['title'],120,480))
        if include_bytes:
            raw=base64.b64decode(row['base64'],validate=True)
            need(len(raw)<=BACKGROUND_PNG_BYTES and sha256(raw).hexdigest()==digest)
            return raw
        return row['title']

    def result(self,p):
        need(keys(p,('officialRequestId',)) and match(p['officialRequestId'],OFFICIAL))
        oid=p['officialRequestId']
        with self.planner.snapshot() as db:
            _,task,inp=self.graph(db,oid)
            need(task['status']=='completed')
        if self.mode in SOURCE_MODES:
            save_id=self.publication_id(oid,self.mode)
            m=self.provider('/result',{'officialRequestId':save_id},missing=True)
            title=inp['title']+self.title_suffix(oid)
            v2='sourceSceneSha256' in inp
            source=self.predecessor(oid,inp) if v2 else None
            if v2 and self.mode==PIXEL:
                # RS sees the combined package as done only after both branches
                # independently publish and pass the exact same original pin.
                with self.planner.snapshot() as db:
                    _,spirit,_=graph(SPIRITUAL,db,oid)
                    need(spirit['status']=='completed')
                sid=self.publication_id(oid,SPIRITUAL)
                sm=self.provider('/result',{'officialRequestId':sid},missing=True)
                need(spirit['result_ref']==source_result(sm,sid,inp['title']+PIXEL_SUFFIX[SPIRITUAL],SPIRITUAL,
                    parent=oid,source=self.predecessor(oid,inp,SPIRITUAL)))
            if type(m)is dict and 'storyDirection' in m:
                need(m['storyDirection']==inp.get('references',{}).get('story'))
            ref=source_result(m,save_id,title,self.mode,parent=oid if v2 else None,source=source);out={'manifest':m}
        else:
            expected={**p,**inp};need(self.provider('/result',expected,missing=True)==expected)
            ref=RESULT_ARCHIVE;out={**inp}
        need(task['result_ref']==ref or self.mode==SOURCE and out.get('manifest',{}).get('storyDirection') and task['result_ref']==f'binari/stories/directions/{save_id}/metadata.json')
        ref=task['result_ref']
        return {'ok':True,'resultRef':ref,**out}
    def operate(self,op,p):
        if op=='result':return self.result(p)
        need((op in ('read','asset','publish','reconcile') if self.mode in (DRAFT,PIXEL,CROP,SPIRITUAL) else ('read','publish','reconcile') if self.mode in SOURCE_MODES else op=='publish') and
             keys(p,('claim','artifact') if self.mode in SOURCE_MODES and op=='publish' else ('claim',)))
        saving=op=='publish'
        reservation_context=(save_handoff(self.planner,p['claim'],require_reservation=True)
                             if saving and self.mode==CROP else optionally_save(self.planner,p['claim'],saving))
        with exact_claim(self.planner,p['claim'],self.graph) as (oid,inp), reservation_context as reservation:
            if op=='read':
                if self.mode==SOURCE and 'references' in inp:
                    return {**inp,'referenceContext':self.source_reference_context(inp['references'])}
                if self.mode==ORIGINAL:
                    selected=inp['sourceSceneSha256']
                    return {**inp,**({'sceneReference':self.scene_reference(selected)} if selected is not None else {})}
                if self.mode not in (SPIRITUAL,DRAFT,PIXEL):return inp
                previous=self.predecessor(oid,inp)
                out={**inp,'sourceSha256':previous}
                if self.mode in (SPIRITUAL,DRAFT):out['base64']=base64.b64encode(self.pixel_source(previous,True)).decode('ascii')
                return out
            v2='sourceSceneSha256' in inp
            source=self.predecessor(oid,inp) if (self.mode in (SPIRITUAL,DRAFT,PIXEL) and op in ('asset','publish')
                 or v2 and op in ('publish','reconcile')) else None
            if self.mode==CROP and op=='asset':
                with self.writer_factory() as tx:
                    row=tx.call('POST','/v1/workflow/cinematics/asset',{'sourceSha256':inp['sourceSha256']},missing=True)
                if row is None:raise FileNotFoundError('cinematic crop source not found')
                need(keys(row,('sourceSha256','base64')) and row['sourceSha256']==inp['sourceSha256'])
                raw=base64.b64decode(row['base64'],validate=True)
                need(33<=len(raw)<=8*1024*1024 and sha256(raw).hexdigest()==inp['sourceSha256'] and
                     struct.unpack_from('>II',raw,16)==(inp['width'],inp['height']))
                return raw
            if op=='asset':return self.pixel_source(source,include_bytes=True)
            save_id=self.publication_id(oid,self.mode)
            title=None if self.mode==ARCHIVE else inp['title']+self.title_suffix(oid)

            if op=='reconcile':
                value=self.provider('/reconcile',{'officialRequestId':save_id,'claimStamp':p['claim']['claimStamp']})
                if value=={'state':'absent_fenced'}:return value
                need(keys(value,('state','manifest')) and value['state']=='published')
                m=value['manifest']
                return {'state':'published','resultRef':source_result(m,save_id,title,self.mode,parent=oid if v2 else None,source=source)}
            if self.mode in SOURCE_MODES:
                a=p['artifact'];need(keys(a,('sha256','bytes','width','height','base64')) and type(a['base64'])is str and
                                    0<len(a['base64'])<=4*(((BACKGROUND_PNG_BYTES if self.mode in ALL_PIXEL_MODES else 8*1024*1024)+2)//3))
                m={**{k:v for k,v in a.items() if k!='base64'},'schemaVersion':('ngs.background-source-result.v1' if (self.mode in ALL_PIXEL_MODES) else 'ngs.cinematic-source-result.v1'),
                   'projectId':'binari','officialRequestId':save_id,'title':title}
                if v2:m={**m,'schemaVersion':'ngs.background-source-result.v2','variant':V2_VARIANT[self.mode],
                         'parentRequestId':oid,'sourceSha256':source}
                basis=None
                if self.mode==SOURCE and inp.get('references',{}).get('story'):
                    basis=next((ref for ref in inp['references'].get('images',()) if ref['kind']=='story-direction'),None)
                    context=self.source_reference_context(inp['references'])
                    edit=next((ref for ref in context['images'] if ref['kind']=='story-direction'),None)
                    if edit is not None:need(m['sha256']!=edit['sha256'])
                    if context['story'].get('casting') in ('uncast','referenced'):
                        m['storyDirection']=inp['references']['story']
                        m['storyOwnerId']=context['story']['parentStoryId']
                if source is not None:need(m['sha256']!=source)
                if self.mode==CROP:need(m['sha256']!=inp['sourceSha256'] and
                    (m['width'],m['height'])==(inp['right']-inp['left'],inp['bottom']-inp['top']))
                ref=source_result(m,save_id,title,self.mode,parent=oid if v2 else None,source=source)
                need(self.provider('',{'manifest':m,'base64':a['base64'],'claimStamp':p['claim']['claimStamp'],
                     **({'directionBasis':basis} if basis else {})})==m)
                if self.mode==CROP:reservation.complete(ref)
            else:
                with self.planner.snapshot() as db:
                    for i in inp['sequenceIds']:
                        _,t,_=sequence_graph(db,i)
                        need(t['status']=='completed' and t['result_ref']==sequence_ref(i))
                archive={'officialRequestId':oid,**inp}
                need(self.provider('',archive)==archive);ref=RESULT_ARCHIVE
            return {'ok':True,'resultRef':ref}

def serve(handler):
    pathname=handler.path.split('?',1)[0]
    mode=next((x for x in SOURCE_MODES if pathname in tuple(ORIGIN+x+y for y in ('','/read','/result','/reconcile','/asset'))),ARCHIVE)
    return serve_cinematic(handler,attribute='workflow_cinematic_'+mode.replace('-','_'),path=ORIGIN+mode,
                           capability=CONFIG[mode]['capability'],
                           body_limits={ORIGIN+mode:BACKGROUND_BODY} if mode in ALL_PIXEL_MODES else None)
