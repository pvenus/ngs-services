/** One physical deletion target, pinned to the exact published revision selected. */
export const fileDeleteType='file.delete',fileDeleteSchema='ngs.file-delete.v1',fileDeleteTaskKey='file_delete';
export const propDeleteRoot='canonical-files/binari/props';
export const npcAnimationItemDeleteRoot='canonical-files/binari/npcs/animation-items';
export const npcAnimationItemDeletePath=/^(?:npc|character|entity|enemy)\.[a-z0-9._-]{2,80}\/(?:animation|request\.official)\.[a-f0-9]{64}$/u;
export const validNpcAnimationItemDeletePath=value=>typeof value==='string'&&npcAnimationItemDeletePath.test(value);
export const npcDesignVariantDeleteRoot='canonical-files/binari/npcs/design-variants';
export const npcDesignVariantDeletePath=/^(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}\/variant-[a-f0-9]{64}$/u;
export const validNpcDesignVariantDeletePath=path=>typeof path==='string'&&path===path.trim()&&npcDesignVariantDeletePath.test(path);
export const npcPortraitGroupDeleteRoot='canonical-files/binari/npcs/portrait-groups';
export const npcPortraitGroupDeletePath=/^(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}\/(?:standard-(?:idle|combat)|named-(?!(?:representative|con|prn|aux|nul|com[1-9]|lpt[1-9])$)[a-z0-9][a-z0-9_-]{0,47})$/u;
export const validNpcPortraitGroupDeletePath=path=>typeof path==='string'&&path===path.trim()&&npcPortraitGroupDeletePath.test(path);
export const npcDeleteRoot='canonical-files/binari/npcs';
export const motionPresetDeleteRoot='canonical-files/binari/motion-presets';
export const uiDeleteRoot='canonical-files/binari/ui-assets';
export const titleDeleteRoot='canonical-files/binari/titles';
export const ttsDeleteRoot='canonical-files/binari/tts';
export const effectDeleteRoot='canonical-files/binari/effect';
export const propDocumentDeleteRoot='canonical-files/binari/prop-documents';
export const storyDeleteRoot='canonical-files/binari/stories';
export const storyDirectionDeletePath=/^request[.]official[.][a-f0-9]{64}\/directions\/request[.]official[.][a-f0-9]{64}$/u;
export const validStoryDirectionDeletePath=path=>typeof path==='string'&&path===path.trim()&&storyDirectionDeletePath.test(path)&&path.split('/')[0]!==path.split('/')[2];
export const characterPlanDeleteRoot='canonical-files/binari/character-plans';
export const characterPlanDeletePath=path=>typeof path==='string'&&/^request[.]official[.][a-f0-9]{64}\/plans\/request[.]official[.][a-f0-9]{64}$/u.test(path)&&path.split('/')[0]!==path.split('/')[2];
export const actorDeleteRoot='canonical-files/binari/actors';
export const assemblyDeleteRoot='canonical-files/binari/assemblies';
export const assemblyPropDeleteRoot='canonical-files/binari/cinematics/assembly-props';
export const backgroundLayerDeleteRoot='canonical-files/binari/background-layers';
export const mapDeleteRoot='canonical-files/binari/maps';
export const backgroundDeleteRoot='canonical-files/binari/cinematics/backgrounds';
const background=/^[a-f0-9]{64}\.(?:png|json)$/u;
const source=/^request\.official\.[a-f0-9]{64}$/u;
export const cinematicDeleteRoot='canonical-files/binari/cinematics';
const sourcePath=/^sources\/([a-f0-9]{64})\.(png|json)$/u;
const sequencePath=/^sequences\/request\.official\.[a-f0-9]{64}$/u;
export function cinematicSequenceDeleteTarget(path,kind,sourceSha256,sequenceId){
 return kind==='directory'&&typeof sequenceId==='string'&&sequenceId.length===81&&source.test(sequenceId)&&
  (path==='sequences/'+sequenceId||path==='scenes/'+sourceSha256+'/sequences/'+sequenceId);
}
const resultPath=/^results\/request\.official\.[a-f0-9]{64}\.(mp4|json)$/u;
export function cinematicDeleteTarget(path,kind,sourceSha256){
 if(typeof path!=='string'||path.trim()!==path)return false;
 if(kind==='directory')return sequencePath.test(path)||path==='scenes/'+sourceSha256;
 if(kind!=='file')return false;
 const source=sourcePath.exec(path);
 return source?source[1]===sourceSha256:resultPath.test(path);
}
const npc=/^(?:character|npc|entity|enemy)\.[a-z0-9._-]{2,80}$/u;
const motionPreset=/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/u;
const motionReserved=new Set(['meta','assets','presets']);
const task=/^workflow\.task\.[a-f0-9]{64}$/u;
const prop=/^[a-z0-9]+(?:[-._][a-z0-9]+)*$/u;
const sha=/^[a-f0-9]{64}$/u;
const exact=(v,k)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===k.length&&k.every(x=>Object.hasOwn(v,x));
export function validateFileDelete(value,projectId){
 const t=value?.target,p=value?.expected;
 const common=exact(value,['schemaVersion','projectId','target','expected'])&&value.schemaVersion===fileDeleteSchema&&
  projectId==='binari'&&value.projectId===projectId&&exact(t,['root','path','kind'])&&
  typeof t.path==='string'&&t.path.trim()===t.path;
 let expected;
 if(common&&t.kind==='directory'&&t.root===npcAnimationItemDeleteRoot&&validNpcAnimationItemDeletePath(t.path)&&
    exact(p,['officialRequestId','sha256'])&&typeof p.officialRequestId==='string'&&p.officialRequestId.length===81&&source.test(p.officialRequestId)&&
    typeof p.sha256==='string'&&p.sha256.length===64&&sha.test(p.sha256))
  expected={officialRequestId:p.officialRequestId,sha256:p.sha256};

 if(common&&t.kind==='directory'&&t.root===npcDesignVariantDeleteRoot&&validNpcDesignVariantDeletePath(t.path)&&
    exact(p,['sha256'])&&typeof p.sha256==='string'&&p.sha256.length===64&&sha.test(p.sha256))
  expected={sha256:p.sha256};
 if(common&&t.kind==='directory'&&t.root===npcPortraitGroupDeleteRoot&&validNpcPortraitGroupDeletePath(t.path)&&
    exact(p,['sourceSha256'])&&typeof p.sourceSha256==='string'&&p.sourceSha256.length===64&&sha.test(p.sourceSha256))
  expected={sourceSha256:p.sourceSha256};
 if(common&&t.kind==='directory'&&t.root===propDeleteRoot&&t.path.length>=2&&t.path.length<=80&&prop.test(t.path)&&
    exact(p,['revision','sha256'])&&Number.isSafeInteger(p.revision)&&p.revision>=1&&p.revision<=2147483647&&
    typeof p.sha256==='string'&&p.sha256.length===64&&sha.test(p.sha256))
  expected={revision:p.revision,sha256:p.sha256};
 if(common&&t.kind==='directory'&&t.root===npcDeleteRoot&&npc.test(t.path)&&exact(p,['creationTaskId'])&&
    typeof p.creationTaskId==='string'&&p.creationTaskId.length===78&&task.test(p.creationTaskId))
  expected={creationTaskId:p.creationTaskId};
 if(common&&t.kind==='directory'&&t.root===motionPresetDeleteRoot&&motionPreset.test(t.path)&&!motionReserved.has(t.path.toLowerCase())&&
    exact(p,['presetSha256'])&&typeof p.presetSha256==='string'&&p.presetSha256.length===64&&sha.test(p.presetSha256))
  expected={presetSha256:p.presetSha256};
 if(common&&t.kind==='directory'&&[uiDeleteRoot,titleDeleteRoot,effectDeleteRoot,ttsDeleteRoot].includes(t.root)&&
    t.path.length===81&&source.test(t.path)&&exact(p,['sha256'])&&
    typeof p.sha256==='string'&&p.sha256.length===64&&sha.test(p.sha256))
  expected={sha256:p.sha256};
 if(common&&t.root===backgroundDeleteRoot&&(t.kind==='directory'&&t.path.length===64&&sha.test(t.path)||t.kind==='file'&&background.test(t.path))&&exact(p,['sourceRequestId'])&&
    typeof p.sourceRequestId==='string'&&p.sourceRequestId.length===81&&source.test(p.sourceRequestId))expected={sourceRequestId:p.sourceRequestId};
 if(common&&t.root===cinematicDeleteRoot&&exact(p,['sourceSha256'])&&typeof p.sourceSha256==='string'&&
    p.sourceSha256.length===64&&sha.test(p.sourceSha256)&&cinematicDeleteTarget(t.path,t.kind,p.sourceSha256))
  expected={sourceSha256:p.sourceSha256};
 if(common&&t.root===cinematicDeleteRoot&&exact(p,['sourceSha256','sequenceId'])&&typeof p.sourceSha256==='string'&&
    p.sourceSha256.length===64&&sha.test(p.sourceSha256)&&cinematicSequenceDeleteTarget(t.path,t.kind,p.sourceSha256,p.sequenceId))
  expected={sequenceId:p.sequenceId,sourceSha256:p.sourceSha256};
 if(common&&t.root===storyDeleteRoot&&t.kind==='directory'&&validStoryDirectionDeletePath(t.path)&&
    exact(p,['officialRequestId','sha256'])&&p.officialRequestId===t.path.split('/')[2]&&
    typeof p.sha256==='string'&&sha.test(p.sha256)&&p.sha256.length===64)
  expected={officialRequestId:p.officialRequestId,sha256:p.sha256};
 if(common&&t.kind==='directory'&&t.root===backgroundLayerDeleteRoot&&/^background\.layers\.[a-f0-9]{64}$/u.test(t.path)&&
    exact(p,['revision','officialRequestId','family'])&&Number.isSafeInteger(p.revision)&&p.revision>=1&&
    typeof p.officialRequestId==='string'&&source.test(p.officialRequestId)&&Array.isArray(p.family)&&p.family.length<=256&&
    p.family.every((pin,i)=>exact(pin,['id','officialRequestId','revision'])&&typeof pin.id==='string'&&
     /^background\.layers\.[a-f0-9]{64}$/u.test(pin.id)&&pin.id!==t.path&&Number.isSafeInteger(pin.revision)&&pin.revision>=1&&
     typeof pin.officialRequestId==='string'&&source.test(pin.officialRequestId)&&(i===0||p.family[i-1].id<pin.id)))
  expected={family:p.family.map(({id,officialRequestId,revision})=>({id,officialRequestId,revision})),officialRequestId:p.officialRequestId,revision:p.revision};
 if(common&&t.kind==='directory'&&([mapDeleteRoot,assemblyDeleteRoot,actorDeleteRoot,propDocumentDeleteRoot,storyDeleteRoot].includes(t.root)&&source.test(t.path)||t.root===characterPlanDeleteRoot&&characterPlanDeletePath(t.path)||t.root===backgroundLayerDeleteRoot&&/^background\.layers\.[a-f0-9]{64}$/u.test(t.path)||t.root===assemblyPropDeleteRoot&&/^prop\.assembly\.[a-f0-9]{64}$/u.test(t.path))&&
    exact(p,['revision','officialRequestId'])&&Number.isSafeInteger(p.revision)&&p.revision>=1&&
    typeof p.officialRequestId==='string'&&source.test(p.officialRequestId))
  expected={officialRequestId:p.officialRequestId,revision:p.revision};
 if(!expected)throw Error('NGS_FILE_DELETE_PAYLOAD_INVALID');
 return JSON.stringify({expected,projectId,schemaVersion:fileDeleteSchema,target:{kind:t.kind,path:t.path,root:t.root}});
}
