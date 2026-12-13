import {designType} from './npc-design-contract.mjs';
import {storyTypes,storyPds} from './story-contract.mjs';
import {actorTypes,actorPds} from './actor-contract.mjs';
import {redrawType,redrawPds} from "./npc-spritesheet-redraw.mjs";
import {titleType,titlePds} from './title-contract.mjs';
import {fileUpdateType,fileUpdatePds} from './file-update-envelope.mjs';
import {assemblyTypes,assemblyPds} from './assembly-contract.mjs';
import {validCinematicSequenceTitle,validCinematicPlayback,extraCinematicRequests,cinematicSourceType,backgroundPixelType,backgroundVisionType,backgroundAnimationType,cinematicArchiveType,propAnimationRemoveType,uiAssetTypes,uiAssetImportType} from './cinematic-envelope.mjs';
import {mapTypes,mapPds} from './map-contract.mjs';
import {createHash} from 'node:crypto';
import {canonical} from './envelope.mjs';

export async function readCinematicPublication({officialRequestId,family,group}){
 const route=family==='cinematic-sequence'?'workflow-sequence':family==='cinematic-playback'?'workflow-playback':'workflow';
 const path=family===designType?'/v1/npcs/ownership/workflow-design':family===redrawType?redrawPds:family==='npc.animation.spritesheet.upscale'?'/v1/npcs/ownership/workflow-spritesheet-upscale':family==='npc.animation.spritesheet'?'/v1/npcs/ownership/workflow-spritesheet':family==='npc.animation.i2v'?'/v1/npcs/ownership/workflow-i2v':family===fileUpdateType?fileUpdatePds:family===titleType?titlePds:storyTypes.includes(family)?storyPds:actorTypes.includes(family)?actorPds:assemblyTypes.includes(family)?assemblyPds:mapTypes.includes(family)?mapPds:family===backgroundAnimationType?'/v1/cinematics/ownership/workflow-sequence':Object.hasOwn(extraCinematicRequests,family)?extraCinematicRequests[family].route:'/v1/cinematics/ownership/'+route;
 const r=await fetch('http://127.0.0.1:8030'+path+'/result',{
  method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(family===backgroundAnimationType?{officialRequestId,group}:{officialRequestId}),
  signal:AbortSignal.timeout(family===backgroundAnimationType||['npc.animation.spritesheet','cinematic.sequence.upscale','background.animation.upscale'].includes(family)?20_000:5000),redirect:'error',cache:'no-store',
 });
 if(r.status!==200||!/^application\/json(?:;|$)/iu.test(r.headers.get('content-type')??'')){
  await r.body?.cancel();throw Error('CINEMATIC_READBACK_UNAVAILABLE');
 }
 let size=0;const chunks=[];
 for await(const chunk of r.body){
  size+=chunk.length;if(size>64*1024)throw Error('CINEMATIC_READBACK_LIMIT');chunks.push(chunk);
 }
 return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(Buffer.concat(chunks,size)));
}

export function verifyCinematicReadback(candidate,value){
 return value&&Object.keys(value).sort().join(',')==='manifest,ok,resultRef'&&value.ok===true&&
  value.resultRef===candidate.resultRef&&verifyCinematicManifest(candidate,value.manifest);
}
function verifyCinematicManifest(candidate,m){
 return m&&Object.keys(m).sort().join(',')==='bytes,fps,frameCount,height,mimeType,officialRequestId,projectId,schemaVersion,sha256,sourceSha256,width'&&
  m.schemaVersion==='ngs.cinematic-result.v1'&&m.projectId==='binari'&&m.officialRequestId===candidate.officialRequestId&&
  m.sourceSha256===candidate.sourceSha256&&typeof m.sha256==='string'&&m.sha256.length===64&&/^[a-f0-9]{64}$/u.test(m.sha256)&&
  m.mimeType==='video/mp4'&&m.fps===24&&m.frameCount===45&&Number.isSafeInteger(m.bytes)&&m.bytes>0&&m.bytes<=8*1024*1024&&
  [m.width,m.height].every(n=>Number.isSafeInteger(n)&&n>=128&&n<=512&&n%32===0);
}

