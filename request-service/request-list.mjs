import {cardAuthoringTypes} from './card-authoring-envelope.mjs';
import {designType} from './npc-design-contract.mjs';
import {requestType as adaptiveLayerType} from '../workflow-planner/adaptive-background-plan.mjs';
import {layerTypes,layerCreateType,layerUpdateType,layerImageType} from './background-layer-envelope.mjs';
import {spriteType,spriteUpscaleType} from './npc-spritesheet-contract.mjs';
import {npcI2vType} from './npc-i2v-contract.mjs';
import {ttsVoiceType,ttsDialogueType} from './audio-tts-envelope.mjs';
import {npcScaleTypes} from './npc-animation-scale-envelope.mjs';
import {eightType,eightSchema,sixRawSchema,eightNpcPattern,eightIdPattern,eightInputs,eightRef,validateEight} from './portrait-eight-contract.mjs';
import {namedPortraitType} from './named-portrait-contract.mjs';
import {storyTypes} from './story-contract.mjs';
import {actorTypes} from './actor-contract.mjs';
import {titleType} from './title-contract.mjs';
import {redrawType} from "./npc-spritesheet-redraw.mjs";
import {motionFbxType} from './motion-preset-generate.mjs';
import {fileUpdateType} from './file-update-envelope.mjs';
import {assemblyTypes} from './assembly-contract.mjs';
import {mapTypes} from './map-contract.mjs';
/** Operator views and bounded Planner handoff of the official request ledger. */
import {sha,workflowStatuses} from './one-stop-envelope.mjs';
import {canonicalWorkflowPayload,knownWorkflowSchema,workflowProjectSql} from './request-envelope.mjs';
import {conceptCategoryRequestType} from './concept-category-envelope.mjs';
import {npcPlanningUpdateType} from './npc-planning-update-envelope.mjs';
import {npcPlanningAddType} from './npc-planning-add-envelope.mjs';
import {audioEffectType} from './audio-effect-envelope.mjs';
import {audioRequestType} from './audio-generate-envelope.mjs';
import {motion2DRequestType} from './motion-preset-convert-2d-envelope.mjs';
import {npcAnimationRegenerateType,npcAnimationGenerateType} from './npc-animation-regenerate-envelope.mjs';
import {audioDeleteType} from './audio-delete-envelope.mjs';
import {fileDeleteType} from './file-delete-envelope.mjs';
import {audioSeparateType} from './audio-separate-envelope.mjs';
import {allowedWorkflowSourceSql} from './space-intake.mjs';
import {createPendingRetirement,unsupportedReason} from './pending-unsupported.mjs';
import {propTypes,propGenerateType,propRegenerateType,propScaleType,propAnimationType} from './prop-generate-envelope.mjs';
import {cinematicType,cinematicSequenceType,cinematicPlaybackType,allCinematicTypes,cinematicSourceType,cinematicCropType,cinematicUpscaleType,backgroundUpscaleType,uiAssetTypes,backgroundPixelType,backgroundVisionType,backgroundAnimationType,cinematicArchiveType,propAnimationRemoveType} from './cinematic-envelope.mjs';
import {propImageType} from './prop-image-envelope.mjs';
// Historical label only; there is no intake or job for this type.
const retiredBackgroundSourceType='background.source.generate';
export const listTool='request_list',workflowListTool='request_workflow_list';
export const statuses=Object.freeze(['registered',...workflowStatuses,'cancelled']);
export const defaultLimit=50,maxLimit=100,maxCursor=160;
const int=(v,min)=>Number.isSafeInteger(v)&&v>=min;
const encode=value=>Buffer.from(JSON.stringify(value)).toString('base64url');

