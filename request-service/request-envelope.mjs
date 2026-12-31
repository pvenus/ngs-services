import {cardProjectId,cardAuthoringTypes,cardAuthoringSchema,validateCardAuthoring,validateCardConcept} from './card-authoring-envelope.mjs';
import {designType,designSchema,validateNPCDesign} from './npc-design-contract.mjs';
import {requestType as adaptiveLayerType, schemaVersion as adaptiveLayerSchema, validateAdaptiveRequest,adaptiveRequestJsonSchema} from '../workflow-planner/adaptive-background-plan.mjs';
import {layerTypes,layerSchemas,layerImageType,validateLayer} from './background-layer-envelope.mjs';
import {storyTypes,storySchemas,validateStory} from './story-contract.mjs';
import {actorTypes,actorSchemas,validateActor} from './actor-contract.mjs';
import {redrawType,redrawSchema,validateRedraw} from "./npc-spritesheet-redraw.mjs";
import {spriteType,spriteSchema,validateSprite,spriteUpscaleType,spriteUpscaleSchema,validateSpriteUpscale} from './npc-spritesheet-contract.mjs';
import {npcI2vType,npcI2vSchema,validateNpcI2v} from './npc-i2v-contract.mjs';
import {ttsTypes,ttsSchema,validateTts} from './audio-tts-envelope.mjs';
import {npcScaleTypes,npcScaleSchema,canonicalNpcScale} from './npc-animation-scale-envelope.mjs';
import {productionSchema,productionType,productionGraph,productionRef} from './portrait-production-contract.mjs';
import {eightType,eightSchema,eightNpcPattern,eightIdPattern,eightInputs,eightRef,validateEight,eightExpansionSchema,sixExpansionSchema,sixRawSchema,directionRepairType,directionRepairSchema,validateDirectionRepair} from './portrait-eight-contract.mjs';
import {titleType,titleGenerateSchema,validateTitleGenerate} from './title-contract.mjs';
import {fileUpdateType,fileUpdateSchema,validateFileUpdate} from './file-update-envelope.mjs';
import {assemblyTypes,assemblySchemas,validateAssembly} from './assembly-contract.mjs';
import {mapTypes,mapSchemas,validMapRequest,mapCanonical} from './map-contract.mjs';
import {fileDeleteType,fileDeleteSchema,validateFileDelete} from './file-delete-envelope.mjs';
/** Known typed workflow families accepted by the Request Service MCP. */
import {canonical,ident,oneStopSchemas,requestType as npcRequestType,sha} from './one-stop-envelope.mjs';
import {conceptCategoryRequestType,conceptCategorySchema,validateConceptCategory} from './concept-category-envelope.mjs';

import {npcPlanningUpdateType,npcPlanningUpdateSchema} from './npc-planning-update-envelope.mjs';

import {npcPlanningAddType,npcPlanningAddSchema} from './npc-planning-add-envelope.mjs';

import {audioEffectType,audioEffectSchema,validateAudioEffect} from './audio-effect-envelope.mjs';
import {audioRequestType,audioSchema,validateAudioGenerate} from './audio-generate-envelope.mjs';
import {motionFbxType,motionFbxSchema,validateMotionFbx} from './motion-preset-generate.mjs';
import {audioDeleteType,audioDeleteSchema,validateAudioDelete} from './audio-delete-envelope.mjs';
import {audioSeparateType,audioSeparateSchema,validateAudioSeparate} from './audio-separate-envelope.mjs';

import {npcAnimationRegenerateType,npcAnimationRegenerateSchemas,validateNpcAnimationRegenerate,npcAnimationGenerateType,npcAnimationGenerateSchemas,validateNpcAnimationGenerate} from './npc-animation-regenerate-envelope.mjs';

import {propGenerateType,propGenerateSchema,validatePropGenerate,propRegenerateType,propRegenerateRetired,propRegenerateSchema,validatePropRegenerate,propAnimationType,propAnimationSchema,validatePropAnimation,propScaleType,propScaleSchema,validatePropScale} from './prop-generate-envelope.mjs';
import {propImageType,propImageSchema,validatePropImage} from './prop-image-envelope.mjs';

