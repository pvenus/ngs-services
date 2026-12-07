import {createHash} from 'node:crypto';

export const layerCreateType='background.layer.workflow', layerCreateSchema='ngs.background-layer-workflow.v1';
export const layerUpdateType='background.layer.update', layerUpdateSchema='ngs.background-layer-update.v1';
export const layerImageType='background.layer.image', layerImageSchema='ngs.background-layer-image.v1';
export const layerMasterConceptId='category.add.f32e8c81a6de299eb8dca2007545cdfc';
export const visionLayerMasterConceptId='category.add.2cf78db06e4c4db6b3dfab058936fd7d';
export const visionLayerGroup=group=>group==='vision-six'||group==='vision-seven';
export const layerTypes=Object.freeze([layerCreateType,layerUpdateType,layerImageType]);
export const layerPublicTypes=Object.freeze(layerTypes.slice(0,2));
export const layerSchemas=Object.freeze({[layerCreateType]:layerCreateSchema,[layerUpdateType]:layerUpdateSchema,[layerImageType]:layerImageSchema});
export const layerRoles=Object.freeze(['far','middle','near','occluder']);
export const layerUnavailable='BACKGROUND_LAYER_WORKFLOW_UNAVAILABLE';
export const layerInvalid='BACKGROUND_LAYER_REQUEST_INVALID';
export const layerChildUnauthorized='BACKGROUND_LAYER_CHILD_UNAUTHORIZED';
export const layerHash=v=>typeof v==='string'&&/^[a-f0-9]{64}$/u.test(v);
export const layerOfficial=v=>typeof v==='string'&&/^request\.official\.[a-f0-9]{64}$/u.test(v);
const setId=v=>typeof v==='string'&&/^background\.layers\.[a-f0-9]{64}$/u.test(v);
const digest=(value)=>createHash('sha256').update(JSON.stringify(value)).digest('hex');
export const layerChildKey=(parentId,index)=>'background.layer.'+digest([layerCreateType,parentId,index]);
export const layerSetId=(parentId)=>'background.layers.'+digest([layerCreateType,parentId]);
export const layerImageKey='background_layer_render';
export const layerOfficialChildId=clientKey=>'request.official.'+digest(['request.official.v1','local','binari',clientKey]);
export const layerManifest=(bundleId,parentId,index,id)=>'binari/cinematics/background-layer-sets/'+bundleId+'/versions/'+parentId+'/'+String(index).padStart(2,'0')+'-'+id+'.json';
const exact=(v,fields)=>Boolean(v)&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===fields.length&&fields.every(k=>Object.hasOwn(v,k));
const text=(v,max)=>typeof v==='string'&&v===v.trim()&&v.isWellFormed()&&[...v].length>0&&[...v].length<=max&&!/[\p{Cc}\p{Cs}\u2028\u2029]/u.test(v);
const id=v=>typeof v==='string'&&/^[a-z][a-z0-9-]{0,35}$/u.test(v)&&v!=='original';
const publicKeys=['schemaVersion','projectId','title','scene','layers'];
const updateKeys=[...publicKeys,'targetId','expectedRevision'];
export const replacementIndices=section=>section==='far'?[1,2]:section==='props'?[3]:null;
const groupedKeys=['depthGroup','reference'];
export const layerAspectRatios=Object.freeze(['2:1','3:1','4:1']);
export const splitSixRoles=Object.freeze([
 ['sky','far'],['distant-scenery','middle'],['middle-path','middle'],['middle-props','middle'],['near-path','near'],['near-props','near'],
].map(Object.freeze));
export const splitSevenRoles=Object.freeze([...splitSixRoles.slice(0,2),Object.freeze(['near-backdrop','middle']),...splitSixRoles.slice(2)]);
const detailMiddleSlots=Object.freeze([...splitSixRoles.slice(0,3),Object.freeze(['middle-background','middle']),...splitSixRoles.slice(3)]);
const regenerateRoles=Object.freeze(['far','middle','near'].map(role=>Object.freeze([role,role])));
const splitSlots=group=>group==='detail-prop-sheet'?[['sky','far'],['distant-scenery','middle'],['prop-sheet','near']]:group==='detail-middle-three'?detailMiddleSlots:group==='regenerate-three'?regenerateRoles:['split-six','detail-three','vision-six'].includes(group)?splitSixRoles:['split-seven','split-seven-far','vision-seven'].includes(group)?splitSevenRoles:null;
export const backgroundDepthGroups=Object.freeze(['far','near','split-six','split-seven','split-seven-far','vision-six','vision-seven','regenerate-three','detail-three','detail-middle-three','detail-prop-sheet']);
export const depthLayerRole=(group,index)=>group==='far'?(index===0?'far':'middle'):'near';
function validGroup(v){
 const ref=v.reference;
 const slots=v.depthGroup==='regenerate-three'&&v.layers?.[1]?.id==='whole-ground'?groundPropSlots:splitSlots(v.depthGroup);
 return backgroundDepthGroups.includes(v.depthGroup)&&exact(ref,['bundleId','officialRequestId','sha256'])&&setId(ref.bundleId)&&layerOfficial(ref.officialRequestId)&&layerHash(ref.sha256)&&
  Array.isArray(v.layers)&&v.layers.length>=1&&v.layers.length<=(['split-seven','split-seven-far','vision-seven','detail-middle-three'].includes(v.depthGroup)?7:6)&&(slots?!Object.hasOwn(v,'aspectRatio')&&v.layers.length===slots.length&&
   v.layers.every((row,i)=>row?.id===slots[i][0]&&row?.role===slots[i][1]):
   v.layers.every((row,i)=>row?.role===depthLayerRole(v.depthGroup,i)&&row.id===v.depthGroup+'-0'+(i+1)));
}
export const freshLayerSlots=Object.freeze([...['far','middle','near'].map(x=>Object.freeze([x,x])),...splitSevenRoles]);
// New official requests send props before ground. Already admitted payloads remain exact.
export const freshPropsFirstSlots=Object.freeze([...freshLayerSlots.slice(0,6),freshLayerSlots[7],freshLayerSlots[6],...freshLayerSlots.slice(8)]);
export const freshMiddleBackgroundSlots=Object.freeze([...freshPropsFirstSlots.slice(0,6),Object.freeze(['middle-background','middle']),...freshPropsFirstSlots.slice(6)]);
export const groundPropSlots=Object.freeze([['far','far'],['whole-ground','middle'],['whole-props','near']].map(Object.freeze));
export const isGroundPropPipeline=v=>Boolean(v&&!Object.hasOwn(v,'depthGroup')&&!Object.hasOwn(v,'reference')&&
 Array.isArray(v.layers)&&v.layers.length===groundPropSlots.length&&groundPropSlots.every(([id,role],i)=>v.layers[i]?.id===id&&v.layers[i]?.role===role));
