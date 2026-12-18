export const designType='npc.design.generate';
export const designSchema='ngs.npc-design-generate';
export const designTask='npc_design_generate';
export const designAlphaType='npc.design.remove-background';
export const designAlphaTask='npc_design_remove_background';
export const designRawRef=oid=>'ngs-private:npc-design/'+oid+'/raw';
const kind=['original','variant','portrait','representative'];
const npc='^(?:npc|character)\\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}$';
const variantId='(?:cutout|variant)-[a-f0-9]{64}';
const portraitId='(?:named-portrait/[a-z0-9][a-z0-9_-]{0,47}|portrait/(?:representative|idle|combat)/portrait)';
const sourceId=k=>k==='representative'?'^named-portrait/design-[a-f0-9]{40}$':'^(?:'+variantId+(k==='portrait'?'|'+portraitId:'')+')$';
const hash='^[a-f0-9]{64}$';
const propId='^[a-z0-9]+(?:[-._][a-z0-9]+)*$';
const propPinKeys=['propId','revision','sha256','imageSha256'];
const validPropPin=v=>exact(v,propPinKeys)&&string(v.propId,propId)&&v.propId.length>=2&&v.propId.length<=80&&
 Number.isSafeInteger(v.revision)&&v.revision>=1&&v.revision<Number.MAX_SAFE_INTEGER&&string(v.sha256,hash)&&string(v.imageSha256,hash);
const string=(value,pattern)=>typeof value==='string'&&value.trim()===value&&new RegExp(pattern,'u').test(value);
const exact=(v,keys)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===keys.length&&keys.every(k=>Object.hasOwn(v,k));
const validPortraitName=v=>typeof v==='string'&&v.isWellFormed()&&v.trim()===v&&v.length>0&&[...v].length<=100&&
 !/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/u.test(v);
export function validateNPCDesign(p,project){
 const core=['schemaVersion','projectId','kind','intent'];
 const t=p?.intent;
 if(!p||!kind.includes(p.kind)||p.projectId!=='binari'||project!=='binari'||p.schemaVersion!==designSchema||
    !exact(p,p.kind==='original'?core:[...core,'npcId','source',...(p.kind==='variant'&&Object.hasOwn(p,'propReference')?['propReference']:[]),...(p.kind==='portrait'&&Object.hasOwn(p,'name')?['name']:[])])||
    Object.hasOwn(p,'propReference')&&!validPropPin(p.propReference)||
    Object.hasOwn(p,'name')&&!validPortraitName(p.name)||
    typeof t!=='string'||!t.isWellFormed()||t.trim()!==t||t.length<1||[...t].length>2000||Buffer.byteLength(t)>6000||
    /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/u.test(t)||
    p.kind!=='original'&&(!string(p.npcId,npc)||!exact(p.source,['id','sha256'])||!string(p.source.id,sourceId(p.kind))||!string(p.source.sha256,hash)))throw Error('NGS_NPC_DESIGN_INVALID');
 return JSON.stringify(Object.fromEntries(Object.keys(p).sort().map(k=>[k,k==='source'?{id:p.source.id,sha256:p.source.sha256}:k==='propReference'?Object.fromEntries([...propPinKeys].sort().map(key=>[key,p[k][key]])):p[k]])));
}
const props={schemaVersion:{const:designSchema},projectId:{const:'binari'},intent:{type:'string',minLength:1,maxLength:2000}};
const downstream=k=>({npcId:{type:'string',pattern:npc},source:{type:'object',required:['id','sha256'],additionalProperties:false,
 properties:{id:{type:'string',pattern:sourceId(k)},sha256:{type:'string',pattern:hash}}}});
export const designPayloadSchema={oneOf:kind.map(k=>{
 const properties={...props,kind:{const:k},...(k==='original'?{}:downstream(k))};
 const required=Object.keys(properties);
 if(k==='portrait')properties.name={type:'string',minLength:1,maxLength:100};
 if(k==='variant')properties.propReference={type:'object',required:propPinKeys,additionalProperties:false,properties:{
  propId:{type:'string',pattern:propId,minLength:2,maxLength:80},
  revision:{type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER-1},
  sha256:{type:'string',pattern:hash},imageSha256:{type:'string',pattern:hash}}};
 return {type:'object',required,additionalProperties:false,properties};
})};
export const designOwner=(oid,input)=>input.npcId??'npc.design-'+oid.split('.').at(-1);
export const designResultRef=(oid,p)=>'binari/npcs/'+designOwner(oid,p)+(p.kind==='portrait'?
 '/assets/portraits/design-'+oid.split('.').at(-1).slice(0,40)+'/image.png':p.kind==='representative'?'/assets/portraits/representative/portrait.png':'/design/metadata.json');
