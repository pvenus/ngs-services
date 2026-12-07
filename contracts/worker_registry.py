"""Shared Laya/PDS schema and installed-adapter admission contract.
Knowledge can compose registered capabilities, but cannot invent executable code.
"""
ADAPTERS={'npc-field-edit','motion-preset-registration','npc-animation-frames','npc-pose-expansion','npc-animation-batch','npc-animation-experiment','npc-animation','npc-category-modify','npc-category-delete','npc-category-add','npc-lifecycle','npc-category','npc-portrait','npc-category-compare','npc-portrait-compare','npc-lifecycle-delete','npc-lifecycle-restore-backup','knowledge-mutation','concept-modify'}
# These stage adapters execute only via the durable background Planner queue.
# They are not NPC adapters and must not be routed to the legacy NPC runtime.
BACKGROUND_QUEUE_ADAPTERS={'background.cinematic-source':('image',1),'background.pixel-image':('image',1),
                           'background.pixel-correct':('postprocess',0)}
BACKGROUND_V2_ADAPTERS={'background.original':('image',1,[]),'background.spiritual':('image',1,['background.original']),
                        'background.pixel-image-v2':('image',1,['background.original']),
                        'background.pixel-correct-v2':('postprocess',0,['background.pixel-image-v2'])}


def validate_registry(registry):
 if not isinstance(registry,dict) or registry.get('schemaVersion')!='ngs.worker-registry.v1' or not registry.get('version'):raise ValueError('LAYA_REGISTRY_INVALID')
 threshold=registry.get('selectionPolicy',{}).get('minimumScore')
 if isinstance(threshold,bool) or not isinstance(threshold,(int,float)) or not 0<=threshold<=1:raise ValueError('LAYA_SCORE_THRESHOLD_INVALID')
 actions=registry.get('actions',[]);by={a['id']:a for a in actions}
 if not actions or len(by)!=len(actions):raise ValueError('LAYA_REGISTRY_IDS_INVALID')
 for a in actions:
  if not a.get('workerId') or not a.get('description') or not a.get('inputs') or not a.get('outputs'):raise ValueError('LAYA_REGISTRY_METADATA_INVALID')
  if registry.get('selectionPolicy',{}).get('executionContract')=='worker-count.v1':
   policy=a.get('outputPolicy',{});count=policy.get('count')
   if isinstance(count,bool) or not isinstance(count,int) or count<0 or count!=a.get('candidateCount') or not policy.get('selection') or not policy.get('apply'):raise ValueError('LAYA_OUTPUT_POLICY_INVALID')
  for field in ('dependsOn','requires','provides'):
   if not isinstance(a.get(field),list) or any(not isinstance(x,str) for x in a[field]):raise ValueError('LAYA_REGISTRY_METADATA_INVALID')
  if 'pixelPipeline' in a:
   pipeline=a['pixelPipeline']
   expected=[{'id':'portrait','dependsOn':[]},{'id':'pixel-source','dependsOn':['portrait'],'reference':'portrait','kind':'image-generation','style':'slightly-sd-pixel-portrait'},{'id':'pixel-postprocess','dependsOn':['pixel-source'],'input':'pixel-source','kind':'pixel-postprocess'}]
   if a.get('workerId')!='npc-portrait' or pipeline!=expected:raise ValueError('LAYA_PIXEL_PIPELINE_CONTRACT')
  if 'posePreset' in a:
   if a.get('workerId')!='npc-portrait' or a['posePreset'] not in ('representative','combat','idle'):raise ValueError('LAYA_PORTRAIT_POSE_INVALID')
   reference=a.get('referenceStage')
   if a['posePreset']!='representative' and (reference not in a['dependsOn'] or by.get(reference,{}).get('posePreset')!='representative'):raise ValueError('LAYA_PORTRAIT_REFERENCE_REQUIRED')
   # Idle uses representative identity; combat is an optional workflow stage.
  if 'poseDependencies' in a or 'referencePose' in a:
   deps=a.get('poseDependencies');refs=a.get('referencePose')
   if not isinstance(deps,dict) or set(deps)!={'representative','combat','idle'} or deps['representative']!=[] or deps['combat']!=['representative'] or set(deps['idle']) not in ({'representative'},{'representative','combat'}) or refs!={'combat':'representative','idle':'representative'}:raise ValueError('LAYA_PORTRAIT_POSE_POLICY_INVALID')
  if not set(a['dependsOn'])<=by.keys():raise ValueError('LAYA_REGISTRY_DEPENDENCY_UNKNOWN')
 pending=set(by);seen=set();available=set()
 while pending:
  ready=[i for i in pending if set(by[i]['dependsOn'])<=seen and set(by[i]['requires'])<=available]
  if not ready:raise ValueError('LAYA_REGISTRY_DATA_CONNECTION_INVALID')
  for i in ready:available.update(by[i]['provides']);seen.add(i);pending.remove(i)
 for spec in registry.get('requestTypes',{}).values():
  ids=spec.get('stageIds')
  if not isinstance(ids,list) or not ids or len(ids)!=len(set(ids)) or not set(ids)<=by.keys():raise ValueError('LAYA_REQUEST_TYPE_INVALID')
  by_schema=spec.get('stageSchemas',{})
  if not isinstance(by_schema,dict) or any(not isinstance(schema,str) or not isinstance(selected,list) or not selected or
       len(selected)!=len(set(selected)) or not set(selected)<=by.keys() or
       any(not set(by[i]['dependsOn'])<=set(selected) for i in selected) for schema,selected in by_schema.items()):
   raise ValueError('LAYA_SCHEMA_STAGE_INVALID')
  for variant in spec.get('stageVariants',[]):
   if not isinstance(variant,dict) or set(variant)!={'when','stageIds'} or not isinstance(variant['when'],dict) or not variant['when'] or any(not isinstance(k,str) or type(v)is not bool for k,v in variant['when'].items()):raise ValueError('WORKFLOW_STAGE_VARIANT_INVALID')
   chosen=variant['stageIds']
   if not isinstance(chosen,list) or len(chosen)<2 or len(chosen)!=len(set(chosen)) or not set(chosen)<=set(ids) or any(not set(by[i]['dependsOn'])<=set(chosen) for i in chosen):raise ValueError('WORKFLOW_STAGE_VARIANT_DEPENDENCY_INVALID')
  eligible=spec.get('eligibleStageIds',ids)
  if not isinstance(eligible,list) or not set(eligible)<=by.keys():raise ValueError('LAYA_REQUEST_TYPE_ELIGIBLE_INVALID')
  if len(ids)>1:
   # Dependency closure is mandatory for aggregate creation. Singles use existing data.
   if any(not set(by[i]['dependsOn'])<=set(ids) for i in ids):raise ValueError('LAYA_REQUEST_TYPE_DEPENDENCY_MISSING')
 return registry


