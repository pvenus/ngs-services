import {verifyExtraCinematicReadback} from './cinematic-readback.mjs';
import assert from 'node:assert/strict';
import test from 'node:test';
import {buildPlan,PlannerStore,pollOnce} from './planner.mjs';
import {canonical,sha} from './envelope.mjs';
import {cinematicTask,cinematicTaskType,cinematicType,cinematicSchema,cinematicResultRef} from './cinematic-envelope.mjs';

const oid='request.official.'+'a'.repeat(64),sourceSha256='b'.repeat(64);
const p={schemaVersion:cinematicSchema,projectId:'binari',sourceSha256,motionPrompt:'00–02 초\n좌에서 우로 이동'};
const request=(payload=p)=>({officialRequestId:oid,projectId:'binari',requestType:cinematicType,schemaVersion:cinematicSchema,
 payload,payloadSha256:sha(canonical(payload)),status:'registered',registeredAt:10});
const ref=cinematicResultRef(oid);
const m={schemaVersion:'ngs.cinematic-result.v1',projectId:'binari',officialRequestId:oid,sha256:'c'.repeat(64),
 sourceSha256,bytes:12000,mimeType:'video/mp4',width:512,height:352,fps:24,frameCount:45};

test('cinematic persists exactly one animation task with no matting/postprocess lane',()=>{
 const row=request();
 const out=buildPlan(row);
 assert.deepEqual(out,{payload:canonical(p),tasks:[{id:'workflow.task.'+sha(canonical([oid,cinematicTask])),
  key:cinematicTask,type:cinematicTaskType,workerType:'animation',dependsOn:null,input:{sourceSha256,motionPrompt:p.motionPrompt}}]});
 for(const value of [{...p,sourceUrl:'https://example.invalid/a.png'},{...p,sourceSha256:'../path'},
  {...p,motionPrompt:'bad embedding:local-file'},{...p,motionPrompt:'가'.repeat(667)}, {...p,removeBackground:true}])
  assert.throws(()=>buildPlan(request(value)),/NGS_CINEMATIC_PAYLOAD_INVALID/);
 const disabled=new PlannerStore(':memory:');
 try{assert.throws(()=>disabled.stage(row),/WORKFLOW_CINEMATIC_UNAVAILABLE/);}finally{disabled.close();}
});

test('RS remains planned until durable full-scene MP4 proof matches exact source and official request',async()=>{
 let proof=null;const store=new PlannerStore(':memory:',{cinematicEnabled:true,readCinematicPublication:async()=>proof});
 try{
  store.stage(request());store.acknowledge(oid);
  store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE official_request_id=?").run(ref,oid);
  const statuses=[];
  const rs={call:async(name,args)=>{
   if(name==='request_workflow_list')return {requests:[],nextCursor:null};
   statuses.push(args.status);return args;
  }};
  let result=await pollOnce(store,rs);
  assert.deepEqual(statuses,[]);assert.equal(result.completed,0);assert.equal(result.pollError,true);
  proof={ok:true,resultRef:ref,manifest:{...m,sourceSha256:'0'.repeat(64)}};
  result=await pollOnce(store,rs);assert.equal(result.completed,0);
  proof={ok:true,resultRef:ref,manifest:m};
  result=await pollOnce(store,rs);assert.equal(result.completed,1);assert.deepEqual(statuses,['completed']);
  assert.equal(store.db.prepare('SELECT reason FROM workflow_runs').get().reason,'RS_COMPLETED');
 }finally{store.close();}
});

