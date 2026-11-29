/** Immutable intent for selected motion regeneration on a pre-existing NPC. */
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
