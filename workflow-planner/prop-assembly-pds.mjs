export async function publishAssemblyProp(packet){
 const result=await fetch('http://127.0.0.1:8030/v1/assembly-props/ownership/workflow/set',{method:'POST',redirect:'error',cache:'no-store',
  signal:AbortSignal.timeout(120000),headers:{'Content-Type':'application/json'},body:JSON.stringify(packet)});
 if(!result.ok)throw Error('ASSEMBLY_PROP_PDS_UNAVAILABLE');
 return result.json();
}
