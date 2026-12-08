import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

const code=readFileSync(new URL('./deployments.js',import.meta.url),'utf8');
const csrf='f'.repeat(64),a='a'.repeat(40),b='b'.repeat(40);
const date='2026-11-21T18:01:02Z',newDate='2026-11-21T18:08:15Z';
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const layout={ngs:['ngs-local','ngs-space'],services:['request-service','rs-mcp','workflow-planner','filex-writer','backend-stack'],
 workers:['worker-document','worker-document-2','worker-file','worker-image','worker-image-2','worker-image-3','worker-image-4','worker-animation','worker-postprocess','worker-audio']};
function data({all=true,running=false,compare=null}={}){
 const groups=Object.entries(layout).map(([id,targets])=>({id,label:id,targets:[...targets],canDeploy:true}));
 return {csrf,observed:{local:{sha:a,deployedAt:date},space:{sha:b,deployedAt:newDate}},cycle:{groups,
  comparison:compare,sourceComparison:running?'unknown':'different-local-source',canDeployAll:all,targets:groups.flatMap(({id,targets})=>targets.map(target=>({
   id:target,label:target,group:id,state:target==='ngs-space'&&running?'running':target==='worker-image'?'blocked':
    target==='worker-file'?'not_configured':'ready',
   candidateSha:target==='worker-file'?'e'.repeat(40):a,
   observed:target==='worker-file'?{sha:b,deployedAt:'2026-02-30T01:05:01Z'}:
    target==='worker-document'?{sha:a,deployedAt:date}:null,
   canDeploy:!['worker-file','worker-image'].includes(target),
  })))}};
}
function fixtures(fetcher,extras={}){
 const ids=new Map(),hits=[],scheduled=[];
 const document={getElementById(id){if(!ids.has(id))ids.set(id,node());return ids.get(id);},createElement:node};
 function node(tag){
  const events=new Map();
  return {tag,children:[],attrs:{},dataset:{},className:'',textContent:'',value:'',hidden:false,disabled:false,
   append(...xs){this.children.push(...xs);},replaceChildren(...xs){this.children=xs;},
   setAttribute(k,v){this.attrs[k]=v;},addEventListener(name,f){events.set(name,f);},
   fire(name,event){events.get(name)?.(event);},focus(){document.activeElement=this;},select(){this.selected=true;}};
 }
 runInNewContext(code,{document,Intl,fetch(...args){hits.push(args);return fetcher(...args);},
  clearTimeout(){},setTimeout(f,delay){scheduled.push({f,delay});return scheduled.length;},...extras});
 const of=id=>document.getElementById(id);
 const find=(root,condition)=>condition(root)?root:root.children.map(x=>find(x,condition)).find(Boolean);
 const row=target=>find(of('deploy-groups'),n=>n.dataset.deployTarget===target);
 return {of,row,find,hits,scheduled};
}
test('grouped page shows 17 known deploy targets and verified evidence only; OPS cannot become a target',async()=>{
 const model=data(),fake={id:'ops',label:'OPS',group:'services',state:'ready',canDeploy:true};
 model.cycle.groups.find(x=>x.id==='services').targets.push(fake.id);model.cycle.targets.push(fake);
 const app=fixtures(async()=>Response.json(model));
 await flush();
 assert.deepEqual(app.of('deploy-groups').children.map(x=>x.dataset.group),['ngs','services','workers']);
 for(const id of [...layout.ngs,...layout.services,...layout.workers])assert.ok(app.row(id),id);
 assert.equal(app.row('ops'),undefined);
 const findText=(target,text)=>app.find(app.row(target),n=>n.textContent===text);
 assert.ok(findText('worker-image','차단됨'));
 assert.ok(findText('worker-image-2','배포 준비'));
 assert.ok(findText('worker-file','배포 경로 미설정'));
 assert.ok(findText('worker-file','확인된 배포 없음'));
 assert.equal(app.find(app.row('worker-file'),n=>n.tag==='time'),undefined);
 assert.equal(app.find(app.row('worker-document'),n=>n.tag==='code').title,a);
 assert.equal(app.find(app.row('worker-document'),n=>n.tag==='time').dateTime,date);
 assert.match(app.find(app.of('deploy-groups'),n=>n.className.includes('deploy-comparison')).textContent,/로컬 코드 차이/);
 assert.equal(app.of('deploy-all').disabled,false);
});
test('individual and bulk actions use the same wire contract and exact candidate',async()=>{
 const app=fixtures(async(_url,{method})=>method==='POST'?Response.json({}, {status:202}):Response.json(data()));
 await flush();
 const disabled=app.find(app.row('worker-file'),n=>n.tag==='button');
 assert.equal(disabled.disabled,true);disabled.fire('click');assert.equal(app.hits.length,1);
 app.find(app.row('worker-document'),n=>n.tag==='button').fire('click');await flush();
 app.of('deploy-all').fire('click');await flush();
 const actions=app.hits.filter(([,o])=>o.method==='POST');
 assert.equal(actions.length,2);
 for(const [expected,[url,opts]] of [['worker-document',actions[0]],['all',actions[1]]]){
  assert.equal(url,'/api/deployments');assert.equal(opts.headers['X-OPS-Deploy-CSRF'],csrf);
  assert.deepEqual(JSON.parse(opts.body),{action:'deploy',target:expected,sha:expected==='all'?null:a});
 }
});
test('running status polls but never claims unmatched last-known deployment during active NGS rollout',async()=>{
 const app=fixtures(async()=>Response.json(data({all:false,running:true})));
 await flush();
 assert.equal(app.of('deploy-all').disabled,true);
 assert.equal(app.find(app.row('ngs-space'),n=>n.tag==='button').disabled,true);
 assert.match(app.of('deploy-status').textContent,/자동으로 확인/);
 assert.equal(app.scheduled.length,1);
 assert.doesNotMatch(app.find(app.of('deploy-groups'),n=>n.className.includes('deploy-comparison')).textContent,/불일치/);
});
test('authorization boundary and missing configuration never expose executable buttons',async()=>{
 const markup=readFileSync(new URL('./deployments.html',import.meta.url),'utf8');
 assert.match(markup,/href="vinus-ops-owner:\/\/open"/u);
 assert.doesNotMatch(markup,/type="password"|Mac 소유자 확인 코드/u);
 assert.doesNotMatch(code,/\bownerKey\b/u);
 for(const [response,open,message] of [[401,true,/이 Mac에서 OPS를 열면/],[503,false,/구성되지/]]){
  const app=fixtures(async()=>new Response(null,{status:response}));
  await flush();
  assert.equal(app.of('deploy-details').hidden,true);
  assert.equal(app.of('deploy-gate').hidden,!open);
  assert.match(app.of('deploy-status').textContent,message);
  app.of('deploy-all').fire('click');assert.equal(app.hits.length,1);
 }
});

