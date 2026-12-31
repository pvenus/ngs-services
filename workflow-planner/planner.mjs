import {cardProject,cardTypes,cardPlan,cardRoot,verifyCardPublication} from './card-plan.mjs';
import {validateCardAuthoring,validateCardConcept} from './card-authoring-envelope.mjs';
import {designType,designTask,designAlphaType,designAlphaTask,designRawRef,validateNPCDesign,designResultRef} from './npc-design-contract.mjs';
import {requestType as adaptiveLayerType, schemaVersion as adaptiveLayerSchema,validateAdaptiveRequest,buildAdaptivePlan} from './adaptive-background-plan.mjs';
import {layerCreateType,isRetiredLayerCreation,retiredLayerCreateReason,layerTypes,layerSchemas,layerImageType,layerPublicTypes,layerImageKey,layerUnavailable,layerInvalid,validateLayer,layerManifest,layerHash} from './background-layer-envelope.mjs';
import {buildSingleLayerWorkflow,backgroundDetailJobs,withPropAtlasUpscale,propAtlasUpscale} from './background-layer-single-workflow-plan.mjs';
import {coordinateBackgroundLayers} from './background-layer-coordinator.mjs';
import {storyTypes,storyTask,storyRef,storyRequestId,storyCharacterParent,validateStory} from './story-contract.mjs';
import {actorTypes,actorTask,actorRef,validateActor} from './actor-contract.mjs';
import {redrawType,redrawTask,redrawKey,redrawRef,validateRedraw} from "./npc-spritesheet-redraw.mjs";
import {spriteType,spriteTask,spriteFinish,spritePixel,spriteUpscale,spritePrepare,spriteSheet,spriteSheetUpscale,spriteAssemble,spriteDirections,spriteKey,spriteResultRef,validateSprite,spriteUpscaleType,spriteUpscaleKey,validateSpriteUpscale} from './npc-spritesheet-contract.mjs';
import {npcI2vType,npcI2vKey,npcI2vTask,npcI2vResultRef,validateNpcI2v} from './npc-i2v-contract.mjs';
import {ttsVoiceType,ttsTypes,ttsSchema,ttsTask,ttsRef,ttsInvalid,validateTts,buildTtsPlan} from './audio-tts-envelope.mjs';
import {npcScaleTypes,npcScaleDirections,canonicalNpcScale} from './npc-animation-scale-envelope.mjs';
import {productionSchema,productionType,productionGraph,productionRef} from './portrait-production-contract.mjs';
import {eightType,eightSchema,eightNpcPattern,eightIdPattern,eightInputs,eightRef,validateEight,eightExpansionSchema,sixExpansionSchema,sixRawSchema,expansionGraph,directionRepairType,validateDirectionRepair,directionRepairGraph} from './portrait-eight-contract.mjs';
import {namedPortraitCategory} from './named-portrait-plan.mjs';
import {namedPortraitType,namedPortraitSchema,namedPortraitAddSchema,namedPortraitIsDirect,namedPortraitHasWorkerKey,namedPortraitTask,namedPortraitFieldsFor,namedPortraitWorkerKey,namedPortraitRef,validateNamedPortrait,namedPortraitNpcPattern,namedPortraitKeyPattern} from './named-portrait-contract.mjs';
import {titleType,titleTask,titleRef,validateTitleGenerate} from './title-contract.mjs';
import {fileUpdateType,fileUpdateTaskKey,fileUpdateRef,spriteUpdateRoot,spriteBatchTargetId,validateFileUpdate} from './file-update-envelope.mjs';
import {assemblyTypes,assemblyStage,assemblyRef,validateAssembly} from './assembly-contract.mjs';
import {mapTypes,mapSchemas,mapStagesFor,validMapRequest,mapCanonical,mapRoot} from './map-contract.mjs';
import {fileDeleteType,fileDeleteTaskKey,validateFileDelete} from './file-delete-envelope.mjs';
import {DatabaseSync} from 'node:sqlite';
import {canonical,sha,validateOneStop,isReplaceSchema,isSelectionSchema,isPoseSelectionSchema,isBasicSchema,isRepresentativeOnlySchema,motionSelectionSlot,motionPoseRegistry,motionSelectionPoses} from './envelope.mjs';

import {conceptCategoryRequestType,validateConceptCategory} from './concept-category-envelope.mjs';

import {npcPlanningUpdateType,npcPlanningUpdateTaskKey,validateNPCPlanningUpdate} from './npc-planning-update-envelope.mjs';

import {npcPlanningAddType,npcPlanningAddTaskKey,validateNPCPlanningAdd} from './npc-planning-add-envelope.mjs';

import {audioEffectType,audioEffectTask,audioEffectTrimType,audioEffectTrimTask,audioEffectInvalid,audioEffectRefs,audioEffectStageRef,validateAudioEffect} from './audio-effect-envelope.mjs';
import {audioRequestType,audioTaskKey,validateAudioGenerate} from './audio-generate-envelope.mjs';
import {audioDeleteType,audioDeleteTaskKey,validateAudioDelete} from './audio-delete-envelope.mjs';
import {audioSeparateType,audioSeparateTaskKey,validateAudioSeparate} from './audio-separate-envelope.mjs';
import {createWorkflowTasksSql,PORTRAIT_READ_OWNER_COLUMN,RETRY_COUNT_COLUMN,WORKFLOW_TASK_MAX_RETRIES,FAST_RETRY_LIMIT,migrateWorkflowAudioTask,migrateWorkflowRetryPolicy,migrateWorkflowDependencies,migrateWorkflowSaveStage,migrateWorkflowUpscaleLane,ADDITIONAL_DEPENDENCY_COLUMNS} from './audio-task-schema.mjs';

import {motionFbxType,validateMotionFbx,buildMotionFbxTask,motionFbxRef} from './motion-preset-generate.mjs';
import {motion2DRequestType,validateMotion2D} from './motion-preset-convert-2d-envelope.mjs';
import {buildMotion2DTasks,hasCompleteMotion2DGraph,motion2DCompletionReadLimit} from './motion-preset-convert-2d-plan.mjs';

import {npcAnimationRegenerateType,validateNpcAnimationRegenerate,npcAnimationGenerateType,npcAnimationFinalSchema,validateNpcAnimationGenerate,animationForPreset,animationSources,animationSourceSlot} from './npc-animation-regenerate-envelope.mjs';

import {propGenerateType,propGenerateInvalid,propGenerateUnavailable,propGenerateMotionUnavailable,propMutationUnavailable,propRegenerateType,propRegenerateRetired,propAnimationType,propTypes,propValidator} from './prop-generate-envelope.mjs';
import {buildPropGeneratePlan,exactPropTask,isPropRef,isPropScaleKey,propKeys,propScaleReplacePublish,propCompletionLimit} from './prop-generate-plan.mjs';
import {propCompletionCandidate,verifyPropPublicationProof} from './prop-package-proof.mjs';
import {propImageType,propImageKey,propImageInvalid,propImageUnavailable,validatePropImage,validPropImageRef} from './prop-image-envelope.mjs';

import {cinematicType,cinematicTask,cinematicTaskType,cinematicInvalid,cinematicUnavailable,cinematicResultRef,validateCinematic,cinematicSequenceType,cinematicSequenceTask,cinematicSequenceTaskType,cinematicSequenceResultRef,nativeCinematicPlayback,validateCinematicSequence,cinematicPlaybackType,cinematicPlaybackTask,cinematicPlaybackResultRef,validateCinematicPlaybackUpdate,cinematicSourceType,backgroundPixelType,backgroundVisionType,backgroundAnimationType,backgroundAnimationKeys,backgroundAnimationStages,backgroundAnimationStageSchema,backgroundAnimationSpiritualSchema,backgroundAnimationSplitSchema,backgroundPixelStageSchema,sequenceOperations,cinematicArchiveType,propAnimationRemoveType,extraCinematicTypes,extraCinematicRequests,validateExtraCinematic,allCinematicTypes,uiAssetTypes} from './cinematic-envelope.mjs';
import {verifyCinematicReadback,verifyCinematicSequenceReadback,verifyCinematicPlaybackReadback,verifyExtraCinematicReadback} from './cinematic-readback.mjs';
export const spriteFrameStages=['position','reorder','delete-renumber'];
const spriteFrameKey=stage=>'sprite_frames_'+stage.replace('-','_');
const spriteFrameRef=(oid,stage)=>'ngs-private:npc-spritesheet/'+oid+'/'+stage;

export const portraitPixelTaskType='npc.portrait-pixel';
export const pixelImageStyle='pixel-sprite.v1';
export const directions=Object.freeze(['n','ne','e','se','s','sw','w','nw']);
const rowKeys=['officialRequestId','projectId','requestType','schemaVersion','payload','payloadSha256','status','registeredAt'];
export const exact=(value,keys)=>value!==null&&typeof value==='object'&&!Array.isArray(value)&&Object.keys(value).length===keys.length&&keys.every(k=>Object.hasOwn(value,k));
const identity=/^request\.official\.[a-f0-9]{64}$/;
const ensure=(v,code)=>{if(!v)throw Error(code);};

const retiredTtsVoiceReason='WORKFLOW_TTS_VOICE_MODEL_AND_SAMPLE_REQUIRED';
const isRetiredTtsVoice=row=>row?.requestType===ttsVoiceType&&row.schemaVersion===ttsSchema[ttsVoiceType]&&
 row.payload&&(!Object.hasOwn(row.payload,'model')||!Object.hasOwn(row.payload,'referenceText')||Object.hasOwn(row.payload,'npcId'));
const retiredTtsVoiceJson=column=>`CASE WHEN json_valid(${column}) THEN (json_type(${column},'$.model') IS NULL OR json_type(${column},'$.referenceText') IS NULL OR json_type(${column},'$.npcId') IS NOT NULL) ELSE 0 END`;

const retiredNpcPlanningTypes=Object.freeze(['npc.workflow','npc.planning.add','npc.planning.update']);
const retiredNpcPlanningReason='NPC_PLANNING_WORKFLOW_RETIRED';
const retiredNpcPlanningSql=retiredNpcPlanningTypes.map(type=>"'"+type+"'").join(',');

