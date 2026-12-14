import {buildLayerImagePlan,nextLayerChainAction,matchesLayerResultPath} from './background-layer-chain.mjs';
import {expectedLayerChild} from './background-layer-verified-ports.mjs';
import {layerImageType,layerOfficialChildId,layerPlannerSubmitTool,layerImageKey,layerSchemas,layerHash} from './background-layer-envelope.mjs';
import {canonical,sha} from './envelope.mjs';

const failure=(code)=>Error('BACKGROUND_LAYER_'+code);
const official=id=>typeof id==='string'&&/^request\.official\.[a-f0-9]{64}$/u.test(id);

export async function coordinateBackgroundLayers({parent,rs,readChild,ports}){
 const {official_request_id:parentId,payload,request_type:requestType}=parent;
 const request=JSON.parse(payload);
 const pinned=await ports.pinParent({officialRequestId:parentId});
 if(!layerHash(pinned?.masterSha256))throw failure('MASTER_NOT_PINNED');
 const plan=buildLayerImagePlan(request,parentId,pinned.masterSha256), records=[];
 let originalSha256=null,previousSha256=null;
 for(const item of plan){
  const expectedId=layerOfficialChildId(item.idempotencyKey),found=readChild(expectedId);
  if(!found)break;
  const [run,tasks]=found;
  const expectedPayload=canonical(expectedLayerChild(plan,item.index,originalSha256,previousSha256));
  if(run.project_id!==request.projectId||run.request_type!==layerImageType||
     run.schema_version!==layerSchemas[layerImageType]||run.payload!==expectedPayload||
     run.payload_sha256!==sha(expectedPayload)||tasks.length!==1||
     tasks[0].task_type!==layerImageType||tasks[0].task_key!==layerImageKey||tasks[0].worker_type!=='image'||
     tasks[0].task_input!==expectedPayload)
   throw failure('CHILD_LEDGER_MISMATCH');
  const [task]=tasks;
  if(run.state==='failed'||run.state==='not_claimable'||task.status==='failed'&&task.retry_count===task.retry_limit){
   records.push({key:item.idempotencyKey,status:'failed'});break;
  }
  if(task.status!=='completed'){
   records.push({key:item.idempotencyKey,status:task.save_started_at!==null?'stored':task.status==='running'?'running':'queued'});break;
  }
  if(!matchesLayerResultPath(task.result_ref,item.outputPath))throw failure('CHILD_RESULT_MISMATCH');
  const receipt=await ports.readPublication({officialRequestId:expectedId});
  if(receipt===null){records.push({key:item.idempotencyKey,status:'pending-verification'});break;}
  records.push({key:item.idempotencyKey,status:'published',receipt});
  // Validate the canonical path and the unchanged source + master before following pins.
  nextLayerChainAction(plan,records);
  if(item.index===0)originalSha256=receipt.sha256;
  previousSha256=receipt.sha256;
 }
 const next=nextLayerChainAction(plan,records);
 if(next.kind==='await-publication')return {state:'waiting'};
 if(next.kind==='blocked')return {state:'failed'};
 if(next.kind==='submit'){
  const item=next.item,payload=expectedLayerChild(plan,item.index,item.originalSha256,item.previousSha256);
  const receipt=await rs.call(layerPlannerSubmitTool,{sourceId:'local',requestType:layerImageType,idempotencyKey:item.idempotencyKey,payload});
  if(receipt?.officialRequestId!==layerOfficialChildId(item.idempotencyKey)||!official(receipt.officialRequestId)||
     receipt.idempotencyKey!==item.idempotencyKey)throw failure('CHILD_ACK_INVALID');
  return {state:'submitted',childId:receipt.officialRequestId};
 }
 const result=await ports.publishSet({officialRequestId:parentId});
 if(result?.ok!==true||result.bundleId!==next.bundleId||result.revision!==(request.expectedRevision??0)+1||
    result.originalSha256!==next.originalSha256||result.count!==next.count)throw failure('SET_PUBLICATION_INVALID');
 return {state:'completed',requestType,result};
}
