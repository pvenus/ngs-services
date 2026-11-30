/** Immutable intent for selected motion regeneration on a pre-existing NPC. */
import {createHash} from 'node:crypto';
import {canonical,maxPayloadBytes,validateMotionSelection} from './one-stop-envelope.mjs';

export const npcAnimationRegenerateType='npc.animation.regenerate';
export const npcAnimationRegenerateSchema='ngs.npc-animation.regenerate.v1';
export const npcAnimationRegeneratePoseSchema='ngs.npc-animation.regenerate.v2';
export const npcAnimationRegenerateExpansionSchema='ngs.npc-animation.regenerate.v3';
export const npcAnimationRegenerateSchemas=Object.freeze([npcAnimationRegenerateSchema,npcAnimationRegeneratePoseSchema,npcAnimationRegenerateExpansionSchema]);
export const npcAnimationPortraitIdPattern='^(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})$';
export const validAnimationPortraitPin=p=>p!==null&&typeof p==='object'&&!Array.isArray(p)&&
 Object.keys(p).length===3&&['sourceId','sourceSha256','officialRequestId'].every(x=>typeof p[x]==='string')&&
 new RegExp(npcAnimationPortraitIdPattern).test(p.sourceId)&&/^[a-f0-9]{64}$/u.test(p.sourceSha256)&&
 /^request\.official\.[a-f0-9]{64}$/u.test(p.officialRequestId);
export const npcAnimationOwnerPattern='^(?:npc|character)\\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}$';
const owner=new RegExp(npcAnimationOwnerPattern);
const fields=['schemaVersion','projectId','npcId','motionSelection'];
export function validateNpcAnimationRegenerate(value,projectId){
 const bad=()=>Error('NGS_NPC_ANIMATION_REGENERATE_PAYLOAD_INVALID');
 if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).length!==fields.length+(value.schemaVersion===npcAnimationRegenerateExpansionSchema?1:0)||
  !fields.every(k=>Object.hasOwn(value,k))||(value.schemaVersion===npcAnimationRegenerateExpansionSchema&&!validAnimationPortraitPin(value.portrait))||projectId!=='binari'||value.projectId!==projectId||
  !npcAnimationRegenerateSchemas.includes(value.schemaVersion)||typeof value.npcId!=='string'||
  value.npcId.trim()!==value.npcId||!owner.test(value.npcId))throw bad();
 try{validateMotionSelection(value.motionSelection);}catch{throw bad();}
 const payload=canonical(value);
 if(Buffer.byteLength(payload)>maxPayloadBytes)throw bad();
 return payload;
}

export const npcAnimationGenerateType='npc.animation.generate-named';
export const npcAnimationGenerateSchema='ngs.npc-animation.generate.v1';
export const npcAnimationDualSchema='ngs.npc-animation.generate.v2';
export const npcAnimationDiagonalSchema='ngs.npc-animation.generate.v3';
export const npcAnimationFinalSchema='ngs.npc-animation.generate.v4';
const dualSchema=s=>[npcAnimationDualSchema,npcAnimationDiagonalSchema,npcAnimationFinalSchema].includes(s);
export const npcAnimationGenerateSchemas=[npcAnimationGenerateSchema,npcAnimationDualSchema,npcAnimationDiagonalSchema,npcAnimationFinalSchema];
export const animationSources=payload=>dualSchema(payload.schemaVersion)?(payload.presentations??['quarter','pixel']):[undefined];
export const animationSourceSlot=(presetId,source)=>source===undefined?presetId:source+':'+presetId;
const validName=name=>typeof name==='string'&&name.length>0&&name.length<=100&&name===name.trim().normalize('NFC')&&
 !/[\x00-\x1f\x7f-\x9f\u2028\u2029\\/\uD800-\uDFFF]/u.test(name);
export function validateNpcAnimationGenerate(value,projectId){
 const bad=()=>Error('NGS_NPC_ANIMATION_GENERATE_PAYLOAD_INVALID');
 if(!npcAnimationGenerateSchemas.includes(value?.schemaVersion))throw bad();
 const {animationNames,presentations,...base}=value;
 if(Object.hasOwn(value,'presentations')&&(value.schemaVersion!==npcAnimationFinalSchema||
    !Array.isArray(presentations)||presentations.length<1||presentations.length>2||
    ![...presentations].every(x=>x==='quarter'||x==='pixel')||
    new Set(presentations).size!==presentations.length))throw bad();
 validateNpcAnimationRegenerate({...base,schemaVersion:npcAnimationRegenerateExpansionSchema},projectId);
 if(dualSchema(value.schemaVersion)&&(value.motionSelection.length!==1||typeof animationNames?.[0]?.name!=='string'||animationNames[0].name.length>90))throw bad();
 if(!Array.isArray(animationNames)||animationNames.length!==value.motionSelection.length||
    animationNames.some((a,i)=>!a||Array.isArray(a)||Object.keys(a).length!==2||a.presetId!==value.motionSelection[i].presetId||!validName(a.name))||
    new Set(animationNames.map(x=>x.name.toLowerCase())).size!==animationNames.length)throw bad();
 const body=canonical(value);
 if(Buffer.byteLength(body)>maxPayloadBytes)throw bad();
 return body;
}
export function animationForPreset(payload,presetId,source){
 if(!npcAnimationGenerateSchemas.includes(payload.schemaVersion))return undefined;
 const base=payload.animationNames.find(x=>x.presetId===presetId).name;
 const name=source?base+' · '+(source==='quarter'?'축소':'픽셀'):base;
 return {id:'animation.'+createHash('sha256').update(name.toLowerCase()).digest('hex'),name,...(source?{sourcePresentation:source}:{})};
}