export const stagedDepthSlots=Object.freeze(['far','near','middle'].map(x=>Object.freeze([x,x])));
export const isStagedDepthPipeline=v=>Boolean(v&&!Object.hasOwn(v,'depthGroup')&&!Object.hasOwn(v,'reference')&&
 Array.isArray(v.layers)&&v.layers.length===stagedDepthSlots.length&&stagedDepthSlots.every(([id,role],i)=>v.layers[i]?.id===id&&v.layers[i]?.role===role));
const freshSequences=Object.freeze([freshLayerSlots,freshPropsFirstSlots,freshMiddleBackgroundSlots]);
export const isFreshLayerPipeline=v=>Boolean(v&&!Object.hasOwn(v,'depthGroup')&&!Object.hasOwn(v,'reference')&&
 Array.isArray(v.layers)&&freshSequences.some(slots=>v.layers.length===slots.length&&slots.every(([id,role],i)=>v.layers[i]?.id===id&&v.layers[i]?.role===role)));
const imageKeys=['schemaVersion','projectId','parentId','bundleId','masterConceptId','masterSha256','index','id','role','title','direction','originalSha256','previousSha256'];

export function validateLayer(type,v,project='binari'){
 const grouped=layerPublicTypes.includes(type)&&(Object.hasOwn(v??{},'depthGroup')||Object.hasOwn(v??{},'reference'));
 const base=type===layerCreateType?publicKeys:type===layerUpdateType?updateKeys:imageKeys;
 const replacement=Object.hasOwn(v??{},'replaceSection');
 if(replacement&&(type!==layerUpdateType||v.depthGroup!=='detail-prop-sheet'||!replacementIndices(v.replaceSection)||v.targetId===v.reference?.bundleId))throw Error(layerInvalid);
 const ratio=Object.hasOwn(v??{},'aspectRatio');
 const sceneReference=Object.hasOwn(v??{},'sceneReference');
 if(isGroundPropPipeline(v)&&(!sceneReference||type!==layerCreateType||grouped||ratio))throw Error(layerInvalid);
 const expected=[...base,...(grouped?groupedKeys:[]),...(ratio?['aspectRatio']:[]),...(sceneReference?['sceneReference']:[]),...(replacement?['replaceSection']:[])];
 if(sceneReference){
  const x=v.sceneReference;
  if(type!==layerCreateType||grouped||ratio||!(isStagedDepthPipeline(v)||isGroundPropPipeline(v))||!exact(x,['bundleId','officialRequestId','sha256','viewpoint'])||
    !setId(x.bundleId)||!layerOfficial(x.officialRequestId)||!layerHash(x.sha256)||!text(x.viewpoint,650))throw Error(layerInvalid);
 }
 if(splitSlots(v?.depthGroup)&&type!==layerCreateType&&!replacement||!layerTypes.includes(type)||!exact(v,expected)||grouped&&!validGroup(v)||ratio&&(!layerAspectRatios.includes(v.aspectRatio)||!grouped&&(type!==layerImageType||v.index===0))||
    v.projectId!==project||project!=='binari'||v.schemaVersion!==layerSchemas[type]||!text(v.title,105))throw Error(layerInvalid);
 if(type===layerImageType){
  if(!layerOfficial(v.parentId)||!setId(v.bundleId)||![layerMasterConceptId,visionLayerMasterConceptId].includes(v.masterConceptId)||!layerHash(v.masterSha256)||
     !Number.isSafeInteger(v.index)||v.index<0||v.index>11||
     (v.index===0?v.id!=='original'||v.role!=='original'||v.originalSha256!==null||v.previousSha256!==null:
      !id(v.id)||!layerRoles.includes(v.role)||!layerHash(v.originalSha256)||!layerHash(v.previousSha256)||
      (v.index===1&&v.originalSha256!==v.previousSha256))||!text(v.direction,v.index===0?1400:650))throw Error(layerInvalid);
  return v;
 }
 if(type===layerCreateType&&(isFreshLayerPipeline(v)||isStagedDepthPipeline(v)||isGroundPropPipeline(v))){
  if(!text(v.scene,1400)||v.layers.some(row=>!exact(row,['id','role','direction'])||!text(row.direction,650)))throw Error(layerInvalid);
  return v;
 }
 if(type===layerUpdateType&&(!setId(v.targetId)||!Number.isSafeInteger(v.expectedRevision)||v.expectedRevision<1))throw Error(layerInvalid);
 if(!text(v.scene,1400)||!Array.isArray(v.layers)||v.layers.length<(grouped?1:2)||v.layers.length>(['split-seven','split-seven-far','vision-seven','detail-middle-three'].includes(v.depthGroup)?7:6))throw Error(layerInvalid);
 let previous=-1;
 const seen=new Set();
 for(const row of v.layers){
  if(!exact(row,['id','role','direction'])||!id(row.id)||!text(row.direction,650)||seen.has(row.id))throw Error(layerInvalid);
  const pos=layerRoles.indexOf(row.role);
  if(pos<0||pos<previous)throw Error(layerInvalid);
  previous=pos;seen.add(row.id);
 }
 return v;
}

