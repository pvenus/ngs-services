export const npcScaleTypes=Object.freeze(['npc.animation.upscale','npc.animation.downscale']);
export const npcScaleSchema='ngs.npc-animation-scale.v1';
export const npcScaleDirections=Object.freeze(['n','ne','e','se','s','sw','w','nw']);
const npc='^(?:character|npc|entity|enemy)\\.[a-z0-9._-]{2,80}$',item='^animation\\.[a-f0-9]{64}$',oid='^request\\.official\\.[a-f0-9]{64}$',sha='^[a-f0-9]{64}$';
const exact=(v,keys)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===keys.length&&keys.every(k=>Object.hasOwn(v,k));
const matches=(v,p)=>typeof v==='string'&&v===v.trim()&&new RegExp(p,'u').test(v);
export function canonicalNpcScale(v,project,type){
 const fields=['schemaVersion','projectId','npcId','animationId','expected','pixelPostprocess'];
 if(!npcScaleTypes.includes(type)||project!=='binari'||!exact(v,fields)||v.projectId!==project||v.schemaVersion!==npcScaleSchema||
  !matches(v.npcId,npc)||!matches(v.animationId,item)||!exact(v.expected,['officialRequestId','sha256'])||
  !matches(v.expected.officialRequestId,oid)||!matches(v.expected.sha256,sha)||typeof v.pixelPostprocess!=='boolean'||
  (type===npcScaleTypes[0]&&v.pixelPostprocess))throw Error('NGS_NPC_ANIMATION_SCALE_PAYLOAD_INVALID');
 return JSON.stringify({animationId:v.animationId,expected:{officialRequestId:v.expected.officialRequestId,sha256:v.expected.sha256},
  npcId:v.npcId,pixelPostprocess:v.pixelPostprocess,projectId:v.projectId,schemaVersion:v.schemaVersion});
}
export const npcScalePayloadSchema=type=>({type:'object',required:['schemaVersion','projectId','npcId','animationId','expected','pixelPostprocess'],
 additionalProperties:false,properties:{schemaVersion:{const:npcScaleSchema},projectId:{const:'binari'},npcId:{type:'string',pattern:npc},
  animationId:{type:'string',pattern:item},expected:{type:'object',required:['officialRequestId','sha256'],additionalProperties:false,
   properties:{officialRequestId:{type:'string',pattern:oid},sha256:{type:'string',pattern:sha}}},
  pixelPostprocess:type===npcScaleTypes[0]?{const:false}:{type:'boolean'}}});