export function verifyCinematicSequenceReadback(candidate,value){
 if(!value||Object.keys(value).sort().join(',')!=='manifest,ok,resultRef'||value.ok!==true||value.resultRef!==candidate.resultRef)return false;
 const m=value.manifest;
 const upscale=Object.hasOwn(m??{},'upscale');
 const short=!!candidate.group&&candidate.playback?.durationFrames===17&&candidate.playback?.speedCurve?.[0]?.rate===1;
 const compact=!!candidate.group&&candidate.playback?.durationFrames===84&&candidate.playback?.speedCurve?.[0]?.rate===1/6;
 const derived=!candidate.group&&Boolean(candidate.sequenceId);
 const count=short?17:compact?8:derived?m?.frameCount:candidate.frameCount??(candidate.native81?81:45),
  fps=short?16:derived?m?.masterFps:candidate.fps??(candidate.native81?16:24),reduced=(short||compact)&&candidate.group.variant==='pixel';
 const final=m?.upscale?.finalGeometry,qhd=final!==undefined;
 if(qhd&&(!(short||compact)||candidate.sequenceId||Object.keys(final??{}).sort().join(',')!=='height,method,width'||
    final.method!=='uniform-resize-v1'||final.width!==2560||final.height!==1440||
    m.width!==2560||m.height!==1440||m.upscale.sourceWidth!==512||m.upscale.sourceHeight!==288))return false;
 if((short||compact||candidate.sequenceId)&&!upscale)return false;
 if(upscale){
  const u=m.upscale;
  if(!(candidate.group||candidate.sequenceId)||!u||
   Object.keys(u).filter(k=>k!=='pixelCorrection'&&k!=='finalGeometry').sort().join(',')!==(candidate.sequenceId?'model,scale,sourceHeight,sourceSequenceId,sourceWidth':'model,scale,sourceHeight,sourceWidth')||
   (candidate.sequenceId&&u.sourceSequenceId!==candidate.sequenceId)||
   u.model!=='seedvr2-7b-fp16'||u.scale!==2||
   ![u.sourceWidth,u.sourceHeight].every(n=>Number.isInteger(n)&&n>=128&&n<=512&&n%32===0)||
   (!qhd&&(m.width!==u.sourceWidth*(reduced?1:2)||m.height!==u.sourceHeight*(reduced?1:2))))return false;
  if(Object.hasOwn(u,'pixelCorrection')){
   const c=u.pixelCorrection,h=c?.upscaledFramesSha256;
   if(candidate.group?.variant!=='pixel'||!c||Object.keys(c).sort().join(',')!==(reduced?'downscale,method,upscaledFramesSha256':'method,upscaledFramesSha256')||
    (reduced&&c.downscale!==2)||c.method!=='reference-palette-v1'||typeof h!=='string'||h.length!==64||!/^[a-f0-9]{64}$/u.test(h))return false;
  }else if(reduced)return false;
 }
 if(candidate.generation===undefined?Object.hasOwn(m??{},'generation'):!m?.generation||canonical(m.generation)!==canonical(candidate.generation))return false;
 const keys=Object.keys(m??{}).filter(k=>!['upscale','title','generation'].includes(k)).sort().join(',');
 if(candidate.group&&Object.hasOwn(m??{},'title')||candidate.title!==undefined&&m?.title!==candidate.title||
    Object.hasOwn(m??{},'title')&&(!validCinematicSequenceTitle(m.title)||!candidate.sequenceId&&candidate.title===undefined))return false;
 return m&&keys===(candidate.group?'frameCount,frames,group,height,masterFps,officialRequestId,playback,projectId,schemaVersion,sourceSha256,width':'frameCount,frames,height,masterFps,officialRequestId,playback,projectId,schemaVersion,sourceSha256,width')&&
  (!candidate.group||canonical(candidate.group)===canonical(m.group))&&
  m.schemaVersion==='ngs.cinematic-sequence-result.v1'&&m.projectId==='binari'&&m.officialRequestId===candidate.officialRequestId&&
  m.sourceSha256===candidate.sourceSha256&&m.frameCount===count&&m.masterFps===fps&&(!derived||[16,24].includes(fps)&&Number.isInteger(count)&&count>=17&&count<=81&&(count-1)%4===0)&&
  (upscale||[m.width,m.height].every(n=>Number.isSafeInteger(n)&&n>=128&&n<=512&&n%32===0))&&
  validCinematicPlayback(m.playback)&&canonical(m.playback)===canonical(candidate.playback)&&
  Array.isArray(m.frames)&&m.frames.length===count&&m.frames.every((f,i)=>f&&Object.keys(f).sort().join(',')==='bytes,index,sha256'&&
    f.index===i&&Number.isInteger(f.bytes)&&f.bytes>0&&f.bytes<=(qhd?16:4)*1024*1024&&typeof f.sha256==='string'&&
    f.sha256.length===64&&/^[a-f0-9]{64}$/u.test(f.sha256))&&m.frames.reduce((n,f)=>n+f.bytes,0)<=(upscale?128:64)*1024*1024;
}

