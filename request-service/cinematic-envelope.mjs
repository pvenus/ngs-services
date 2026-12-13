/** Full-scene I2V request contract. Only an immutable project PNG digest is accepted. */
export const cinematicType='cinematic.generate',cinematicSchema='ngs.cinematic-generate.v1';
export const cinematicTask='cinematic_render',cinematicTaskType='cinematic.generate.render';
export const cinematicInvalid='NGS_CINEMATIC_PAYLOAD_INVALID',cinematicUnavailable='WORKFLOW_CINEMATIC_UNAVAILABLE';
export const cinematicLegacyRetired='WORKFLOW_CINEMATIC_MP4_INTAKE_RETIRED';
export const cinematicSourceMissing='WORKFLOW_CINEMATIC_SOURCE_NOT_FOUND';
const keys=['motionPrompt','projectId','schemaVersion','sourceSha256'];
const digest=/^[a-f0-9]{64}$/u;
export const cinematicPayloadSchema={type:'object',properties:{
 schemaVersion:{const:cinematicSchema},projectId:{const:'binari'},
 sourceSha256:{type:'string',pattern:'^[a-f0-9]{64}$',minLength:64,maxLength:64},
 motionPrompt:{type:'string',minLength:1,maxLength:1000},
},required:keys,additionalProperties:false};
export function validateCinematic(p,projectId){
 const v=p?.motionPrompt;
 if(!p||typeof p!=='object'||Array.isArray(p)||Object.keys(p).sort().join(',')!==keys.join(',')||
  p.schemaVersion!==cinematicSchema||p.projectId!==projectId||projectId!=='binari'||
  typeof p.sourceSha256!=='string'||p.sourceSha256.length!==64||!digest.test(p.sourceSha256)||
  typeof v!=='string'||!v.isWellFormed()||v.trim()!==v||![...v].length||[...v].length>1000||
  Buffer.byteLength(v,'utf8')>2000||/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]|\bembedding:/iu.test(v))
  throw Error(cinematicInvalid);
 return JSON.stringify(Object.fromEntries(keys.map(k=>[k,p[k]])));
}
export const cinematicResultRef=id=>'binari/cinematics/results/'+id+'.json';


export const cinematicSequenceType='cinematic.sequence.generate',cinematicSequenceSchema='ngs.cinematic-sequence-generate.v1';
export const cinematicSequenceNamedSchema='ngs.cinematic-sequence-generate.v2',cinematicSequence81Schema='ngs.cinematic-sequence-generate.v3',cinematicSequenceSettingsSchema='ngs.cinematic-sequence-generate.v4';
export const validCinematicSeed=v=>Number.isSafeInteger(v)&&v>=0&&v<2**48;
export const validCinematicSettings=v=>[16,24].includes(v?.fps)&&[4,8,12,16,20].includes(v?.steps)&&Number.isInteger(v?.frameCount)&&v.frameCount>=17&&v.frameCount<=81&&(v.frameCount-1)%4===0;
export const nativeCinematicPlayback=(schema)=>({durationFrames:schema===cinematicSequence81Schema?81:45,speedCurve:[{frame:0,rate:1}],cameraCurve:[{frame:0,zoom:1,x:.5,y:.5}]});
export const validCinematicSequenceTitle=v=>cleanText(v,120,480)&&!/[\x00-\x1f\x7f]/u.test(v);
export const cinematicSequenceTask='cinematic_sequence_render',cinematicSequenceTaskType='cinematic.sequence.generate.render';
const exact=(o,k)=>o!==null&&typeof o==='object'&&!Array.isArray(o)&&
 Object.keys(o).length===k.length&&k.every(x=>Object.hasOwn(o,x));
