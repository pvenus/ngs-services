const sceneTriggerKey=v=>typeof v==='string'&&/^[A-Za-z0-9_.-]{1,160}$/u.test(v)&&v!=='.'&&v!=='..';
function validSceneTransitionTrigger(t){
 if(t?.type==='prop-button')return mapFields(t,['type','slotId'])&&sceneTriggerKey(t.slotId);
 if(t?.type==='prop-state')return mapFields(t,['type','propId','state'])&&sceneTriggerKey(t.propId)&&sceneTriggerKey(t.state);
 if(t?.type==='puzzle-signal')return mapFields(t,['type','puzzleId','signal'])&&sceneTriggerKey(t.puzzleId)&&sceneTriggerKey(t.signal);
 return t?.type==='dialogue-complete'&&mapFields(t,['type']);
}
const validSceneTransitionShape=e=>mapFields(e,['from','to'])||
 (mapFields(e,['from','to','trigger'])&&validSceneTransitionTrigger(e.trigger));
import {isSpatialPuzzleTarget,spatialPuzzleRef,validSpatialPuzzles} from './spatial-puzzle-contract.mjs';
import {ritualAssemblyTarget,ritualAssemblyRef,validRitualAssembly} from './ritual-assembly-contract.mjs';
import {mapStartRoot,mapStartRef,mapStartTarget,mapStartExpected,validMapStartContent,mapPortalTarget,mapPortalRef,validMapPortalContent,mapPresentationTarget,mapPresentationRef,validMapPresentation} from './map-start-contract.mjs';
import {titleUpdateRoot,titleRef,validTitleMeta} from './title-contract.mjs';
import {validAssemblyContent,assemblyRef} from './assembly-contract.mjs';
import {mapFields, mapCanonical, mapText, officialId, validMapGraph} from './map-contract.mjs';

export const fileUpdateType='file.update',fileUpdateSchema='ngs.file-update.v1';
export const fileUpdateTaskKey='file_update',fileUpdatePds='/v1/storage/workflow-file-update';
export const assemblyUpdateRoot='canonical-files/binari/assemblies';
export const mapUpdateRoot='canonical-files/binari/maps';
export const spriteUpdateRoot='canonical-files/binari/npcs';
export const spriteTargetPattern='^(?:npc|character)\\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}/spritesheets/request\\.official\\.[a-f0-9]{64}/(?:n|ne|e|se|s|sw|w|nw)/(?:quarter|pixel|source)/frames/(?:raw|pixel)-(?:[0-9]|1[0-5])\\.png$';
export const spriteBatchTargetId=v=>typeof v==='string'&&new RegExp(spriteTargetPattern.slice(0,spriteTargetPattern.indexOf('/frames/'))+'/frames$','u').test(v);
export const spriteTargetId=v=>spriteBatchTargetId(v)||typeof v==='string'&&new RegExp(spriteTargetPattern,'u').test(v)&&(/\/pixel\/frames\/pixel-/.test(v)||/\/(?:quarter|source)\/frames\/raw-/.test(v));
export const spriteUpdateContent=p=>mapFields(p,['sha256','x','y'])&&typeof p.sha256==='string'&&/^[a-f0-9]{64}$/u.test(p.sha256)&&
 Number.isInteger(p.x)&&Math.abs(p.x)<=1024&&Number.isInteger(p.y)&&Math.abs(p.y)<=1024&&Boolean(p.x||p.y);
const spriteScale=v=>Number.isInteger(v)&&v>=25&&v<=400;
const spriteTransformFields=f=>mapFields(f,['index','x','y'])||
 (mapFields(f,['index','x','y','scaleX','scaleY'])&&spriteScale(f.scaleX)&&spriteScale(f.scaleY));
const spriteBatchContent=p=>mapFields(p,['basis','frames'])&&Array.isArray(p.basis)&&p.basis.length>=1&&p.basis.length<=16&&
 p.basis.every(h=>typeof h==='string'&&/^[a-f0-9]{64}$/u.test(h))&&Array.isArray(p.frames)&&p.frames.length>=1&&p.frames.length<=p.basis.length&&
 p.frames.every(f=>spriteTransformFields(f)&&Number.isInteger(f.index)&&0<=f.index&&f.index<p.basis.length&&
  Number.isInteger(f.x)&&Math.abs(f.x)<=1024&&Number.isInteger(f.y)&&Math.abs(f.y)<=1024)&&
 new Set(p.frames.map(f=>f.index)).size===p.frames.length&&
 (p.frames.length!==p.basis.length||p.frames.some((f,i)=>f.index!==i||f.x||f.y||(f.scaleX??100)!==100||(f.scaleY??100)!==100));
const pin=p=>mapFields(p,['revision','officialRequestId'])&&Number.isSafeInteger(p.revision)&&
 p.revision>=1&&p.revision<Number.MAX_SAFE_INTEGER&&officialId(p.officialRequestId);

export const backgroundPlacementRoot='canonical-files/binari/background-layers';
const placementIds=['sky','distant-scenery','whole-ground','scene-props','left-foreground-props','right-foreground-props'];
const placementBundle=v=>typeof v==='string'&&v.length===82&&/^background\.layers\.[a-f0-9]{64}$/u.test(v);
const placementCoordinate=v=>Number.isInteger(v)&&Math.abs(v)<=16384;
const placementAssetFields=['id','sourceBundleId','sha256','x','y','scale','visible'];
const placementAsset=a=>mapFields(a,placementAssetFields)||
 mapFields(a,[...placementAssetFields,'heightBand'])&&typeof a.id==='string'&&a.id.endsWith('-props')&&a.heightBand&&typeof a.heightBand==='object'&&(!Object.hasOwn(a.heightBand,'angle')||Number.isSafeInteger(a.heightBand.angle)&&Math.abs(a.heightBand.angle)<=180)&&(mapFields(a.heightBand,['start','end',...('angle' in a.heightBand?['angle']:[])])||mapFields(a.heightBand,['start','end','left','right',...('angle' in a.heightBand?['angle']:[])])&&
 Number.isSafeInteger(a.heightBand.left)&&Number.isSafeInteger(a.heightBand.right)&&0<=a.heightBand.left&&a.heightBand.left<a.heightBand.right&&a.heightBand.right<=5120)&&
 Number.isSafeInteger(a.heightBand.start)&&Number.isSafeInteger(a.heightBand.end)&&a.heightBand.start>=0&&
 a.heightBand.start<a.heightBand.end&&a.heightBand.end<=2880;
const placementCollisionOverrides=v=>mapFields(v,['clearances','extra'])&&[v.clearances,v.extra].every(list=>Array.isArray(list)&&list.length<=16&&
 Array.from(list).every(r=>(mapFields(r,['x','y','width','height'])||
 mapFields(r,['x','y','width','height','angle'])&&r.angle>=-180&&r.angle<=180)&&Object.values(r).every(Number.isSafeInteger)&&
 r.x>=0&&r.y>=0&&r.width>0&&r.height>0&&r.x+r.width<=2560&&r.y+r.height<=1440));
const placementPerspective=v=>mapFields(v,['start','end'])&&['start','end'].every(k=>mapFields(v[k],['height','scale'])&&
 Number.isInteger(v[k].height)&&v[k].height>=0&&v[k].height<=1440&&
 Number.isInteger(v[k].scale)&&v[k].scale>=1&&v[k].scale<=400)&&v.start.height!==v.end.height;
