"""Local RS/Planner/worker/PDS/Filex integration with generated binary fixtures only."""
import hashlib
import base64
from http.server import ThreadingHTTPServer
import json
import os
import sqlite3
from pathlib import Path
import struct
import subprocess
from threading import Thread
from urllib.request import Request,urlopen
import zlib

from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_background_layers import WorkflowBackgroundLayers,PATH
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from test_scope_registry import UnifiedFixture

REPO=Path(__file__).resolve().parents[1]
WORKERS=Path(os.environ.get('NGS_LAYER_TEST_WORKERS', REPO.parent/'workers'))
NODE=('node','--input-type=module','-e')
MAIN="""
import {PlannerStore,pollOnce} from './workflow-planner/planner.mjs';
import {backgroundLayerPlannerPorts} from './workflow-planner/background-layer-pds.mjs';
import {openOfficialInbox} from './request-service/official-inbox.mjs';
import {layerCreateType,layerUpdateType,splitSixRoles,splitSevenRoles,groundPropSlots,visionLayerMasterConceptId} from './workflow-planner/background-layer-envelope.mjs';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const [dbPath,inboxPath,origin,workerPath,fixtureDir,mode]=process.argv.slice(1);
const splitOnly=mode==='split-only';
// Historical request shapes are fixtures, not supported envelope options.
const freshLayerSlots=[...['far','middle','near'].map(x=>[x,x]),...splitSevenRoles];
const freshPropsFirstSlots=[...freshLayerSlots.slice(0,6),freshLayerSlots[7],freshLayerSlots[6],...freshLayerSlots.slice(8)];
const freshMiddleBackgroundSlots=[...freshPropsFirstSlots.slice(0,6),['middle-background','middle'],...freshPropsFirstSlots.slice(6)];
const fresh=mode==='fresh';
const skipAbsent=process.argv[7]==='depth-skip-test';
const stagedMiddleThree=process.argv[7]==='depth-mid-three'||skipAbsent;
const withMid=process.argv[7]==='middle-background';
const propsFirst=process.argv[7]==='props-first';
const farNotes=Object.freeze({sky:'푸른 달빛과 구름','distant-scenery':'멀리 이어지는 산 능선','near-backdrop':'중경 뒤 소나무 수목대'});
const farPreview='하늘: '+farNotes.sky+' / 먼 풍경: '+farNotes['distant-scenery']+' / 가까운 배경: '+farNotes['near-backdrop'];
const sharedFar=process.argv[7]==='shared-far';
const vision=process.argv[7]==='vision-seven';
const call=async (path,body)=>{const res=await fetch(origin+path,{method:'POST',
 headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 if(!res.ok)throw Error('PDS '+path+' '+res.status+' '+await res.text());
 return res.json();
};
const parentPath='/v1/background-layers/ownership/workflow';
const redirect=(url,options)=>fetch(origin+new URL(url).pathname,options);
const ports=backgroundLayerPlannerPorts(redirect);
const store=new PlannerStore(dbPath,{backgroundLayerPorts:ports});
const inbox=openOfficialInbox(inboxPath,{backgroundLayerEnabled:true,
 verifyBackgroundLayerChild:async({child})=>(await call(parentPath+'/validate-child',{child})).ok});
const seen=[];
const rs={call:async(tool,v)=>{
 if(tool==='request_workflow_list')return inbox.workflowList(v);
 if(tool==='request_update_status')return inbox.updateStatus(v);
 if(tool==='request_background_layer_submit_image'){seen.push(v);return inbox.registerLayerChild(v);}
 throw Error(tool);
}};
const {runBackgroundLayerImage,nextBackgroundLayerImage}=await import(workerPath);
const {runBackgroundPropAtlas,backgroundPropAtlasPorts}=await import(new URL('../upscale/background-prop-atlas-worker.mjs',workerPath));
const upscale=async (officialRequestId,taskId,native,refined)=>{
 const receipt=await runBackgroundPropAtlas({dbPath,officialRequestId,taskId,signal:new AbortController().signal,ports:backgroundPropAtlasPorts((path,{body})=>call(path,body)),render:async raw=>{
  assert.deepEqual(raw,readFileSync(fixtureDir+'/'+native+'.png'));
  return readFileSync(fixtureDir+'/'+refined+'.png');
 }});
 assert.equal(receipt.state,'completed',JSON.stringify(receipt));
};
let count=0;
const pds={
 readBackgroundLayer:claim=>call(parentPath+'/read',{claim}),
 publishBackgroundLayer:(claim,artifact)=>call(parentPath+'/publish',{claim,artifact}),
 reconcileBackgroundLayer:claim=>call(parentPath+'/reconcile',{claim}),
};
const replaceSheet=process.argv[7]==='detail-section-replace';
const twoPlate=replaceSheet||['whole-plates','whole-plates-empty','whole-plates-sheet'].includes(process.argv[7]);
const propSheet=replaceSheet||process.argv[7]==='whole-plates-sheet';
const noProps=process.argv[7]==='whole-plates-empty';
const legacySeed=JSON.parse(readFileSync(fixtureDir+'/legacy-seed.json','utf-8'));
const continuation=process.argv[7]==='scene-continuation'||twoPlate;
const staged=['staged-depth','depth-tabs','depth-mid-three','depth-skip-test'].includes(process.argv[7]);
const depthTabs=process.argv[7]==='depth-tabs'||stagedMiddleThree;
async function drive(requestType,payload) {
 const directVariant=payload.depthGroup==='regenerate-three';
 const firstIndex=directVariant?1:0;
 const variant=directVariant&&payload.layers[1]?.id==='whole-ground';
 const whole=!variant&&payload.layers[1]?.id==='whole-ground';
 const sheet=payload.depthGroup==='detail-prop-sheet';
 const stagedParent=staged&&!payload.reference&&!whole;
 const parent=inbox.register({sourceId:'local',requestType,idempotencyKey:'layer-fixture-'+count,payload});
 assert.equal(parent.status,'registered');
 const accepted=await pollOnce(store,rs);
 assert.equal(accepted.pollError,false);
 const roles=['original',...payload.layers.map(l=>l.role)];
 const tasks=store.db.prepare('SELECT task_id,task_key,depends_on_task_id FROM workflow_tasks WHERE official_request_id=? AND worker_type=? ORDER BY length(task_key),task_key').all(parent.officialRequestId,'image');
 assert.equal(tasks.length,roles.length-firstIndex);
 assert.deepEqual(tasks.map(t=>t.depends_on_task_id),directVariant?Array(3).fill(null):
  [null,...tasks.slice(0,-1).map(t=>(whole||sheet)?tasks[0].task_id:t.task_id)]);
 if(directVariant)assert.deepEqual(tasks.map(t=>t.task_key),
  ['background_layer_render_1','background_layer_render_2','background_layer_render_3']);
 let original=payload.reference?.sha256,renderCalls=0;
 for(let position=0;position<tasks.length;position++){
  const next=nextBackgroundLayerImage(dbPath);
  assert.equal(next.officialRequestId,parent.officialRequestId);
  const selected=tasks.findIndex(t=>t.task_id===next.taskId);
  if(!directVariant)assert.equal(selected,position);
  assert.ok(selected>=0);
  const index=selected+firstIndex;
  assert.equal(inbox.workflowList({limit:8}).requests.length,0);
  if(!directVariant&&index<roles.length-1&&((!whole&&!sheet)||index===0)){
   const early=await runBackgroundLayerImage({dbPath,officialRequestId:parent.officialRequestId,
    taskId:tasks[index+1].task_id,pds,renderBackgroundLayer:async()=>assert.fail('early dispatch')});
   assert.equal(early.state,'not_claimable');
  }
  const image=readFileSync(sheet?fixtureDir+'/'+[0,17,21,47][index]+'.png':variant?fixtureDir+'/'+(48+index)+'.png':fixtureDir+'/'+((fresh?32:payload.depthGroup==='vision-seven'?24:payload.depthGroup?.startsWith('split-')?16:count*4)+index)+'.png');
  if(!index&&!payload.reference)original=(await import('node:crypto')).createHash('sha256').update(image).digest('hex');
  const elapseRetry=()=>assert.equal(store.db.prepare(
   "UPDATE workflow_tasks SET updated_at=updated_at-601000 WHERE task_id=? AND status='failed'"
  ).run(next.taskId).changes,1); // isolated fixture only
  const state=()=>store.db.prepare('SELECT status,save_started_at,result_ref FROM workflow_tasks WHERE task_id=?').get(next.taskId);
  if(payload.depthGroup==='far'&&index===2){
   const rejected=await runBackgroundLayerImage({dbPath,officialRequestId:parent.officialRequestId,
    taskId:next.taskId,pds,renderBackgroundLayer:async()=>readFileSync(fixtureDir+'/invalid-geometry.png')});
   assert.equal(rejected.state,'failed',JSON.stringify(rejected));
   assert.deepEqual({...state()},{status:'failed',save_started_at:null,result_ref:null});
   elapseRetry();
   assert.equal(nextBackgroundLayerImage(dbPath)?.taskId,next.taskId);
  }
  if(payload.depthGroup==='near'&&index===1){
   let abandoned;
   const offline={...pds,readBackgroundLayer:c=>{abandoned=c;return pds.readBackgroundLayer(c);},
    publishBackgroundLayer:async()=>{throw Error('fixture: PDS not reached')}};
   const rejected=await runBackgroundLayerImage({dbPath,officialRequestId:parent.officialRequestId,
    taskId:next.taskId,pds:offline,renderBackgroundLayer:async()=>image});
   assert.equal(rejected.state,'save_unconfirmed',JSON.stringify(rejected));
   assert.equal(state().status,'running');
   assert.deepEqual(await call(parentPath+'/recover',{claim:abandoned}),{state:'failed',taskId:next.taskId});
   await assert.rejects(call(parentPath+'/recover',{claim:abandoned}));
   assert.deepEqual({...state()},{status:'failed',save_started_at:null,result_ref:null});
   elapseRetry();
  }
  const requestPds=payload.depthGroup==='near'&&index===2?{...pds,publishBackgroundLayer:async(c,a)=>{
   const result=await pds.publishBackgroundLayer(c,a);
   assert.equal(result.status,'published');
   assert.equal(state().status,'running');
   assert.ok(state().save_started_at>0);
   throw Error('fixture: successful response lost');
  }}:pds;
  const output=await runBackgroundLayerImage({dbPath,officialRequestId:parent.officialRequestId,
   taskId:next.taskId,pds:requestPds,renderBackgroundLayer:async (data,{onSeparationPhase}={})=>{
    renderCalls++;if(!index&&payload.reference)assert.fail('shared original must not be rendered');
    assert.equal(data.role,roles[index]);
    if(index){
     if(payload.depthGroup==='regenerate-three'){
      assert.equal(data.regenerateDepth,true);assert.equal(data.prompt,'요청별 미세 변형');
    }
    if(payload.depthGroup==='vision-seven'){
      assert.equal(data.visionRole,payload.layers[index-1].id);
      assert.equal(data.design.categoryId,visionLayerMasterConceptId);
      assert.match(data.prompt,/같은 장소/);
     }
     const expected=sheet?createHash('sha256').update(readFileSync(fixtureDir+'/'+[0,49,49,51][index]+'.png')).digest('hex'):payload.depthGroup==='regenerate-three'?
      createHash('sha256').update(readFileSync(fixtureDir+'/'+(variant?[0,5,6,7]:[0,1,3,2])[index]+'.png')).digest('hex'):fresh?createHash('sha256').update(readFileSync(fixtureDir+'/'+(32+(withMid?[0,0,0,0,1,1,1,2,2,2,3,3]:[0,0,0,0,1,1,1,2,2,3,3])[index])+'.png')).digest('hex'):
       payload.depthGroup==='vision-seven'?
       createHash('sha256').update(readFileSync(fixtureDir+'/'+(16+index)+'.png')).digest('hex'):
       payload.depthGroup?.startsWith('split-')?
       createHash('sha256').update(readFileSync(fixtureDir+'/'+(payload.depthGroup==='split-seven-far'?[0,1,1,1,2,2,3,3][index]:
        payload.depthGroup==='split-seven'?[0,1,1,2,2,2,3,3][index]:(staged?[0,1,1,3,3,2,2][index]:Math.ceil(index/2)))+'.png')).digest('hex'):original;
     assert.equal(data.reference.sha256,expected);
     assert.equal(data.propSheet===true,sheet&&index===3);
     if(sheet&&index===3){
      assert.equal(data.prompt,'원본 채도 고정');
      assert.equal(data.splitRole,undefined);
     }
     if(sheet&&index<3)assert.equal(data.splitRole,payload.layers[index-1].id);
     assert.equal(data.depthStage===true,whole?index===1:(fresh||stagedParent)&&[1,2,3].includes(index));
     assert.equal(data.stagedDepth===true,whole?index===1:stagedParent);
     if(whole&&index>1)assert.equal(data.wholePlate,payload.layers[index-1].id);
     assert.equal(data.stagedSplit===true,payload.depthGroup==='split-six'||sheet&&index<3);
     assert.equal(data.farPanorama===true,fresh&&[4,5,6].includes(index));
     if(fresh&&index===1)assert.equal(data.prompt,farPreview);
     if(fresh&&withMid&&[7,8,9].includes(index))assert.equal(data.splitRole,['middle-background','middle-props','middle-path'][index-7]);
     if(fresh&&propsFirst&&[7,8].includes(index))assert.equal(data.splitRole,index===7?'middle-props':'middle-path');
     if(fresh&&data.farPanorama){
      const slot=payload.layers[index-1].id;
      assert.equal(data.splitRole,slot);
      assert.equal(data.prompt,'Art direction within this single selected plane only: '+farNotes[slot]);
      assert.ok(Object.entries(farNotes).every(([other,note])=>other===slot||!data.prompt.includes(note)));
     }
     if((fresh||stagedParent)&&[2,3].includes(index)){
      assert.deepEqual(data.excludedReferences.map(r=>r.sha256),Array.from({length:index-1},(_,j)=>
        createHash('sha256').update(readFileSync(fixtureDir+'/'+((fresh?33:count*4+1)+j)+'.png')).digest('hex')));
     }else assert.equal(data.excludedReferences,undefined);
     assert.equal(data.sharedFar===true,(payload.depthGroup==='split-seven-far'&&[1,2,3].includes(index)||fresh&&[4,5,6].includes(index)));
    }else {
     assert.equal(data.reference?.sha256,payload.sceneReference?.sha256);
     assert.equal(data.sceneReferenceViewpoint,payload.sceneReference?.viewpoint);
     if(payload.sceneReference)assert.match(data.prompt,/뜰 가운데 굿터/);
     assert.equal(data.adaptiveOriginal===true,fresh||stagedParent||whole);
    }
    if(whole&&index===3){
     await onSeparationPhase('separation_preflight');
     if(noProps&&payload.sceneReference)return {skipped:'no_props',originalSha256:original};
    }
    return image;
   }});
  assert.equal(output.state,'completed',JSON.stringify(output));
  assert.equal(state().save_started_at,null);
  if(sheet&&index===3){
   const task=store.db.prepare("SELECT task_id,depends_on_task_id FROM workflow_tasks WHERE official_request_id=? AND worker_type='upscale'").get(parent.officialRequestId);
   assert.equal(task.depends_on_task_id,tasks[3].task_id);
   assert.equal((await pollOnce(store,rs)).pollError,false);
   assert.equal(inbox.list({status:'completed'}).requests.some(x=>x.officialRequestId===parent.officialRequestId),false);
   await upscale(parent.officialRequestId,task.task_id,47,55);
  }
  const checked=await pollOnce(store,rs);
  assert.equal(checked.pollError,false);
  assert.equal(inbox.list({status:'completed'}).requests.some(x=>x.officialRequestId===parent.officialRequestId),position===tasks.length-1);
 }
 count++;
 const out=await ports.publishSet({officialRequestId:parent.officialRequestId});
 assert.equal(renderCalls,payload.reference?roles.length-1:roles.length);
 if(directVariant)assert.equal(out.count,3);
 return {...out,officialRequestId:parent.officialRequestId};
}

try{
 const source={schemaVersion:'ngs.background-layer-workflow.v1',projectId:'binari',title:'폐가 진입',
  scene:'높은 산과 어두운 초저녁',layers:[{id:'far',role:'far',direction:'원경 산'},{id:'middle',role:'middle',direction:'솔숲'}, {id:'near',role:'near',direction:'가장자리 돌'}]};
 if(fresh){
  const payload={...source,layers:(withMid?freshMiddleBackgroundSlots:propsFirst?freshPropsFirstSlots:freshLayerSlots).map(([id,role])=>({id,role,direction:'구버전 생성'}))};
  assert.throws(()=>inbox.register({sourceId:'local',requestType:layerCreateType,idempotencyKey:'retired-fresh',payload}),
   /BACKGROUND_LAYER_REQUEST_INVALID/);
  assert.equal(inbox.workflowList({limit:8}).requests.length,0);
  console.log(JSON.stringify({retired:true}));
 }else{
 if(continuation)source.layers=groundPropSlots.map(([id,role])=>({id,role,direction:'원본 구도 유지'}));
 if(staged)source.layers=[source.layers[0],source.layers[2],source.layers[1]];
 const base=legacySeed??await drive(layerCreateType,source),target=base.bundleId;
 if(legacySeed)count++;
 if(staged)assert.equal(base.count,4);
 if(continuation){
  const follow=await drive(layerCreateType,{...source,title:'폐가 앞마당',scene:'뜰 가운데 굿터',
   sceneReference:{bundleId:target,officialRequestId:base.officialRequestId,sha256:base.originalSha256,viewpoint:'대문 안에서 집을 바라봄'}});
  assert.notEqual(follow.originalSha256,base.originalSha256);
  assert.notEqual(follow.bundleId,target);
  const pin=value=>({bundleId:value.bundleId,officialRequestId:value.officialRequestId,sha256:value.originalSha256});
  const variation=propSheet?await drive(layerCreateType,{...source,title:'폐가 앞마당 영안',scene:'같은 구도의 별도 세트',
   depthGroup:'regenerate-three',reference:pin(follow),layers:groundPropSlots.map(([id,role])=>({id,role,direction:'요청별 미세 변형'}))}):null;
  assert.ok(!variation||variation.bundleId!==follow.bundleId&&variation.originalSha256===follow.originalSha256);
  const detail=propSheet?await drive(layerCreateType,{...source,title:'프랍 시트',scene:'통프랍 시트만',
   depthGroup:'detail-prop-sheet',reference:pin(variation),
   layers:[{id:'sky',role:'far',direction:'하늘'}, {id:'distant-scenery',role:'middle',direction:'나머지 원경'}, {id:'prop-sheet',role:'near',direction:'원본 채도 고정'}]}):null;
  assert.ok(!detail||detail.count===4);

  const replaceReceipts=[];
  if(replaceSheet)for(const [section,expectedRevision,indices,files] of [['far',1,[1,2],[52,53]],['props',2,[3],[54]]]){
   const replace= {...source,schemaVersion:'ngs.background-layer-update.v1',targetId:detail.bundleId,expectedRevision,replaceSection:section,
    title:'프랍 시트',scene:'교체 구간만 다시 생성',depthGroup:'detail-prop-sheet',reference:pin(variation),
    layers:[{id:'sky',role:'far',direction:'하늘 편집'}, {id:'distant-scenery',role:'middle',direction:'산 편집'}, {id:'prop-sheet',role:'near',direction:'프랍 편집'}]};
   const parent=inbox.register({sourceId:'local',requestType:layerUpdateType,idempotencyKey:'fixture-replace-'+section,payload:replace});
   assert.equal(parent.status,'registered');
   assert.equal((await pollOnce(store,rs)).pollError,false);
   const tasks=store.db.prepare('SELECT task_id,task_input,depends_on_task_id FROM workflow_tasks WHERE official_request_id=? AND worker_type=? ORDER BY task_key').all(parent.officialRequestId,'image');
   assert.deepEqual(tasks.map(x=>JSON.parse(x.task_input).index),indices);
   assert.ok(tasks.every(x=>x.depends_on_task_id===null));
   for(const [i,task] of tasks.entries()){
    const output=await runBackgroundLayerImage({dbPath,officialRequestId:parent.officialRequestId,taskId:task.task_id,pds,
     renderBackgroundLayer:async data=>{
      const index=indices[i];
      assert.equal(data.reference.sha256,createHash('sha256').update(readFileSync(fixtureDir+'/'+(index===3?51:49)+'.png')).digest('hex'));
      assert.equal(data.propSheet===true,index===3);
      assert.equal(data.splitRole,index===3?undefined:replace.layers[index-1].id);
      return readFileSync(fixtureDir+'/'+files[i]+'.png');
     }});
    assert.equal(output.state,'completed',JSON.stringify(output));
   }
   const up=store.db.prepare("SELECT task_id,depends_on_task_id FROM workflow_tasks WHERE official_request_id=? AND worker_type='upscale'").get(parent.officialRequestId);
   assert.equal(Boolean(up),section==='props');
   if(up){assert.equal(up.depends_on_task_id,tasks[0].task_id);await upscale(parent.officialRequestId,up.task_id,54,56);}
   assert.equal((await pollOnce(store,rs)).pollError,false);
   assert.ok(inbox.list({status:'completed'}).requests.some(x=>x.officialRequestId===parent.officialRequestId));
   const receipt=await ports.publishSet({officialRequestId:parent.officialRequestId});
   assert.equal(receipt.revision,expectedRevision+1);
   assert.equal(receipt.count,indices.length);
   assert.equal(receipt.bundleId,detail.bundleId);
   replaceReceipts.push(receipt);
  }
  console.log(JSON.stringify({target,continuation:follow.bundleId,detail:detail?.bundleId,variation:variation?.bundleId,replaceReceipts}));
 }else if(depthTabs){
  const regenerate=await drive(layerCreateType,{...source,title:'3단 재생성',depthGroup:'regenerate-three',
   reference:{bundleId:target,officialRequestId:base.officialRequestId,sha256:base.originalSha256},
   layers:['far','middle','near'].map(role=>({id:role,role,direction:'요청별 미세 변형'}))});
  assert.notEqual(regenerate.bundleId,target);
  const payload={...source,title:'상세 레이어 분리',depthGroup:stagedMiddleThree?'detail-middle-three':'detail-three',
   reference:{bundleId:regenerate.bundleId,officialRequestId:regenerate.officialRequestId,sha256:regenerate.originalSha256},
   layers:(stagedMiddleThree?[...splitSixRoles.slice(0,3),['middle-background','middle'],...splitSixRoles.slice(3)]:splitSixRoles).map(([id,role])=>({id,role,direction:'깊이별 요청 사항 '+id}))};
  const parent=inbox.register({sourceId:'local',requestType:layerCreateType,idempotencyKey:'depth-tabs-fixture',payload});
  const accepted=await pollOnce(store,rs);assert.equal(accepted.pollError,false);
  const tasks=store.db.prepare('SELECT task_id,task_input,depends_on_task_id FROM workflow_tasks WHERE official_request_id=? ORDER BY task_key').all(parent.officialRequestId);
  if(stagedMiddleThree){
   const names=['original','sky','distant-scenery','middle-path','middle-background','middle-props','near-background','near-path','near-props'];
   assert.deepEqual(tasks.map(t=>JSON.parse(t.task_input).id),names);
   assert.deepEqual(tasks.map(t=>t.depends_on_task_id),[null,...names.slice(1).map(()=>tasks[0].task_id)]);
   const invokes=[];
   const attempt=(i,block=false)=>runBackgroundLayerImage({dbPath,officialRequestId:parent.officialRequestId,
    taskId:tasks[i].task_id,pds,renderBackgroundLayer:async (data,{onSeparationPhase})=>{
     assert.ok(i,'reference copy performed a model call');
     const band=[0,5,5,6,6,6,7,7,7][i];
     assert.equal(data.reference.sha256,createHash('sha256').update(readFileSync(fixtureDir+'/'+band+'.png')).digest('hex'));
     assert.equal(data.stagedSplit,true);
     assert.equal(data.splitRole,names[i]);assert.equal(data.stagedMiddleThree===true,i>=3&&i<=5);assert.equal(data.stagedNearThree===true,i>=6);
     invokes.push(names[i]);
     if([4,5,6,8].includes(i)){
      assert.equal(typeof onSeparationPhase,'function');
      await onSeparationPhase('separation_preflight');
      assert.match(store.db.prepare('SELECT blocked_detail FROM workflow_tasks WHERE task_id=?').get(tasks[i].task_id).blocked_detail,/:separation_preflight$/);
      if(skipAbsent&&[6,8].includes(i))return {skipped:i===8?'no_architecture':'no_nature',originalSha256:data.originalSha256};
      await onSeparationPhase('separation_render');
     }
     if(block)throw Error('NODE_IMAGE_REQUEST_SOURCE_CONFLICT');
     return readFileSync(fixtureDir+'/'+(16+i)+'.png');
    }});
   assert.equal((await attempt(6)).state,'not_claimable');
   assert.equal((await attempt(0)).state,'completed');
   assert.ok(nextBackgroundLayerImage(dbPath)?.taskId);
   assert.equal((await attempt(2,true)).state,'failed');
   // Even the same depth can now save out of order; an error in far does not
   // prevent middle/near artifacts and neither completed output is redrawn.
   for(const i of [8,3,6,7,5,4,1])assert.equal((await attempt(i)).state,'completed');
   assert.equal((await pollOnce(store,rs)).pollError,false);
   assert.equal(inbox.list({status:'completed'}).requests.some(x=>x.officialRequestId===parent.officialRequestId),false);
   store.db.prepare("UPDATE workflow_tasks SET updated_at=updated_at-601000 WHERE task_id=? AND status='failed'").run(tasks[2].task_id);
   assert.equal((await attempt(2)).state,'completed');
   assert.deepEqual(invokes,['distant-scenery','near-props','middle-path','near-background','near-path','middle-props','middle-background','sky','distant-scenery']);
   assert.equal((await pollOnce(store,rs)).pollError,false);
   assert.ok(inbox.list({status:'completed'}).requests.some(x=>x.officialRequestId===parent.officialRequestId));
   const details=await ports.publishSet({officialRequestId:parent.officialRequestId});
   assert.equal(details.count,9);
   if(skipAbsent)for(const [i,reason] of [[6,'no_nature'],[8,'no_architecture']]){
    const task=store.db.prepare('SELECT status,blocked_detail FROM workflow_tasks WHERE task_id=?').get(tasks[i].task_id);
    assert.equal(task.status,'completed');assert.ok(task.blocked_detail.endsWith(':'+reason));
   }
   console.log(JSON.stringify({target,regenerated:regenerate.bundleId,split:details.bundleId}));
  }else{
  const ordered=['far','middle','near'];
  assert.equal(tasks.length,ordered.length);
  assert.deepEqual(tasks.map(t=>JSON.parse(t.task_input).id),ordered);
  assert.deepEqual(tasks.map(t=>t.depends_on_task_id),[null,...tasks.slice(0,-1).map(t=>t.task_id)]);
  let generated=0,publishes=0;
  for(const [index,task] of tasks.entries()){
   assert.equal(nextBackgroundLayerImage(dbPath)?.taskId,task.task_id);
   const output=await runBackgroundLayerImage({dbPath,officialRequestId:parent.officialRequestId,taskId:task.task_id,
    pds:{...pds,publishBackgroundLayer:async(c,a)=>{
     const n=stagedMiddleThree&&index>0&&index<4?1:2;assert.equal(a.length,n);publishes++;
     const result=await pds.publishBackgroundLayer(c,a);
     assert.equal(result.receipts.length,n+(index===0?1:0));
     if(index===1)throw Error('fixture: lose successful save response');
     return result;
    }},
    renderBackgroundLayer:async data=>{
     assert.equal(data.stagedSplit,true);assert.match(data.prompt,/깊이별 요청 사항/);
     const sourceIndex=stagedMiddleThree?(index===0?5:index===4?7:6):index+5;
     assert.equal(data.reference.sha256,createHash('sha256').update(readFileSync(fixtureDir+'/'+sourceIndex+'.png')).digest('hex'));
     assert.equal(data.stagedMiddleThree===true,stagedMiddleThree&&index>0&&index<4);
     return readFileSync(fixtureDir+'/'+(17+generated++)+'.png');
    }});
   assert.equal(output.state,'completed',JSON.stringify(output));
   const checked=await pollOnce(store,rs);assert.equal(checked.pollError,false);
  }
  assert.equal(publishes,ordered.length);assert.equal(generated,stagedMiddleThree?7:6);
  assert.ok(inbox.list({status:'completed'}).requests.some(x=>x.officialRequestId===parent.officialRequestId));
  const details=await ports.publishSet({officialRequestId:parent.officialRequestId});
  assert.equal(details.count,stagedMiddleThree?8:7);
  console.log(JSON.stringify({target,regenerated:regenerate.bundleId,split:details.bundleId}));
  }
 }else if(splitOnly){
  const seven=vision||sharedFar||process.argv[7]==='split-seven';
  const split=await drive(layerCreateType,{...source,title:seven?'원경 세 장 · 총 일곱 장':'깊이 그룹 6장 분리',depthGroup:sharedFar?'split-seven-far':seven?'split-seven':'split-six',
   reference:{bundleId:target,officialRequestId:base.officialRequestId,sha256:base.originalSha256},
   layers:(seven?splitSevenRoles:splitSixRoles).map(([id,role])=>({id,role,direction:'각 원본을 참조해 새로 제작'}))});
  assert.equal(split.count,seven?8:7);
  assert.equal(seen.length,0);
  const spiritual=(vision||sharedFar)?await drive(layerCreateType,{...source,title:'영안 레이어 일곱 장',scene:'같은 장소',
   depthGroup:'vision-seven',reference:{bundleId:split.bundleId,officialRequestId:split.officialRequestId,sha256:split.originalSha256},
   layers:splitSevenRoles.map(([id,role])=>({id,role,direction:'영안 먹빛'}))}):null;
  if(spiritual)assert.equal(spiritual.count,8);
  console.log(JSON.stringify({split:split.bundleId,target,vision:spiritual?.bundleId}));
 }else{
  const revised=await drive(layerUpdateType,{...source,schemaVersion:'ngs.background-layer-update.v1',
   title:'폐가 진입 수정',expectedRevision:1,targetId:target});
  assert.equal(revised.bundleId,target);
  const reference={bundleId:target,officialRequestId:base.officialRequestId,sha256:base.originalSha256};
  const group=(depthGroup,roles)=>({...source,depthGroup,reference,aspectRatio:depthGroup==='far'?'2:1':'3:1',title:depthGroup+' 연출',
   layers:roles.map((role,i)=>({id:depthGroup+'-0'+(i+1),role,direction:'새 공간 연출'}))});
  const far=await drive(layerCreateType,group('far',['far','middle','middle']));
  const near=await drive(layerCreateType,group('near',['near','near']));
  assert.equal(far.originalSha256,reference.sha256);
  assert.equal(near.originalSha256,reference.sha256);
  assert.equal(seen.length,0);
  console.log(JSON.stringify({target,far:far.bundleId,near:near.bundleId,reference,children:seen.map(x=>x.payload.role)}));
 }
} } finally{store.close();inbox.close();}
"""