test('PNG sequence graph and completion prove exact authored numeric curves without a postprocess stage',async()=>{
 const {cinematicSequenceType,cinematicSequenceSchema,cinematicSequenceResultRef}=await import('./cinematic-envelope.mjs');
 const playback={durationFrames:132,speedCurve:[{frame:0,rate:1/3},{frame:120,rate:0.0000001}],
  cameraCurve:[{frame:0,x:.5,y:.5,zoom:1},{frame:120,x:.6,y:.4,zoom:2}]};
 const payload={...p,schemaVersion:cinematicSequenceSchema,playback};
 const input={...request(payload),requestType:cinematicSequenceType,schemaVersion:cinematicSequenceSchema};
 const plan=buildPlan(input);
 assert.deepEqual(plan.tasks.map(t=>[t.key,t.type,t.workerType,t.dependsOn]),
  [['cinematic_sequence_render','cinematic.sequence.generate.render','animation',null]]);
 assert.deepEqual(plan.tasks[0].input,{sourceSha256,motionPrompt:p.motionPrompt,playback});
 const manifest={schemaVersion:'ngs.cinematic-sequence-result.v1',projectId:'binari',officialRequestId:oid,sourceSha256,
  width:512,height:352,masterFps:24,frameCount:45,frames:Array.from({length:45},(_,i)=>({index:i,sha256:'f'.repeat(64),bytes:1024})),playback};
 const resultRef=cinematicSequenceResultRef(oid);
 let proof=null;const store=new PlannerStore(':memory:',{cinematicEnabled:true,readCinematicPublication:async()=>proof});
 try{
  store.stage(input);store.acknowledge(oid);
  store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=?").run(resultRef);
  const evidence=store.terminalReady()[0];
  assert.equal(evidence.publication.family,'cinematic-sequence');
  assert.equal(await store.verifyCompletion(evidence),false);
  proof={ok:true,resultRef,manifest:{...manifest,playback:{...playback,durationFrames:140}}};
  assert.equal(await store.verifyCompletion(evidence),false);
  proof={ok:true,resultRef,manifest:{...manifest,frames:manifest.frames.slice(1)}};
  assert.equal(await store.verifyCompletion(evidence),false);
  proof={ok:true,resultRef,manifest};
  assert.equal(await store.verifyCompletion(evidence),true);
 }finally{store.close();}
});

test('formal pixel background has three exact dependencies and two image calls',async()=>{
 const {buildPlan}=await import('./planner.mjs');
 const {validateExtraCinematic,backgroundPixelType,backgroundPixelSchema}=await import('./cinematic-envelope.mjs');
 const payload={schemaVersion:backgroundPixelSchema,projectId:'binari',title:'어두운 앞마당',
  timeOfDay:'밤',season:'늦가을',mood:'고요함',color:'남청',location:'한옥',
  requirements:'동선을 읽을 수 있게',additionalNotes:''};
 const payloadSha256=sha(validateExtraCinematic(payload,'binari',backgroundPixelType));
 const officialRequestId='request.official.'+'a'.repeat(64);
 const row={officialRequestId,projectId:'binari',requestType:backgroundPixelType,schemaVersion:backgroundPixelSchema,
  payload,payloadSha256,registeredAt:1,status:'registered'};
 const plan=buildPlan(row);
 assert.deepEqual(plan.tasks.map(x=>[x.key,x.workerType]),[
  ['background_cinematic_source','image'],['background_pixel_generate','image'],['background_pixel_postprocess','postprocess']]);
 assert.deepEqual(plan.tasks.map(x=>x.dependsOn),[null,plan.tasks[0].id,plan.tasks[1].id]);
 assert.throws(()=>validateExtraCinematic({...payload,width:384},'binari',backgroundPixelType));
});