export function validateLayerChildAgainstParent(parentType,parent,child,clientKey){
 validateLayer(parentType,parent);validateLayer(layerImageType,child);
 if(visionLayerGroup(parent?.depthGroup)||child.masterConceptId!==layerMasterConceptId||!layerPublicTypes.includes(parentType)||clientKey!==layerChildKey(child.parentId,child.index)||
    child.bundleId!==(parentType===layerUpdateType?parent.targetId:layerSetId(child.parentId))||child.title!==parent.title)
  throw Error(layerChildUnauthorized);
 const slot=child.index===0?{id:'original',role:'original',direction:parent.scene}:parent.layers[child.index-1];
 if(parent.replaceSection&&!replacementIndices(parent.replaceSection).includes(child.index))throw Error(layerChildUnauthorized);
 if(!slot||child.id!==slot.id||child.role!==slot.role||child.direction!==slot.direction)throw Error(layerChildUnauthorized);
 return child;
}

const literal=constValue=>({const:constValue});
const object=properties=>({type:'object',properties,required:Object.keys(properties),additionalProperties:false});
const string=(maxLength)=>({type:'string',minLength:1,maxLength});
const digestSchema={type:'string',pattern:'^[a-f0-9]{64}$'};
const groupFields={depthGroup:{enum:['far','near','split-six','split-seven','split-seven-far','vision-six','vision-seven','regenerate-three','detail-three','detail-middle-three','detail-prop-sheet']},reference:object({
 bundleId:{type:'string',pattern:'^background[.]layers[.][a-f0-9]{64}$'},
 officialRequestId:{type:'string',pattern:'^request[.]official[.][a-f0-9]{64}$'},sha256:digestSchema})};
