import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

const code=readFileSync(new URL('./app.js',import.meta.url),'utf8');
test('request list asks for resubmission only for the exact unsupported failed reason',async()=>{
 const fixture=[
  {status:'failed',failureReason:'REQUEST_UNSUPPORTED_RECREATE'},
  {status:'failed',failureReason:'private text'},
  {status:'registered',failureReason:'REQUEST_UNSUPPORTED_RECREATE'},
 ];
 const elements=new Map();
 const node=()=>({children:[],textContent:'',dataset:{},
  append(...children){this.children.push(...children)},replaceChildren(...children){this.children=children},
  addEventListener(){},setAttribute(){}});
 const document={getElementById(id){if(!elements.has(id))elements.set(id,node());return elements.get(id)},
  createElement:node,addEventListener(){}};
 const requests=fixture.map((row,i)=>({...row,officialRequestId:'request.official.'+String(i).repeat(64),
  sourceId:'local',projectId:'binari',requestType:'npc.workflow',registeredAt:1}));
 runInNewContext(code,{document,AbortController,URLSearchParams,location:{search:''},
  fetch:async()=>Response.json({requests,nextCursor:null})});
 await new Promise(resolve=>setImmediate(resolve));
 const states=elements.get('rows').children.map(row=>row.children[1]);
 assert.equal(states.length,3);
 assert.equal(states[0].textContent,'실패');
 assert.equal(states[0].children[0].textContent,'이 버전에서 지원하지 않는 요청입니다. 새로 요청해 주세요.');
 assert.equal(states[1].children.length,0);
 assert.equal(states[2].children.length,0);
});

test('2D split progress distinguishes generation, encode and the exact eight-direction publish barrier',()=>{
 const node=()=>({children:[],textContent:'',dataset:{},append(){},replaceChildren(){},addEventListener(){},setAttribute(){}});
 const document={getElementById:node,createElement:node,addEventListener(){}};
 const api=runInNewContext(code+'\n;({stateFor,taskName,retryLabel});',{document,AbortController,URLSearchParams,location:{search:''},
  fetch:async()=>Response.json({requests:[],nextCursor:null})});
 const final={key:'motion_2d_finalize',type:'motion-preset.convert-2d.finalize',workerType:'postprocess',
  status:'pending',dependsOn:null};
 const parents=new Map(['n','ne','e','se','s','sw','w','nw'].map(d=>['motion_2d_encode_'+d,
  {type:'motion-preset.convert-2d.encode',workerType:'postprocess',status:d==='n'?'running':'completed'}]));
 assert.equal(api.taskName('motion_2d_frames_n'),'북 PNG 프레임 생성');
 assert.equal(api.taskName('motion_2d_encode_n'),'북 MP4 인코딩');
 assert.equal(api.stateFor(final,parents,'planned'),'pending');
 parents.get('motion_2d_encode_n').status='failed';
 assert.equal(api.stateFor(final,parents,'planned'),'blocked');
 parents.get('motion_2d_encode_n').status='completed';
 assert.equal(api.stateFor(final,parents,'planned'),'ready');
 parents.delete('motion_2d_encode_ne');
 assert.equal(api.stateFor(final,parents,'planned'),'pending');
});

test('request details show actual retry count over the stored limit',()=>{
 const el=()=>({append(){},replaceChildren(){},addEventListener(){},setAttribute(){},children:[]});
 const api=runInNewContext(code+'\n;retryLabel;',{
  document:{getElementById:el,createElement:el,addEventListener(){}},AbortController,URLSearchParams,location:{search:''},
  fetch:async()=>Response.json({requests:[],nextCursor:null})});
 assert.equal(api({retryCount:0,retryLimit:30}),'0 / 30');
 assert.equal(api({retryCount:5,retryLimit:30}),'5 / 30');
 assert.equal(api({retryCount:null,retryLimit:null}),'—');
 assert.match(readFileSync(new URL('./index.html',import.meta.url),'utf8'),/>재시도<\/th>/);
});

test('retry buttons are owner-loopback only and POST the selected row and revision',async()=>{
 const hits=[],seen=[];
 const node=()=>({addEventListener(key,fn){this[key]=fn;},setAttribute(){}});
 const api=runInNewContext(code+'\n;({canControlRetry,retryButton,stateFor});',{
  document:{getElementById(){return null;},createElement:node},
  location:{hostname:'127.0.0.1'},AbortSignal,
  fetch:async(url,arg)=>{const body=JSON.parse(arg.body);hits.push({url,body});
   return Response.json({ok:true,taskKey:body.taskKey,retryCount:0,state:body.action==='reset'?'held':'pending'});}
 });
 const task={key:'npc_spritesheet_nw_pixel_split',status:'failed',updatedAt:100,retryCount:3,retryLimit:3};
 assert.equal(api.canControlRetry(task),true);
 assert.equal(api.canControlRetry({...task,retryCount:2}),false);
 assert.equal(api.canControlRetry({...task,status:'running'}),false);
 assert.equal(api.canControlRetry(task,'192.168.1.2'),false);
 const id='request.official.'+'a'.repeat(64);
 const reset=api.retryButton(id,task,()=>{},s=>seen.push(s));
 assert.equal(reset.textContent,'횟수 초기화');
 await reset.click();
 assert.equal(hits.length,1,'reset never sends a restart');
 const held={...task,retryHeld:true,retryCount:0,retryRevision:8000000000000200};
 assert.equal(api.stateFor(held,new Map(),'failed'),'held');
 assert.equal(api.canControlRetry(held),true);
 const start=api.retryButton(id,held,()=>{},s=>seen.push(s));
 assert.equal(start.textContent,'재시작');
 await start.click();
 assert.deepEqual(hits,[
  {url:'/api/workflow-task-retry',body:{action:'reset',requestId:id,taskKey:task.key,revision:100}},
  {url:'/api/workflow-task-retry',body:{action:'restart',requestId:id,taskKey:task.key,revision:held.retryRevision}},
 ]);
 assert.match(seen[0],/재시작을 누르기 전에는 실행되지 않습니다/);
});