const bound=(v,min,max)=>typeof v==='number'&&Number.isFinite(v)&&v>=min&&v<=max;
const integer=(v,min,max)=>Number.isInteger(v)&&bound(v,min,max);
const sequenceKeys=[...keys,'playback'].sort();
const playbackKeys=['durationFrames','speedCurve','cameraCurve'];
const speedKeys=['frame','rate'], cameraKeys=['frame','zoom','x','y'];
const curveSchema=(points)=>({type:'array',minItems:1,maxItems:128,items:{type:'object',additionalProperties:false,
 required:Object.keys(points),properties:points}});
const frame={type:'integer',minimum:0,maximum:1439};
const numeric=(minimum,maximum)=>({type:'number',minimum,maximum});
export const cinematicPlaybackSchema={type:'object',additionalProperties:false,required:playbackKeys,properties:{
 durationFrames:{type:'integer',minimum:1,maximum:1440},
 speedCurve:curveSchema({frame,rate:numeric(0,4)}),
 cameraCurve:curveSchema({frame,zoom:numeric(1,3),x:numeric(0,1),y:numeric(0,1)}),
}};
const legacyCinematicSequencePayloadSchema={...cinematicPayloadSchema,required:sequenceKeys,properties:{
 ...cinematicPayloadSchema.properties,schemaVersion:{const:cinematicSequenceSchema},playback:cinematicPlaybackSchema}};

const namedSequenceKeys=[...keys,'title'].sort();
export const cinematicSequencePayloadSchema={oneOf:[legacyCinematicSequencePayloadSchema,
 ...[cinematicSequenceNamedSchema,cinematicSequence81Schema].map(schema=>({...cinematicPayloadSchema,required:namedSequenceKeys,properties:{...cinematicPayloadSchema.properties,
 schemaVersion:{const:schema},title:{type:'string',minLength:1,maxLength:120}}})),
 {...cinematicPayloadSchema,required:[...namedSequenceKeys,'fps','steps','frameCount'],properties:{...cinematicPayloadSchema.properties,
 schemaVersion:{const:cinematicSequenceSettingsSchema},title:{type:'string',minLength:1,maxLength:120},
 seed:{type:'integer',minimum:0,maximum:2**48-1},fps:{enum:[16,24]},steps:{enum:[4,8,12,16,20]},frameCount:{enum:Array.from({length:17},(_,i)=>17+i*4)}}}]};
export function validCinematicPlayback(v){
 if(!exact(v,playbackKeys)||!integer(v.durationFrames,1,1440))return false;
 const points=(rows,fields,check)=>Array.isArray(rows)&&rows.length>=1&&rows.length<=128&&
  rows.every((p,i)=>exact(p,fields)&&integer(p.frame,0,v.durationFrames-1)&&
   (i===0?p.frame===0:p.frame>rows[i-1].frame)&&check(p));
 return points(v.speedCurve,speedKeys,p=>bound(p.rate,0,4))&&points(v.cameraCurve,cameraKeys,
  p=>bound(p.zoom,1,3)&&bound(p.x,0,1)&&bound(p.y,0,1));
}
function sortValue(v){
 if(Array.isArray(v))return v.map(sortValue);
 if(v!==null&&typeof v==='object')return Object.fromEntries(Object.keys(v).sort().map(k=>[k,sortValue(v[k])]));
 return v;
}
export function validateCinematicSequence(p,projectId){
 const custom=p?.schemaVersion===cinematicSequenceSettingsSchema;
 const seeded=Object.hasOwn(p??{},'seed');
 if(seeded&&(!custom||!validCinematicSeed(p.seed)))throw Error(cinematicInvalid);
 const named=custom||[cinematicSequenceNamedSchema,cinematicSequence81Schema].includes(p?.schemaVersion);
 if(named?(!exact(p,custom?[...namedSequenceKeys,'fps','steps','frameCount',...(seeded?['seed']:[])].sort():namedSequenceKeys)||!validCinematicSequenceTitle(p.title)||custom&&!validCinematicSettings(p)):
   (!exact(p,sequenceKeys)||p.schemaVersion!==cinematicSequenceSchema||!validCinematicPlayback(p.playback)))
  throw Error(cinematicInvalid);
 const {playback,title,schemaVersion,fps,steps,frameCount,seed,...rest}=p;
 validateCinematic({...rest,schemaVersion:cinematicSchema},projectId);
 return JSON.stringify(sortValue(p));
}
export const cinematicSequenceResultRef=id=>'binari/cinematics/sequences/'+id+'/manifest.json';