def validate_active_registry(registry, *, require_knowledge_management=True):
 validate_registry(registry)
 for action in registry['actions']:
  worker=action['workerId'];policy=action.get('outputPolicy',{})
  if worker=='postprocess' and action['id']=='cinematic.source.crop':
   if (action.get('modelCalls')!=0 or action.get('dependsOn')!=[] or
       registry['requestTypes'].get(action['id'],{}).get('stageIds')!=[action['id']] or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('const')!='ngs.cinematic-source-crop.v1' or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_CINEMATIC_CROP_ADAPTER_CONTRACT')
  elif action['id'] in ('npc.animation.scale-up','npc.animation.scale-down'):
   up=action['id']=='npc.animation.scale-up'
   req='npc.animation.upscale' if up else 'npc.animation.downscale'
   if (worker!=('animation' if up else 'postprocess') or action.get('modelCalls')!=(8 if up else 0) or
       action.get('dependsOn')!=[] or registry['requestTypes'].get(req,{}).get('stageIds')!=[action['id']] or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('const')!='ngs.npc-animation-scale.v1' or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_NPC_ANIMATION_SCALE_ADAPTER_CONTRACT')
  elif worker=='postprocess' and action['id']=='audio.effect.trim':
   if (action.get('modelCalls')!=0 or action['dependsOn']!=['audio.effect.generate'] or
       action['requires']!=['audio.effect.raw'] or action['provides']!=['audio.effect'] or
       action.get('selectable') is not False or policy.get('kind')!='single-result' or policy.get('count')!=1 or
       policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_AUDIO_EFFECT_TRIM_ADAPTER_CONTRACT')
  elif action['id'] in ('npc.portrait.six-way','npc.portrait.six-way.quarter','npc.portrait.six-way.pixel-source','npc.portrait.six-way.pixel','npc.portrait.six-way.sprite-quarter','npc.portrait.six-way.sprite-pixel'):
   root='npc.portrait.six-way';stages=[root,root+'.quarter',root+'.pixel-source',root+'.pixel',root+'.sprite-quarter',root+'.sprite-pixel']
   schema='ngs.npc-portrait-six-way.v1';i=stages.index(action['id'])
   if (worker!=('image' if i in (0,2) else 'postprocess') or action.get('modelCalls')!=[6,0,7,0,0,0][i] or
       action['dependsOn']!=(stages[max(0,i-1):i] if i<4 else [root]) or
       registry['requestTypes'].get('npc.portrait.eight-way',{}).get('plannerStages',{}).get(schema)!=stages or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('const')!=schema or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_SIX_WAY_STAGE_ADAPTER_CONTRACT')
  elif action['id'].startswith('npc.portrait.eight-way.'):
   root='npc.portrait.eight-way';v2='ngs.npc-portrait-eight-way.v2'
   stages=[root,root+'.quarter',root+'.pixel-source',root+'.pixel']
   if action['id'] not in stages[1:]:raise ValueError('LAYA_EIGHT_WAY_STAGE_UNREGISTERED')
   i=stages.index(action['id']);lane,count=[('postprocess',0),('image',9),('postprocess',0)][i-1]
   if (worker!=lane or action.get('modelCalls')!=count or action['dependsOn']!=[stages[i-1]] or
       registry['requestTypes'].get(root,{}).get('plannerStages',{}).get(v2)!=stages or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('const')!=v2 or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_EIGHT_WAY_STAGE_ADAPTER_CONTRACT')
  elif action['id'].startswith('npc.portrait.regenerate-direction.'):
   root='npc.portrait.regenerate-direction';schema='ngs.npc-portrait-regenerate-direction.v1'
   stages=[root+'.'+x for x in ('original','quarter','pixel-source','pixel')]
   if action['id'] not in stages:raise ValueError('LAYA_PORTRAIT_DIRECTION_STAGE_UNREGISTERED')
   i=stages.index(action['id'])
   if (worker!=('image' if i in (0,2) else 'postprocess') or action.get('modelCalls')!=(1 if i in (0,2) else 0) or
       action.get('dependsOn')!=(stages[i-1:i] if i else []) or registry['requestTypes'].get(root,{}).get('stageIds')!=stages or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('const')!=schema or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_PORTRAIT_DIRECTION_ADAPTER_CONTRACT')
  elif action['id']=='npc.portrait.eight-way':
   mode=action['id']
   if (worker!='image' or action.get('modelCalls')!=8 or action['dependsOn']!=[] or
       registry['requestTypes'].get(mode,{}).get('stageIds')!=[mode] or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('enum')!=['ngs.npc-portrait-eight-way.v1','ngs.npc-portrait-eight-way.v2'] or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_EIGHT_WAY_PORTRAIT_ADAPTER_CONTRACT')
  elif action['id'] in ('npc.animation.expansion-render','npc.animation.expansion-postprocess'):
   stages=['npc.animation.expansion-render','npc.animation.expansion-postprocess'];first=action['id']==stages[0]
   if (worker!=('animation' if first else 'postprocess') or action.get('modelCalls')!=(8 if first else 0) or
       action['dependsOn']!=([] if first else stages[:1]) or
       registry['requestTypes'].get('npc.animation.regenerate',{}).get('stageIds')!=stages or
       action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','const':'ngs.npc-animation.regenerate.v3'} or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_NPC_EXPANSION_ANIMATION_ADAPTER_CONTRACT')
  elif action['id'] in ('npc.animation.named-original','npc.animation.named-dual-original','npc.animation.named-diagonal-original','npc.animation.named-final'):
   dual=action['id']!='npc.animation.named-original'
   schema=({'npc.animation.named-dual-original':'ngs.npc-animation.generate.v2','npc.animation.named-diagonal-original':'ngs.npc-animation.generate.v3','npc.animation.named-final':'ngs.npc-animation.generate.v4'}.get(action['id'],'ngs.npc-animation.generate.v1'))
   if action['id']=='npc.animation.named-final' and action.get('executionStages')!=[
      {'id':'wan','operation':'npc.animation-native-png','workerId':'animation','dependsOn':[]},
      {'id':'upscale','operation':'npc.animation-render-upscale','workerId':'upscale','dependsOn':['wan']},
      {'id':'finish','operation':'npc.animation-render-finish','workerId':'postprocess','dependsOn':['upscale']}]:
    raise ValueError('LAYA_NPC_NAMED_FINAL_STAGE_CONTRACT')
   if (worker!='animation' or action.get('modelCalls')!=(64 if action['id']=='npc.animation.named-final' else 16 if dual else 8) or action['dependsOn']!=[] or
       registry['requestTypes'].get('npc.animation.generate-named',{}).get('stageSchemas',{}).get(schema)!=[action['id']] or
       action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','const':schema} or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_NPC_NAMED_ORIGINAL_ADAPTER_CONTRACT')
  elif action['id'].startswith('npc.basic.'):
   stages=['npc.basic.preset',
                'npc.basic.overview',
                'npc.basic.art',
                'npc.basic.plan-representative',
                'npc.basic.portrait-representative']
   if action['id'] not in stages:raise ValueError('LAYA_NPC_BASIC_ADAPTER_CONTRACT')
   index=stages.index(action['id'])
   if (worker!=('image' if index==4 else 'document') or action.get('modelCalls')!=(0 if index==0 else 1) or
       action['dependsOn']!=(stages[index-1:index] if index else []) or
       registry['requestTypes'].get('npc.workflow',{}).get('stageIds')!=stages or
       action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','const':'ngs.npc-one-stop.basic.v2'} or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_NPC_BASIC_ADAPTER_CONTRACT')
  elif action['id'].startswith('npc.portrait.production.'):
   profiles={'original':('image',8,'npc.portrait.add'),'quarter':('postprocess',0,'npc.portrait.production.original'),
       'pixel-source':('image',9,'npc.portrait.production.quarter'),'pixel':('postprocess',0,'npc.portrait.production.pixel-source')}
   part=action['id'].removeprefix('npc.portrait.production.')
   if part not in profiles:raise ValueError('LAYA_PORTRAIT_PRODUCTION_UNREGISTERED')
   lane,count,parent=profiles[part]
   if (worker!=lane or action.get('modelCalls')!=count or action['dependsOn']!=[parent] or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_PORTRAIT_PRODUCTION_ADAPTER_CONTRACT')
  elif action['id']=='npc.portrait.direct-center':
   if (worker!='image' or action.get('modelCalls')!=1 or action['dependsOn']!=[] or
       any(registry['requestTypes'].get('npc.portrait.add',{}).get('stageSchemas',{}).get(s)!=[action['id']]
           for s in ('ngs.npc-portrait-add.v3','ngs.npc-portrait-add.v4')) or
       action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','enum':['ngs.npc-portrait-add.v3','ngs.npc-portrait-add.v4']} or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_DIRECT_PORTRAIT_ADAPTER_CONTRACT')
  elif action['id'] in ('npc.portrait.plan','npc.portrait.add'):
   stages=['npc.portrait.plan','npc.portrait.add'];is_doc=action['id']==stages[0]
   if (worker!=('document' if is_doc else 'image') or action.get('modelCalls')!=1 or action['dependsOn']!=([] if is_doc else stages[:1]) or
       registry['requestTypes'].get(stages[1],{}).get('stageIds')!=stages or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('enum')!=['ngs.npc-portrait-add.v1','ngs.npc-portrait-add.v2'] or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_NAMED_PORTRAIT_ADAPTER_CONTRACT')
  elif action['id'] in ('background.vision-original','background.vision-spiritual'):
   vision=['background.vision-original','background.vision-spiritual']
   if (worker!='image' or action.get('modelCalls')!=1 or action['dependsOn']!=(vision[:1] if action['id']==vision[1] else []) or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('const')!='ngs.background-vision-workflow.v1' or
       registry['requestTypes'].get('background.vision.workflow',{}).get('stageIds')!=vision or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_BACKGROUND_VISION_ADAPTER_CONTRACT')
  elif action['id'] in BACKGROUND_V2_ADAPTERS:
   family='background.pixel.workflow';schema='ngs.background-pixel-workflow.v2'
   if (BACKGROUND_V2_ADAPTERS[action['id']]!=(worker,action.get('modelCalls'),action['dependsOn']) or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('const')!=schema or
       registry['requestTypes'].get(family,{}).get('stageSchemas',{}).get(schema)!=list(BACKGROUND_V2_ADAPTERS) or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):raise ValueError('LAYA_BACKGROUND_V2_ADAPTER_CONTRACT')
  elif action['id'] in ('npc.animation.spritesheet.render','npc.animation.spritesheet.pixel','npc.animation.spritesheet.split'):
   render,pixel,finish=('npc.animation.spritesheet.'+stage for stage in ('render','pixel','split'))
   expected={render:('image',16,[]),pixel:('postprocess',0,[render]),finish:('postprocess',0,[render,pixel])}[action['id']]
   if ((worker,action.get('modelCalls'),action.get('dependsOn'))!=expected or
       action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','const':'ngs.npc-animation-spritesheet.v1'} or
       registry['requestTypes'].get('npc.animation.spritesheet',{}).get('stageIds')!=[render,pixel,finish] or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_NPC_SPRITESHEET_ADAPTER_CONTRACT')
  elif action['id'].startswith('npc.animation.spritesheet.frames.'):
   stages=['npc.animation.spritesheet.frames.'+x for x in ('position','reorder','delete-renumber')]
   if action['id'] not in stages:raise ValueError('LAYA_NPC_SPRITESHEET_BATCH_ACTION_UNREGISTERED')
   i=stages.index(action['id'])
   if (worker!='postprocess' or action.get('modelCalls')!=0 or action['dependsOn']!=stages[max(0,i-1):i] or
       registry['requestTypes'].get('file.update',{}).get('spriteSheetBatchStages')!=stages or
       action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','const':'ngs.file-update.v1'} or
       policy.get('kind')!='single-result' or policy.get('count')!=1 or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_NPC_SPRITESHEET_BATCH_ADAPTER_CONTRACT')
  elif action['id']=='npc.animation.spritesheet.frame.redraw.render':
   route=registry['requestTypes'].get('npc.animation.spritesheet.frame.redraw',{})
   if (worker!='image' or action.get('modelCalls')!=1 or action['dependsOn']!=[] or
       route.get('stageIds')!=[action['id']] or route.get('requestContract')!={'kind':'npc-spritesheet-frame-redraw'} or
       action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','const':'ngs.npc-spritesheet-frame-redraw.v1'} or
       policy.get('kind')!='single-result' or policy.get('count')!=1 or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_NPC_SPRITESHEET_FRAME_REDRAW_ADAPTER_CONTRACT')
  elif action['id']=='npc.animation.spritesheet.edit':
   if (worker!='postprocess' or action.get('modelCalls')!=0 or action['dependsOn']!=[] or
       registry['requestTypes'].get('file.update',{}).get('spriteSheetAction')!=action['id'] or
       action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','const':'ngs.file-update.v1'} or
       policy.get('kind')!='single-result' or policy.get('count')!=1 or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_NPC_SPRITESHEET_EDIT_ADAPTER_CONTRACT')
  elif action['id']=='cinematic.source.generate':
   if (worker!='image' or action.get('modelCalls')!=1 or action['dependsOn']!=[] or
       registry['requestTypes'].get(action['id'],{}).get('stageIds')!=[action['id']] or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('const')!='ngs.cinematic-source-generate.v1' or
       policy.get('kind')!='single-result' or policy.get('count')!=1 or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_CINEMATIC_SOURCE_ADAPTER_CONTRACT')
  elif action['id'] in ('prop.assembly.original','prop.assembly.sprite-sheet'):
   stages=['prop.assembly.original','prop.assembly.sprite-sheet']
   original='prop.assembly.original-png'
   i=stages.index(action['id'])
   schemas={'prop.assembly.generate':'ngs.prop-assembly-generate.v1','prop.assembly.revise':'ngs.prop-assembly-revise.v1'}
   routes=registry['requestTypes']
   if (worker!='image' or action.get('modelCalls')!=1 or action['dependsOn']!=stages[:i] or
       action['requires']!=([original] if i else []) or action['provides']!=['prop.assembly.sheet-png' if i else original] or
       action.get('requiredUserFields')!=['name','propKind','requirements','reference'] or
       action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','enum':list(schemas.values())} or
       any(routes.get(t,{}).get('stageIds')!=stages or routes[t].get('eligibleStageIds')!=stages or
           routes[t].get('stageSchemas')!={schema:stages} for t,schema in schemas.items()) or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_ASSEMBLY_PROP_ADAPTER_CONTRACT')
  elif worker in ('image','postprocess'):
   expected=BACKGROUND_QUEUE_ADAPTERS.get(action['id'])
   if (expected!=(worker,action.get('modelCalls')) or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('const')!='ngs.background-pixel-workflow.v1' or
       registry['requestTypes'].get('background.pixel.workflow',{}).get('stageIds')!=list(BACKGROUND_QUEUE_ADAPTERS) or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_BACKGROUND_QUEUE_ADAPTER_CONTRACT')
  elif worker=='audio':
   mode=action['id']
   if mode in ('audio.tts.voice.generate','audio.tts.dialogue.generate'):
    variant='voice' if mode=='audio.tts.voice.generate' else 'dialogue'
    if (action.get('modelCalls')!=2 or action['dependsOn']!=[] or
        registry['requestTypes'].get(mode,{}).get('stageIds')!=[mode] or
        action['provides']!=['audio.tts.'+variant] or
        action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','const':'ngs.audio-tts-'+variant+'.v1'} or
        policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
        policy.get('apply')!='authorized-mutation'):
     raise ValueError('LAYA_AUDIO_TTS_ADAPTER_CONTRACT')
    continue
   if (mode!='audio.effect.generate' or action.get('modelCalls')!=1 or action['dependsOn']!=[] or
       registry['requestTypes'].get(mode,{}).get('stageIds')!=[mode,'audio.effect.trim'] or
       action['provides']!=['audio.effect.raw'] or
       action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','const':'ngs.audio-effect-generate.v1'} or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_AUDIO_EFFECT_ADAPTER_CONTRACT')
  elif worker=='document':
   mode=action['id']
   if (mode not in ('map.generate','map.update','assembly.generate','assembly.update','title.generate','actor.generate','actor.update','story.generate','story.update','story.revise') or action.get('modelCalls')!=(4 if mode=='map.generate' else 1 if mode in ('assembly.generate','actor.generate','story.generate','story.revise') else 0) or
       action.get('dependsOn')!=[] or registry['requestTypes'].get(mode,{}).get('stageIds')!=[mode] or
       action.get('requestRequirements',{}).get('schemaVersion')!=(
        {'type':'string','enum':['ngs.map-generate.v1','ngs.map-generate.v2','ngs.map-generate.v3']} if mode=='map.generate' else
        {'type':'string','enum':['ngs.assembly-generate.v1','ngs.assembly-generate.v2', 'ngs.assembly-generate.v3', 'ngs.assembly-generate.v4']} if mode=='assembly.generate' else
        {'type':'string','const':'ngs.'+mode.replace('.','-')+'.v1'}) or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_MAP_DOCUMENT_ADAPTER_CONTRACT')
  elif worker=='file':
   mode=action['id']
   if (mode!='file.update' or action.get('modelCalls')!=0 or action.get('dependsOn')!=[] or
       registry['requestTypes'].get(mode,{}).get('stageIds')!=[mode] or
       action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','const':'ngs.file-update.v1'} or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_FILE_METADATA_ADAPTER_CONTRACT')

  elif worker=='animation' and action['id']=='npc.animation.i2v.render':
   if (action.get('modelCalls')!=1 or action.get('dependsOn')!=[] or
       action.get('requestRequirements',{}).get('schemaVersion')!={'type':'string','const':'ngs.npc-animation-i2v.v1'} or
       registry['requestTypes'].get('npc.animation.i2v',{}).get('stageIds')!=[action['id']] or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_NPC_I2V_ADAPTER_CONTRACT')
  elif worker=='animation' and action['id']=='cinematic.sequence.generate':
   ident=action['id']
   if (action.get('modelCalls')!=1 or action.get('dependsOn')!=[] or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('enum')!=['ngs.cinematic-sequence-generate.v2','ngs.cinematic-sequence-generate.v3','ngs.cinematic-sequence-generate.v4'] or
       registry['requestTypes'].get(ident,{}).get('stageIds')!=[ident] or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_NAMED_CINEMATIC_ADAPTER_CONTRACT')
  elif worker=='animation' and action['id'] in ('cinematic.sequence.upscale','background.animation.upscale'):
   ident=action['id']
   expected=[{'id':'upscale','operation':'media.frames.upscale','dependsOn':[]},
             {'id':'publish','operation':'media.sequence.publish','dependsOn':['upscale']}]
   if (action.get('modelCalls')!=1 or action.get('dependsOn')!=[] or action.get('executionStages')!=expected or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('const')!=('ngs.background-animation-upscale.v1' if action['id']=='background.animation.upscale' else 'ngs.cinematic-sequence-upscale.v1') or
       registry['requestTypes'].get(ident,{}).get('stageIds')!=[ident] or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_CINEMATIC_UPSCALE_ADAPTER_CONTRACT')
  elif worker=='animation':
   stage_ids=['background.animation-cinematic','background.animation-pixel']
   next_ids=['background.animation-spiritual','background.animation-pixel-v3']
   split_ids=['background.animation-split']
   split=action['id'] in split_ids
   modern=action['id'] in next_ids
   selected_ids=split_ids if split else next_ids if modern else stage_ids
   pixel=action['id'] in ('background.animation-pixel','background.animation-pixel-v3')
   schema='ngs.background-animation-workflow.'+('v4' if split else 'v3' if modern else 'v2')
   expected_pipeline=[
    {'id':'wan','operation':'media.animation.render','dependsOn':[]},
    {'id':'upscale','operation':'media.frames.upscale','dependsOn':['wan']},
    *([{'id':'pixel_correct','operation':'media.frames.pixel-correct','dependsOn':['upscale']}] if pixel else []),
    {'id':'publish','operation':'media.sequence.publish','dependsOn':['pixel_correct' if pixel else 'upscale']},
   ]
   if (action['id'] not in selected_ids or action.get('modelCalls')!=2 or action.get('dependsOn')!=[] or
       action.get('executionStages')!=expected_pipeline or
       action.get('requestRequirements',{}).get('schemaVersion',{}).get('const')!=schema or
       registry['requestTypes'].get('background.animation.workflow',{}).get('stageSchemas',{}).get(schema)!=selected_ids or
       policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or
       policy.get('apply')!='authorized-mutation'):
    raise ValueError('LAYA_BACKGROUND_ANIMATION_ADAPTER_CONTRACT')
  elif worker not in ADAPTERS:raise ValueError('LAYA_EXECUTION_ADAPTER_UNKNOWN')
  if worker.endswith('-compare'):
   if policy.get('count')!=3 or policy.get('kind')!='comparison' or policy.get('apply')!='after-selection':raise ValueError('LAYA_COMPARISON_ADAPTER_CONTRACT')
  elif policy.get('kind')=='comparison':raise ValueError('LAYA_COMPARISON_ADAPTER_REQUIRED')
  if worker=='motion-preset-registration' and (action['id']!='motion-preset.register' or action.get('modelCalls')!=0 or policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):raise ValueError('LAYA_MOTION_PRESET_REGISTRATION_CONTRACT')
  if worker=='npc-animation-frames' and (action['id']!='animation.extract-frames' or action.get('modelCalls')!=0 or policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):raise ValueError('LAYA_ANIMATION_FRAMES_ADAPTER_CONTRACT')
  if worker=='npc-pose-expansion' and (action['id']not in ('pose.expand-eight-directions','pose.regenerate-one') or action.get('modelCalls')!=(1 if action['id']=='pose.regenerate-one'else 8) or policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):raise ValueError('LAYA_POSE_EXPANSION_ADAPTER_CONTRACT')
  if worker=='npc-animation-batch' and (action['id']!='animation.generate-eight-directions' or action.get('modelCalls')!=0 or policy.get('count')!=1 or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):raise ValueError('LAYA_ANIMATION_BATCH_ADAPTER_CONTRACT')
  if worker=='npc-animation-experiment' and (action['id']!='animation.experiment' or action.get('modelCalls')!=1 or policy.get('count')!=1 or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):raise ValueError('LAYA_ANIMATION_EXPERIMENT_ADAPTER_CONTRACT')
  if worker=='npc-animation' and (action['id']not in ('animation.generate','animation.regenerate-one','animation.generate-rear','animation.regenerate-rear','animation.generate-from-pose','animation.regenerate-from-pose') or (action.get('modelCalls')!=(2 if action['id'].endswith('-rear')else 1)) or policy.get('count')!=1 or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):raise ValueError('LAYA_ANIMATION_ADAPTER_CONTRACT')
  if worker=='npc-field-edit' and (action['id']!='field-modify' or action.get('modelCalls')!=0 or policy.get('count')!=1 or policy.get('kind')!='single-result' or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):raise ValueError('WORKFLOW_FIELD_EDIT_ADAPTER_CONTRACT')
  if worker=='concept-modify' and (action['id']!='concept.modify' or policy.get('count')!=1 or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):raise ValueError('LAYA_CONCEPT_ADAPTER_CONTRACT')
  if worker=='knowledge-mutation' and (action['id'] not in ('knowledge.create','knowledge.update','knowledge.delete','knowledge.delete-category') or policy.get('count')!=0 or policy.get('selection')!='none' or policy.get('apply')!='authorized-mutation'):
   raise ValueError('LAYA_KNOWLEDGE_ADAPTER_CONTRACT')
  if worker in ('npc-category','npc-category-compare') and action.get('categoryRole') not in ('overview','art'):raise ValueError('LAYA_CATEGORY_ADAPTER_CONTRACT')
  if worker=='npc-category-add' and (action['id'] not in ('category-add','planning.representative','planning.combat','planning.idle') or action.get('categoryRole')!='new-category' or policy.get('count')!=1):raise ValueError('LAYA_CATEGORY_ADD_ADAPTER_CONTRACT')
  if worker=='npc-category-delete' and (action['id']!='category-delete' or action.get('modelCalls')!=0 or policy.get('count')!=0):raise ValueError('LAYA_CATEGORY_DELETE_ADAPTER_CONTRACT')
  if worker=='npc-category-modify' and (action['id']!='category-modify' or action.get('categoryRole')!='existing-category' or policy.get('count')!=1):raise ValueError('LAYA_CATEGORY_MODIFY_ADAPTER_CONTRACT')
 # Keep the management route available. Disable ordinary tasks through knowledge,
 # but removing the sole update path requires a separately implemented migration.
 by={a['id']:a for a in registry['actions']}
 for operation in (('create','update','delete') if require_knowledge_management else ()):
  ident='knowledge.'+operation
  if by.get(ident,{}).get('workerId')!='knowledge-mutation' or registry['requestTypes'].get(ident,{}).get('stageIds')!=[ident]:raise ValueError('LAYA_KNOWLEDGE_MANAGEMENT_ROUTE_REQUIRED')
 return registry