test('Space uses a fixed publication destination and unlinked Space cannot be deployed',async()=>{
 const model=data(),space=model.cycle.targets.find(x=>x.id==='ngs-space');
 space.state='not_configured';space.canDeploy=true;space.destination='untrusted.example';
 const app=fixtures(async()=>Response.json(model));await flush();
 const row=app.row('ngs-space');
 assert.ok(app.find(row,n=>n.textContent==='게시 대상: vinus-npcgen.park-venus0518.chatgpt.site'));
 assert.ok(app.find(row,n=>n.textContent==='자동 게시 미연결'));
 assert.equal(app.find(row,n=>n.textContent.includes('untrusted.example')),undefined);
 assert.equal(app.find(row,n=>n.tag==='button').disabled,true);
 assert.equal(app.of('deploy-all').disabled,false);
 assert.match(app.find(app.of('deploy-groups'),n=>n.className.includes('deploy-comparison')).textContent,/로컬 코드 차이/);
 app.find(row,n=>n.tag==='button').fire('click');
 assert.equal(app.hits.length,1);
 space.state='ready';
 app.of('deploy-refresh').fire('click');await flush();
 assert.equal(app.find(app.row('ngs-space'),n=>n.textContent==='자동 게시 미연결'),undefined);
 assert.ok(app.find(app.row('ngs-space'),n=>n.textContent==='배포 준비'));
 assert.equal(app.find(app.row('ngs-space'),n=>n.tag==='button').disabled,false);
});

