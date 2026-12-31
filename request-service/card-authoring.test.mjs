import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,realpathSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createRequestService} from './request-service.mjs';
import {canonical,sha} from './one-stop-envelope.mjs';
import {cardOperations,cardAuthoringSchema,validateCardAuthoring} from './card-authoring-envelope.mjs';

const uuid='15e774d7-7daa-4349-98a5-ff92c220ac6b',digest='b'.repeat(64);
const pin=kind=>({id:kind+'.'+uuid,revision:1,sha256:digest});
const base={schemaVersion:cardAuthoringSchema,projectId:'card-company',title:'Recovered stars',brief:'Original artwork',conceptId:pin('concept').id,conceptPin:pin('concept')};
const payload=kind=>({...base,kind,...(kind==='deck'?{references:[pin('card')]}:kind==='detail'?{references:[pin('variant')],parent:pin('deck'),target:pin('detail')}:{count:kind==='card'?1:2,...(kind==='variant'?{source:pin('card')}: {})})});
const conceptBase={schemaVersion:'ngs.concept-category-workflow.v1',projectId:'card-company',title:'Visual style'};
const conceptAdd={...conceptBase,operation:'add',groupId:'visual',categoryId:'category.add.'+'1'.repeat(32),outline:'Art style',requirements:'',requiredSections:['Palette']};
const conceptUpdate={...conceptBase,operation:'update',groupId:null,categoryId:pin('concept').id,outline:'',requirements:'Fix palette',expectedRevision:2,expectedSha256:digest};
const packet=(key,type,payload)=>({sourceId:'local',idempotencyKey:key,requestType:type,payload});
const official=(project,key)=>'request.official.'+sha(canonical(['request.official.v1','local',project,key]));