export function checkRow(row,{historical=false}={}){
 if(row?.projectId===cardProject){
  ensure(exact(row,rowKeys)&&identity.test(row.officialRequestId??'')&&cardTypes.includes(row.requestType)&&row.status==='registered'&&Number.isSafeInteger(row.registeredAt)&&row.registeredAt>=0,'WORKFLOW_ROW_INVALID');
  const body=row.requestType===conceptCategoryRequestType?validateCardConcept(row.payload,row.projectId):validateCardAuthoring(row.payload,row.projectId,row.requestType);
  ensure(row.schemaVersion===row.payload.schemaVersion&&sha(body)===row.payloadSha256,'WORKFLOW_PAYLOAD_BINDING_CHANGED');
  return body;
 }
 if(!historical&&retiredNpcPlanningTypes.includes(row?.requestType))throw Error(retiredNpcPlanningReason);
 if(row?.requestType===motion2DRequestType&&!historical)throw Error('WORKFLOW_ROW_INVALID');
 const site=exact(row,[...rowKeys,'sourceId','sourceKey'])&&row.sourceId==='space'&&
  typeof row.sourceKey==='string'&&/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(row.sourceKey)&&
  row.officialRequestId==='request.official.'+sha(canonical(['request.official.v1','space',row.projectId,row.sourceKey]));
 ensure((exact(row,rowKeys)||site)&&typeof row.officialRequestId==='string'&&identity.test(row.officialRequestId)&&!(site&&(row.requestType===adaptiveLayerType||row.requestType===layerImageType))&&[adaptiveLayerType,...layerTypes,redrawType,spriteType,spriteUpscaleType,npcI2vType,'npc.workflow',conceptCategoryRequestType,npcPlanningUpdateType,npcPlanningAddType,namedPortraitType,designType,eightType,directionRepairType,audioRequestType,audioEffectType,...ttsTypes,audioDeleteType,fileDeleteType,...npcScaleTypes,fileUpdateType,audioSeparateType,motionFbxType,motion2DRequestType,npcAnimationRegenerateType,npcAnimationGenerateType,propImageType,...allCinematicTypes,...uiAssetTypes,...propTypes,...mapTypes,...assemblyTypes,titleType,...actorTypes,...storyTypes].includes(row.requestType)&&row.projectId==='binari'&&
   row.status==='registered'&&Number.isSafeInteger(row.registeredAt)&&row.registeredAt>=0&&
   typeof row.payloadSha256==='string'&&/^[a-f0-9]{64}$/.test(row.payloadSha256),'WORKFLOW_ROW_INVALID');
 if(row.requestType===adaptiveLayerType){
  const body=canonical(validateAdaptiveRequest(row.payload));
  ensure(row.schemaVersion===adaptiveLayerSchema&&sha(body)===row.payloadSha256,'BACKGROUND_ADAPTIVE_REQUEST_INVALID');
  return body;
 }
 if(layerTypes.includes(row.requestType)){
  if(retiredLayerRow(row)){
   ensure(row.schemaVersion===layerSchemas[row.requestType]&&sha(canonical(row.payload))===row.payloadSha256,'WORKFLOW_PAYLOAD_BINDING_CHANGED');
   throw Error(retiredLayerCreateReason);
  }
  const body=canonical(validateLayer(row.requestType,row.payload,row.projectId));
  ensure(row.schemaVersion===layerSchemas[row.requestType]&&sha(body)===row.payloadSha256,layerInvalid);
  return body;
 }
 if(ttsTypes.includes(row.requestType)){
  const retired=isRetiredTtsVoice(row);
  const body=retired?canonical(row.payload):validateTts(row.payload,row.projectId,row.requestType);
  ensure(ttsSchema[row.requestType]===row.schemaVersion&&sha(body)===row.payloadSha256,ttsInvalid);
  if(retired&&!historical)throw Error(retiredTtsVoiceReason);
  return body;
 }
 if(storyTypes.includes(row.requestType)){
  const body=validateStory(row.payload,row.requestType);
  ensure(row.payload.schemaVersion===row.schemaVersion&&sha(body)===row.payloadSha256,'NGS_STORY_PAYLOAD_INVALID');
  return body;
 }
 if(actorTypes.includes(row.requestType)){
  const body=validateActor(row.payload,row.requestType);
  ensure(row.payload.schemaVersion===row.schemaVersion&&sha(body)===row.payloadSha256,'NGS_ACTOR_PAYLOAD_INVALID');
  return body;
 }
 if(assemblyTypes.includes(row.requestType)){
  const body=validateAssembly(row.payload,row.requestType);
  ensure(row.payload.schemaVersion===row.schemaVersion&&sha(body)===row.payloadSha256,'NGS_ASSEMBLY_PAYLOAD_INVALID');
  return body;
 }
 if(mapTypes.includes(row.requestType)){
  const body=mapCanonical(row.payload);
  ensure(validMapRequest(row.payload,row.requestType)&&row.payload.schemaVersion===row.schemaVersion&&sha(body)===row.payloadSha256,'NGS_MAP_PAYLOAD_INVALID');
  return body;
 }
 const payload=(row.requestType===spriteUpscaleType?(p,project)=>canonical(validateSpriteUpscale(p,project)):row.requestType===redrawType?validateRedraw:row.requestType===spriteType?(p,project)=>canonical(validateSprite(p,project)):row.requestType===npcI2vType?(p,project)=>canonical(validateNpcI2v(p,project)):Object.hasOwn(propValidator,row.requestType)?propValidator[row.requestType]:row.requestType===propImageType?validatePropImage:
  row.requestType===cinematicType?validateCinematic:
  row.requestType===cinematicSequenceType?validateCinematicSequence:
  row.requestType===cinematicPlaybackType?validateCinematicPlaybackUpdate:
  extraCinematicTypes.includes(row.requestType)?((p,project)=>validateExtraCinematic(p,project,row.requestType)):
  npcScaleTypes.includes(row.requestType)?((p,project)=>canonicalNpcScale(p,project,row.requestType)):
  row.requestType===npcAnimationGenerateType?validateNpcAnimationGenerate:
  row.requestType===npcAnimationRegenerateType?validateNpcAnimationRegenerate:
  row.requestType===motionFbxType?validateMotionFbx:
  row.requestType===motion2DRequestType?validateMotion2D:
  row.requestType===fileDeleteType?validateFileDelete:
  row.requestType===fileUpdateType?validateFileUpdate:
  row.requestType===titleType?validateTitleGenerate:
  row.requestType===audioDeleteType?validateAudioDelete:
  row.requestType===audioSeparateType?validateAudioSeparate:
  row.requestType===audioEffectType?validateAudioEffect:
  row.requestType===audioRequestType?validateAudioGenerate:
  row.requestType===directionRepairType?validateDirectionRepair:
  row.requestType===eightType?validateEight:
  row.requestType===designType?validateNPCDesign:
  row.requestType===namedPortraitType?validateNamedPortrait:
  row.requestType===npcPlanningAddType?validateNPCPlanningAdd:
  row.requestType===npcPlanningUpdateType?validateNPCPlanningUpdate:
  row.requestType===conceptCategoryRequestType?validateConceptCategory:validateOneStop)(row.payload,row.projectId);
 ensure(row.payload.schemaVersion===row.schemaVersion&&sha(payload)===row.payloadSha256,'WORKFLOW_PAYLOAD_BINDING_CHANGED');
 return payload;
}

const retiredLayerRow=row=>row?.requestType===layerCreateType&&isRetiredLayerCreation(row.payload);
const retiredNamedReason='WORKFLOW_NAMED_PORTRAIT_SCHEMA_RETIRED';
const retiredSixReason='WORKFLOW_NPC_PORTRAIT_POSTPROCESS_RETIRED';
const retiredSix=(type,schema)=>type===directionRepairType||type===eightType&&schema!==sixRawSchema;
const retiredSixSql=(type,schema)=>`(${type}=? OR (${type}=? AND ${schema}<>?))`;
const retiredSixParams=[directionRepairType,eightType,sixRawSchema];

const directNpcPortrait=kind=>kind==='portrait'||kind==='representative';
const npcDesignPostprocess=(oid,raw)=>({id:'workflow.task.'+sha(canonical([oid,designAlphaTask])),
 key:designAlphaTask,type:designAlphaType,workerType:'postprocess',dependsOn:raw.id,input:raw.input});
const markdownPublish='markdown.revise.publish';
const storyRevision=(type,p)=>type==='story.revise'||(type==='character.design'&&['regenerate','regenerate-plan'].includes(p.action))||
 (type==='prop.document'&&p.action==='regenerate');
function markdownTasks(oid,type,input){
 const id=key=>'workflow.task.'+sha(canonical([oid,key]));
 return [{id:id('markdown_revise'),key:'markdown_revise',type,workerType:'document',dependsOn:null,input},
  {id:id('markdown_publish'),key:'markdown_publish',type:markdownPublish,workerType:'file',dependsOn:id('markdown_revise'),input}];
}
export function buildPlan(row,{pixelPortraits=true,multiDependencies=false,splitPropScales=true,replacePropScales=splitPropScales,trimEffect=true,legacyBackgroundBatch=false,historicalV2vGraph=false,historicalPropAtlas=false,historicalRegenerationOriginal=false,historical=false}={}){
 if(!historical&&retiredSix(row.requestType,row.schemaVersion))throw Error(retiredSixReason);
 if(!historical&&row.requestType===namedPortraitType)throw Error(retiredNamedReason);
 return materializePlan(row,checkRow(row,{historical}),pixelPortraits,multiDependencies,splitPropScales,replacePropScales,trimEffect,legacyBackgroundBatch,historicalV2vGraph,historicalPropAtlas,historicalRegenerationOriginal);
}