test('verified Space thread handoff stays separate without blocking ready bulk deployment',async()=>{
 const model=data(),space=model.cycle.targets.find(x=>x.id==='ngs-space');
 const url='https://chatgpt.com/c/01234567-89ab-cdef-0123-456789abcdef';
 space.state='not_configured';space.canDeploy=false;
 space.publication={provider:'chatgpt-sites',hostname:'vinus-npcgen.park-venus0518.chatgpt.site',handoff:{url,sha:a}};
 const opens=[],copies=[];
 const app=fixtures(async()=>Response.json(model),{window:{open(...args){opens.push(args)}},
  navigator:{clipboard:{async writeText(text){copies.push(text)}}}});
 await flush();
 const button=app.find(app.row('ngs-space'),n=>n.tag==='button');
 assert.equal(button.disabled,false);
 assert.equal(button.textContent,'배포');
 assert.equal(app.of('deploy-all').disabled,false);
 button.fire('click');await flush();
 assert.deepEqual(opens,[[url,'_blank','noopener,noreferrer']]);
 assert.deepEqual(copies,['NGS Space를 pvenus/ngs-platform 커밋 '+a+'로 게시해 주세요. 게시 대상: vinus-npcgen.park-venus0518.chatgpt.site.']);
 assert.match(app.of('deploy-status').textContent,/직접 전송/);
 assert.equal(app.hits.length,1);
 space.publication.handoff.url='https://chatgpt.com/c/01234567-89ab-cdef-0123-456789abcdef?redirect=https://example.com';
 app.of('deploy-refresh').fire('click');await flush();
 assert.equal(app.find(app.row('ngs-space'),n=>n.tag==='button').disabled,true);
});

test('thread identity alone opens native Codex and copies only the fixed request',async()=>{
 const model=data(),space=model.cycle.targets.find(x=>x.id==='ngs-space');
 const url='codex://threads/01234567-89ab-cdef-0123-456789abcdef';
 space.state='not_configured';space.canDeploy=false;
 space.publication={provider:'chatgpt-sites',hostname:'vinus-npcgen.park-venus0518.chatgpt.site',handoff:{url}};
 const opens=[],copies=[];
 const app=fixtures(async()=>Response.json(model),{window:{open(...args){opens.push(args)}},
  navigator:{clipboard:{async writeText(text){copies.push(text)}}}});
 await flush();
 app.find(app.row('ngs-space'),n=>n.tag==='button').fire('click');await flush();
 assert.deepEqual(opens,[[url,'_blank','noopener,noreferrer']]);
 assert.deepEqual(copies,['비나리 스페이스 최신 검증 버전을 배포해줘.']);
 assert.equal(app.hits.length,1);
 for(const handoff of [{url:url+'\n'},{url:url+'/extra'},{url,sha:'abc'}]){
  space.publication.handoff=handoff;app.of('deploy-refresh').fire('click');await flush();
  assert.equal(app.find(app.row('ngs-space'),n=>n.tag==='button').disabled,true);
 }
});

test('verified Dot thread ID without a provider URL copies without pretending to send',async()=>{
 const model=data(),space=model.cycle.targets.find(x=>x.id==='ngs-space');
 space.state='not_configured';space.canDeploy=false;
 space.publication={provider:'chatgpt-sites',hostname:'vinus-npcgen.park-venus0518.chatgpt.site',
  handoff:{threadId:'01234567-89ab-cdef-0123-456789abcdef',title:'비나리 스페이스 배포'},
  live:{commitSha:null,state:'connected'}};
 const copies=[];
 const app=fixtures(async()=>Response.json(model),{window:{open(){throw Error('no verified URL')}},
  navigator:{clipboard:{async writeText(text){copies.push(text)}}}});
 await flush();
 const row=app.row('ngs-space'),button=app.find(row,n=>n.tag==='button');
 assert.equal(button.textContent,'배포');
 assert.ok(app.find(row,n=>n.textContent==='NGS-MCP: 응답 확인 · 현재 커밋 미확인'));
 button.fire('click');await flush();
 assert.deepEqual(copies,['비나리 스페이스 최신 검증 버전을 배포해줘.']);
 assert.match(app.of('deploy-status').textContent,/비나리 스페이스 배포/);
 assert.equal(app.hits.length,1);
});