export const validBackgroundPlacement=(p,id)=>mapFields(p,['canvas','assets',...(p?.collisionOverrides!==undefined?['collisionOverrides']:[]),...(p?.actorPerspective!==undefined?['actorPerspective']:[]),...(p?.hillZones!==undefined?['hillZones']:[])])&&
 (p.collisionOverrides===undefined||placementCollisionOverrides(p.collisionOverrides))&&
 (p.hillZones===undefined||mapFields(p.hillZones,['left','right'])&&placementCollisionOverrides({clearances:p.hillZones.left,extra:p.hillZones.right}))&&
 (p.actorPerspective===undefined||placementPerspective(p.actorPerspective))&&mapFields(p.canvas,['width','height'])&&
 p.canvas.width===2560&&p.canvas.height===1440&&Array.isArray(p.assets)&&p.assets.length===placementIds.length&&
 new Set(Array.from(p.assets,a=>a?.id)).size===placementIds.length&&Array.from(p.assets).every(a=>
  placementAsset(a)&&placementIds.includes(a.id)&&
  placementBundle(a.sourceBundleId)&&a.sourceBundleId===id&&
  typeof a.sha256==='string'&&a.sha256.length===64&&/^[a-f0-9]{64}$/u.test(a.sha256)&&
  placementCoordinate(a.x)&&placementCoordinate(a.y)&&Number.isInteger(a.scale)&&a.scale>=1&&a.scale<=400&&typeof a.visible==='boolean');
export const backgroundPlacementRef=(id,revision)=>'binari/background-layers/'+id+'/placement.json';

// Adapters own content validation. Never accept arbitrary filesystem paths or partial patches.
const targets=Object.freeze({
 [mapStartRoot]:{id:id=>[mapStartTarget,mapPortalTarget,mapPresentationTarget].includes(id),content:(v,id)=>id===mapPresentationTarget?validMapPresentation(v):id===mapPortalTarget?validMapPortalContent(v):validMapStartContent(v),ref:id=>id===mapPresentationTarget?mapPresentationRef:id===mapPortalTarget?mapPortalRef:mapStartRef},
 ['canonical-files/binari/cinematics/map-start']:{id:id=>id===ritualAssemblyTarget||isSpatialPuzzleTarget(id),content:(v,id)=>isSpatialPuzzleTarget(id)?validSpatialPuzzles(v,id):Boolean(v?.production&&validRitualAssembly(v)),ref:id=>isSpatialPuzzleTarget(id)?spatialPuzzleRef(id):ritualAssemblyRef},
 [backgroundPlacementRoot]:{id:placementBundle,content:validBackgroundPlacement,ref:backgroundPlacementRef},
 [spriteUpdateRoot]:{id:spriteTargetId,content:(c,path)=>spriteBatchTargetId(path)?spriteBatchContent(c):spriteUpdateContent(c),ref:id=>'binari/npcs/'+id},
 [titleUpdateRoot]:{id:officialId,content:validTitleMeta,ref:titleRef},
 [assemblyUpdateRoot]:{id:officialId,content:validAssemblyContent,ref:assemblyRef},
 [mapUpdateRoot]:{
  id:officialId, content:validMapGraph,
  ref:(id,revision)=>'binari/maps/'+id+'/'+revision+'.json',
 },
});
export const sceneAssemblyKind='scene-graph', sceneAssemblySchema='ngs.scene-assembly';
const stateId=v=>typeof v==='string'&&/^state-[a-f0-9-]{36}$/u.test(v);
export const sceneAssemblyId=v=>typeof v==='string'&&/^assembly\.scene\.[a-f0-9]{64}$/u.test(v);
export const sceneAssemblyFromRequest=oid=>officialId(oid)?'assembly.scene.'+oid.slice(-64):null;
const coordinate=v=>Number.isSafeInteger(v)&&Math.abs(v)<=1_000_000;
const playerFrameId=v=>typeof v==='string'&&v.length===44&&/^actor-frame-[a-f0-9]{32}$/u.test(v);
const stagingKeys=s=>['movementLocked','onEnterActions','playerActorId','playerActorFrameId'].filter(k=>Object.hasOwn(s??{},k));
const validSceneStaging=s=>(!Object.hasOwn(s,'playerActorId')||officialId(s.playerActorId))&&
 (!Object.hasOwn(s,'playerActorFrameId')||playerFrameId(s.playerActorFrameId))&&
 (!Object.hasOwn(s,'movementLocked')||typeof s.movementLocked==='boolean')&&
 (!Object.hasOwn(s,'onEnterActions')||Array.isArray(s.onEnterActions)&&s.onEnterActions.length<=12&&s.onEnterActions.every(a=>{
  if(a?.type==='align'||a?.type==='dialogue')return mapFields(a,['type']);
  const walk=a?.type==='walk';
  return (walk||a?.type==='fadeOut'||a?.type==='fadeIn')&&mapFields(a,walk?['type','durationMs','direction']:['type','durationMs'])&&
   Number.isInteger(a.durationMs)&&a.durationMs>=10&&a.durationMs<=30000&&(!walk||mapArrivalDirections.includes(a.direction));
 }));
