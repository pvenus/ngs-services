export const eightType='npc.portrait.eight-way';
export const eightExpansionSchema='ngs.npc-portrait-eight-way.v2';
export const sixExpansionSchema='ngs.npc-portrait-six-way.v1';
export const sixRawSchema='ngs.npc-portrait-six-way';
export const eightSchema='ngs.npc-portrait-eight-way.v1';
export const eightDirections=Object.freeze(['n','ne','e','se','s','sw','w','nw']);
export const eightNpcPattern='^(?:npc|character)\\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}$';
export const eightIdPattern='^(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})$';
const owned=(v,fields)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===fields.length&&fields.every(k=>Object.hasOwn(v,k));
export const eightSource=v=>owned(v,['id','sha256'])&&typeof v.id==='string'&&new RegExp(eightIdPattern).test(v.id)&&
 typeof v.sha256==='string'&&/^[a-f0-9]{64}$/u.test(v.sha256);
export const eightInput=v=>owned(v,['npcId','source','direction'])&&typeof v.npcId==='string'&&new RegExp(eightNpcPattern).test(v.npcId)&&eightSource(v.source)&&eightDirections.includes(v.direction);
export const eightCanonical=v=>v===null||typeof v!=='object'?JSON.stringify(v):Array.isArray(v)?'['+v.map(eightCanonical).join(',')+']':'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+eightCanonical(v[k])).join(',')+'}';
export function validateEight(v,project='binari'){
 if(!owned(v,['schemaVersion','projectId','npcId','portraits'])||![eightSchema,eightExpansionSchema,sixExpansionSchema,sixRawSchema].includes(v.schemaVersion)||project!=='binari'||v.projectId!==project||
   typeof v.npcId!=='string'||!new RegExp(eightNpcPattern).test(v.npcId)||
   !Array.isArray(v.portraits)||v.portraits.length<1||v.portraits.length>32||!v.portraits.every(eightSource)||
   new Set(v.portraits.map(x=>x.id)).size!==v.portraits.length)throw Error('NGS_NPC_EIGHT_WAY_INVALID');
 return eightCanonical(v);
}
export const eightKey=(i,d)=>'portrait8_'+i+'_'+d;
export const eightInputs=v=>v.portraits.flatMap((source,i)=>eightDirections.map(direction=>({key:eightKey(i,direction),input:{npcId:v.npcId,source,direction}})));
export const eightRef=({npcId,source,direction})=>'binari/npcs/'+npcId+'/assets/portraits/eight-way/'+source.id+'/'+direction+'.png';
const productionDirections=["center",...eightDirections];
const productionStages=["original","quarter","pixel-source","pixel"];
const spriteStages=["sprite-quarter","sprite-pixel"];
const productionKey=(s,d)=>"portrait_prod_"+s.replace("-","_")+"_"+d;
export function expansionGraph(payload){
 if(payload.schemaVersion===sixRawSchema)return Array.isArray(payload.portraits)?payload.portraits.flatMap((source,i)=>
  ['n','ne','se','s','sw','nw'].map(direction=>({key:'portrait8raw_'+i+'_'+direction,
   input:{npcId:payload.npcId,sourceId:source.id,sourceSha256:source.sha256,stage:'original',direction,raw:true},
   depends:null,workerType:'image'}))):[];
 if(![eightExpansionSchema,sixExpansionSchema,sixRawSchema].includes(payload.schemaVersion)||!Array.isArray(payload.portraits))return [];
 return payload.portraits.flatMap((source,i)=>productionDirections.filter(d=>payload.schemaVersion!==sixExpansionSchema||!['e','w'].includes(d)).flatMap(direction=>[...productionStages,...(payload.schemaVersion===sixExpansionSchema&&direction!=="center"?spriteStages:[])].flatMap((stage,j)=>{
  if(j===0&&direction==='center')return [];
  const k=stage=>'portrait8p_'+i+'_'+productionKey(stage,direction).slice(14);
  const depends=j===0||(j===1&&direction==='center')?null:k(spriteStages.includes(stage)?'original':productionStages[j-1]);
  return [{key:k(stage),input:{npcId:payload.npcId,sourceId:source.id,sourceSha256:source.sha256,stage,direction},
   depends,workerType:(stage==='quarter'||stage==='pixel'||spriteStages.includes(stage))?'postprocess':'image'}];
 })));
}

export const directionRepairType='npc.portrait.regenerate-direction';
export const directionRepairSchema='ngs.npc-portrait-regenerate-direction';
const repairHash=v=>typeof v==='string'&&/^[a-f0-9]{64}$/u.test(v);
const repairDirection=v=>owned(v,['direction','sha256'])&&eightDirections.includes(v.direction)&&repairHash(v.sha256);
export function validateDirectionRepair(v,project='binari'){
 const p=v?.portrait;
 if(!owned(v,['schemaVersion','projectId','npcId','portrait','target'])||
   v.schemaVersion!==directionRepairSchema||project!=='binari'||v.projectId!==project||
   typeof v.npcId!=='string'||!new RegExp(eightNpcPattern).test(v.npcId)||
   !owned(p,['sourceId','sourceSha256','officialRequestId'])||typeof p.sourceId!=='string'||!new RegExp(eightIdPattern).test(p.sourceId)||
   !repairHash(p.sourceSha256)||typeof p.officialRequestId!=='string'||!/^request\.official\.[a-f0-9]{64}$/u.test(p.officialRequestId)||
   !repairDirection(v.target))throw Error('NGS_NPC_PORTRAIT_DIRECTION_REPAIR_INVALID');
 return eightCanonical(v);
}

export function directionRepairGraph(payload){
 validateDirectionRepair(payload);
 const {npcId,portrait,target}=payload;
 return expansionGraph({schemaVersion:sixExpansionSchema,npcId,portraits:[{id:portrait.sourceId,sha256:portrait.sourceSha256}]})
  .filter(task=>task.input.direction===target.direction)
  .map(task=>({...task,input:{...task.input,repair:{portraitRequestId:portrait.officialRequestId,targetSha256:target.sha256}}}));
}
