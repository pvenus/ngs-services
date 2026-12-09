import {mapFields,officialId,mapCanonical} from './map-contract.mjs';
import {spriteUpdateRoot} from './file-update-envelope.mjs';
export const redrawType='npc.animation.spritesheet.frame.redraw',redrawSchema='ngs.npc-spritesheet-frame-redraw.v1';
export const redrawTask=redrawType+'.render',redrawKey='npc_spritesheet_frame_redraw_render';
export const redrawPds='/v1/npcs/ownership/workflow-spritesheet-frame-redraw';
const path=/^(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}\/spritesheets\/request\.official\.[a-f0-9]{64}\/(?:n|ne|e|se|s|sw|w|nw)\/(?:(?:quarter|source)\/frames\/raw|pixel\/frames\/pixel)-(?:[0-9]|1[0-5])\.png$/u;
const hash=v=>typeof v==='string'&&/^[a-f0-9]{64}$/u.test(v);
export const redrawRef=p=>'binari/npcs/'+p.target.path;
export function validateRedraw(p,project='binari'){
 const t=p?.target,e=p?.expected,c=p?.content;
 if(!mapFields(p,['schemaVersion','projectId','target','expected','content'])||p.schemaVersion!==redrawSchema||project!=='binari'||p.projectId!==project||
 !mapFields(t,['root','kind','path'])||t.root!==spriteUpdateRoot||t.kind!=='spritesheet'||typeof t.path!=='string'||!path.test(t.path)||
 !mapFields(e,['revision','officialRequestId'])||!Number.isSafeInteger(e.revision)||e.revision<1||e.revision>=Number.MAX_SAFE_INTEGER||!officialId(e.officialRequestId)||
 !mapFields(c,['sha256','previousSha256','motionPrompt'])||!hash(c.sha256)||!(t.path.endsWith('-0.png')?c.previousSha256===null:hash(c.previousSha256))||
 typeof c.motionPrompt!=='string'||!c.motionPrompt||c.motionPrompt!==c.motionPrompt.trim()||[...c.motionPrompt].length>1000||Buffer.byteLength(c.motionPrompt)>2000||
 /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]/u.test(c.motionPrompt))throw Error('NGS_NPC_SPRITESHEET_FRAME_REDRAW_PAYLOAD_INVALID');
 return mapCanonical(p);
}
const shape=properties=>({type:'object',additionalProperties:false,required:Object.keys(properties),properties});
const shaField={type:'string',pattern:'^[a-f0-9]{64}$'};
export const redrawPayloadSchema=shape({
 schemaVersion:{const:redrawSchema},projectId:{const:'binari'},target:shape({root:{const:spriteUpdateRoot},kind:{const:'spritesheet'},path:{type:'string',pattern:path.source}}),
 expected:shape({revision:{type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER-1},officialRequestId:{type:'string',pattern:'^request\\.official\\.[a-f0-9]{64}$'}}),
 content:shape({sha256:shaField,previousSha256:{anyOf:[shaField,{type:'null'}]},motionPrompt:{type:'string',minLength:1,maxLength:1000}})});