test('background requests choose one or two independent tasks and require both exact publication receipts',async()=>{
 const {backgroundAnimationType:type,backgroundAnimationSchema:schema,validateExtraCinematic,cinematicSequenceResultRef}=await import('./cinematic-envelope.mjs');
 const playback={durationFrames:132,speedCurve:[{frame:0,rate:1/3}],cameraCurve:[{frame:0,x:.5,y:.5,zoom:1}]};
 const pixel='c'.repeat(64);
 const payload={schemaVersion:schema,projectId:'binari',backgroundSha256:pixel,references:{cinematic:sourceSha256,pixel},
  motionPrompt:p.motionPrompt,playback};
 const asRow=payload=>({...request(payload),requestType:type,schemaVersion:schema,payloadSha256:sha(validateExtraCinematic(payload,'binari',type))});
 const row=asRow(payload),plan=buildPlan(row);
 assert.deepEqual(plan.tasks.map(t=>[t.workerType,t.dependsOn,t.input.variant,t.input.sourceSha256,t.input.motionPrompt]),
  [['animation',null,'cinematic',sourceSha256,p.motionPrompt],['animation',null,'pixel',pixel,p.motionPrompt]]);
 assert.equal(buildPlan(asRow({...payload,references:{pixel}})).tasks.length,1);
 for(const references of [{},{draft:pixel},{cinematic:pixel,pixel}])assert.throws(()=>asRow({...payload,references}),/INVALID/);
 let broken='pixel';
 const store=new PlannerStore(':memory:',{cinematicEnabled:true,readCinematicPublication:async out=>({ok:true,resultRef:out.resultRef,manifest:{
  schemaVersion:'ngs.cinematic-sequence-result.v1',projectId:'binari',officialRequestId:out.officialRequestId,
  sourceSha256:out.group.variant===broken?'d'.repeat(64):out.sourceSha256,group:out.group,playback,width:1024,height:704,
  upscale:{model:'seedvr2-7b-fp16',scale:2,sourceWidth:512,sourceHeight:352,...(out.group.variant==='pixel'?{pixelCorrection:{method:'reference-palette-v1',upscaledFramesSha256:'a'.repeat(64)}}:{})},
  masterFps:24,frameCount:45,frames:Array.from({length:45},(_,i)=>({index:i,bytes:1024,sha256:'e'.repeat(64)}))
 }})});
 try{
  store.stage(row);store.acknowledge(oid);
  const update=store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?");
  const finish=t=>update.run(cinematicSequenceResultRef('request.official.'+sha(canonical([oid,t.key]))),t.id);
  finish(plan.tasks[0]);
  assert.deepEqual(store.terminalReady(),[]);
  store.db.prepare("UPDATE workflow_tasks SET status='failed',retry_count=retry_limit WHERE task_id=?").run(plan.tasks[1].id);
  assert.deepEqual(store.terminalFailures(),[{official_request_id:oid,request_type:type}]);
  finish(plan.tasks[1]);
  const [candidate]=store.terminalReady();
  assert.equal(candidate.publication.outputs.length,2);
  assert.equal(await store.verifyCompletion(candidate),false);
  broken=null;
  assert.equal(await store.verifyCompletion(candidate),true);
 }finally{store.close();}
});

test('staged background is a graph of shared operations: independent lanes with real predecessor IDs',async()=>{
 const {backgroundAnimationType:type,backgroundAnimationStageSchema:schema,validateExtraCinematic}=await import('./cinematic-envelope.mjs');
 const playback={durationFrames:264,speedCurve:[{frame:0,rate:1/3}],cameraCurve:[{frame:0,x:.5,y:.5,zoom:1}]};
 const pixel='a'.repeat(64);
 const payload={schemaVersion:schema,projectId:'binari',backgroundSha256:pixel,references:{cinematic:sourceSha256,pixel},
  motionPrompt:p.motionPrompt,playback};
 const row={...request(payload),requestType:type,schemaVersion:schema,payloadSha256:sha(validateExtraCinematic(payload,'binari',type))};
 const {tasks}=buildPlan(row);
 assert.equal(tasks.length,7);
 for(const [variant,expected] of [['cinematic',['media.animation.render','media.frames.upscale','media.sequence.publish']],
  ['pixel',['media.animation.render','media.frames.upscale','media.frames.pixel-correct','media.sequence.publish']]]){
  const lane=tasks.filter(t=>t.input.variant===variant);
  assert.deepEqual(lane.map(t=>t.type),expected);
  assert.deepEqual(lane.map(t=>t.dependsOn),[null,...lane.slice(0,-1).map(t=>t.id)]);
 }
 const store=new PlannerStore(':memory:',{cinematicEnabled:true});
 try{
  store.stage(row);store.acknowledge(oid);
  const update=store.db.prepare("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?");
  for(const t of tasks){
   const id='request.official.'+sha(canonical([oid,'background_animation_'+t.input.variant]));
   update.run(t.input.stage==='publish'?'binari/cinematics/sequences/'+id+'/manifest.json':'background.transient.'+'e'.repeat(64),t.id);
  }
  const [done]=store.terminalReady();assert.equal(done.publication.outputs.length,2);
  store.db.prepare("UPDATE workflow_tasks SET status='failed',retry_count=retry_limit,result_ref=NULL WHERE task_key='background_animation_pixel_upscale'").run();
  store.db.prepare("UPDATE workflow_tasks SET status='pending',result_ref=NULL WHERE task_key IN ('background_animation_pixel_pixel_correct','background_animation_pixel_publish')").run();
  assert.equal(store.terminalReady().length,0);
  assert.deepEqual(store.terminalFailures(),[{official_request_id:oid,request_type:type}]);
 }finally{store.close();}
});