export const cinematicPlaybackType='cinematic.playback.update',cinematicPlaybackRequestSchema='ngs.cinematic-playback-update.v1';
export const cinematicPlaybackTask='cinematic_playback_update',cinematicPlaybackStateSchema='ngs.cinematic-playback-state.v1';
export const cinematicPlaybackStale='WORKFLOW_CINEMATIC_PLAYBACK_CONFLICT';
const playbackRequestKeys=['schemaVersion','projectId','sequenceId','expectedRevision','playback'];
const sequenceId=/^request\.official\.[a-f0-9]{64}$/u;
export const cinematicPlaybackRequestPayloadSchema={type:'object',required:playbackRequestKeys,additionalProperties:false,properties:{
 schemaVersion:{const:cinematicPlaybackRequestSchema},projectId:{const:'binari'},
 sequenceId:{type:'string',minLength:81,maxLength:81,pattern:sequenceId.source},
 expectedRevision:{type:'integer',minimum:0,maximum:Number.MAX_SAFE_INTEGER-1},playback:cinematicPlaybackSchema,
}};
export function validateCinematicPlaybackUpdate(p,projectId){
 if(!exact(p,playbackRequestKeys)||p.schemaVersion!==cinematicPlaybackRequestSchema||p.projectId!==projectId||projectId!=='binari'||
  typeof p.sequenceId!=='string'||p.sequenceId.length!==81||!sequenceId.test(p.sequenceId)||
  !integer(p.expectedRevision,0,Number.MAX_SAFE_INTEGER-1)||!validCinematicPlayback(p.playback))
  throw Error(cinematicInvalid);
 return JSON.stringify(sortValue(p));
}
export const cinematicPlaybackResultRef=id=>'binari/cinematics/sequences/'+id+'/timeline.json';