function materializePlan(row,payload,pixelPortraits=true,multiDependencies=false,splitPropScales=true,replacePropScales=splitPropScales,trimEffect=true,legacyBackgroundBatch=false,historicalV2vGraph=false,historicalPropAtlas=false,historicalRegenerationOriginal=false){
 if(row.projectId===cardProject)return cardPlan(row,payload);
 if(row.requestType===adaptiveLayerType)return {payload,tasks:buildAdaptivePlan(JSON.parse(payload),row.officialRequestId).tasks};
 if(layerPublicTypes.includes(row.requestType)){
  const p=JSON.parse(payload),images=buildSingleLayerWorkflow(p,row.officialRequestId,'0'.repeat(64),{nearThree:!legacyBackgroundBatch}).tasks;
  const base=backgroundDetailJobs(p,row.officialRequestId,images,{legacyBatch:legacyBackgroundBatch,historicalRegenerationOriginal});
  const jobs=historicalPropAtlas?base:withPropAtlasUpscale(p,row.officialRequestId,base);
  return {payload,tasks:jobs?jobs.map(({resultPath,...task})=>({...task,type:task.type??layerImageType})):images.map(
    ({id,workerType,dependsOn,image:{index,id:asset,role}})=>({id,key:'background_layer_render_'+index,type:layerImageType,workerType,dependsOn,input:{index,id:asset,role}}))};
 }
 if(row.requestType===layerImageType)return {payload,tasks:[{
  id:'workflow.task.'+sha(canonical([row.officialRequestId,layerImageKey])),key:layerImageKey,
  type:layerImageType,workerType:'image',dependsOn:null,input:JSON.parse(payload),
 }]};
 if(row.requestType===redrawType){
  return {payload,tasks:[{id:'workflow.task.'+sha(canonical([row.officialRequestId,redrawKey])),
   key:redrawKey,type:redrawTask,workerType:'image',dependsOn:null,input:JSON.parse(payload)}]};
 }
 if(row.requestType===spriteUpscaleType){
  const p=row.payload,key=spriteUpscaleKey;
  ensure(p.sourceItemId!==row.officialRequestId,'NGS_NPC_SPRITESHEET_UPSCALE_SOURCE_INVALID');
  return {payload,tasks:[{id:'workflow.task.'+sha(canonical([row.officialRequestId,key])),key,type:spriteUpscaleType,workerType:'upscale',dependsOn:null,input:p}]};
 }
 if(row.requestType===spriteType){
  const id=key=>'workflow.task.'+sha(canonical([row.officialRequestId,key]));
  const {selectedDirection,replaceItemId,expectedFrameSha256,...production}=row.payload;
  const tasks=(selectedDirection?[selectedDirection]:spriteDirections).flatMap(direction=>(production.v2vItemId?['quarter']:production.variants).flatMap(variant=>{
   const input={...production,direction,variant},key=spriteKey(direction,variant),finish=spriteKey(direction,variant,true);
   if(row.payload.v2vItemId&&!historicalV2vGraph){
    const [prep,render,upscale,publish]=['prepare','render-sheet','upscale-sheet','assemble'].map(stage=>spriteKey(direction,variant,stage));
    return [
     {id:id(prep),key:prep,type:spritePrepare,workerType:'postprocess',dependsOn:null,input},
     {id:id(render),key:render,type:spriteSheet,workerType:'image',dependsOn:id(prep),input},
     {id:id(upscale),key:upscale,type:spriteSheetUpscale,workerType:'upscale',dependsOn:id(render),input},
     {id:id(publish),key:publish,type:spriteAssemble,workerType:'postprocess',dependsOn:id(upscale),input},
    ];
   }
   return [{id:id(key),key,type:spriteTask,workerType:'image',dependsOn:null,input},
           ...(variant==='pixel'?[{id:id(spriteKey(direction,variant,'pixel')),key:spriteKey(direction,variant,'pixel'),type:spritePixel,workerType:'postprocess',dependsOn:id(key),input}]:[]),
           {id:id(finish),key:finish,type:spriteFinish,workerType:'postprocess',dependsOn:id(variant==='pixel'?spriteKey(direction,variant,'pixel'):key),input}];
  }));
  return {payload,tasks};
 }
 if(row.requestType===npcI2vType)return {payload,tasks:[{id:'workflow.task.'+sha(canonical([row.officialRequestId,npcI2vKey])),key:npcI2vKey,type:npcI2vTask,workerType:'animation',dependsOn:null,input:row.payload}]};
 if(npcScaleTypes.includes(row.requestType)){
  const {npcId,animationId,expected,pixelPostprocess}=JSON.parse(payload);
  const up=row.requestType===npcScaleTypes[0];
  return {payload,tasks:npcScaleDirections.map(direction=>{
   const key='npc_animation_scale_'+direction;
   return {id:'workflow.task.'+sha(canonical([row.officialRequestId,key])),key,
    type:up?'npc.animation.scale-up':'npc.animation.scale-down',workerType:up?'animation':'postprocess',
    dependsOn:null,input:{npcId,animationId,expected,pixelPostprocess,direction}};
  })};
 }

 if(row.requestType===directionRepairType||row.requestType===eightType&&[eightExpansionSchema,sixExpansionSchema,sixRawSchema].includes(row.schemaVersion)){
  const id=key=>'workflow.task.'+sha(canonical([row.officialRequestId,key]));
  return {payload,tasks:(row.requestType===directionRepairType?directionRepairGraph:expansionGraph)(row.payload).map(stage=>({id:id(stage.key),key:stage.key,type:productionType,workerType:stage.workerType,dependsOn:stage.depends===null?null:id(stage.depends),input:stage.input}))};
 }
 if(row.requestType===eightType)return {payload,tasks:eightInputs(row.payload).map(({key,input})=>({
  id:'workflow.task.'+sha(canonical([row.officialRequestId,key])),key,type:eightType,workerType:'image',dependsOn:null,input
 }))};
 if(row.requestType===designType){
  const {schemaVersion,projectId,...input}=row.payload;
  const id=k=>'workflow.task.'+sha(canonical([row.officialRequestId,k]));
  const raw={id:id(designTask),key:designTask,type:designType,workerType:'image',dependsOn:null,input};
  return {payload,tasks:directNpcPortrait(input.kind)?[raw]:[raw,npcDesignPostprocess(row.officialRequestId,raw)]};
 }
 if(row.requestType===namedPortraitType){
  const official=row.officialRequestId,id=key=>'workflow.task.'+sha(canonical([official,key]));
  const doc={id:id('planning_add'),key:'planning_add',type:'npc.planning.add',workerType:'document',dependsOn:null,
   input:{npcId:row.payload.npcId,categoryId:namedPortraitCategory(official)}};
  const img={id:id(namedPortraitTask),key:namedPortraitTask,type:namedPortraitType,workerType:'image',dependsOn:doc.id,
   input:Object.fromEntries(namedPortraitFieldsFor(row.schemaVersion).map(key=>[key,row.payload[key]]))};
  const extra=row.schemaVersion===productionSchema?productionGraph(row.payload).map(stage=>({
   id:id(stage.key),key:stage.key,type:productionType,workerType:stage.workerType,dependsOn:id(stage.depends),input:stage.input
  })):[];
  return {payload,tasks:namedPortraitIsDirect(row.schemaVersion)?[{...img,dependsOn:null}]:[doc,img,...extra]};
 }
 const markdownRevise=storyRevision(row.requestType,row.payload);
 if(markdownRevise)return {payload,tasks:markdownTasks(row.officialRequestId,row.requestType,row.payload)};
 if(storyTypes.includes(row.requestType))return {payload,tasks:[{
  id:'workflow.task.'+sha(canonical([row.officialRequestId,storyTask])),key:storyTask,type:row.requestType,
  workerType:'document',dependsOn:null,input:row.payload,
 }]};
 if(actorTypes.includes(row.requestType))return {payload,tasks:[{
  id:'workflow.task.'+sha(canonical([row.officialRequestId,actorTask])),key:actorTask,type:row.requestType,
  workerType:'document',dependsOn:null,input:row.payload,
 }]};
 if(row.requestType===titleType)return {payload,tasks:[{
  id:'workflow.task.'+sha(canonical([row.officialRequestId,titleTask])),key:titleTask,type:titleType,
  workerType:'document',dependsOn:null,input:row.payload,
 }]};
 if(assemblyTypes.includes(row.requestType))return {payload,tasks:[{
  id:'workflow.task.'+sha(canonical([row.officialRequestId,assemblyStage])),key:assemblyStage,type:row.requestType,
  workerType:'document',dependsOn:null,input:row.payload,
 }]};
 if(mapTypes.includes(row.requestType)){
  const stages=mapStagesFor(row.payload);
  const id=key=>'workflow.task.'+sha(canonical([row.officialRequestId,key]));
  return {payload,tasks:stages.map((key,i)=>({
   id:id(key),key,type:row.requestType,workerType:'document',dependsOn:i?id(stages[i-1]):null,input:row.payload,
  }))};
 }
 if(row.requestType===fileUpdateType){
  const {target,expected,content}=JSON.parse(payload);
  ensure(target.path!==row.officialRequestId,'NGS_FILE_UPDATE_PAYLOAD_INVALID');
  if(target.root===spriteUpdateRoot&&spriteBatchTargetId(target.path)){
   const id=stage=>'workflow.task.'+sha(canonical([row.officialRequestId,spriteFrameKey(stage)]));
   return {payload,tasks:spriteFrameStages.map((stage,i)=>({id:id(stage),key:spriteFrameKey(stage),type:fileUpdateType,
    workerType:'postprocess',dependsOn:i?id(spriteFrameStages[i-1]):null,input:{target,expected,content}}))};
  }
  return {payload,tasks:[{id:'workflow.task.'+sha(canonical([row.officialRequestId,fileUpdateTaskKey])),
   key:fileUpdateTaskKey,type:fileUpdateType,workerType:target.root===spriteUpdateRoot?'postprocess':'file',dependsOn:null,input:{target,expected,content}}]};
 }
 if(row.requestType===fileDeleteType){
  const {target,expected}=JSON.parse(payload);
  ensure(target.path.split('/').at(-1)!==row.officialRequestId,'NGS_FILE_DELETE_PAYLOAD_INVALID');
  return {payload,tasks:[{id:'workflow.task.'+sha(canonical([row.officialRequestId,fileDeleteTaskKey])),
   key:fileDeleteTaskKey,type:fileDeleteType,workerType:'file',dependsOn:null,input:{target,expected}}]};
 }
 if(extraCinematicTypes.includes(row.requestType)){
  const cfg=extraCinematicRequests[row.requestType],input=Object.fromEntries(cfg.fields.map(k=>[k,row.payload[k]]));
  if(row.requestType===cinematicSourceType&&Object.hasOwn(row.payload,'references'))input.references=row.payload.references;
  if(row.requestType===backgroundAnimationType&&[backgroundAnimationStageSchema,backgroundAnimationSpiritualSchema,backgroundAnimationSplitSchema].includes(row.schemaVersion)){
   const id=key=>'workflow.task.'+sha(canonical([row.officialRequestId,key]));
   return {payload,tasks:Object.entries(backgroundAnimationKeys).filter(([variant])=>Object.hasOwn(input.references,variant)).flatMap(([variant,base])=>
    backgroundAnimationStages[variant].map((stage,i,chain)=>({id:id(base+'_'+stage),key:base+'_'+stage,type:sequenceOperations[stage],workerType:'animation',
     dependsOn:i?id(base+'_'+chain[i-1]):null,input:{backgroundSha256:input.backgroundSha256,variant,stage,sourceSha256:input.references[variant],motionPrompt:input.motionPrompt,playback:input.playback}})))};
  }
  if(row.requestType===backgroundAnimationType){
   return {payload,tasks:Object.entries(backgroundAnimationKeys).filter(([variant])=>Object.hasOwn(input.references,variant)).map(([variant,key])=>({
    id:'workflow.task.'+sha(canonical([row.officialRequestId,key])),key,type:backgroundAnimationType,workerType:'animation',dependsOn:null,
    input:{backgroundSha256:input.backgroundSha256,variant,sourceSha256:input.references[variant],motionPrompt:input.motionPrompt,playback:input.playback}
   }))};
  }
  if(row.requestType===backgroundVisionType){
   const id=key=>'workflow.task.'+sha(canonical([row.officialRequestId,key]));
   const stageInput={...input,sourceSceneSha256:row.payload.sourceSceneSha256??null};
   return {payload,tasks:['background_original','background_spiritual'].map((key,i)=>({
    id:id(key),key,type:row.requestType,workerType:'image',dependsOn:i?id('background_original'):null,input:stageInput}))};
  }
  if(row.requestType===backgroundPixelType){
   const v2=row.schemaVersion===backgroundPixelStageSchema;
   const stages=v2?[['background_original','image',null],['background_spiritual','image','background_original'],
     ['background_pixel_generate','image','background_original'],['background_pixel_postprocess','postprocess','background_pixel_generate']]:
    [['background_cinematic_source','image',null],['background_pixel_generate','image','background_cinematic_source'],['background_pixel_postprocess','postprocess','background_pixel_generate']];
   const id=key=>'workflow.task.'+sha(canonical([row.officialRequestId,key]));
   const stageInput=v2?{...input,sourceSceneSha256:row.payload.sourceSceneSha256??null,
    ...(Object.hasOwn(row.payload,'spiritualRequirements')?{spiritualRequirements:row.payload.spiritualRequirements}:{})}:input;
   return {payload,tasks:stages.map(([key,workerType,depends])=>({id:id(key),key,type:row.requestType,workerType,
    dependsOn:depends?id(depends):null,input:stageInput}))};
  }

  return {payload,tasks:[{id:'workflow.task.'+sha(canonical([row.officialRequestId,cfg.key])),
   key:cfg.key,type:row.requestType,workerType:cfg.worker,dependsOn:null,input}]};
 }
 if(row.requestType===cinematicPlaybackType){
  const {sequenceId,expectedRevision,playback}=row.payload;
  return {payload,tasks:[{id:'workflow.task.'+sha(canonical([row.officialRequestId,cinematicPlaybackTask])),
   key:cinematicPlaybackTask,type:cinematicPlaybackType,workerType:'file',dependsOn:null,input:{sequenceId,expectedRevision,playback}}]};
 }
 if(row.requestType===cinematicSequenceType){
  const {sourceSha256,motionPrompt,playback,title,fps,steps,frameCount,seed}=row.payload;
  const settings=frameCount===undefined?{}:{fps,steps,frameCount,...(seed===undefined?{}:{seed})};
  return {payload,tasks:[{id:'workflow.task.'+sha(canonical([row.officialRequestId,cinematicSequenceTask])),
   key:cinematicSequenceTask,type:cinematicSequenceTaskType,workerType:'animation',dependsOn:null,input:{sourceSha256,motionPrompt,playback:playback??{...nativeCinematicPlayback(row.payload.schemaVersion),...(frameCount===undefined?{}:{durationFrames:frameCount})},...settings,...(title===undefined?{}:{title})}}]};
 }
 if(row.requestType===cinematicType){
  const {sourceSha256,motionPrompt}=row.payload;
  return {payload,tasks:[{id:'workflow.task.'+sha(canonical([row.officialRequestId,cinematicTask])),
   key:cinematicTask,type:cinematicTaskType,workerType:'animation',dependsOn:null,input:{sourceSha256,motionPrompt}}]};
 }
 if(propTypes.includes(row.requestType))return {payload,tasks:buildPropGeneratePlan(row,{splitScales:splitPropScales,replaceScales:replacePropScales})};
 if(row.requestType===propImageType)return {payload,tasks:[{
  id:'workflow.task.'+sha(canonical([row.officialRequestId,propImageKey])),key:propImageKey,type:propImageType,
  workerType:'image',dependsOn:null,input:JSON.parse(payload),
 }]};
 if([npcAnimationRegenerateType,npcAnimationGenerateType].includes(row.requestType)){
  const {npcId,motionSelection}=row.payload,tasks=[];
  const id=key=>'workflow.task.'+sha(canonical([row.officialRequestId,key]));
  for(const {presetId,posePreset,assetSetSha256} of motionSelection)for(const source of animationSources(row.payload))for(const direction of directions){
   const suffix='motion_'+motionSelectionSlot(animationSourceSlot(presetId,source))+'_'+direction;
   const animation='animation_'+suffix,frames='frames_'+suffix;
   const item=animationForPreset(row.payload,presetId,source);
   const input={npcId,direction,motion:presetId,posePreset,assetSetSha256,...(item?{animation:item}:{})};
   tasks.push({id:id(animation),key:animation,type:'npc.animation-native-png',workerType:'animation',dependsOn:null,
    input:{...input,output:'native-png'}});
   if(row.payload.schemaVersion===npcAnimationFinalSchema){
    const upscale='npc_upscale_'+suffix,finish='npc_finish_'+suffix;
    tasks.push({id:id(upscale),key:upscale,type:'npc.animation-render-upscale',workerType:'postprocess',dependsOn:id(animation),
     input:{...input,stage:'upscale'}});
    tasks.push({id:id(finish),key:finish,type:'npc.animation-render-finish',workerType:'postprocess',dependsOn:id(upscale),
     input:{...input,stage:'finish'}});
   }else if(!item)tasks.push({id:id(frames),key:frames,type:'npc.frames-postprocess',workerType:'postprocess',dependsOn:id(animation),
     input:{...input,input:'native-png'}});
  }
  return {payload,tasks};
 }
 if(row.requestType===motionFbxType)return {payload,tasks:[buildMotionFbxTask(row.officialRequestId,row.payload)]};
 if(row.requestType===motion2DRequestType)return {payload,tasks:buildMotion2DTasks(row)};
 if(row.requestType===audioDeleteType){
  const {officialRequestId}=row.payload;
  ensure(officialRequestId!==row.officialRequestId,'NGS_AUDIO_DELETE_PAYLOAD_INVALID');
  const task={id:'workflow.task.'+sha(canonical([row.officialRequestId,audioDeleteTaskKey])),key:audioDeleteTaskKey,
   type:audioDeleteType,workerType:'file',dependsOn:null,input:{officialRequestId,
    target:{type:'directory',path:'canonical-files/binari/audio/'+officialRequestId}}};
  return {payload,tasks:[task]};
 }
 if(row.requestType===audioSeparateType){
  const {sourceOfficialRequestId,sourceSha256}=row.payload;
  ensure(sourceOfficialRequestId!==row.officialRequestId,'NGS_AUDIO_SEPARATE_PAYLOAD_INVALID');
  const task={id:'workflow.task.'+sha(canonical([row.officialRequestId,audioSeparateTaskKey])),key:audioSeparateTaskKey,
   type:audioSeparateType,workerType:'audio',dependsOn:null,input:{sourceOfficialRequestId,sourceSha256}};
  return {payload,tasks:[task]};
 }
 if(ttsTypes.includes(row.requestType))return buildTtsPlan(row,payload,{historicalVoice:isRetiredTtsVoice(row)});
 if(row.requestType===audioEffectType){
  const task={id:'workflow.task.'+sha(canonical([row.officialRequestId,audioEffectTask])),key:audioEffectTask,
    type:audioEffectType,workerType:'audio',dependsOn:null,input:{durationSeconds:row.payload.durationSeconds}};
  const trim={id:'workflow.task.'+sha(canonical([row.officialRequestId,audioEffectTrimTask])),key:audioEffectTrimTask,
   type:audioEffectTrimType,workerType:'postprocess',dependsOn:task.id,input:{profile:'edge-silence-v1'}};
  return {payload,tasks:trimEffect?[task,trim]:[task]};
 }
 if(row.requestType===audioRequestType){
  const {kind,conceptId}=row.payload;
  const task={id:'workflow.task.'+sha(canonical([row.officialRequestId,audioTaskKey])),key:audioTaskKey,
    type:audioRequestType,workerType:'audio',dependsOn:null,input:{kind,conceptId}};
  return {payload,tasks:[task]};
 }
 if(row.requestType===npcPlanningAddType){
  const {npcId,categoryId}=row.payload;
  const task={id:'workflow.task.'+sha(canonical([row.officialRequestId,npcPlanningAddTaskKey])),
    key:npcPlanningAddTaskKey,type:npcPlanningAddType,workerType:'document',dependsOn:null,input:{npcId,categoryId}};
  return {payload,tasks:[task]};
 }
 if(row.requestType===npcPlanningUpdateType){
  const {npcId,role}=row.payload;
  const task={id:'workflow.task.'+sha(canonical([row.officialRequestId,npcPlanningUpdateTaskKey])),
    key:npcPlanningUpdateTaskKey,type:npcPlanningUpdateType,workerType:'document',dependsOn:null,input:{npcId,role}};
  return {payload,tasks:[task]};
 }
 if(row.requestType===conceptCategoryRequestType){
  const {categoryId,operation}=row.payload;
  if(operation==='update')return {payload,tasks:markdownTasks(row.officialRequestId,'concept.category-generate',{categoryId})};
  const id=key=>'workflow.task.'+sha(canonical([row.officialRequestId,key]));
  if(operation==='copy'){
   ensure(categoryId!==row.officialRequestId,'NGS_CONCEPT_CATEGORY_PAYLOAD_INVALID');
   return {payload,tasks:[{id:id('category_copy'),key:'category_copy',type:'concept.category-copy',workerType:'file',dependsOn:null,input:{categoryId}}]};
  }
  const tasks=[];
  if(operation==='replace'||operation==='remove')tasks.push({id:id('category_delete'),key:'category_delete',
   type:'concept.category-delete',workerType:'file',dependsOn:null,input:{categoryId}});
  if(operation!=='remove')tasks.push({id:id('category_generate'),key:'category_generate',
   type:'concept.category-generate',workerType:'document',dependsOn:operation==='replace'?id('category_delete'):null,input:{categoryId}});
  return {payload,tasks};
 }
 // Legacy combat envelopes requested an unsupported dedicated portrait workflow.
 // Selected v1 continues to use the original historical idle-portrait graph.
 const basic=isBasicSchema(row.schemaVersion);
 if(!basic&&row.payload.includeCombat)throw Error('WORKFLOW_COMBAT_NOT_SUPPORTED');
 const npcId=row.payload.character.npcId,replace=isReplaceSchema(row.schemaVersion);
 const selected=isSelectionSchema(row.schemaVersion),poseSelection=isPoseSelectionSchema(row.schemaVersion);
 // v2 always uses the canonical pixel appearance chain; the optional graph
 // setting exists solely for verification of historical persisted plans.
 pixelPortraits=poseSelection||pixelPortraits;
 const motions=basic?[]:selected?row.payload.motionSelection.map(({presetId,posePreset,assetSetSha256})=>(
  {motion:presetId,key:'motion_'+motionSelectionSlot(presetId),posePreset,assetSetSha256}
 )):['walk','run'].map(motion=>({motion,key:motion}));
 const required=new Set(['idle',...(basic&&row.payload.includeCombat?['combat']:poseSelection?motions.map(motion=>motion.posePreset):[])]);
 const poses=motionSelectionPoses.filter(pose=>required.has(pose));
 const tasks=[],ids=new Map();
 const add=(key,type,workerType,dep,extra={},additional=[])=>{
  const predecessors=dep===null?additional:[dep,...additional];
  ensure((dep!==null||additional.length===0)&&predecessors.length<=5&&
   new Set(predecessors).size===predecessors.length&&predecessors.every(k=>k!==key&&ids.has(k)),'WORKFLOW_DEPENDENCY_INVALID');
  const id='workflow.task.'+sha(canonical([row.officialRequestId,key]));
  ids.set(key,id);
  tasks.push({id,key,type,workerType,dependsOn:dep===null?null:ids.get(dep),...(additional.length?{additionalDependencies:additional.map(k=>ids.get(k))}:{}),input:{npcId,...extra}});
 };
 if(replace)add('delete','npc.delete-folder','file',null,{scope:'exact-npc-folder',preserveRequestHistory:true,noOldDataReuse:true});
 add('preset','npc.preset','document',replace?'delete':null,{mode:replace?'fresh-replacement':'new',noOldDataReuse:true});
 add('planning_overview','npc.plan-overview','document','preset');
 add('planning_portrait_art','npc.plan-portrait-art','document','planning_overview');
 add('planning_representative','npc.plan-representative','document','planning_portrait_art');
 add('portrait_representative','npc.portrait-representative','image','planning_representative');
 if(isRepresentativeOnlySchema(row.schemaVersion))return {payload,tasks};
 for(const pose of poses){
  const lane=motionPoseRegistry[pose],pixel='portrait_pixel_'+pose+'_reference';
  add(lane.planKey,lane.planType,'document','planning_representative');
  add(lane.referenceKey,lane.referenceType,'image',lane.planKey,!basic&&pixelPortraits?{imageStyle:pixelImageStyle}:{},multiDependencies?['portrait_representative']:[]);
  if(!basic&&pixelPortraits)add(pixel,portraitPixelTaskType,'postprocess',lane.referenceKey,{posePreset:pose,direction:null});
 }
 if(basic)return {payload,tasks};
 for(const direction of directions){
  const appearance=new Map();
  for(const pose of poses){
   const lane=motionPoseRegistry[pose],portrait=lane.directionPrefix+direction;
   const pixel='portrait_pixel_'+pose+'_'+direction;
   add(portrait,lane.directionType,'image',pixelPortraits?'portrait_pixel_'+pose+'_reference':lane.referenceKey,
       pixelPortraits?{direction,imageStyle:pixelImageStyle}:{direction});
   if(pixelPortraits)add(pixel,portraitPixelTaskType,'postprocess',portrait,{posePreset:pose,direction});
   appearance.set(pose,poseSelection?pixel:portrait);
  }
  for(const {key,...source} of motions){
   const animation='animation_'+key+'_'+direction;
   const predecessor=appearance.get(poseSelection?source.posePreset:'idle');
   ensure(predecessor,'WORKFLOW_POSE_STAGE_REQUIRED');
   add(animation,'npc.animation-native-png','animation',predecessor,{direction,...source,output:'native-png'});
   add('frames_'+key+'_'+direction,'npc.frames-postprocess','postprocess',animation,{direction,...source,input:'native-png'});
  }
 }
 return {payload,tasks};
}