test('cinematic still readback remains flexible; map-background permits legacy 3:2 and exact QHD',async()=>{
 const {verifyExtraCinematicReadback}=await import('./cinematic-readback.mjs');
 for(const background of [false,true]){
  const prefix=background?'background':'cinematic';
  const resultRef='binari/cinematics/'+(background?'backgrounds':'sources')+'/'+sourceSha256+'.json';
  const candidate={family:background?'background.pixel.workflow':'cinematic.source.generate',officialRequestId:oid,title:'Wide source',resultRef};
  const manifest={schemaVersion:'ngs.'+prefix+'-source-result.v1',projectId:'binari',officialRequestId:oid,
   title:candidate.title+(background?' · 픽셀 보정':''),sha256:sourceSha256,bytes:12000,width:1536,height:1024};
  assert.equal(verifyExtraCinematicReadback(candidate,{ok:true,resultRef,manifest}),true);
  assert.equal(verifyExtraCinematicReadback(candidate,{ok:true,resultRef,manifest:{...manifest,height:768}}),!background);
  assert.equal(verifyExtraCinematicReadback(candidate,{ok:true,resultRef,manifest:{...manifest,width:2560,height:1440,bytes:9*1024*1024}}),background);
  assert.equal(verifyExtraCinematicReadback(candidate,{ok:true,resultRef,manifest:{...manifest,width:2560,height:1450}}),!background);
 }
});

test('Planner rejects retired UI PNG import while accepting official ImageGen',()=>{
 const plan=(requestType,payload)=>buildPlan({...request(payload),requestType,schemaVersion:payload.schemaVersion});
 const input={projectId:'binari',kind:'logo',title:'비나리'};
 assert.throws(()=>plan('ui.asset.import',{...input,schemaVersion:'ngs.ui-asset-import.v1',sha256:'a'.repeat(64)}),/WORKFLOW_ROW_INVALID/);
 const result=plan('ui.asset.generate',{...input,schemaVersion:'ngs.ui-asset-generate.v1',prompt:'Translucent ink'});
 assert.deepEqual(result.tasks.map(({type,workerType})=>[type,workerType]),[['ui.asset.generate','image']]);
});


test('Planner reads exact QHD only for the grouped compact background frame proof',async()=>{
 const {verifyCinematicSequenceReadback}=await import('./cinematic-readback.mjs');
 const playback={durationFrames:84,speedCurve:[{frame:0,rate:1/6}],cameraCurve:[{frame:0,zoom:1,x:.5,y:.5}]};
 const group={requestId:'request.official.'+'b'.repeat(64),variant:'cinematic',backgroundSha256:'a'.repeat(64)};
 const resultRef='binari/cinematics/sequences/'+oid+'/manifest.json';
 const candidate={officialRequestId:oid,resultRef,sourceSha256,playback,group};
 const upscale={model:'seedvr2-7b-fp16',scale:2,sourceWidth:512,sourceHeight:288,
  finalGeometry:{method:'uniform-resize-v1',width:2560,height:1440}};
 const manifest={schemaVersion:'ngs.cinematic-sequence-result.v1',projectId:'binari',officialRequestId:oid,
  sourceSha256,playback,group,upscale,masterFps:24,frameCount:8,width:2560,height:1440,
  frames:Array.from({length:8},(_,index)=>({index,sha256:'e'.repeat(64),bytes:10*1024*1024}))};
 const answer={ok:true,resultRef,manifest};
 assert.equal(verifyCinematicSequenceReadback(candidate,answer),true);
 assert.equal(verifyCinematicSequenceReadback({...candidate,group:undefined},answer),false);
 assert.equal(verifyCinematicSequenceReadback(candidate,{...answer,manifest:{...manifest,width:2559}}),false);
 assert.equal(verifyCinematicSequenceReadback(candidate,{...answer,manifest:{...manifest,upscale:{...upscale,sourceHeight:320}}}),false);
});