test('RS official card and Binari intake, planner feed, lifecycle, project filtering and cursor isolation',async t=>{
 const parent=mkdtempSync(join(realpathSync(tmpdir()),'card-official-fixture-'));
 const service=createRequestService({directory:join(parent,'requests')});
 await new Promise(ok=>service.listen(0,'127.0.0.1',ok));
 t.after(async()=>{await new Promise(ok=>service.close(ok));rmSync(parent,{recursive:true,force:true});});
 const url='http://127.0.0.1:'+service.address().port+'/mcp';
 let seq=0;
 const rpc=async(method,params)=>await (await fetch(url,{method:'POST',headers:{'Content-Type':'application/json',Accept:'application/json, text/event-stream','MCP-Protocol-Version':'2025-06-18'},body:JSON.stringify({jsonrpc:'2.0',id:++seq,method,params})})).json();
 const call=async(name,args)=>(await rpc('tools/call',{name,arguments:args})).result;
 const submit=(key,type,body)=>call('request_submit',packet(key,type,body));
 const tools=(await rpc('tools/list',{})).result.tools;
 const advertised=tools.find(x=>x.name==='request_submit').inputSchema;
 for(const [kind,type] of Object.entries(cardOperations)){
  assert.ok(advertised.properties.requestType.enum.includes(type));
  const accepted=await submit(kind,type,payload(kind));
  assert.equal(accepted.isError,false,JSON.stringify(accepted));
  assert.deepEqual(accepted.structuredContent,{officialRequestId:official('card-company',kind),status:'registered'});
 }
 const c=await submit('concept-add','concept.category.workflow',conceptAdd);
 assert.equal(c.isError,false,JSON.stringify(c));
 assert.equal(c.structuredContent.officialRequestId,official('card-company','concept-add'));
 const u=await submit('concept-update','concept.category.workflow',conceptUpdate);
 assert.equal(u.isError,false,JSON.stringify(u));
 const binari={...conceptAdd,projectId:'binari'};
 assert.equal((await submit('concept-add','concept.category.workflow',binari)).isError,false);
 const feed=(await call('request_workflow_list',{})).structuredContent.requests;
 assert.equal(feed.length,9);
 const row=feed.find(r=>r.officialRequestId===official('card-company','detail'));
 assert.equal(row.payloadSha256,sha(canonical(payload('detail'))));
 assert.deepEqual(row.payload,payload('detail'));
 const list=(args)=>call('request_list',args);
 const all=(await list({})).structuredContent.requests;
 assert.equal(all.length,9);
 assert.equal(all.find(r=>r.officialRequestId===row.officialRequestId).targetName,base.title);
 assert.equal(all.find(r=>r.officialRequestId===row.officialRequestId).targetNpcId,pin('detail').id);
 assert.equal((await list({projectId:'binari'})).structuredContent.requests.length,1);
 const page=(await list({projectId:'card-company',limit:2})).structuredContent;
 assert.equal(page.requests.length,2);
 assert.ok(page.nextCursor);
 const next=(await list({projectId:'card-company',cursor:page.nextCursor,limit:10})).structuredContent;
 assert.equal(next.requests.length,6);
 assert.equal((await list({projectId:'binari',cursor:page.nextCursor})).isError,true);
 assert.equal((await list({cursor:page.nextCursor})).isError,true);
 assert.equal((await list({projectId:'invented'})).isError,true);
 assert.equal((await call('request_workflow_list',{projectId:'card-company'})).isError,true);
 const plan=await call('request_update_status',{officialRequestId:row.officialRequestId,status:'planned'});
 assert.equal(plan.isError,false,JSON.stringify(plan));
 assert.equal((await call('request_update_status',{officialRequestId:row.officialRequestId,status:'completed'})).isError,false);
 assert.equal((await submit('detail',cardOperations.detail,payload('detail'))).structuredContent.officialRequestId,row.officialRequestId);
 assert.equal((await submit('detail',cardOperations.detail,{...payload('detail'),title:'changed'})).isError,true);
 const cid=official('card-company','card');
 assert.equal((await call('request_cancel',{officialRequestId:cid})).structuredContent.status,'cancelled');
 assert.equal((await call('request_update_status',{officialRequestId:cid,status:'planned'})).isError,true);
 assert.equal((await call('request_update_status',{officialRequestId:official('card-company','variant'),status:'planned'})).isError,false);
 assert.equal((await call('request_update_status',{officialRequestId:official('card-company','variant'),status:'failed'})).isError,false);
 assert.equal((await list({projectId:'card-company',status:'failed'})).structuredContent.requests.length,1);
 for(const bad of [
  {...payload('card'),projectId:'binari'},
  {...payload('card'),conceptPin:undefined},
  {...payload('card'),conceptPin:pin('deck')},
  {...payload('card'),count:2},
  {...payload('card'),source:pin('card')},
  {...payload('card'),schemaVersion:'ngs.card-authoring.v0'}
 ]) assert.equal((await submit('bad-card',cardOperations.card,bad)).isError,true,JSON.stringify(bad));
 assert.equal((await submit('bad-update','concept.category.workflow',{...conceptUpdate,expectedRevision:0})).isError,true);
 assert.equal((await submit('bad-remove','concept.category.workflow',{...conceptUpdate,operation:'remove'})).isError,true);
 assert.equal((await submit('cross-project','npc.workflow',{...payload('card'),projectId:'card-company'})).isError,true);
 assert.equal((await submit('duplicate-update','concept.category.workflow',{...conceptUpdate})).isError,true);
});
test('card canonical payload requires exact typed ownership and pins',()=>{
 assert.equal(validateCardAuthoring(payload('detail'),'card-company',cardOperations.detail),canonical(payload('detail')));
 assert.throws(()=>validateCardAuthoring({...payload('detail'),parent:pin('card')},'card-company',cardOperations.detail),/CARD_AUTHORING_PAYLOAD_INVALID/);
 assert.throws(()=>validateCardAuthoring({...payload('deck'),references:[pin('card'),pin('card')]},'card-company',cardOperations.deck),/CARD_AUTHORING_PAYLOAD_INVALID/);
 assert.throws(()=>validateCardAuthoring({...payload('variant'),conceptPin:{...pin('concept'),id:'concept.'+'2'.repeat(36)}},'card-company',cardOperations.variant),/CARD_AUTHORING_PAYLOAD_INVALID/);
});