test('only document and image provider blocks show a Blocked badge; failure handling stays identical',()=>{
 const api=runInNewContext(code+'\n;({progressLabel,blockedReasonLabel,stateFor,canControlRetry});',{
  document:{getElementById(){return null;},addEventListener(){}},location:{hostname:'127.0.0.1'}
 });
 for(const workerType of ['document','image','animation','postprocess','file','audio']){
  const task={status:'failed',displayStatus:'blocked',workerType,retryCount:30,retryLimit:30};
  const state=api.stateFor(task,new Map(),'planned');
  assert.equal(state,'failed');assert.equal(api.canControlRetry(task),true);
  assert.equal(api.progressLabel(task,state),['document','image'].includes(workerType)?'Blocked':'실패');
  assert.equal(api.progressLabel(task,'blocked'),'선행 실패');
  assert.equal(api.progressLabel(task,'held'),'수동 재시작 대기');
  assert.equal(api.blockedReasonLabel({...task,blockedReason:'tool_denied'},state),
    ['document','image'].includes(workerType)?'CLI 보고: 이미지 도구 호출이 거절됨':null);
  assert.equal(api.blockedReasonLabel(task,'running'),null);
 }
});

test('background source conflict has a disclosure, shows exact text not HTML, and handles missing historical prompt',()=>{
 const node=tag=>({tag,children:[],append(...children){this.children.push(...children)}});
 const draw=runInNewContext(code+'\n;imageConflictDetails;',{
  document:{getElementById(){return null;},createElement:node},location:{search:''}});
 const task={type:'background.layer.image',workerType:'image',blockedReason:'source_conflict'};
 const empty=draw(task);
 assert.equal(empty.children[0].textContent,'상세보기');
 assert.match(empty.children[1].textContent,/기록되지 않았습니다/);
 const prompt='<img src=x onerror=alert(1)>\n중경 프랍을 그린다.';
 const detail=draw({...task,blockedPrompt:{plate:'middle-props',prompt,transparent:true,referenceCount:2}});
 assert.equal(detail.children[3].tag,'pre');
 assert.equal(detail.children[3].textContent,prompt);
 assert.equal(detail.children[3].innerHTML,undefined);
 assert.match(detail.children[1].textContent,/참조 2장/);
 assert.equal(draw({...task,blockedReason:'policy_blocked'}),null);
});

test('project and request type have separate columns; project and status filter the same ledger and reset pagination',async()=>{
 const calls=[],elements=new Map();
 const node=()=>({children:[],textContent:'',dataset:{},append(...children){this.children.push(...children)},replaceChildren(...children){this.children=children},addEventListener(name,fn){this[name]=fn},setAttribute(){}});
 const document={getElementById(id){if(!elements.has(id))elements.set(id,node());return elements.get(id)},createElement:node,addEventListener(){}};
 const rows=[{officialRequestId:'request.official.'+'a'.repeat(64),sourceId:'local',projectId:'binari',requestType:'concept.category.workflow',registeredAt:1,status:'registered'}, {officialRequestId:'request.official.'+'b'.repeat(64),sourceId:'local',projectId:'card-company',requestType:'card.original.generate',registeredAt:2,status:'completed'}];
 runInNewContext(code,{document,AbortController,URLSearchParams,location:{search:''},fetch:async(url)=>{
  const q=new URLSearchParams(url.split('?')[1]);calls.push(Object.fromEntries(q));
  const selected=rows.filter(r=>(!q.has('projectId')||r.projectId===q.get('projectId'))&&(!q.has('status')||r.status===q.get('status')));
  return Response.json({requests:selected,nextCursor:q.has('projectId')?null:'next-page'});
 }});
 const tick=()=>new Promise(resolve=>setImmediate(resolve));await tick();
 assert.deepEqual(elements.get('rows').children.map(r=>r.children.slice(3,5).map(c=>c.textContent)),[['비나리','concept.category.workflow'],['DECK//HACK','card.original.generate']]);
 elements.get('next').onclick();await tick();
 assert.equal(calls.at(-1).cursor,'next-page');
 elements.get('project-filter').change({target:{value:'card-company'}});await tick();
 assert.deepEqual(calls.at(-1),{limit:'25',projectId:'card-company'});
 assert.equal(elements.get('rows').children.length,1);
 elements.get('status-filter').change({target:{value:'completed'}});await tick();
 assert.deepEqual(calls.at(-1),{limit:'25',status:'completed',projectId:'card-company'});
 elements.get('project-filter').change({target:{value:''}});await tick();
 assert.deepEqual(calls.at(-1),{limit:'25',status:'completed'});
 const html=readFileSync(new URL('./index.html',import.meta.url),'utf8');
 assert.match(html,/<th scope="col">프로젝트<\/th><th scope="col">유형<\/th>/);
});