import {cinematicType,cinematicSchema,validateCinematic,cinematicSequenceType,cinematicSequenceSchema,cinematicSequenceNamedSchema,cinematicSequence81Schema,cinematicSequenceSettingsSchema,validateCinematicSequence,cinematicPlaybackType,cinematicPlaybackRequestSchema,validateCinematicPlaybackUpdate,backgroundAnimationType,backgroundAnimationStageSchema,backgroundAnimationSpiritualSchema,backgroundAnimationSplitSchema,backgroundPixelType,backgroundPixelStageSchema,uiAssetImportType,extraCinematicTypes,extraCinematicRequests,validateExtraCinematic} from './cinematic-envelope.mjs';

const fields=['sourceId','requestType','idempotencyKey','payload'];
export const retiredNpcPlanningTypes=Object.freeze(['npc.workflow','npc.planning.add','npc.planning.update']);
export const retiredNpcPlanningReason='NPC_PLANNING_WORKFLOW_RETIRED';
export const retiredStandaloneBackgroundTypes=Object.freeze([
 'background.vision.workflow','background.pixel.workflow','background.animation.workflow','background.animation.upscale',
]);
export const retiredStandaloneBackgroundReason='NGS_STANDALONE_BACKGROUND_RETIRED';
const workflowFamilies=new Map([
 ...cardAuthoringTypes.map(type=>[type,{schemas:[cardAuthoringSchema],validate:(p,project)=>validateCardAuthoring(p,project,type)}]),
 [adaptiveLayerType,{schemas:[adaptiveLayerSchema],validate:p=>canonical(validateAdaptiveRequest(p))}],
 ...layerTypes.map(type=>[type,{schemas:[layerSchemas[type]],validate:(p,project)=>canonical(validateLayer(type,p,project))}]),
 ...storyTypes.map((type,i)=>[type,{schemas:[storySchemas[i]],validate:v=>validateStory(v,type)}]),
 ...actorTypes.map((type,i)=>[type,{schemas:[actorSchemas[i]],validate:v=>validateActor(v,type)}]),
 [redrawType,{schemas:[redrawSchema],validate:validateRedraw}],
 [spriteType,{schemas:[spriteSchema],validate:(p,project)=>canonical(validateSprite(p,project))}],
 [spriteUpscaleType,{schemas:[spriteUpscaleSchema],validate:(p,project)=>canonical(validateSpriteUpscale(p,project))}],
 [npcI2vType,{schemas:[npcI2vSchema],validate:(p,project)=>canonical(validateNpcI2v(p,project))}],
  ...ttsTypes.map(type=>[type,{schemas:[ttsSchema[type]],validate:(p,project)=>validateTts(p,project,type)}]),
 ...npcScaleTypes.map(type=>[type,{schemas:[npcScaleSchema],validate:(body,project)=>canonicalNpcScale(body,project,type)}]),
 [directionRepairType,{schemas:[directionRepairSchema],validate:validateDirectionRepair}],
 [eightType,{schemas:[eightSchema,eightExpansionSchema,sixExpansionSchema,sixRawSchema],validate:validateEight}],
 [designType,{schemas:[designSchema],validate:validateNPCDesign}],
 [titleType,{schemas:[titleGenerateSchema],validate:validateTitleGenerate}],
 ...assemblyTypes.map((type,i)=>[type,{schemas:i===0?[assemblySchemas[0],...assemblySchemas.slice(2)]:[assemblySchemas[1]],validate:v=>validateAssembly(v,type)}]),
 [fileUpdateType,{schemas:[fileUpdateSchema],validate:validateFileUpdate}],
 ...mapTypes.map((type,i)=>[type,{schemas:i===0?[mapSchemas[0],...mapSchemas.slice(2)]:[mapSchemas[1]],validate:(v)=>{if(!validMapRequest(v,type))throw Error('NGS_MAP_PAYLOAD_INVALID');return mapCanonical(v);}}]),
 [fileDeleteType,{schemas:[fileDeleteSchema],validate:validateFileDelete}],
 ...extraCinematicTypes.map(type=>[type,{schemas:[extraCinematicRequests[type].schema,...(type===backgroundAnimationType?[backgroundAnimationStageSchema,backgroundAnimationSpiritualSchema,backgroundAnimationSplitSchema]:type===backgroundPixelType?[backgroundPixelStageSchema]:[])],
  validate:(payload,project)=>validateExtraCinematic(payload,project,type)}]),
 [cinematicPlaybackType,{schemas:[cinematicPlaybackRequestSchema],validate:validateCinematicPlaybackUpdate}],
 [cinematicType,{schemas:[cinematicSchema],validate:validateCinematic}],
 [cinematicSequenceType,{schemas:[cinematicSequenceSchema,cinematicSequenceNamedSchema,cinematicSequence81Schema,cinematicSequenceSettingsSchema],validate:validateCinematicSequence}],
 [propRegenerateType,{schemas:[propRegenerateSchema],validate:validatePropRegenerate}],
 [propScaleType,{schemas:[propScaleSchema],validate:validatePropScale}],
 [propAnimationType,{schemas:[propAnimationSchema],validate:validatePropAnimation}],
 [propGenerateType,{schemas:[propGenerateSchema],validate:validatePropGenerate}],
 [propImageType,{schemas:[propImageSchema],validate:validatePropImage}],
 [npcAnimationGenerateType,{schemas:npcAnimationGenerateSchemas,validate:validateNpcAnimationGenerate}],
 [npcAnimationRegenerateType,{schemas:npcAnimationRegenerateSchemas,validate:validateNpcAnimationRegenerate}],
 [conceptCategoryRequestType,{schemas:[conceptCategorySchema],validate:(p,project)=>project===cardProjectId?validateCardConcept(p,project):validateConceptCategory(p,project)}],
 [audioEffectType,{schemas:[audioEffectSchema],validate:validateAudioEffect}],
 [audioRequestType,{schemas:[audioSchema],validate:validateAudioGenerate}],
 [audioDeleteType,{schemas:[audioDeleteSchema],validate:validateAudioDelete}],
 [audioSeparateType,{schemas:[audioSeparateSchema],validate:validateAudioSeparate}],
 [motionFbxType,{schemas:[motionFbxSchema],validate:validateMotionFbx}],
]);
// All SQL fragments derive only from these fixed service constants, never
// the caller's type, schema or target. Bind every request value separately.
// Retain existing import rows for history and lifecycle tooling, never for new intake.
const historiedFamilies=[...workflowFamilies,
 [npcRequestType,{schemas:oneStopSchemas}],
 [npcPlanningUpdateType,{schemas:[npcPlanningUpdateSchema]}],
 [npcPlanningAddType,{schemas:[npcPlanningAddSchema]}],
 ['prop.assembly.generate',{schemas:['ngs.prop-assembly-generate.v1']}],
 ['prop.assembly.revise',{schemas:['ngs.prop-assembly-revise.v1']}],[uiAssetImportType,{schemas:['ngs.ui-asset-import.v1']}],
 ['background.source.generate',{schemas:['ngs.background-source-generate.v1']}]];
