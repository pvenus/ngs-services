import {createHash} from 'node:crypto';
export const requestType='background.layer.decompose';
export const schemaVersion='ngs.background-layer-decompose.v1';
export const stageDefinitions=Object.freeze([
 ['source','image'],['plan','image'],['separate','image'],['publish','image']
]);
const exact=(v,keys)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===keys.length&&keys.every(k=>Object.hasOwn(v,k));
const re=(v,p)=>typeof v==='string'&&p.test(v);
const official=v=>re(v,/^request\.official\.[a-f0-9]{64}$/u);
const hex=v=>re(v,/^[a-f0-9]{64}$/u);
const setId=v=>re(v,/^background\.layers\.[a-f0-9]{64}$/u);
const sha=values=>createHash('sha256').update(JSON.stringify(values)).digest('hex');
const fail=code=>Error('BACKGROUND_ADAPTIVE_'+code);
const validText=(s,n)=>typeof s==='string'&&s.isWellFormed()&&s===s.trim()&&s.length>0&&[...s].length<=n&&!/[\p{Cc}\u2028\u2029]/u.test(s);
export function validateAdaptiveRequest(v){
 if(!exact(v,['schemaVersion','projectId','title','scene','source'])||v.schemaVersion!==schemaVersion||v.projectId!=='binari'||
    !validText(v.title,105)||!validText(v.scene,1400))throw fail('REQUEST_INVALID');
 if(v.source===null)return v;
 if(!exact(v.source,['bundleId','officialRequestId','sha256'])||!setId(v.source.bundleId)||!official(v.source.officialRequestId)||!hex(v.source.sha256))
  throw fail('SOURCE_PIN_INVALID');
 return v;
}
export function buildAdaptivePlan(payload,requestId){
 const v=validateAdaptiveRequest(payload);
 if(!official(requestId))throw fail('REQUEST_ID_INVALID');
 const bundleId='background.layers.'+sha([requestType,requestId]);
 const ids=stageDefinitions.map(([key])=>'workflow.task.'+sha([requestId,requestType,'background_layer_adaptive_'+key]));
 return {requestId,bundleId,tasks:stageDefinitions.map(([stage,workerType],i)=>({id:ids[i],
   key:'background_layer_adaptive_'+stage,type:requestType+'.'+stage,workerType,
   dependsOn:i?ids[i-1]:null,input:{stage,bundleId,...(stage==='source'?{reuse:v.source}:{}),}}))};
}
export function adaptivePublicationReady(workflow,stored,receipt){
 const stages=workflow?.tasks??[];
 if(stages.length!==stageDefinitions.length||!(stored instanceof Map)||
    receipt?.schemaVersion!=='ngs.background-layer-decomposition-publication.v1'||
    receipt.officialRequestId!==workflow.requestId||receipt.bundleId!==workflow.bundleId||!hex(receipt.sourceSha256)||
    !Number.isSafeInteger(receipt.layerCount)||receipt.layerCount<3||receipt.layerCount>26||
    !hex(receipt.manifestSha256)||receipt.mismatchedPixels!==0||receipt.status!=='published')return false;
 return stages.every(t=>{
   const actual=stored.get(t.id);
   return actual?.status==='completed'&&actual.key===t.key&&actual.type===t.type&&actual.workerType===t.workerType&&
     actual.dependsOn===t.dependsOn&&actual.sourceSha256===receipt.sourceSha256&&
     (t.type!==requestType+'.publish'||actual.manifestSha256===receipt.manifestSha256);
 });
}

const pinSchema={type:'object',additionalProperties:false,required:['bundleId','officialRequestId','sha256'],properties:{
 bundleId:{type:'string',pattern:'^background[.]layers[.][a-f0-9]{64}$'},
 officialRequestId:{type:'string',pattern:'^request[.]official[.][a-f0-9]{64}$'},
 sha256:{type:'string',pattern:'^[a-f0-9]{64}$'}
}};
export const adaptiveRequestJsonSchema={type:'object',additionalProperties:false,required:['schemaVersion','projectId','title','scene','source'],properties:{
 schemaVersion:{const:schemaVersion},projectId:{const:'binari'},
 title:{type:'string',minLength:1,maxLength:105},scene:{type:'string',minLength:1,maxLength:1400},
 source:{anyOf:[{type:'null'},pinSchema]}
}};