export const cinematicSourceType='cinematic.source.generate',cinematicSourceRequestSchema='ngs.cinematic-source-generate.v1';
export const backgroundVisionType='background.vision.workflow',backgroundVisionSchema='ngs.background-vision-workflow.v1';
export const backgroundPixelType='background.pixel.workflow',backgroundPixelSchema='ngs.background-pixel-workflow.v1';
export const backgroundPixelStageSchema='ngs.background-pixel-workflow.v2';
export const backgroundAnimationSplitSchema='ngs.background-animation-workflow.v4';
export const backgroundAnimationSpiritualSchema='ngs.background-animation-workflow.v3';
export const backgroundAnimationType='background.animation.workflow',backgroundAnimationSchema='ngs.background-animation-workflow.v1';
// Deliberately checked at intake only: legacy requests must remain readable
// and allowed to settle, but new background requests are ambient loops.
export const validBackgroundAnimationLoop=p=>{
 const v=p?.playback;
 return typeof p?.motionPrompt==='string'&&p.motionPrompt.startsWith('Continuous seamless ambient loop, static camera. ')&&
  validCinematicPlayback(v)&&v.speedCurve.length===1&&
  (p.schemaVersion!==backgroundAnimationSplitSchema&&v.durationFrames===264&&v.speedCurve[0].rate===1/3||
   [backgroundAnimationStageSchema,backgroundAnimationSpiritualSchema].includes(p.schemaVersion)&&v.durationFrames===84&&v.speedCurve[0].rate===1/6||
   [backgroundAnimationSpiritualSchema,backgroundAnimationSplitSchema].includes(p.schemaVersion)&&v.durationFrames===17&&v.speedCurve[0].rate===1)&&
  v.cameraCurve.length===1&&v.cameraCurve[0].zoom===1&&v.cameraCurve[0].x===.5&&v.cameraCurve[0].y===.5;
};
export const backgroundAnimationStageSchema='ngs.background-animation-workflow.v2';
export const backgroundAnimationStages={normal:['wan','upscale','publish'],cinematic:['wan','upscale','publish'],spiritual:['wan','upscale','publish'],pixel:['wan','upscale','pixel_correct','publish']};
export const backgroundAnimationKeys={normal:'background_animation_normal',cinematic:'background_animation_cinematic',spiritual:'background_animation_spiritual',pixel:'background_animation_pixel'};
export const cinematicArchiveType='cinematic.sequences.remove',cinematicArchiveRequestSchema='ngs.cinematic-sequences-remove.v1';
export const propAnimationRemoveType='prop.animation.remove',propAnimationRemoveRequestSchema='ngs.prop-animation-remove.v1';
export const backgroundUpscaleType='background.animation.upscale',backgroundUpscaleSchema='ngs.background-animation-upscale.v1';
export const cinematicUpscaleType='cinematic.sequence.upscale',cinematicUpscaleSchema='ngs.cinematic-sequence-upscale.v1';
const familyBase={projectId:{const:'binari'}}, hashSchema={type:'string',pattern:'^[a-f0-9]{64}$',minLength:64,maxLength:64};
const slugRE=/^[a-z0-9]+(?:[-._][a-z0-9]+)*$/u;
const slugSchema={type:'string',minLength:2,maxLength:80,pattern:slugRE.source};
const validSlug=s=>typeof s==='string'&&s.length>=2&&s.length<=80&&s.trim()===s&&slugRE.test(s);
const validHash=s=>typeof s==='string'&&s.length===64&&digest.test(s);
const referenceNpc=/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/u;
const referenceBeat=/^[a-z][a-z0-9_-]{0,63}$/u;
const nullable=schema=>({anyOf:[schema,{type:'null'}]});
const strictObject=properties=>({type:'object',additionalProperties:false,required:Object.keys(properties),properties});
const imageRevision={type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER};
const referenceBundle=/^background[.]layers[.][a-f0-9]{64}$/u;
const referencePose=/^(?:representative|idle|combat|named-[a-z0-9][a-z0-9_-]{0,47})$/u;
const imageFields={
 'background-composite':{bundleId:{type:'string',pattern:referenceBundle.source},revision:imageRevision,officialRequestId:{type:'string',pattern:sequenceId.source},sha256:hashSchema},
 prop:{propId:slugSchema,revision:imageRevision,sha256:hashSchema,assetSha256:hashSchema},
 portrait:{npcId:{type:'string',pattern:referenceNpc.source},posePreset:{type:'string',pattern:referencePose.source},sha256:hashSchema},
 'story-direction':{storyOwnerId:{type:'string',pattern:sequenceId.source},officialRequestId:{type:'string',pattern:sequenceId.source},sha256:hashSchema},
};
const imageSchema={type:'array',minItems:1,maxItems:12,uniqueItems:true,items:{oneOf:Object.entries(imageFields).map(([kind,fields])=>strictObject({kind:{const:kind},...fields}))}};
const referenceFields={
 backgroundSha256:nullable(hashSchema),
 characters:{type:'array',maxItems:4,items:strictObject({npcId:{type:'string',pattern:referenceNpc.source},portraitSha256:hashSchema})},
 story:nullable(strictObject({storyId:{type:'string',pattern:sequenceId.source},revision:{type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER},
  beatIds:{type:'array',maxItems:24,uniqueItems:true,items:{type:'string',pattern:referenceBeat.source}}})),
};
const cinematicReferencesSchema={...strictObject({...referenceFields,images:imageSchema}),required:Object.keys(referenceFields)};
function validImagePin(p){
 if(!p||!Object.hasOwn(imageFields,p.kind)||!exact(p,['kind',...Object.keys(imageFields[p.kind])])||!validHash(p.sha256))return false;
 const re=(s,r)=>typeof s==='string'&&r.test(s)&&s.trim()===s;
 if(p.kind==='portrait')return re(p.npcId,referenceNpc)&&re(p.posePreset,referencePose);
 if(p.kind==='story-direction')return re(p.storyOwnerId,sequenceId)&&re(p.officialRequestId,sequenceId)&&p.storyOwnerId!==p.officialRequestId;
 if(!integer(p.revision,1,Number.MAX_SAFE_INTEGER))return false;
 return p.kind==='prop'?validSlug(p.propId)&&validHash(p.assetSha256):
  re(p.bundleId,referenceBundle)&&re(p.officialRequestId,sequenceId);
}
export function validCinematicReferences(v){
 const typed=Object.hasOwn(v??{},'images');
 if(!exact(v,[...Object.keys(referenceFields),...(typed?['images']:[])])||!(v.backgroundSha256===null||validHash(v.backgroundSha256))||
    !Array.isArray(v.characters)||v.characters.length>4||!v.characters.every(c=>exact(c,['npcId','portraitSha256'])&&
      typeof c.npcId==='string'&&referenceNpc.test(c.npcId)&&validHash(c.portraitSha256))||
    new Set(v.characters.map(c=>c.npcId)).size!==v.characters.length)return false;
 const t=v.story;
 if(typed&&!(v.backgroundSha256===null&&v.characters.length===0&&Array.isArray(t?.beatIds)&&t.beatIds.length===1&&
  Array.isArray(v.images)&&v.images.length>0&&v.images.length<=12&&v.images.every(validImagePin)&&
  (!v.images.some(p=>p.kind==='story-direction')||v.images.length===1&&v.images[0].storyOwnerId!==t.storyId)&&
  new Set(v.images.map(p=>p.kind==='prop'?p.assetSha256:p.sha256)).size===v.images.length))return false;
 return (v.backgroundSha256!==null||v.characters.length>0||t!==null)&&
  (t===null||exact(t,['storyId','revision','beatIds'])&&typeof t.storyId==='string'&&sequenceId.test(t.storyId)&&
   integer(t.revision,1,Number.MAX_SAFE_INTEGER)&&Array.isArray(t.beatIds)&&t.beatIds.length<=24&&
   t.beatIds.every(b=>typeof b==='string'&&referenceBeat.test(b))&&new Set(t.beatIds).size===t.beatIds.length);
}