export function validSceneAssemblyLayout(v){
 if(!mapFields(v,['title','initialStateId','states','transitions','references'])||!mapText(v.title,100)||!v.title.isWellFormed()||
    !Array.isArray(v.states)||v.states.length>80||!Array.isArray(v.transitions)||v.transitions.length>240||
    !v.states.every(s=>mapFields(s,['id','title','x','y',...(Object.hasOwn(s??{},'parentId')?['parentId']:[]),
      ...['entryStateId','exitStateId'].filter(k=>Object.hasOwn(s??{},k)),...stagingKeys(s)])&&validSceneStaging(s)&&stateId(s.id)&&mapText(s.title,80)&&s.title.isWellFormed()&&coordinate(s.x)&&coordinate(s.y)))return false;
 const byId=new Map(v.states.map(s=>[s.id,s])),ids=new Set(byId.keys()),edges=new Set();
 for(const s of v.states){
  const endpointKeys=['entryStateId','exitStateId'].filter(k=>Object.hasOwn(s,k));
  if(Object.hasOwn(s,'parentId')){
   if(!stateId(s.parentId)||!ids.has(s.parentId)||Object.hasOwn(byId.get(s.parentId),'parentId')||endpointKeys.length)return false;
  }else if(endpointKeys.some(k=>!stateId(s[k])||byId.get(s[k])?.parentId!==s.id))return false;
 }
 if(!Array.isArray(v.references)||v.references.length>240||!v.references.every(r=>
    mapFields(r,['stateId','kind','id'])&&ids.has(r.stateId)&&['scene','prop','cinematic','map','warp'].includes(r.kind)&&
    typeof r.id==='string'&&/^[A-Za-z0-9][A-Za-z0-9._:-]{0,239}$/u.test(r.id)))return false;
 if(new Set(v.references.map(r=>[r.stateId,r.kind,r.id].join('|'))).size!==v.references.length)return false;
 return ids.size===v.states.length&&(ids.size?ids.has(v.initialStateId)&&!byId.get(v.initialStateId).parentId:v.initialStateId===null)&&v.transitions.every(e=>{
  if(!validSceneTransitionShape(e)||!ids.has(e.from)||!ids.has(e.to)||e.from===e.to||byId.get(e.from).parentId!==byId.get(e.to).parentId)return false;
  const key=e.from+':'+e.to;
  if(edges.has(key))return false;
  edges.add(key);return true;
 });
}
// Decode the nested wire shape to a graph for common ID/coordinate/reference checks.
function validSceneDialogueBindings(bindings,states){
 if(!Array.isArray(bindings)||bindings.length>80)return false;
 const ids=new Set(states.map(s=>s.id)),seen=new Set();
 let total=0;
 return bindings.every(b=>{
  if(!mapFields(b,['id','stateId','trigger','presentation','lines'])||b.id!=='dialogue-'+b.stateId||!ids.has(b.stateId)||seen.has(b.stateId)||
     b.trigger!=='onEnter'||!['portrait','billboard'].includes(b.presentation)||
     !Array.isArray(b.lines)||!b.lines.length||(total+=b.lines.length)>240)return false;
  seen.add(b.stateId);
  return b.lines.every(l=>mapFields(l,['dialogueId','revision','officialRequestId','lineId'])&&
   officialId(l.dialogueId)&&pin({revision:l.revision,officialRequestId:l.officialRequestId})&&
   typeof l.lineId==='string'&&/^(?:line-[1-9][0-9]{0,4}|beat-[a-z][a-z0-9_-]{0,63})$/u.test(l.lineId));
 });
}
function validSceneActorBindings(rows){
 if(!Array.isArray(rows)||rows.length>80)return false;
 const speakers=new Set();let total=0;
 return rows.every(row=>{
  if(!mapFields(row,['speaker','characterId','portraits'])||!mapText(row.speaker,60)||!row.speaker.isWellFormed()||
     speakers.has(row.speaker)||!officialId(row.characterId)||!Array.isArray(row.portraits)||(total+=row.portraits.length)>240)return false;
  speakers.add(row.speaker);
  const moods=new Set();
  return row.portraits.every(p=>{
   if(!mapFields(p,['emotion','npcId','media','sha256'])||!mapText(p.emotion,80)||!p.emotion.isWellFormed()||moods.has(p.emotion)||
      typeof p.npcId!=='string'||!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/u.test(p.npcId)||
      typeof p.media!=='string'||!/^(?:(?:portrait|named-portrait|portrait-production)(?:\/[A-Za-z0-9][A-Za-z0-9_-]{0,63}){1,4}|design\/(?:original|variant\/(?:cutout|variant)-[a-f0-9]{64}))$/u.test(p.media)||
      typeof p.sha256!=='string'||!(/^[a-f0-9]{64}$/u.test(p.sha256)))return false;
   moods.add(p.emotion);return true;
  });
 });
}
const sceneLayerId=v=>typeof v==='string'&&/^background\.layers\.[a-f0-9]{64}$/u.test(v);
const sceneMapId=v=>typeof v==='string'&&/^map\.instance\.[a-f0-9]{64}$/u.test(v);
const sceneMapReferenceField=logical=>logical?'mapId':'backgroundId';
const sceneMapReferenceId=logical=>logical?sceneMapId:sceneLayerId;
const sceneBackgroundFields=['backgroundId','bundleId','sourceSha256','placementRevision','placementOfficialRequestId'];
const validSceneBackground=row=>sceneLayerId(row.backgroundId)&&sceneLayerId(row.bundleId)&&row.backgroundId!==row.bundleId&&
 typeof row.sourceSha256==='string'&&/^[a-f0-9]{64}$/u.test(row.sourceSha256)&&
 pin({revision:row.placementRevision,officialRequestId:row.placementOfficialRequestId});
function validSceneMapDefinitions(rows){
 if(!Array.isArray(rows)||rows.length>80)return false;
 const seen=new Set();
 return rows.every(row=>{
  if(!mapFields(row,['id','title','background'])||!sceneMapId(row.id)||seen.has(row.id)||
     !mapText(row.title,80)||!row.title.isWellFormed()||!mapFields(row.background,sceneBackgroundFields)||!validSceneBackground(row.background))return false;
  seen.add(row.id);return true;
 });
}
function validSceneMapBindings(rows,states,logical){
 if(!Array.isArray(rows)||rows.length>80)return false;
 const ids=new Set(states.map(s=>s.id)),seen=new Set(),fields=['stateId',...(logical?['mapId']:sceneBackgroundFields)];
 return rows.every(row=>{
  if(!mapFields(row,fields)||!ids.has(row.stateId)||seen.has(row.stateId)||
     !(logical?sceneMapId(row.mapId):validSceneBackground(row)))return false;
  seen.add(row.stateId);return true;
 });
}
const warpFadeFields=row=>Object.hasOwn(row??{},'fade')?['fade']:[];
const validWarpFade=row=>!Object.hasOwn(row,'fade')||mapFields(row.fade,['outMs','inMs'])&&
 ['outMs','inMs'].every(k=>Number.isInteger(row.fade[k])&&row.fade[k]>=0&&row.fade[k]<=30000);
