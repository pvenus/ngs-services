import test from 'node:test';
import assert from 'node:assert/strict';
import {requestType,schemaVersion, buildAdaptivePlan,adaptivePublicationReady} from './adaptive-background-plan.mjs';
const payload={schemaVersion,projectId:'binari',title:'V01 배경 레이어 분리',scene:'산속 폐가',source:null};
const id='request.official.'+'a'.repeat(64), hash='b'.repeat(64);
test('one formal request has ordered source, decision, separation and package publication, no fixed art slots',()=>{
 const p=buildAdaptivePlan(payload,id);
 assert.deepEqual(p.tasks.map(x=>x.type),['source','plan','separate','publish'].map(x=>requestType+'.'+x));
 assert.deepEqual(p.tasks.map(x=>x.dependsOn),[null,...p.tasks.slice(0,3).map(x=>x.id)]);
 assert.deepEqual(p,buildAdaptivePlan(payload,id));
 assert.throws(()=>buildAdaptivePlan({...payload,layers:9},id),/REQUEST_INVALID/);
 const source={bundleId:'background.layers.'+hash,officialRequestId:'request.official.'+hash,sha256:hash};
 assert.deepEqual(buildAdaptivePlan({...payload,source},id).tasks[0].input.reuse,source);
});
test('requires published proof of a variable-length bundle and exact completed dependencies',()=>{
 const p=buildAdaptivePlan(payload,id), m=new Map(p.tasks.map(t=>[t.id,{...t,status:'completed',sourceSha256:hash,manifestSha256:hash}]));
 const proof={schemaVersion:'ngs.background-layer-decomposition-publication.v1',officialRequestId:id,bundleId:p.bundleId,
  sourceSha256:hash,manifestSha256:hash,status:'published',layerCount:11,mismatchedPixels:0};
 for(const n of [3,7,11,14,26])assert.equal(adaptivePublicationReady(p,m,{...proof,layerCount:n}),true);
 for(const bad of [{...proof,layerCount:27},{...proof,status:'stored'},{...proof,mismatchedPixels:2},{...proof,sourceSha256:'c'.repeat(64)}])
  assert.equal(adaptivePublicationReady(p,m,bad),false);
 m.delete(p.tasks[2].id);assert.equal(adaptivePublicationReady(p,m,proof),false);
});