const cleanText=(s,chars,bytes)=>typeof s==='string'&&s.isWellFormed()&&s===s.trim()&&
 [...s].length>=1&&[...s].length<=chars&&Buffer.byteLength(s)<=bytes&&
 !/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]|\bembedding:/iu.test(s);
const selection=items=>({type:'array',items,minItems:1,maxItems:30,uniqueItems:true});
const validSelection=(a,check)=>Array.isArray(a)&&a.length>=1&&a.length<=30&&a.every(check)&&new Set(a).size===a.length;
const req=(schema,fields)=>{const properties={...familyBase,schemaVersion:{const:schema},...fields};return {
 type:'object',additionalProperties:false,required:Object.keys(properties),properties,
};};
export const uiAssetGenerateType='ui.asset.generate',uiAssetImportType='ui.asset.import';
export const uiAssetTypes=Object.freeze([uiAssetGenerateType,uiAssetImportType]);
const uiAssetGenerateSchema='ngs.ui-asset-generate.v1';
const uiKind={type:'string',enum:['logo','button']},uiTitle={type:'string',minLength:1,maxLength:120};
const uiGenerateSpec={
 schema:uiAssetGenerateSchema,key:'ui_asset_generate',worker:'image',route:'/v1/ui/ownership/workflow-asset/generate',
 capability:'workflow.ui-asset-generate.v1',
 payload:req(uiAssetGenerateSchema,{kind:uiKind,title:uiTitle,prompt:{type:'string',minLength:1,maxLength:2000}}),
 fields:['kind','title','prompt'],
 valid:v=>['logo','button'].includes(v.kind)&&cleanText(v.title,120,480)&&cleanText(v.prompt,2000,4000),
};
export const cinematicCropType='cinematic.source.crop',cinematicCropSchema='ngs.cinematic-source-crop.v1';
const cropFields=['title','sourceSha256','width','height','left','top','right','bottom'];
const cropCoord={type:'integer',minimum:0,maximum:4096};
const validCrop=v=>validHash(v.sourceSha256)&&cleanText(v.title,120,480)&&
 cropFields.slice(2).every(k=>integer(v[k],0,4096))&&v.width*v.height<=8388608&&
 v.width!==v.height*2&&v.right<=v.width&&v.bottom<=v.height&&v.bottom>v.top&&v.right-v.left===2*(v.bottom-v.top);