const publicSchema=fields=>({anyOf:[object(fields),...([false,true].map(ratio=>object({...fields,...groupFields,layers:{...fields.layers,minItems:1},...(ratio?{aspectRatio:{enum:layerAspectRatios}}:{})}))) ]});
const freshSchema=(fields,slots)=>object({...fields,layers:{type:'array',minItems:slots.length,maxItems:slots.length,
 prefixItems:slots.map(([id,role])=>object({id:literal(id),role:literal(role),direction:string(650)}))}});
const updateFields={schemaVersion:literal(layerUpdateSchema),targetId:{type:'string',pattern:'^background[.]layers[.][a-f0-9]{64}$'},expectedRevision:{type:'integer',minimum:1}};
const sourceFields={projectId:literal('binari'),title:string(105),scene:string(1400),layers:{type:'array',minItems:2,maxItems:7,
 items:object({id:string(36),role:{enum:layerRoles},direction:string(650)})}};
export const layerJsonSchemas=Object.freeze({
 [layerCreateType]:{anyOf:[...publicSchema({schemaVersion:literal(layerCreateSchema),...sourceFields}).anyOf,...[stagedDepthSlots,...freshSequences].map(slots=>freshSchema({schemaVersion:literal(layerCreateSchema),...sourceFields},slots)),freshSchema({schemaVersion:literal(layerCreateSchema),...sourceFields,sceneReference:object({...groupFields.reference.properties,viewpoint:string(650)})},stagedDepthSlots),freshSchema({schemaVersion:literal(layerCreateSchema),...sourceFields,sceneReference:object({...groupFields.reference.properties,viewpoint:string(650)})},groundPropSlots)]},
 [layerUpdateType]:{anyOf:[...publicSchema({...updateFields,...sourceFields}).anyOf,
  freshSchema({...updateFields,...sourceFields,depthGroup:literal('detail-prop-sheet'),reference:groupFields.reference,replaceSection:{enum:['far','props']}},splitSlots('detail-prop-sheet'))]},
 [layerImageType]:object({schemaVersion:literal(layerImageSchema),projectId:literal('binari'),
  parentId:{type:'string',pattern:'^request\\.official\\.[a-f0-9]{64}$'},bundleId:{type:'string',pattern:'^background\\.layers\\.[a-f0-9]{64}$'},
  masterConceptId:{enum:[layerMasterConceptId,visionLayerMasterConceptId]},masterSha256:digestSchema,index:{type:'integer',minimum:0,maximum:11},id:string(36),
  role:{enum:['original',...layerRoles]},title:string(105),direction:string(1400),
  originalSha256:{anyOf:[digestSchema,literal(null)]},previousSha256:{anyOf:[digestSchema,literal(null)]}}),
});
export const layerPlannerSubmitTool='request_background_layer_submit_image';
export const layerPlannerToolSchema=Object.freeze({name:layerPlannerSubmitTool,description:'Register the exact next verified image of one official layer background request.',
 inputSchema:object({sourceId:literal('local'),requestType:literal(layerImageType),idempotencyKey:{type:'string',pattern:'^background\\.layer\\.[a-f0-9]{64}$'},payload:layerJsonSchemas[layerImageType]})});