const mapArrivalKinds=['start','travel'];
const mapArrivalDirections=['n','ne','e','se','s','sw','w','nw'];
function validSceneMapArrivals(rows,states,logical){
 const field=sceneMapReferenceField(logical),mapId=sceneMapReferenceId(logical);
 if(!Array.isArray(rows)||rows.length>80)return false;
 const slots=new Set(),ids=new Set(states.map(s=>s.id));
 return rows.every(row=>{
  if(!mapFields(row,['stateId',field,'kind','x','y','facing',...warpFadeFields(row)])||!validWarpFade(row)||
     row.kind==='start'&&Object.hasOwn(row,'fade')||!ids.has(row.stateId)||
     !mapId(row[field])||!mapArrivalKinds.includes(row.kind)||
     !mapArrivalDirections.includes(row.facing)||!['x','y'].every(k=>Number.isInteger(row[k])&&row[k]>=0&&row[k]<=1000))return false;
  const slot=row.stateId+'|'+row.kind;
  if(slots.has(slot))return false;
  slots.add(slot);return true;
 })&&rows.filter(p=>p.kind==='start').length<=1;
}
function validSceneMapWarps(rows,logical){
 if(!Array.isArray(rows)||rows.length>96)return false;
 const seen=new Set(),mapId=sceneMapReferenceId(logical);
 const point=p=>mapFields(p,['x','y'])&&['x','y'].every(k=>Number.isInteger(p[k])&&p[k]>=0&&p[k]<=1000);
 return rows.every(r=>{
  if(!mapFields(r,['id','from','to','point','arrival','range','facing',...warpFadeFields(r)])||!validWarpFade(r)||typeof r.id!=='string'||!/^portal-[a-z0-9]{1,32}$/u.test(r.id)||seen.has(r.id)||
   !mapId(r.from)||!mapId(r.to)||r.from===r.to||!point(r.point)||!point(r.arrival)||
   !Number.isInteger(r.range)||r.range<8||r.range>360||!mapArrivalDirections.includes(r.facing))return false;
  seen.add(r.id);return true;
 });
}
function validSceneMapObjects(value,edges,logical){
 const field=sceneMapReferenceField(logical),mapId=sceneMapReferenceId(logical);
 const xy=n=>Number.isInteger(n)&&n>=0&&n<=1000;
 const name=v=>typeof v==='string'&&v.trim()===v&&v.length>0&&v.length<=80;
 const id=(s,p)=>typeof s==='string'&&s.startsWith(p)&&/^[a-f0-9]{32}$/u.test(s.slice(p.length));
 const kinds={inspect:['interact','close'],switch:['interact'],puzzle:['complete']};
 const fields=['props','zones','events',...(Object.hasOwn(value??{},'stateWarps')?['stateWarps']:[])];
 if(!mapFields(value,fields)||!fields.every(k=>Array.isArray(value[k])&&value[k].length<=64))return false;
 const warpIds=new Set();
 for(const row of value.stateWarps??[]){
  const snap=Object.hasOwn(row??{},'snapFacing');
  if(!mapFields(row,['id',field,'title','x','y','endsStateId',...warpFadeFields(row),...(snap?['snapFacing']:[])])||
     !validWarpFade(row)||snap&&!mapArrivalDirections.includes(row.snapFacing)||!id(row.id,'state-warp-')||
     warpIds.has(row.id)||!mapId(row[field])||!name(row.title)||!xy(row.x)||!xy(row.y)||!stateId(row.endsStateId))return false;
  warpIds.add(row.id);
 }
 const sources=new Map(),keys=new Set(),endKeys=new Set();
 for(const row of value.props){
  const boundaries=['activationStateId','deactivationStateId'].filter(k=>Object.hasOwn(row??{},k));
  const ends=Object.hasOwn(row??{},'endSceneOn'),images=Object.hasOwn(row??{},'images');
  if(!mapFields(row,['id','propDocumentId',field,'title','x','y','behavior',...boundaries,...(ends?['endSceneOn']:[]),...(images?['images']:[]),...(Object.hasOwn(row??{},'heightMm')?['heightMm']:[]),...['collisionDisabled','collisionByState','scalePercent'].filter(k=>Object.hasOwn(row??{},k))])||
     Object.hasOwn(row,'scalePercent')&&(!Number.isInteger(row.scalePercent)||row.scalePercent<25||row.scalePercent>400)||
     Object.hasOwn(row,'collisionByState')&&(!row.collisionByState||typeof row.collisionByState!=='object'||Array.isArray(row.collisionByState)||
      !Object.keys(row.collisionByState).length||!Object.entries(row.collisionByState).every(([k,v])=>['start','complete'].includes(k)&&typeof v==='boolean'))||
     Object.hasOwn(row,'collisionDisabled')&&typeof row.collisionDisabled!=='boolean'||
     Object.hasOwn(row,'heightMm')&&(!Number.isInteger(row.heightMm)||row.heightMm<0||row.heightMm>10000)||
     !boundaries.every(k=>stateId(row[k]))||row.activationStateId&&row.activationStateId===row.deactivationStateId||!id(row.id,'prop-')||
     !officialId(row.propDocumentId)||!mapId(row[field])||!name(row.title)||!xy(row.x)||!xy(row.y)||!Object.hasOwn(kinds,row.behavior)||sources.has(row.id))return false;
  if(images){
   const slots=row.images;
   const validPin=p=>mapFields(p,['propId','revision','sha256','imageSha256'])&&
    typeof p.propId==='string'&&p.propId.length>=2&&p.propId.length<=80&&/^[a-z0-9]+(?:[-._][a-z0-9]+)*$/u.test(p.propId)&&
    Number.isSafeInteger(p.revision)&&p.revision>=1&&p.revision<Number.MAX_SAFE_INTEGER&&[p.sha256,p.imageSha256].every(x=>typeof x==='string'&&/^[a-f0-9]{64}$/u.test(x));
   if(!slots||typeof slots!=='object'||Array.isArray(slots)||!Object.keys(slots).length||
      !Object.entries(slots).every(([key,pin])=>['detail','start','complete','placement'].includes(key)&&validPin(pin)))return false;
  }
  if(ends){
   const trigger=row.endSceneOn;
   if(!mapFields(trigger,['stateId','when'])||!stateId(trigger.stateId)||!kinds[row.behavior].includes(trigger.when))return false;
   endKeys.add([row.id,trigger.stateId,trigger.when].join('|'));
  }
  sources.set(row.id,kinds[row.behavior]);
 }
 for(const row of value.zones){
  if(!mapFields(row,['id',field,'title','x','y','width','height'])||!id(row.id,'zone-')||!mapId(row[field])||
     !name(row.title)||!xy(row.x)||!xy(row.y)||!xy(row.width)||!xy(row.height)||row.width<1||row.height<1||
     row.x+row.width>1000||row.y+row.height>1000||sources.has(row.id))return false;
  sources.set(row.id,['enter']);
 }
 const edgeset=new Set(edges.map(e=>e.from+'|'+e.to));
 for(const row of value.events){
  if(!mapFields(row,['sourceId','from','to','when'])||!stateId(row.from)||!stateId(row.to)||!edgeset.has(row.from+'|'+row.to)||
     !sources.get(row.sourceId)?.includes(row.when))return false;
  const key=[row.sourceId,row.from,row.when].join('|');
  if(keys.has(key)||endKeys.has(key))return false;keys.add(key);
 }
 return true;
}
export function validSceneCinematicBindings(bindings,states){
 if(!Array.isArray(bindings)||bindings.length>32)return false;
 const ids=new Set(states.map(s=>s.id)),seen=new Set();
 const number=(v,lo,hi)=>Number.isInteger(v)&&v>=lo&&v<=hi;
 const sha=v=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
 for(const row of bindings){
  const optional=['bgm','effect'].filter(k=>Object.hasOwn(row??{},k));
  if(!mapFields(row,['stateId','fadeInMs','fadeOutMs','crossfadeMs','cuts','subtitles',...optional])||
     !ids.has(row.stateId)||seen.has(row.stateId)||
     !['fadeInMs','fadeOutMs','crossfadeMs'].every(k=>number(row[k],0,30000))||
     !Array.isArray(row.cuts)||row.cuts.length<1||row.cuts.length>12||
     !Array.isArray(row.subtitles)||row.subtitles.length>32)return false;
  seen.add(row.stateId);
  const cutIds=new Set();
  let total=0;
  for(const cut of row.cuts){
   if(!mapFields(cut,['directionId','sha256','durationMs','framing','pushPercent'])||
      !officialId(cut.directionId)||cutIds.has(cut.directionId)||!sha(cut.sha256)||
      !number(cut.durationMs,650,30000)||!['fit','cover-to-fit','push-in'].includes(cut.framing)||
      !number(cut.pushPercent,0,24))return false;
   cutIds.add(cut.directionId);total+=cut.durationMs;
  }
  if(row.fadeInMs>row.cuts[0].durationMs||row.fadeOutMs>row.cuts.at(-1).durationMs||
     row.fadeInMs+row.fadeOutMs>total||
     (row.cuts.length>1&&row.crossfadeMs>Math.min(...row.cuts.map(c=>c.durationMs))))return false;
  let previousEnd=0;
  for(const cue of row.subtitles){
   if(!mapFields(cue,['startMs','endMs','text'])||!number(cue.startMs,previousEnd,total)||
      !number(cue.endMs,cue.startMs+1,total)||typeof cue.text!=='string'||cue.text!==cue.text.trim()||
      !cue.text.length||cue.text.length>240||/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(cue.text))return false;
   previousEnd=cue.endMs;
  }
  if(optional.includes('bgm')){
   const b=row.bgm;
   if(!mapFields(b,['id','sha256','gainPercent','afterGainPercent','fadeInMs','fadeOutMs','loop','loopEndMs','loopBlendMs'])||
      !(officialId(b.id)||typeof b.id==='string'&&/^audio\.import\.[a-f0-9]{64}$/.test(b.id))||!sha(b.sha256)||
      !number(b.gainPercent,1,100)||!number(b.afterGainPercent,0,b.gainPercent)||
      !number(b.fadeInMs,0,10000)||!number(b.fadeOutMs,0,10000)||typeof b.loop!=='boolean'||
      !(b.loopEndMs===0&&b.loopBlendMs===0||b.loop&&Number.isSafeInteger(b.loopEndMs)&&
        number(b.loopBlendMs,50,3000)&&b.loopEndMs>4*b.loopBlendMs))return false;
  }
  if(optional.includes('effect')){
   const e=row.effect;
   if(!mapFields(e,['id','sha256','minGainPercent','maxGainPercent','cycleMs'])||!officialId(e.id)||!sha(e.sha256)||
      !number(e.minGainPercent,0,100)||!number(e.maxGainPercent,e.minGainPercent,100)||
      !number(e.cycleMs,250,15000))return false;
  }
 }
 return true;
}
// Playback semantics belong to the Unity compiler. Transport only admits bounded,
 // path-free JSON in these three authored collections.