def png(index,transparent,shape=(2560,1440)):
    w,h=shape
    rgb=bytes((70+index,30,77));colors=rgb+b'\xff' if transparent else rgb
    row=bytes([0])+colors+((rgb+b'\x00') if transparent else rgb)*(w-1)
    def chunk(kind,raw):
        return struct.pack('>I',len(raw))+kind+raw+struct.pack('>I',zlib.crc32(kind+raw))
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6 if transparent else 2,0,0,0))
            +chunk(b'IDAT',zlib.compress(row*h))+chunk(b'IEND',b''))


class BackgroundLayerFixture(UnifiedFixture):
    def test_create_then_revision_independent_filex_publications(self):
        self.run_workflow_fixture(False)

    def test_split_six_uses_each_exact_published_depth_source(self):
        self.run_workflow_fixture(True)

    def test_split_seven_uses_near_backdrop_from_middle_source(self):
        self.run_workflow_fixture(True,seven=True)

    def test_vision_uses_each_corresponding_non_spiritual_layer(self):
        self.run_workflow_fixture(True,seven=True,vision=True)

    def test_shared_far_archives_reference_and_supports_vision_followup(self):
        self.run_workflow_fixture(True,seven=True,vision=True,shared_far=True)

    def test_staged_depth_then_explicit_refinement_resolves_sources_by_role(self):
        self.run_workflow_fixture(True,staged=True)

    def test_rejects_legacy_fresh_with_three_preview_and_seven_final_stages(self):
        self.run_workflow_fixture(False,fresh=True)

    def test_rejects_legacy_fresh_props_first_execution(self):
        self.run_workflow_fixture(False,fresh=True,props_first=True)

    def test_rejects_legacy_fresh_with_middle_backdrop(self):
        self.run_workflow_fixture(False,fresh=True,with_mid=True)

    def test_depth_tabs_grouped_generation_and_publication(self):
        self.run_workflow_fixture(True,staged=True,depth_tabs=True)

    def test_middle_three_steps_have_independent_storage_and_source_pin(self):
        self.run_workflow_fixture(True,staged=True,depth_tabs=True,detail_mid=True)

    def test_absent_targets_complete_and_publish_without_blank_assets(self):
        self.run_workflow_fixture(True,staged=True,depth_tabs=True,detail_mid=True,skip_absent=True)

    def test_scene_continuation_generates_new_original_from_previous_then_publishes(self):
        self.run_workflow_fixture(True,staged=True,continuation=True)

    def test_whole_ground_and_props_use_original_independently(self):
        self.run_workflow_fixture(True,staged=True,continuation=True,two_plate=True)

    def test_absent_whole_props_pass_with_no_blank_image(self):
        self.run_workflow_fixture(True,staged=True,continuation=True,two_plate=True,no_props=True)

    def test_whole_props_sprite_sheet_and_two_far_renders_without_ground(self):
        self.run_workflow_fixture(True,staged=True,continuation=True,two_plate=True,prop_sheet=True)

    def test_targeted_detail_replacement_runs_only_selected_images(self):
        self.run_workflow_fixture(True,staged=True,continuation=True,two_plate=True,prop_sheet=True,replace_sheet=True)

    def seed_legacy_source(self, db, staged):
        # Start newer requests from an already-published historical set, not
        # from a newly submitted request using the retired creation protocol.
        from background_layer_store import call, MASTER
        from media_store import CinematicProjectStore
        from project_data_service.workflow_background_layers import wire, digest, bundle_id
        parent='request.official.'+'f'*63+'1'
        bundle=bundle_id(parent)
        ids=('far','near','middle') if staged else ('far','middle','near')
        src={'schemaVersion':'ngs.background-layer-workflow.v1','projectId':'binari','title':'폐가 진입',
             'scene':'높은 산과 어두운 초저녁','layers':[{'id':i,'role':i,'direction':'기존 자료'} for i in ids]}
        store=CinematicProjectStore(str(self.data/'cinematics'))
        markdown='# 배경(레이어) 디자인 설계\n원본을 보존한다.'
        master=hashlib.sha256(markdown.encode()).hexdigest()
        call(store,'pin',{'officialRequestId':parent,'design':{'categoryId':MASTER,'sha256':master,'markdown':markdown}})
        original=None
        with sqlite3.connect(db) as cx:
            raw=wire(src)
            cx.execute("INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,'planned',?,'RS_COMPLETED')",
                       (parent,'binari','background.layer.workflow',src['schemaVersion'],raw.decode(),hashlib.sha256(raw).hexdigest(),1,1))
            previous=None
            for index,id_ in enumerate(('original',*ids)):
                slot={'bundleId':bundle,'parentId':parent,'index':index,'id':id_,'role':id_,
                      'originalSha256':original,'masterSha256':master}
                payload=(self.root/f'{index}.png').read_bytes()
                receipt=call(store,'publish',{'slot':slot,'base64':base64.b64encode(payload).decode()})['receipt']
                if not index:original=receipt['sha256']
                task='workflow.task.'+digest([parent,'background.layer.render-image',index,id_])
                cx.execute("INSERT INTO workflow_tasks(task_id,official_request_id,task_key,task_type,worker_type,task_input,result_ref,updated_at,depends_on_task_id,status) VALUES(?,?,?,?,?,?,?,?,?,'completed')",
                           (task,parent,'background_layer_render_'+str(index),'background.layer.image','image',
                            wire({'index':index,'id':id_,'role':id_}).decode(),receipt['path'],1,previous))
                previous=task
            call(store,'set',{'parentId':parent,'bundleId':bundle,'expectedRevision':0,'title':src['title'],
                              'scene':src['scene'],'layers':src['layers'],'publishedAt':1})
        return {'bundleId':bundle,'officialRequestId':parent,'originalSha256':original,'count':4}

    def run_workflow_fixture(self,split_only,seven=False,vision=False,shared_far=False,fresh=False,props_first=False,with_mid=False,staged=False,depth_tabs=False,detail_mid=False,skip_absent=False,continuation=False,two_plate=False,no_props=False,prop_sheet=False,replace_sheet=False):
        workers=Path(os.environ.get('NGS_LAYER_E2E_WORKERS',str(WORKERS)))
        if not (workers/'workflow-production/image/background-layer-worker.mjs').is_file():
            self.skipTest('matching worker checkout needed')
        db=self.root/'layer-planner.sqlite';db.touch(mode=0o600)
        subprocess.run([*NODE,"import {PlannerStore} from './workflow-planner/planner.mjs';new PlannerStore(process.argv[1]).close()",str(db)],
                       check=True,cwd=REPO)

        st=db.stat();planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        def bind():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
              'endpoint':self.origin,'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        def concept():
            return {'document':{'sections':[{'id':'category.add.f32e8c81a6de299eb8dca2007545cdfc','title':'배경(레이어) 디자인 설계',
                     'fields':[{'id':'content','value':'# 배경(레이어) 디자인 설계\n원본을 보존한다.'}]},
                     {'id':'category.add.2cf78db06e4c4db6b3dfab058936fd7d','title':'영안 배경 레이어 디자인 설계',
                     'fields':[{'id':'content','value':'# 영안 배경 레이어 디자인 설계\n원본 구도에 먹빛을 입힌다.'}]}]}}
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.workflow_background_layers=WorkflowBackgroundLayers(planner,concept,writer_factory=bind,activation=lambda:True)
        thread=Thread(target=app.serve_forever,daemon=True);thread.start()
        def stop():app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop)
        origin=f'http://127.0.0.1:{app.server_port}'
        with urlopen(origin+PATH+'/readiness') as r:self.assertEqual(json.load(r).get('createEnabled'),True)
        live_writer_checks=[]
        original_store=app.workflow_background_layers.store
        moved_fixture_legacy=False
        def guarded_store(op,p,**kwargs):
            nonlocal moved_fixture_legacy
            if op=='set' and p.get('replaceSection')=='props' and not moved_fixture_legacy:
                # Represent an intact pre-upgrade 1x asset at the old location.
                bundle=self.data/'cinematics'/'background-layer-sets'/p['bundleId']
                first=next(d for d in (bundle/'.prop-atlas-sources').iterdir() if d.name!=p['parentId'])
                for file in first.iterdir():
                    file.rename(bundle/'versions'/first.name/file.name)
                first.rmdir()
                moved_fixture_legacy=True
            if op=='publish':
                slot=p['slot']
                with sqlite3.connect(db) as conn:
                    group=json.loads(conn.execute('SELECT payload FROM workflow_runs WHERE official_request_id=?',(slot['parentId'],)).fetchone()[0]).get('depthGroup')
                    i=slot['index']
                    job=max(0,(i-1)//2) if group=='detail-three' else i
                    row=conn.execute('SELECT status,save_started_at FROM workflow_tasks WHERE official_request_id=? AND task_key=?',
                                     (slot['parentId'],'background_prop_sheet_upscale' if slot.get('atlasStage')=='upscale' else 'background_layer_render_'+str(job))).fetchone()
                live_writer_checks.append(row)
                self.assertIsNotNone(row)
                self.assertEqual(row[0],'running')
                self.assertGreater(row[1],0)
            return original_store(op,p,**kwargs)
        app.workflow_background_layers.store=guarded_store
        (self.root/'invalid-geometry.png').write_bytes(png(18,True,(640,321)))
        for i in range(24):
            shape=(640,320) if 9<=i<=11 else (900,300) if 13<=i<=14 else (2560,1440)
            (self.root/f'{i}.png').write_bytes(png(i,(i%4>=2 or i>=13) if i<16 else i>=18,shape))
        if prop_sheet:
            for i in range(48,52):
                (self.root/f'{i}.png').write_bytes(png(i,i>=50))
            import struct, zlib
            def chunk(tag, data):
                return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))
            w,h=2560,1440
            rows=[]
            for y in range(h):
                line=bytearray(w*4)
                if 30<=y<550:line[160*4:2400*4]=b'\x80\x40\x20\xff'*(2400-160)
                if 700<=y<1280:
                    for x1,x2 in ((80,1000),(1500,2400)):
                        line[x1*4:x2*4]=b'\x40\x50\x30\xff'*(x2-x1)
                rows.append(b'\0'+line)
            atlas=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(b''.join(rows)))+chunk(b'IEND',b'')
            (self.root/'47.png').write_bytes(atlas)
            def atlas2(rows):
                packed=[]
                for row in rows:
                    line=b'\0'+b''.join(row[i:i+4]*2 for i in range(1,len(row),4))
                    packed.extend((line,line))
                return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',2*w,2*h,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(b''.join(packed)))+chunk(b'IEND',b'')
            (self.root/'55.png').write_bytes(atlas2(rows))
            if replace_sheet:
                (self.root/'52.png').write_bytes(png(52,False))
                (self.root/'53.png').write_bytes(png(53,True))
                recolor=b''.join(rows).replace(b'\x80\x40\x20\xff',b'\x81\x41\x21\xff').replace(b'\x40\x50\x30\xff',b'\x41\x51\x31\xff')
                (self.root/'56.png').write_bytes(atlas2([recolor[y*(4*w+1):(y+1)*(4*w+1)] for y in range(h)]))
                (self.root/'54.png').write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(recolor))+chunk(b'IEND',b''))
        if detail_mid:
            (self.root/'24.png').write_bytes(png(24,True))
        if vision:
            for i in range(24,32):
                (self.root/f'{i}.png').write_bytes(png(i,i>=26))
        if fresh:
            for i in range(12 if with_mid else 11):
                (self.root/f'{32+i}.png').write_bytes(png(32+i,i not in ((0,1,4,8) if with_mid else (0,1,4,7) if props_first else (0,1,4)),(1536,1024) if i in (4,5,6) else (2560,1440)))
        legacy_seed=self.seed_legacy_source(db,staged) if not fresh and not (continuation or two_plate) else None
        (self.root/'legacy-seed.json').write_text(json.dumps(legacy_seed))
        result=subprocess.run([*NODE,MAIN,str(db),str(self.root/'inbox'),origin,
            (workers/'workflow-production/image/background-layer-worker.mjs').as_uri(),str(self.root),'fresh' if fresh else 'split-only' if split_only else 'legacy','detail-section-replace' if replace_sheet else 'whole-plates-sheet' if prop_sheet else 'whole-plates-empty' if no_props else 'whole-plates' if two_plate else 'scene-continuation' if continuation else 'depth-skip-test' if skip_absent else 'depth-mid-three' if detail_mid else 'depth-tabs' if depth_tabs else 'staged-depth' if staged else 'middle-background' if with_mid else 'props-first' if props_first else 'shared-far' if shared_far else 'vision-seven' if vision else 'split-seven' if seven else ''],
            cwd=REPO,capture_output=True,timeout=180,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        if fresh:
            self.assertEqual(json.loads(result.stdout),{'retired':True})
            self.assertEqual(live_writer_checks,[])
            return
        self.assertEqual(len(live_writer_checks),(20 if replace_sheet else 16 if prop_sheet else 8 if continuation or two_plate else (16 if detail_mid else 14) if depth_tabs else (20 if vision else 12 if seven else 11) if split_only else 15)-(4 if legacy_seed else 0))
        continuation=continuation or two_plate
        summary=json.loads(result.stdout)
        target=summary['target'];root=self.data/'cinematics'/'background-layer-sets'
        catalog=json.loads((root/'meta'/'content.json').read_bytes())
        self.assertEqual(catalog['schemaVersion'],'ngs.background-layer-folder-catalog.v1')
        if continuation:
            self.assertEqual(set(catalog['itemIds']),{target,summary['continuation'],*([summary['detail'],summary['variation']] if prop_sheet else [])})
            first=json.loads((root/target/'source.json').read_bytes())
            later=json.loads((root/summary['continuation']/'source.json').read_bytes())
            self.assertNotEqual(first['assets'][0]['sha256'],later['assets'][0]['sha256'])
            self.assertNotIn('sceneReference',first)
            self.assertNotIn('sceneReference',later)
            self.assertEqual([x['id'] for x in first['assets']],['original','far','whole-ground','whole-props'])
            self.assertEqual([x['id'] for x in later['assets']],
                             ['original','far','whole-ground',*([] if no_props else ['whole-props'])])
            if no_props:self.assertEqual(later['skippedLayers'],{'whole-props':'no_props'})
            if prop_sheet:
                detail=json.loads((root/summary['detail']/'source.json').read_bytes())
                self.assertEqual(detail['depthGroup'],'detail-prop-sheet')
                self.assertEqual(detail['reference']['bundleId'],summary['variation'])
                variant=json.loads((root/summary['variation']/'source.json').read_bytes())
                self.assertEqual([x['id'] for x in variant['assets']], ['original','far','whole-ground','whole-props'])
                self.assertEqual(detail['placementAssets'][0]['sha256'],variant['assets'][2]['sha256'])
                self.assertEqual([x['id'] for x in detail['placementAssets']], ['whole-ground','scene-props','left-foreground-props','right-foreground-props'])
                for layer in detail['placementAssets']:
                    raw=(root/summary['detail']/(layer['sha256']+'.png')).read_bytes()
                    self.assertEqual(hashlib.sha256(raw).hexdigest(),layer['sha256'])
                    self.assertNotIn('textureScale',layer)
                    self.assertEqual(struct.unpack_from('>II',raw,16),(layer['width'],layer['height']))
                    if layer['id']=='scene-props':self.assertEqual((layer['width'],layer['height']),(4480,1040))
                bundle=root/summary['detail']
                archive=bundle/'.prop-atlas-sources'
                self.assertEqual(len(list(archive.iterdir())),2 if replace_sheet else 1)
                originals=[]
                with bind() as transport:
                    for src in archive.iterdir():
                        slot={'bundleId':summary['detail'],'parentId':src.name,'index':3,'id':'prop-sheet','atlasStage':'render'}
                        req=Request(transport.request_url('/v1/workflow/background-layers/source'),
                                    data=json.dumps(slot).encode(),method='POST',
                                    headers={'Authorization':'Bearer '+transport.token,'Content-Type':'application/json'})
                        with urlopen(req) as response:
                            raw=json.load(response)
                        content=base64.b64decode(raw['base64'])
                        self.assertEqual(raw['receipt']['sha256'],hashlib.sha256(content).hexdigest())
                        self.assertEqual(struct.unpack_from('>II',content,16),(2560,1440))
                        self.assertFalse((bundle/(raw['receipt']['sha256']+'.png')).exists())
                        self.assertFalse((bundle/'versions'/src.name/'03-prop-sheet-rendered.png').exists())
                        originals.append(content)
                self.assertCountEqual(originals,[(self.root/f'{i}.png').read_bytes() for i in ((47,54) if replace_sheet else (47,))])
                self.assertEqual([x['id'] for x in detail['assets']],['original','sky','distant-scenery','prop-sheet'])
                self.assertEqual(detail['assets'][0]['sha256'],later['assets'][0]['sha256'])
                if replace_sheet:
                    self.assertEqual(detail['revision'],3)
                    self.assertEqual([r['count'] for r in summary['replaceReceipts']],[2,1])
                    for asset,fixture in zip(detail['assets'][1:],(52,53,56)):
                        self.assertEqual(asset['sha256'],hashlib.sha256((self.root/f'{fixture}.png').read_bytes()).hexdigest())
                    for fixture in (17,21,55):
                        retired=hashlib.sha256((self.root/f'{fixture}.png').read_bytes()).hexdigest()
                        self.assertFalse((root/summary['detail']/(retired+'.png')).exists())
            return
        if depth_tabs:
            self.assertEqual(set(catalog['itemIds']),{target,summary['regenerated'],summary['split']})
            regenerated=json.loads((root/summary['regenerated']/'source.json').read_bytes())
            self.assertEqual(regenerated['depthGroup'],'regenerate-three')
            self.assertEqual([x['id'] for x in regenerated['assets']],['original','far','middle','near'])
            split=json.loads((root/summary['split']/'source.json').read_bytes())
            self.assertEqual(split['reference']['bundleId'],summary['regenerated'])
            self.assertEqual(split['sourceDepthSha256'],{x['id']:x['sha256'] for x in regenerated['assets'][1:]})
            self.assertEqual(len(split['assets']),7 if skip_absent else 9 if detail_mid else 7)
            if skip_absent:
                self.assertEqual(split['skippedLayers'],{'near-props':'no_architecture','near-background':'no_nature'})
                self.assertEqual([x['id'] for x in split['assets']][-1],'near-path')
                self.assertEqual(len(list((root/summary['split']).glob('*.png'))),7)
            if detail_mid:self.assertEqual([p['id'] for p in split['assets']][3:6],['middle-path','middle-background','middle-props'])
            return
        if split_only:
            if staged:
                row=json.loads((root/target/'source.json').read_bytes())
                self.assertEqual([a['id'] for a in row['assets']],['original','far','middle','near'])
                self.assertEqual(row['assets'][2]['sha256'],hashlib.sha256((self.root/'3.png').read_bytes()).hexdigest())
            self.assertEqual(set(catalog['itemIds']),({target,summary['split'],summary['vision']} if vision else {target,summary['split']}))
            split=json.loads((root/summary['split']/'source.json').read_bytes())
            self.assertEqual(split['depthGroup'],'split-seven-far' if shared_far else 'split-seven' if seven else 'split-six')
            self.assertEqual([x['id'] for x in split['assets']],
                             ['original','sky','distant-scenery',*(['near-backdrop'] if seven else []),'middle-path','middle-props','near-path','near-props'])
            self.assertEqual(split['sourceDepthSha256'],{role:hashlib.sha256((self.root/f'{i}.png').read_bytes()).hexdigest()
                             for role,i in zip(('far','middle','near'),(1,3,2) if staged else (1,2,3))})
            self.assertTrue(all((x['width'],x['height'])==(2560,1440) for x in split['assets']))
            if shared_far:
                ref=split['farSourceAsset']
                self.assertEqual(ref['sha256'],split['sourceDepthSha256']['far'])
                self.assertEqual((root/summary['split']/(ref['sha256']+'.png')).read_bytes(),(self.root/'1.png').read_bytes())
                self.assertNotIn(ref['sha256'],[x['sha256'] for x in split['assets']])
            if vision:
                row=json.loads((root/summary['vision']/'source.json').read_bytes())
                self.assertEqual(row['depthGroup'],'vision-seven')
                self.assertEqual(row['reference']['bundleId'],split['id'])
                self.assertEqual(row['sourceLayerSha256'],{a['id']:a['sha256'] for a in split['assets'][1:]})
                self.assertNotIn('sourceDepthSha256',row)
                self.assertNotEqual(row['assets'][1:],split['assets'][1:])
            return
        self.assertEqual(set(catalog['itemIds']),{target,summary['far'],summary['near']})
        for name,counts in [('far',4),('near',3)]:
            group=json.loads((root/summary[name]/'source.json').read_bytes())
            self.assertEqual(group['depthGroup'],name)
            self.assertEqual(group['reference'],summary['reference'])
            self.assertEqual(group['assets'][0]['sha256'],summary['reference']['sha256'])
            self.assertEqual((group['assets'][0]['width'],group['assets'][0]['height']),(2560,1440))
            self.assertEqual(group['aspectRatio'],'2:1' if name=='far' else '3:1')
            self.assertTrue(all((x['width'],x['height'])==((640,320) if name=='far' else (900,300)) for x in group['assets'][1:]))
            self.assertEqual(len(group['assets']),counts)
        head=(root/target/'source.json').read_bytes()
        self.assertEqual(catalog['entries'][target]['sha256'],hashlib.sha256(head).hexdigest())
        row=json.loads(head);self.assertEqual(row['revision'],2)
        self.assertEqual(len(list((root/target/'versions').iterdir())),2)
        self.assertEqual(len(list((root/target).glob('*.png'))),8)
        self.assertEqual(summary['children'],[])
        # Exercise scoped transport admission through PDS and the authenticated
        # writer. A cancelled, never-published partial has no public catalog entry.
        parent='request.official.'+'f'*64
        raw=json.dumps({'schemaVersion':'ngs.background-layer-workflow.v1','projectId':'binari'},
                       sort_keys=True,separators=(',',':'))
        with sqlite3.connect(db) as cx:
            cx.execute("INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,'not_claimable',?,'WORKFLOW_CANCELLED_BY_OWNER')",
                       (parent,'binari','background.layer.workflow','ngs.background-layer-workflow.v1',raw,
                        hashlib.sha256(raw.encode()).hexdigest(),1,1))
        bundle='background.layers.'+hashlib.sha256(json.dumps(['background.layer.workflow',parent],separators=(',',':')).encode()).hexdigest()
        temporary=root/bundle
        temporary.mkdir()
        (temporary/'sample.png').write_bytes(b'fixture')
        for _ in range(2):
            packet=Request(origin+PATH+'/archive',data=json.dumps({'officialRequestId':parent}).encode(),
                           headers={'Content-Type':'application/json'},method='POST')
            with urlopen(packet) as result:self.assertTrue(json.load(result)['archived'])
        self.assertFalse(temporary.exists())
        self.assertTrue((root/'.storage-quarantine'/parent/'target'/'sample.png').is_file())

