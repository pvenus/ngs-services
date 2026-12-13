export const productionSchema='ngs.npc-portrait-add.v2';
export const productionType='npc.portrait.production-stage';
export const productionDirections=['center','n','ne','e','se','s','sw','w','nw'];
export const productionStages=['original','quarter','pixel-source','pixel'];
export const productionKey=(stage,direction)=>'portrait_prod_'+stage.replace('-','_')+'_'+direction;
const exact=(v,k)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===k.length&&k.every(x=>Object.hasOwn(v,x));
export const productionInput=v=>exact(v,['npcId','key','stage','direction'])&&typeof v.npcId==='string'&&/^(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}$/u.test(v.npcId)&&
 typeof v.key==='string'&&/^[a-z0-9][a-z0-9_-]{0,47}$/u.test(v.key)&&! /^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])$/u.test(v.key)&&
 productionStages.includes(v.stage)&&productionDirections.includes(v.direction)&&!(v.stage==='original'&&v.direction==='center');
export function productionGraph(payload){
 return productionDirections.flatMap(direction=>productionStages.flatMap((stage,i)=>{
  const input={npcId:payload.npcId,key:payload.key,stage,direction};
  if(!productionInput(input))return [];
  const depends=i<=1&&(i===0||direction==='center')?'npc_portrait_add':productionKey(productionStages[i-1],direction);
  return [{key:productionKey(stage,direction),input,depends,workerType:(stage==='quarter'||stage==='pixel')?'postprocess':'image'}];
 }));
}
export const productionRef=({npcId,key,sourceId,direction,stage,raw},oid)=>'binari/npcs/'+npcId+'/assets/portraits/'+(raw?'raw-expansions/'+oid+'/'+sourceId+'/'+direction+'.png':(sourceId?'expansions/'+sourceId:'production/'+key)+'/'+direction+'/'+stage+'.png');
