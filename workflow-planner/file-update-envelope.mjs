import {titleUpdateRoot,titleRef,validTitleMeta} from './title-contract.mjs';
import {validAssemblyContent,assemblyRef} from './assembly-contract.mjs';
import {mapFields, mapCanonical, officialId, validMapGraph} from './map-contract.mjs';

export const fileUpdateType='file.update',fileUpdateSchema='ngs.file-update.v1';
export const fileUpdateTaskKey='file_update',fileUpdatePds='/v1/storage/workflow-file-update';
export const assemblyUpdateRoot='canonical-files/binari/cinematics/assemblies';
export const mapUpdateRoot='canonical-files/binari/cinematics/maps';
export const spriteUpdateRoot='canonical-files/binari/npcs';
export const spriteTargetPattern='^(?:npc|character)\\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}/spritesheets/request\\.official\\.[a-f0-9]{64}/(?:n|ne|e|se|s|sw|w|nw)/(?:quarter|pixel)$';
export const spriteTargetId=v=>typeof v==='string'&&new RegExp(spriteTargetPattern,'u').test(v);
export const spriteUpdateContent=p=>mapFields(p,['sha256','offsets'])&&typeof p.sha256==='string'&&/^[a-f0-9]{64}$/u.test(p.sha256)&&
 Array.isArray(p.offsets)&&p.offsets.length===9&&p.offsets.every(o=>mapFields(o,['x','y'])&&
 Number.isInteger(o.x)&&Math.abs(o.x)<=448&&Number.isInteger(o.y)&&Math.abs(o.y)<=352)&&p.offsets.some(o=>o.x||o.y);
const pin=p=>mapFields(p,['revision','officialRequestId'])&&Number.isSafeInteger(p.revision)&&
 p.revision>=1&&p.revision<Number.MAX_SAFE_INTEGER&&officialId(p.officialRequestId);

// Adapters own content validation. Never accept arbitrary filesystem paths or partial patches.
const targets=Object.freeze({
 [spriteUpdateRoot]:{id:spriteTargetId,content:spriteUpdateContent,ref:id=>'binari/npcs/'+id+'/metadata.json'},
 [titleUpdateRoot]:{id:officialId,content:validTitleMeta,ref:titleRef},
 [assemblyUpdateRoot]:{id:officialId,content:validAssemblyContent,ref:assemblyRef},
 [mapUpdateRoot]:{
  id:officialId, content:validMapGraph,
  ref:(id,revision)=>'binari/cinematics/maps/'+id+'/'+revision+'.json',
 },
});
export function validFileUpdate(p){
 const t=p?.target,a=Object.hasOwn(targets,t?.root)?targets[t.root]:null;
 return mapFields(p,['schemaVersion','projectId','target','expected','content'])&&
  p.schemaVersion===fileUpdateSchema&&p.projectId==='binari'&&
  mapFields(t,['root','path','kind'])&&t.kind===(t.root===spriteUpdateRoot?'spritesheet':'metadata')&&a?.id(t.path)===true&&pin(p.expected)&&(![assemblyUpdateRoot,titleUpdateRoot].includes(t.root)||p.expected.revision<=Number.MAX_SAFE_INTEGER-2)&&a.content(p.content)&&
  new TextEncoder().encode(mapCanonical(p)).length<=60*1024;
}
export function validateFileUpdate(p){
 if(!validFileUpdate(p))throw Error('NGS_FILE_UPDATE_PAYLOAD_INVALID');
 return mapCanonical(p);
}
export const fileUpdateRef=p=>targets[p.target.root].ref(p.target.path,p.expected.revision+1);
