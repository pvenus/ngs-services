import test from 'node:test';
import assert from 'node:assert/strict';
import {buildPlan} from './planner.mjs';
import {canonical,sha} from './envelope.mjs';
test('pinned prop delete plans one physical folder, no grouped or stale counterpart',()=>{
 const target={root:'canonical-files/binari/props',path:'lantern',kind:'directory'};
 const expected={revision:2,sha256:'a'.repeat(64)};
 const payload={schemaVersion:'ngs.file-delete.v1',projectId:'binari',target,expected};
 const officialRequestId='request.official.'+'b'.repeat(64);
 const row={officialRequestId,requestType:'file.delete',schemaVersion:payload.schemaVersion,projectId:'binari',
  payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1};
 assert.deepEqual(buildPlan(row),{payload:canonical(payload),tasks:[
  {id:'workflow.task.'+sha(canonical([officialRequestId,'file_delete'])),key:'file_delete',
   type:'file.delete',workerType:'file',dependsOn:null,input:{target,expected}}]});
 assert.throws(()=>buildPlan({...row,payload:{...payload,target:{...target,kind:'file'}}}));
});

test('NPC plans one physical target pinned to the published creation task',()=>{
 const target={root:'canonical-files/binari/npcs',path:'npc.lantern',kind:'directory'};
 const expected={creationTaskId:'workflow.task.'+'a'.repeat(64)};
 const payload={schemaVersion:'ngs.file-delete.v1',projectId:'binari',target,expected};
 const officialRequestId='request.official.'+'b'.repeat(64);
 const row={officialRequestId,requestType:'file.delete',schemaVersion:payload.schemaVersion,projectId:'binari',
  payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1};
 assert.deepEqual(buildPlan(row).tasks.map(({type,workerType,input})=>({type,workerType,input})),
  [{type:'file.delete',workerType:'file',input:{target,expected}}]);
});

test('background folder plans one task and accepts historical ingress on rollout',()=>{
 const root='canonical-files/binari/cinematics/backgrounds',hash='e'.repeat(64);
 const expected={sourceRequestId:'request.official.'+'a'.repeat(64)};
 const payload={schemaVersion:'ngs.file-delete.v1',projectId:'binari',expected};
 const plan=(target,i)=>{const p={...payload,target};return buildPlan({
  officialRequestId:'request.official.'+i.repeat(64),requestType:'file.delete',schemaVersion:payload.schemaVersion,
  projectId:'binari',payload:p,payloadSha256:sha(canonical(p)),status:'registered',registeredAt:1});};
 for(const [extension,i] of [['json','b'],['png','c']]){
  const target={root,path:hash+'.'+extension,kind:'file'};
  const result=plan(target,i);
  assert.equal(result.tasks.length,1);
  assert.deepEqual(result.tasks[0].input,{target,expected});
 }
 const target={root,path:hash,kind:'directory'};
 const result=plan(target,'d');
 assert.equal(result.tasks.length,1);
 assert.deepEqual(result.tasks[0].input,{target,expected});
 assert.throws(()=>plan({root,path:hash+'.mp4',kind:'file'},'d'));
});

test('motion preset delete plans one directory and preserves the exact published metadata digest',()=>{
 const target={root:'canonical-files/binari/motion-presets',path:'Sword-2d',kind:'directory'};
 const expected={presetSha256:'a'.repeat(64)};
 const payload={schemaVersion:'ngs.file-delete.v1',projectId:'binari',target,expected};
 const plan=p=>buildPlan({officialRequestId:'request.official.'+'b'.repeat(64),requestType:'file.delete',
  schemaVersion:payload.schemaVersion,projectId:'binari',payload:p,payloadSha256:sha(canonical(p)),status:'registered',registeredAt:1});
 const {tasks}=plan(payload);
 assert.deepEqual(tasks.map(({key,type,workerType,input})=>({key,type,workerType,input})),
  [{key:'file_delete',type:'file.delete',workerType:'file',input:{target,expected}}]);
 for(const path of ['Meta','assets','PRESETS','../Sword-2d','Sword-2d/sub','a'.repeat(129)]){
  assert.throws(()=>plan({...payload,target:{...target,path}}));
 }
 assert.throws(()=>plan({...payload,target:{...target,kind:'file'}}));
 assert.throws(()=>plan({...payload,expected:{...expected,revision:1}}));
 assert.throws(()=>plan({...payload,expected:{presetSha256:expected.presetSha256.toUpperCase()}}));
});

