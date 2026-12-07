export const namedPortraitType='npc.portrait.add';
export const namedPortraitAddSchema='ngs.npc-portrait-add';
export const namedPortraitAddFields=['npcId','name','requirements'];
export const namedPortraitTask='npc_portrait_add';
export const namedPortraitNpcPattern='^(?:npc|character)\\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}$';
const safeText=(v,min,max)=>typeof v==='string'&&v.isWellFormed()&&v===v.trim()&&[...v].length>=min&&[...v].length<=max&&
 !/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/u.test(v);
export const namedPortraitInput=v=>v&&typeof v==='object'&&Object.keys(v).length===namedPortraitAddFields.length&&
 namedPortraitAddFields.every(k=>Object.hasOwn(v,k))&&new RegExp(namedPortraitNpcPattern).test(v.npcId??'')&&typeof v.npcId==='string'&&
 safeText(v.name,1,100)&&!/[\r\n\t\u2028\u2029]/u.test(v.name)&&safeText(v.requirements,1,3500);
export function validateNamedPortrait(v,project='binari'){
 if(!v||v.schemaVersion!==namedPortraitAddSchema||v.projectId!==project||project!=='binari')throw Error('NGS_NAMED_PORTRAIT_INVALID');
 const {schemaVersion,projectId,...input}=v;
 if(!namedPortraitInput(input))throw Error('NGS_NAMED_PORTRAIT_INVALID');
 return JSON.stringify(Object.fromEntries(Object.entries(v).sort(([a],[b])=>a<b?-1:a>b?1:0)));
}
export const namedPortraitRef=({npcId,key})=>'binari/npcs/'+npcId+'/assets/portraits/'+key+'/image.png';