export function migrateWorkflowRetryCount(db){
 db.exec('BEGIN IMMEDIATE');
 try{
  const columns=db.prepare("PRAGMA table_info(workflow_tasks)").all();
  if(!columns.some(c=>c.name==='retry_count'))db.exec(`ALTER TABLE workflow_tasks ADD COLUMN ${RETRY_COUNT_COLUMN}`);
  db.exec('COMMIT');
 }catch(e){db.exec('ROLLBACK');throw e;}
}

// For NPC portrait inputs only: populated atomically while reading, reset
// before rendering. NULL deliberately gives no authority to classify a loss.
export function migrateNpcPortraitReadOwner(db){
 db.exec('BEGIN IMMEDIATE');
 try{
  const columns=db.prepare('PRAGMA table_info(workflow_tasks)').all();
  if(!columns.some(c=>c.name==='portrait_read_owner_pid'))
   db.exec(`ALTER TABLE workflow_tasks ADD COLUMN ${PORTRAIT_READ_OWNER_COLUMN}`);
  db.exec('COMMIT');
 }catch(e){db.exec('ROLLBACK');throw e;}
}

// A legal worker transition cannot make this exact graph runnable again. In
// particular, a running claim is never inferred to have failed, and a failed
// task below the cap is still live even while its retry cooldown is in effect.
function restoreStoredPlan(run,{multiDependencies=false,splitPropScales=true,replacePropScales=splitPropScales,trimEffect=true,legacyBackgroundBatch=false,historicalV2vGraph=false,historicalPropAtlas=false,historicalRegenerationOriginal=false}={}){
 try{
  const plan=buildPlan({officialRequestId:run.official_request_id,projectId:run.project_id,
   requestType:run.request_type,schemaVersion:run.schema_version,payload:JSON.parse(run.payload),
   payloadSha256:run.payload_sha256,status:'registered',registeredAt:run.registered_at},{multiDependencies,splitPropScales,replacePropScales,trimEffect,legacyBackgroundBatch,historicalV2vGraph,historicalPropAtlas,historicalRegenerationOriginal,historical:true});
  return plan.payload===run.payload?plan:null;
 }catch{return null;}
}
const exhausted=row=>row?.status==='failed'&&row.retry_count===(row.retry_limit??WORKFLOW_TASK_MAX_RETRIES);
const exactStoredTask=(row,task)=>row&&row.task_id===task.id&&row.task_key===task.key&&
 row.task_type===task.type&&row.worker_type===task.workerType&&row.task_input===canonical(task.input)&&
 row.depends_on_task_id===task.dependsOn&&ADDITIONAL_DEPENDENCY_COLUMNS.every((column,i)=>
  (row[column]??null)===(task.additionalDependencies?.[i]??null));

function hasExhaustedRegenerationGraph(run,readTasks){
 const legacyPlan=restoreStoredPlan(run);
 if(!legacyPlan)return false;
 const rows=readTasks.all(run.official_request_id,legacyPlan.tasks.length+1);
 if(rows.length!==legacyPlan.tasks.length)return false;
 const plan=rows.some(row=>row.depends_on_task_id_2!==null&&row.depends_on_task_id_2!==undefined)?
  restoreStoredPlan(run,{multiDependencies:true}):legacyPlan;
 if(!plan)return false;
 const byId=new Map(rows.map(row=>[row.task_id,row]));
 if(!rows.some(exhausted))return false;
 const blocked=new Set();
 return plan.tasks.every(task=>{
  const row=byId.get(task.id);
  if(!exactStoredTask(row,task))return false;
  if(exhausted(row)||row.status==='pending'&&[task.dependsOn,...(task.additionalDependencies??[])].some(id=>blocked.has(id)||exhausted(byId.get(id)))){
   blocked.add(task.id);return true;
  }
  return row.status==='completed';
 });
}

function hasExhaustedSingleTask(run,readTasks){
 const plan=restoreStoredPlan(run,{trimEffect:false});
 if(!plan||plan.tasks.length!==1)return false;
 const rows=readTasks.all(run.official_request_id,2);
 return rows.length===1&&exactStoredTask(rows[0],plan.tasks[0])&&
  exhausted(rows[0])&&rows[0].result_ref===null;
}

function mapStageProof(row){
 try{return typeof row?.map_part_json==='string'&&canonical(JSON.parse(row.map_part_json))===row.map_part_json&&
  row.result_ref==='workflow.map-stage.'+sha(row.map_part_json);}catch{return false;}
}
function hasExhaustedMapGraph(run,readTasks){
 if(!mapSchemas.slice(2).includes(run.schema_version))return hasExhaustedSingleTask(run,readTasks);
 const plan=restoreStoredPlan(run),rows=readTasks.all(run.official_request_id,5);
 if(!plan||rows.length!==plan.tasks.length||!rows.some(exhausted))return false;
 let blocked=false;
 return plan.tasks.every((task,i)=>{
  const row=rows.find(r=>exactStoredTask(r,task));
  if(!row)return false;
  if(blocked)return row.status==='pending'&&row.result_ref===null&&row.map_part_json===null;
  if(exhausted(row)&&row.result_ref===null&&row.map_part_json===null){blocked=true;return true;}
  return i<plan.tasks.length-1&&row.status==='completed'&&mapStageProof(row);
 });
}

function hasExhaustedPropGraph(run,readTasks){
 const rows=readTasks.all(run.official_request_id,propCompletionLimit);
 const plan=restoreStoredPlan(run,{splitPropScales:rows.some(row=>isPropScaleKey(row.task_key)),
  replacePropScales:rows.some(row=>row.task_key===propKeys.publish&&row.task_type===propScaleReplacePublish)});
 if(!plan)return false;
 if(rows.length!==plan.tasks.length||!rows.some(exhausted))return false;
 const byId=new Map(rows.map(row=>[row.task_id,row])),blocked=new Set();
 return plan.tasks.every(task=>{
  const row=byId.get(task.id);
  if(!exactPropTask(row,task))return false;
  const blockedParent=[task.dependsOn,...(task.additionalDependencies??[])].some(id=>blocked.has(id));
  if(row.status==='completed')return !blockedParent&&isPropRef(task.key,row.result_ref);
  if(row.result_ref!==null||!(exhausted(row)||row.status==='pending'&&blockedParent))return false;
  blocked.add(row.task_id);return true;
 });
}

// Only these families opt in. In particular, failed audio.generate tasks
// continue to use their existing status behavior.
function backgroundAnimationRows(run,plan,rows){
 if(!plan||rows.length!==plan.tasks.length)return null;
 const result=[];
 for(const task of plan.tasks){
  const row=rows.find(r=>exactStoredTask(r,task));if(!row)return null;
  const stage=task.input.stage??'publish';
  const officialRequestId='request.official.'+sha(canonical([run.official_request_id,backgroundAnimationKeys[task.input.variant]]));
  const resultRef=stage==='publish'?cinematicSequenceResultRef(officialRequestId):null;
  result.push({row,task,stage,resultRef,officialRequestId,sourceSha256:task.input.sourceSha256,playback:task.input.playback,
   group:{requestId:run.official_request_id,variant:task.input.variant,backgroundSha256:task.input.backgroundSha256}});
 }
 return result;
}
const backgroundStageProof=({row,stage,resultRef})=>stage==='publish'?row.result_ref===resultRef:
 /^background\.transient\.[a-f0-9]{64}$/u.test(row.result_ref??'');