test('current background graph derives spiritual and pixel draft independently from one untouched original',async()=>{
 const {backgroundPixelType,backgroundPixelStageSchema,backgroundAnimationType,backgroundAnimationSpiritualSchema}=await import('./cinematic-envelope.mjs');
 const parent='request.official.'+'b'.repeat(64),reference='b'.repeat(64);
 const input={schemaVersion:backgroundPixelStageSchema,projectId:'binari',title:'장면',timeOfDay:'저녁',season:'초가을',mood:'고요',color:'검정',location:'한옥',requirements:'물웅덩이',additionalNotes:'',spiritualRequirements:'불꽃',sourceSceneSha256:reference};
 const graph=(type,payload)=>buildPlan({officialRequestId:parent,projectId:'binari',registeredAt:1,status:'registered',requestType:type,schemaVersion:payload.schemaVersion,payload,payloadSha256:sha(canonical(payload))},{cinematicEnabled:true});
 const ts=graph(backgroundPixelType,input).tasks;
 assert.deepEqual(ts.map(t=>t.key),['background_original','background_spiritual','background_pixel_generate','background_pixel_postprocess']);
 assert.deepEqual(ts.map(t=>t.dependsOn),[null,ts[0].id,ts[0].id,ts[2].id]);
 assert.ok(ts.every(t=>t.input.sourceSceneSha256===reference&&t.input.spiritualRequirements==='불꽃'));
 const store=new PlannerStore(':memory:',{cinematicEnabled:true});
 try{
  store.stage({officialRequestId:parent,projectId:'binari',registeredAt:1,status:'registered',requestType:backgroundPixelType,schemaVersion:input.schemaVersion,payload:input,payloadSha256:sha(canonical(input))});
  store.acknowledge(parent);
  store.db.prepare("UPDATE workflow_tasks SET status='failed',retry_count=retry_limit WHERE task_id=?").run(ts[0].id);
  assert.deepEqual(store.terminalFailures().map(row=>row.official_request_id),[parent]);
 }finally{store.close();}

 const anim={schemaVersion:backgroundAnimationSpiritualSchema,projectId:'binari',backgroundSha256:reference,references:{spiritual:reference},
  motionPrompt:'Looping flame',playback:{durationFrames:84,speedCurve:[{frame:0,rate:1/6}],cameraCurve:[{frame:0,zoom:1,x:.5,y:.5}]}};
 assert.deepEqual(graph(backgroundAnimationType,anim).tasks.map(t=>t.key),['background_animation_spiritual_wan','background_animation_spiritual_upscale','background_animation_spiritual_publish']);
 assert.throws(()=>graph(backgroundAnimationType,{...anim,references:{original:reference}}));
});

test('background upscale uses one animation job and rejects publication with wrong lineage or aspect',async()=>{
 const {backgroundUpscaleType,backgroundUpscaleSchema,cinematicSequenceResultRef}=await import('./cinematic-envelope.mjs');
 const {verifyExtraCinematicReadback}=await import('./cinematic-readback.mjs');
 const playback={durationFrames:84,speedCurve:[{frame:0,rate:1/6}],cameraCurve:[{frame:0,zoom:1,x:.5,y:.5}]};
 const sequenceId='request.official.'+'c'.repeat(64);
 const input={sequenceId,sourceSha256,expectedRevision:0,playback};
 const payload={schemaVersion:backgroundUpscaleSchema,projectId:'binari',...input};
 const row={...request(payload),requestType:backgroundUpscaleType,schemaVersion:backgroundUpscaleSchema};
 const plan=buildPlan(row,{cinematicEnabled:true});
 assert.deepEqual(plan.tasks,[{id:'workflow.task.'+sha(canonical([oid,'background_animation_upscale'])),
  key:'background_animation_upscale',type:backgroundUpscaleType,workerType:'animation',dependsOn:null,input}]);
 const resultRef=cinematicSequenceResultRef(oid),candidate={family:backgroundUpscaleType,officialRequestId:oid,resultRef,...input};
 const manifest={schemaVersion:'ngs.cinematic-sequence-result.v1',projectId:'binari',officialRequestId:oid,sourceSha256,
  width:5120,height:2880,masterFps:24,frameCount:8,group:{requestId:oid,variant:'pixel',backgroundSha256:'d'.repeat(64)},
  upscale:{model:'seedvr2-7b-fp16',sourceWidth:2560,sourceHeight:1440,sourceSequenceId:sequenceId,scale:2},
  frames:Array.from({length:8},(_,index)=>({index,bytes:100,sha256:'e'.repeat(64)})),playback};
 const proof=m=>verifyExtraCinematicReadback(candidate,{ok:true,resultRef,manifest:m});
 assert.equal(proof(manifest),true);
 assert.equal(proof({...manifest,height:2879}),false);
 assert.equal(proof({...manifest,upscale:{...manifest.upscale,sourceSequenceId:oid}}),false);
 assert.equal(proof({...manifest,group:{...manifest.group,requestId:sequenceId}}),false);
});