function readCursor(value,scope,invalid){
 if(typeof value!=='string'||!value.length||value.length>maxCursor||/[^A-Za-z0-9_-]/.test(value))throw invalid();
 let cursor;
 try{cursor=JSON.parse(Buffer.from(value,'base64url').toString());}catch{throw invalid();}
 if(!Array.isArray(cursor)||cursor.length!==5||cursor[0]!==1||cursor[1]!==scope||
    !int(cursor[2],1)||!int(cursor[3],0)||!int(cursor[4],1)||cursor[4]>cursor[2]||encode(cursor)!==value)throw invalid();
 return cursor;
}
const basic=`rowid AS internalRowId, official_request_id AS officialRequestId,
  project_id AS projectId, request_type AS requestType, schema_version AS schemaVersion,
  state AS status, registered_at AS registeredAt`;
// targetNpcId is the legacy OPS display key. Keep its DTO stable for old
// clients; the typed request family distinguishes a category target from an NPC.
const terminalReason=`(SELECT reason FROM official_request_terminal_reasons
 WHERE official_request_id=official_requests.official_request_id AND official_requests.state='failed')`;
const operatorFields=`${basic}, source_id AS sourceId, ${terminalReason} AS failureReason,
  coalesce(CASE WHEN ${terminalReason}='${unsupportedReason}' THEN official_request_id
  ELSE CASE request_type WHEN '${conceptCategoryRequestType}' THEN json_extract(payload_json,'$.categoryId')
   ${cardAuthoringTypes.map(t=>"WHEN '"+t+"' THEN coalesce(json_extract(payload_json,'$.target.id'),json_extract(payload_json,'$.source.id'),json_extract(payload_json,'$.parent.id'),official_request_id)").join(' ')}
   WHEN '${npcPlanningUpdateType}' THEN json_extract(payload_json,'$.npcId')
   WHEN 'npc.portrait.regenerate-direction' THEN json_extract(payload_json,'$.npcId')
   WHEN '${eightType}' THEN json_extract(payload_json,'$.npcId')
   WHEN '${designType}' THEN coalesce(json_extract(payload_json,'$.npcId'), 'npc.design-'||substr(official_request_id,-64))
   WHEN '${namedPortraitType}' THEN json_extract(payload_json,'$.npcId')
   WHEN '${npcPlanningAddType}' THEN json_extract(payload_json,'$.npcId')
   WHEN '${audioRequestType}' THEN json_extract(payload_json,'$.conceptId')
   WHEN '${ttsVoiceType}' THEN official_request_id
   WHEN '${ttsDialogueType}' THEN json_extract(payload_json,'$.npcId')
   WHEN '${audioEffectType}' THEN official_request_id
   WHEN '${audioDeleteType}' THEN json_extract(payload_json,'$.officialRequestId')
   WHEN '${npcScaleTypes[0]}' THEN json_extract(payload_json,'$.npcId')
   WHEN '${npcScaleTypes[1]}' THEN json_extract(payload_json,'$.npcId')
   WHEN '${fileDeleteType}' THEN json_extract(payload_json,'$.target.path')
   WHEN '${audioSeparateType}' THEN json_extract(payload_json,'$.sourceOfficialRequestId')
   WHEN '${propRegenerateType}' THEN json_extract(payload_json,'$.propId')
   WHEN '${propScaleType}' THEN json_extract(payload_json,'$.propId')
   WHEN '${spriteType}' THEN json_extract(payload_json,'$.npcId')
   WHEN '${spriteUpscaleType}' THEN json_extract(payload_json,'$.npcId')
   WHEN '${npcI2vType}' THEN json_extract(payload_json,'$.npcId')
   WHEN '${propAnimationType}' THEN json_extract(payload_json,'$.propId')
   WHEN '${cinematicType}' THEN official_request_id
   WHEN '${cinematicSequenceType}' THEN official_request_id
   WHEN '${cinematicUpscaleType}' THEN json_extract(payload_json,'$.sequenceId')
   WHEN '${backgroundUpscaleType}' THEN json_extract(payload_json,'$.sequenceId')
   WHEN '${cinematicCropType}' THEN json_extract(payload_json,'$.sourceSha256')
   WHEN '${cinematicPlaybackType}' THEN json_extract(payload_json,'$.sequenceId')
   ${uiAssetTypes.map(t=>"WHEN '"+t+"' THEN official_request_id").join(' ')}
   WHEN '${cinematicSourceType}' THEN official_request_id
   WHEN '${retiredBackgroundSourceType}' THEN official_request_id
   WHEN 'prop.assembly.generate' THEN official_request_id
   WHEN 'prop.assembly.revise' THEN json_extract(payload_json,'$.targetId')
   WHEN '${adaptiveLayerType}' THEN official_request_id
   WHEN '${layerCreateType}' THEN official_request_id
   WHEN '${layerUpdateType}' THEN json_extract(payload_json,'$.targetId')
   WHEN '${layerImageType}' THEN json_extract(payload_json,'$.bundleId')
   WHEN '${backgroundVisionType}' THEN official_request_id
   WHEN '${backgroundPixelType}' THEN official_request_id
   WHEN '${backgroundAnimationType}' THEN official_request_id
   WHEN '${cinematicArchiveType}' THEN official_request_id
   WHEN '${propAnimationRemoveType}' THEN json_extract(payload_json,'$.propId')
   WHEN '${propGenerateType}' THEN json_extract(payload_json,'$.propId')
   WHEN '${propImageType}' THEN json_extract(payload_json,'$.propId')
   WHEN '${motion2DRequestType}' THEN json_extract(payload_json,'$.variantPresetId')
   WHEN '${npcAnimationGenerateType}' THEN json_extract(payload_json,'$.npcId')
   WHEN '${npcAnimationRegenerateType}' THEN json_extract(payload_json,'$.npcId')
   WHEN '${storyTypes[0]}' THEN official_request_id
   WHEN '${storyTypes[1]}' THEN json_extract(payload_json,'$.storyId')
   WHEN '${storyTypes[2]}' THEN json_extract(payload_json,'$.storyId')
   WHEN '${storyTypes[3]}' THEN json_extract(payload_json,'$.design.story.id')
   WHEN '${storyTypes[4]}' THEN coalesce(json_extract(payload_json,'$.source.id'),official_request_id)
   WHEN '${storyTypes[5]}' THEN coalesce(json_extract(payload_json,'$.source.id'),official_request_id)
   WHEN '${actorTypes[0]}' THEN official_request_id
   WHEN '${actorTypes[1]}' THEN json_extract(payload_json,'$.actorId')
   WHEN '${titleType}' THEN official_request_id
   WHEN '${assemblyTypes[0]}' THEN official_request_id
   WHEN '${assemblyTypes[1]}' THEN json_extract(payload_json,'$.assemblyId')
   WHEN '${mapTypes[0]}' THEN official_request_id
   WHEN '${mapTypes[1]}' THEN json_extract(payload_json,'$.mapId')
   WHEN '${redrawType}' THEN json_extract(payload_json,'$.target.path')
   WHEN '${fileUpdateType}' THEN json_extract(payload_json,'$.target.path')
   ELSE json_extract(payload_json,'$.character.npcId') END END,'') AS targetNpcId,
  coalesce(CASE WHEN ${terminalReason}='${unsupportedReason}' THEN '지원 종료 요청'
  ELSE CASE request_type WHEN '${conceptCategoryRequestType}' THEN json_extract(payload_json,'$.title')
   ${cardAuthoringTypes.map(t=>"WHEN '"+t+"' THEN json_extract(payload_json,'$.title')").join(' ')}
   WHEN '${npcPlanningUpdateType}' THEN json_extract(payload_json,'$.role')
   WHEN 'npc.portrait.regenerate-direction' THEN '포트레이트 방향 재생성'
   WHEN '${eightType}' THEN CASE WHEN schema_version='${sixRawSchema}' THEN '6방향 원본 포트레이트' ELSE '8방향 원본 포트레이트' END
   WHEN '${designType}' THEN substr(json_extract(payload_json,'$.intent'),1,100)
   WHEN '${namedPortraitType}' THEN json_extract(payload_json,'$.name')
   WHEN '${npcPlanningAddType}' THEN json_extract(payload_json,'$.title')
   WHEN '${ttsVoiceType}' THEN json_extract(payload_json,'$.label')
   WHEN '${ttsDialogueType}' THEN '대사 음성 생성'
   WHEN '${audioEffectType}' THEN json_extract(payload_json,'$.title')
   WHEN '${audioRequestType}' THEN json_extract(payload_json,'$.title')
   WHEN '${audioDeleteType}' THEN coalesce((SELECT json_extract(g.payload_json,'$.title') FROM official_requests g
      WHERE g.official_request_id=json_extract(official_requests.payload_json,'$.officialRequestId')
       AND g.request_type='${audioRequestType}' AND g.project_id=official_requests.project_id),'BGM 삭제')
   WHEN '${npcScaleTypes[0]}' THEN 'NPC 애니메이션 2배 업스케일'
   WHEN '${npcScaleTypes[1]}' THEN 'NPC 애니메이션 1/4 다운스케일'
   WHEN '${fileDeleteType}' THEN CASE json_extract(payload_json,'$.target.kind') WHEN 'directory' THEN '폴더 삭제' ELSE '파일 삭제' END
   WHEN '${audioSeparateType}' THEN '음원 분리'
   WHEN '${motion2DRequestType}' THEN json_extract(payload_json,'$.label')
   WHEN '${npcAnimationGenerateType}' THEN '애니메이션 신규 생성'
   WHEN '${npcAnimationRegenerateType}' THEN '애니메이션 생성'
   WHEN '${storyTypes[0]}' THEN json_extract(payload_json,'$.title')
   WHEN '${storyTypes[1]}' THEN '스토리 메타 수정'
   WHEN '${storyTypes[2]}' THEN '메인 스토리 재생성'
   WHEN '${storyTypes[3]}' THEN json_extract(payload_json,'$.title')
   WHEN '${storyTypes[4]}' THEN json_extract(payload_json,'$.title')
   WHEN '${storyTypes[5]}' THEN json_extract(payload_json,'$.title')
   WHEN '${actorTypes[0]}' THEN json_extract(payload_json,'$.settings.name')
   WHEN '${actorTypes[1]}' THEN json_extract(payload_json,'$.settings.name')
   WHEN '${titleType}' THEN json_extract(payload_json,'$.title')
   WHEN '${assemblyTypes[0]}' THEN json_extract(payload_json,'$.title')
   WHEN '${assemblyTypes[1]}' THEN '조립·플레이 수정'
   WHEN '${mapTypes[0]}' THEN json_extract(payload_json,'$.graph.title')
   WHEN '${mapTypes[1]}' THEN json_extract(payload_json,'$.graph.title')
   WHEN '${redrawType}' THEN 'NPC SpriteSheet 개별 프레임 재생성'
   WHEN '${motionFbxType}' THEN '모션 프리셋 · '||json_extract(payload_json,'$.label')
   WHEN '${fileUpdateType}' THEN CASE WHEN json_extract(payload_json,'$.target.kind')='spritesheet' THEN 'NPC SpriteSheet 프레임 위치 수정' ELSE '파일 수정 · '||coalesce(json_extract(payload_json,'$.content.title'),json_extract(payload_json,'$.content.displayName')) END
   WHEN '${propRegenerateType}' THEN '프랍 재생성'
   WHEN '${propScaleType}' THEN '프랍 배율 생성'
   WHEN '${spriteType}' THEN 'NPC SpriteSheet 애니메이션'
   WHEN '${spriteUpscaleType}' THEN 'NPC 스프라이트 시트 2배 업스케일'
   WHEN '${npcI2vType}' THEN 'NPC I2V 애니메이션'
   WHEN '${propAnimationType}' THEN '프랍 애니메이션 추가'
   WHEN '${cinematicType}' THEN '시네마틱 영상 생성'
   WHEN '${cinematicCropType}' THEN '시네마틱 원본 자르기'
   WHEN '${cinematicUpscaleType}' THEN '시네마틱 업스케일링'
   WHEN '${backgroundUpscaleType}' THEN '배경 애니메이션 업스케일링'
   WHEN '${cinematicSequenceType}' THEN '시네마틱 프레임 생성'
   WHEN '${cinematicPlaybackType}' THEN '시네마틱 재생 수정'
   ${uiAssetTypes.map(t=>"WHEN '"+t+"' THEN json_extract(payload_json,'$.title')").join(' ')}
   WHEN '${cinematicSourceType}' THEN json_extract(payload_json,'$.title')
   WHEN '${retiredBackgroundSourceType}' THEN json_extract(payload_json,'$.title')
   WHEN '${backgroundAnimationType}' THEN '배경 애니메이션 생성'
   WHEN 'prop.assembly.generate' THEN json_extract(payload_json,'$.name')
   WHEN 'prop.assembly.revise' THEN json_extract(payload_json,'$.name') || ' · 수정'
   WHEN '${adaptiveLayerType}' THEN json_extract(payload_json,'$.title')
   WHEN '${layerCreateType}' THEN json_extract(payload_json,'$.title')
   WHEN '${layerUpdateType}' THEN json_extract(payload_json,'$.title') || ' · 수정'
   WHEN '${layerImageType}' THEN json_extract(payload_json,'$.title') || ' · ' ||
    CASE json_extract(payload_json,'$.id') WHEN 'whole-ground' THEN '통바닥 분리' WHEN 'whole-props' THEN '전체 프랍 분리'
     ELSE CASE json_extract(payload_json,'$.role') WHEN 'original' THEN '메인 원본' WHEN 'far' THEN '원경'
      WHEN 'middle' THEN '중경' WHEN 'near' THEN '근경' WHEN 'occluder' THEN '가림 레이어' ELSE '레이어' END END
   WHEN '${backgroundVisionType}' THEN json_extract(payload_json,'$.title')
   WHEN '${backgroundPixelType}' THEN json_extract(payload_json,'$.title')
   WHEN '${cinematicArchiveType}' THEN '시네마틱 애니메이션 삭제'
   WHEN '${propAnimationRemoveType}' THEN '프랍 애니메이션 삭제'
   WHEN '${propGenerateType}' THEN '프랍 패키지 생성'
   WHEN '${propImageType}' THEN '프랍 이미지 생성'
   ELSE json_extract(payload_json,'$.character.name') END END,'') AS targetName`;
