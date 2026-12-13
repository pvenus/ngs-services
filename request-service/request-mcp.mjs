import {designType,designPayloadSchema} from './npc-design-contract.mjs';
import {puzzleRecipeTarget} from './puzzle-production-contract.mjs';
import {ritualAssemblyTarget,ritualAssemblyType} from './ritual-assembly-contract.mjs';
import {mapStartRoot,mapStartTarget,mapPortalTarget} from './map-start-contract.mjs';
import {requestType as adaptiveLayerType, schemaVersion as adaptiveLayerSchema, validateAdaptiveRequest,adaptiveRequestJsonSchema} from '../workflow-planner/adaptive-background-plan.mjs';
import {layerPublicTypes,layerTypes,layerImageType,layerJsonSchemas,layerPlannerSubmitTool,layerPlannerToolSchema,layerInvalid,layerUnavailable,layerChildUnauthorized} from './background-layer-envelope.mjs';
import {redrawType,redrawPayloadSchema} from "./npc-spritesheet-redraw.mjs";
import {spriteType,spritePayloadSchema,spriteUpscaleType,spriteUpscalePayloadSchema} from './npc-spritesheet-contract.mjs';
import {npcI2vType,npcI2vPayloadSchema} from './npc-i2v-contract.mjs';
import {ttsVoiceType,ttsDialogueType,ttsPayload} from './audio-tts-envelope.mjs';
import {npcScaleTypes} from './npc-animation-scale-envelope.mjs';
import {productionSchema,productionType,productionGraph,productionRef} from './portrait-production-contract.mjs';
import {eightType,eightSchema,eightNpcPattern,eightIdPattern,eightInputs,eightRef,validateEight,sixExpansionSchema,directionRepairType,directionRepairSchema,eightDirections} from './portrait-eight-contract.mjs';
import {namedPortraitType,namedPortraitAddSchema,namedPortraitAddFields,validateNamedPortrait,namedPortraitNpcPattern} from './named-portrait-contract.mjs';
import {storyTypes,storyPayloadSchemas} from './story-contract.mjs';
import {actorTypes,actorPayloadSchemas} from './actor-contract.mjs';
import {titleType,titleUpdateRoot,titleMetaPayloadSchema,titleGeneratePayloadSchema} from './title-contract.mjs';
import {fileUpdateType,fileUpdateSchema,mapUpdateRoot,assemblyUpdateRoot,backgroundPlacementRoot,spriteUpdateRoot,spriteTargetPattern} from './file-update-envelope.mjs';
import {assemblyTypes,assemblyPayloadSchemas,assemblyContentSchema} from './assembly-contract.mjs';
import {mapTypes,mapPayloadSchemas} from './map-contract.mjs';
import {fileDeleteType,fileDeleteSchema,propDeleteRoot,npcDeleteRoot,npcAnimationItemDeleteRoot,npcAnimationItemDeletePath,npcPortraitGroupDeleteRoot,npcPortraitGroupDeletePath,npcDesignVariantDeleteRoot,npcDesignVariantDeletePath,backgroundDeleteRoot,cinematicDeleteRoot,mapDeleteRoot,backgroundLayerDeleteRoot,assemblyPropDeleteRoot,assemblyDeleteRoot,actorDeleteRoot,propDocumentDeleteRoot,storyDeleteRoot,characterPlanDeleteRoot,motionPresetDeleteRoot,uiDeleteRoot,titleDeleteRoot,effectDeleteRoot,ttsDeleteRoot,validateFileDelete} from './file-delete-envelope.mjs';
/** Same-host, stateless Streamable HTTP MCP. Register, list and track durable requests without executing them. */
import {cancelTool,basicSchemaVersion,representativeOnlySchemaVersion,legacyOneStopSchemas,selectionSchemas,motionPresetIdPattern as selectedMotionIdPattern,motionSelectionPoses,submitTool,updateStatusTool,workflowStatuses} from './one-stop-envelope.mjs';
import {conceptCategoryRequestType,conceptCategorySchema,conceptCategoryAddIdPattern,conceptCategoryIdPattern,conceptCategoryGroupIdPattern} from './concept-category-envelope.mjs';
import {npcPlanningUpdateType,npcPlanningUpdateSchema,npcPlanningRoles,npcPlanningUpdateIdPattern,
 npcPlanningRequirementsLimit} from './npc-planning-update-envelope.mjs';
import {npcPlanningAddType,npcPlanningAddSchema,npcPlanningAddIdPattern,npcPlanningAddCategoryIdPattern} from './npc-planning-add-envelope.mjs';
import {audioEffectType,audioEffectPayload} from './audio-effect-envelope.mjs';
import {audioRequestType,audioSchema,audioKind,audioTitleLimit,audioBriefLimit,audioVocalTextLimit,audioConceptTextLimit,audioLyricsRequestLimit,audioDirectConcept,audioConceptIdPattern,audioDuration} from './audio-generate-envelope.mjs';
import {motionFbxType,motionFbxSchema,maxFbxBytes,motionFbxPoses} from './motion-preset-generate.mjs';
import {npcAnimationRegenerateType,npcAnimationRegenerateSchemas,npcAnimationOwnerPattern,npcAnimationPortraitIdPattern,npcAnimationGenerateType,npcAnimationFinalSchema} from './npc-animation-regenerate-envelope.mjs';
import {audioDeleteType,audioDeleteSchema,audioOfficialIdPattern} from './audio-delete-envelope.mjs';
import {audioSeparateType,audioSeparateSchema,audioSeparateSourceIdPattern,audioSeparateShaPattern} from './audio-separate-envelope.mjs';
import {defaultLimit,listTool,maxCursor,maxLimit,statuses,workflowListTool} from './request-list.mjs';

import {spaceQueueIdPattern,verifiedSpaceRequest} from './space-intake.mjs';

import {unsupportedReason} from './pending-unsupported.mjs';

import {propTypes,propGenerateType,propGeneratePayloadSchema,propGenerateInvalid,propGenerateUnavailable,propGenerateMotionUnavailable,propMutationUnavailable,propRegenerateType,propRegenerateRetired,propAnimationType,propAnimationPayloadSchema,propScaleType,propScalePayloadSchema} from './prop-generate-envelope.mjs';
import {propImageType,propImagePayloadSchema,propImageInvalid,propImageUnavailable} from './prop-image-envelope.mjs';

import {cinematicType,cinematicInvalid,cinematicUnavailable,cinematicSourceMissing,cinematicPayloadSchema,validateCinematic,cinematicSequenceType,cinematicSequencePayloadSchema,validateCinematicSequence,cinematicLegacyRetired,cinematicPlaybackType,cinematicPlaybackStale,cinematicPlaybackRequestPayloadSchema,validateCinematicPlaybackUpdate,backgroundAnimationType,backgroundPixelType,currentBackgroundRequestSchema,validBackgroundAnimationLoop,uiAssetTypes,extraCinematicTypes,extraCinematicRequests,validateExtraCinematic} from './cinematic-envelope.mjs';

