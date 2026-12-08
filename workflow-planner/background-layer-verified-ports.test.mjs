import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {buildLayerImagePlan,requestSchema,outputSchema,imageRunType} from './background-layer-chain.mjs';
import {assertBackgroundLayerChild,expectedLayerChild,readVerifiedBackgroundLayer} from './background-layer-verified-ports.mjs';

const request={schemaVersion:requestSchema,projectId:'binari',title:'폐가 레이어',scene:'구도',
 layers:[{id:'far',role:'far',direction:'산'},{id:'whole-ground',role:'middle',direction:'땅'},{id:'whole-props',role:'near',direction:'뿌리'}]};
const parentId='request.official.'+'d'.repeat(64),masterSha256='a'.repeat(64);
const plan=buildLayerImagePlan(request,parentId,masterSha256);
const bytes=Buffer.from('mock published png bytes');
const sha256=createHash('sha256').update(bytes).digest('hex');
const receipt={schemaVersion:outputSchema,status:'published',childKey:plan[0].idempotencyKey,parentId,
 bundleId:plan[0].bundleId,index:0,path:plan[0].outputPath,sha256,originalSha256:null,width:2560,height:1440,alpha:'opaque',masterSha256};
test('admit only the exact next official child after verified predecessor',()=>{
 const env={idempotencyKey:plan[1].idempotencyKey,requestType:imageRunType,payload:expectedLayerChild(plan,1,sha256,sha256)};
 const verify=(records,envelope=env)=>assertBackgroundLayerChild({request,parentId,masterSha256,records,envelope});
 assert.throws(()=>verify([]),/NOT_AUTHORIZED/);
 assert.throws(()=>verify([{key:plan[0].idempotencyKey,status:'stored'}]),/NOT_AUTHORIZED/);
 const records=[{key:plan[0].idempotencyKey,status:'published',receipt}];
 assert.equal(verify(records).index,1);
 assert.throws(()=>verify(records,{...env,payload:{...env.payload,originalSha256:'b'.repeat(64)}}),/INPUT_MISMATCH/);
 assert.throws(()=>verify(records,{...env,payload:{...env.payload,extra:true}}),/INPUT_MISMATCH/);
});
test('publish proof requires exact bytes plus matching independently decoded dimensions and alpha',async()=>{
 const ports={item:plan[0],expectedOriginalSha256:null,readPublishedManifest:async()=>receipt,
  readPublishedPng:async()=>bytes,inspectPng:async()=>({width:2560,height:1440,alpha:'opaque',hasVisiblePixels:true})};
 assert.equal(await readVerifiedBackgroundLayer(ports),receipt);
 assert.equal(await readVerifiedBackgroundLayer({...ports,readPublishedManifest:async()=>null}),null);
 await assert.rejects(readVerifiedBackgroundLayer({...ports,readPublishedPng:async()=>Buffer.from('wrong')}),/HASH_MISMATCH/);
 for (const delta of [{height:1080},{alpha:'transparency'},{hasVisiblePixels:false}])
   await assert.rejects(readVerifiedBackgroundLayer({...ports,inspectPng:async()=>({...await ports.inspectPng(),...delta})}),/PNG_INVALID/);
});
