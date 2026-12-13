import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,realpathSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createRequestService,host} from './request-service.mjs';

test('actual Request MCP registers, deduplicates and lists direct NPC originals; retired repair remains rejected',async t=>{
 const directory=mkdtempSync(join(realpathSync(tmpdir()),'npc-design-mcp-'));
 const server=createRequestService({directory});
 await new Promise(resolve=>server.listen(0,host,resolve));
 t.after(async()=>{await new Promise(resolve=>server.close(resolve));rmSync(directory,{recursive:true,force:true});});
 const call=async(name,args)=>{
  const res=await fetch('http://127.0.0.1:'+server.address().port+'/mcp',{method:'POST',headers:{
   'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-06-18'},
   body:JSON.stringify({id:1,jsonrpc:'2.0',method:'tools/call',params:{name,arguments:args}})});
  assert.equal(res.status,200);
  const rpc=await res.json();assert.ok(rpc.result,JSON.stringify(rpc));
  return rpc.result;
 };
 const command={sourceId:'local',requestType:'npc.design.generate',idempotencyKey:'npc-cast-01',
  payload:{schemaVersion:'ngs.npc-design-generate',projectId:'binari',kind:'original',intent:'이름: 원형 01\n한 사람만'}};
 const first=await call('request_submit',command);
 assert.equal(first.isError,false,JSON.stringify(first.structuredContent));
 assert.equal(first.structuredContent.status,'registered');
 assert.deepEqual((await call('request_submit',command)).structuredContent,first.structuredContent);
 const list=(await call('request_workflow_list',{limit:8})).structuredContent;
 assert.equal(list.requests.length,1);
 assert.equal(list.requests[0].officialRequestId,first.structuredContent.officialRequestId);
 assert.deepEqual(list.requests[0].payload,command.payload);
 const retired=await call('request_submit',{...command,idempotencyKey:'retired-direction-01',requestType:'npc.portrait.regenerate-direction'});
 assert.equal(retired.isError,true);
 assert.deepEqual(retired.structuredContent,{error:'NGS_NPC_PORTRAIT_DIRECTION_REPAIR_RETIRED',status:410});
});