test('Space queue submits only the verified candidate and presents publication lifecycle without local deployment',async()=>{
 const model=data(),space=model.cycle.targets.find(x=>x.id==='ngs-space');
 space.state='not_configured';space.canDeploy=false;
 space.publication={provider:'chatgpt-sites',hostname:'vinus-npcgen.park-venus0518.chatgpt.site',canRequest:true,candidateSha:b};
 const request={requestId:'space.request.1',sha:b,requestedAt:date,state:'pending'};
 const app=fixtures(async(_url,{method})=>{
  if(method==='POST'){space.publication.request=request;return Response.json({}, {status:202});}
  return Response.json(model);
 });
 await flush();
 const row=()=>app.row('ngs-space'),button=()=>app.find(row(),n=>n.tag==='button');
 assert.equal(button().textContent,'배포');assert.equal(button().disabled,false);
 assert.ok(app.find(row(),n=>n.textContent==='게시 후보: '+b));
 assert.equal(app.of('deploy-all').disabled,false);
 button().fire('click');await flush();
 const [[url,opts]]=app.hits.filter(([,o])=>o.method==='POST');
 assert.equal(url,'/api/deployments');assert.equal(opts.headers['X-OPS-Deploy-CSRF'],csrf);
 assert.deepEqual(JSON.parse(opts.body),{action:'deploy',target:'ngs-space',sha:b});
 for(const [state,label,disabled] of [['pending','게시 요청 대기',true],['claimed','게시 작업 중',true],
  ['uncertain','게시 결과 확인 필요',true],['succeeded','게시 완료',false],['failed','게시 실패',false]]){
  request.state=state;app.of('deploy-refresh').fire('click');await flush();
  assert.ok(app.find(row(),n=>n.dataset.publicationState===state&&n.textContent===label));
  assert.ok(app.find(row(),n=>n.textContent==='요청 ID: '+request.requestId));
  assert.equal(button().disabled,disabled);
 }
 request.state='succeeded';
 for(const [sha,canRequest] of [['bad',true],[b,false]]){
  space.publication.candidateSha=sha;space.publication.canRequest=canRequest;
  app.of('deploy-refresh').fire('click');await flush();
  assert.equal(button().disabled,true);button().fire('click');
 }
 assert.equal(app.hits.filter(([,o])=>o.method==='POST').length,1);
});

test('Space-only differences in GitHub commit do not color an equal Local source as an error',async()=>{
 const model=data();
 model.cycle.sourceComparison='same-local-source';
 const app=fixtures(async()=>Response.json(model));await flush();
 const note=app.find(app.of('deploy-groups'),n=>n.className.includes('deploy-comparison'));
 assert.match(note.textContent,/로컬 코드 일치/);
 assert.doesNotMatch(note.className,/deploy-mismatch/);
});

test('Local NGS failure remains visible and its button can ask the server to retry',async()=>{
 const cases=[
  [{phase:'check_candidate',code:'NATIVE_RELEASE_SHA_DRIFT',rollback:'failed',
    rollbackFailure:{stage:'rollback_check',code:'ROLLBACK_STORAGE_IDENTITY_DRIFT'}},
   ['새 버전 상태 확인 · NATIVE_RELEASE_SHA_DRIFT','이전 버전 복구 미확인 · 복구 상태 확인 · ROLLBACK_STORAGE_IDENTITY_DRIFT']],
  [{phase:'unknown',code:'NGS_LOCAL_CAUSE_NOT_RECORDED',rollback:'restored'},['원인 미기록','이전 버전 복구 확인']],
  [{phase:'/private/path',code:'private/auth token',rollback:'unknown'},['원인 미기록','복구 결과 미기록']],
 ];
 for(const [failure,expected] of cases){
  const model=data(),row=model.cycle.targets.find(x=>x.id==='ngs-local');
  Object.assign(row,{state:'failed',canDeploy:false,failure});
  const app=fixtures(async()=>Response.json(model));await flush();
  const view=app.row('ngs-local');
  for(const text of expected)assert.ok(app.find(view,n=>n.textContent===text),text);
  assert.equal(app.find(view,n=>n.tag==='button').disabled,false);
  assert.doesNotMatch(JSON.stringify(view),/private\/path|private\/auth/);
 }
});