test('UI asset, title, effect and TTS delete each plan one official item directory, pinned to the raw published digest',()=>{
 const id='request.official.'+'a'.repeat(64),expected={sha256:'b'.repeat(64)};
 const schemaVersion='ngs.file-delete.v1',projectId='binari';
 const plan=payload=>buildPlan({
  officialRequestId:'request.official.'+'c'.repeat(64),requestType:'file.delete',schemaVersion,projectId,
  payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1,
 });
 for(const root of ['canonical-files/binari/ui-assets','canonical-files/binari/titles','canonical-files/binari/effect','canonical-files/binari/tts']){
  const target={root,path:id,kind:'directory'};
  const payload={schemaVersion,projectId,target,expected};
  assert.deepEqual(plan(payload).tasks.map(({key,workerType,input})=>({key,workerType,input})),
   [{key:'file_delete',workerType:'file',input:{target,expected}}]);
  for(const path of ['meta','../'+id,id+'/metadata.json',id+'\n',id.toUpperCase()]){
   assert.throws(()=>plan({...payload,target:{...target,path}}));
  }
  assert.throws(()=>plan({...payload,target:{...target,kind:'file'}}));
  assert.throws(()=>plan({...payload,expected:{...expected,revision:1}}));
  assert.throws(()=>plan({...payload,expected:{sha256:expected.sha256.toUpperCase()}}));
 }
});

test('nonrepresentative NPC portrait groups plan one scoped exact delete and protect representative',()=>{
 const target={root:'canonical-files/binari/npcs/portrait-groups',path:'npc.momo/named-happy',kind:'directory'};
 const expected={sourceSha256:'a'.repeat(64)},schemaVersion='ngs.file-delete.v1',projectId='binari';
 const plan=payload=>buildPlan({officialRequestId:'request.official.'+'e'.repeat(64),requestType:'file.delete',
  schemaVersion,projectId,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1});
 for(const source of ['named-happy','named-idle','named-combat','standard-idle','standard-combat']){
  const t={...target,path:'npc.momo/'+source};
  assert.deepEqual(plan({schemaVersion,projectId,target:t,expected}).tasks.map(({key,workerType,input})=>({key,workerType,input})),
   [{key:'file_delete',workerType:'file',input:{target:t,expected}}]);
 }
 for(const path of ['npc.momo/standard-representative','npc.momo/named-representative','npc.momo/../named-happy']){
  assert.throws(()=>plan({schemaVersion,projectId,target:{...target,path},expected}));
 }
 assert.throws(()=>plan({schemaVersion,projectId,target,expected:{sourceSha256:'A'.repeat(64)}}));
});

test('named NPC animation folder deletion is planned as one exact pinned operation',()=>{
 const target={root:'canonical-files/binari/npcs/animation-items',path:'npc.seojin/animation.'+'a'.repeat(64),kind:'directory'};
 const expected={officialRequestId:'request.official.'+'b'.repeat(64),sha256:'c'.repeat(64)};
 const schemaVersion='ngs.file-delete.v1',projectId='binari';
 const plan=payload=>buildPlan({officialRequestId:'request.official.'+'e'.repeat(64),requestType:'file.delete',
  schemaVersion,projectId,payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1});
 assert.deepEqual(plan({schemaVersion,projectId,target,expected}).tasks.map(({key,workerType,input})=>({key,workerType,input})),
  [{key:'file_delete',workerType:'file',input:{target,expected}}]);
 for(const path of ['npc.seojin','npc.seojin/../animation.'+'a'.repeat(64),target.path+'/raw/'])
  assert.throws(()=>plan({schemaVersion,projectId,target:{...target,path},expected}));
 assert.throws(()=>plan({schemaVersion,projectId,target,expected:{...expected,revision:1}}));
});