const version='2025-06-18';
const maxBody=96*1024,maxAttachmentBody=maxFbxBytes*4/3+8192;
const known={
 [cinematicInvalid]:400,[cinematicUnavailable]:503,[cinematicSourceMissing]:404,[cinematicLegacyRetired]:422,[cinematicPlaybackStale]:409,
 [propGenerateInvalid]:400,[propGenerateUnavailable]:503,[propGenerateMotionUnavailable]:503,[propMutationUnavailable]:503,[propRegenerateRetired]:422,
 NGS_FILE_UPDATE_PAYLOAD_INVALID:400,NGS_FILE_DELETE_PAYLOAD_INVALID:400,NGS_FILE_DELETE_UNAVAILABLE:503,NGS_MAP_PAYLOAD_INVALID:400,NGS_ASSEMBLY_PAYLOAD_INVALID:400,NGS_ACTOR_PAYLOAD_INVALID:400,NGS_STORY_PAYLOAD_INVALID:400,NGS_TITLE_PAYLOAD_INVALID:400,
 [propImageInvalid]:400,[propImageUnavailable]:503,
 [layerInvalid]:400,[layerUnavailable]:503,[layerChildUnauthorized]:409,
 REQUEST_UNSUPPORTED_RECREATE:422,REQUEST_SPACE_INVALID:400,REQUEST_SPACE_NOT_VERIFIED:403,REQUEST_SUBMIT_INVALID:400,NGS_ONE_STOP_PAYLOAD_INVALID:400,NGS_CONCEPT_CATEGORY_PAYLOAD_INVALID:400,
 NGS_NPC_PLANNING_UPDATE_PAYLOAD_INVALID:400,NGS_NPC_PLANNING_ADD_PAYLOAD_INVALID:400,NGS_AUDIO_GENERATE_PAYLOAD_INVALID:400,NGS_AUDIO_EFFECT_PAYLOAD_INVALID:400,NGS_AUDIO_TTS_PAYLOAD_INVALID:400,NGS_AUDIO_TTS_UNAVAILABLE:503,NGS_AUDIO_DELETE_PAYLOAD_INVALID:400,
 NGS_NPC_I2V_UNAVAILABLE:503,NGS_NPC_I2V_PAYLOAD_INVALID:400,NGS_NPC_PORTRAIT_SIX_WAY_REQUIRED:410,NGS_NPC_ANIMATION_SCALE_RETIRED:410,NGS_NPC_ANIMATION_GENERATE_VERSION_RETIRED:410,NGS_NPC_ANIMATION_GENERATE_PAYLOAD_INVALID:400,

 NGS_NPC_ANIMATION_REGENERATE_PAYLOAD_INVALID:400,
 NGS_MOTION_PRESET_CONVERT_2D_RETIRED:410,NGS_MOTION_PRESET_FBX_INVALID:400,OFFICIAL_MOTION_FBX_PRESET_ALREADY_REGISTERED:409,
 OFFICIAL_AUDIO_DELETE_TARGET_NOT_COMPLETED:404,OFFICIAL_AUDIO_DELETE_ALREADY_REGISTERED:409,
 NGS_AUDIO_SEPARATE_PAYLOAD_INVALID:400,OFFICIAL_AUDIO_SEPARATE_SOURCE_NOT_COMPLETED:404,
 OFFICIAL_REQUEST_IDEMPOTENCY_CONFLICT:409,OFFICIAL_REQUEST_NPC_ALREADY_REGISTERED:409,
 OFFICIAL_REQUEST_CONCEPT_CATEGORY_ALREADY_REGISTERED:409,
 REQUEST_WORKFLOW_LIST_INVALID:400,REQUEST_STATUS_UPDATE_INVALID:400,OFFICIAL_REQUEST_STATUS_CONFLICT:409,
 REQUEST_LIST_INVALID:400,REQUEST_CANCEL_INVALID:400,OFFICIAL_REQUEST_NOT_FOUND:404,OFFICIAL_REQUEST_CANCEL_CONFLICT:409,
};
const object=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const npcCommon={projectId:{const:'binari'},intent:{type:'string'},character:{type:'object'},sourceRefs:{type:'array',items:{type:'string'}}};
const npcBasicPayload={type:'object',properties:{schemaVersion:{const:basicSchemaVersion},...npcCommon,
 character:{type:'object',description:'Fresh unique NPC identity; enter its job and story role in character.role. Never attach a prior NPC ID or backup.'},
 intent:{type:'string',description:'Use one short answer per labeled section: 목표·등장 이유: …, 성격·평소 행동: …, 퍼스널 컬러: …, 외형·복식의 단서: …. Optional: 추가 요청: …. If undecided, say so and state what the model may propose. Do not split these inputs into portrait-plan documents.'},
 includeCombat:{type:'boolean',description:'Optional combat original and plan on top of the required representative and idle originals. Never generates directions, pixels, or animation here.'},
 combatRequirements:{type:'string',minLength:1,maxLength:900,description:'Only when includeCombat is true. Optional weapon, stance, and combat-specific exclusions; applied to the combat plan only.'}},
 required:['schemaVersion','projectId','intent','character','sourceRefs','includeCombat'],additionalProperties:false};
const npcRepresentativeOnlyPayload={type:'object',properties:{
 ...Object.fromEntries(Object.entries(npcBasicPayload.properties).filter(([k])=>!['includeCombat','combatRequirements'].includes(k))),
 schemaVersion:{const:representativeOnlySchemaVersion,description:'Basic NPC creation ends at the representative portrait. Idle and combat portraits are separate requests.'}},
 required:['schemaVersion','projectId','intent','character','sourceRefs'],additionalProperties:false};
const npcLegacyPayload={type:'object',properties:{schemaVersion:{enum:legacyOneStopSchemas},...npcCommon,
 includeCombat:{type:'boolean'},motionPresets:{type:'object'},combatMotionPresets:{type:'array',items:{type:'string'}}},
 required:['schemaVersion','projectId','intent','character','sourceRefs','includeCombat'],additionalProperties:false};
const npcSelectionPayload={type:'object',properties:{schemaVersion:{enum:selectionSchemas},...npcCommon,
 motionSelection:{type:'array',items:{type:'object',properties:{
  presetId:{type:'string',pattern:selectedMotionIdPattern},posePreset:{enum:motionSelectionPoses},
  assetSetSha256:{type:'string',pattern:'^[a-f0-9]{64}$',minLength:64,maxLength:64},
 },required:['presetId','posePreset','assetSetSha256'],additionalProperties:false}}},
 required:['schemaVersion','projectId','intent','character','sourceRefs','motionSelection'],additionalProperties:false};
const npcAnimationRegeneratePayload={type:'object',properties:{schemaVersion:{enum:npcAnimationRegenerateSchemas},
 projectId:{const:'binari'},npcId:{type:'string',pattern:npcAnimationOwnerPattern},motionSelection:{...npcSelectionPayload.properties.motionSelection,minItems:1},
 portrait:{type:'object',description:'Required for v3: the operator-confirmed complete 8-direction portrait expansion.',
  properties:{sourceId:{type:'string',pattern:npcAnimationPortraitIdPattern},
   sourceSha256:{type:'string',pattern:'^[a-f0-9]{64}$'},officialRequestId:{type:'string',pattern:'^request\\.official\\.[a-f0-9]{64}$'}},
  required:['sourceId','sourceSha256','officialRequestId'],additionalProperties:false}},
 required:['schemaVersion','projectId','npcId','motionSelection'],additionalProperties:false};
const npcAnimationGeneratePayload={...npcAnimationRegeneratePayload,properties:{...npcAnimationRegeneratePayload.properties,
 schemaVersion:{const:npcAnimationFinalSchema},presentations:{type:'array',description:'Selected outputs. Omit only for older clients (both outputs).',minItems:1,maxItems:2,uniqueItems:true,items:{enum:['quarter','pixel']}},animationNames:{type:'array',minItems:1,items:{type:'object',
 properties:{presetId:{type:'string',pattern:selectedMotionIdPattern},name:{type:'string',minLength:1,maxLength:100}},
 required:['presetId','name'],additionalProperties:false}}},
 required:[...npcAnimationRegeneratePayload.required,'portrait','animationNames']};
const conceptId={type:'string',pattern:conceptCategoryIdPattern},groupId={type:'string',pattern:conceptCategoryGroupIdPattern};
const conceptPayload={type:'object',properties:{schemaVersion:{const:conceptCategorySchema},projectId:{const:'binari'},
 operation:{enum:['add','update','migrate','remove']},categoryId:conceptId,
 groupId:{anyOf:[groupId,{type:'null'}]},title:{type:'string',minLength:1,maxLength:120},
 outline:{type:'string',maxLength:4000},requirements:{type:'string',maxLength:4000},
 requiredSections:{type:'array',minItems:1,maxItems:16,uniqueItems:true,items:{type:'string',minLength:1,maxLength:80}}},
 required:['schemaVersion','projectId','operation','categoryId','groupId','title','outline','requirements'],additionalProperties:false,
 allOf:[
  {if:{properties:{operation:{const:'add'}}},then:{required:['requiredSections'],properties:{categoryId:{type:'string',pattern:conceptCategoryAddIdPattern},groupId}},
   else:{properties:{groupId:{type:'null'}},not:{required:['requiredSections']}}},
  {if:{properties:{operation:{const:'add'}}},then:{properties:{outline:{minLength:1}}},
   else:{properties:{outline:{const:''}}}},
  {if:{properties:{operation:{const:'update'}}},then:{properties:{requirements:{minLength:1}}}},
  {if:{properties:{operation:{enum:['migrate','remove']}}},then:{properties:{requirements:{const:''}}}},
 ]};