function hasExhaustedPortraitGraph(run,readTasks){
 const plan=restoreStoredPlan(run);
 if(!plan)return false;
 const rows=readTasks.all(run.official_request_id,plan.tasks.length+1),map=new Map(rows.map(t=>[t.task_id,t]));
 if(rows.length!==plan.tasks.length||!rows.some(exhausted))return false;
 const blocked=new Set();
 return plan.tasks.every(task=>{
  const row=map.get(task.id);
  if(!exactStoredTask(row,task))return false;
  if(exhausted(row)||row.status==='pending'&&[task.dependsOn,...(task.additionalDependencies??[])].some(id=>blocked.has(id))){blocked.add(task.id);return true;}
  return row.status==='completed';
 });
}
// Finalize only an exact persisted graph with no live work left. An
// exhausted stage blocks pending descendants, but independent branches must
// finish and publication evidence must not be contradicted.
function hasExhaustedNpcWorkflow(run,readTasks){
 const single=restoreStoredPlan(run);
 if(!single)return false;
 const rows=readTasks.all(run.official_request_id,single.tasks.length+1);
 if(rows.length!==single.tasks.length||!rows.some(exhausted))return false;
 const hasAdditional=rows.some(row=>ADDITIONAL_DEPENDENCY_COLUMNS.some(key=>row[key]!=null));
 const plan=hasAdditional?restoreStoredPlan(run,{multiDependencies:true}):single;
 if(!plan)return false;
 const byId=new Map(rows.map(row=>[row.task_id,row])),blocked=new Set();
 return plan.tasks.every(task=>{
  const row=byId.get(task.id);
  if(!exactStoredTask(row,task)||row.save_started_at!=null)return false;
  const parentBlocked=[task.dependsOn,...(task.additionalDependencies??[])].some(id=>blocked.has(id));
  if(row.status==='completed')return !parentBlocked;
  if(row.result_ref!==null||!(exhausted(row)||row.status==='pending'&&parentBlocked))return false;
  blocked.add(task.id);return true;
 });
}
const failurePolicies=new Map([
 ...cardTypes.filter(t=>t!==conceptCategoryRequestType).map(t=>[t,hasExhaustedRegenerationGraph]),
 ['npc.workflow',hasExhaustedNpcWorkflow],
 [layerImageType,hasExhaustedSingleTask],
 [adaptiveLayerType,hasExhaustedPortraitGraph],
 ...layerPublicTypes.map(type=>[type,hasExhaustedPortraitGraph]),
 [npcI2vType,hasExhaustedSingleTask],
 [redrawType,hasExhaustedSingleTask],
 [spriteType,hasExhaustedPortraitGraph],
 [spriteUpscaleType,hasExhaustedPortraitGraph],
 [backgroundPixelType,hasExhaustedPortraitGraph],
 [backgroundVisionType,hasExhaustedPortraitGraph],
 [eightType,hasExhaustedPortraitGraph],
 [directionRepairType,hasExhaustedPortraitGraph],
 [namedPortraitType,hasExhaustedPortraitGraph],
 [designType,hasExhaustedPortraitGraph],
 [npcAnimationRegenerateType,hasExhaustedRegenerationGraph],
 [npcAnimationGenerateType,hasExhaustedRegenerationGraph],
 ...npcScaleTypes.map(type=>[type,hasExhaustedRegenerationGraph]),
 [audioSeparateType,hasExhaustedSingleTask],
 ...ttsTypes.map(type=>[type,hasExhaustedSingleTask]),
 [audioEffectType,(run,readTasks)=>hasExhaustedRegenerationGraph(run,readTasks)||hasExhaustedSingleTask(run,readTasks)],
 [propImageType,hasExhaustedSingleTask],
 [cinematicType,hasExhaustedSingleTask],
 [cinematicSequenceType,hasExhaustedSingleTask],
 [cinematicPlaybackType,hasExhaustedSingleTask],
 [fileDeleteType,hasExhaustedSingleTask],
 [motionFbxType,hasExhaustedSingleTask],
 [fileUpdateType,(run,readTasks)=>hasExhaustedSingleTask(run,readTasks)||hasExhaustedRegenerationGraph(run,readTasks)],
 [titleType,hasExhaustedSingleTask],
 ...storyTypes.map(type=>[type,hasExhaustedSingleTask]),
 ...actorTypes.map(type=>[type,hasExhaustedSingleTask]),
 ...mapTypes.map(type=>[type,hasExhaustedMapGraph]),
 ...assemblyTypes.map(type=>[type,hasExhaustedSingleTask]),
 ...extraCinematicTypes.filter(type=>type!==backgroundPixelType&&type!==backgroundVisionType).map(type=>[type,hasExhaustedSingleTask]),
 [backgroundAnimationType,(run,readTasks)=>{
  const outputs=backgroundAnimationRows(run,restoreStoredPlan(run),readTasks.all(run.official_request_id,8));
  if(!outputs||!outputs.some(o=>exhausted(o.row)))return false;
  const blocked=new Set();
  return outputs.every(o=>{
   const {row,task}=o;
   if(row.status==='completed')return backgroundStageProof(o)&&!blocked.has(task.dependsOn);
   if(row.result_ref!==null||!(exhausted(row)||row.status==='pending'&&blocked.has(task.dependsOn)))return false;
   blocked.add(task.id);return true;
  });
 }],
 ...propTypes.map(type=>[type,hasExhaustedPropGraph]),
]);

