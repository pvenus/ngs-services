"""Bind the standalone file.delete task to the one pinned physical object."""
from contextlib import contextmanager
from hashlib import sha256
import re

from .filex_read import canonical,digest
from .workflow_cinematic import Denied,need,keys
from .workflow_cinematic_sequence import exact_claim,strict_json
from .single_target_delete import AuthorizedStorage,ClaimDenied,filex_execute,target_value
from .workflow_delete_claim import ClaimDenied as PlannerDenied
from .filex_cas_transport import PinnedDeleteRejected

TYPE='file.delete'
SCHEMA='ngs.file-delete.v1'
KEY='file_delete'
PROP_ROOT='canonical-files/binari/props'
UI_ROOT='canonical-files/binari/ui-assets'
TITLE_ROOT='canonical-files/binari/titles'
EFFECT_ROOT='canonical-files/binari/effect'
TTS_ROOT='canonical-files/binari/tts'
CINEMATIC_ROOT='canonical-files/binari/cinematics'
NPC_ROOT='canonical-files/binari/npcs'
NPC_PORTRAIT_GROUP_ROOT=NPC_ROOT+'/portrait-groups'
NPC_DESIGN_VARIANT_ROOT=NPC_ROOT+'/design-variants'
NPC_DESIGN_VARIANT_PATH=r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}/variant-[a-f0-9]{64}'
NPC_ANIMATION_ITEM_ROOT=NPC_ROOT+'/animation-items'
PORTRAIT_GROUP_PATH=r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}/(?:standard-(?:idle|combat)|named-(?!(?:representative|con|prn|aux|nul|com[1-9]|lpt[1-9])$)[a-z0-9][a-z0-9_-]{0,47})'
MOTION_ROOT='canonical-files/binari/motion-presets'
MOTION_ID=r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}'
BACKGROUND_ROOT='canonical-files/binari/cinematics/backgrounds'
LAYER_ROOT='canonical-files/binari/background-layers'
PROP_ASSEMBLY_ROOT='canonical-files/binari/cinematics/assembly-props'
PROP_ASSEMBLY_ID=r'prop\.assembly\.[a-f0-9]{64}'
LAYER_ID=r'background\.layers\.[a-f0-9]{64}'
MAP_ROOT='canonical-files/binari/maps'
ACTOR_ROOT='canonical-files/binari/actors'
STORY_ROOT='canonical-files/binari/stories'
PROP_DOCUMENT_ROOT='canonical-files/binari/prop-documents'
CHARACTER_PLAN_ROOT='canonical-files/binari/character-plans'
ASSEMBLY_ROOT='canonical-files/binari/assemblies'
MAP_ID=r'request\.official\.[a-f0-9]{64}'
NPC_ID=r'(?:character|npc|entity|enemy)\.[a-z0-9._-]{2,80}'
TASK_ID=r'workflow\.task\.[a-f0-9]{64}'

def cinematic_binding(target,expected):
    if not (target_value(target) and target['root']==CINEMATIC_ROOT and
            (keys(expected,('sourceSha256',)) or keys(expected,('sourceSha256','sequenceId'))) and
            type(expected['sourceSha256']) is str and re.fullmatch('[a-f0-9]{64}',expected['sourceSha256'])):
        return False
    source=expected['sourceSha256'];path=target['path']
    oid=r'request\.official\.[a-f0-9]{64}'
    if 'sequenceId' in expected:
        ident=expected['sequenceId']
        return (type(ident)is str and re.fullmatch(oid,ident) is not None and target['kind']=='directory' and
                path in ('sequences/'+ident,'scenes/'+source+'/sequences/'+ident))
    if target['kind']=='directory':return re.fullmatch('sequences/'+oid,path) is not None or path=='scenes/'+source
    return path in ('sources/'+source+'.json','sources/'+source+'.png') or re.fullmatch('results/'+oid+r'\.(mp4|json)',path) is not None

