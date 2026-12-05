const base='http://127.0.0.1:8030/v1/assembly-props/ownership/workflow';
export async function assemblyPropReadiness(payload){
 try {
  const result=await fetch(base+(payload?'/validate':'/readiness'),{redirect:'error',cache:'no-store',
   signal:AbortSignal.timeout(payload?12000:5000),...(payload?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({payload})}:{})});
  if(!result.ok)return false;
  const value=await result.json();
  return payload?value.ok===true:value.capability==='workflow.prop-assembly-write.v1'&&value.createEnabled===true;
 }catch{return false;}
}
