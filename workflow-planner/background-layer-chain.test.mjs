import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildLayerImagePlan, masterConceptId, requestSchema, outputSchema, nextLayerChainAction,
  layerRenderInstructions, advanceBackgroundLayerChain,
} from './background-layer-chain.mjs';

const parentId='request.official.'+'a'.repeat(64), master='f'.repeat(64);
const request={schemaVersion:requestSchema,projectId:'binari',title:'달빛 폐가 레이어',scene:'산속 폐가의 고정 카메라 원본',
  layers:[{id:'far',role:'far',direction:'밤하늘과 먼 산'},{id:'whole-ground',role:'middle',direction:'계곡과 숲'},
          {id:'whole-props',role:'near',direction:'양 끝의 뿌리와 바위'}]};
const plan=buildLayerImagePlan(request,parentId,master);
const sha=i=>String(i+1).repeat(64);
function record(index,status='published',change={}) {
  const it=plan[index];
  return {key:it.idempotencyKey,status,receipt:{
    schemaVersion:outputSchema,status:'published', childKey:it.idempotencyKey, parentId,
    bundleId:it.bundleId,index,path:it.outputPath,sha256:sha(index),originalSha256:index===0?null:sha(0),
    width:2560,height:1440,alpha:it.expectedAlpha,masterSha256:master,...change,
  }};
}
test('original plus one explicitly identified independent image workflow per layer',()=>{
  assert.equal(plan.length,4);
  assert.equal(new Set(plan.map(x=>x.idempotencyKey)).size,4);
  assert.equal(new Set(plan.map(x=>x.outputPath)).size,4);
  assert.ok(plan.every(x=>x.workerType==='image'&&x.masterConceptId===masterConceptId));
  assert.deepEqual(plan,buildLayerImagePlan(structuredClone(request),parentId,master));
  assert.notEqual(plan[0].idempotencyKey,buildLayerImagePlan(request,'request.official.'+'b'.repeat(64),master)[0].idempotencyKey);
});
test('canonical order and unauthorized extra settings cannot become work',()=>{
  assert.throws(()=>buildLayerImagePlan({...request,pixel:true},parentId,master),/REQUEST_INVALID/);
  assert.throws(()=>buildLayerImagePlan({...request,layers:request.layers.toReversed()},parentId,master),/REQUEST_INVALID/);
  assert.throws(()=>buildLayerImagePlan({...request,layers:[request.layers[0],request.layers[0]]},parentId,master),/REQUEST_INVALID/);
  assert.throws(()=>buildLayerImagePlan(request,parentId,'latest'),/PIN_INVALID/);
});
test('strictly waits for published predecessor, all derived images use the original',()=>{
  assert.equal(nextLayerChainAction(plan,[]).item.index,0);
  for (const state of ['queued','running','stored','pending-verification'])
    assert.deepEqual(nextLayerChainAction(plan,[record(0,state)]).kind,'await-publication');
  const c=nextLayerChainAction(plan,[record(0),record(1),record(2)]);
  assert.equal(c.item.originalSha256,sha(0));assert.equal(c.item.previousSha256,sha(2));
  assert.match(layerRenderInstructions(c.item),/exact original/);
  assert.throws(()=>nextLayerChainAction(plan,[record(0),record(2)]),/LEDGER_GAP/);
  assert.equal(nextLayerChainAction(plan,plan.map((_,i)=>record(i))).kind,'complete');
});
test('rejects wrong original, stale pin, invalid dimensions and flattened near layers',()=>{
  for (const [name,value] of [['originalSha256',sha(1)],['height',1080],['alpha','opaque'],['masterSha256','9'.repeat(64)]])
    assert.throws(()=>nextLayerChainAction(plan,[record(0),record(1),record(2,'published',{[name]:value})]),/PUBLISH_BINDING_INVALID/);
  assert.throws(()=>nextLayerChainAction(plan,[record(0),record(1,'published',{sha256:sha(0)})]),/PUBLISH_BINDING_INVALID/);
});
test('blocked or failed leaves every earlier publication alone and never submits a successor',()=>{
  for(const status of ['failed','rejected','cancelled']){
    const res=nextLayerChainAction(plan,[record(0),record(1,status)]);
    assert.equal(res.kind,'blocked');assert.equal(res.index,1);assert.equal(res.status,status);
  }
});
test('each planner tick submits at most one exact run and retry key remains fixed after lost acknowledgement',async()=>{
  let ledger=[],calls=[];
  const ports={request,parentId,masterSha256:master,readVerifiedLedger:async()=>ledger,
    submitImageRun:async(w)=>{calls.push(w); if(calls.length===1)throw Error('connection lost after admit');
      return {idempotencyKey:w.idempotencyKey,officialRequestId:'request.official.'+'d'.repeat(64)};}};
  await assert.rejects(advanceBackgroundLayerChain(ports),/connection lost/);
  assert.equal((await advanceBackgroundLayerChain(ports)).index,0);
  assert.deepEqual(calls[0],calls[1]);
  ledger=[record(0,'stored')];assert.equal((await advanceBackgroundLayerChain(ports)).kind,'await-publication');
  assert.equal(calls.length,2);
  ledger=[record(0)];assert.equal((await advanceBackgroundLayerChain(ports)).index,1);
  assert.equal(calls[2].payload.originalSha256,sha(0));
});

