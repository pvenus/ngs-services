export const npcI2vType='npc.animation.i2v',npcI2vSchema='ngs.npc-animation-i2v.v1';
export const npcI2vKey='npc_i2v_render',npcI2vTask='npc.animation.i2v.render';
export const npcI2vSeedMax=2**48-1;
export const validNpcI2vSeed=v=>Number.isSafeInteger(v)&&v>=0&&v<=npcI2vSeedMax;
export const npcI2vStages=['original','quarter','pixel'];
export const npcI2vDirections=['n','ne','se','s','sw','nw'];
export const npcI2vId=/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/u;
export const npcI2vSource=/^(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})$/u;
export const npcI2vResultId=/^request\.official\.[a-f0-9]{64}$/u;
const hash=/^[a-f0-9]{64}$/u;
const keys=(o,a)=>!!o&&typeof o==='object'&&!Array.isArray(o)&&Object.keys(o).length===a.length&&a.every(k=>Object.hasOwn(o,k));
const matches=(v,p)=>typeof v==='string'&&p.test(v)&&!/[\r\n]/u.test(v);
const text=(s,max)=>typeof s==='string'&&s.isWellFormed()&&s===s.trim()&&s.length>0&&s.length<=max&&!/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]/u.test(s);
export const npcI2vReferencePath=/^npcs\/([A-Za-z0-9][A-Za-z0-9._-]{0,127})\/assets\/portraits\/(?:(expansions)\/((?:standard-(?:idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47}))|(production)\/([a-z0-9][a-z0-9_-]{0,47}))\/(n|ne|se|s|sw|nw)\/(original|quarter|pixel)\.png$/u;
export function npcI2vReferenceInfo(referencePath,npcId){
 if(typeof referencePath!=='string'||/[\r\n]/u.test(referencePath))return null;
 const match=npcI2vReferencePath.exec(referencePath);
 if(!match||match[1]!==npcId)return null;
 return {sourceId:match[2]?match[3]:'named-'+match[5],direction:match[6],stage:match[7]};
}
export function npcI2vPortraitInfo(pin,npcId){
 if(keys(pin,['referencePath','sha256']))return npcI2vReferenceInfo(pin.referencePath,npcId);
 if(!matches(pin?.sourceId,npcI2vSource)||!npcI2vDirections.includes(pin.direction))return null;
 if(keys(pin,['sourceId','direction','sha256']))return {sourceId:pin.sourceId,direction:pin.direction};
 if(keys(pin,['sourceId','direction','sha256','stage'])&&npcI2vStages.includes(pin.stage)&&pin.sourceId!=='standard-representative')
  return {sourceId:pin.sourceId,direction:pin.direction,stage:pin.stage};
 return null;
}
export function validateNpcI2v(p,project='binari'){
 const fields=['schemaVersion','projectId','npcId','name','portrait','motionPrompt'];
 if(!(keys(p,fields)||keys(p,[...fields,'seed'])&&validNpcI2vSeed(p.seed))||project!=='binari'||p.projectId!==project||
  p.schemaVersion!==npcI2vSchema||!matches(p.npcId,npcI2vId)||!text(p.name,90)||/[\r\n\t]/u.test(p.name)||
  !npcI2vPortraitInfo(p.portrait,p.npcId)||!matches(p.portrait.sha256,hash)||
  !text(p.motionPrompt,1000)||new TextEncoder().encode(p.motionPrompt).length>2000||/\bembedding:/iu.test(p.motionPrompt))
   throw Error('NGS_NPC_I2V_PAYLOAD_INVALID');
 return p;
}
export const npcI2vPayloadSchema={type:'object',additionalProperties:false,
 required:['schemaVersion','projectId','npcId','name','portrait','motionPrompt'],
 properties:{seed:{type:'integer',minimum:0,maximum:npcI2vSeedMax},schemaVersion:{const:npcI2vSchema},projectId:{const:'binari'},npcId:{type:'string',pattern:npcI2vId.source},
 name:{type:'string',minLength:1,maxLength:90},motionPrompt:{type:'string',minLength:1,maxLength:1000},
 portrait:{oneOf:[
  {type:'object',additionalProperties:false,required:['referencePath','sha256'],
   properties:{referencePath:{type:'string',pattern:npcI2vReferencePath.source},sha256:{type:'string',pattern:hash.source}}},
  {type:'object',additionalProperties:false,required:['sourceId','direction','sha256'],
   properties:{stage:{enum:npcI2vStages},sourceId:{type:'string',pattern:npcI2vSource.source},direction:{enum:npcI2vDirections},sha256:{type:'string',pattern:hash.source}}}
 ]}}};

export const npcI2vResultRef=(npcId,oid)=>'binari/npcs/'+npcId+'/i2v-animations/'+oid+'/metadata.json';