test('published background layer deletion plans exactly one pinned set folder',()=>{
 const target={root:'canonical-files/binari/background-layers',path:'background.layers.'+'a'.repeat(64),kind:'directory'};
 const expected={revision:2,officialRequestId:'request.official.'+'b'.repeat(64)};
 const plan=payload=>buildPlan({officialRequestId:'request.official.'+'c'.repeat(64),requestType:'file.delete',
  schemaVersion:payload.schemaVersion,projectId:'binari',payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:1});
 const payload={schemaVersion:'ngs.file-delete.v1',projectId:'binari',target,expected};
 assert.deepEqual(plan(payload).tasks.map(({key,type,workerType,input})=>({key,type,workerType,input})),
  [{key:'file_delete',type:'file.delete',workerType:'file',input:{target,expected}}]);
 const family=[{id:'background.layers.'+'d'.repeat(64),revision:3,officialRequestId:expected.officialRequestId}];
 assert.deepEqual(plan({...payload,expected:{...expected,family}}).tasks.map(t=>t.input),
  [{target,expected:{...expected,family}}]);
 assert.throws(()=>plan({...payload,expected:{...expected,family:[...family,...family]}}),/NGS_FILE_DELETE_PAYLOAD_INVALID/);
 for(const path of ['meta',target.path+'/source.json',expected.officialRequestId])
  assert.throws(()=>plan({...payload,target:{...target,path}}));
});

test('NPC design variant file deletion is exact, never the original or fixed cutout',()=>{
 const root='canonical-files/binari/npcs/design-variants',owner='npc.fixture';
 const target={root,kind:'directory',path:owner+'/variant-'+'b'.repeat(64)},expected={sha256:'f'.repeat(64)};
 const schemaVersion='ngs.file-delete.v1',projectId='binari';
 const plan=(t,b=expected)=>{
  const payload={schemaVersion,projectId,target:t,expected:b};
  return buildPlan({officialRequestId:'request.official.'+'e'.repeat(64),requestType:'file.delete',schemaVersion,projectId,
   payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:7});
 };
 assert.deepEqual(plan(target).tasks.map(t=>t.input),[{target,expected}]);
 for(const path of [owner+'/cutout-'+'a'.repeat(64),owner+'/original','../'+target.path,target.path+'/image.png'])
  assert.throws(()=>plan({...target,path}),/NGS_FILE_DELETE_PAYLOAD_INVALID/);
 assert.throws(()=>plan({...target,kind:'file'}),/NGS_FILE_DELETE_PAYLOAD_INVALID/);
 assert.throws(()=>plan(target,{sha256:'x'.repeat(64)}),/NGS_FILE_DELETE_PAYLOAD_INVALID/);
});

test('story direction pin plans exactly one file task without changing its owner',()=>{
 const id=n=>'request.official.'+n.repeat(64),target={root:'canonical-files/binari/stories',
  path:id('a')+'/directions/'+id('b'),kind:'directory'};
 const expected={officialRequestId:id('b'),sha256:'c'.repeat(64)};
 const projectId='binari',schemaVersion='ngs.file-delete.v1',payload={projectId,schemaVersion,target,expected};
 const req={officialRequestId:id('e'),projectId,schemaVersion,requestType:'file.delete',registeredAt:1,status:'registered'};
 assert.deepEqual(buildPlan({...req,payload,payloadSha256:sha(canonical(payload))}).tasks.map(t=>t.input),[{target,expected}]);
 const bad={...payload,target:{...target,path:id('a')+'/chapters/'+id('b')}};
 assert.throws(()=>buildPlan({...req,payload:bad,payloadSha256:sha(canonical(bad))}),/NGS_FILE_DELETE_PAYLOAD_INVALID/);
});