test('cinematic references are pinned in exactly one image task, with legacy input unchanged',async()=>{
 const {cinematicSourceType,cinematicSourceRequestSchema,validateExtraCinematic}=await import('./cinematic-envelope.mjs');
 const core={schemaVersion:cinematicSourceRequestSchema,projectId:'binari',title:'젖지 않은 발자국',prompt:'그릇 옆 좁은 물길.'};
 const references={backgroundSha256:'b'.repeat(64),characters:[{npcId:'npc.seojin',portraitSha256:'c'.repeat(64)}],
  story:{storyId:oid,revision:1,beatIds:['water-trace']}};
 const build=payload=>buildPlan({...request(payload),requestType:cinematicSourceType,schemaVersion:cinematicSourceRequestSchema,
  payloadSha256:sha(validateExtraCinematic(payload,'binari',cinematicSourceType))}).tasks;
 const [one]=build({...core,references});assert.equal(one.workerType,'image');assert.deepEqual(one.input,{title:core.title,prompt:core.prompt,references});
 assert.equal(build({...core,references}).length,1);
 assert.deepEqual(build(core)[0].input,{title:core.title,prompt:core.prompt});
 for(const invalid of [{...references,sourceUrl:'https://example.invalid/'},{...references,characters:[references.characters[0],references.characters[0]]},
  {...references,story:{...references.story,revision:0}},{...references,story:{...references.story,beatIds:['water-trace','water-trace']}},
  {characters:[],backgroundSha256:null,story:null}])assert.throws(()=>build({...core,references:invalid}),/NGS_CINEMATIC_PAYLOAD_INVALID/);
});

test('new short background result proves native 17 frames at 16fps',async()=>{
 const {verifyCinematicSequenceReadback}=await import('./cinematic-readback.mjs');
 const playback={durationFrames:17,speedCurve:[{frame:0,rate:1}],cameraCurve:[{frame:0,zoom:1,x:.5,y:.5}]};
 const group={requestId:'request.official.'+'b'.repeat(64),variant:'spiritual',backgroundSha256:'a'.repeat(64)};
 const resultRef='binari/cinematics/sequences/'+oid+'/manifest.json';
 const candidate={officialRequestId:oid,resultRef,sourceSha256,playback,group};
 const upscale={model:'seedvr2-7b-fp16',scale:2,sourceWidth:512,sourceHeight:288,
  finalGeometry:{method:'uniform-resize-v1',width:2560,height:1440}};
 const manifest={schemaVersion:'ngs.cinematic-sequence-result.v1',projectId:'binari',officialRequestId:oid,sourceSha256,playback,group,
  upscale,masterFps:16,frameCount:17,width:2560,height:1440,frames:Array.from({length:17},(_,index)=>({index,sha256:'e'.repeat(64),bytes:10000}))};
 assert.equal(verifyCinematicSequenceReadback(candidate,{ok:true,resultRef,manifest}),true);
 assert.equal(verifyCinematicSequenceReadback(candidate,{ok:true,resultRef,manifest:{...manifest,masterFps:24}}),false);
 assert.equal(verifyCinematicSequenceReadback(candidate,{ok:true,resultRef,manifest:{...manifest,frames:manifest.frames.slice(0,-1)}}),false);
});

