export const spriteType='npc.animation.spritesheet',spriteSchema='ngs.npc-animation-spritesheet.v1';
export const spriteTask=spriteType+'.render',spriteDirections=['n','ne','e','se','s','sw','w','nw'];
export const spriteFields=['schemaVersion','projectId','npcId','name','portraitName','variants','motionPrompt'];
const id=/^(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}$/u;
const portrait=/^(?:standard-(?:idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})$/u;
const v2v=/^animation\.[a-f0-9]{64}$/u;
const originalPortrait=/^(?:standard-representative|named-[a-z0-9][a-z0-9_-]{0,47})$/u;
const commonFields=spriteFields.slice(0,5),v2vFields=[...commonFields,'v2vItemId'];
const variants=['quarter','pixel'];
const badPrompt=/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]/u;
const badName=/[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]/u;
const text=(v,n)=>typeof v==='string'&&v.length>0&&v.length<=n&&v.trim()===v;
export function validateSprite(p,project){
 const fromV2v=p&&Object.hasOwn(p,'v2vItemId'),fields=[...(fromV2v?v2vFields:spriteFields),...(fromV2v&&Object.hasOwn(p,'v2vFrameCount')?['v2vFrameCount']:[]),...(p&&Object.hasOwn(p,'selectedDirection')?['selectedDirection','replaceItemId','expectedFrameSha256']:[])];
 const valid=p&&typeof p==='object'&&!Array.isArray(p)&&Object.keys(p).length===fields.length&&fields.every(k=>Object.hasOwn(p,k))&&
 (!Object.hasOwn(p,'selectedDirection')||spriteDirections.includes(p.selectedDirection)&&
  typeof p.replaceItemId==='string'&&/^request\.official\.[a-f0-9]{64}$/u.test(p.replaceItemId)&&
  Array.isArray(p.expectedFrameSha256)&&p.expectedFrameSha256.length>=1&&p.expectedFrameSha256.length<=16&&
  p.expectedFrameSha256.every(h=>typeof h==='string'&&/^[a-f0-9]{64}$/u.test(h))&&(fromV2v||p.variants?.length===1))&&
 project==='binari'&&p.projectId===project&&p.schemaVersion===spriteSchema&&typeof p.npcId==='string'&&id.test(p.npcId)&&text(p.name,90)&&!badName.test(p.name)&&
 typeof p.portraitName==='string'&&(fromV2v?(!Object.hasOwn(p,'v2vFrameCount')||[9,12,16].includes(p.v2vFrameCount))&&originalPortrait.test(p.portraitName)&&typeof p.v2vItemId==='string'&&v2v.test(p.v2vItemId):portrait.test(p.portraitName)&&Array.isArray(p.variants)&&p.variants.length>=1&&p.variants.length<=2&&
 p.variants.every(v=>variants.includes(v))&&new Set(p.variants).size===p.variants.length&&text(p.motionPrompt,1000)&&!badPrompt.test(p.motionPrompt)&&Buffer.byteLength(p.motionPrompt)<=2000);
 if(!valid)throw Error('NGS_NPC_SPRITESHEET_PAYLOAD_INVALID');
 return p;
}
export const spritePayloadSchema={type:'object',additionalProperties:false,required:commonFields,
 dependentRequired:{selectedDirection:['replaceItemId','expectedFrameSha256'],replaceItemId:['selectedDirection'],expectedFrameSha256:['selectedDirection']},
 oneOf:[{required:['variants','motionPrompt'],not:{anyOf:[{required:['v2vItemId']},{required:['v2vFrameCount']}]},properties:{portraitName:{pattern:portrait.source}}},
 {required:['v2vItemId'],not:{anyOf:[{required:['variants']},{required:['motionPrompt']}]},properties:{portraitName:{pattern:originalPortrait.source}}}],
 properties:{schemaVersion:{const:spriteSchema},projectId:{const:'binari'},npcId:{type:'string',pattern:id.source},
 name:{type:'string',minLength:1,maxLength:90},portraitName:{type:'string',pattern:'^(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})$'},v2vItemId:{type:'string',pattern:v2v.source},v2vFrameCount:{enum:[9,12,16]},selectedDirection:{enum:spriteDirections},replaceItemId:{type:'string',pattern:'^request\\.official\\.[a-f0-9]{64}$'},
 expectedFrameSha256:{type:'array',minItems:1,maxItems:16,items:{type:'string',pattern:'^[a-f0-9]{64}$'}},
 variants:{type:'array',minItems:1,maxItems:2,uniqueItems:true,items:{enum:variants}},motionPrompt:{type:'string',minLength:1,maxLength:1000}}};
export const spriteFinish=spriteType+'.split',spritePixel=spriteType+'.pixel',spriteUpscale=spriteType+'.upscale';
export const spritePrepare=spriteType+'.prepare',spriteSheet=spriteType+'.render-sheet',spriteSheetUpscale=spriteType+'.upscale-sheet',spriteAssemble=spriteType+'.assemble';
export const spriteKey=(d,v,finish=false)=>'npc_spritesheet_'+d+'_'+v+(finish===true?'_split':finish?'_'+finish:'');
export const spriteResultRef=(npcId,oid,d,v)=>'binari/npcs/'+npcId+'/spritesheets/'+oid+(d?'/'+d+'/'+v+'/metadata.json':'');

export const spriteUpscaleType=spriteType+'.upscale',spriteUpscaleSchema='ngs.npc-animation-spritesheet-upscale';
export const spriteUpscaleKey='npc_spritesheet_upscale';
const sourceId=/^request\.official\.[a-f0-9]{64}$/u,sha256=/^[a-f0-9]{64}$/u;
const upscaleFields=['schemaVersion','projectId','npcId','name','sourceItemId','direction','sourceVariant','sourceFrameSha256'];
export function validateSpriteUpscale(p,project){
 if(!p||typeof p!=='object'||Array.isArray(p)||Object.keys(p).length!==upscaleFields.length||!upscaleFields.every(k=>Object.hasOwn(p,k))||
    project!=='binari'||p.projectId!==project||p.schemaVersion!==spriteUpscaleSchema||typeof p.npcId!=='string'||!id.test(p.npcId)||
    !text(p.name,90)||badName.test(p.name)||typeof p.sourceItemId!=='string'||!sourceId.test(p.sourceItemId)||
    !spriteDirections.includes(p.direction)||p.sourceVariant!=='quarter'||!Array.isArray(p.sourceFrameSha256)||
    p.sourceFrameSha256.length!==16||p.sourceFrameSha256.some(h=>typeof h!=='string'||!sha256.test(h)))
  throw Error('NGS_NPC_SPRITESHEET_UPSCALE_PAYLOAD_INVALID');
 return p;
}
export const spriteUpscalePayloadSchema={type:'object',additionalProperties:false,required:upscaleFields,
 properties:{schemaVersion:{const:spriteUpscaleSchema},projectId:{const:'binari'},npcId:{type:'string',pattern:id.source},
 name:{type:'string',minLength:1,maxLength:90}, sourceItemId:{type:'string',pattern:sourceId.source},
 direction:{enum:spriteDirections},sourceVariant:{const:'quarter'},
 sourceFrameSha256:{type:'array',minItems:16,maxItems:16,items:{type:'string',pattern:sha256.source}}}};