test('original and derived artwork use shared soft scenery guidance without lowering the source canvas',()=>{
  for (const [index,item] of plan.entries()) {
    const prompt=layerRenderInstructions({...item,originalSha256:index===0?null:sha(0)});
    assert.match(prompt,/one expansive, softly painted background/);
    assert.match(prompt,/far planes softer than middle planes and near planes slightly clearer/);
    assert.match(prompt,/even the near plane must remain softer than separate interactive props and characters/);
    assert.match(prompt,/Avoid a uniform blur or heavy fog/);
    assert.match(prompt,/2560×1440/);
    assert.match(prompt,/do not bake resolution scaling or shader effects/);
  }
});

test('generation establishes the style before shaders, and each plane inherits the original style',()=>{
  assert.match(layerRenderInstructions(plan[0]),/unshaded composite already reads as a single cohesive image/);
  for (const item of plan.slice(1)) {
    const prompt=layerRenderInstructions({...item,originalSha256:sha(0)});
    assert.match(prompt,/exact original image as the only visual composition reference/);
    assert.match(prompt,/Match the original palette, lighting direction, large shapes, brush character and edge language/);
    assert.match(prompt,/must not create the base style or hide visual mismatches/);
  }
});

test('a route-continuation request still generates a new original then three layers',async()=>{
 const {validateLayer,layerCreateType}=await import('./background-layer-envelope.mjs');
 const parent='request.official.'+'d'.repeat(64);
 const pin={bundleId:'background.layers.'+'a'.repeat(64),officialRequestId:'request.official.'+'b'.repeat(64),sha256:'c'.repeat(64),viewpoint:'대문을 통과해 폐가를 바라봄'};
 const brief={schemaVersion:'ngs.background-layer-workflow.v1',projectId:'binari',title:'폐가 앞마당',scene:'굿터는 마당 가운데',layers:[['far','far'],['whole-ground','middle'],['whole-props','near']].map(([id,role])=>({id,role,direction:'기준 유지'})),sceneReference:pin};
 assert.equal(validateLayer(layerCreateType,brief),brief);
 const plan=buildLayerImagePlan(brief,parent,'e'.repeat(64));
 assert.deepEqual(plan.map(x=>x.id),['original','far','whole-ground','whole-props']);
 const {sceneReference,...unreferenced}=brief;
 assert.deepEqual(buildLayerImagePlan(unreferenced,parent,'e'.repeat(64)),plan);
 for(const layers of [['far','near','middle'],['far','middle','near']].map(roles=>
  roles.map(role=>({id:role,role,direction:'구버전'})))){
  assert.throws(()=>validateLayer(layerCreateType,{...unreferenced,layers}),/BACKGROUND_LAYER_REQUEST_INVALID/);
  assert.throws(()=>validateLayer(layerCreateType,{...brief,layers}),/BACKGROUND_LAYER_REQUEST_INVALID/);
 }
 assert.throws(()=>validateLayer(layerCreateType,{...brief,sceneReference:null}),/BACKGROUND_LAYER_REQUEST_INVALID/);
 assert.equal(plan[0].direction,brief.scene);
 assert.notEqual(plan[0].bundleId,pin.bundleId);
 assert.throws(()=>validateLayer(layerCreateType,{...brief,sceneReference:{...pin,viewpoint:''}}));
});

test('moved historical receipt is verified only for the exact same slot',()=>{
  const path=plan[0].outputPath.replace('binari/background-layers/','binari/cinematics/background-layer-sets/');
  assert.equal(nextLayerChainAction(plan,[record(0,'published',{path})]).item.index,1);
  assert.throws(()=>nextLayerChainAction(plan,[record(0,'published',{path:path.replace('00-original','01-far')})]),/PUBLISH_BINDING_INVALID/);
});