test('one failed Local action pins the target only; double-click and 409 recovery are handled',async()=>{
 const model=data({all:false}),local=model.cycle.targets.find(r=>r.id==='ngs-local');
 const space=model.cycle.targets.find(r=>r.id==='ngs-space');
 Object.assign(local,{state:'failed',canDeploy:false,retry:{sha:a,previousAttemptId:'initial'}});
 Object.assign(space,{state:'failed',canDeploy:false,retry:{sha:a,previousAttemptId:'initial'}});
 let finish;
 const app=fixtures(async(_url,opts)=>opts.method==='POST'?
  new Promise(resolve=>{finish=()=>resolve(Response.json({error:'OPS_NGS_RETRY_STALE_OR_UNVERIFIED'},{status:409}));}):
  Response.json(model));
 await flush();
 const button=app.find(app.row('ngs-local'),n=>n.tag==='button');
 assert.equal(button.textContent,'다시 배포');
 assert.equal(button.disabled,false);
 assert.equal(app.find(app.row('ngs-space'),n=>n.tag==='button').disabled,false);
 button.fire('click');button.fire('click');app.of('deploy-all').fire('click');
 const issued=app.hits.filter(([,opts])=>opts.method==='POST');
 assert.equal(issued.length,1);
 assert.deepEqual(JSON.parse(issued[0][1].body),{action:'deploy',target:'ngs-local',sha:a});
 assert.equal(issued[0][1].headers['X-OPS-Deploy-CSRF'],csrf);
 finish();await flush();
 assert.match(app.of('deploy-status').textContent,/접수하지 못했습니다/);
 assert.equal(app.hits.at(-1)[1].method,undefined);
 assert.equal(app.find(app.row('ngs-local'),n=>n.tag==='button').disabled,false);
});

test('bulk stays disabled when there are no ordinary ready targets',async()=>{
 const model=data({all:false});
 for(const item of model.cycle.targets)item.canDeploy=false;
 const app=fixtures(async()=>Response.json(model));
 await flush();
 assert.equal(app.of('deploy-all').disabled,true);
 app.of('deploy-all').fire('click');await flush();
 assert.equal(app.hits.filter(([,o])=>o.method==='POST').length,0);
});

test('re-proven failed image keeps its failure badge and submits exact single-row retry',async()=>{
 const model=data({all:false}),image=model.cycle.targets.find(row=>row.id==='worker-image');
 Object.assign(image,{state:'failed',canDeploy:true,manualOnly:true,
   failure:{phase:'health',code:'TARGET_HEALTH_TIMEOUT',rollback:'failed'},
   workerRetry:{sha:a,offerSha256:'c'.repeat(64)}});
 const app=fixtures(async(_url,opts)=>opts.method==='POST'?
  Response.json({error:'OPS_WORKER_RETRY_STALE_OR_UNVERIFIED'},{status:409}):Response.json(model));
 await flush();
 const row=app.row('worker-image'),button=app.find(row,n=>n.tag==='button');
 assert.equal(row.dataset.deployState,'failed');
 assert.ok(app.find(row,n=>n.textContent.includes('TARGET_HEALTH_TIMEOUT')));
 assert.equal(button.disabled,false);
 assert.equal(app.of('deploy-all').disabled,true);
 button.fire('click');button.fire('click');app.of('deploy-all').fire('click');await flush();
 const requests=app.hits.filter(([,o])=>o.method==='POST');
 assert.equal(requests.length,1);
 assert.deepEqual(JSON.parse(requests[0][1].body),{action:'deploy',target:'worker-image',sha:a});
});

test('Viewer shows live and verified commits and enables one exact Mac update, separate from bulk',async()=>{
 const model=data({all:false});
 model.cycle.groups.find(x=>x.id==='ngs').targets.push('ngs-viewer');
 const item={id:'ngs-viewer',group:'ngs',state:'ready',candidateSha:b,currentSha:a,canDeploy:true,manualOnly:true};
 model.cycle.targets.push(item);
 const app=fixtures(async(_url,{method})=>method==='POST'?Response.json({}, {status:202}):Response.json(model));
 await flush();
 const row=app.row('ngs-viewer');
 assert.ok(app.find(row,n=>n.textContent==='설치 버전: '+a.slice(0,12)));
 assert.ok(app.find(row,n=>n.textContent==='검증된 버전: '+b.slice(0,12)));
 assert.equal(app.of('deploy-all').disabled,true);
 const button=app.find(row,n=>n.tag==='button');
 assert.equal(button.textContent,'배포');
 button.fire('click');await flush();
 assert.equal(app.hits.filter(([,o])=>o.method==='POST').length,1);
 assert.deepEqual(JSON.parse(app.hits.find(([,o])=>o.method==='POST')[1].body),
  {action:'deploy',target:'ngs-viewer',sha:b});
});