const npcPlanningUpdatePayload={type:'object',properties:{schemaVersion:{const:npcPlanningUpdateSchema},projectId:{const:'binari'},
 npcId:{type:'string',pattern:npcPlanningUpdateIdPattern},role:{enum:npcPlanningRoles},
 requirements:{type:'string',minLength:1,maxLength:npcPlanningRequirementsLimit},
 },required:['schemaVersion','projectId','npcId','role','requirements'],additionalProperties:false};
const npcPlanningAddPayload={type:'object',properties:{
 schemaVersion:{const:npcPlanningAddSchema},projectId:{const:'binari'},npcId:{type:'string',pattern:npcPlanningAddIdPattern},
 categoryId:{type:'string',pattern:npcPlanningAddCategoryIdPattern},title:conceptPayload.properties.title,
 outline:{type:'string',minLength:1,maxLength:4000},requirements:conceptPayload.properties.requirements,
 requiredSections:conceptPayload.properties.requiredSections,
 },required:['schemaVersion','projectId','npcId','categoryId','title','outline','requirements','requiredSections'],additionalProperties:false};
const audioPayload={type:'object',properties:{
 schemaVersion:{const:audioSchema},projectId:{const:'binari'},kind:{const:audioKind},
 title:{type:'string',minLength:1,maxLength:audioTitleLimit},conceptId:{type:'string',pattern:audioConceptIdPattern},
 brief:{type:'string',minLength:1,maxLength:audioBriefLimit},text:{type:'string',maxLength:audioVocalTextLimit},
 conceptText:{type:'string',minLength:1,maxLength:audioConceptTextLimit},
 lyricsRequest:{type:'string',minLength:1,maxLength:audioLyricsRequestLimit},
 targetDurationSeconds:{const:60},
 durationSeconds:{anyOf:[{type:'number',minimum:audioDuration.min,maximum:audioDuration.max},{type:'null'}]},
 },required:['schemaVersion','projectId','kind','title','conceptId','brief','text','durationSeconds'],additionalProperties:false,
 allOf:[
  {if:{properties:{durationSeconds:{type:'number'}}},then:{properties:{text:{const:''}},not:{anyOf:[{required:['targetDurationSeconds']},{required:['lyricsRequest']}]}}},
  {if:{properties:{conceptId:{const:audioDirectConcept}}},then:{required:['conceptText']},else:{not:{required:['conceptText']}}},
  {if:{required:['lyricsRequest']},then:{properties:{text:{const:''},durationSeconds:{type:'null'}}}},
 ]};
const fileDeletePayload={type:'object',properties:{
 schemaVersion:{const:fileDeleteSchema},projectId:{const:'binari'},target:{type:'object',properties:{
 root:{const:propDeleteRoot},path:{type:'string',pattern:'^[a-z0-9]+(?:[-._][a-z0-9]+)*$',minLength:2,maxLength:80},
 kind:{const:'directory'}},required:['root','path','kind'],additionalProperties:false},
 expected:{type:'object',properties:{revision:{type:'integer',minimum:1,maximum:2147483647},sha256:{type:'string',pattern:'^[a-f0-9]{64}$'}},required:['revision','sha256'],additionalProperties:false},
 },required:['schemaVersion','projectId','target','expected'],additionalProperties:false};
const npcFileDeletePayload={...fileDeletePayload,properties:{...fileDeletePayload.properties,
 target:{...fileDeletePayload.properties.target,properties:{...fileDeletePayload.properties.target.properties,
  root:{const:npcDeleteRoot},path:{type:'string',pattern:'^(?:character|npc|entity|enemy)\\.[a-z0-9._-]{2,80}$'}}},
 expected:{type:'object',properties:{creationTaskId:{type:'string',pattern:'^workflow\\.task\\.[a-f0-9]{64}$',minLength:78,maxLength:78}},
  required:['creationTaskId'],additionalProperties:false},
}};
const npcDesignVariantFileDeletePayload={...fileDeletePayload,properties:{...fileDeletePayload.properties,
 target:{...fileDeletePayload.properties.target,properties:{...fileDeletePayload.properties.target.properties,
  root:{const:npcDesignVariantDeleteRoot},path:{type:'string',pattern:npcDesignVariantDeletePath.source}}},
 expected:{type:'object',additionalProperties:false,required:['sha256'],
  properties:{sha256:{type:'string',pattern:'^[a-f0-9]{64}$',minLength:64,maxLength:64}}}}};
const npcPortraitGroupFileDeletePayload={...fileDeletePayload,properties:{...fileDeletePayload.properties,
 target:{...fileDeletePayload.properties.target,properties:{...fileDeletePayload.properties.target.properties,
  root:{const:npcPortraitGroupDeleteRoot},path:{type:'string',pattern:npcPortraitGroupDeletePath.source}}},
 expected:{type:'object',additionalProperties:false,required:['sourceSha256'],
  properties:{sourceSha256:{type:'string',pattern:'^[a-f0-9]{64}$',minLength:64,maxLength:64}}}}};
const npcAnimationItemFileDeletePayload={...fileDeletePayload,properties:{...fileDeletePayload.properties,
 target:{...fileDeletePayload.properties.target,properties:{...fileDeletePayload.properties.target.properties,
  root:{const:npcAnimationItemDeleteRoot},path:{type:'string',pattern:npcAnimationItemDeletePath.source}}},
 expected:{type:'object',additionalProperties:false,required:['officialRequestId','sha256'],
  properties:{officialRequestId:{type:'string',pattern:'^request[.]official[.][a-f0-9]{64}$'},sha256:{type:'string',pattern:'^[a-f0-9]{64}$'}}}}};
const motionPresetFileDeletePayload={...fileDeletePayload,properties:{...fileDeletePayload.properties,
 target:{...fileDeletePayload.properties.target,properties:{...fileDeletePayload.properties.target.properties,
  root:{const:motionPresetDeleteRoot},path:{type:'string',pattern:'^(?!(?:[Mm][Ee][Tt][Aa]|[Aa][Ss][Ss][Ee][Tt][Ss]|[Pp][Rr][Ee][Ss][Ee][Tt][Ss])$)[A-Za-z0-9][A-Za-z0-9._-]{0,127}$'}}},
 expected:{type:'object',additionalProperties:false,required:['presetSha256'],
  properties:{presetSha256:{type:'string',pattern:'^[a-f0-9]{64}$'}}}}};
const uiCatalogFileDeletePayload=root=>({...fileDeletePayload,properties:{...fileDeletePayload.properties,
 target:{...fileDeletePayload.properties.target,properties:{...fileDeletePayload.properties.target.properties,
  root:{const:root},path:{type:'string',pattern:'^request\\.official\\.[a-f0-9]{64}$',minLength:81,maxLength:81}}},
 expected:{type:'object',additionalProperties:false,required:['sha256'],
  properties:{sha256:{type:'string',pattern:'^[a-f0-9]{64}$',minLength:64,maxLength:64}}}}});
