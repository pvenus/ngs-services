/** One official request, multiple ordered one-PNG tasks. Not an intake adapter. */
import {createHash} from 'node:crypto';
import {isGroundPropPipeline,replacementIndices} from './background-layer-envelope.mjs';
import {buildLayerImagePlan, verifyLayerPublication} from './background-layer-chain.mjs';

export const layerSingleImageTaskType='background.layer.render-image';
const hash=value=>createHash('sha256').update(JSON.stringify(value)).digest('hex');
const failure=code=>Error('BACKGROUND_LAYER_GRAPH_'+code);

export function buildSingleLayerWorkflow(request,officialRequestId,masterSha256,options){
 const images=buildLayerImagePlan(request,officialRequestId,masterSha256,options);
 const wholePlates=isGroundPropPipeline(request.payload??request);
 const ids=images.map(image=>'workflow.task.'+hash([officialRequestId,layerSingleImageTaskType,image.index,image.id]));
 if(new Set(ids).size!==ids.length)throw failure('DUPLICATE_TASK');
 return Object.freeze({officialRequestId,bundleId:images[0].bundleId,masterSha256,
  tasks:Object.freeze(images.map((image,index)=>{
   const key='background_layer_'+String(index).padStart(2,'0')+'_'+image.id.replaceAll('-','_');
   return Object.freeze({id:ids[index],officialRequestId,key,type:layerSingleImageTaskType,
    workerType:'image',dependsOn:index===0?null:ids[wholePlates?0:index-1],image});
  }))});
}

// The planned task input has stable identities but no speculative original SHA.
// Real published bytes are resolved at claim, not when writing the graph.
// A partially stored/rendered/failed predecessor must not unblock the next task.
export function bindLayerTaskClaim(workflow,taskId,receiptByTask){
 if(!(receiptByTask instanceof Map))throw failure('RECEIPTS_INVALID');
 const index=workflow.tasks.findIndex(t=>t.id===taskId);
 if(index<0)throw failure('TASK_NOT_FOUND');
 let originalSha256=null,previousSha256=null;
 for(const task of (index>0&&workflow.tasks[index].dependsOn===workflow.tasks[0].id?workflow.tasks.slice(0,1):workflow.tasks.slice(0,index))){
  const proof=receiptByTask.get(task.id);
  if(!proof)throw failure('PREDECESSOR_UNPUBLISHED');
  const verified=verifyLayerPublication(task.image,proof,originalSha256);
  if(task.image.index===0)originalSha256=verified.sha256;
  previousSha256=verified.sha256;
 }
 const {image}=workflow.tasks[index];
 if(receiptByTask.has(taskId))throw failure('ALREADY_PUBLISHED');
 return Object.freeze({officialRequestId:workflow.officialRequestId,taskId,image,
  originalSha256,previousSha256,referenceSha256:originalSha256});
}

export function backgroundDetailJobs(payload,requestId,images,{legacyBatch=false,historicalRegenerationOriginal=false}={}){
 // The three exact reference plates can render independently. The
 // baseline original is preserved by the writer when the set is sealed.
 if(payload.depthGroup==='regenerate-three'&&!historicalRegenerationOriginal)
  return images.filter(({image})=>image.index>0).map(({id,image,workerType})=>({
   id,key:'background_layer_render_'+image.index,workerType,dependsOn:null,
   input:{index:image.index,id:image.id,role:image.role},resultPath:image.outputPath,
  }));
 const replacement=replacementIndices(payload.replaceSection);
 if(replacement)return images.filter(({image})=>replacement.includes(image.index)).map(({id,image,workerType})=>({
  id,key:'background_layer_render_'+image.index,workerType,dependsOn:null,
  input:{index:image.index,id:image.id,role:image.role},resultPath:image.outputPath,
 }));
 // The original is copied from the pinned source (zero model calls). It is
 // the common storage prerequisite, not the input of any render. All layers
 // have their own pinned depth input and therefore no inter-image edges.
 if(payload.depthGroup==='detail-prop-sheet'||payload.depthGroup==='detail-middle-three'&&!legacyBatch)return images.map(({id,image,workerType},index)=>({
  id,key:'background_layer_render_'+index,workerType,dependsOn:index?images[0].id:null,
  input:{index,id:image.id,role:image.role,...(image.id==='near-background'?{direction:image.direction}:{})},resultPath:image.outputPath,
 }));
 const parts=payload.depthGroup==='detail-three'?[['far','far',2],['middle','middle',4],['near','near',6]]:
  payload.depthGroup==='detail-middle-three'?[['far','far',2],['middle-path','middle',3],
   ['middle-background','middle',4],['middle-props','middle',5],['near','near',7]]:null;
 if(!parts)return null;
 const ids=parts.map(([id])=>'workflow.task.'+hash([requestId,'background.layer.detail-depth',id]));
 return parts.map(([id,role,last],index)=>({id:ids[index],key:'background_layer_render_'+index,
  workerType:'image',dependsOn:ids[index-1]??null,input:{index,id,role,batch:true},resultPath:images[last].image.outputPath}));
}

export const propAtlasUpscale='background.prop-sheet.upscale';
export function withPropAtlasUpscale(payload,requestId,jobs){
 if(payload.depthGroup!=='detail-prop-sheet'||!jobs)return jobs;
 const at=jobs.findIndex(job=>job.input.id==='prop-sheet');
 if(at<0)return jobs;
 const render=jobs[at];
 return [...jobs.slice(0,at),{...render,resultPath:render.resultPath.replace(/\.json$/u,'-rendered.json')},
  {id:'workflow.task.'+hash([requestId,propAtlasUpscale,3,'prop-sheet']),key:'background_prop_sheet_upscale',
   type:propAtlasUpscale,workerType:'upscale',dependsOn:render.id,input:render.input,resultPath:render.resultPath},
  ...jobs.slice(at+1)];
}