const workflowFields=`${basic}, payload_json AS payloadJson, payload_sha256 AS payloadSha256, source_id AS sourceId, idempotency_key AS sourceKey`;
const commonKeys=['officialRequestId','projectId','requestType','schemaVersion'];
function workflowProjection(r){
 const {payloadJson,payloadSha256,sourceId,sourceKey,...rest}=r;
 try{
  const payload=JSON.parse(payloadJson);
  if(rest.status!=='registered'||canonicalWorkflowPayload(payload,rest.projectId,rest.requestType,rest.schemaVersion)!==payloadJson||
     sha(payloadJson)!==payloadSha256)throw Error();
  return {...rest,payload,payloadSha256,...(sourceId==='space'?{sourceId,sourceKey}: {})};
 }catch{throw Error('OFFICIAL_REQUEST_WORKFLOW_LIST_FAILED');}
}

function createPage(db,workflow,{propImageEnabled=false,propGenerateEnabled=false,propGenerateMotionEnabled=false,propAnimationEnabled=propGenerateMotionEnabled,propMutationsEnabled=false,cinematicEnabled=false,backgroundLayerEnabled=false}={}){
 const highest=db.prepare('SELECT coalesce(MAX(rowid),0) AS horizon FROM official_requests');
 const page=db.prepare(`SELECT ${workflow?workflowFields:operatorFields}
  FROM official_requests
  WHERE rowid<=? AND (? IS NULL OR state=?) AND (? IS NULL OR project_id=?)
   ${workflow?`AND ${allowedWorkflowSourceSql} AND ${workflowProjectSql}`:""}
   AND (? IS NULL OR registered_at<? OR (registered_at=? AND rowid<?))
  ORDER BY registered_at DESC, rowid DESC LIMIT ?`);
 const invalid=()=>Error(workflow?'REQUEST_WORKFLOW_LIST_INVALID':'REQUEST_LIST_INVALID');
 const failed=()=>Error(workflow?'OFFICIAL_REQUEST_WORKFLOW_LIST_FAILED':'OFFICIAL_REQUEST_LIST_FAILED');
 const retirePage=workflow?createPendingRetirement(db):null;
 const inputs=workflow?['limit','cursor']:['status','limit','cursor','projectId'];
 return function list(value){
  if(!value||typeof value!=='object'||Array.isArray(value)||
     Object.keys(value).some(k=>!inputs.includes(k)))throw invalid();
  const status=workflow?'registered':(Object.hasOwn(value,'status')?value.status:null);
  const project=Object.hasOwn(value,'projectId')?value.projectId:null;
  if(Object.hasOwn(value,'projectId')&&!['binari','card-company'].includes(project))throw invalid();
  const scope=workflow?'workflow:registered':project===null?status:'project:'+project+':'+(status??'all');
  const limit=Object.hasOwn(value,'limit')?value.limit:defaultLimit;
  if((Object.hasOwn(value,'status')&&!statuses.includes(status))||!int(limit,1)||limit>maxLimit)throw invalid();
  const cursor=Object.hasOwn(value,'cursor')?readCursor(value.cursor,scope,invalid):null;
  const horizon=cursor?.[2]??highest.get().horizon,at=cursor?.[3]??null,rowId=cursor?.[4]??null;
  const rows=page.all(horizon,status,status,project,project,at,at,at,rowId,limit+1);
  const keys=workflow?commonKeys:[...commonKeys,'sourceId','targetNpcId','targetName'];
  if(!rows.every(r=>int(r.internalRowId,1)&&int(r.registeredAt,0)&&statuses.includes(r.status)&&
     keys.every(k=>typeof r[k]==='string')))throw failed();
  let more=rows.length>limit;
  if(more)rows.pop();
  if(workflow){
   // The MCP response is duplicated as text and structure. Bound each page
   // and advance over only examined rows, without dropping queued requests.
   let bytes=0,keep=0;
   for(const row of rows){
    bytes+=Buffer.byteLength(row.payloadJson??'')+512;
    if(keep&&bytes>Math.floor(1.35*1024*1024))break;
    keep++;
   }
   if(keep<rows.length){rows.length=keep;more=true;}
  }
  const last=rows.at(-1);
  let requests;
  if(workflow){
   // Cursors follow the examined rows even when an entire page retires.
   const retired=retirePage(rows);
   requests=rows.filter(row=>!retired.has(row.internalRowId)&&knownWorkflowSchema(row.requestType,row.schemaVersion))
    .filter(row=>!propTypes.includes(row.requestType)||propGenerateEnabled===true&&
     (row.requestType===propGenerateType||propMutationsEnabled===true)&&
     (row.requestType===propAnimationType?propAnimationEnabled===true:
      JSON.parse(row.payloadJson).motion!=='subtle'||propGenerateMotionEnabled===true))
    .filter(row=>!allCinematicTypes.includes(row.requestType)||cinematicEnabled===true)
    .filter(row=>!layerTypes.includes(row.requestType)||backgroundLayerEnabled===true)
    .filter(row=>row.requestType!==propImageType||propImageEnabled===true)
    .map(({internalRowId,...row})=>workflowProjection(row));
  }else requests=rows.map(({internalRowId,failureReason,...row})=>
   failureReason===unsupportedReason?{...row,failureReason}:row);
  return {requests,nextCursor:more?encode([1,scope,horizon,last.registeredAt,last.internalRowId]):null};
 };
}
export const createRequestList=db=>createPage(db,false);
export const createWorkflowList=(db,options)=>createPage(db,true,options);