const backgroundFileDeletePayload={...fileDeletePayload,properties:{...fileDeletePayload.properties,
 target:{...fileDeletePayload.properties.target,properties:{
  root:{const:backgroundDeleteRoot},path:{type:'string',pattern:'^[a-f0-9]{64}\\.(?:png|json)$'},kind:{const:'file'}}},
 expected:{type:'object',properties:{sourceRequestId:{type:'string',pattern:'^request\\.official\\.[a-f0-9]{64}$'}},
  required:['sourceRequestId'],additionalProperties:false},
}};
const cinematicFileDeletePayload={...fileDeletePayload,properties:{...fileDeletePayload.properties,
 target:{...fileDeletePayload.properties.target,properties:{root:{const:cinematicDeleteRoot},
  kind:{enum:['file','directory']},path:{type:'string',pattern:'^(?:scenes/[a-f0-9]{64}|sources/[a-f0-9]{64}\\.(?:json|png)|sequences/request\\.official\\.[a-f0-9]{64}|results/request\\.official\\.[a-f0-9]{64}\\.(?:json|mp4))$'}}},
 expected:{type:'object',properties:{sourceSha256:{type:'string',pattern:'^[a-f0-9]{64}$'}},required:['sourceSha256'],additionalProperties:false},
}};
const mapFileDeletePayload={...fileDeletePayload,properties:{...fileDeletePayload.properties,
 target:{...fileDeletePayload.properties.target,properties:{root:{const:mapDeleteRoot},
  kind:{const:'directory'},path:{type:'string',pattern:'^request\\.official\\.[a-f0-9]{64}$'}}},
 expected:{type:'object',properties:{officialRequestId:{type:'string',pattern:'^request\\.official\\.[a-f0-9]{64}$'},
  revision:{type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER}},required:['officialRequestId','revision'],additionalProperties:false},
}};
const backgroundLayerFileDeletePayload={...mapFileDeletePayload,properties:{...mapFileDeletePayload.properties,
 target:{...mapFileDeletePayload.properties.target,properties:{root:{const:backgroundLayerDeleteRoot},kind:{const:'directory'},
 path:{type:'string',pattern:'^background\\.layers\\.[a-f0-9]{64}$'}}}}};
const assemblyPropFileDeletePayload={...mapFileDeletePayload,properties:{...mapFileDeletePayload.properties,
 target:{...mapFileDeletePayload.properties.target,properties:{root:{const:assemblyPropDeleteRoot},kind:{const:'directory'},
 path:{type:'string',pattern:'^prop\\.assembly\\.[a-f0-9]{64}$'}}}}};
const actorFileDeletePayload={...mapFileDeletePayload,properties:{...mapFileDeletePayload.properties,
 target:{...mapFileDeletePayload.properties.target,properties:{...mapFileDeletePayload.properties.target.properties,
 root:{const:actorDeleteRoot}}}}};
const storyFileDeletePayload={...mapFileDeletePayload,properties:{...mapFileDeletePayload.properties,
 target:{...mapFileDeletePayload.properties.target,properties:{...mapFileDeletePayload.properties.target.properties,
 root:{const:storyDeleteRoot}}}}};
const propDocumentFileDeletePayload={...storyFileDeletePayload,properties:{...storyFileDeletePayload.properties,
 target:{...storyFileDeletePayload.properties.target,properties:{...storyFileDeletePayload.properties.target.properties,root:{const:propDocumentDeleteRoot}}}}};
const characterPlanFileDeletePayload={...mapFileDeletePayload,properties:{...mapFileDeletePayload.properties,
 target:{...mapFileDeletePayload.properties.target,properties:{root:{const:characterPlanDeleteRoot},kind:{const:'directory'},
  path:{type:'string',pattern:'^request[.]official[.][a-f0-9]{64}/plans/request[.]official[.][a-f0-9]{64}$'}}}}};
const assemblyFileDeletePayload={...mapFileDeletePayload,properties:{...mapFileDeletePayload.properties,
 target:{...mapFileDeletePayload.properties.target,properties:{...mapFileDeletePayload.properties.target.properties,
 root:{const:assemblyDeleteRoot}}},
}};
const audioDeletePayload={type:'object',properties:{
 schemaVersion:{const:audioDeleteSchema},projectId:{const:'binari'},officialRequestId:{type:'string',pattern:audioOfficialIdPattern,minLength:81,maxLength:81},
 },required:['schemaVersion','projectId','officialRequestId'],additionalProperties:false};
const audioSeparatePayload={type:'object',properties:{
 schemaVersion:{const:audioSeparateSchema},projectId:{const:'binari'},
 sourceOfficialRequestId:{type:'string',pattern:audioSeparateSourceIdPattern,minLength:81,maxLength:81},
 sourceSha256:{type:'string',pattern:audioSeparateShaPattern,minLength:64,maxLength:64},
 },required:['schemaVersion','projectId','sourceOfficialRequestId','sourceSha256'],additionalProperties:false};
const motionFbxPayload={type:'object',properties:{
 schemaVersion:{const:motionFbxSchema},projectId:{const:'binari'},presetId:{pattern:'^[a-z][a-z0-9-]{1,63}$',type:'string'},
 label:{type:'string',minLength:1,maxLength:120},posePreset:{enum:motionFbxPoses},
 fbxBase64:{type:'string',minLength:36,maxLength:maxFbxBytes*4/3},fbxSha256:{type:'string',pattern:'^[0-9a-f]{64}$'},
 },required:['schemaVersion','projectId','presetId','label','posePreset','fbxBase64','fbxSha256'],additionalProperties:false};
const metadataId={type:'string',pattern:'^request\\.official\\.[a-f0-9]{64}$'};
const exactObject=properties=>({type:'object',additionalProperties:false,required:Object.keys(properties),properties});
const typedFileUpdatePayload=(root,content,path=metadataId)=>exactObject({
 schemaVersion:{const:fileUpdateSchema},projectId:{const:'binari'},
 target:exactObject({root:{const:root},path,kind:{const:'metadata'}}),
 expected:exactObject({revision:{type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER-([assemblyUpdateRoot,titleUpdateRoot].includes(root)?2:1)},officialRequestId:metadataId}),
 content,
});

const placementHash={type:'string',pattern:'^[a-f0-9]{64}$'};
const placementBundle={type:'string',minLength:82,maxLength:82,pattern:'^background\\.layers\\.[a-f0-9]{64}$'};
const pixel=(minimum,maximum=16384)=>({type:'integer',minimum,maximum});
const placementRegion={...exactObject({x:pixel(0,2560),y:pixel(0,1440),width:pixel(1,2560),height:pixel(1,1440),angle:pixel(-180,180)}),
 required:['x','y','width','height']};
const placementRegions={type:'array',maxItems:16,items:placementRegion};
const placementEndpoint=exactObject({height:pixel(0,1440),scale:pixel(1,400)});
const placementContent={...exactObject({
 canvas:exactObject({width:{const:2560},height:{const:1440}}),
 assets:{type:'array',minItems:6,maxItems:6,items:{...exactObject({
  id:{enum:['sky','distant-scenery','whole-ground','scene-props','left-foreground-props','right-foreground-props']},
  sourceBundleId:placementBundle,sha256:placementHash,
  x:pixel(-16384),y:pixel(-16384),scale:pixel(1,400),visible:{type:'boolean'},
  heightBand:{...exactObject({start:pixel(0,2880),end:pixel(1,2880),left:pixel(0,5120),right:pixel(1,5120),angle:pixel(-180,180)}),required:['start','end']},
 }),required:['id','sourceBundleId','sha256','x','y','scale','visible']}},
 collisionOverrides:exactObject({clearances:placementRegions,extra:placementRegions}),
 actorPerspective:exactObject({start:placementEndpoint,end:placementEndpoint}),
 hillZones:exactObject({left:placementRegions,right:placementRegions}),
}),required:['canvas','assets']};

