"""Private local planner claim verifier. No database writes or legacy reads."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import unicodedata

from .filex_read import canonical,digest
from .workflow_pose_recipes import POSE_RECIPES
from .workflow_db_boundary import workflow_snapshot_open

IDENTITY=('officialRequestId','taskId','projectId','npcId','payloadSha256')
SCHEMA='ngs.npc-one-stop.replace.v1'
NEW_SCHEMA='ngs.npc-one-stop.v1'
SELECTION_NEW='ngs.npc-one-stop.selection.v1'
SELECTION_REPLACE='ngs.npc-one-stop.selection.replace.v1'
REGENERATE_TYPE='npc.animation.regenerate'
REGENERATE_SCHEMA='ngs.npc-animation.regenerate.v1'
REGENERATE_V2='ngs.npc-animation.regenerate.v2'
REGENERATE_V3='ngs.npc-animation.regenerate.v3'
GENERATE_TYPE='npc.animation.generate-named'
GENERATE_SCHEMA='ngs.npc-animation.generate.v1'
GENERATE_DUAL_SCHEMA='ngs.npc-animation.generate.v2'
GENERATE_DIAGONAL_SCHEMA='ngs.npc-animation.generate.v3'
GENERATE_FINAL_SCHEMA='ngs.npc-animation.generate.v4'
DIAGONAL_SIDE_PORTRAITS={'e':'se','w':'sw'}
SELECTION_V2_NEW='ngs.npc-one-stop.selection.v2'
SELECTION_V2_REPLACE='ngs.npc-one-stop.selection.replace.v2'
SELECTION_V2=(SELECTION_V2_NEW,SELECTION_V2_REPLACE)
SELECTION_SCHEMAS=(SELECTION_NEW,SELECTION_REPLACE,*SELECTION_V2)
REPLACE_SCHEMAS=(SCHEMA,SELECTION_REPLACE,SELECTION_V2_REPLACE)
BASIC_SCHEMA='ngs.npc-one-stop.basic.v1'
REPRESENTATIVE_ONLY_SCHEMA='ngs.npc-one-stop.basic.v2'
NPC_SCHEMAS=(SCHEMA,NEW_SCHEMA,BASIC_SCHEMA,REPRESENTATIVE_ONLY_SCHEMA,*SELECTION_SCHEMAS)
MOTION_ID=r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}'
POSES=tuple(POSE_RECIPES)
DIRECTIONS=('n','ne','e','se','s','sw','w','nw')
HASH=r'[a-f0-9]{64}'
CLAIM_KEYS=set(IDENTITY)|{'claimStamp'}
SAFE_INT=2**53-1


class ClaimDenied(Exception):
    pass


def require(ok):
    if not ok:raise ClaimDenied('WORKFLOW_DELETE_CLAIM_DENIED')


def matches(value,pattern):
    return type(value) is str and re.fullmatch(pattern,value) is not None


def motion_slot(preset_id):
    return hashlib.sha256(preset_id.encode('utf-8')).hexdigest()[:16]


def selection_rows(payload, *, allow_empty=False):
    rows=payload['motionSelection']
    require(type(rows) is list and (allow_empty or bool(rows)))
    ids=set()
    slots={}
    for row in rows:
        require(type(row) is dict and set(row)=={'presetId','posePreset','assetSetSha256'}
                and matches(row['presetId'],MOTION_ID) and row['posePreset'] in POSES
                and matches(row['assetSetSha256'],HASH))
        folded=row['presetId'].lower()
        slot=motion_slot(row['presetId'])
        require(folded not in ids and slot not in slots)
        ids.add(folded)
        slots[slot]=row
    return slots

class PrivatePlannerClaim:
    def __init__(self,path,dev,inode):
        self.path=Path(path)
        require(self.path.is_absolute() and str(self.path)==path and type(dev) is int and type(inode) is int)
        self.identity=(dev,inode)
        with self.snapshot():pass

    def check_path(self):
        p=self.path
        require(p.resolve(strict=True)==p)
        parent=p.parent.lstat();db=p.lstat()
        require(stat.S_ISDIR(parent.st_mode) and stat.S_IMODE(parent.st_mode)==0o700 and parent.st_uid==os.getuid()
                and stat.S_ISREG(db.st_mode) and stat.S_IMODE(db.st_mode)==0o600 and db.st_uid==os.getuid()
                and db.st_nlink==1 and (db.st_dev,db.st_ino)==self.identity)
        # No files are created by the verifier. Reject WAL and a stale SHM;
        # rollback-journal peers cannot commit a competing state transition
        # while the verified read transaction is held.
        for suffix in ('-wal','-shm'):
            side=Path(str(p)+suffix)
            require(not side.exists() and not side.is_symlink())

    @contextmanager
    def snapshot(self):
        self.check_path()
        db=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=2,isolation_level=None)
        try:
            db.row_factory=sqlite3.Row
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            require(db.execute('PRAGMA journal_mode').fetchone()[0]=='delete')
            require([row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
                ==['workflow_runs','workflow_tasks'])
            self.check_path()
            token=workflow_snapshot_open.set(True)
            try:
                yield db
                self.check_path()
            finally:
                workflow_snapshot_open.reset(token)
        finally:
            db.close()

    @contextmanager
    def authorized(self,claim):
        with self._selected(claim,'delete') as (identity,_,selection,pose_recipe):
            yield identity,selection,pose_recipe

    @contextmanager
    def authorized_preset(self,claim):
        with self._selected(claim,'preset') as authenticated:
            yield authenticated

    @contextmanager
    def authorized_representative(self,claim):
        with self._selected(claim,'planning_representative') as authenticated:
            yield authenticated

    @contextmanager
    def authorized_idle_plan(self,claim):
        with self._selected(claim,'planning_idle') as authenticated:
            yield authenticated

    @contextmanager
    def authorized_document_chain(self,claim,stage,*,read_save_support=False):
        key={'overview':'planning_overview','portrait-art':'planning_portrait_art',
             'representative':'planning_representative','idle':'planning_idle','combat':'planning_combat'}[stage]
        with self._selected(claim,key,chain_result=True,read_save_support=read_save_support) as authenticated:
            yield authenticated

    @contextmanager
    def authorized_portrait(self,claim):
        with self._selected(claim,'portrait_representative') as authenticated:
            yield authenticated

    @contextmanager
    def authorized_idle_portrait(self,claim):
        with self._selected(claim,'portrait_idle_reference') as authenticated:
            yield authenticated

    @contextmanager
    def authorized_combat_portrait(self,claim):
        with self._selected(claim,POSE_RECIPES['combat'].reference_key,pose='combat') as authenticated:
            yield authenticated

    @contextmanager
    def authorized_combat_direction_portrait(self,claim):
        with self.authorized_direction_portrait(claim,pose='combat') as authenticated:
            yield authenticated

    @contextmanager
    def authorized_direction_portrait(self,claim,*,pose='idle'):
        require(type(claim) is dict and type(claim.get('officialRequestId')) is str)
        oid=claim['officialRequestId']
        stem=POSE_RECIPES[pose].direction_prefix
        directions=[d for d in DIRECTIONS if claim.get('taskId')=='workflow.task.'+digest([oid,stem+d])]
        require(len(directions)==1)
        with self._selected(claim,stem+directions[0],direction=directions[0],chain_result=True,pose=pose) as (identity,character,pixel_direction):
            yield {**identity,'direction':directions[0],**({'referenceStage':'portrait_pixel_'+pose+'_reference'} if pixel_direction else {})},character

    @contextmanager
    def authorized_media(self,claim,kind,*,final_stage=False):
        require(kind in ('animation','frames') and type(claim) is dict
                and matches(claim.get('officialRequestId'),r'request\.official\.[a-f0-9]{64}')
                and matches(claim.get('taskId'),r'workflow\.task\.[a-f0-9]{64}'))
        oid=claim['officialRequestId']
        legacy={'workflow.task.'+digest([oid,f'{kind}_{motion}_{d}']):(motion,d)
                for motion in ('walk','run') for d in DIRECTIONS}
        motion,d=legacy.get(claim['taskId'],(None,None))
        key=f'{kind}_{motion}_{d}' if motion is not None else None
        with self._selected(claim,key,media=(kind,motion,d),final_stage=final_stage) as (identity,_,binding):
            yield {**identity,**binding}

    @contextmanager
    def authorized_static_pixel(self,claim):
        require(type(claim) is dict and matches(claim.get('officialRequestId'),r'request\.official\.[a-f0-9]{64}'))
        oid=claim['officialRequestId']
        choices={'workflow.task.'+digest([oid,f'portrait_pixel_{pose}_{d or "reference"}']):(pose,d)
                 for pose in POSES for d in (None,*DIRECTIONS)}
        require(type(claim.get('taskId')) is str and claim['taskId'] in choices)
        pose,direction=choices[claim['taskId']]
        with self._selected(claim,f'portrait_pixel_{pose}_{direction or "reference"}',pixel=(pose,direction)) as (identity,_):
            yield {**identity,'posePreset':pose,'direction':direction}

    @contextmanager
    def _selected(self,claim,key,*,media=None,direction=None,chain_result=False,pixel=None,pose='idle',read_save_support=False,final_stage=False):
        if final_stage:require(media is not None and media[0]=='animation' and key is None)
        is_npc_task=key!='delete'
        gated_pose=(pixel[0] if pixel else pose if direction is not None else
                    next((name for name,r in POSE_RECIPES.items() if key in (r.plan_key,r.reference_key)),None))
        recipe=POSE_RECIPES.get(gated_pose)
        combat_task=gated_pose=='combat'
        task_type,worker=(('npc.portrait-pixel','postprocess') if pixel is not None else {'animation':('npc.animation-native-png','animation'),
                           'frames':('npc.frames-postprocess','postprocess')}[media[0]] if media else (recipe.direction_type,'image') if direction else {
            'delete':('npc.delete-folder','file'),
            'preset':('npc.preset','document'),
            'planning_overview':('npc.plan-overview','document'),
            'planning_portrait_art':('npc.plan-portrait-art','document'),
            'planning_representative':('npc.plan-representative','document'),
            'planning_idle':('npc.plan-idle','document'),
            'planning_combat':('npc.plan-combat','document'),
            'portrait_representative':('npc.portrait-representative','image'),
            'portrait_idle_reference':('npc.portrait-idle-reference','image'),
            'portrait_combat_reference':('npc.portrait-combat-reference','image'),
        }[key])
        if final_stage:task_type,worker='npc.animation-render-finish','postprocess'
        require(type(claim) is dict and set(claim)==CLAIM_KEYS
                and matches(claim['officialRequestId'],r'request\.official\.[a-f0-9]{64}')
                and matches(claim['taskId'],r'workflow\.task\.[a-f0-9]{64}')
                and matches(claim['npcId'],r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}')
                and matches(claim['payloadSha256'],r'[a-f0-9]{64}')
                and claim['projectId']=='binari'
                and type(claim['claimStamp']) is int and 0<=claim['claimStamp']<=SAFE_INT)
        oid=claim['officialRequestId'];task=claim['taskId'];owner=claim['npcId']
        selected_media=media is not None and key is None
        require(key is not None or selected_media)
        with self.snapshot() as db:
            slot=None
            if selected_media:
                found=db.execute('SELECT task_key FROM workflow_tasks WHERE task_id=? AND official_request_id=?',
                                 (task,oid)).fetchone()
                require(found is not None)
                key=found['task_key']
                prefix='npc_finish' if final_stage else media[0]
                match=re.fullmatch(rf'{prefix}_motion_([a-f0-9]{{16}})_({"|".join(DIRECTIONS)})',key)
                require(match is not None)
                slot,media_direction=match.groups()
            require(task=='workflow.task.'+digest([oid,key]))
            row=db.execute("""SELECT r.*,t.*,t.updated_at AS task_stamp
                FROM workflow_tasks t JOIN workflow_runs r USING(official_request_id)
                WHERE t.task_id=? AND t.official_request_id=? AND t.status='running'
                AND t.task_type=? AND t.worker_type=? AND t.task_key=?
                AND t.result_ref IS NULL AND (? OR t.depends_on_task_id IS NULL) AND r.state='planned'""",
                (task,oid,task_type,worker,key,is_npc_task)).fetchone()
            named=row is not None and selected_media and task_type in ('npc.animation-native-png','npc.animation-render-finish') and row['request_type']==GENERATE_TYPE and row['schema_version'] in (GENERATE_SCHEMA,GENERATE_DUAL_SCHEMA,GENERATE_DIAGONAL_SCHEMA,GENERATE_FINAL_SCHEMA)
            dual=named and row['schema_version'] in (GENERATE_DUAL_SCHEMA,GENERATE_DIAGONAL_SCHEMA,GENERATE_FINAL_SCHEMA)
            regeneration=named or (row is not None and selected_media and row['request_type']==REGENERATE_TYPE
                          and row['schema_version'] in (REGENERATE_SCHEMA,REGENERATE_V2,REGENERATE_V3))
            require(row is not None and row['project_id']=='binari'
                    and (regeneration or row['request_type']=='npc.workflow'
                         and row['schema_version'] in (NPC_SCHEMAS if is_npc_task else REPLACE_SCHEMAS))
                    and row['task_stamp']==claim['claimStamp']
                    and type(row['registered_at']) is int and 0<=row['registered_at']<=SAFE_INT
                    and row['task_stamp']>=row['registered_at'] and row['reason'] is None
                    and row['payload_sha256']==claim['payloadSha256'])
            if final_stage:require(named and row['schema_version']==GENERATE_FINAL_SCHEMA)
            payload=json.loads(row['payload'])
            selection=regeneration or row['schema_version'] in SELECTION_SCHEMAS
            replacement=row['schema_version'] in REPLACE_SCHEMAS
            representative_only=row['schema_version']==REPRESENTATIVE_ONLY_SCHEMA
            basic=row['schema_version'] in (BASIC_SCHEMA,REPRESENTATIVE_ONLY_SCHEMA)
            if representative_only:
                require(key in ('preset','planning_overview','planning_portrait_art','planning_representative','portrait_representative'))
            if basic:require(direction is None and not media and not pixel and key!='delete')
            if regeneration:
                expanded=named or row['schema_version']==REGENERATE_V3
                fields={'schemaVersion','projectId','npcId','motionSelection'}|({'portrait'} if expanded else set())|({'animationNames'} if named else set())
                sources=('quarter','pixel') if dual else (None,)
                if named and row['schema_version']==GENERATE_FINAL_SCHEMA and isinstance(payload,dict) and 'presentations' in payload:
                    choices=payload['presentations']
                    require(type(choices)is list and 1<=len(choices)<=2 and all(x in sources for x in choices)
                            and len(set(choices))==len(choices))
                    sources=choices
                    fields.add('presentations')
                require(type(payload) is dict and set(payload)==fields
                        and payload['schemaVersion']==row['schema_version'] and payload['projectId']=='binari'
                        and payload['npcId']==owner)
                if expanded:
                    pin=payload['portrait']
                    require(type(pin)is dict and set(pin)=={'sourceId','sourceSha256','officialRequestId'} and
                        matches(pin['sourceId'],r'(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})') and
                        matches(pin['sourceSha256'],r'[a-f0-9]{64}') and
                        matches(pin['officialRequestId'],r'request\.official\.[a-f0-9]{64}'))
                slots=selection_rows(payload)
                animation_names={}
                if named:
                    if dual:require(len(slots)==1)
                    names=payload['animationNames']
                    require(type(names)is list and len(names)==len(slots))
                    for chosen,item in zip(payload['motionSelection'],names):
                        require(type(item)is dict and set(item)=={'presetId','name'} and item['presetId']==chosen['presetId'])
                        name=item['name']
                        require(type(name)is str and not re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029\\/\ud800-\udfff]',name)
                                and 0<len(name.encode('utf-16-le'))<=200 and name==unicodedata.normalize('NFC',name.strip()))
                        if dual:require(len(name.encode('utf-16-le'))<=180)
                        for source in sources:
                            label=name+(' · '+('축소' if source=='quarter' else '픽셀') if source else '')
                            item_id='animation.'+hashlib.sha256(label.lower().encode('utf-8')).hexdigest()
                            require(all(x['id']!=item_id for x in animation_names.values()))
                            variant_slot=motion_slot(source+':'+item['presetId'] if source else item['presetId'])
                            animation_names[variant_slot]={'id':item_id,'name':label,**({'sourcePresentation':source} if source else {})}
                    if dual:
                        only=next(iter(slots.values()))
                        slots={key:only for key in animation_names}
                c={'npcId':owner}
            else:
                fields={'schemaVersion','projectId','intent','character','sourceRefs'}
                require(type(payload) is dict
                        and payload.get('schemaVersion')==row['schema_version'] and payload.get('projectId')=='binari'
                        and type(payload.get('intent')) is str and 5<=len(payload['intent'])<=3500
                        and bool(payload['intent'].strip()) and type(payload.get('sourceRefs')) is list
                        and bool(payload['sourceRefs'])
                        and all(type(x) is str and 1<=len(x)<=300 and bool(x.strip()) for x in payload['sourceRefs']))
                if representative_only:
                    require(set(payload)==fields)
                    slots={}
                elif basic:
                    has_combat_requirements='combatRequirements' in payload
                    require(set(payload)==fields|{'includeCombat'}|({'combatRequirements'} if has_combat_requirements else set())
                            and type(payload['includeCombat']) is bool)
                    if has_combat_requirements:
                        requirements=payload['combatRequirements']
                        require(payload['includeCombat'] is True and type(requirements) is str
                                and 1<=len(requirements)<=900 and requirements==requirements.strip()
                                and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]',requirements))
                    slots={}
                elif selection:
                    require(set(payload)==fields|{'motionSelection'})
                    slots=selection_rows(payload, allow_empty=not replacement)
                else:
                    fields.add('includeCombat')
                    require(fields<=payload.keys()<=fields|{'motionPresets'} and payload['includeCombat'] is False
                            and ('motionPresets' not in payload or payload['motionPresets']=={'walk':'walk','run':'run'}))
                    slots={}
                c=payload['character']
                require(type(c) is dict and set(c)=={'npcId','name','slug','role','actId','chapterId'} and c['npcId']==owner
                        and matches(c['slug'],r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}' if replacement
                                    else r'[A-Za-z0-9._:-]{1,200}')
                        and all(matches(c[k],r'[A-Za-z0-9._:-]{1,200}') for k in ('actId','chapterId'))
                        and type(c['name']) is str and 1<=len(c['name'])<=60 and bool(c['name'].strip())
                        and type(c['role']) is str and 1<=len(c['role'])<=300 and bool(c['role'].strip()))
                if basic:
                    require(matches(c['slug'],r'[a-z0-9][a-z0-9._-]{1,79}') and owner=='npc.'+c['slug']
                            and c['actId'] in ('act1','act01') and matches(c['chapterId'],r'(?:ch|chapter0)[1-5]'))
                if owner.startswith('character.'):
                    require(replacement and 12<=len(owner)<=90 and matches(owner,r'character\.[a-z0-9]+(?:[-._][a-z0-9]+)*')
                            and c['slug']==owner.removeprefix('character.') and c['actId'] in ('act1','act01')
                            and matches(c['chapterId'],r'(?:ch|chapter0)[1-5]'))
                else:
                    require(owner.startswith('npc.'))
            selected_poses={'idle',*(v['posePreset'] for v in slots.values())} if row['schema_version'] in SELECTION_V2 else None
            if gated_pose is not None:
                require(gated_pose in (selected_poses if selected_poses is not None else
                    {'idle','combat'} if basic and payload.get('includeCombat') else {'idle'}))
            delete_predecessor=None
            if key=='preset' and owner.startswith('character.'):
                delete_predecessor='workflow.task.'+digest([oid,'delete'])
                delete_input=canonical({'npcId':owner,'scope':'exact-npc-folder','preserveRequestHistory':True,
                                        'noOldDataReuse':True}).decode()
                require(row['depends_on_task_id']==delete_predecessor and db.execute("""SELECT 1 FROM workflow_tasks
                    WHERE official_request_id=? AND task_id=? AND task_key='delete' AND task_type='npc.delete-folder'
                    AND worker_type='file' AND status='completed' AND result_ref=task_id AND depends_on_task_id IS NULL
                    AND task_input=?""",(oid,delete_predecessor,delete_input)).fetchone() is not None)
            if media:
                require(selection==selected_media and (not selection or slot in slots))
            expected={'npcId':owner}
            if direction is not None:expected['direction']=direction
            center_key=f'portrait_pixel_{gated_pose or "idle"}_reference'
            pixel_direction=(direction is not None and not media and
                             row['depends_on_task_id']=='workflow.task.'+digest([oid,center_key]))
            if (combat_task or selected_poses is not None) and direction is not None:
                require(pixel_direction)
            if pixel_direction or (selected_poses is not None and recipe and key==recipe.reference_key) or (key=='portrait_idle_reference' and row['task_input']==canonical(
                    {'npcId':owner,'imageStyle':'pixel-sprite.v1'}).decode()):
                expected['imageStyle']='pixel-sprite.v1'

            if key=='preset':
                expected.update(mode='fresh-replacement' if replacement else 'new',noOldDataReuse=True)
            elif key=='delete':
                expected.update(scope='exact-npc-folder',preserveRequestHistory=True,noOldDataReuse=True)
            media_binding=None
            if media:
                kind,motion,d=media
                if selection:
                    chosen=slots[slot]
                    d=media_direction
                    motion=chosen['presetId']
                    motion_fields={'motion':motion,'posePreset':chosen['posePreset'],'assetSetSha256':chosen['assetSetSha256']}
                    stem=f'motion_{slot}_{d}'
                else:
                    motion_fields={'motion':motion}
                    stem=f'{motion}_{d}'
                media_binding={**motion_fields,'direction':d}
                if named:media_binding['animation']=animation_names[slot]
                v2_media=(selected_poses is not None or row['schema_version']==REGENERATE_V2)
                media_pose=motion_fields.get('posePreset')
                expected.update(media_binding)
                if final_stage:
                    expected.update(stage='finish')
                    raw_task,up_task=(('workflow.task.'+digest([oid,prefix+stem])) for prefix in ('animation_','npc_upscale_'))
                    require(row['depends_on_task_id']==up_task)
                    for ident,prefix,typ,lane,parent,extra in (
                         (raw_task,'animation_','npc.animation-native-png','animation',None,{'output':'native-png'}),
                         (up_task,'npc_upscale_','npc.animation-render-upscale','postprocess',raw_task,{'stage':'upscale'})):
                        prior=db.execute('SELECT * FROM workflow_tasks WHERE task_id=? AND official_request_id=?',(ident,oid)).fetchone()
                        require(prior is not None and prior['task_key']==prefix+stem and prior['task_type']==typ and
                                prior['worker_type']==lane and prior['depends_on_task_id']==parent and
                                prior['status']=='completed' and matches(prior['result_ref'],r'npc\.transient\.[a-f0-9]{64}') and
                                prior['task_input']==canonical({'npcId':owner,**media_binding,**extra}).decode())
                else:
                    expected.update(output='native-png') if kind=='animation' else expected.update(input='native-png')
                if final_stage:
                    pass
                elif regeneration and kind=='animation':
                    require(row['depends_on_task_id'] is None)
                else:
                    if kind=='animation':
                        parent_key='portrait_'+d
                        parent_type,parent_worker='npc.portrait-direction','image'
                        parent_input={'npcId':owner,'direction':d}
                        if v2_media:
                            parent_key=f'portrait_pixel_{media_pose}_{d}'
                            parent_type,parent_worker='npc.portrait-pixel','postprocess'
                            parent_input['posePreset']=media_pose
                    else:
                        parent_key='animation_'+stem
                        parent_type,parent_worker='npc.animation-native-png','animation'
                        parent_input={'npcId':owner,**media_binding,'output':'native-png'}
                    parent='workflow.task.'+digest([oid,parent_key])
                    prior=db.execute("""SELECT task_input,depends_on_task_id FROM workflow_tasks
                        WHERE task_id=? AND official_request_id=? AND task_key=? AND task_type=?
                        AND worker_type=? AND status='completed'""",
                        (parent,oid,parent_key,parent_type,parent_worker)).fetchone()
                    if prior and kind=='animation' and not v2_media and prior['depends_on_task_id']=='workflow.task.'+digest([oid,'portrait_pixel_idle_reference']):
                        parent_input['imageStyle']='pixel-sprite.v1'
                    require(row['depends_on_task_id']==parent and prior is not None
                            and prior['task_input']==canonical(parent_input).decode())
                    if regeneration:
                        require(prior['depends_on_task_id'] is None)
                    elif v2_media and kind=='frames':
                        require(prior['depends_on_task_id']=='workflow.task.'+
                                digest([oid,f'portrait_pixel_{media_pose}_{d}']))
                if regeneration:
                    media_binding['regeneration']=True
                if v2_media:
                    media_binding['portraitPose']=media_pose
                if regeneration and row['schema_version'] in (REGENERATE_V3,GENERATE_SCHEMA,GENERATE_DUAL_SCHEMA,GENERATE_DIAGONAL_SCHEMA,GENERATE_FINAL_SCHEMA):
                    media_binding['portraitExpansion']=payload['portrait']
                if named and row['schema_version']==GENERATE_FINAL_SCHEMA:
                    media_binding['finalOnly']=True
                    if final_stage:media_binding['finalStage']=True
                if named and row['schema_version'] in (GENERATE_DIAGONAL_SCHEMA,GENERATE_FINAL_SCHEMA) and media_direction in DIAGONAL_SIDE_PORTRAITS:
                    media_binding['portraitSourceDirection']=DIAGONAL_SIDE_PORTRAITS[media_direction]
            if pixel is not None:
                pose,d=pixel
                expected.update(posePreset=pose,direction=d)
                pk=recipe.direction_prefix+d if d else recipe.reference_key
                pt=recipe.direction_type if d else recipe.reference_type
                pi={'npcId':owner,'imageStyle':'pixel-sprite.v1',**({'direction':d} if d else {})}
                pid='workflow.task.'+digest([oid,pk])
                require(row['depends_on_task_id']==pid and db.execute("""SELECT 1 FROM workflow_tasks
                    WHERE task_id=? AND official_request_id=? AND task_key=? AND task_type=?
                    AND worker_type='image' AND status='completed' AND task_input=?""",
                    (pid,oid,pk,pt,canonical(pi).decode())).fetchone() is not None)
            raw=canonical(payload)
            require(len(raw)<=65536 and raw.decode()==row['payload'] and digest(payload)==row['payload_sha256']
                    and row['task_input']==canonical(expected).decode())
            chain=False
            if key in ('planning_overview','planning_portrait_art','planning_representative','planning_idle','planning_combat'):
                expected_new={('planning_overview','npc.plan-overview'),('planning_portrait_art','npc.plan-portrait-art')}
                stage_rows=db.execute('''SELECT task_id,task_key,task_type,worker_type,task_input,depends_on_task_id
                    FROM workflow_tasks WHERE official_request_id=?
                    AND task_key IN ('planning_overview','planning_portrait_art')''',(oid,)).fetchall()
                if stage_rows:
                    slots={x['task_key']:x for x in stage_rows}
                    require(len(stage_rows)==2 and {(x['task_key'],x['task_type']) for x in stage_rows}==expected_new)
                    for k,upstream in (('planning_overview','preset'),('planning_portrait_art','planning_overview')):
                        x=slots[k]
                        require(x['task_id']=='workflow.task.'+digest([oid,k]) and x['worker_type']=='document'
                                and x['task_input']==canonical({'npcId':owner}).decode()
                                and x['depends_on_task_id']=='workflow.task.'+digest([oid,upstream]))
                    chain=True
                if key in ('planning_overview','planning_portrait_art','planning_combat'):require(chain)
            parents={
                'portrait_representative':('planning_representative','npc.plan-representative','document'),
                'planning_idle':('planning_representative','npc.plan-representative','document'),
                'planning_combat':('planning_representative','npc.plan-representative','document'),
                'portrait_combat_reference':('planning_combat','npc.plan-combat','document'),
                'portrait_idle_reference':('planning_idle','npc.plan-idle','document'),
                'planning_overview':('preset','npc.preset','document'),
                'planning_portrait_art':('planning_overview','npc.plan-overview','document'),
            }
            if chain:parents['planning_representative']=('planning_portrait_art','npc.plan-portrait-art','document')
            parent_row=('portrait_idle_reference','npc.portrait-idle-reference','image') if direction and not media else parents.get(key)
            def completed(k,kind,lane,inp=None):
                rid='workflow.task.'+digest([oid,k])
                if inp is None:inp={'npcId':owner}
                if k=='preset':
                    inp.update(mode='fresh-replacement' if replacement else 'new',noOldDataReuse=True)
                require(db.execute('''SELECT 1 FROM workflow_tasks
                    WHERE task_id=? AND official_request_id=? AND task_key=? AND task_type=? AND worker_type=?
                    AND status='completed' AND task_input=?''',
                    (rid,oid,k,kind,lane,canonical(inp).decode())).fetchone() is not None)
                return rid
            if pixel_direction:
                require(row['depends_on_task_id']==completed(center_key,'npc.portrait-pixel','postprocess',
                        {'npcId':owner,'posePreset':gated_pose,'direction':None}))
            elif parent_row:require(row['depends_on_task_id']==completed(*parent_row))
            additional=tuple(row[k] if k in row.keys() else None for k in
                             (f'depends_on_task_id_{slot}' for slot in range(2,6)))
            if key in ('portrait_idle_reference','portrait_combat_reference'):
                representative=completed('portrait_representative','npc.portrait-representative','image')
                # Historical single-edge rows still require the same representative receipt.
                require(additional in ((None,)*4,(representative,None,None,None)))
            else:
                require(additional==(None,)*4)
        identity={k:claim[k] for k in IDENTITY}
        if key=='delete':
            yield identity,c,tuple(slots.values()),selected_poses is not None
        elif key=='preset':
            # Representative-only names the generation graph, not the
            # blank planning categories. Use the default preset registry;
            # the block above still prohibits idle planning/image tasks.
            recipe_poses=None if representative_only else {'idle','combat'} if basic and payload.get('includeCombat') else selected_poses
            yield identity,c,delete_predecessor,recipe_poses
        elif media_binding is not None:
            yield identity,c,media_binding
        elif chain_result:
            base=(identity,c,pixel_direction if direction else chain)
            yield (*base,'save_started_at' in row.keys()) if read_save_support else base
        else:
            yield identity,c
