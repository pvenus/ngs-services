import {productionSchema} from './portrait-production-contract.mjs';
export const namedPortraitType='npc.portrait.add';
export const namedPortraitSchema='ngs.npc-portrait-add.v1';
export const namedPortraitDirectSchema='ngs.npc-portrait-add.v3';
export const namedPortraitAddSchema='ngs.npc-portrait-add';
export const namedPortraitHasWorkerKey=s=>s===namedPortraitAddSchema||s==='ngs.npc-portrait-add.v4';
export const namedPortraitIsDirect=s=>s===namedPortraitDirectSchema||namedPortraitHasWorkerKey(s);
export const namedPortraitTask='npc_portrait_add';
export const namedPortraitFields=['npcId','key','name','requirements'];
export const namedPortraitAddFields=['npcId','name','requirements'];
export const namedPortraitFieldsFor=s=>namedPortraitHasWorkerKey(s)?namedPortraitAddFields:namedPortraitFields;
export const namedPortraitNpcPattern='^(?:npc|character)\\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}$';
export const namedPortraitKeyPattern='^[a-z0-9][a-z0-9_-]{0,47}$';
const safeText=(v,min,max)=>typeof v==='string'&&v.isWellFormed()&&v===v.trim()&&[...v].length>=min&&[...v].length<=max&&
 !/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/u.test(v);
export const namedPortraitInput=(v,s)=>v&&typeof v==='object'&&Object.keys(v).length===namedPortraitFieldsFor(s).length&&namedPortraitFieldsFor(s).every(k=>Object.hasOwn(v,k))&&
 new RegExp(namedPortraitNpcPattern).test(v.npcId??'')&&typeof v.npcId==='string'&&
 (namedPortraitHasWorkerKey(s)||new RegExp(namedPortraitKeyPattern).test(v.key??'')&&typeof v.key==='string'&&
 !/^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])$/u.test(v.key))&&
 safeText(v.name,1,100)&&!/[\r\n\t\u2028\u2029]/u.test(v.name)&&safeText(v.requirements,1,3500);
export function validateNamedPortrait(v,project='binari'){
 if(!v||![namedPortraitSchema,productionSchema,namedPortraitDirectSchema,namedPortraitAddSchema,'ngs.npc-portrait-add.v4'].includes(v.schemaVersion)||v.projectId!==project||project!=='binari')throw Error('NGS_NAMED_PORTRAIT_INVALID');
 const {schemaVersion,projectId,...input}=v;
 if(!namedPortraitInput(input,schemaVersion))throw Error('NGS_NAMED_PORTRAIT_INVALID');
 return JSON.stringify(Object.fromEntries(Object.entries(v).sort(([a],[b])=>a<b?-1:a>b?1:0)));
}
export const namedPortraitRef=({npcId,key})=>'binari/npcs/'+npcId+'/assets/portraits/'+key+'/image.png';
// Stable across retries; independent of the editable display name.
export function namedPortraitWorkerKey(taskId){
 const digest=/^workflow\.task\.([a-f0-9]{64})$/u.exec(taskId??'')?.[1];
 if(!digest)throw Error('NPC_NAMED_PORTRAIT_TASK_ID_INVALID');
 return 'np-'+digest.slice(0,40);
}