export class PlannerStore{
 #propImageEnabled;
 #propGenerateEnabled;
 #propGenerateMotionEnabled;
 #propAnimationEnabled;
 #readPropPublication;
 #propMutationsEnabled;
 #cinematicEnabled;
 #readCinematicPublication;
 #cardRoot;
 #multiDependencies;
 #backgroundLayerPorts;
 #adaptiveBackgroundResult;
 constructor(path,{propImageEnabled=false,propGenerateEnabled=false,propGenerateMotionEnabled=false,propAnimationEnabled=propGenerateMotionEnabled,propMutationsEnabled=false,readPropPublication,cinematicEnabled=false,readCinematicPublication,multiDependencies=false,backgroundLayerPorts,adaptiveBackgroundResult,cardPublicationRoot=cardRoot()}={}){
  if(propGenerateEnabled===true&&typeof readPropPublication!=='function')throw Error(propGenerateUnavailable);
  this.#propGenerateEnabled=propGenerateEnabled===true;
  this.#propGenerateMotionEnabled=propGenerateMotionEnabled===true;
  this.#propAnimationEnabled=propAnimationEnabled===true;
  this.#readPropPublication=readPropPublication;
  this.#propMutationsEnabled=propMutationsEnabled===true;
  this.#propImageEnabled=propImageEnabled===true;
  this.#cinematicEnabled=cinematicEnabled===true;
  this.#readCinematicPublication=readCinematicPublication;
  this.#cardRoot=cardPublicationRoot;
  this.#multiDependencies=multiDependencies===true;
  this.#adaptiveBackgroundResult=typeof adaptiveBackgroundResult==='function'?adaptiveBackgroundResult:null;
  this.#backgroundLayerPorts=backgroundLayerPorts&&['pinParent','readPublication','publishSet'].every(k=>typeof backgroundLayerPorts[k]==='function')?backgroundLayerPorts:null;
  this.db=new DatabaseSync(path);
  const names=this.db.prepare("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").all();
  if(names.some(({name})=>!['workflow_runs','workflow_tasks'].includes(name))){this.db.close();throw Error('WORKFLOW_DATABASE_NOT_DEDICATED');}
  this.db.exec(`PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000;
  CREATE TABLE IF NOT EXISTS workflow_runs(
    official_request_id TEXT PRIMARY KEY NOT NULL, project_id TEXT NOT NULL,
    request_type TEXT NOT NULL, schema_version TEXT NOT NULL, payload TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL, registered_at INTEGER NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('awaiting_rs','planned','failed','not_claimable')),
    updated_at INTEGER NOT NULL, reason TEXT
  ) STRICT;
  ${createWorkflowTasksSql};`);
  try{migrateWorkflowRetryCount(this.db);migrateWorkflowAudioTask(this.db);migrateNpcPortraitReadOwner(this.db);migrateWorkflowRetryPolicy(this.db);migrateWorkflowDependencies(this.db);migrateWorkflowSaveStage(this.db);migrateWorkflowUpscaleLane(this.db);}catch(e){this.db.close();throw e;}
 }
 stage(row){
  const persistedRetired=(isRetiredTtsVoice(row)||retiredNpcPlanningTypes.includes(row.requestType))&&this.db.prepare('SELECT 1 FROM workflow_runs WHERE official_request_id=?').get(row.officialRequestId);
  const payload=checkRow(row,{historical:Boolean(persistedRetired)});
  if(row.requestType===adaptiveLayerType&&!this.#adaptiveBackgroundResult)throw Error(layerUnavailable);
  if(layerTypes.includes(row.requestType)&&!this.#backgroundLayerPorts)throw Error(layerUnavailable);
  if(propTypes.includes(row.requestType)){
   if(!this.#propGenerateEnabled)throw Error(propGenerateUnavailable);
   if(row.requestType!==propGenerateType&&!this.#propMutationsEnabled)throw Error(propMutationUnavailable);
   if((row.requestType===propAnimationType?!this.#propAnimationEnabled:row.payload.motion==='subtle'&&!this.#propGenerateMotionEnabled))throw Error(propGenerateMotionUnavailable);
  }
  if(row.requestType===propImageType&&!this.#propImageEnabled)throw Error(propImageUnavailable);
  if(allCinematicTypes.includes(row.requestType)&&!this.#cinematicEnabled)throw Error(cinematicUnavailable);
  this.db.exec('BEGIN IMMEDIATE');
  try{
   const prior=this.db.prepare('SELECT * FROM workflow_runs WHERE official_request_id=?').get(row.officialRequestId);
   if(prior){
    // A registered-feed replay cannot replace or regenerate an already persisted DAG.
    ensure(prior.project_id===row.projectId&&prior.request_type===row.requestType&&prior.schema_version===row.schemaVersion&&
      prior.payload===payload&&prior.payload_sha256===row.payloadSha256&&prior.registered_at===row.registeredAt,'WORKFLOW_REPLAY_CHANGED');
   }else{
    if(retiredSix(row.requestType,row.schemaVersion))throw Error(retiredSixReason);
    if(row.requestType===namedPortraitType)throw Error(retiredNamedReason);
    if(row.requestType===propRegenerateType)throw Error(propRegenerateRetired);
    if(row.requestType===conceptCategoryRequestType&&row.payload.operation==='replace')throw Error('NGS_CONCEPT_CATEGORY_PAYLOAD_INVALID');
    const plan=materializePlan(row,payload,true,this.#multiDependencies);
    this.db.prepare("INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,'awaiting_rs',?,?)")
     .run(row.officialRequestId,row.projectId,row.requestType,row.schemaVersion,plan.payload,row.payloadSha256,row.registeredAt,Date.now(),null);
    const stmt=this.db.prepare(`INSERT INTO workflow_tasks(task_id,official_request_id,task_key,task_type,worker_type,task_input,depends_on_task_id,updated_at,retry_limit,${ADDITIONAL_DEPENDENCY_COLUMNS.join(',')}) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)`);
    for(const task of plan.tasks)stmt.run(task.id,row.officialRequestId,task.key,task.type,task.workerType,canonical(task.input),task.dependsOn,Date.now(),
     ['image','document'].includes(task.workerType)?FAST_RETRY_LIMIT:WORKFLOW_TASK_MAX_RETRIES,
     ...ADDITIONAL_DEPENDENCY_COLUMNS.map((_,i)=>task.additionalDependencies?.[i]??null));
   }
   this.db.exec('COMMIT');return prior===undefined;
  }catch(e){this.db.exec('ROLLBACK');throw e;}
 }
 #propSql(type,payload){
  // Only fixed column identifiers and compile-time request types are passed.
  const known=propTypes.map(t=>"'"+t+"'").join(',');
  const motion="(("+type+"='"+propAnimationType+"' AND "+Number(this.#propAnimationEnabled)+"=1) OR ("+
   type+"<>'"+propAnimationType+"' AND ("+Number(this.#propGenerateMotionEnabled)+"=1 OR json_extract("+payload+",'$.motion') IS NOT 'subtle')))";
  return "("+type+" NOT IN ("+known+") OR ("+Number(this.#propGenerateEnabled)+"=1 AND ("+
   Number(this.#propMutationsEnabled)+"=1 OR "+type+"='"+propGenerateType+"') AND ("+
   motion+")))";
 }
 pending(){return this.db.prepare( `SELECT official_request_id FROM workflow_runs WHERE state='awaiting_rs' AND request_type NOT IN (${retiredNpcPlanningSql}) AND request_type<>'${propRegenerateType}' AND request_type<>'npc.portrait.add' AND (?=1 OR request_type<>?) AND (?=1 OR request_type NOT IN (${allCinematicTypes.map(()=>'?').join(',')})) AND
   ${this.#propSql('request_type','payload')} ORDER BY registered_at,official_request_id`)
  .all(Number(this.#propImageEnabled),propImageType,Number(this.#cinematicEnabled),...allCinematicTypes);}
 acknowledge(id){return this.db.prepare("UPDATE workflow_runs SET state='planned',updated_at=? WHERE official_request_id=? AND state='awaiting_rs'").run(Date.now(),id).changes;}
 conflict(id){this.db.prepare("UPDATE workflow_runs SET state='not_claimable',updated_at=?,reason='WORKFLOW_RS_STATUS_CONFLICT' WHERE official_request_id=? AND state='awaiting_rs'").run(Date.now(),id);}
 async advanceBackgroundLayers(rs){
  if(!this.#backgroundLayerPorts)return {completed:0,failed:0,errors:0};
  const parents=this.db.prepare(`SELECT * FROM workflow_runs WHERE state='planned' AND reason IS NULL
    AND request_type IN (?,?) AND NOT EXISTS (SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id) ORDER BY registered_at,official_request_id LIMIT 8`).all(...layerPublicTypes);
  const child=this.db.prepare("SELECT * FROM workflow_runs WHERE official_request_id=?"),
   tasks=this.db.prepare("SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2");
  let completed=0,failed=0,errors=0;
  for(const parent of parents){
   try{
    const outcome=await coordinateBackgroundLayers({parent,rs,ports:this.#backgroundLayerPorts,
     readChild:id=>{const run=child.get(id);return run?[run,tasks.all(id)]:null;}});
    const status=outcome.state;
    if(!['completed','failed'].includes(status))continue;
    const id=parent.official_request_id,ack=await rs.call('request_update_status',{officialRequestId:id,status});
    ensure(exact(ack,['officialRequestId','status'])&&ack.officialRequestId===id&&ack.status===status,'WORKFLOW_RS_ACK_INVALID');
    if(status==='completed')completed+=this.terminalAcknowledged(id);
    else failed+=this.db.prepare(`UPDATE workflow_runs SET state='failed',reason='BACKGROUND_LAYER_CHILD_FAILED',updated_at=?
     WHERE official_request_id=? AND request_type=? AND state='planned' AND reason IS NULL`).run(Date.now(),id,parent.request_type).changes;
   }catch{errors++;}
  }
  return {completed,failed,errors};
 }
 terminalReady(){
  const result=[];
  this.db.exec('BEGIN');
  try{
   const candidates=this.db.prepare(`SELECT r.official_request_id,r.request_type,r.schema_version,r.project_id,r.payload,r.payload_sha256,r.registered_at
    FROM workflow_runs r
    WHERE r.state='planned' AND r.reason IS NULL
      AND EXISTS (SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id)
      AND NOT EXISTS (SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id AND t.status<>'completed')
    ORDER BY r.registered_at,r.official_request_id`).all();
   const evidence=this.db.prepare('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT ?');
   for(const row of candidates){
    if(row.project_id===cardProject){
     const plan=restoreStoredPlan(row);if(!plan)continue;
     const rows=evidence.all(row.official_request_id,plan.tasks.length+1),byId=new Map(rows.map(t=>[t.task_id,t]));
     if(rows.length===plan.tasks.length&&plan.tasks.every(t=>exactStoredTask(byId.get(t.id),t)&&verifyCardPublication(this.#cardRoot,{officialRequestId:row.official_request_id,taskId:t.id,resultRef:byId.get(t.id).result_ref})))result.push({official_request_id:row.official_request_id});
     continue;
    }
    if(row.request_type===adaptiveLayerType){
     if(!this.#adaptiveBackgroundResult)continue;
     const plan=restoreStoredPlan(row),payload=JSON.parse(row.payload),graph=buildAdaptivePlan(payload,row.official_request_id);
     const rows=evidence.all(row.official_request_id,5),byId=new Map(rows.map(t=>[t.task_id,t]));
     if(!plan||rows.length!==graph.tasks.length||!graph.tasks.every(t=>{
        const saved=byId.get(t.id),stage=t.input.stage==='publish'?'published':t.input.stage;
        return exactStoredTask(saved,t)&&saved?.result_ref==='ngs-private:background-layer-decompose/'+graph.bundleId+'/'+stage;
      }))continue;
     result.push({official_request_id:row.official_request_id,publication:{family:adaptiveLayerType,officialRequestId:row.official_request_id,bundleId:graph.bundleId}});
     continue;
    }
    if(layerPublicTypes.includes(row.request_type)){
     if(!this.#backgroundLayerPorts)continue;
     const rows=evidence.all(row.official_request_id,12),byId=new Map(rows.map(t=>[t.task_id,t]));
     const payload=JSON.parse(row.payload);
     const legacyBackgroundBatch=payload.depthGroup==='detail-middle-three'&&rows.length===5;
     const images=buildSingleLayerWorkflow(payload,row.official_request_id,'0'.repeat(64),{nearThree:!legacyBackgroundBatch}).tasks;
     const historicalPropAtlas=!rows.some(t=>t.task_type===propAtlasUpscale);
     const historicalRegenerationOriginal=payload.depthGroup==='regenerate-three'&&rows.some(t=>t.task_key==='background_layer_render_0');
     const plan=restoreStoredPlan(row,{legacyBackgroundBatch,historicalPropAtlas,historicalRegenerationOriginal});
     if(!plan||rows.length!==plan.tasks.length)continue;
     const base=backgroundDetailJobs(payload,row.official_request_id,images,{legacyBatch:legacyBackgroundBatch,historicalRegenerationOriginal});
     const jobs=historicalPropAtlas?base:withPropAtlasUpscale(payload,row.official_request_id,base);
     if(!plan.tasks.every(t=>exactStoredTask(byId.get(t.id),t))||
       !(jobs?jobs.every(t=>byId.get(t.id)?.result_ref===t.resultPath):images.every(t=>byId.get(t.id)?.result_ref===t.image.outputPath)))continue;
     result.push({official_request_id:row.official_request_id,
      publication:{family:'background-layer-set',officialRequestId:row.official_request_id,bundleId:images[0].image.bundleId,count:payload.replaceSection||payload.depthGroup==='regenerate-three'&&!historicalRegenerationOriginal?base.length:images.length,revision:(payload.expectedRevision??0)+1}});
     continue;
    }
    if(row.request_type===layerImageType){
     if(!this.#backgroundLayerPorts)continue;
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,2);
     if(!plan||rows.length!==1||!exactStoredTask(rows[0],plan.tasks[0]))continue;
     const p=plan.tasks[0].input,ref=layerManifest(p.bundleId,p.parentId,p.index,p.id);
     if(rows[0].result_ref===ref)result.push({official_request_id:row.official_request_id,
      publication:{family:layerImageType,officialRequestId:row.official_request_id,resultRef:ref}});
     continue;
    }
    if(row.request_type===spriteUpscaleType){
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,2);
     if(!plan||rows.length!==1||!exactStoredTask(rows[0],plan.tasks[0]))continue;
     const p=plan.tasks[0].input,ref=spriteResultRef(p.npcId,row.official_request_id,p.direction,p.sourceVariant);
     if(rows[0].result_ref===ref)result.push({official_request_id:row.official_request_id,
      publication:{family:spriteUpscaleType,officialRequestId:row.official_request_id,resultRef:ref}});
     continue;
    }
    if(row.request_type===spriteType){
     const rows=evidence.all(row.official_request_id,41);
     if(!rows.every(t=>t.status==='completed'))continue;
     const plan=restoreStoredPlan(row,{historicalV2vGraph:!rows.some(r=>r.task_type===spritePrepare)});
     if(!plan)continue;
     const legacy=rows.some(r=>r.task_type===spriteType+'.postprocess');
     const publishedV2v=Object.hasOwn(plan.tasks[0].input,'v2vItemId')&&rows.every(t=>t.status==='completed')&&rows.some(t=>t.task_type===spriteUpscale);
     const tasks=publishedV2v?plan.tasks.map(t=>{
      if(t.type!==spriteFinish)return t;
      const key=spriteKey(t.input.direction,t.input.variant,'upscale');
      return {...t,key,id:'workflow.task.'+sha(canonical([row.official_request_id,key])),type:spriteUpscale,workerType:'upscale'};
     }):legacy?plan.tasks.filter(t=>t.type!==spritePixel).map(t=>{
      if(t.type!==spriteFinish)return t;
      const key=spriteKey(t.input.direction,t.input.variant,'postprocess');
      const id=k=>'workflow.task.'+sha(canonical([row.official_request_id,k]));
      return {...t,key,id:id(key),type:spriteType+'.postprocess',dependsOn:id(spriteKey(t.input.direction,t.input.variant))};
     }):plan.tasks;
     if(rows.length!==tasks.length)continue;
     const keyed=new Map(rows.map(r=>[r.task_id,r]));
     const itemId=JSON.parse(row.payload).replaceItemId??row.official_request_id;
     if(tasks.every(t=>exactStoredTask(keyed.get(t.id),t)&&([spriteTask,spritePixel,spritePrepare,spriteSheet,spriteSheetUpscale].includes(t.type)?/^sprite\.transient\.[a-f0-9]{64}$/u.test(keyed.get(t.id).result_ref):keyed.get(t.id).result_ref===spriteResultRef(t.input.npcId,itemId,t.input.direction,t.input.variant))))
      result.push({official_request_id:row.official_request_id,publication:{family:spriteType,officialRequestId:row.official_request_id,resultRef:spriteResultRef(plan.tasks[0].input.npcId,itemId)}});
     continue;
    }
    if(row.request_type===npcI2vType){
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,2);
     if(!plan||rows.length!==1||!exactStoredTask(rows[0],plan.tasks[0]))continue;
     const resultRef=npcI2vResultRef(plan.tasks[0].input.npcId,row.official_request_id);
     if(rows[0].result_ref===resultRef)result.push({official_request_id:row.official_request_id,publication:{family:npcI2vType,officialRequestId:row.official_request_id,resultRef}});
     continue;
    }
    if([eightType,directionRepairType].includes(row.request_type)){
     const plan=restoreStoredPlan(row);
     if(!plan)continue;
     const rows=evidence.all(row.official_request_id,plan.tasks.length+1);
     const keyed=new Map(rows.map(r=>[r.task_id,r]));
     // Existing six-way runs were persisted before the sibling derivatives.
     // An exact legacy graph is valid; a partially recorded new graph is not.
     let expected=plan.tasks;
     if(row.schema_version===sixExpansionSchema && !rows.some(t=>/[_]sprite_(?:quarter|pixel)_/u.test(t.task_key)))
      expected=expected.filter(t=>!['sprite-quarter','sprite-pixel'].includes(t.input.stage));
     if(rows.length===expected.length&&expected.every(t=>exactStoredTask(keyed.get(t.id),t)&&keyed.get(t.id).result_ref===(t.type===productionType?productionRef(t.input,row.official_request_id):eightRef(t.input))))
      result.push({official_request_id:row.official_request_id});
     continue;
    }
    if(row.request_type===designType){
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,3);
     if(!plan)continue;
     const raw=rows.find(t=>t.task_key===designTask),alpha=rows.find(t=>t.task_key===designAlphaTask);
     const ref=designResultRef(row.official_request_id,plan.tasks[0].input);
     // Retain readback for jobs whose single-stage publication completed before the split.
     const old=rows.length===1&&exactStoredTask(raw,plan.tasks[0])&&raw.result_ref===ref;
     const staged=rows.length===2&&exactStoredTask(raw,plan.tasks[0])&&raw.result_ref===designRawRef(row.official_request_id)&&
        exactStoredTask(alpha,npcDesignPostprocess(row.official_request_id,plan.tasks[0]))&&alpha.result_ref===ref;
     if(old||staged)
      result.push({official_request_id:row.official_request_id,publication:{family:designType,officialRequestId:row.official_request_id,resultRef:ref}});
     continue;
    }
    if(row.request_type===namedPortraitType){
     const plan=restoreStoredPlan(row);
     if(!plan)continue;
     const rows=evidence.all(row.official_request_id,plan.tasks.length+1),byId=new Map(rows.map(q=>[q.task_id,q]));
     if(rows.length===plan.tasks.length&&plan.tasks.every(t=>exactStoredTask(byId.get(t.id),t)&&
        (t.type===productionType?byId.get(t.id).result_ref===productionRef(t.input):
          t.type===namedPortraitType?byId.get(t.id).result_ref===namedPortraitRef(namedPortraitHasWorkerKey(row.schema_version)?{...t.input,key:namedPortraitWorkerKey(t.id)}:t.input):byId.get(t.id).result_ref===null)))
      result.push({official_request_id:row.official_request_id});
     continue;
    }
    if(row.request_type===conceptCategoryRequestType&&JSON.parse(row.payload).operation==='copy'){
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,2);
     if(plan&&rows.length===1&&exactStoredTask(rows[0],plan.tasks[0])&&
        rows[0].result_ref==='binari/concept/'+row.official_request_id+'/metadata.json')result.push({official_request_id:row.official_request_id});
     continue;
    }
    if(storyTypes.includes(row.request_type)){
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,3);
     if(!plan)continue;
     const revised=plan.tasks.length===2,byId=new Map(rows.map(t=>[t.task_id,t]));
     const oldDoc=rows.length===1&&revised&&exactStoredTask(rows[0],{...plan.tasks[0],key:storyTask,id:'workflow.task.'+sha(canonical([row.official_request_id,storyTask]))});
     if(!oldDoc&&(rows.length!==plan.tasks.length||!plan.tasks.every(t=>exactStoredTask(byId.get(t.id),t))||
        revised&&!/^markdown[.]transient[.][a-f0-9]{64}$/.test(byId.get(plan.tasks[0].id).result_ref)))continue;
     const input=plan.tasks[0].input,isCharacter=row.request_type==='character.design',id=storyRequestId(input,row.official_request_id);
     const expectedRef=storyRef(id,isCharacter,storyCharacterParent(input),input.design,row.request_type==='prop.document');
     const resultRef=(oldDoc?rows[0]:byId.get(plan.tasks.at(-1).id)).result_ref;
     if(resultRef===expectedRef||isCharacter&&resultRef==='binari/cinematics/character-designs/'+id+'/metadata.json'||!isCharacter&&row.request_type!=='prop.document'&&[`binari/stories/${id}/metadata.json`,`binari/cinematics/stories/${id}/metadata.json`].includes(resultRef))result.push({official_request_id:row.official_request_id,
      publication:{family:row.request_type,officialRequestId:row.official_request_id,resultRef}});
     continue;
    }
    if(actorTypes.includes(row.request_type)){
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,2);
     if(!plan||rows.length!==1||!exactStoredTask(rows[0],plan.tasks[0]))continue;
     const resultRef=actorRef(plan.tasks[0].input.actorId??row.official_request_id);
     if(rows[0].result_ref===resultRef)result.push({official_request_id:row.official_request_id,
      publication:{family:row.request_type,officialRequestId:row.official_request_id,resultRef}});
     continue;
    }
    if(assemblyTypes.includes(row.request_type)){
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,2);
     if(!plan||rows.length!==1||!exactStoredTask(rows[0],plan.tasks[0]))continue;
     const {assemblyId=row.official_request_id,expectedRevision=0}=plan.tasks[0].input;
     const resultRef=assemblyRef(assemblyId,expectedRevision+1);
     if(rows[0].result_ref===resultRef)result.push({official_request_id:row.official_request_id,
      publication:{family:row.request_type,officialRequestId:row.official_request_id,resultRef}});
     continue;
    }
    if(ttsTypes.includes(row.request_type)){
     const id=row.official_request_id,plan=restoreStoredPlan(row),tasks=evidence.all(id,2);
     if(plan&&tasks.length===1&&exactStoredTask(tasks[0],plan.tasks[0])&&tasks[0].result_ref===ttsRef(id))
      result.push({official_request_id:id});
     continue;
    }
    if(row.request_type===audioEffectType){
     const id=row.official_request_id,rows=evidence.all(id,3);
     const plan=restoreStoredPlan(row,{trimEffect:rows.length===2});
     const generation=rows.find(t=>t.task_key===audioEffectTask),trim=rows.find(t=>t.task_key===audioEffectTrimTask);
     const rawHash=generation?.result_ref?.split('/').at(-1)?.slice(0,-4);
     if(plan&&rows.length===plan.tasks.length&&exactStoredTask(generation,plan.tasks[0])&&
      (rows.length===1?audioEffectRefs(id).includes(generation.result_ref):
       /^[0-9a-f]{64}$/.test(rawHash??'')&&generation.result_ref===audioEffectStageRef(id,rawHash)&&
       exactStoredTask(trim,plan.tasks[1])&&audioEffectRefs(id).includes(trim.result_ref)))result.push({official_request_id:id});
     continue;
    }
    if(row.request_type===titleType){
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,2),resultRef=titleRef(row.official_request_id,1);
     if(plan&&rows.length===1&&exactStoredTask(rows[0],plan.tasks[0])&&rows[0].result_ref===resultRef)result.push({
      official_request_id:row.official_request_id,publication:{family:titleType,officialRequestId:row.official_request_id,resultRef}});
     continue;
    }
    if(row.request_type===redrawType){
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,2);
     if(!plan||rows.length!==1||!exactStoredTask(rows[0],plan.tasks[0]))continue;
     const resultRef=redrawRef(plan.tasks[0].input);
     if(rows[0].result_ref===resultRef)result.push({official_request_id:row.official_request_id,
      publication:{family:redrawType,officialRequestId:row.official_request_id,resultRef}});
     continue;
    }
    if(row.request_type===fileUpdateType){
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,4);
     if(!plan||rows.length!==plan.tasks.length)continue;
     const resultRef=fileUpdateRef(plan.tasks[0].input,row.official_request_id);
     const stored=new Map(rows.map(r=>[r.task_id,r]));
     if(plan.tasks.every((t,i)=>exactStoredTask(stored.get(t.id),t)&&stored.get(t.id).result_ref===
        (i===plan.tasks.length-1?resultRef:spriteFrameRef(row.official_request_id,spriteFrameStages[i]))))
      result.push({official_request_id:row.official_request_id,
      publication:{family:row.request_type,officialRequestId:row.official_request_id,resultRef}});
     continue;
    }
    if(mapTypes.includes(row.request_type)){
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,5);
     if(!plan||rows.length!==plan.tasks.length||!plan.tasks.every((t,i)=>rows.some(r=>
      exactStoredTask(r,t)&&(i===plan.tasks.length-1||mapStageProof(r)))))continue;
     const {mapId=row.official_request_id,expectedRevision=0}=plan.tasks[0].input;
     const resultRef='binari/'+mapRoot+'/'+mapId+'/'+(expectedRevision+1)+'.json';
     if(rows.find(r=>r.task_id===plan.tasks.at(-1).id)?.result_ref===resultRef)result.push({official_request_id:row.official_request_id,
      publication:{family:row.request_type,officialRequestId:row.official_request_id,resultRef}});
     continue;
    }
    if(row.request_type===backgroundAnimationType){
     if(!this.#cinematicEnabled)continue;
     const outputs=backgroundAnimationRows(row,restoreStoredPlan(row),evidence.all(row.official_request_id,8));
     if(outputs&&outputs.every(backgroundStageProof))result.push({official_request_id:row.official_request_id,publication:{
      family:backgroundAnimationType,outputs:outputs.filter(x=>x.stage==='publish').map(({row,task,stage,...out})=>out)}});
     continue;
    }
    if(extraCinematicTypes.includes(row.request_type)){
     if(!this.#cinematicEnabled&&!uiAssetTypes.includes(row.request_type))continue;
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,5);
     if(!plan||rows.length!==plan.tasks.length||!plan.tasks.every(t=>rows.some(r=>exactStoredTask(r,t))))continue;
     const final=plan.tasks.at(-1),resultRef=rows.find(r=>r.task_id===final.id)?.result_ref;
     if(typeof resultRef!=='string')continue;
     if(['cinematic.sequence.upscale','background.animation.upscale'].includes(row.request_type)&&resultRef!==cinematicSequenceResultRef(row.official_request_id))continue;
     // This is only a structural gate. PDS readback below must still prove
     // the exact owner, chapter, request, and saved result before RS completes.
     const storyDirectionParts=/^binari\/stories\/(?:request[.]official[.][a-f0-9]{64}\/)?directions\/(request[.]official[.][a-f0-9]{64})\/metadata[.]json$/u.exec(resultRef);
     const storyDirection=row.request_type===cinematicSourceType&&plan.tasks[0].input.references?.story&&
      storyDirectionParts?.[1]===row.official_request_id;
     if(uiAssetTypes.includes(row.request_type)&&resultRef!==`binari/ui-assets/${row.official_request_id}/manifest.json`||
        [cinematicSourceType,'cinematic.source.crop'].includes(row.request_type)&&!storyDirection&&!/^binari\/cinematics\/sources\/[a-f0-9]{64}\.json$/u.test(resultRef)||
        [backgroundPixelType,backgroundVisionType].includes(row.request_type)&&!/^binari\/cinematics\/backgrounds\/[a-f0-9]{64}\.json$/u.test(resultRef)||
        row.request_type===cinematicArchiveType&&resultRef!=='binari/cinematics/sequence-archive.json'||
        row.request_type===propAnimationRemoveType&&!/^prop\.package\.[a-f0-9]{64}$/u.test(resultRef))continue;
     result.push({official_request_id:row.official_request_id,publication:{
      family:row.request_type,officialRequestId:row.official_request_id,resultRef,...(row.schema_version===backgroundPixelStageSchema?{schemaVersion:row.schema_version}:{}),...plan.tasks[0].input}});
     continue;
    }
    if(row.request_type===cinematicPlaybackType){
     if(!this.#cinematicEnabled)continue;
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,5);
     if(!plan||rows.length!==plan.tasks.length||!plan.tasks.every(t=>rows.some(r=>exactStoredTask(r,t))))continue;
     const resultRef=cinematicPlaybackResultRef(plan.tasks[0].input.sequenceId);
     if(rows[0].result_ref!==resultRef)continue;
     result.push({official_request_id:row.official_request_id,publication:{
      family:'cinematic-playback',officialRequestId:row.official_request_id,resultRef,...plan.tasks[0].input}});
     continue;
    }
    if([cinematicType,cinematicSequenceType].includes(row.request_type)){
     if(!this.#cinematicEnabled)continue;
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,2);
     const sequence=row.request_type===cinematicSequenceType;
     const resultRef=(sequence?cinematicSequenceResultRef:cinematicResultRef)(row.official_request_id);
     if(!plan||rows.length!==1||!exactStoredTask(rows[0],plan.tasks[0])||rows[0].result_ref!==resultRef)continue;
     result.push({official_request_id:row.official_request_id,publication:{
      family:sequence?'cinematic-sequence':'cinematic',officialRequestId:row.official_request_id,resultRef,sourceSha256:plan.tasks[0].input.sourceSha256,
      ...(sequence?{...(row.schema_version==='ngs.cinematic-sequence-generate.v3'?{native81:true}:{}),...(plan.tasks[0].input.frameCount===undefined?{}:{frameCount:plan.tasks[0].input.frameCount,fps:plan.tasks[0].input.fps}),...(plan.tasks[0].input.seed===undefined?{}:{generation:{motionPrompt:plan.tasks[0].input.motionPrompt,steps:plan.tasks[0].input.steps,seed:plan.tasks[0].input.seed}}),playback:plan.tasks[0].input.playback,...(plan.tasks[0].input.title===undefined?{}:{title:plan.tasks[0].input.title})}:{})}});
     continue;
    }
    if(propTypes.includes(row.request_type)){
     if(!this.#propGenerateEnabled||!restoreStoredPlan(row))continue;
     const payload=JSON.parse(row.payload);
     if(row.request_type!==propGenerateType&&!this.#propMutationsEnabled||
        (row.request_type===propAnimationType?!this.#propAnimationEnabled:payload.motion==='subtle'&&!this.#propGenerateMotionEnabled))continue;
     const publication=propCompletionCandidate({officialRequestId:row.official_request_id,projectId:row.project_id,
      requestType:row.request_type,payload,payloadSha256:row.payload_sha256},evidence.all(row.official_request_id,propCompletionLimit));
     if(publication)result.push({official_request_id:row.official_request_id,publication});
     continue;
    }
    if(row.request_type===propImageType){
     if(!this.#propImageEnabled)continue;
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,2);
     if(!plan||rows.length!==1||!exactStoredTask(rows[0],plan.tasks[0])||!validPropImageRef(rows[0].result_ref))continue;
    }
    if(row.request_type===motionFbxType){
     const plan=restoreStoredPlan(row),rows=evidence.all(row.official_request_id,2);
     if(!plan||rows.length!==1||!exactStoredTask(rows[0],plan.tasks[0])||rows[0].result_ref!==motionFbxRef(plan.tasks[0].input))continue;
    }
    if(row.request_type===motion2DRequestType){
     let payload;
     try{
      payload=JSON.parse(row.payload);
      if(payload.schemaVersion!==row.schema_version||validateMotion2D(payload,row.project_id)!==row.payload||
         sha(row.payload)!==row.payload_sha256)continue;
     }catch{continue;}
     if(!hasCompleteMotion2DGraph({officialRequestId:row.official_request_id,payload},evidence.all(row.official_request_id,motion2DCompletionReadLimit)))continue;
    }
    result.push({official_request_id:row.official_request_id});
   }
   this.db.exec('COMMIT');
  }catch(error){this.db.exec('ROLLBACK');throw error;}
  return result;
 }
 async verifyCompletion({publication}){
  if(!publication)return true;
  if(publication.family===adaptiveLayerType){
   try{
    const p=await this.#adaptiveBackgroundResult?.({officialRequestId:publication.officialRequestId});
    return p?.schemaVersion==='ngs.background-layer-decomposition-publication.v1'&&p.status==='published'&&
     p.officialRequestId===publication.officialRequestId&&p.bundleId===publication.bundleId&&
     layerHash(p.sourceSha256)&&layerHash(p.manifestSha256)&&Number.isSafeInteger(p.layerCount)&&
     p.layerCount>=3&&p.layerCount<=26&&p.mismatchedPixels===0;
   }catch{return false;}
  }
  if(publication.family==='background-layer-set'){
   try{const proof=await this.#backgroundLayerPorts?.publishSet({officialRequestId:publication.officialRequestId});
    return proof?.ok===true&&proof.bundleId===publication.bundleId&&proof.count===publication.count&&proof.revision===publication.revision&&layerHash(proof.originalSha256);
   }catch{return false;}
  }
  if(publication.family===layerImageType){
   try{const receipt=await this.#backgroundLayerPorts?.readPublication({officialRequestId:publication.officialRequestId});
    return receipt?.status==='published'&&receipt.path===publication.resultRef;}
   catch{return false;}
  }
  if(publication.family===designType||publication.family===redrawType||publication.family===spriteType||publication.family===spriteUpscaleType||publication.family===npcI2vType||mapTypes.includes(publication.family)||assemblyTypes.includes(publication.family)||publication.family===fileUpdateType||publication.family===titleType||actorTypes.includes(publication.family)||storyTypes.includes(publication.family)){
   if(typeof this.#readCinematicPublication!=='function')return false;
   try{const r=await this.#readCinematicPublication(publication);return exact(r,['ok','resultRef'])&&r.ok===true&&r.resultRef===publication.resultRef;}catch{return false;}
  }
  if(publication.family===backgroundAnimationType){
   if(!this.#cinematicEnabled||typeof this.#readCinematicPublication!=='function')return false;
   try{return (await Promise.all(publication.outputs.map(async out=>verifyCinematicSequenceReadback(out,
    await this.#readCinematicPublication({...out,family:backgroundAnimationType}))))).every(Boolean);}catch{return false;}
  }
  if(extraCinematicTypes.includes(publication.family)){
   if((!this.#cinematicEnabled&&!uiAssetTypes.includes(publication.family))||typeof this.#readCinematicPublication!=='function')return false;
   try{return verifyExtraCinematicReadback(publication,await this.#readCinematicPublication(publication));}catch{return false;}
  }
  if(['cinematic','cinematic-sequence','cinematic-playback'].includes(publication.family)){
   if(!this.#cinematicEnabled||typeof this.#readCinematicPublication!=='function')return false;
   try{const verify=publication.family==='cinematic-sequence'?verifyCinematicSequenceReadback:
      publication.family==='cinematic-playback'?verifyCinematicPlaybackReadback:verifyCinematicReadback;
    return verify(publication,await this.#readCinematicPublication(publication));}catch{return false;}
  }
  if(!this.#propGenerateEnabled)return false;
  // Independent authenticated read; the immutable receipt/manifests are
  // required even if completed rows and hash-shaped references look valid.
  try{return verifyPropPublicationProof(publication,await this.#readPropPublication(publication));}catch{return false;}
 }
 terminalAcknowledged(id){
  return this.db.prepare("UPDATE workflow_runs SET reason='RS_COMPLETED',updated_at=? WHERE official_request_id=? AND state='planned' AND reason IS NULL")
   .run(Date.now(),id).changes;
 }
 terminalFailures(){
  this.db.exec('BEGIN');
  try{
   const candidates=this.db.prepare(`SELECT r.* FROM workflow_runs r
    WHERE r.state='planned' AND r.reason IS NULL AND NOT (r.request_type='npc.portrait.add' AND r.schema_version<>'ngs.npc-portrait-add') AND (r.request_type IN (${[...failurePolicies.keys()].map(()=>'?').join(',')}) OR (r.project_id='card-company' AND r.request_type='concept.category.workflow'))
      AND (?=1 OR r.request_type<>?) AND (?=1 OR r.request_type NOT IN (${allCinematicTypes.map(()=>'?').join(',')}))
      AND ${this.#propSql('r.request_type','r.payload')}
      AND EXISTS (SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id
        AND t.status='failed' AND t.retry_count=t.retry_limit)
    ORDER BY r.registered_at,r.official_request_id`).all(...failurePolicies.keys(),Number(this.#propImageEnabled),propImageType,Number(this.#cinematicEnabled),...allCinematicTypes);
   const evidence=this.db.prepare('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT ?');
   const ready=candidates.filter(run=>run.project_id===cardProject?hasExhaustedRegenerationGraph(run,evidence):failurePolicies.get(run.request_type)(run,evidence))
    .map(({official_request_id,request_type})=>({official_request_id,request_type}));
   // Do not start retired jobs. A running/saving legacy claim is not
   // guessed failed, and fully completed rows still use immutable proof.
   const retired=this.db.prepare(`SELECT r.official_request_id,r.request_type FROM workflow_runs r
    WHERE r.request_type IN (?,?) AND r.state IN ('awaiting_rs','planned') AND r.reason IS NULL
      AND EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id AND t.status<>'completed')
      AND NOT EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id AND t.status='running')
    ORDER BY r.registered_at,r.official_request_id`).all(propRegenerateType,namedPortraitType);
   retired.push(...this.db.prepare(`SELECT r.official_request_id,r.request_type FROM workflow_runs r
    WHERE r.request_type=? AND r.schema_version=? AND r.state IN ('awaiting_rs','planned') AND r.reason IS NULL
      AND ${retiredTtsVoiceJson('r.payload')}
      AND EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id AND t.status NOT IN ('completed','saving'))
      AND NOT EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id AND t.status IN ('running','saving'))
    ORDER BY r.registered_at,r.official_request_id`).all(ttsVoiceType,ttsSchema[ttsVoiceType]));
   retired.push(...this.db.prepare(`SELECT r.official_request_id,r.request_type FROM workflow_runs r
    WHERE r.request_type=? AND r.state IN ('awaiting_rs','planned') AND r.reason IS NULL
      AND json_extract(r.payload,'$.v2vItemId') IS NOT NULL
      AND EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id AND t.task_type=?)
      AND EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id AND t.status<>'completed')
      AND NOT EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id AND t.status='running')
    ORDER BY r.registered_at,r.official_request_id`).all(spriteType,spriteUpscale));
   retired.push(...this.db.prepare(`SELECT r.official_request_id,r.request_type FROM workflow_runs r
    WHERE (r.request_type IN (${retiredNpcPlanningSql}) OR ${retiredSixSql('r.request_type','r.schema_version')}) AND r.state IN ('awaiting_rs','planned') AND r.reason IS NULL
      AND EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id AND t.status NOT IN ('completed','saving'))
      AND NOT EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id AND t.status IN ('running','saving'))
    ORDER BY r.registered_at,r.official_request_id`).all(...retiredSixParams));
   const retiredLayers=this.db.prepare(`SELECT r.official_request_id,r.request_type,r.payload FROM workflow_runs r
    WHERE r.request_type=? AND r.state IN ('awaiting_rs','planned') AND r.reason IS NULL
      AND EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id AND t.status<>'completed')
      AND NOT EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=r.official_request_id AND t.status='running')
    ORDER BY r.registered_at,r.official_request_id`).all(layerCreateType);
   retired.push(...retiredLayers.filter(r=>isRetiredLayerCreation(JSON.parse(r.payload)))
    .map(({official_request_id,request_type})=>({official_request_id,request_type})));
   this.db.exec('COMMIT');const ids=new Set(retired.map(r=>r.official_request_id));return [...ready.filter(r=>!ids.has(r.official_request_id)),...retired];
  }catch(e){this.db.exec('ROLLBACK');throw e;}
 }
 terminalFailureAcknowledged(id,requestType){
  if(retiredNpcPlanningTypes.includes(requestType))return this.db.prepare(`UPDATE workflow_runs SET state='failed',reason=?,updated_at=?
    WHERE official_request_id=? AND request_type=? AND state IN ('awaiting_rs','planned') AND reason IS NULL
      AND NOT EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id AND t.status IN ('running','saving'))`)
   .run(retiredNpcPlanningReason,Date.now(),id,requestType).changes;
  if(requestType===ttsVoiceType){
   const retired=this.db.prepare(`UPDATE workflow_runs SET state='failed',reason=?,updated_at=?
    WHERE official_request_id=? AND request_type=? AND schema_version=? AND state IN ('awaiting_rs','planned')
      AND reason IS NULL AND ${retiredTtsVoiceJson('payload')}
      AND EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id AND t.status NOT IN ('completed','saving'))
      AND NOT EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id AND t.status IN ('running','saving'))`)
   .run(retiredTtsVoiceReason,Date.now(),id,requestType,ttsSchema[ttsVoiceType]).changes;
   if(retired)return retired;
  }
  if(requestType===spriteType){
   const retired=this.db.prepare(`UPDATE workflow_runs SET state='failed',reason='WORKFLOW_NPC_SPRITESHEET_AUTOMATIC_SCALE_RETIRED',updated_at=?
    WHERE official_request_id=? AND request_type=? AND state IN ('awaiting_rs','planned') AND reason IS NULL
      AND json_extract(payload,'$.v2vItemId') IS NOT NULL
      AND EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id AND t.task_type=?)
      AND EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id AND t.status<>'completed')
      AND NOT EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id AND t.status='running')`)
    .run(Date.now(),id,requestType,spriteUpscale).changes;
   if(retired)return retired;
  }
  if(requestType===layerCreateType){
   const row=this.db.prepare('SELECT payload FROM workflow_runs WHERE official_request_id=? AND request_type=?').get(id,requestType);
   if(row&&isRetiredLayerCreation(JSON.parse(row.payload)))return this.db.prepare(`UPDATE workflow_runs SET state='failed',reason=?,updated_at=?
    WHERE official_request_id=? AND request_type=? AND state IN ('awaiting_rs','planned') AND reason IS NULL
      AND NOT EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id AND t.status='running')`)
    .run(retiredLayerCreateReason,Date.now(),id,requestType).changes;
  }
  if([eightType,directionRepairType].includes(requestType)){
   const retired=this.db.prepare(`UPDATE workflow_runs SET state='failed',reason=?,updated_at=?
    WHERE official_request_id=? AND request_type=? AND ${retiredSixSql('request_type','schema_version')}
      AND state IN ('awaiting_rs','planned') AND reason IS NULL
      AND EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id AND t.status NOT IN ('completed','saving'))
      AND NOT EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id AND t.status IN ('running','saving'))`)
    .run(retiredSixReason,Date.now(),id,requestType,...retiredSixParams).changes;
   if(retired)return retired;
  }
  if(requestType===namedPortraitType){
   const retired=this.db.prepare(`UPDATE workflow_runs SET state='failed',reason=?,updated_at=?
    WHERE official_request_id=? AND request_type=? AND state IN ('awaiting_rs','planned')
      AND reason IS NULL
      AND EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id AND t.status<>'completed')
      AND NOT EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id AND t.status='running')`)
    .run(retiredNamedReason,Date.now(),id,requestType).changes;
   if(retired)return retired;
  }
  if(requestType===propRegenerateType)return this.db.prepare(`UPDATE workflow_runs SET state='failed',reason=?,updated_at=?
    WHERE official_request_id=? AND request_type=? AND state IN ('awaiting_rs','planned') AND reason IS NULL
      AND NOT EXISTS(SELECT 1 FROM workflow_tasks t WHERE t.official_request_id=workflow_runs.official_request_id AND t.status='running')`)
   .run(propRegenerateRetired,Date.now(),id,requestType).changes;
  const cardConcept=requestType===conceptCategoryRequestType&&this.db.prepare("SELECT 1 FROM workflow_runs WHERE official_request_id=? AND project_id='card-company'").get(id);
  if(requestType===layerImageType&&!this.#backgroundLayerPorts||!failurePolicies.has(requestType)&&!cardConcept||propTypes.includes(requestType)&&!this.#propGenerateEnabled||requestType===propImageType&&!this.#propImageEnabled||allCinematicTypes.includes(requestType)&&!this.#cinematicEnabled)return 0;
  return this.db.prepare(`UPDATE workflow_runs SET state='failed',reason='WORKFLOW_TASK_RETRIES_EXHAUSTED',updated_at=?
    WHERE official_request_id=? AND request_type=? AND state='planned' AND reason IS NULL`)
   .run(Date.now(),id,requestType).changes;
 }
 close(){this.db.close();}
}

export async function pollOnce(store,rs){
 let cursor=null;const seen=new Set();let staged=0,invalid=0,unsupported=0,acknowledged=0,conflicts=0,completed=0,failed=0,pollError=false;
 try{
  do{
   const args=cursor===null?{limit:8}:{limit:8,cursor};
   const page=await rs.call('request_workflow_list',args);
   ensure(exact(page,['requests','nextCursor'])&&Array.isArray(page.requests)&&page.requests.length<=8&&
    (page.nextCursor===null||typeof page.nextCursor==='string'&&page.nextCursor.length>0&&!seen.has(page.nextCursor)),'WORKFLOW_RS_PAGE_INVALID');
   for(const row of page.requests){
    try{staged+=Number(store.stage(row));}
    catch(e){
     if([propRegenerateRetired,retiredNamedReason,retiredLayerCreateReason,retiredTtsVoiceReason,retiredNpcPlanningReason,retiredSixReason].includes(e.message)){
      // A legacy RS registration without a persisted run is terminal; do not plan it.
      const id=row.officialRequestId,status='failed';
      try{
       const ack=await rs.call('request_update_status',{officialRequestId:id,status});
       ensure(exact(ack,['officialRequestId','status'])&&ack.officialRequestId===id&&ack.status===status,'WORKFLOW_RS_ACK_INVALID');
       failed++;
      }catch{pollError=true;}
      continue;
     }
     if([layerUnavailable,cinematicUnavailable,'WORKFLOW_COMBAT_NOT_SUPPORTED',propImageUnavailable,propGenerateUnavailable,propGenerateMotionUnavailable,propMutationUnavailable].includes(e.message)){unsupported++;continue;}
     if(![layerInvalid,ttsInvalid,audioEffectInvalid,cinematicInvalid,propImageInvalid,propGenerateInvalid,'WORKFLOW_ROW_INVALID','WORKFLOW_PAYLOAD_BINDING_CHANGED','WORKFLOW_REPLAY_CHANGED','NGS_TITLE_PAYLOAD_INVALID','NGS_NPC_SPRITESHEET_PAYLOAD_INVALID','NGS_NPC_SPRITESHEET_UPSCALE_PAYLOAD_INVALID','NGS_NPC_SPRITESHEET_UPSCALE_SOURCE_INVALID','NGS_ONE_STOP_PAYLOAD_INVALID','NGS_CONCEPT_CATEGORY_PAYLOAD_INVALID','NGS_NPC_PLANNING_UPDATE_PAYLOAD_INVALID','NGS_NPC_PLANNING_ADD_PAYLOAD_INVALID','NGS_AUDIO_GENERATE_PAYLOAD_INVALID','NGS_AUDIO_DELETE_PAYLOAD_INVALID','NGS_AUDIO_SEPARATE_PAYLOAD_INVALID','NGS_MOTION_PRESET_CONVERT_2D_PAYLOAD_INVALID','NGS_MOTION_PRESET_FBX_INVALID','NGS_NPC_ANIMATION_REGENERATE_PAYLOAD_INVALID'].includes(e.message))throw e;
     invalid++;
    }
   }
   cursor=page.nextCursor;if(cursor!==null)seen.add(cursor);
  }while(cursor!==null);
 }catch{pollError=true;}
 // Reconcile persisted ACKs independently of the list. A successful but lost
 // response may already have removed the row from RS's registered-only feed.
 for(const {official_request_id:id} of store.pending()){
  const status='planned';
  try{
   const ack=await rs.call('request_update_status',{officialRequestId:id,status});
   ensure(exact(ack,['officialRequestId','status'])&&ack.officialRequestId===id&&ack.status===status,'WORKFLOW_RS_ACK_INVALID');
   acknowledged+=store.acknowledge(id);
  }catch(e){
   if(e.rsStatus===409){store.conflict(id);conflicts++;}
  }
 }
 // Terminal notification changes only RS. Workers never write the official request.
 for(const candidate of store.terminalReady()){
  const {official_request_id:id}=candidate;
  try{
   if(candidate.publication&&!await store.verifyCompletion(candidate)){pollError=true;continue;}
   const status='completed',ack=await rs.call('request_update_status',{officialRequestId:id,status});
   ensure(exact(ack,['officialRequestId','status'])&&ack.officialRequestId===id&&ack.status===status,'WORKFLOW_RS_ACK_INVALID');
   completed+=store.terminalAcknowledged(id);
  }catch{pollError=true;}
 }
 for(const {official_request_id:id,request_type:requestType} of store.terminalFailures()){
  try{
   const status='failed',ack=await rs.call('request_update_status',{officialRequestId:id,status});
   ensure(exact(ack,['officialRequestId','status'])&&ack.officialRequestId===id&&ack.status===status,'WORKFLOW_RS_ACK_INVALID');
   failed+=store.terminalFailureAcknowledged(id,requestType);
  }catch{pollError=true;}
 }
 if(typeof store.advanceBackgroundLayers==='function'){
  const layer=await store.advanceBackgroundLayers(rs);
  completed+=layer.completed;failed+=layer.failed;pollError||=layer.errors>0;
 }
 return {staged,invalid,unsupported,acknowledged,conflicts,completed,failed,pending:store.pending().length,pollError};
}
