import {propDeleteRoot,npcDeleteRoot,backgroundDeleteRoot,cinematicDeleteRoot,mapDeleteRoot,backgroundLayerDeleteRoot,assemblyPropDeleteRoot,assemblyDeleteRoot,actorDeleteRoot,propDocumentDeleteRoot,storyDeleteRoot,characterPlanDeleteRoot,motionPresetDeleteRoot,uiDeleteRoot,titleDeleteRoot,effectDeleteRoot,ttsDeleteRoot,npcAnimationItemDeleteRoot,npcPortraitGroupDeleteRoot,npcDesignVariantDeleteRoot} from './file-delete-envelope.mjs';
const endpoints=new Map([
 [propDeleteRoot,''],[npcDeleteRoot,'/npc-standalone'],[npcPortraitGroupDeleteRoot,'/npc-portrait-group'],[npcDesignVariantDeleteRoot,'/npc-design-variant'],[npcAnimationItemDeleteRoot,'/npc-animation-item'],[backgroundDeleteRoot,'/background'],
 [cinematicDeleteRoot,'/cinematic'],[mapDeleteRoot,'/map'],[backgroundLayerDeleteRoot,'/background-layer'],[assemblyPropDeleteRoot,'/assembly-prop'],[assemblyDeleteRoot,'/assembly'],[actorDeleteRoot,'/actor'],[storyDeleteRoot,'/story'],[propDocumentDeleteRoot,''],[characterPlanDeleteRoot,'/character-plan'],
 [motionPresetDeleteRoot,'/motion-preset'],[uiDeleteRoot,'/ui'],[titleDeleteRoot,'/title'],[effectDeleteRoot,'/effect'],[ttsDeleteRoot,'/tts'],
]);
export async function fileDeleteReady(root=propDeleteRoot,fetcher=fetch){
 try{
  const suffix=endpoints.get(root);
  if(suffix===undefined)return false;
  const result=await fetcher('http://127.0.0.1:8030/v1/storage/delete-target'+suffix,
   {redirect:'error',cache:'no-store',signal:AbortSignal.timeout(3000)});
  if(result.status!==200||!/^application\/json(?:;|$)/iu.test(result.headers.get('content-type')??'')){
   await result.body?.cancel();return false;
  }
  const parts=[];let size=0;
  for await(const part of result.body){size+=part.length;if(size>2048)return false;parts.push(part);}
  const data=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(Buffer.concat(parts,size)));
  return data?.enabled===true&&data.schemaVersion==='workflow.single-target-delete.v1'&&
   Array.isArray(data.roots)&&data.roots.includes(root);
 }catch{return false;}
}