def active_cinematic(db,source,sequence_ids=(),*,whole_scene=False):
    # Match only the trusted structured fields, never free-form prompt text.
    render=db.execute("""SELECT 1 FROM workflow_runs r JOIN workflow_tasks t USING(official_request_id)
      WHERE r.project_id='binari' AND r.state IN ('awaiting_rs','planned') AND r.reason IS NULL
      AND r.request_type IN ('cinematic.generate','cinematic.sequence.generate')
      AND json_extract(r.payload,'$.sourceSha256')=? AND
      (t.status IN ('pending','running') OR t.status='failed' AND t.retry_count<t.retry_limit) LIMIT 1""",(source,)).fetchone()
    if render is not None:return True
    if whole_scene and db.execute("""SELECT 1 FROM workflow_runs edit JOIN workflow_tasks t USING(official_request_id)
      JOIN workflow_runs seq ON seq.official_request_id=json_extract(edit.payload,'$.sequenceId')
      WHERE edit.project_id='binari' AND edit.state IN ('awaiting_rs','planned') AND edit.reason IS NULL
      AND edit.request_type='cinematic.playback.update' AND json_extract(seq.payload,'$.sourceSha256')=?
      AND (t.status IN ('pending','running') OR t.status='failed' AND t.retry_count<t.retry_limit) LIMIT 1""",(source,)).fetchone() is not None:return True
    if not sequence_ids:return False
    return db.execute("""SELECT 1 FROM workflow_runs r JOIN workflow_tasks t USING(official_request_id)
      WHERE r.project_id='binari' AND r.state IN ('awaiting_rs','planned') AND r.reason IS NULL
      AND r.request_type='cinematic.playback.update' AND
      json_extract(r.payload,'$.sequenceId') IN (SELECT value FROM json_each(?)) AND
      (t.status IN ('pending','running') OR t.status='failed' AND t.retry_count<t.retry_limit) LIMIT 1""",
      (canonical(list(sequence_ids)).decode(),)).fetchone() is not None

def active_sequence_delete_dependency(db,sequence_id):
    return db.execute("""SELECT 1 FROM workflow_runs r JOIN workflow_tasks t USING(official_request_id)
      WHERE r.project_id='binari' AND r.state IN ('awaiting_rs','planned') AND r.reason IS NULL
      AND ((r.request_type IN ('cinematic.sequence.generate','cinematic.sequence.upscale') AND r.official_request_id=?)
        OR (r.request_type IN ('cinematic.playback.update','cinematic.sequence.upscale') AND
          json_extract(r.payload,'$.sequenceId')=?))
      AND (t.status IN ('pending','running','saving') OR t.status='failed' AND t.retry_count<t.retry_limit)
      LIMIT 1""",(sequence_id,sequence_id)).fetchone() is not None

def cinematic_storage_provider(planner,writer_factory,readiness):
    return AuthorizedStorage(authorize_for(planner,CINEMATIC_ROOT),lambda command:filex_execute(writer_factory,command),readiness)

def cinematic_inventory(planner,writer_factory,source):
    from .single_target_delete import CINEMATIC_INVENTORY
    need(type(source)is str and re.fullmatch('[a-f0-9]{64}',source))
    with planner.snapshot() as db:
        if active_cinematic(db,source):raise ValueError('active cinematic render')
    with writer_factory() as t:out=t.call('POST',CINEMATIC_INVENTORY,{'sourceSha256':source})
    need(keys(out,('sourceSha256','targets')) and out['sourceSha256']==source and type(out['targets']) is list and
         1<=len(out['targets'])<=512 and all(cinematic_binding(target,{'sourceSha256':source}) for target in out['targets']))
    need(len({t['path'] for t in out['targets']})==len(out['targets']))
    sequence_ids=[t['path'].split('/')[1] for t in out['targets'] if t['kind']=='directory']
    with planner.snapshot() as db:
        if active_cinematic(db,source,sequence_ids):raise ValueError('active cinematic render/playback')
    return out

