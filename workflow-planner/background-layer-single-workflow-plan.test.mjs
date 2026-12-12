import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {outputSchema} from './background-layer-chain.mjs';
import {buildSingleLayerWorkflow,bindLayerTaskClaim,layerSingleImageTaskType} from './background-layer-single-workflow-plan.mjs';
const official='request.official.'+'a'.repeat(64);
const template=JSON.parse(readFileSync(new URL('../docs/background-layer-pilot.example.json',import.meta.url)));
const plan=buildSingleLayerWorkflow(template.payload,official,'b'.repeat(64));
const hash=i=>String(i+1).repeat(64);
const published=i=>{
 const {image}=plan.tasks[i];
 return {schemaVersion:outputSchema,status:'published',childKey:image.idempotencyKey,parentId:official,bundleId:image.bundleId,
  index:i,path:image.outputPath,sha256:hash(i),originalSha256:i===0?null:hash(0),
  width:2560,height:1440,alpha:image.expectedAlpha,masterSha256:plan.masterSha256};
};
test('one official request pre-plans four separately claimable one-image tasks from the original',()=>{
 assert.equal(plan.officialRequestId,official);
 assert.deepEqual(plan.tasks.map(t=>t.image.role),['original','far','middle','near']);
 assert.equal(new Set(plan.tasks.map(t=>t.id)).size,4);
 assert.equal(new Set(plan.tasks.map(t=>t.officialRequestId)).size,1);
 assert.ok(plan.tasks.every((task,i)=>task.officialRequestId===official&&task.type===layerSingleImageTaskType&&
   task.workerType==='image'&&task.dependsOn===(i===0?null:plan.tasks[0].id)));
});
test('each later task waits only for the verified original, irrespective of sibling output',()=>{
 const receipts=new Map(), [orig,far,middle,near]=plan.tasks.map(t=>t.id);
 assert.equal(bindLayerTaskClaim(plan,orig,receipts).referenceSha256,null);
 assert.throws(()=>bindLayerTaskClaim(plan,far,receipts),/PREDECESSOR_UNPUBLISHED/);
 receipts.set(orig,{...published(0),status:'stored'});
 assert.throws(()=>bindLayerTaskClaim(plan,far,receipts),/PUBLISH_BINDING_INVALID/);
 receipts.set(orig,published(0));
 assert.equal(bindLayerTaskClaim(plan,far,receipts).referenceSha256,hash(0));
 assert.throws(()=>bindLayerTaskClaim(plan,orig,receipts),/ALREADY_PUBLISHED/);
 assert.equal(bindLayerTaskClaim(plan,middle,receipts).referenceSha256,hash(0));
 receipts.set(far,{...published(1),status:'stored'});
 const last=bindLayerTaskClaim(plan,near,receipts);
 assert.equal(last.officialRequestId,official);
 assert.equal(last.referenceSha256,hash(0));
 assert.equal(last.previousSha256,hash(0));
 const tampered={...published(0),originalSha256:hash(1)};
 receipts.set(orig,tampered);
 assert.throws(()=>bindLayerTaskClaim(plan,near,receipts),/PUBLISH_BINDING_INVALID/);
});

test('detail replacements only plan and claim their semantic slots',async()=>{
 const {backgroundDetailJobs,withPropAtlasUpscale,propAtlasUpscale}=await import('./background-layer-single-workflow-plan.mjs');
 const {validateLayer,layerUpdateType,layerUpdateSchema,layerCreateType}=await import('./background-layer-envelope.mjs');
 const base={schemaVersion:layerUpdateSchema,projectId:'binari',title:'폐가',scene:'대상만 교체',
  depthGroup:'detail-prop-sheet',expectedRevision:2,targetId:'background.layers.'+'c'.repeat(64),
  reference:{bundleId:'background.layers.'+'d'.repeat(64),officialRequestId:'request.official.'+'e'.repeat(64),sha256:'f'.repeat(64)},
  layers:[{id:'sky',role:'far',direction:'하늘만'},{id:'distant-scenery',role:'middle',direction:'산만'},{id:'prop-sheet',role:'near',direction:'프랍 시트'}]};
 for(const [replaceSection,indices] of [['far',[1,2]],['props',[3]]]){
  const payload={...base,replaceSection};
  assert.equal(validateLayer(layerUpdateType,payload),payload);
  const images=buildSingleLayerWorkflow(payload,official,'a'.repeat(64)).tasks;
  const jobs=backgroundDetailJobs(payload,official,images);
  assert.deepEqual(jobs.map(x=>x.input.index),indices);
  assert.ok(jobs.every(j=>j.dependsOn===null&&j.resultPath.includes(payload.targetId)));
  const planned=withPropAtlasUpscale(payload,official,jobs);
  if(replaceSection==='far')assert.deepEqual(planned,jobs);
  else {
   assert.equal(planned.length,2);
   assert.equal(planned[0].resultPath,jobs[0].resultPath.replace('.json','-rendered.json'));
   assert.equal(planned[1].dependsOn,planned[0].id);
   assert.equal(planned[1].type,propAtlasUpscale);
   assert.equal(planned[1].workerType,'upscale');
   assert.equal(planned[1].resultPath,jobs[0].resultPath);
   assert.deepEqual(planned[1].input,jobs[0].input);
  }
 }
 for(const payload of [base,{...base,replaceSection:'ground'},{...base,replaceSection:'far',targetId:base.reference.bundleId}])
  assert.throws(()=>validateLayer(layerUpdateType,payload),/BACKGROUND_LAYER_REQUEST_INVALID/);
 assert.throws(()=>validateLayer(layerCreateType,{...base,replaceSection:'far'}),/BACKGROUND_LAYER_REQUEST_INVALID/);
});

test('variation requires only three independent render task IDs; a persisted historical graph can still finish',async()=>{
 const {backgroundDetailJobs}=await import('./background-layer-single-workflow-plan.mjs');
 const payload={...template.payload,depthGroup:'regenerate-three',
  reference:{bundleId:'background.layers.'+'c'.repeat(64),officialRequestId:'request.official.'+'b'.repeat(64),sha256:'d'.repeat(64)}};
 const workflow=buildSingleLayerWorkflow(payload,official,'b'.repeat(64));
 const jobs=backgroundDetailJobs(payload,official,workflow.tasks);
 assert.deepEqual(jobs.map(j=>j.input.index),[1,2,3]);
 assert.deepEqual(jobs.map(j=>j.dependsOn),[null,null,null]);
 assert.equal(backgroundDetailJobs(payload,official,workflow.tasks,{historicalRegenerationOriginal:true}),null);
});