export const scenePlaybackSchema='ngs.scene-playback.v1';
const playbackBudgets={actions:384,propRecipes:160,audioCues:160};
const playbackForbiddenKey=/^(?:__proto__|constructor|prototype|localFile|fileName|filename|(.*)(?:path|url|uri))$/iu;
const playbackKey=/^[A-Za-z_][A-Za-z0-9_.-]{0,63}$/u;
const playbackString=v=>v.length<=2048&&v.isWellFormed()&&
 !/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f/\\]/u.test(v)&&
 !/^(?:[a-z]:|(?:file|https?|ftps?|sftp|smb|data|blob|ipfs):|~(?:[.\s]|$))/iu.test(v.trim())&&
 !/(?:%(?:2f|5c)|\.(?:json|xml|asset|unity|bundle|png|jpe?g|svg|webp|gif|ogg|mp3|mp4|wav|m4a|mov|webm|zip|txt|csv|md|sh|ps1|bat|exe|dll|so|dylib)\s*$)/iu.test(v);
const playbackPlain=v=>v!==null&&typeof v==='object'&&!Array.isArray(v)&&
 (Object.getPrototypeOf(v)===Object.prototype||Object.getPrototypeOf(v)===null);
// Check the stateful indexed-button extension without interpreting legacy
// button actions or resolving asset references at the save boundary.
const puzzleAuthoredKey=x=>typeof x==='string'&&/^[A-Za-z0-9_.-]{1,160}$/u.test(x)&&x!=='.'&&x!=='..';
const puzzleButtonIndex=x=>Number.isInteger(x)&&x>=1&&x<=9999;
function validInspectionButtonStates(plan,inMarket=false){
 if(!Array.isArray(plan?.buttons))return true;
 return plan.buttons.every(row=>{
  if(!playbackPlain(row))return true;
  const a=row.action;
  if(!Object.hasOwn(row,'initialState')&&a?.type!=='set-button-state')return true;
  return inMarket&&puzzleButtonIndex(row.index)&&puzzleAuthoredKey(row.initialState)&&
   mapFields(a,['type','stateId'])&&a.type==='set-button-state'&&puzzleAuthoredKey(a.stateId)&&a.stateId!==row.initialState;
 });
}
function validMemoryButtonStates(params){
 const unlock=params?.stateBridge?.unlock, children=params?.props;
 return validInspectionButtonStates(params?.inspection,true)&&
  (!Array.isArray(children)||children.every(p=>validInspectionButtonStates(p?.inspection,true)))&&
  (!Object.hasOwn(unlock??{},'buttonState')||puzzleAuthoredKey(unlock.buttonState));
}
export function validScenePlayback(v){
 if(!mapFields(v,['schemaVersion',...Object.keys(playbackBudgets)])||v.schemaVersion!==scenePlaybackSchema)return false;
 let nodes=0;
 function value(x,depth){
  if(depth>14||++nodes>24000)return false;
  if(x===null||typeof x==='boolean')return true;
  if(typeof x==='number')return Number.isFinite(x)&&Math.abs(x)<=Number.MAX_SAFE_INTEGER;
  if(typeof x==='string')return playbackString(x);
  if(Array.isArray(x))return x.length<=384&&Array.from(x).every(y=>value(y,depth+1));
  if(!playbackPlain(x))return false;
  const entries=Object.entries(x);
  return entries.length<=384&&entries.every(([k,y])=>playbackKey.test(k)&&!playbackForbiddenKey.test(k)&&value(y,depth+1));
 }
 return Object.entries(playbackBudgets).every(([k,n])=>Array.isArray(v[k])&&v[k].length<=n&&
  Array.from(v[k]).every(row=>playbackPlain(row)&&value(row,2)))&&
  v.propRecipes.every(row=>validInspectionButtonStates(row.params?.inspectionPuzzles))&&
  v.actions.every(row=>row.type!=='memory'||validMemoryButtonStates(row.params));
}
function validScenePlayerFrames(graph,states){
 const has=(v,k)=>Object.hasOwn(v,k);
 if(!has(graph,'playerActorFrames'))return !has(graph,'defaultPlayerActorFrameId')&&states.every(s=>!has(s,'playerActorFrameId'));
 const rows=graph.playerActorFrames,ids=new Set();
 if(!Array.isArray(rows)||rows.length>160||has(graph,'playerActorId'))return false;
 for(const row of rows){
  if(!mapFields(row,['id','title','actorId'])||!playerFrameId(row.id)||ids.has(row.id)||
     typeof row.title!=='string'||!row.title.isWellFormed()||row.title.length<1||row.title.length>100||
     row.title.trim()!==row.title||/[\x00-\x1f\x7f]/u.test(row.title)||
     row.actorId!==null&&(!officialId(row.actorId)||row.actorId.length!==81))return false;
  ids.add(row.id);
 }
 return (!has(graph,'defaultPlayerActorFrameId')||graph.defaultPlayerActorFrameId===null||ids.has(graph.defaultPlayerActorFrameId))&&
  states.every(s=>!has(s,'playerActorId')&&(!has(s,'playerActorFrameId')||ids.has(s.playerActorFrameId)));
}
// The rules have input signals and effects, not destination states.
function validPuzzleSceneReactions(scope,local,reactionIds){
 if(!Object.hasOwn(scope,'reactions'))return true;
 const rows=scope.reactions, inputs=new Set();
 if(!Array.isArray(rows))return false;
 const key=puzzleAuthoredKey;
 for(const r of rows){
  if(!mapFields(r,['id','title','stateId','trigger','dialogue'])||
     !key(r.id)||reactionIds.has(r.id)||!mapText(r.title,100)||!r.title.isWellFormed()||
     /[\x00-\x1f\x7f]/u.test(r.title)||!local.has(r.stateId)||r.stateId===scope.completionStateId)return false;
  const t=r.trigger,d=r.dialogue;
  if(!t||!key(t.propId))return false;
  let input;
  if(t.type==='prop-state'&&mapFields(t,['type','propId','state'])&&key(t.state))
   input=[r.stateId,t.type,t.propId,t.state];
  else if(t.type==='prop-button'&&mapFields(t,['type','propId','buttonIndex',...(Object.hasOwn(t,'propState')?['propState']:[])])&&
          puzzleButtonIndex(t.buttonIndex)&&(!Object.hasOwn(t,'propState')||key(t.propState)))
   input=[r.stateId,t.type,t.propId,t.buttonIndex,t.propState??null];
  else if(t.type==='prop-button-state'&&mapFields(t,['type','propId','buttonIndex','state'])&&puzzleButtonIndex(t.buttonIndex)&&key(t.state))
   input=[r.stateId,t.type,t.propId,t.buttonIndex,t.state];
  else return false;
  const signature=input.join('|');
  if(inputs.has(signature)||!mapFields(d,['presentation','lines'])||d.presentation!=='portrait')return false;
  const binding={id:'dialogue-reaction',stateId:'reaction',trigger:'onEnter',presentation:d.presentation,lines:d.lines};
  if(!validSceneDialogueBindings([binding],[{id:'reaction'}])||!validSceneWriteRanges([binding]))return false;
  inputs.add(signature);reactionIds.add(r.id);
 }
 return true;
}
function validMechanicsScope(scope,local,placements,mechanicIds){
 const p=scope.puzzle.params;
 if(!mapFields(p,['mechanics',...['propEffects','placements'].filter(k=>Object.hasOwn(p??{},k))])||
    !Array.isArray(p.mechanics)||p.mechanics.length<1||p.mechanics.length>64)return false;
 const effects=p.propEffects??[];
 const overrides=Object.hasOwn(p,'placements')?p.placements:[];
 if(!Array.isArray(overrides)||overrides.length>64)return false;
 if(!Array.isArray(effects)||effects.length>64)return false;
 const localMechanics=new Map(),locations=new Set(),effectKeys=new Set();
 function values(v,depth=0){
  if(depth>6)return false;
  if(v===null||typeof v==='boolean')return true;
  if(typeof v==='number')return Number.isFinite(v)&&Math.abs(v)<=1000000;
  if(typeof v==='string')return v.length<=1024&&v.isWellFormed()&&!/[\x00-\x1f\x7f]/u.test(v);
  if(Array.isArray(v))return v.length<=64&&v.every(x=>values(x,depth+1));
  return !!v&&typeof v==='object'&&Object.keys(v).length<=32&&Object.entries(v).every(([k,x])=>
   /^[A-Za-z][A-Za-z0-9_-]{0,63}$/u.test(k)&&!['constructor','prototype'].includes(k)&&values(x,depth+1));
 }
 for(const m of p.mechanics){
  const failed=Object.hasOwn(m??{},'failedSignal');
  if(!mapFields(m,['id','stateId','placementId','kind','settings','completedSignal',...(failed?['failedSignal']:[])])||
     !sceneTriggerKey(m.id)||mechanicIds.has(m.id)||!local.has(m.stateId)||m.stateId===scope.completionStateId||
     !placements.has(m.placementId)||!['cut','paint','assemble','connect','kite-flight'].includes(m.kind)||
     !m.settings||typeof m.settings!=='object'||Array.isArray(m.settings)||!values(m.settings)||
     !sceneTriggerKey(m.completedSignal)||(failed&&(!sceneTriggerKey(m.failedSignal)||m.failedSignal===m.completedSignal)))return false;
  const location=JSON.stringify([m.stateId,m.placementId]);if(locations.has(location))return false;locations.add(location);
  mechanicIds.add(m.id);localMechanics.set(m.id,m);
 }
 const allowedPlacements=new Set(p.mechanics.map(m=>m.placementId)),statuses=new Map();
 for(const placement of overrides){
  if(!mapFields(placement,['placementId','size','collision','initialState','states'])||
     !allowedPlacements.has(placement.placementId)||statuses.has(placement.placementId)||
     !mapFields(placement.size,['width','height'])||
     ![placement.size.width,placement.size.height].every(x=>Number.isFinite(x)&&x>0&&x<=1000)||
     !['none','box'].includes(placement.collision)||!sceneTriggerKey(placement.initialState)||
     !Array.isArray(placement.states)||placement.states.length<1||placement.states.length>32)return false;
  const known=new Set();
  for(const row of placement.states){
   if(!mapFields(row,['id','disabled'])||!sceneTriggerKey(row.id)||known.has(row.id)||typeof row.disabled!=='boolean')return false;
   known.add(row.id);
  }
  if(!known.has(placement.initialState))return false;
  statuses.set(placement.placementId,known);
 }
 for(const effect of effects){
  if(!mapFields(effect,['stateId','placementId','propState'])||!local.has(effect.stateId)||
     !placements.has(effect.placementId)||!sceneTriggerKey(effect.propState)||
     (statuses.has(effect.placementId)&&!statuses.get(effect.placementId).has(effect.propState)))return false;
  const key=JSON.stringify([effect.stateId,effect.placementId]);if(effectKeys.has(key))return false;effectKeys.add(key);
 }
 const supplied=new Set();
 for(const e of scope.transitions){
  const t=e.trigger;
  if(t.type==='dialogue-complete')continue;
  const m=localMechanics.get(t.puzzleId);
  if(t.type!=='puzzle-signal'||!m||e.from!==m.stateId||![m.completedSignal,m.failedSignal].includes(t.signal))return false;
  const key=JSON.stringify([t.puzzleId,t.signal]);if(supplied.has(key))return false;supplied.add(key);
 }
 return p.mechanics.every(m=>supplied.has(JSON.stringify([m.id,m.completedSignal]))&&
   (!m.failedSignal||supplied.has(JSON.stringify([m.id,m.failedSignal]))));
}
function projectIndependentPuzzleScenes(graph){
 if(!Array.isArray(graph.puzzleScenes)||graph.puzzleScenes.length>80||!Array.isArray(graph.mainStates)||
    !Array.isArray(graph.dialogueBindings)||!validScenePlayback(graph.playback))return null;
 const {puzzleScenes,puzzleMounts=[],...outer}=graph;
 if(!Array.isArray(puzzleMounts)||puzzleMounts.length>80)return null;
 const placements=new Set((Array.isArray(outer.mapObjects?.props)?outer.mapObjects.props:[]).map(p=>p?.id));
 const mechanicIds=new Set();
 const mainStates=outer.mainStates.map(m=>m&&Array.isArray(m.subStates)&&Array.isArray(m.subTransitions)?
  {...m,subStates:[...m.subStates],subTransitions:[...m.subTransitions]}:null);
 if(mainStates.includes(null))return null;
 const matchId=v=>typeof v==='string'&&/^[A-Za-z0-9_.-]{1,160}$/u.test(v)&&v!=='.'&&v!=='..';
 const owners=new Map(),ids=new Set(mainStates.map(m=>m.id));
 for(const m of mainStates)for(const s of m.subStates){
  if(!s||ids.has(s.id))return null;
  ids.add(s.id);owners.set(s.id,m);
 }
 for(const m of mainStates)if(!m.subTransitions.every(e=>owners.get(e?.from)===m&&owners.get(e?.to)===m))return null;
 const scopes=new Map(),used=new Set(),reactionIds=new Set(),dialogueBindings=[...outer.dialogueBindings];
 for(const p of puzzleScenes){
  if(!mapFields(p,['id','title','entryStateId','completionStateId','states','transitions','dialogueBindings','puzzle',...(Object.hasOwn(p??{},'reactions')?['reactions']:[])])||
     !matchId(p.id)||scopes.has(p.id)||!mapText(p.title,80)||!Array.isArray(p.states)||p.states.length>80||
     !Array.isArray(p.transitions)||p.transitions.length>240||!Array.isArray(p.dialogueBindings)||p.dialogueBindings.length>240||
     !mapFields(p.puzzle,['type','params'])||!['market','mechanics'].includes(p.puzzle.type))return null;
  const market=p.puzzle.params;
  if(p.puzzle.type==='market'&&(!mapFields(market,['graphControl','coins','props','inspection','stateBridge','noticeStates'])||market.graphControl!==true))return null;
  const local=new Set();
  for(const s of p.states){
   if(!s||!stateId(s.id)||ids.has(s.id)||local.has(s.id)||Object.hasOwn(s,'parentId'))return null;
   local.add(s.id);ids.add(s.id);
  }
  if(p.entryStateId===p.completionStateId||!local.has(p.entryStateId)||!local.has(p.completionStateId)||
     !p.transitions.every(e=>validSceneTransitionShape(e)&&Object.hasOwn(e,'trigger')&&local.has(e.from)&&local.has(e.to))||
     !p.dialogueBindings.every(d=>local.has(d?.stateId))||!validPuzzleSceneReactions(p,local,reactionIds))return null;
  if(p.puzzle.type==='mechanics'&&(!validMechanicsScope(p,local,placements,mechanicIds)||Object.hasOwn(p,'reactions')))return null;
  scopes.set(p.id,p);
 }
 if(outer.dialogueBindings.some(d=>!owners.has(d?.stateId))||[...reactionIds].some(id=>ids.has(id)||scopes.has(id)))return null;
 const actions=[];
 for(const a of outer.playback.actions){
  if(a?.type!=='memory'||!Object.hasOwn(a.params??{},'puzzleSceneId')){actions.push(a);continue;}
  const p=a.params,scope=scopes.get(p.puzzleSceneId),main=owners.get(a.stateId);
  const fields=['id','puzzleSceneId','triggerProp','returnStateId','continuationStateId',...(Object.hasOwn(p,'gatedPortals')?['gatedPortals']:[])];
  if(!mapFields(a,['type','stateId','params'])||!mapFields(p,fields)||!scope||scope.puzzle.type!=='market'||!main||used.has(scope.id)||
     p.id!==scope.id||!matchId(p.triggerProp)||owners.get(p.returnStateId)!==main||owners.get(p.continuationStateId)!==main||
     new Set([a.stateId,p.returnStateId,p.continuationStateId]).size!==3||
     !main.subTransitions.some(e=>e.from===p.returnStateId&&e.to===p.continuationStateId)&&
     !puzzleMounts.some(m=>m?.stateId===p.returnStateId&&m?.continuationStateId===p.continuationStateId))return null;
  used.add(scope.id);
  main.subStates.push(...scope.states);
  main.subTransitions.push(...scope.transitions,{from:a.stateId,to:scope.entryStateId},{from:scope.completionStateId,to:p.returnStateId});
  dialogueBindings.push(...scope.dialogueBindings);
  const {puzzleSceneId,...mount}=p;
  actions.push({...a,params:{...mount,...scope.puzzle.params,entryStateId:scope.entryStateId,completionStateId:scope.completionStateId}});
 }
 const mountIds=new Set();
 for(const m of puzzleMounts){
  if(!mapFields(m,['id','puzzleSceneId','stateId','triggerProp','returnStateId','continuationStateId'])||
     !matchId(m.id)||mountIds.has(m.id)||!placements.has(m.triggerProp))return null;
  const scope=scopes.get(m.puzzleSceneId),main=owners.get(m.stateId);
  if(!scope||scope.puzzle.type!=='mechanics'||used.has(scope.id)||!main||
     owners.get(m.returnStateId)!==main||owners.get(m.continuationStateId)!==main||
     new Set([m.stateId,m.returnStateId,m.continuationStateId]).size!==3||
     !main.subTransitions.some(e=>e.from===m.returnStateId&&e.to===m.continuationStateId))return null;
  mountIds.add(m.id);used.add(scope.id);
  main.subStates.push(...scope.states);
  main.subTransitions.push(...scope.transitions,{from:m.stateId,to:scope.entryStateId},{from:scope.completionStateId,to:m.returnStateId});
  dialogueBindings.push(...scope.dialogueBindings);
 }
 if(used.size!==scopes.size)return null;
 return {...outer,mainStates,dialogueBindings,playback:{...outer.playback,actions}};
}
function validWorldActorFrames(graph){
 if(!Object.hasOwn(graph,'worldActorFrames'))return true;
 const frames=graph.worldActorFrames;
 if(!Array.isArray(frames)||frames.length>160)return false;
 const ids=new Set();
 for(const row of frames){
  if(!mapFields(row,['id','title','actorId','placement'])||
     typeof row.id!=='string'||!/^world-actor-frame-[a-f0-9]{32}$/u.test(row.id)||ids.has(row.id)||
     !mapText(row.title,100)||!row.title.isWellFormed()||/[\x00-\x1f\x7f]/u.test(row.title)||
     (row.actorId!==null&&!officialId(row.actorId)))return false;
  ids.add(row.id);
  const point=row.placement;
  if(point!==null&&(!mapFields(point,['mapId','x','y','facing','memoryId'])||
      typeof point.mapId!=='string'||!/^map[.]instance[.][a-f0-9]{64}$/u.test(point.mapId)||
      ![point.x,point.y].every(n=>Number.isInteger(n)&&n>=0&&n<=1000)||
      !['n','ne','e','se','s','sw','w','nw'].includes(point.facing)||
      (point.memoryId!==null&&(typeof point.memoryId!=='string'||!/^[-a-zA-Z0-9_.]{1,160}$/u.test(point.memoryId)||['.','..'].includes(point.memoryId)))))return false;
 }
 return true;
}
export function flattenSceneAssemblyGraph(v){
 if(Object.hasOwn(v??{},'puzzleScenes')||Object.hasOwn(v??{},'puzzleMounts')){
  const view=projectIndependentPuzzleScenes(v);return view?flattenSceneAssemblyGraph(view):null;
 }
 const logical=Object.hasOwn(v??{},'maps');
 if(!mapFields(v,['title','initialMainStateId','mainStates','mainTransitions','references',...(logical?['maps']:[]),...(Object.hasOwn(v??{},'playback')?['playback']:[]),...(Object.hasOwn(v??{},'dialogueBindings')?['dialogueBindings']:[]),...(Object.hasOwn(v??{},'storyId')?['storyId']:[]),...(Object.hasOwn(v??{},'actorBindings')?['actorBindings']:[]),...(Object.hasOwn(v??{},'mapBindings')?['mapBindings']:[]),...(Object.hasOwn(v??{},'mapArrivals')?['mapArrivals']:[]),...(Object.hasOwn(v??{},'mapWarps')?['mapWarps']:[]),...(Object.hasOwn(v??{},'mapObjects')?['mapObjects']:[]),...(Object.hasOwn(v??{},'cinematicBindings')?['cinematicBindings']:[]),...['playerActorId','playerActorFrames','defaultPlayerActorFrameId','worldActorFrames'].filter(k=>Object.hasOwn(v??{},k))])||
    !Array.isArray(v.mainStates)||v.mainStates.length>80||
    !Array.isArray(v.mainTransitions)||v.mainTransitions.length>240)return null;
 const states=[],transitions=v.mainTransitions.slice(),mainIds=new Set(v.mainStates.map(s=>s?.id));
 const within=(edge,ids)=>validSceneTransitionShape(edge)&&ids.has(edge.from)&&ids.has(edge.to);
 if(!v.mainTransitions.every(e=>within(e,mainIds)))return null;
 for(const main of v.mainStates){
  if(!mapFields(main,['id','title','x','y','entryStateId','exitStateId','subStates','subTransitions',...stagingKeys(main)])||
     !stateId(main.id)||!Array.isArray(main.subStates)||states.length+1+main.subStates.length>80||
     !Array.isArray(main.subTransitions)||transitions.length+main.subTransitions.length>240)return null;
  const {entryStateId,exitStateId,subStates,subTransitions,...geometry}=main;
  if(!subStates.every(s=>mapFields(s,['id','title','x','y',...stagingKeys(s)])))return null;
  const children=new Set(subStates.map(s=>s.id));
  if([entryStateId,exitStateId].some(id=>id!==null&&!children.has(id))||
     !subTransitions.every(e=>within(e,children)))return null;
  states.push({...geometry,...(entryStateId===null?{}:{entryStateId}),...(exitStateId===null?{}:{exitStateId})});
  for(const s of subStates)states.push({...s,parentId:main.id});
  for(const e of subTransitions)transitions.push(e);
 }
 if(!validScenePlayerFrames(v,states))return null;
 if(Object.hasOwn(v,'playback')&&!validScenePlayback(v.playback))return null;
 if(logical&&!validSceneMapDefinitions(v.maps))return null;
 if(!validWorldActorFrames(v))return null;
 if(Object.hasOwn(v,'mapObjects')&&!validSceneMapObjects(v.mapObjects,transitions,logical))return null;
 if(Object.hasOwn(v,'cinematicBindings')&&!validSceneCinematicBindings(v.cinematicBindings,states))return null;
 if(Object.hasOwn(v,'mapWarps')&&!validSceneMapWarps(v.mapWarps,logical))return null;
 if(Object.hasOwn(v,'mapArrivals')&&!validSceneMapArrivals(v.mapArrivals,states,logical))return null;
 if(Object.hasOwn(v,'mapBindings')&&!validSceneMapBindings(v.mapBindings,states,logical))return null;
 if(Object.hasOwn(v,'playerActorId')&&!officialId(v.playerActorId))return null;
 if(Object.hasOwn(v,'actorBindings')&&!validSceneActorBindings(v.actorBindings))return null;
 if(Object.hasOwn(v,'storyId')&&!officialId(v.storyId))return null;
 if(Object.hasOwn(v,'dialogueBindings')&&!validSceneDialogueBindings(v.dialogueBindings,states))return null;
 return {title:v.title,initialStateId:v.initialMainStateId,states,transitions,references:v.references};
}
export function validSceneAssemblyGraph(v){
 const layout=flattenSceneAssemblyGraph(v);
 return layout!==null&&validSceneAssemblyLayout(layout);
}
function validSceneWriteRanges(rows){
 return rows.every(({lines})=>{
  const first=lines[0];
  const markdown=first.lineId.startsWith('line-');
  return new Set(lines.map(l=>l.lineId)).size===lines.length&&lines.every((l,i)=>
   l.dialogueId===first.dialogueId&&l.revision===first.revision&&l.officialRequestId===first.officialRequestId&&
   (markdown?l.lineId==='line-'+(Number(first.lineId.slice(5))+i):l.lineId.startsWith('beat-')));
 });
}
export const isSceneAssemblyUpdate=t=>t?.root===assemblyUpdateRoot&&t.kind===sceneAssemblyKind;
export const sceneAssemblyResultId=(p,oid)=>p.target.path==='new'?sceneAssemblyFromRequest(oid):p.target.path;
function validSceneAssemblyUpdate(p){
 const t=p.target,e=p.expected;
 return mapFields(p,['schemaVersion','projectId','target','expected','content'])&&p.schemaVersion===fileUpdateSchema&&p.projectId==='binari'&&
  mapFields(t,['root','path','kind'])&&(t.path==='new'?mapFields(e,['revision','officialRequestId'])&&e.revision===0&&e.officialRequestId===null:sceneAssemblyId(t.path)&&pin(e))&&
  officialId(p.content?.storyId)&&Object.hasOwn(p.content??{},'dialogueBindings')&&Object.hasOwn(p.content??{},'actorBindings')&&Object.hasOwn(p.content??{},'mapBindings')&&validSceneAssemblyGraph(p.content)&&validSceneWriteRanges(p.content.dialogueBindings)&&
  (p.content.puzzleScenes??[]).every(q=>validSceneWriteRanges(q.dialogueBindings));
}

