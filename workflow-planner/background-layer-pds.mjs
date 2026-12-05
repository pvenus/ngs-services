const path='/v1/background-layers/ownership/workflow';
export function backgroundLayerPlannerPorts(transport=fetch){
 async function call(op,body,{allowMissing=false,timeout=15000}={}){
  const r=await transport('http://127.0.0.1:8030'+path+'/'+op,{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify(body),redirect:'error',cache:'no-store',signal:AbortSignal.timeout(timeout)});
  if(allowMissing&&r.status===404){await r.body?.cancel();return null;}
  if(r.status!==200||!/^application\/json(?:;|$)/iu.test(r.headers.get('content-type')??'')){
   await r.body?.cancel();throw Error('BACKGROUND_LAYER_PDS_UNAVAILABLE');
  }
  let size=0;const chunks=[];
  for await(const part of r.body){size+=part.length;if(size>65536)throw Error('BACKGROUND_LAYER_PDS_BODY');chunks.push(part);}
  return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(Buffer.concat(chunks,size)));
 }
 return {
  pinParent:body=>call('pin',body),
  readPublication:body=>call('result',body,{allowMissing:true,timeout:60000}),
  publishSet:body=>call('set',body,{timeout:120000}),
 };
}