export const workflowScopeSql='('+historiedFamilies.map(([type,{schemas}])=>
 "(request_type='"+type+"' AND schema_version IN ("+schemas.map(schema=>"'"+schema+"'").join(',')+"))").join(' OR ')+')';

export const workflowProjectSql="(project_id='binari' OR (project_id='card-company' AND source_id='local' AND request_type IN ("+[conceptCategoryRequestType,...cardAuthoringTypes].map(t=>"'"+t+"'").join(',')+")))";
export const knownWorkflowSchema=(type,schema)=>workflowFamilies.get(type)?.schemas.includes(schema)===true;

export function canonicalWorkflowPayload(body,projectId,type,schema){
 const known=workflowFamilies.get(type);
 if(!known||!known.schemas.includes(schema)||body?.schemaVersion!==schema)
  throw Error('REQUEST_SUBMIT_INVALID');
 return known.validate(body,projectId);
}

function validateSubmit(value,sourceId,allowedType){
 if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).length!==fields.length||
  !fields.every(k=>Object.hasOwn(value,k))||value.sourceId!==sourceId||
  !allowedType(value.requestType)||!workflowFamilies.has(value.requestType)||!ident(value.idempotencyKey))throw Error('REQUEST_SUBMIT_INVALID');
 const explicitProject=value.payload?.projectId,projectId=explicitProject===cardProjectId?cardProjectId:'binari',kind=value.requestType;
 if(projectId===cardProjectId?sourceId!=='local'||![conceptCategoryRequestType,...cardAuthoringTypes].includes(kind):cardAuthoringTypes.includes(kind))throw Error('REQUEST_SUBMIT_INVALID');
 if(kind===propRegenerateType)throw Error(propRegenerateRetired);
 // Preserve the legacy family-specific error for malformed NPC payloads.
 const payload=workflowFamilies.get(kind).validate(value.payload,projectId);
 if(explicitProject!==projectId)throw Error('REQUEST_SUBMIT_INVALID');
 return {sourceId:value.sourceId,projectId,requestType:kind,idempotencyKey:value.idempotencyKey,payload,
  payloadSha256:sha(payload),schemaVersion:value.payload.schemaVersion,
  ...([spriteType,spriteUpscaleType,npcI2vType,npcAnimationGenerateType,npcAnimationRegenerateType,...npcScaleTypes].includes(kind)?{npcId:value.payload.npcId}:
   kind===conceptCategoryRequestType?{categoryId:value.payload.categoryId}:{})};
}