export function verifyCinematicPlaybackReadback(candidate,value){
 if(!value||Object.keys(value).sort().join(',')!=='ok,resultRef,state'||value.ok!==true||value.resultRef!==candidate.resultRef)return false;
 const s=value.state;
 return s&&Object.keys(s).sort().join(',')==='playback,projectId,revision,schemaVersion,sequenceId'&&
  s.schemaVersion==='ngs.cinematic-playback-state.v1'&&s.projectId==='binari'&&s.sequenceId===candidate.sequenceId&&
  s.revision===candidate.expectedRevision+1&&validCinematicPlayback(s.playback)&&canonical(s.playback)===canonical(candidate.playback);
}

export function verifyExtraCinematicReadback(candidate,value){
 if(candidate.family==='background.animation.upscale'){
  const m=value?.manifest,u=m?.upscale,g=m?.group,short=candidate.playback?.durationFrames===17&&candidate.playback?.speedCurve?.[0]?.rate===1,
   count=short?17:candidate.playback?.durationFrames===84&&candidate.playback?.speedCurve?.[0]?.rate===1/6?8:45;
  return value?.ok===true&&value.resultRef===candidate.resultRef&&m?.schemaVersion==='ngs.cinematic-sequence-result.v1'&&m.projectId==='binari'&&
   m.officialRequestId===candidate.officialRequestId&&m.sourceSha256===candidate.sourceSha256&&
   g?.requestId===candidate.officialRequestId&&['normal','cinematic','spiritual','pixel'].includes(g.variant)&&/^[a-f0-9]{64}$/u.test(g.backgroundSha256)&&
   u?.model==='seedvr2-7b-fp16'&&u.scale===2&&u.sourceSequenceId===candidate.sequenceId&&
   Number.isInteger(m.width)&&Number.isInteger(m.height)&&m.width>0&&m.width<=5120&&m.width*9===m.height*16&&
   m.width===2*u.sourceWidth&&m.height===2*u.sourceHeight&&m.masterFps===(short?16:24)&&m.frameCount===count&&
   canonical(m.playback)===canonical(candidate.playback)&&Array.isArray(m.frames)&&m.frames.length===count&&
   m.frames.every((f,i)=>f?.index===i&&Number.isInteger(f.bytes)&&f.bytes>0&&f.bytes<=16*1024*1024&&/^[a-f0-9]{64}$/u.test(f.sha256));
 }
 if(candidate.family==='cinematic.sequence.upscale')return verifyCinematicSequenceReadback(candidate,value);
 if(!value||value.ok!==true||value.resultRef!==candidate.resultRef)return false;
 const keys=Object.keys(value).sort().join(',');
 if(uiAssetTypes.includes(candidate.family)||candidate.family===uiAssetImportType){
  const m=value.manifest,manual=candidate.family===uiAssetImportType,h=v=>typeof v==='string'&&/^[a-f0-9]{64}$/u.test(v);
  return keys==='manifest,ok,resultRef'&&m&&Object.keys(m).sort().join(',')==='bytes,designSha256,height,kind,officialRequestId,origin,projectId,schemaVersion,sha256,title,width'&&
   candidate.resultRef===`binari/ui/assets/${candidate.officialRequestId}/manifest.json`&&m.schemaVersion==='ngs.ui-asset-result.v1'&&m.projectId==='binari'&&
   m.officialRequestId===candidate.officialRequestId&&m.kind===candidate.kind&&m.title===candidate.title&&h(m.sha256)&&
   Number.isInteger(m.bytes)&&m.bytes>0&&m.bytes<=8*1024*1024&&[m.width,m.height].every(n=>Number.isInteger(n)&&n>=1&&n<=4096)&&
   (manual?m.origin==='manual'&&m.designSha256===null&&m.sha256===candidate.sha256:m.origin==='imagegen'&&h(m.designSha256));
 }

 if(candidate.family===backgroundVisionType){
  const m=value.manifest,derived='request.official.'+createHash('sha256').update(canonical([candidate.officialRequestId,'background_spiritual'])).digest('hex');
  return keys==='manifest,ok,resultRef'&&m&&m.schemaVersion==='ngs.background-source-result.v2'&&m.projectId==='binari'&&
   m.variant==='spiritual'&&m.officialRequestId===derived&&m.parentRequestId===candidate.officialRequestId&&
   m.title===candidate.title+' · 영적 시야'&&/^[a-f0-9]{64}$/u.test(m.sha256)&&/^[a-f0-9]{64}$/u.test(m.sourceSha256)&&
   m.sha256!==m.sourceSha256&&m.width===2560&&m.height===1440&&Number.isInteger(m.bytes)&&m.bytes>0&&m.bytes<=16*1024*1024&&
   value.resultRef==='binari/cinematics/backgrounds/'+m.sha256+'.json';
 }
 if([cinematicSourceType,'cinematic.source.crop',backgroundPixelType].includes(candidate.family)){
  const pixel=candidate.family===backgroundPixelType,background=pixel;
  const m=value.manifest;
  const v2=pixel&&candidate.schemaVersion==='ngs.background-pixel-workflow.v2';
  return keys==='manifest,ok,resultRef'&&m&&
   Object.keys(m).sort().join(',')===(v2?'bytes,height,officialRequestId,parentRequestId,projectId,schemaVersion,sha256,sourceSha256,title,variant,width':
    'bytes,height,officialRequestId,projectId,schemaVersion,sha256,'+(Object.hasOwn(m,'storyDirection')?'storyDirection,storyOwnerId,':'')+'title,width')&&
   (!Object.hasOwn(m,'storyDirection')||candidate.family===cinematicSourceType&&m.storyDirection&&
    /^request\.official\.[a-f0-9]{64}$/u.test(m.storyOwnerId)&&m.storyOwnerId!==m.storyDirection.storyId&&
    /^request\.official\.[a-f0-9]{64}$/u.test(m.storyDirection.storyId)&&Number.isSafeInteger(m.storyDirection.revision)&&m.storyDirection.revision>=1&&
    Array.isArray(m.storyDirection.beatIds)&&m.storyDirection.beatIds.length===1&&/^[a-z][a-z0-9_-]{0,63}$/u.test(m.storyDirection.beatIds[0])&&
    canonical(m.storyDirection)===canonical(candidate.references?.story??null))&&
   (!v2||m.variant==='pixel'&&m.parentRequestId===candidate.officialRequestId&&/^[a-f0-9]{64}$/u.test(m.sourceSha256)&&m.sourceSha256!==m.sha256)&&
   m.schemaVersion===(v2?'ngs.background-source-result.v2':background?'ngs.background-source-result.v1':'ngs.cinematic-source-result.v1')&&m.projectId==='binari'&&m.officialRequestId===candidate.officialRequestId&&
   (pixel?m.title===candidate.title+' · 픽셀 보정':m.title===candidate.title)&&(background?(m.width===1536&&m.height===1024||m.width===2560&&m.height===1440):[m.width,m.height].every(x=>Number.isInteger(x)&&x>=1&&x<=4096)&&m.width*m.height<=8388608)&&Number.isInteger(m.bytes)&&m.bytes>0&&m.bytes<=(background&&m.width===2560&&m.height===1440?16:8)*1024*1024&&
   (candidate.family!=='cinematic.source.crop'||(m.width===candidate.right-candidate.left&&m.height===candidate.bottom-candidate.top&&m.sha256!==candidate.sourceSha256))&&
   typeof m.sha256==='string'&&m.sha256.length===64&&/^[a-f0-9]{64}$/u.test(m.sha256)&&
   (m.storyDirection?[`binari/stories/${m.storyOwnerId}/directions/${m.officialRequestId}/metadata.json`,`binari/stories/directions/${m.officialRequestId}/metadata.json`].includes(candidate.resultRef):candidate.resultRef===
    'binari/cinematics/'+(background?'backgrounds':'sources')+'/'+m.sha256+'.json');
 }
 if(candidate.family===cinematicArchiveType)return keys==='ok,resultRef,sequenceIds'&&
    Array.isArray(value.sequenceIds)&&canonical(value.sequenceIds)===canonical(candidate.sequenceIds);
 if(candidate.family===propAnimationRemoveType)return keys==='motionIds,ok,propId,resultRef,revision'&&
    value.propId===candidate.propId&&value.revision===candidate.source.revision+1&&Array.isArray(value.motionIds)&&
    canonical(value.motionIds)===canonical(candidate.motionIds);
 return false;
}
