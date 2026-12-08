import {createHash} from 'node:crypto';
export const motionFbxType='motion-preset.generate';
export const motionFbxSchema='ngs.motion-preset-generate';
export const motionFbxKey='motion_preset_generate';
export const maxFbxBytes=768*1024;
export const motionFbxPoses=['representative','combat','idle'];
const fields=['fbxBase64','fbxSha256','label','posePreset','presetId','projectId','schemaVersion'];
const hash=bytes=>createHash('sha256').update(bytes).digest('hex');
export const canonicalMotionFbx=p=>JSON.stringify(Object.fromEntries(fields.map(k=>[k,p[k]])));
export const motionFbxInput=({fbxSha256,label,posePreset,presetId})=>({fbxSha256,label,posePreset,presetId});
export const motionFbxRef=p=>'canonical-files/binari/motion-presets/presets/'+p.presetId+'.json';
export const motionFbxId=oid=>'workflow.task.'+hash(JSON.stringify([oid,motionFbxKey]));
export function validateMotionFbx(p,projectId='binari'){
 const fail=()=>{throw Error('NGS_MOTION_PRESET_FBX_INVALID');};
 if(!p||typeof p!=='object'||Array.isArray(p)||Object.keys(p).sort().join(',')!==fields.join(',')||
    projectId!=='binari'||p.projectId!==projectId||p.schemaVersion!==motionFbxSchema||
    typeof p.presetId!=='string'||!/^[a-z][a-z0-9-]{1,63}$/.test(p.presetId)||['meta','assets','presets'].includes(p.presetId)||
    !motionFbxPoses.includes(p.posePreset)||typeof p.label!=='string'||p.label.trim()!==p.label||
    [...p.label].length<1||[...p.label].length>120||/[\p{Cc}\p{Cs}\p{Zl}\p{Zp}]/u.test(p.label)||
    typeof p.fbxSha256!=='string'||!/^[a-f0-9]{64}$/.test(p.fbxSha256)||typeof p.fbxBase64!=='string'||
    p.fbxBase64.length>maxFbxBytes*4/3)fail();
 const raw=Buffer.from(p.fbxBase64,'base64'),head=raw.subarray(0,128);
 if(raw.length<27||raw.length>maxFbxBytes||raw.toString('base64')!==p.fbxBase64||hash(raw)!==p.fbxSha256||
    !head.subarray(0,23).equals(Buffer.from('Kaydara FBX Binary  \0\x1a\0','latin1')))fail();
 return canonicalMotionFbx(p);
}
export function buildMotionFbxTask(oid,p){
 return {id:motionFbxId(oid),key:motionFbxKey,type:motionFbxType,workerType:'file',dependsOn:null,input:motionFbxInput(p)};
}