test('vision and nonvision v4 loop requests have separate no-pixel task chains',async()=>{
 const {backgroundAnimationType,backgroundAnimationSplitSchema}=await import('./cinematic-envelope.mjs');
 const graph=(type,payload)=>buildPlan({officialRequestId:oid,projectId:'binari',registeredAt:1,status:'registered',requestType:type,schemaVersion:payload.schemaVersion,payload,payloadSha256:sha(canonical(payload))},{cinematicEnabled:true});
 const normal='a'.repeat(64),spiritual='b'.repeat(64);
 const request={schemaVersion:backgroundAnimationSplitSchema,projectId:'binari',backgroundSha256:normal,
  motionPrompt:'Continuous seamless ambient loop, static camera. Leaves rustle.',playback:{durationFrames:17,
   speedCurve:[{frame:0,rate:1}],cameraCurve:[{frame:0,zoom:1,x:.5,y:.5}]}};
 for(const [variant,source] of Object.entries({normal,spiritual})){
  const tasks=graph(backgroundAnimationType,{...request,references:{[variant]:source}}).tasks;
  assert.deepEqual(tasks.map(t=>t.key),['wan','upscale','publish'].map(v=>'background_animation_'+variant+'_'+v));
  assert.ok(tasks.every(t=>t.input.sourceSha256===source&&t.input.variant===variant&&t.input.backgroundSha256===normal));
 }
 for(const references of [{normal,spiritual},{pixel:normal},{cinematic:normal},{}]){
  assert.throws(()=>graph(backgroundAnimationType,{...request,references}));
 }
});

test('Story direction readback requires its independent result path and provenance',()=>{
 const id='request.official.'+'e'.repeat(64),parent='request.official.'+'f'.repeat(64),chapter='request.official.'+'d'.repeat(64);
 const resultRef=`binari/stories/directions/${id}/metadata.json`;
 const candidate={family:'cinematic.source.generate',officialRequestId:id,title:'연출',resultRef,
  references:{story:{storyId:chapter,revision:1,beatIds:['open']}}};
 const manifest={schemaVersion:'ngs.cinematic-source-result.v1',projectId:'binari',officialRequestId:id,title:'연출',
  sha256:'a'.repeat(64),bytes:57,width:16,height:16,storyOwnerId:parent,storyDirection:{storyId:chapter,revision:1,beatIds:['open']}};
 assert.equal(verifyExtraCinematicReadback(candidate,{ok:true,resultRef,manifest}),true);
 assert.equal(verifyExtraCinematicReadback(candidate,{ok:true,resultRef,manifest:{...manifest,storyOwnerId:chapter}}),false);
 const old='binari/cinematics/sources/'+manifest.sha256+'.json';
 assert.equal(verifyExtraCinematicReadback({...candidate,resultRef:old},{ok:true,resultRef:old,manifest}),false);
});