const tool={
 name:submitTool,description:'Register an exact typed NPC, NPC document add/update, concept category, BGM generation, sound-effect generation, BGM removal, BGM separation, 2D motion-preset conversion, selected NPC animation, or local map/assembly/Actor/Story workflow without executing it.',
 inputSchema:{type:'object',properties:{
  sourceId:{const:'local'},requestType:{enum:['npc.workflow',conceptCategoryRequestType,npcPlanningUpdateType,npcPlanningAddType,namedPortraitType,designType,eightType,directionRepairType,audioRequestType,audioEffectType,audioDeleteType,audioSeparateType,motionFbxType,npcAnimationRegenerateType,npcAnimationGenerateType,...mapTypes,...assemblyTypes,fileUpdateType,titleType,...actorTypes,...storyTypes]},
  idempotencyKey:{type:'string',minLength:1,maxLength:200},payload:{type:'object'},
 },required:['sourceId','requestType','idempotencyKey','payload'],additionalProperties:false,
 oneOf:[{properties:{requestType:{const:'npc.workflow'},payload:{oneOf:[npcLegacyPayload,npcSelectionPayload,npcBasicPayload,npcRepresentativeOnlyPayload]}}},
  {properties:{requestType:{const:conceptCategoryRequestType},payload:conceptPayload}},
  {properties:{requestType:{const:npcPlanningUpdateType},payload:npcPlanningUpdatePayload}},
  {properties:{requestType:{const:directionRepairType},payload:{type:'object',additionalProperties:false,
    required:['schemaVersion','projectId','npcId','portrait','target'],properties:{schemaVersion:{const:directionRepairSchema},projectId:{const:'binari'},
      npcId:{type:'string',pattern:eightNpcPattern},portrait:{type:'object',additionalProperties:false,required:['sourceId','sourceSha256','officialRequestId'],
       properties:{sourceId:{type:'string',pattern:eightIdPattern},sourceSha256:{type:'string',pattern:'^[a-f0-9]{64}$'},officialRequestId:{type:'string',pattern:'^request\\.official\\.[a-f0-9]{64}$'}}},
      target:{type:'object',additionalProperties:false,required:['direction','sha256'],properties:{direction:{enum:eightDirections.filter(d=>d!=='e'&&d!=='w')},sha256:{type:'string',pattern:'^[a-f0-9]{64}$'}}}}}}},
  {properties:{requestType:{const:eightType},payload:{type:'object',additionalProperties:false,
    required:['schemaVersion','projectId','npcId','portraits'],properties:{schemaVersion:{const:sixExpansionSchema},projectId:{const:'binari'},
      npcId:{type:'string',pattern:eightNpcPattern},portraits:{type:'array',minItems:1,maxItems:32,items:{type:'object',additionalProperties:false,
       required:['id','sha256'],properties:{id:{type:'string',pattern:eightIdPattern},sha256:{type:'string',pattern:'^[a-f0-9]{64}$'}}}}}}}},
  {properties:{requestType:{const:designType},payload:designPayloadSchema}},
  {properties:{requestType:{const:namedPortraitType},payload:{type:'object',additionalProperties:false,
    required:['schemaVersion','projectId',...namedPortraitAddFields],properties:{schemaVersion:{const:namedPortraitAddSchema},projectId:{const:'binari'},
      npcId:{type:'string',pattern:namedPortraitNpcPattern},name:{type:'string',minLength:1,maxLength:100},requirements:{type:'string',minLength:1,maxLength:3500}}}}},
  {properties:{requestType:{const:npcPlanningAddType},payload:npcPlanningAddPayload}},
  {properties:{requestType:{const:audioRequestType},payload:audioPayload}},
  {properties:{requestType:{const:audioEffectType},payload:audioEffectPayload}},
  {properties:{requestType:{const:audioDeleteType},payload:audioDeletePayload}},
  {properties:{requestType:{const:audioSeparateType},payload:audioSeparatePayload}},
  {properties:{requestType:{const:motionFbxType},payload:motionFbxPayload}},
  {properties:{requestType:{const:npcAnimationGenerateType},payload:npcAnimationGeneratePayload}},
  {properties:{requestType:{const:npcAnimationRegenerateType},payload:npcAnimationRegeneratePayload}},
  ...storyPayloadSchemas.map((payload,i)=>({properties:{requestType:{const:storyTypes[i]},payload}})),
  ...actorPayloadSchemas.map((payload,i)=>({properties:{requestType:{const:actorTypes[i]},payload}})),
  ...assemblyPayloadSchemas.map((payload,i)=>({properties:{requestType:{const:assemblyTypes[i===1?1:0]},payload}})),
  {properties:{requestType:{const:titleType},payload:titleGeneratePayloadSchema}},
  {properties:{requestType:{const:fileUpdateType},payload:{oneOf:[
    typedFileUpdatePayload(mapUpdateRoot,mapPayloadSchemas[1].properties.graph),typedFileUpdatePayload(assemblyUpdateRoot,assemblyContentSchema),
    typedFileUpdatePayload(titleUpdateRoot,titleMetaPayloadSchema),
    typedFileUpdatePayload(backgroundPlacementRoot,placementContent,placementBundle),
    exactObject({schemaVersion:{const:fileUpdateSchema},projectId:{const:'binari'},
     target:exactObject({root:{const:mapStartRoot},path:{const:puzzleRecipeTarget},kind:{const:'metadata'}}),
     expected:{oneOf:[exactObject({revision:{const:0},officialRequestId:{const:null}}),
      exactObject({revision:pixel(1,Number.MAX_SAFE_INTEGER-1),officialRequestId:metadataId})]},
     content:exactObject({recipes:{type:'array',items:{type:'object'}}})}),
    exactObject({schemaVersion:{const:fileUpdateSchema},projectId:{const:'binari'},
     target:exactObject({root:{const:mapStartRoot},path:{const:ritualAssemblyTarget},kind:{const:'metadata'}}),
     expected:{oneOf:[exactObject({revision:{const:0},officialRequestId:{const:null}}),
      exactObject({revision:pixel(1,Number.MAX_SAFE_INTEGER-1),officialRequestId:metadataId})]},
     content:exactObject({type:{const:ritualAssemblyType},mapStart:{type:'object'},portals:{type:'object'},
      puzzles:{type:'array',minItems:1,items:{type:'object'}},effects:{type:'array',items:{type:'object'}},production:{type:'object'}})}),
    exactObject({schemaVersion:{const:fileUpdateSchema},projectId:{const:'binari'},
     target:exactObject({root:{const:mapStartRoot},path:{const:mapPortalTarget},kind:{const:'metadata'}}),
     expected:{oneOf:[exactObject({revision:{const:0},officialRequestId:{const:null}}),
      exactObject({revision:pixel(1,Number.MAX_SAFE_INTEGER-1),officialRequestId:metadataId})]},
     content:exactObject({
      startMap:exactObject({revision:pixel(1,Number.MAX_SAFE_INTEGER-1),officialRequestId:metadataId}),
      portals:{type:'array',maxItems:96,items:exactObject({
       id:{type:'string',pattern:'^portal-[a-z0-9]{1,32}$'},from:placementBundle,to:placementBundle,
       point:exactObject({x:pixel(0,1000),y:pixel(0,1000)}),arrival:exactObject({x:pixel(0,1000),y:pixel(0,1000)}),range:pixel(8,360),
      })},
     })}),
    exactObject({schemaVersion:{const:fileUpdateSchema},projectId:{const:'binari'},
     target:exactObject({root:{const:mapStartRoot},path:{const:mapStartTarget},kind:{const:'metadata'}}),
     expected:{oneOf:[exactObject({revision:{const:0},officialRequestId:{const:null}}),
      exactObject({revision:pixel(1,Number.MAX_SAFE_INTEGER-1),officialRequestId:metadataId})]},
     content:exactObject({
      layers:{type:'array',maxItems:24,items:exactObject({bundleId:placementBundle,
       placementRevision:pixel(1,Number.MAX_SAFE_INTEGER-1),placementOfficialRequestId:metadataId})},
      start:{oneOf:[{type:'null'},exactObject({bundleId:placementBundle,x:pixel(0,1000),y:pixel(0,1000)})]},
     })}),

    exactObject({schemaVersion:{const:fileUpdateSchema},projectId:{const:'binari'},target:exactObject({
      root:{const:spriteUpdateRoot},path:{type:'string',pattern:spriteTargetPattern},kind:{const:'spritesheet'}}),
      expected:exactObject({revision:{type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER-1},officialRequestId:metadataId}),
      content:exactObject({sha256:{type:'string',pattern:'^[a-f0-9]{64}$'},offsets:{type:'array',minItems:9,maxItems:9,items:exactObject({
        x:{type:'integer',minimum:-448,maximum:448},y:{type:'integer',minimum:-352,maximum:352}})}})}),
  ]}}},
  ...mapTypes.map((type,i)=>({properties:{requestType:{const:type},payload:mapPayloadSchemas[i]}}))]},
 outputSchema:{type:'object',properties:{officialRequestId:{type:'string',pattern:'^request\\.official\\.[a-f0-9]{64}$'},
  status:{const:'registered'}},required:['officialRequestId','status'],additionalProperties:false},
 annotations:{readOnlyHint:false,destructiveHint:false,idempotentHint:true,openWorldHint:false},
};
function addPropImage(tool){
 return {...tool,inputSchema:{...tool.inputSchema,properties:{...tool.inputSchema.properties,
  requestType:{enum:[...tool.inputSchema.properties.requestType.enum,propImageType]}},
  oneOf:[...tool.inputSchema.oneOf,{properties:{requestType:{const:propImageType},payload:propImagePayloadSchema}}]}};
}
const cancel={
 name:cancelTool,description:'Mark one exact locally registered request cancelled, keeping its record and payload.',
 inputSchema:{type:'object',properties:{officialRequestId:tool.outputSchema.properties.officialRequestId},
  required:['officialRequestId'],additionalProperties:false},
 outputSchema:{...tool.outputSchema,properties:{...tool.outputSchema.properties,status:{const:'cancelled'}}},
 annotations:{readOnlyHint:false,destructiveHint:false,idempotentHint:true,openWorldHint:false},
};
const rowFields=['officialRequestId','sourceId','projectId','requestType','schemaVersion','status','registeredAt','targetNpcId','targetName'];
const list={
 name:listTool,description:'List a bounded page of official requests for local OPS, without their payloads.',
 inputSchema:{type:'object',properties:{
  status:{enum:statuses},limit:{type:'integer',minimum:1,maximum:maxLimit,default:defaultLimit},
  cursor:{type:'string',minLength:1,maxLength:maxCursor},
 },additionalProperties:false},
 outputSchema:{type:'object',properties:{
  requests:{type:'array',items:{type:'object',properties:{
   ...Object.fromEntries(rowFields.map(k=>[k,{type:'string'}])),
   status:{enum:statuses},registeredAt:{type:'integer',minimum:0},failureReason:{const:unsupportedReason},
  },required:rowFields,additionalProperties:false}},
  nextCursor:{type:['string','null']},
 },required:['requests','nextCursor'],additionalProperties:false},
 annotations:{readOnlyHint:true,destructiveHint:false,idempotentHint:true,openWorldHint:false},
};
const workflowFields=['officialRequestId','projectId','requestType','schemaVersion','payload','payloadSha256','status','registeredAt'];
const workflowList={
 name:workflowListTool,description:'Read a bounded Planner intake page, settling authoritative unsupported pending rows without executing them.',
 inputSchema:{...list.inputSchema,properties:{limit:list.inputSchema.properties.limit,cursor:list.inputSchema.properties.cursor}},
 outputSchema:{...list.outputSchema,properties:{...list.outputSchema.properties,
  requests:{type:'array',items:{type:'object',properties:{
   ...Object.fromEntries(workflowFields.map(k=>[k,{type:'string'}])),
   payload:{type:'object'},payloadSha256:{type:'string',pattern:'^[a-f0-9]{64}$'},
   status:{const:'registered'},registeredAt:{type:'integer',minimum:0},sourceId:{const:'space'},sourceKey:{type:'string',pattern:spaceQueueIdPattern},
  },required:workflowFields,additionalProperties:false}},
 }},
 annotations:{...list.annotations,readOnlyHint:false},
};
const updateStatus={
 name:updateStatusTool,description:'Record an allowed workflow status transition for one exact official request.',
 inputSchema:{type:'object',properties:{officialRequestId:tool.outputSchema.properties.officialRequestId,
  status:{enum:workflowStatuses}},required:['officialRequestId','status'],additionalProperties:false},
 outputSchema:{...tool.outputSchema,properties:{...tool.outputSchema.properties,status:{enum:workflowStatuses}}},
 annotations:tool.annotations,
};
const siteToolSchema={
 name:'request_submit_space',description:'Verify one typed request via the configured owner Space MCP before local intake or exact replay.',
 inputSchema:{type:'object',properties:{queueId:{type:'string',pattern:spaceQueueIdPattern}},
  required:['queueId'],additionalProperties:false},
 outputSchema:{...tool.outputSchema,properties:{...tool.outputSchema.properties,status:{enum:statuses},
  registeredAt:{type:'integer',minimum:0}},required:['officialRequestId','status','registeredAt']},
 annotations:tool.annotations,
};
const toolBindings=new Map([
 [submitTool,['register','OFFICIAL_REQUEST_REGISTER_FAILED']],
 [cancelTool,['cancel','OFFICIAL_REQUEST_CANCEL_FAILED']],
 [listTool,['list','OFFICIAL_REQUEST_LIST_FAILED']],
 [workflowListTool,['workflowList','OFFICIAL_REQUEST_WORKFLOW_LIST_FAILED']],
 [updateStatusTool,['updateStatus','OFFICIAL_REQUEST_STATUS_UPDATE_FAILED']],
]);
function send(res,status,body,headers={}){
 const raw=body===undefined?Buffer.alloc(0):Buffer.from(JSON.stringify(body));
 res.writeHead(status,{'Content-Type':'application/json; charset=utf-8','Content-Length':String(raw.length),
  'X-Content-Type-Options':'nosniff','Cache-Control':'no-store',...headers}).end(raw);
}
const result=(res,id,value)=>send(res,200,{jsonrpc:'2.0',id,result:value});
const rpcError=(res,id,code,message,status=200)=>send(res,status,{jsonrpc:'2.0',id,error:{code,message}});
const text=value=>[{type:'text',text:JSON.stringify(value)}];
function allowed(req,port){
 return req.socket.localAddress==='127.0.0.1'&&req.socket.remoteAddress==='127.0.0.1'&&
  req.headers.host==='127.0.0.1:'+port&&
  !['origin','cookie','sec-fetch-site','transfer-encoding','forwarded','x-forwarded-for','x-forwarded-host','x-forwarded-proto'].some(h=>req.headers[h]!==undefined);
}
async function body(req){
 const len=req.headers['content-length'];
 if(typeof len!=='string'||!/^\d+$/.test(len)||Number(len)>maxAttachmentBody||Number(len)<1)throw Error();
 const media=req.headers['content-type'];
 if(typeof media!=='string'||!/^application\/json(?:\s*;|$)/i.test(media))throw Error();
 const chunks=[];let size=0;
 for await(const chunk of req){
  size+=chunk.length;
  if(size>Number(len))throw Error();
  chunks.push(chunk);
 }
 if(size!==Number(len))throw Error();
 const value=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(Buffer.concat(chunks,size)));
 if(size>maxBody&&!(value?.method==='tools/call'&&value.params?.name===submitTool&&
   value.params.arguments?.requestType===motionFbxType))throw Error();
 return value;
}
function addPropFamily(tool,kind,payload){
 return {...tool,inputSchema:{...tool.inputSchema,properties:{...tool.inputSchema.properties,
  requestType:{enum:[...tool.inputSchema.properties.requestType.enum,kind]}},
  oneOf:[...tool.inputSchema.oneOf,{properties:{requestType:{const:kind},payload}}]}};
}
export async function requestMcp(req,res,inbox,{readSpaceRequest,propImageEnabled=false,propImageReadiness,propGenerateEnabled=false,propGenerateMotionEnabled=false,propAnimationEnabled=propGenerateMotionEnabled,propAnimationReadiness,propMutationsEnabled=false,propPackageReadiness,cinematicEnabled=false,cinematicReadiness,cinematicSourceReadiness,cinematicLegacyAdmission=true,cinematicSequenceReadiness,cinematicSequenceSourceReadiness,cinematicPlaybackReadiness,cinematicPlaybackTargetReadiness,cinematicOperationReadiness,backgroundAnimationReferencesReadiness,fileDeleteReadiness,ttsVoiceReadiness,ttsDialogueReadiness,npcI2vReadiness,npcSpriteReadiness,npcSpriteUpscaleReadiness,npcSpriteRedrawReadiness,backgroundLayerReadiness}={}){
 if(!allowed(req,req.socket.localPort))return send(res,403,{error:'REQUEST_MCP_LOOPBACK_REQUIRED'});
 if(req.url!=='/mcp')return send(res,404,{error:'NOT_FOUND'});
 if(req.method!=='POST')return send(res,405,{error:'REQUEST_MCP_POST_ONLY'},{Allow:'POST'});
 const accepted=new Set(String(req.headers.accept??'').toLowerCase().split(',').map(v=>v.split(';',1)[0].trim()));
 if(!accepted.has('application/json')||!accepted.has('text/event-stream'))return send(res,406,{error:'REQUEST_MCP_ACCEPT_REQUIRED'});
 if(req.headers['mcp-session-id']!==undefined||
   req.headers['mcp-protocol-version']!==undefined&&req.headers['mcp-protocol-version']!==version)
  return send(res,400,{error:'REQUEST_MCP_PROTOCOL_INVALID'});
 let m;
 try{m=await body(req);}catch{return rpcError(res,null,-32700,'Invalid JSON or body',400);}
 if(!object(m)||m.jsonrpc!=='2.0'||typeof m.method!=='string'||
   Object.keys(m).some(k=>!['jsonrpc','id','method','params'].includes(k))||
   Object.hasOwn(m,'id')&&!(typeof m.id==='string'||Number.isSafeInteger(m.id)))
  return rpcError(res,null,-32600,'Invalid request',400);
 if(!Object.hasOwn(m,'id'))return send(res,202); // Never executes a request via notifications.
 const {id,method,params={}}=m;
 if(!object(params))return rpcError(res,id,-32602,'Invalid parameters');
 if(method==='initialize'){
  if(!object(params.capabilities)||!object(params.clientInfo)||typeof params.protocolVersion!=='string'||
    typeof params.clientInfo.name!=='string'||typeof params.clientInfo.version!=='string')
   return rpcError(res,id,-32602,'Invalid initialize parameters');
  return result(res,id,{protocolVersion:version,capabilities:{tools:{}},serverInfo:{name:'vinus-request-service',version:'1.0.0'}});
 }
 if(method==='ping'&&!Object.keys(params).length)return result(res,id,{});
 const cinematicReady=async()=>cinematicEnabled===true&&typeof cinematicReadiness==='function'&&await cinematicReadiness()===true;
 const sequenceReady=async()=>cinematicEnabled===true&&typeof cinematicSequenceReadiness==='function'&&await cinematicSequenceReadiness()===true;
 const playbackReady=async()=>cinematicEnabled===true&&typeof cinematicPlaybackReadiness==='function'&&await cinematicPlaybackReadiness()===true;
 const packageReady=async()=>propGenerateEnabled===true&&(!propPackageReadiness||await propPackageReadiness()===true);
 const animationReady=async()=>propAnimationEnabled===true&&(!propAnimationReadiness||await propAnimationReadiness()===true);
 const deleteReady=async(root)=>typeof fileDeleteReadiness==='function'&&await fileDeleteReadiness(root)===true;
 const ready=async()=>propImageEnabled===true&&(!propImageReadiness||await propImageReadiness()===true);
 const dialogueReady=async()=>typeof ttsDialogueReadiness==='function'&&await ttsDialogueReadiness()===true;
 const voiceReady=async()=>typeof ttsVoiceReadiness==='function'&&await ttsVoiceReadiness()===true;
 const layerReady=async(type)=>typeof backgroundLayerReadiness==='function'&&await backgroundLayerReadiness(type)===true;
 if(method==='tools/list'&&!Object.keys(params).length){
  let submit=await ready()?addPropImage(tool):tool;
  for(const type of layerPublicTypes)if(await layerReady(type))submit=addPropFamily(submit,type,layerJsonSchemas[type]);
  if(await layerReady(adaptiveLayerType))submit=addPropFamily(submit,adaptiveLayerType,adaptiveRequestJsonSchema);
  if(await npcSpriteReadiness?.()===true)submit=addPropFamily(submit,spriteType,spritePayloadSchema);
  if(await npcSpriteUpscaleReadiness?.()===true)submit=addPropFamily(submit,spriteUpscaleType,spriteUpscalePayloadSchema);
  if(await npcSpriteRedrawReadiness?.()===true)submit=addPropFamily(submit,redrawType,redrawPayloadSchema);
  if(await npcI2vReadiness?.()===true)submit=addPropFamily(submit,npcI2vType,npcI2vPayloadSchema);
  if(await voiceReady())submit=addPropFamily(submit,ttsVoiceType,ttsPayload[ttsVoiceType]);
  if(await dialogueReady())submit=addPropFamily(submit,ttsDialogueType,ttsPayload[ttsDialogueType]);
  const deleteShapes=[];
  if(await deleteReady(propDeleteRoot))deleteShapes.push(fileDeletePayload);
  if(await deleteReady(npcDeleteRoot))deleteShapes.push(npcFileDeletePayload);
  if(await deleteReady(npcAnimationItemDeleteRoot))deleteShapes.push(npcAnimationItemFileDeletePayload);
  if(await deleteReady(npcDesignVariantDeleteRoot))deleteShapes.push(npcDesignVariantFileDeletePayload);
  if(await deleteReady(npcPortraitGroupDeleteRoot))deleteShapes.push(npcPortraitGroupFileDeletePayload);
  if(await deleteReady(motionPresetDeleteRoot))deleteShapes.push(motionPresetFileDeletePayload);
  for(const root of [uiDeleteRoot,titleDeleteRoot,effectDeleteRoot,ttsDeleteRoot])if(await deleteReady(root))deleteShapes.push(uiCatalogFileDeletePayload(root));
  if(await deleteReady(backgroundDeleteRoot))deleteShapes.push(backgroundFileDeletePayload);
  if(await deleteReady(cinematicDeleteRoot))deleteShapes.push(cinematicFileDeletePayload);
  if(await deleteReady(backgroundLayerDeleteRoot))deleteShapes.push(backgroundLayerFileDeletePayload);
  if(await deleteReady(assemblyPropDeleteRoot))deleteShapes.push(assemblyPropFileDeletePayload);
  if(await deleteReady(mapDeleteRoot))deleteShapes.push(mapFileDeletePayload);
  if(await deleteReady(assemblyDeleteRoot))deleteShapes.push(assemblyFileDeletePayload);
  if(await deleteReady(actorDeleteRoot))deleteShapes.push(actorFileDeletePayload);
  if(await deleteReady(storyDeleteRoot))deleteShapes.push(storyFileDeletePayload);
  if(await deleteReady(propDocumentDeleteRoot))deleteShapes.push(propDocumentFileDeletePayload);
  if(await deleteReady(characterPlanDeleteRoot))deleteShapes.push(characterPlanFileDeletePayload);
  if(deleteShapes.length)submit=addPropFamily(submit,fileDeleteType,deleteShapes.length===1?deleteShapes[0]:{oneOf:deleteShapes});
  if(cinematicLegacyAdmission&&await cinematicReady())submit=addPropFamily(submit,cinematicType,cinematicPayloadSchema);
  if(await sequenceReady())submit=addPropFamily(submit,cinematicSequenceType,cinematicSequencePayloadSchema);
  if(await playbackReady())submit=addPropFamily(submit,cinematicPlaybackType,cinematicPlaybackRequestPayloadSchema);
  if(typeof cinematicOperationReadiness==='function'){
   const results=await Promise.all(extraCinematicTypes.filter(type=>type!==backgroundPixelType&&(cinematicEnabled===true||uiAssetTypes.includes(type))).map(async type=>[type,await cinematicOperationReadiness(type)===true]));
   for(const [type,ready] of results)if(ready)submit=addPropFamily(submit,type,currentBackgroundRequestSchema(type));
  }
  if(await packageReady()){
   const generate=propGenerateMotionEnabled===true?propGeneratePayloadSchema:{...propGeneratePayloadSchema,
    properties:{...propGeneratePayloadSchema.properties,motion:{const:'still'}}};
   submit=addPropFamily(submit,propGenerateType,generate);
   if(propMutationsEnabled===true){
    submit=addPropFamily(submit,propScaleType,propScalePayloadSchema);
    if(await animationReady())submit=addPropFamily(submit,propAnimationType,propAnimationPayloadSchema);
   }
  }
  return result(res,id,{tools:[submit,cancel,list,workflowList,updateStatus,...(await layerReady(layerImageType)?[layerPlannerToolSchema]:[]),...(readSpaceRequest?[siteToolSchema]:[])]});
 }
 if(method!=='tools/call')return rpcError(res,id,-32601,'Method not found');
 const site=readSpaceRequest&&params.name===siteToolSchema.name;
 const binding=site?['registerSpace','OFFICIAL_REQUEST_SPACE_FAILED']:params.name===layerPlannerSubmitTool?['registerLayerChild','OFFICIAL_REQUEST_REGISTER_FAILED']:toolBindings.get(params.name);
 if(!binding||!Object.hasOwn(params,'arguments')||
    Object.keys(params).some(k=>!['name','arguments','_meta'].includes(k)))
  return rpcError(res,id,-32602,'Unknown tool or invalid tool call');
 try{
  const args=site?await verifiedSpaceRequest(params.arguments,readSpaceRequest):params.arguments;
  if(args?.requestType===adaptiveLayerType&&(site||params.name!==submitTool||args.payload?.source!==null||!await layerReady(adaptiveLayerType)))throw Error(layerUnavailable);
  if(params.name===layerPlannerSubmitTool&&!await layerReady(layerImageType))throw Error(layerUnavailable);
  if((site||params.name===submitTool)&&layerTypes.includes(args?.requestType)&&
   (!layerPublicTypes.includes(args.requestType)||!await layerReady(args.requestType)))throw Error(layerUnavailable);
  if(args?.requestType===redrawType&&(site||params.name===submitTool)&&await npcSpriteRedrawReadiness?.()!==true)throw Error('NGS_NPC_SPRITESHEET_FRAME_REDRAW_UNAVAILABLE');
  if(args?.requestType===spriteUpscaleType&&(site||params.name===submitTool)&&await npcSpriteUpscaleReadiness?.()!==true)throw Error('NGS_NPC_SPRITESHEET_UPSCALE_UNAVAILABLE');
  if(args?.requestType===spriteType&&(site||params.name===submitTool)&&await npcSpriteReadiness?.()!==true)throw Error('NGS_NPC_SPRITESHEET_UNAVAILABLE');
  if((site||params.name===submitTool)&&args?.requestType===npcI2vType&&await npcI2vReadiness?.()!==true)throw Error('NGS_NPC_I2V_UNAVAILABLE');
  if((site||params.name===submitTool)&&(args?.requestType===ttsVoiceType&&!await voiceReady()||args?.requestType===ttsDialogueType&&!await dialogueReady()))throw Error('NGS_AUDIO_TTS_UNAVAILABLE');
  if((site||params.name===submitTool)&&args?.requestType===propRegenerateType)throw Error(propRegenerateRetired);
  if(npcScaleTypes.includes(args?.requestType))throw Error('NGS_NPC_ANIMATION_SCALE_RETIRED');
  if(!site&&params.name===submitTool&&args?.requestType===eightType&&args.payload?.schemaVersion!==sixExpansionSchema)
   throw Error('NGS_NPC_PORTRAIT_SIX_WAY_REQUIRED');
  if(!site&&params.name===submitTool&&args?.requestType===directionRepairType&&
     ['e','w'].includes(args.payload?.target?.direction))
   throw Error('NGS_NPC_PORTRAIT_SIX_WAY_REQUIRED');
  if(!site&&params.name===submitTool&&args?.requestType===npcAnimationGenerateType&&args.payload?.schemaVersion!==npcAnimationFinalSchema)
   throw Error('NGS_NPC_ANIMATION_GENERATE_VERSION_RETIRED');
  if((site||params.name===submitTool)&&args?.requestType===fileDeleteType){
   const payload=site?JSON.parse(args.payload):args.payload;
   validateFileDelete(payload,'binari');
   if(!await deleteReady(payload.target.root))throw Error('NGS_FILE_DELETE_UNAVAILABLE');
  }
  if((site||params.name===submitTool)&&args?.requestType===propImageType&&propImageReadiness&&!await ready())throw Error(propImageUnavailable);
  if((site||params.name===submitTool)&&propTypes.includes(args?.requestType)&&!await packageReady())throw Error(propGenerateUnavailable);
  if((site||params.name===submitTool)&&args?.requestType===propAnimationType&&!await animationReady())throw Error(propGenerateMotionUnavailable);
  if((site||params.name===submitTool)&&args?.requestType===cinematicType){
   if(!cinematicLegacyAdmission)throw Error(cinematicLegacyRetired);
   const payload=site?JSON.parse(args.payload):args.payload;
   validateCinematic(payload,'binari');
   if(!await cinematicReady()||typeof cinematicSourceReadiness!=='function')throw Error(cinematicUnavailable);
   const pin=await cinematicSourceReadiness(payload.sourceSha256);
   if(pin!==true)throw Error(pin===null?cinematicSourceMissing:cinematicUnavailable);
  }
  if((site||params.name===submitTool)&&args?.requestType===cinematicSequenceType){
   const payload=site?JSON.parse(args.payload):args.payload;
   validateCinematicSequence(payload,'binari');
   if(!await sequenceReady()||typeof cinematicSequenceSourceReadiness!=='function')throw Error(cinematicUnavailable);
   const pin=await cinematicSequenceSourceReadiness(payload.sourceSha256);
   if(pin!==true)throw Error(pin===null?cinematicSourceMissing:cinematicUnavailable);
  }
  if((site||params.name===submitTool)&&args?.requestType===cinematicPlaybackType){
   const payload=site?JSON.parse(args.payload):args.payload;
   validateCinematicPlaybackUpdate(payload,'binari');
   if(!await playbackReady()||typeof cinematicPlaybackTargetReadiness!=='function')throw Error(cinematicUnavailable);
   const pin=await cinematicPlaybackTargetReadiness(payload.sequenceId,payload.expectedRevision);
   if(pin!==true)throw Error(pin===null?cinematicSourceMissing:pin==='stale'?cinematicPlaybackStale:cinematicUnavailable);
  }
  if((site||params.name===submitTool)&&extraCinematicTypes.includes(args?.requestType)){
   const type=args.requestType,payload=site?JSON.parse(args.payload):args.payload;
   if(type===backgroundPixelType)throw Error(cinematicInvalid);
   validateExtraCinematic(payload,'binari',type);
   if((cinematicEnabled!==true&&!uiAssetTypes.includes(type))||typeof cinematicOperationReadiness!=='function'||await cinematicOperationReadiness(type)!==true)
    throw Error(cinematicUnavailable);
   if(type===backgroundAnimationType){
    if(!validBackgroundAnimationLoop(payload))throw Error(cinematicInvalid);
    if(typeof backgroundAnimationReferencesReadiness!=='function')throw Error(cinematicUnavailable);
    const pin=await backgroundAnimationReferencesReadiness(payload);
    if(pin!==true)throw Error(pin===null?cinematicSourceMissing:cinematicUnavailable);
   }
  }
  let value=await inbox[binding[0]](args);
  // Keep cursor semantics intact when PDS goes down. Suppress pending formal
  // prop work without dropping or marking it; unrelated rows still advance.
  if(params.name===workflowListTool&&propPackageReadiness&&value.requests.some(row=>propTypes.includes(row.requestType))&&!await packageReady())
    value={...value,requests:value.requests.filter(row=>!propTypes.includes(row.requestType))};
  if(params.name===workflowListTool&&value.requests.some(row=>row.requestType===propAnimationType)&&!await animationReady())
    value={...value,requests:value.requests.filter(row=>row.requestType!==propAnimationType)};
  return result(res,id,{isError:false,content:text(value),structuredContent:value});
 }catch(err){
  const matched=Object.hasOwn(known,err?.message);
  const fallback=binding[1];
  const failure={error:matched?err.message:fallback,status:matched?known[err.message]:503};
  return result(res,id,{isError:true,content:text(failure),structuredContent:failure});
 }
}