def active_motion_dependency(db,preset):
    return db.execute("""SELECT 1 FROM workflow_runs r JOIN workflow_tasks t USING(official_request_id)
      WHERE r.project_id='binari' AND r.state IN ('awaiting_rs','planned') AND r.reason IS NULL
      AND (t.status IN ('pending','running','saving') OR t.status='failed' AND t.retry_count<t.retry_limit)
      AND (
       r.request_type='motion-preset.convert-2d' AND (
        json_extract(r.payload,'$.sourcePresetId')=? OR json_extract(r.payload,'$.variantPresetId')=?)
       OR json_extract(t.task_input,'$.motion')=?
       OR EXISTS(SELECT 1 FROM json_each(r.payload,'$.motionSelection')
        WHERE json_extract(value,'$.presetId')=?)
      ) LIMIT 1""",(preset,preset,preset,preset)).fetchone() is not None


def active_portrait_expansion_animation(db,owner,source,other_than=None):
    return db.execute(
        '''
        SELECT 1 FROM workflow_runs q JOIN workflow_tasks t USING(official_request_id)
        WHERE q.state IN ('planned','awaiting_rs') AND q.project_id='binari' AND q.reason IS NULL
          AND (t.status IN ('pending','running','saving') OR t.status='failed' AND t.retry_count<t.retry_limit)
          AND q.request_type IN ('npc.animation.regenerate','npc.animation.generate-named')
          AND json_extract(q.payload,'$.npcId')=? AND json_extract(q.payload,'$.portrait.sourceId')=?
          AND (? IS NULL OR json_extract(q.payload,'$.portrait.officialRequestId')<>?)
        LIMIT 1
        ''',(owner,source,other_than,other_than)).fetchone() is not None


def active_portrait_group_dependency(db,owner,source):
    family,key=source.split('-',1)
    return db.execute(
        '''
        SELECT 1 FROM workflow_runs q JOIN workflow_tasks t USING(official_request_id)
        WHERE q.state IN ('planned','awaiting_rs') AND q.project_id='binari' AND q.reason IS NULL
          AND (t.status IN ('pending','running','saving') OR t.status='failed' AND t.retry_count<t.retry_limit)
          AND (
             json_extract(q.payload,'$.npcId')=? AND (
               q.request_type IN ('npc.animation.regenerate','npc.animation.generate-named') AND q.schema_version IN ('ngs.npc-animation.regenerate.v3','ngs.npc-animation.generate.v1','ngs.npc-animation.generate.v2','ngs.npc-animation.generate.v3','ngs.npc-animation.generate.v4')
                 AND json_extract(q.payload,'$.portrait.sourceId')=?
               OR q.request_type='npc.animation.i2v' AND json_extract(q.payload,'$.portrait.sourceId')=json_extract(t.task_input,'$.portrait.sourceId') AND json_extract(q.payload,'$.portrait.sourceId')=?
               OR q.request_type='npc.portrait.eight-way' AND coalesce(json_extract(t.task_input,'$.source.id'),json_extract(t.task_input,'$.sourceId'))=?
               OR ?='named' AND q.request_type='npc.portrait.add' AND json_extract(q.payload,'$.key')=?
               OR ?='standard' AND (
                 q.request_type LIKE 'npc.%' AND json_extract(q.payload,'$.posePreset')=?
                 OR q.request_type IN ('npc.animation.regenerate','npc.animation.generate-named') AND t.task_type='npc.animation-native-png'
                   AND json_extract(t.task_input,'$.posePreset')=?
               )
             )
             OR ?='standard' AND q.request_type LIKE 'npc.%'
               AND json_extract(q.payload,'$.character.npcId')=?
          ) LIMIT 1
        ''',(owner,source,source,source,family,key,family,key,key,family,owner)).fetchone() is not None

