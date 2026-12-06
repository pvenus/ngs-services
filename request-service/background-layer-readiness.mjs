import {requestType as adaptiveLayerType, schemaVersion as adaptiveLayerSchema, validateAdaptiveRequest,adaptiveRequestJsonSchema} from '../workflow-planner/adaptive-background-plan.mjs';
import {layerUpdateType} from './background-layer-envelope.mjs';
const path='/v1/background-layers/ownership/workflow',capability='workflow.background-layer-write.v1';
async function exactRequest(op,body,timeout){
 const r=await fetch('http://127.0.0.1:8030'+path+'/'+op,{method:body?'POST':'GET',
  ...(body?{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{}),
  signal:AbortSignal.timeout(timeout),redirect:'error',cache:'no-store'});
 if(r.status!==200||!/^application\/json(?:;|$)/iu.test(r.headers.get('content-type')??'')){await r.body?.cancel();return null;}
 let size=0;const data=[];
 for await(const part of r.body){size+=part.length;if(size>8192)return null;data.push(part);}
 return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(Buffer.concat(data,size)));
}
export async function backgroundLayerReadiness(type){
 try{
  if(type===adaptiveLayerType){
   const v=await fetch('http://127.0.0.1:8030/v1/background-layers/adaptive-workflow/readiness',
    {signal:AbortSignal.timeout(5000),redirect:'error',cache:'no-store'});
   const r=v.ok?await v.json():null;
   return r?.capability==='workflow.background-layer-decompose.v1'&&r.enabled===true;
  }
  const r=await exactRequest('readiness',null,5000);
  return r?.capability===capability&&r[type===layerUpdateType?'updateEnabled':'createEnabled']===true;
 }catch{return false;}
}
export async function verifyBackgroundLayerChild({child}){
 try{return (await exactRequest('validate-child',{child},120000))?.ok===true;}
 catch{return false;}
}
