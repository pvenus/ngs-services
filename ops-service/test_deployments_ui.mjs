import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

const code=readFileSync(new URL('./deployments.js',import.meta.url),'utf8');
const csrf='f'.repeat(64),a='a'.repeat(40),b='b'.repeat(40);
const date='2026-11-21T18:01:02Z',newDate='2026-11-21T18:08:15Z';
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const layout={ngs:['ngs-local'],services:['request-service','rs-mcp','workflow-planner','filex-writer','backend-stack'],
 workers:['worker-document','worker-document-2','worker-file','worker-image','worker-image-2','worker-image-3','worker-image-4','worker-animation','worker-postprocess','worker-audio']};
function data({all=true,running=false,compare=null}={}){
 const groups=Object.entries(layout).map(([id,targets])=>({id,label:id,targets:[...targets],canDeploy:true}));
 return {csrf,observed:{local:{sha:a,deployedAt:date},space:{sha:b,deployedAt:newDate}},cycle:{groups,
  comparison:compare,sourceComparison:running?'unknown':'different-local-source',canDeployAll:all,targets:groups.flatMap(({id,targets})=>targets.map(target=>({
   id:target,label:target,group:id,state:target==='ngs-local'&&running?'running':target==='worker-image'?'blocked':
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
 assert.equal(app.find(app.of('deploy-groups'),n=>n.className.includes('deploy-comparison')),undefined);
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
 assert.equal(app.find(app.row('ngs-local'),n=>n.tag==='button').disabled,true);
 assert.match(app.of('deploy-status').textContent,/자동으로 확인/);
 assert.equal(app.scheduled.length,1);
 assert.equal(app.find(app.of('deploy-groups'),n=>n.className.includes('deploy-comparison')),undefined);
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
 Object.assign(local,{state:'failed',canDeploy:false,retry:{sha:a,previousAttemptId:'initial'}});
 let finish;
 const app=fixtures(async(_url,opts)=>opts.method==='POST'?
  new Promise(resolve=>{finish=()=>resolve(Response.json({error:'OPS_NGS_RETRY_STALE_OR_UNVERIFIED'},{status:409}));}):
  Response.json(model));
 await flush();
 const button=app.find(app.row('ngs-local'),n=>n.tag==='button');
 assert.equal(button.textContent,'다시 배포');
 assert.equal(button.disabled,false);
 assert.equal(app.row('ngs-space'),undefined);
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

test('retired Space and Viewer remain invisible even when stale server provides candidates',async()=>{
 const model=data();
 const group=model.cycle.groups.find(g=>g.id==='ngs');
 for(const id of ['ngs-space','ngs-viewer']){
  group.targets.push(id);model.cycle.targets.push({id,group:'ngs',state:'ready',candidateSha:a,canDeploy:true});
 }
 const app=fixtures(async()=>Response.json(model));await flush();
 assert.ok(app.row('ngs-local'));
 assert.equal(app.row('ngs-space'),undefined);assert.equal(app.row('ngs-viewer'),undefined);
 assert.equal(app.hits.filter(([,o])=>o.method==='POST').length,0);
});