def authorize_for(planner,root):
    def graph(db,oid):
        run=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
        need(run is not None and run['project_id']=='binari' and run['request_type']==TYPE and
             run['schema_version']==SCHEMA and run['state']=='planned' and run['reason'] is None)
        raw=run['payload'].encode()
        payload=strict_json(raw)
        need(keys(payload,('schemaVersion','projectId','target','expected')) and payload['schemaVersion']==SCHEMA
             and payload['projectId']=='binari' and sha256(raw).hexdigest()==run['payload_sha256'] and canonical(payload)==raw)
        target=payload['target'];expected=payload['expected']
        need(target_value(target) and target['root']==root)
        if root==PROP_ROOT:
            need(target['kind']=='directory' and 2<=len(target['path'])<=80 and re.fullmatch(r'[a-z0-9]+(?:[-._][a-z0-9]+)*',target['path']))
            need(keys(expected,('revision','sha256')) and type(expected['revision']) is int and 1<=expected['revision']<=2147483647
                 and type(expected['sha256']) is str and re.fullmatch('[a-f0-9]{64}',expected['sha256']))
        elif root in (UI_ROOT,TITLE_ROOT,EFFECT_ROOT,TTS_ROOT):
            need(target['kind']=='directory' and re.fullmatch(MAP_ID,target['path']) and keys(expected,('sha256',))
                 and type(expected['sha256']) is str and re.fullmatch('[a-f0-9]{64}',expected['sha256']))
            if root==TTS_ROOT:
                source_id=target['path']
                pending=db.execute("""SELECT 1 FROM workflow_runs r JOIN workflow_tasks t USING(official_request_id)
                  WHERE r.project_id='binari' AND r.state IN ('awaiting_rs','planned') AND r.reason IS NULL
                    AND (t.status IN ('pending','running','saving') OR t.status='failed' AND t.retry_count<t.retry_limit)
                    AND (json_extract(r.payload,'$.voice.id')=? OR json_extract(r.payload,'$.settings.tts.id')=?
                         OR EXISTS(SELECT 1 FROM json_each(r.payload,'$.bindings.tts')
                                   WHERE json_extract(value,'$.voiceId')=?)) LIMIT 1""",(source_id,source_id,source_id)).fetchone()
                need(pending is None)
        elif root==BACKGROUND_ROOT:
            need((target['kind']=='directory' and re.fullmatch(r'[a-f0-9]{64}',target['path']) or
                  target['kind']=='file' and re.fullmatch(r'[a-f0-9]{64}\.(?:png|json)',target['path'])) and keys(expected,('sourceRequestId',))
                 and type(expected['sourceRequestId']) is str and re.fullmatch(r'request\.official\.[a-f0-9]{64}',expected['sourceRequestId']))
        elif root==CHARACTER_PLAN_ROOT:
            need(target['kind']=='directory' and re.fullmatch(MAP_ID+'/plans/'+MAP_ID,target['path']) and
                 keys(expected,('revision','officialRequestId')) and type(expected['revision']) is int and
                 1<=expected['revision']<2**53 and type(expected['officialRequestId']) is str and
                 re.fullmatch(MAP_ID,expected['officialRequestId']))
            owner,_,plan=target['path'].split('/')
            need(owner!=plan)
            active=db.execute("""SELECT 1 FROM workflow_runs r LEFT JOIN workflow_tasks t USING(official_request_id)
              WHERE r.project_id='binari' AND r.reason IS NULL AND r.state IN ('awaiting_rs','planned')
              AND (t.status IS NULL OR t.status IN ('pending','running','saving') OR t.status='failed' AND t.retry_count<t.retry_limit)
              AND (
                r.request_type='character.design' AND (r.official_request_id=? OR json_extract(r.payload,'$.source.id')=?)
                OR r.request_type IN ('story.update','story.revise','story.derive','story.generate') AND (
                  EXISTS(SELECT 1 FROM json_each(r.payload,'$.references') WHERE type='object' AND json_extract(value,'$.kind')='character-plan' AND json_extract(value,'$.id')=?)
                  OR EXISTS(SELECT 1 FROM json_each(r.payload,'$.characterReferences') WHERE type='object' AND json_extract(value,'$.kind')='character-plan' AND json_extract(value,'$.id')=?)
                )
              ) LIMIT 1""",(plan,)*4).fetchone()
            if active is not None:raise PinnedDeleteRejected('character plan in active use')
        elif root==STORY_ROOT and re.fullmatch(MAP_ID+'/directions/'+MAP_ID,target['path']):
            owner,_,direction=target['path'].split('/')
            need(owner!=direction and target['kind']=='directory' and keys(expected,('officialRequestId','sha256'))
                 and expected['officialRequestId']==direction and type(expected['sha256']) is str
                 and re.fullmatch('[a-f0-9]{64}',expected['sha256']))
            active=db.execute("""SELECT 1 FROM workflow_runs r JOIN workflow_tasks t USING(official_request_id)
              WHERE r.project_id='binari' AND r.state IN ('awaiting_rs','planned') AND r.reason IS NULL
              AND ((r.official_request_id=? AND r.request_type='cinematic.source.generate') OR
                   (r.request_type IN ('cinematic.generate','cinematic.sequence.generate','cinematic.source.crop')
                    AND json_extract(r.payload,'$.sourceSha256')=?) OR
                   (r.request_type='cinematic.source.generate' AND EXISTS(
                     SELECT 1 FROM json_each(r.payload,'$.references.images') AS image
                     WHERE json_extract(image.value,'$.kind')='story-direction'
                       AND json_extract(image.value,'$.officialRequestId')=?
                       AND json_extract(image.value,'$.storyOwnerId')=?)))
              AND (t.status IN ('pending','running','saving') OR t.status='failed' AND t.retry_count<t.retry_limit)
              LIMIT 1""",(direction,expected['sha256'],direction,owner)).fetchone()
            if active is not None:raise PinnedDeleteRejected('story direction in active use')
        elif root in (MAP_ROOT,ASSEMBLY_ROOT,ACTOR_ROOT,STORY_ROOT,PROP_DOCUMENT_ROOT,LAYER_ROOT,PROP_ASSEMBLY_ROOT):
            need(target['kind']=='directory' and re.fullmatch({LAYER_ROOT:LAYER_ID,PROP_ASSEMBLY_ROOT:PROP_ASSEMBLY_ID}.get(root,MAP_ID),target['path']) and
                 (keys(expected,('revision','officialRequestId')) or root==LAYER_ROOT and keys(expected,('revision','officialRequestId','family'))) and type(expected['revision']) is int and
                 1<=expected['revision']<2**53 and type(expected['officialRequestId']) is str and
                 re.fullmatch(MAP_ID,expected['officialRequestId']))
            if root==PROP_DOCUMENT_ROOT:
                doc_id=target['path']
                active=db.execute("""SELECT 1 FROM workflow_runs r LEFT JOIN workflow_tasks t USING(official_request_id)
                  WHERE r.project_id='binari' AND r.reason IS NULL AND r.state IN ('awaiting_rs','planned')
                  AND (t.status IS NULL OR t.status IN ('pending','running','saving') OR t.status='failed' AND t.retry_count<t.retry_limit)
                  AND ((r.request_type='prop.document' AND (r.official_request_id=? OR json_extract(r.payload,'$.source.id')=?))
                    OR (r.request_type='story.update' AND EXISTS(SELECT 1 FROM json_each(r.payload,'$.propDocumentReferences')
                         WHERE type='text' AND value=?))) LIMIT 1""",(doc_id,doc_id,doc_id)).fetchone()
                if active is not None:raise PinnedDeleteRejected('prop document in active use')
            if root==STORY_ROOT:
                sid=target['path']
                active=db.execute("""SELECT 1 FROM workflow_runs r JOIN workflow_tasks t USING(official_request_id)
                  WHERE r.project_id='binari' AND r.reason IS NULL AND r.state IN ('awaiting_rs','planned')
                  AND (t.status IN ('pending','running','saving') OR t.status='failed' AND t.retry_count<t.retry_limit)
                  AND r.request_type IN ('story.update','story.revise','story.derive','story.generate','cinematic.source.generate','file.update')
                  AND (json_extract(r.payload,'$.storyId')=? OR json_extract(r.payload,'$.design.story.id')=?
                   OR json_extract(r.payload,'$.design.chapter.id')=? OR json_extract(r.payload,'$.references.story.storyId')=?
                   OR json_extract(r.payload,'$.content.storyFlow.storyId')=?
                   OR EXISTS(SELECT 1 FROM json_each(r.payload,'$.references') WHERE type='object' AND json_extract(value,'$.id')=?)) LIMIT 1""",
                  (sid,)*6).fetchone()
                need(active is None)
            if root==PROP_ASSEMBLY_ROOT:
                active=db.execute("""SELECT 1 FROM workflow_runs r LEFT JOIN workflow_tasks t USING(official_request_id)
                  WHERE r.project_id='binari' AND r.reason IS NULL AND r.state IN ('awaiting_rs','planned')
                  AND r.request_type IN ('prop.assembly.generate','prop.assembly.revise')
                  AND (r.official_request_id=? OR json_extract(r.payload,'$.targetId')=?)
                  LIMIT 1""",(expected['officialRequestId'],target['path'])).fetchone()
                need(active is None)
            if root==LAYER_ROOT:
                family=expected.get('family',[])
                need(type(family) is list and len(family)<=256 and all(
                    keys(pin,('id','revision','officialRequestId')) and type(pin['id']) is str and
                    re.fullmatch(LAYER_ID,pin['id']) and pin['id']!=target['path'] and
                    type(pin['revision']) is int and 1<=pin['revision']<2**53 and
                    type(pin['officialRequestId']) is str and re.fullmatch(MAP_ID,pin['officialRequestId'])
                    for pin in family))
                ids=[pin['id'] for pin in family]
                need(ids==sorted(set(ids)))
                targets=canonical([target['path'],*ids]).decode()
                need(db.execute("""SELECT 1 FROM workflow_runs WHERE project_id='binari' AND reason IS NULL
                  AND state IN ('awaiting_rs','planned') AND request_type IN ('prop.assembly.generate','prop.assembly.revise')
                  AND json_extract(payload,'$.reference.itemId') IN (SELECT value FROM json_each(?)) LIMIT 1""",(targets,)).fetchone() is None)
                active=db.execute("""SELECT 1 FROM workflow_runs r LEFT JOIN workflow_tasks t USING(official_request_id)
                  WHERE r.project_id='binari' AND r.reason IS NULL AND r.state IN ('awaiting_rs','planned')
                  AND r.request_type IN ('background.layer.workflow','background.layer.update')
                  AND (json_extract(r.payload,'$.targetId') IN (SELECT value FROM json_each(?)) OR
                       json_extract(r.payload,'$.reference.bundleId') IN (SELECT value FROM json_each(?)))
                  AND (t.status IS NULL OR t.status IN ('pending','running','saving') OR
                       t.status='failed' AND t.retry_count<t.retry_limit) LIMIT 1""",(targets,targets)).fetchone()
                need(active is None)
        elif root==MOTION_ROOT:
            preset=target['path']
            need(target['kind']=='directory' and re.fullmatch(MOTION_ID,preset)
                 and preset.lower() not in ('meta','presets','assets') and keys(expected,('presetSha256',))
                 and type(expected['presetSha256']) is str and re.fullmatch('[a-f0-9]{64}',expected['presetSha256'])
                 and not active_motion_dependency(db,preset))
        elif root==NPC_ANIMATION_ITEM_ROOT:
            need(target['kind']=='directory' and re.fullmatch(NPC_ID+r'/(?:animation|request\.official)\.[a-f0-9]{64}',target['path']) and
                 keys(expected,('officialRequestId','sha256')) and type(expected['officialRequestId']) is str and
                 re.fullmatch(MAP_ID,expected['officialRequestId']) and type(expected['sha256']) is str and
                 re.fullmatch('[a-f0-9]{64}',expected['sha256']))
            owner=target['path'].split('/')[0]
            # Only still-active work for this exact result request, never other NPC animations.
            _,item=target['path'].split('/')
            need(not item.startswith('request.official.') or item==expected['officialRequestId'])
            active=db.execute("""SELECT 1 FROM workflow_runs r JOIN workflow_tasks t USING(official_request_id)
              WHERE r.project_id='binari' AND json_extract(r.payload,'$.npcId')=? AND r.reason IS NULL
               AND r.state IN ('planned','awaiting_rs') AND
               (t.status IN ('pending','running','saving') OR t.status='failed' AND t.retry_count<t.retry_limit)
               AND ((r.official_request_id=? AND r.request_type IN ('npc.animation.i2v','npc.animation.generate-named','npc.animation.upscale','npc.animation.downscale'))
               OR (r.request_type IN ('npc.animation.upscale','npc.animation.downscale') AND
                   json_extract(r.payload,'$.animationId')=? AND json_extract(r.payload,'$.expected.officialRequestId')=?))
               LIMIT 1""",(owner,expected['officialRequestId'],item,expected['officialRequestId'])).fetchone()
            need(active is None)
        elif root==NPC_DESIGN_VARIANT_ROOT:
            need(target['kind']=='directory' and re.fullmatch(NPC_DESIGN_VARIANT_PATH,target['path']) and
                 keys(expected,('sha256',)) and type(expected['sha256']) is str and re.fullmatch('[a-f0-9]{64}',expected['sha256']))
            owner,variant=target['path'].split('/')
            active=db.execute("""SELECT 1 FROM workflow_runs r LEFT JOIN workflow_tasks t USING(official_request_id)
              WHERE r.project_id='binari' AND r.reason IS NULL AND r.state IN ('pending','awaiting_rs','planned')
               AND (t.status IS NULL OR t.status IN ('pending','running','saving') OR t.status='failed' AND t.retry_count<t.retry_limit)
               AND r.request_type='npc.design.generate' AND json_extract(r.payload,'$.npcId')=?
               AND json_extract(r.payload,'$.source.id')=? AND json_extract(r.payload,'$.source.sha256')=? LIMIT 1""",
               (owner,variant,expected['sha256'])).fetchone()
            if active is not None:raise PinnedDeleteRejected('NPC design variant is in active use')
        elif root==NPC_PORTRAIT_GROUP_ROOT:
            need(target['kind']=='directory' and re.fullmatch(PORTRAIT_GROUP_PATH,target['path']) and
                 keys(expected,('sourceSha256',)) and type(expected['sourceSha256']) is str and
                 re.fullmatch('[a-f0-9]{64}',expected['sourceSha256']))
            need(not active_portrait_group_dependency(db,*target['path'].split('/')))
        elif root==CINEMATIC_ROOT:
            need(cinematic_binding(target,expected))
            if 'sequenceId' in expected:
                need(not active_sequence_delete_dependency(db,expected['sequenceId']))
            else:
                sequence_ids=[target['path'].split('/')[1]] if target['kind']=='directory' else []
                whole_scene=target['path']=='scenes/'+expected['sourceSha256']
                need(not active_cinematic(db,expected['sourceSha256'],sequence_ids,whole_scene=whole_scene))
        else:
            need(target['kind']=='directory' and root==NPC_ROOT and re.fullmatch(NPC_ID,target['path']) and keys(expected,('creationTaskId',))
                 and type(expected['creationTaskId']) is str and re.fullmatch(TASK_ID,expected['creationTaskId']))
        rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(oid,)).fetchall()
        need(len(rows)==1)
        task=rows[0]
        need(task['task_id']=='workflow.task.'+digest([oid,KEY]) and task['task_key']==KEY and
             task['task_type']==TYPE and task['worker_type']=='file' and task['depends_on_task_id'] is None and
             task['task_input'].encode()==canonical({'target':target,'expected':expected}))
        return run,task,(target,expected)

    @contextmanager
    def authorize(claim):
        try:
            with exact_claim(planner,claim,graph) as (_,(target,expected)):
                yield {'operationId':claim['taskId'],'target':target,'expected':expected}
        except (Denied,PlannerDenied) as exc:raise ClaimDenied() from exc

    return authorize

def storage_provider(planner,writer_factory,readiness,root=PROP_ROOT):
    return AuthorizedStorage(authorize_for(planner,root),lambda command:filex_execute(writer_factory,command),readiness)