test('published nested story direction settles the existing request without restarting its image task',async()=>{
 const {cinematicSourceType:type,cinematicSourceRequestSchema:schema,validateExtraCinematic}=await import('./cinematic-envelope.mjs');
 const parent='request.official.'+'f'.repeat(64),chapter='request.official.'+'d'.repeat(64);
 const story={storyId:chapter,revision:3,beatIds:['chapter-source']};
 const references={backgroundSha256:null,characters:[],story,images:[
  {kind:'portrait',npcId:'npc.seojin',posePreset:'representative',sha256:'c'.repeat(64)}]};
 const payload={schemaVersion:schema,projectId:'binari',title:'정확한 챕터 연출',prompt:'정지 화면 한 장.',references};
 const row={...request(payload),requestType:type,schemaVersion:schema,payloadSha256:sha(validateExtraCinematic(payload,'binari',type))};
 const resultRef=`binari/stories/${parent}/directions/${oid}/metadata.json`;
 const published={schemaVersion:'ngs.cinematic-source-result.v1',projectId:'binari',officialRequestId:oid,
  title:payload.title,sha256:'b'.repeat(64),bytes:1024,width:1920,height:1080,storyOwnerId:parent,storyDirection:story};
 let proof=null;
 const statuses=[];
 const store=new PlannerStore(':memory:',{cinematicEnabled:true,readCinematicPublication:async()=>proof});
 const rs={call:async(name,args)=>{if(name==='request_workflow_list')return {requests:[],nextCursor:null};statuses.push(args);return args;}};
 try{
  store.stage(row);store.acknowledge(oid);
  const save=store.db.prepare("UPDATE workflow_tasks SET status='completed', result_ref=?");
  save.run(resultRef.replace(oid,chapter));
  assert.equal(store.terminalReady().length,0);
  save.run(resultRef);
  const [entry]=store.terminalReady();
  assert.equal(entry.publication.resultRef,resultRef);
  assert.equal((await pollOnce(store,rs)).completed,0);
  proof={ok:true,resultRef,manifest:{...published,storyDirection:{...story,revision:2}}};
  assert.equal((await pollOnce(store,rs)).completed,0);
  proof={ok:true,resultRef,manifest:{...published,storyOwnerId:'request.official.'+'9'.repeat(64)}};
  assert.equal((await pollOnce(store,rs)).completed,0);
  proof={ok:true,resultRef,manifest:published};
  assert.equal((await pollOnce(store,rs)).completed,1);
  assert.deepEqual(statuses,[{officialRequestId:oid,status:'completed'}]);
  const tasks=store.db.prepare('SELECT status,result_ref FROM workflow_tasks').all().map(x=>({...x}));
  assert.deepEqual(tasks,[{status:'completed',result_ref:resultRef}]);
  assert.equal(store.db.prepare('SELECT reason FROM workflow_runs').get().reason,'RS_COMPLETED');
 }finally{store.close();}
});

test('Story direction ordered pins pass both Request and Planner and plan one image task',async()=>{
 const planner=await import('./cinematic-envelope.mjs'),rs=await import('../request-service/cinematic-envelope.mjs');
 const {cinematicSourceType,cinematicSourceRequestSchema}=planner;
 const images=[
  {kind:'portrait',npcId:'npc.seojin',posePreset:'named-testing',sha256:'a'.repeat(64)},
  {kind:'background-composite',bundleId:'background.layers.'+'b'.repeat(64),revision:2,officialRequestId:oid,sha256:'c'.repeat(64)},
  {kind:'prop',propId:'jar-01',revision:1,sha256:'d'.repeat(64),assetSha256:'e'.repeat(64)},
 ];
 const refs={story:{storyId:oid,revision:1,beatIds:['chapter-source']},characters:[],backgroundSha256:null,images};
 const core={schemaVersion:cinematicSourceRequestSchema,projectId:'binari',title:'연출',prompt:'[이미지 1]을 왼쪽에 배치.'};
 const payload={...core,references:refs};
 const frozen=rs.validateExtraCinematic(payload,'binari',cinematicSourceType);
 assert.equal(planner.validateExtraCinematic(payload,'binari',cinematicSourceType),frozen);
 const result=buildPlan({...request(payload),requestType:cinematicSourceType,schemaVersion:cinematicSourceRequestSchema,payloadSha256:sha(frozen)});
 assert.equal(result.tasks.length,1);
 assert.deepEqual(result.tasks[0].input.references,refs);
 for(const bad of [{...refs,story:null},{...refs,backgroundSha256:'f'.repeat(64)},
  {...refs,images:[...images,{...images[0]}]},{...refs,images:[]},
  {...refs,images:[images[0],{...images[2],assetSha256:images[0].sha256}]},
  {...refs,images:[{...images[0],posePreset:'sixway-idle'}]},
  {...refs,images:[{...images[1],sourceUrl:'file:///'}]},
  {...refs,images:[{...images[1],kind:'background-layer'}]},
  {...refs,images:Array.from({length:13},(_,i)=>({...images[2],propId:'prop-'+i}))}]) {
   for (const v of [rs,planner]) assert.throws(()=>v.validateExtraCinematic({...core,references:bad},'binari',cinematicSourceType),/NGS_CINEMATIC_PAYLOAD_INVALID/);
 }
});