test('failed Viewer update explains the recovery requirement without displaying raw logs',async()=>{
 const model=data({all:false});
 model.cycle.groups[0].targets.push('ngs-viewer');
 model.cycle.targets.push({id:'ngs-viewer',group:'ngs',state:'failed',candidateSha:b,currentSha:a,canDeploy:true,
  viewerError:'VIEWER_RESTORE_REQUIRED',failure:{code:'private raw output'}});
 const app=fixtures(async()=>Response.json(model));await flush();
 const row=app.row('ngs-viewer');
 assert.ok(app.find(row,n=>n.textContent==='이전 실행본의 재시작을 확인해야 합니다.'));
 assert.equal(app.find(row,n=>n.textContent==='private raw output'),undefined);
});

test('failed backend or worker gets an exact manual retry without enabling bulk deployment',async()=>{
 for(const target of ['backend-stack','worker-animation','worker-file']){
  const model=data({all:false}),item=model.cycle.targets.find(row=>row.id===target),pin='d'.repeat(64);
  Object.assign(item,{state:'failed',candidateSha:a,canDeploy:true,manualOnly:true,
   failure:{phase:'preflight',code:'TARGET_SELECTOR_CHANGED',rollback:'not_attempted'},
   targetRetry:{sha:a,failureSha256:pin}});
  const app=fixtures(async(_url,opts)=>opts.method==='POST'?Response.json({}, {status:202}):Response.json(model));
  await flush();
  const row=app.row(target),button=app.find(row,n=>n.tag==='button');
  assert.equal(row.dataset.deployState,'failed');assert.equal(button.disabled,false);
  assert.equal(button.textContent,'다시 배포');assert.equal(app.of('deploy-all').disabled,true);
  button.fire('click');button.fire('click');await flush();
  const sent=app.hits.filter(([,o])=>o.method==='POST');
  assert.equal(sent.length,1);
  assert.deepEqual(JSON.parse(sent[0][1].body),{action:'deploy',target,sha:a});
 }
});

test('the open page reconciles a past failed backend after a transient read failure, with no deploy click',async()=>{
 const model=data({all:false}),item=model.cycle.targets.find(row=>row.id==='backend-stack');
 Object.assign(item,{state:'failed',canDeploy:false});
 let reads=0;
 const app=fixtures(async()=>++reads===2?new Response(null,{status:502}):Response.json(model));
 await flush();
 assert.equal(app.row('backend-stack').dataset.deployState,'failed');
 assert.equal(app.scheduled.at(-1).delay,30000);
 app.scheduled.at(-1).f();await flush();
 assert.equal(app.scheduled.at(-1).delay,5000);
 Object.assign(item,{state:'current',observed:{sha:a,deployedAt:date}});
 app.scheduled.at(-1).f();await flush();
 assert.equal(app.row('backend-stack').dataset.deployState,'current');
 assert.ok(app.find(app.row('backend-stack'),n=>n.textContent==='최신 상태'));
 assert.equal(app.hits.filter(([,opts])=>opts.method==='POST').length,0);
});


test('lost POST response automatically reloads without issuing a second mutation',async()=>{
 const model=data();
 let requests=0;
 const app=fixtures(async(_url,{method})=>{
  if(method==='POST'){requests++;throw Error('connection lost after send');}
  return Response.json(model);
 });
 await flush();
 const button=()=>app.find(app.row('worker-document'),n=>n.tag==='button');
 button().fire('click');await flush();
 assert.equal(button().disabled,false);
 assert.match(app.of('deploy-status').textContent,/배포 응답을 확인하지 못했습니다/);
 assert.equal(requests,1);
 assert.equal(app.hits.length,3);
});

test('launcher fragment is erased before the single-use exchange, then cookie-backed status loads',async()=>{
 const ticket='b'.repeat(64),operations=[];
 const page={hash:'#owner-bootstrap='+ticket,pathname:'/deployments',search:''};
 const ui=fixtures(async(path,opts)=>{
  operations.push(path);
  assert.equal(page.hash,'');
  if(opts.method==='POST'){
   assert.equal(path,'/api/deployments/session');
   assert.deepEqual(JSON.parse(opts.body),{browserBootstrap:ticket});
   return Response.json({ok:true});
  }
  return Response.json(data());
 },{location:page,history:{replaceState(_state,_title,path){
  operations.push(path);page.hash='';
 }}});
 await flush();
 assert.deepEqual(operations,['/deployments','/api/deployments/session','/api/deployments']);
 assert.equal(ui.of('deploy-details').hidden,false);
});
