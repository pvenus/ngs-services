"""Built-in PDS workflow registration, with compatibility for fixed old paths."""
from functools import lru_cache, partial
from .workflow_framework import Registry
from .workflow_legacy_paths import LEGACY_WORKFLOW_PATHS


@lru_cache(maxsize=1)
def workflows():
    from .workflow_native_media import PREFIX as native_media_prefix, SCHEMAS as native_media_kinds, serve as native_media
    from .workflow_npc_planning_update import PATH as npc_planning_update_path,serve as npc_planning_update
    from .workflow_npc_planning_add import PATH as npc_planning_add_path,serve as npc_planning_add
    from .single_target_delete import PATH as single_delete_path,NPC_STANDALONE_CAPABILITY,NPC_ANIMATION_ITEM_CAPABILITY,NPC_PORTRAIT_GROUP_CAPABILITY,NPC_DESIGN_VARIANT_CAPABILITY,BACKGROUND_CAPABILITY,LAYER_CAPABILITY,PROP_ASSEMBLY_CAPABILITY,MAP_CAPABILITY,ASSEMBLY_CAPABILITY,ACTOR_CAPABILITY,STORY_CAPABILITY,CHARACTER_PLAN_CAPABILITY,MOTION_CAPABILITY,EFFECT_CAPABILITY,TTS_CAPABILITY,UI_CAPABILITY,TITLE_CAPABILITY,CINEMATIC_CAPABILITY,CINEMATIC_INVENTORY,serve as single_delete
    from .workflow_motion_fbx import WORKFLOW_ROUTES as MOTION_FBX_ROUTES
    from .workflow_npc_spritesheet_redraw import ROUTES as npc_sprite_redraw_routes,serve as npc_sprite_redraw
    from .workflow_npc_spritesheet import ROUTES as npc_sprite_routes,serve as npc_sprite,UPSCALE_ROUTES as npc_sprite_upscale_routes,serve_upscale as npc_sprite_upscale
    from .workflow_npc_i2v import ROUTES as npc_i2v_routes,serve as npc_i2v
    from .workflow_cinematic import ROUTES as cinematic_routes,serve as workflow_cinematic
    from .workflow_cinematic_sequence import ROUTES as sequence_routes,serve as cinematic_sequence
    from .workflow_map import ROUTES as map_routes,serve as map_workflow
    from .workflow_file_update import ROUTES as update_routes,serve as file_update
    from .workflow_story import ROUTES as story_routes,serve as story_workflow
    from .workflow_actor import ROUTES as actor_routes,serve as actor_workflow
    from .workflow_title import ROUTES as title_routes,serve as title_workflow
    from .workflow_assembly import ROUTES as assembly_routes,serve as assembly_workflow
    from .workflow_cinematic_playback import ROUTES as playback_routes,serve as cinematic_playback
    from .workflow_cinematic_project import ROUTES as cinematic_project_routes,serve as cinematic_project
    from .workflow_npc_design import WORKFLOW_ROUTES as NPC_DESIGN_ROUTES
    from .workflow_named_portrait import ROUTES as named_portrait_routes,serve as named_portrait,EIGHT_ROUTES,serve_eight,PROD_ROUTES,serve_production
    from .workflow_ui_asset import ROUTES as ui_routes,serve as workflow_ui
    from .workflow_prop_animation_remove import ROUTES as animation_remove_routes,serve as prop_animation_remove
    from .workflow_prop_stage import ROUTES as prop_stage_routes,serve as workflow_prop_stage
    from .workflow_prop_package import ROUTES as prop_package_paths,serve as workflow_prop_package
    from .workflow_prop_image import ROUTES as prop_image_paths,serve as workflow_prop_image
    from .manual_audio_import import PATH as audio_import_path,serve as audio_import
    from .workflow_audio_separate import PATH as separate_path,serve as audio_separate
    from .workflow_audio_tts import PATH as tts_voice_path,READ as tts_voice_read,serve as tts_voice
    from .workflow_audio_tts import DIALOGUE_PATH,DIALOGUE_READ,DIALOGUE_ASSET,serve_dialogue
    from .workflow_audio_effect import ROUTES as effect_routes,serve as audio_effect
    from .workflow_audio import PATH as audio_workflow_path,serve as audio_workflow
    from .workflow_concept_category import PATH as category_workflow_path,serve as category_workflow
    from .workflow_npc_animation_scale import ROUTES as scale_routes,serve as npc_scale
    from .workflow_background_layers import WORKFLOW_ROUTES
    from .workflow_adaptive_background_stage import WORKFLOW_ROUTES as ADAPTIVE_ROUTES
    from .workflow_plan_idle import serve as workflow_plan_idle
    from .workflow_portrait_representative import serve as workflow_portrait
    from .workflow_plan_representative import serve as workflow_plan_representative
    from .workflow_preset import serve as workflow_preset
    from .workflow_delete import serve as workflow_delete
    legacy=[
        ((npc_planning_update_path,npc_planning_update_path+'/read'),npc_planning_update),
        ((npc_planning_add_path,npc_planning_add_path+'/read'),npc_planning_add),
        ((single_delete_path,NPC_STANDALONE_CAPABILITY,NPC_ANIMATION_ITEM_CAPABILITY,NPC_PORTRAIT_GROUP_CAPABILITY,NPC_DESIGN_VARIANT_CAPABILITY,BACKGROUND_CAPABILITY,LAYER_CAPABILITY,PROP_ASSEMBLY_CAPABILITY,MAP_CAPABILITY,ASSEMBLY_CAPABILITY,ACTOR_CAPABILITY,STORY_CAPABILITY,CHARACTER_PLAN_CAPABILITY,MOTION_CAPABILITY,EFFECT_CAPABILITY,TTS_CAPABILITY,UI_CAPABILITY,TITLE_CAPABILITY,CINEMATIC_CAPABILITY,CINEMATIC_INVENTORY),single_delete),
        (npc_sprite_redraw_routes,npc_sprite_redraw),
        (npc_sprite_routes,npc_sprite),
        (npc_sprite_upscale_routes,npc_sprite_upscale),
        (npc_i2v_routes,npc_i2v),
        (cinematic_routes,workflow_cinematic),
        (sequence_routes,cinematic_sequence),
        (map_routes,map_workflow),
        (update_routes,file_update),
        (story_routes,story_workflow),
        (actor_routes,actor_workflow),
        (title_routes,title_workflow),
        (assembly_routes,assembly_workflow),
        (playback_routes,cinematic_playback),
        (cinematic_project_routes,cinematic_project),
        (named_portrait_routes,named_portrait),
        (EIGHT_ROUTES,serve_eight),
        (PROD_ROUTES,serve_production),
        (ui_routes,workflow_ui),
        (animation_remove_routes,prop_animation_remove),
        (prop_stage_routes,workflow_prop_stage),
        (prop_package_paths,workflow_prop_package),
        (prop_image_paths,workflow_prop_image),
        ((separate_path,separate_path+'/read',separate_path+'/asset'),audio_separate),
        ((tts_voice_path,tts_voice_read),tts_voice),
        ((DIALOGUE_PATH,DIALOGUE_READ,DIALOGUE_ASSET),serve_dialogue),
        (effect_routes,audio_effect),
        ((audio_workflow_path,audio_workflow_path+'/read'),audio_workflow),
        ((category_workflow_path,category_workflow_path+'/read'),category_workflow),
        (scale_routes,npc_scale),
        (('/v1/npcs/ownership/workflow-plan-representative',
          '/v1/npcs/ownership/workflow-plan-representative/read'),workflow_plan_representative),
        (('/v1/npcs/ownership/workflow-preset',),workflow_preset),
        (('/v1/npcs/ownership/workflow-delete',),workflow_delete),
    ]
    for kind in native_media_kinds:
        base=native_media_prefix+kind
        paths=(base,base+'/read',base+'/asset')+((base+'/finish',) if kind=='animation' else ())
        legacy.append((paths,partial(native_media,kind=kind)))
    for stage in ('overview','portrait-art','combat','idle'):
        path='/v1/npcs/ownership/workflow-plan-'+stage
        action=workflow_plan_idle if stage=='idle' else partial(workflow_plan_idle,stage=stage)
        legacy.append(((path,path+'/read'),action))
    for mode,suffix in (('representative','representative'),('idle','idle-reference'),
        ('direction','direction'),('combat','combat-reference'),('combat_direction','combat-direction')):
        path='/v1/npcs/ownership/workflow-portrait-'+suffix
        legacy.append(((path,path+'/read'),partial(workflow_portrait,mode=mode)))
    return Registry((*WORKFLOW_ROUTES,*ADAPTIVE_ROUTES,*MOTION_FBX_ROUTES,*NPC_DESIGN_ROUTES),legacy,legacy_allowed=LEGACY_WORKFLOW_PATHS)
