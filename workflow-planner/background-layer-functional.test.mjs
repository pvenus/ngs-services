import test from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {advanceBackgroundLayerChain,buildLayerImagePlan,layerRenderInstructions,outputSchema} from './background-layer-chain.mjs';
import {assertBackgroundLayerChild,readVerifiedBackgroundLayer} from './background-layer-verified-ports.mjs';

const dataService=fileURLToPath(new URL('../data-service/',import.meta.url));
const python=process.env.NGS_TEST_PYTHON||'python3';
function py(code, input) {
 const p=spawnSync(python,['-B','-c',code],{cwd:dataService,input,maxBuffer:1024*1024});
 if (p.status!==0) throw Error(p.stderr?.toString()||String(p.error||p.status));
 return p.stdout;
}
const fixture=(kind,index)=>py(`
import struct,sys,zlib
def c(k,v): return struct.pack('!I',len(v))+k+v+struct.pack('!I',zlib.crc32(k+v))
color = ${kind===6?6:2}
i = ${index}
rgb=bytes([9+i,20+i,30+i])
row=(b'\\0'+rgb+b'\\xff'+(rgb+b'\\0')*2559 if color==6 else b'\\0'+rgb*2560)
sys.stdout.buffer.write(b'\\x89PNG\\r\\n\\x1a\\n'+c(b'IHDR',struct.pack('!IIBBBBB',2560,1440,8,color,0,0,0))+c(b'IDAT',zlib.compress(row*1440))+c(b'IEND',b''))
`);
const inspectPng=bytes=>JSON.parse(py(`
from project_data_service.background_layer_png import inspect_background_layer_png
import sys,json
print(json.dumps(inspect_background_layer_png(sys.stdin.buffer.read())))
`,bytes));

test('pilot request: original and three separate workflows, no successor before byte-verified publication',async()=>{
 const {payload:request}=JSON.parse(await readFile(new URL('../docs/background-layer-pilot.example.json',import.meta.url)));
 const parentId='request.official.'+'b'.repeat(64),masterSha256='9'.repeat(64);
 const plan=buildLayerImagePlan(request,parentId,masterSha256),records=[],calls=[],blobs=new Map(),manifests=new Map();
 const ports={request,parentId,masterSha256,readVerifiedLedger:async()=>records,
  submitImageRun:async envelope=>{
   const item=assertBackgroundLayerChild({request,parentId,masterSha256,records,envelope});
   calls.push(envelope);
   records.push({key:item.idempotencyKey,status:'stored'});
   return {idempotencyKey:item.idempotencyKey,officialRequestId:'request.official.'+createHash('sha256').update(item.idempotencyKey).digest('hex')};
  }};
 let originalSha256=null;
 for(const [index,item] of plan.entries()){
  const result=await advanceBackgroundLayerChain(ports);
  assert.equal(result.kind,'submitted');
  assert.equal(result.index,index);
  assert.equal((await advanceBackgroundLayerChain(ports)).kind,'await-publication');
  assert.equal(calls.length,index+1);
  assert.equal(calls[index].payload.originalSha256,originalSha256);
  assert.match(layerRenderInstructions({...item,originalSha256}),index? /exact original image/ : /visual source of truth/);
  const bytes=fixture(item.expectedAlpha==='opaque'?2:6,index);
  const sha256=createHash('sha256').update(bytes).digest('hex');
  const receipt={schemaVersion:outputSchema,status:'published',childKey:item.idempotencyKey,parentId,
    bundleId:item.bundleId,index,path:item.outputPath,sha256,originalSha256,masterSha256,width:2560,height:1440,alpha:item.expectedAlpha};
  blobs.set(sha256,bytes);manifests.set(item.outputPath,receipt);
  const proof=await readVerifiedBackgroundLayer({item,expectedOriginalSha256:originalSha256,
   readPublishedManifest:async path=>manifests.get(path)??null,readPublishedPng:async hash=>blobs.get(hash),inspectPng});
  records[index]={key:item.idempotencyKey,status:'published',receipt:proof};
  if(index===0) originalSha256=sha256;
 }
 const done=await advanceBackgroundLayerChain(ports);
 assert.equal(done.kind,'complete');
 assert.equal(done.count,4);
 assert.equal(new Set(calls.map(c=>c.idempotencyKey)).size,4);
 assert.ok(calls.slice(1).every(x=>x.payload.originalSha256===originalSha256));
});
