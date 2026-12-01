export const npcI2vType='npc.animation.i2v',npcI2vSchema='ngs.npc-animation-i2v.v1';
export const npcI2vKey='npc_i2v_render',npcI2vTask='npc.animation.i2v.render';
export const npcI2vFps=[16,24],npcI2vSteps=[4,8,12,16,20];
export const npcI2vFrameMin=17,npcI2vFrameMax=81,npcI2vFrameStep=4;
export const npcI2vFrameCounts=Array.from({length:17},(_,i)=>npcI2vFrameMin+i*npcI2vFrameStep);
export const npcI2vSettings=({fps=16,steps=4,frameCount=fps+1}={})=>({fps,steps,frameCount});
export const npcI2vSeedMax=2**48-1;
export const validNpcI2vSeed=v=>Number.isSafeInteger(v)&&v>=0&&v<=npcI2vSeedMax;
export const npcI2vStages=['original','quarter','pixel','sprite-quarter','sprite-pixel'];
export const npcI2vDirections=['n','ne','se','s','sw','nw'];
export const npcI2vId=/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/u;
export const npcI2vSource=/^(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})$/u;
export const npcI2vResultId=/^request\.official\.[a-f0-9]{64}$/u;
const hash=/^[a-f0-9]{64}$/u;
const keys=(o,a)=>!!o&&typeof o==='object'&&!Array.isArray(o)&&Object.keys(o).length===a.length&&a.every(k=>Object.hasOwn(o,k));
const matches=(v,p)=>typeof v==='string'&&p.test(v)&&!/[\r\n]/u.test(v);
const text=(s,max)=>typeof s==='string'&&s.isWellFormed()&&s===s.trim()&&s.length>0&&s.length<=max&&!/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]/u.test(s);
export const npcI2vReferencePath=/^npcs\/([A-Za-z0-9][A-Za-z0-9._-]{0,127})\/assets\/portraits\/(?:(expansions)\/((?:standard-(?:idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47}))|(production)\/([a-z0-9][a-z0-9_-]{0,47}))\/(n|ne|se|s|sw|nw)\/(original|quarter|pixel|sprite-quarter|sprite-pixel)\.png$/u;
export function npcI2vReferenceInfo(referencePath,npcId){
 if(typeof referencePath!=='string'||/[\r\n]/u.test(referencePath))return null;
 const match=npcI2vReferencePath.exec(referencePath);
 if(!match||match[1]!==npcId)return null;
 return {sourceId:match[2]?match[3]:'named-'+match[5],direction:match[6],stage:match[7]};
}
export function validateNpcI2v(p,project='binari'){
 const fields=['schemaVersion','projectId','npcId','name','portrait','motionPrompt'];
 const optional=['seed','fps','steps','frameCount'];
 if(!keys(p,[...fields,...optional.filter(k=>p&&Object.hasOwn(p,k))])||
  (Object.hasOwn(p,'seed')&&!validNpcI2vSeed(p.seed))||
  (Object.hasOwn(p,'fps')&&!npcI2vFps.includes(p.fps))||
  (Object.hasOwn(p,'steps')&&!npcI2vSteps.includes(p.steps))||
  (Object.hasOwn(p,'frameCount')&&!npcI2vFrameCounts.includes(p.frameCount))||project!=='binari'||p.projectId!==project||
  p.schemaVersion!==npcI2vSchema||!matches(p.npcId,npcI2vId)||!text(p.name,90)||/[\r\n\t]/u.test(p.name)||
  !keys(p.portrait,['referencePath','sha256'])||!npcI2vReferenceInfo(p.portrait.referencePath,p.npcId)||!matches(p.portrait.sha256,hash)||
  !text(p.motionPrompt,1000)||new TextEncoder().encode(p.motionPrompt).length>2000||/\bembedding:/iu.test(p.motionPrompt))
   throw Error('NGS_NPC_I2V_PAYLOAD_INVALID');
 return p;
}
export const npcI2vPayloadSchema={type:'object',additionalProperties:false,
 required:['schemaVersion','projectId','npcId','name','portrait','motionPrompt'],
 properties:{frameCount:{enum:npcI2vFrameCounts},fps:{enum:npcI2vFps},steps:{enum:npcI2vSteps},seed:{type:'integer',minimum:0,maximum:npcI2vSeedMax},schemaVersion:{const:npcI2vSchema},projectId:{const:'binari'},npcId:{type:'string',pattern:npcI2vId.source},
 name:{type:'string',minLength:1,maxLength:90},motionPrompt:{type:'string',minLength:1,maxLength:1000},
 portrait:{type:'object',additionalProperties:false,required:['referencePath','sha256'],
  properties:{referencePath:{type:'string',pattern:npcI2vReferencePath.source},sha256:{type:'string',pattern:hash.source}}}}};

export const npcI2vResultRef=(npcId,oid)=>'binari/npcs/'+npcId+'/i2v-animations/'+oid+'/metadata.json';
