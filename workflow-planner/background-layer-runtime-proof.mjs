/** Same-owner, expiring readiness proof for exactly the installed local runtime. */
import {lstatSync,realpathSync,readFileSync,renameSync,unlinkSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {randomUUID} from 'node:crypto';
export const layerRuntimeSchema='ngs.background-layer-runtime.v1';
export function startBackgroundLayerRuntimeProof(root,role,{clock=Date.now,intervalMs=30000,name='background-layer',schemaVersion=layerRuntimeSchema}={}){
 if(!['planner','image'].includes(role))throw Error('BACKGROUND_LAYER_RUNTIME_ROLE_INVALID');
 const file=join(root,name+'-runtime.json');let running=false,last;
 function clear(){
  if(last)try{if(readFileSync(file,'utf8')===last)unlinkSync(file);}catch{}
  last=undefined;
 }
 function pulse(){
  if(!running)return;
  const temp=file+'.'+randomUUID();
  try{
   const s=lstatSync(root);
   if(realpathSync(root)!==root||!s.isDirectory()||s.uid!==process.getuid()||(s.mode&0o777)!==0o700)
    throw Error('BACKGROUND_LAYER_RUNTIME_ROOT_INVALID');
   const text=JSON.stringify({schemaVersion,role,pid:process.pid,checkedAt:clock()});
   writeFileSync(temp,text,{flag:'wx',mode:0o600});
   renameSync(temp,file);last=text;
  }catch{try{unlinkSync(temp);}catch{}clear();}
 }
 const timer=setInterval(pulse,intervalMs);timer.unref();
 return {setReady(v){if(running===(v===true))return;running=v===true;(running?pulse:clear)();},
  close(){running=false;clearInterval(timer);clear();}};
}