export const validateOfficialSubmit=value=>{
 if(value?.requestType==='npc.portrait.add')throw Error('NPC_DESIGN_REFERENCE_REQUIRED');
 if(retiredNpcPlanningTypes.includes(value?.requestType))throw Error(retiredNpcPlanningReason);
 if(retiredStandaloneBackgroundTypes.includes(value?.requestType)||value?.requestType==='file.delete'&&value?.payload?.target?.root==='canonical-files/binari/cinematics/backgrounds')throw Error(retiredStandaloneBackgroundReason);
 if(value?.requestType==='motion-preset.convert-2d')throw Error('NGS_MOTION_PRESET_CONVERT_2D_RETIRED');
 if(value?.requestType===directionRepairType)throw Error('NGS_NPC_PORTRAIT_DIRECTION_REPAIR_RETIRED');
 if(value?.requestType===eightType&&value.payload?.schemaVersion!==sixRawSchema)throw Error('NGS_NPC_PORTRAIT_SIX_WAY_REQUIRED');
 if(npcScaleTypes.includes(value?.requestType))throw Error('NGS_NPC_ANIMATION_SCALE_RETIRED');
 return validateSubmit(value,'local',type=>type!==layerImageType);
};
export const validatePlannerLayerSubmit=value=>validateSubmit(value,'local',type=>type===layerImageType);
// This entry point receives only snapshots re-fetched by the configured Site reader.
export const validateVerifiedSpaceSubmit=value=>{
 if(value?.requestType==='npc.portrait.add')throw Error('NPC_DESIGN_REFERENCE_REQUIRED');
 if(retiredNpcPlanningTypes.includes(value?.requestType))throw Error(retiredNpcPlanningReason);
 if(retiredStandaloneBackgroundTypes.includes(value?.requestType)||value?.requestType==='file.delete'&&value?.payload?.target?.root==='canonical-files/binari/cinematics/backgrounds')throw Error(retiredStandaloneBackgroundReason);
 if(value?.requestType==='motion-preset.convert-2d')throw Error('NGS_MOTION_PRESET_CONVERT_2D_RETIRED');
 const p=value?.payload,type=value?.requestType;
 if(type===directionRepairType)throw Error('NGS_NPC_PORTRAIT_DIRECTION_REPAIR_RETIRED');
 if(type===eightType&&p?.schemaVersion!==sixRawSchema)
   throw Error('NGS_NPC_PORTRAIT_SIX_WAY_REQUIRED');
 return validateSubmit(value,'space',type=>type!==adaptiveLayerType&&type!==layerImageType&&!npcScaleTypes.includes(type));
};