export const extraCinematicRequests=Object.freeze({
 [uiAssetGenerateType]:uiGenerateSpec,
 [cinematicUpscaleType]:{schema:cinematicUpscaleSchema,key:'cinematic_sequence_upscale',worker:'animation',route:'/v1/cinematics/ownership/workflow-sequence/upscale',
  capability:'workflow.cinematic-sequence-upscale.v1',
  payload:req(cinematicUpscaleSchema,{sequenceId:{type:'string',minLength:81,maxLength:81,pattern:sequenceId.source},
   sourceSha256:hashSchema,expectedRevision:{type:'integer',minimum:0,maximum:Number.MAX_SAFE_INTEGER-1},playback:cinematicPlaybackSchema}),
  fields:['sequenceId','sourceSha256','expectedRevision','playback'],valid:v=>typeof v.sequenceId==='string'&&v.sequenceId.length===81&&
   sequenceId.test(v.sequenceId)&&validHash(v.sourceSha256)&&integer(v.expectedRevision,0,Number.MAX_SAFE_INTEGER-1)&&validCinematicPlayback(v.playback)},

 [backgroundUpscaleType]:{schema:backgroundUpscaleSchema,key:'background_animation_upscale',worker:'animation',route:'/v1/cinematics/ownership/workflow-sequence/background-upscale',
  capability:'workflow.background-animation-upscale.v1',
  payload:req(backgroundUpscaleSchema,{sequenceId:{type:'string',minLength:81,maxLength:81,pattern:sequenceId.source},
   sourceSha256:hashSchema,expectedRevision:{type:'integer',minimum:0,maximum:Number.MAX_SAFE_INTEGER-1},playback:cinematicPlaybackSchema}),
  fields:['sequenceId','sourceSha256','expectedRevision','playback'],valid:v=>typeof v.sequenceId==='string'&&v.sequenceId.length===81&&
   sequenceId.test(v.sequenceId)&&validHash(v.sourceSha256)&&integer(v.expectedRevision,0,Number.MAX_SAFE_INTEGER-1)&&validCinematicPlayback(v.playback)},
 [cinematicCropType]:{schema:cinematicCropSchema,key:'cinematic_source_crop',worker:'postprocess',
  route:'/v1/cinematics/ownership/workflow-source-crop',capability:'workflow.cinematic-source-crop.v1',
  payload:req(cinematicCropSchema,{title:{type:'string',minLength:1,maxLength:120},sourceSha256:hashSchema,
   ...Object.fromEntries(cropFields.slice(2).map(k=>[k,cropCoord]))}),fields:cropFields,valid:validCrop},
 [cinematicSourceType]:{schema:cinematicSourceRequestSchema,key:'cinematic_source_generate',worker:'image',route:'/v1/cinematics/ownership/workflow-source',
  capability:'workflow.cinematic-source-write.v1',
  payload:req(cinematicSourceRequestSchema,{title:{type:'string',minLength:1,maxLength:120},prompt:{type:'string',minLength:1,maxLength:2000}}),
  fields:['title','prompt'],valid:v=>cleanText(v.title,120,480)&&cleanText(v.prompt,2000,4000)},
 [backgroundVisionType]:{schema:backgroundVisionSchema,key:'background_spiritual',worker:'image',
  route:'/v1/cinematics/ownership/workflow-background-spiritual',capability:'workflow.background-pixel-write.v1',
  payload:req(backgroundVisionSchema,Object.fromEntries(
   Object.entries({title:105,timeOfDay:80,season:80,mood:160,color:120,location:160,requirements:900,additionalNotes:900,spiritualRequirements:900})
   .map(([k,maxLength])=>[k,{type:'string',minLength:k==='additionalNotes'?0:1,maxLength}]))),
  fields:['title','timeOfDay','season','mood','color','location','requirements','additionalNotes','spiritualRequirements'],
  valid:v=>Object.entries({title:105,timeOfDay:80,season:80,mood:160,color:120,location:160,requirements:900,additionalNotes:900,spiritualRequirements:900})
   .every(([k,n])=>k==='additionalNotes'&&v[k]===''||cleanText(v[k],n,n*4))},
 [backgroundPixelType]:{schema:backgroundPixelSchema,key:'background_pixel_postprocess',worker:'postprocess',route:'/v1/cinematics/ownership/workflow-background-pixel',
  capability:'workflow.background-pixel-write.v1',
  payload:req(backgroundPixelSchema,Object.fromEntries(
   Object.entries({title:105,timeOfDay:80,season:80,mood:160,color:120,location:160,requirements:900,additionalNotes:900})
   .map(([k,maxLength])=>[k,{type:'string',minLength:k==='additionalNotes'?0:1,maxLength}]))),
  fields:['title','timeOfDay','season','mood','color','location','requirements','additionalNotes'],
  valid:v=>Object.entries({title:105,timeOfDay:80,season:80,mood:160,color:120,location:160,requirements:900,additionalNotes:900})
   .every(([k,n])=>k==='additionalNotes'&&v[k]===''||cleanText(v[k],n,n*4))},
 [backgroundAnimationType]:{schema:backgroundAnimationSchema,key:'background_animation',worker:'animation',route:'/v1/cinematics/ownership/workflow-sequence/background-status',
  capability:'workflow.background-animation-write.v1',
  payload:req(backgroundAnimationSchema,{backgroundSha256:hashSchema,references:{type:'object',minProperties:1,additionalProperties:false,properties:{cinematic:hashSchema,pixel:hashSchema}},motionPrompt:{type:'string',minLength:1,maxLength:1000},playback:cinematicPlaybackSchema}),
  fields:['backgroundSha256','references','motionPrompt','playback'],valid:v=>validHash(v.backgroundSha256)&&
   v.references&&typeof v.references==='object'&&!Array.isArray(v.references)&&Object.keys(v.references).length>0&&
   Object.entries(v.references).every(([k,h])=>Object.hasOwn(backgroundAnimationKeys,k)&&validHash(h))&&
   new Set(Object.values(v.references)).size===Object.keys(v.references).length&&
   cleanText(v.motionPrompt,1000,2000)&&validCinematicPlayback(v.playback)},
 [cinematicArchiveType]:{schema:cinematicArchiveRequestSchema,key:'cinematic_sequences_remove',worker:'file',route:'/v1/cinematics/ownership/workflow-sequence-remove',
  capability:'workflow.cinematic-sequence-remove.v1',
  payload:req(cinematicArchiveRequestSchema,{sequenceIds:selection({type:'string',minLength:81,maxLength:81,pattern:sequenceId.source})}),
  fields:['sequenceIds'],valid:v=>validSelection(v.sequenceIds,s=>typeof s==='string'&&s.length===81&&sequenceId.test(s))},
 [propAnimationRemoveType]:{schema:propAnimationRemoveRequestSchema,key:'prop_animation_remove',worker:'file',route:'/v1/props/ownership/workflow-animation-remove',
  capability:'workflow.prop-animation-remove.v1',
  payload:req(propAnimationRemoveRequestSchema,{propId:slugSchema,motionIds:selection(slugSchema),source:{type:'object',additionalProperties:false,
   required:['revision','sha256'],properties:{revision:{type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER-2},sha256:hashSchema}}}),
  fields:['propId','source','motionIds'],valid:v=>validSlug(v.propId)&&exact(v.source,['revision','sha256'])&&
   integer(v.source.revision,1,Number.MAX_SAFE_INTEGER-2)&&validHash(v.source.sha256)&&validSelection(v.motionIds,validSlug)},
});
export const extraCinematicTypes=Object.freeze(Object.keys(extraCinematicRequests));
export const allCinematicTypes=Object.freeze([cinematicType,cinematicSequenceType,cinematicPlaybackType,...extraCinematicTypes.filter(type=>!uiAssetTypes.includes(type))]);
export function currentBackgroundRequestSchema(type){
 const cfg=extraCinematicRequests[type].payload,properties=cfg.properties;
 if(type===cinematicSourceType)return {...cfg,properties:{...properties,references:cinematicReferencesSchema}};
 if(type===backgroundVisionType)return {...cfg,properties:{...properties,sourceSceneSha256:hashSchema}};
 if(type===backgroundPixelType)return {...cfg,properties:{...properties,schemaVersion:{const:backgroundPixelStageSchema},sourceSceneSha256:hashSchema,spiritualRequirements:{type:'string',minLength:1,maxLength:900}}};
 if(type===backgroundAnimationType)return {...cfg,properties:{...properties,schemaVersion:{const:backgroundAnimationSplitSchema},
   references:{...properties.references,maxProperties:1,properties:{normal:hashSchema,spiritual:hashSchema}}}};
 return cfg;
}
export function validateExtraCinematic(payload,projectId,type){
 const cfg=Object.hasOwn(extraCinematicRequests,type)?extraCinematicRequests[type]:null;
 const vision=type===backgroundVisionType;
 const bgV2=type===backgroundPixelType&&payload?.schemaVersion===backgroundPixelStageSchema;
 const animV4=type===backgroundAnimationType&&payload?.schemaVersion===backgroundAnimationSplitSchema;
 const animV3=type===backgroundAnimationType&&payload?.schemaVersion===backgroundAnimationSpiritualSchema;
 const sourceRefs=type===cinematicSourceType&&Object.hasOwn(payload??{},'references');
 const fields=[...(cfg?.payload.required??[]),...(sourceRefs?['references']:[])];
 if(!cfg||!exact(payload,vision&&Object.hasOwn(payload??{},'sourceSceneSha256')?[...fields,'sourceSceneSha256']:bgV2?[...fields,...['sourceSceneSha256','spiritualRequirements'].filter(k=>Object.hasOwn(payload,k))]:fields)||
   projectId!=='binari'||payload.projectId!==projectId||
   (payload.schemaVersion!==cfg.schema&&!bgV2&&!animV3&&!animV4&&!(type===backgroundAnimationType&&payload.schemaVersion===backgroundAnimationStageSchema))||!cfg.valid(payload)||
   (bgV2&&Object.hasOwn(payload,'spiritualRequirements')&&!cleanText(payload.spiritualRequirements,900,3600))||
   (sourceRefs&&!validCinematicReferences(payload.references))||
   ((bgV2||vision)&&Object.hasOwn(payload,'sourceSceneSha256')&&!validHash(payload.sourceSceneSha256))||
   (type===backgroundAnimationType&&(animV4?(Object.keys(payload.references).length!==1||Object.keys(payload.references).some(k=>k!=='normal'&&k!=='spiritual')||payload.playback.durationFrames!==17||payload.playback.speedCurve.length!==1||payload.playback.speedCurve[0].rate!==1||payload.playback.cameraCurve.length!==1||payload.playback.cameraCurve[0].zoom!==1||payload.playback.cameraCurve[0].x!==.5||payload.playback.cameraCurve[0].y!==.5):Object.keys(payload.references).some(k=>k!=='pixel'&&k!==(animV3?'spiritual':'cinematic')))))
  throw Error(cinematicInvalid);
 return JSON.stringify(sortValue(payload));
}