export function validFileUpdate(p){
 if(isSceneAssemblyUpdate(p?.target))return validSceneAssemblyUpdate(p);
 const t=p?.target,a=Object.hasOwn(targets,t?.root)?targets[t.root]:null;
 return mapFields(p,['schemaVersion','projectId','target','expected','content'])&&
  p.schemaVersion===fileUpdateSchema&&p.projectId==='binari'&&
  mapFields(t,['root','path','kind'])&&t.kind===(t.root===spriteUpdateRoot?'spritesheet':'metadata')&&a?.id(t.path)===true&&([mapStartRoot,'canonical-files/binari/cinematics/map-start'].includes(t.root)?mapStartExpected(p.expected):pin(p.expected))&&(![assemblyUpdateRoot,titleUpdateRoot].includes(t.root)||p.expected.revision<=Number.MAX_SAFE_INTEGER-2)&&a.content(p.content,t.path)&&
  new TextEncoder().encode(mapCanonical(p)).length<=60*1024;
}
export function validateFileUpdate(p){
 if(!validFileUpdate(p))throw Error('NGS_FILE_UPDATE_PAYLOAD_INVALID');
 return mapCanonical(p);
}
export const fileUpdateRef=(p,oid)=>isSceneAssemblyUpdate(p.target)?'binari/assemblies/'+sceneAssemblyResultId(p,oid)+'/metadata.json':targets[p.target.root].ref(p.target.path,p.expected.revision+1);
