import {mapCanonical,mapFields,officialId,validRoleZOrder,propZMin,propZMax,validPropImageScale,propImageScales} from './map-contract.mjs';
export const assemblyTypes=['assembly.generate','assembly.update'];
export const assemblySchemas=['ngs.assembly-generate.v1','ngs.assembly-update.v1','ngs.assembly-generate.v2','ngs.assembly-generate.v3','ngs.assembly-generate.v4'];
export const spiritAssemblyKind='binari.ritual-spirit-manifestation';
export const assemblyKind='binari.ritual-well-water-demo',assemblyStage='assembly_metadata';
export const assemblyPds='/v1/assemblies/ownership/workflow-assembly';
export const assemblyRef=(id,rev)=>'binari/cinematics/assemblies/'+id+'/'+rev+'.json';
const int=(v,lo,hi)=>Number.isSafeInteger(v)&&lo<=v&&v<=hi;
const ident=v=>typeof v==='string'&&/^[a-z0-9]+(?:[-._][a-z0-9]+)*$/u.test(v)&&v.length>=2&&v.length<=80;
const region=v=>typeof v==='string'&&/^[a-z][a-z0-9-]{0,31}$/u.test(v);
export const text=(v,max)=>typeof v==='string'&&v.isWellFormed()&&v===v.trim()&&v.length>=1&&v.length<=max&&!/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/u.test(v);
const xy=(v,lo,hi)=>int(v.x,lo,hi)&&int(v.y,lo,hi);
const notes=v=>v===''||text(v,1000);
export const validAssemblyNotes=(v,allowSpirit=false)=>Array.isArray(v)&&v.length>=1&&v.length<=8&&new Set(v.map(p=>p?.id)).size===v.length&&
 v.every(p=>ident(p?.id)&&notes(p.intent)&&(p.type===assemblyKind&&mapFields(p,['id','type','intent'])||
 allowSpirit&&p.type===spiritAssemblyKind&&mapFields(p,['id','type','intent','prop'])&&pin(p.prop)));
const station=v=>mapFields(v,['regionId','x','y'])&&region(v.regionId)&&xy(v,10,90);
const offset=v=>mapFields(v,['x','y'])&&xy(v,-12,12);
const pin=v=>mapFields(v,['propId','revision','sha256'])&&ident(v.propId)&&int(v.revision,1,Number.MAX_SAFE_INTEGER-1)&&
 typeof v.sha256==='string'&&/^[a-f0-9]{64}$/u.test(v.sha256);
const bindingPin=v=>Object.hasOwn(v??{},'imageScalePercent')?
 validPropImageScale(v.imageScalePercent)&&pin(Object.fromEntries(Object.entries(v).filter(([k])=>k!=='imageScalePercent'))):pin(v);
const roles=['table','bowl','well','lid'];
const puzzleFields=['id','type','layout','attachments','bindings'];
const actions=['pickup','drop','activate'],modules=['inventory.move.v1','prop.interact.v1','switch.v1'];
const label=v=>typeof v==='string'&&v.length>=1&&v.length<=64&&/^[a-z][a-z0-9]*(?:[-._][a-z0-9]+)*$/u.test(v);
const stateRef=v=>mapFields(v,['role','state'])&&label(v.role)&&label(v.state);
const action=v=>mapFields(v,['kind','target','item'])&&actions.includes(v.kind)&&label(v.target)&&(v.item===null||label(v.item));
const waterRules=[
 ['inventory.move.v1','pickup','bowl',null,'bowl','altar-empty','carried-empty',[]],
 ['switch.v1','activate','lid',null,'lid','closed','open',[]],
 ['prop.interact.v1','drop','well','bowl','bowl','carried-empty','carried-filled',[['lid','open']]],
 ['inventory.move.v1','drop','altar','bowl','bowl','carried-filled','altar-filled',[]],
];
const waterRoles={bowl:['altar-empty','carried-empty','carried-filled','altar-filled'],well:['ready'],altar:['ready'],lid:['closed','open']};
export function validPuzzleDefinition(v){
 if(!mapFields(v,['schemaVersion','entities','rules','goal','solution'])||v.schemaVersion!=='ngs.puzzle-definition.v1'||
 !Array.isArray(v.entities)||v.entities.length!==4||!Array.isArray(v.rules)||v.rules.length!==4||
 !Array.isArray(v.solution)||v.solution.length!==4)return false;
 const seen=new Set();
 for(const entity of v.entities){
  if(!mapFields(entity,['role','initial','states'])||!Object.hasOwn(waterRoles,entity.role)||seen.has(entity.role)||
     entity.initial!==waterRoles[entity.role][0]||!Array.isArray(entity.states)||entity.states.length!==waterRoles[entity.role].length)return false;
  const ids=new Set();
  for(const state of entity.states){
   if(!mapFields(state,['id','held','payload'])||!waterRoles[entity.role].includes(state.id)||ids.has(state.id)||
      state.held!==(entity.role==='bowl'&&state.id.startsWith('carried-'))||
      state.payload!==(entity.role==='bowl'?state.id.split('-')[1]:state.id))return false;
   ids.add(state.id);
  }
  seen.add(entity.role);
 }
 const known=v=>stateRef(v)&&Object.hasOwn(waterRoles,v.role)&&waterRoles[v.role].includes(v.state);
 const knownAction=v=>action(v)&&Object.hasOwn(waterRoles,v.target)&&(v.item===null||Object.hasOwn(waterRoles,v.item));
 if(!known(v.goal)||v.goal.role!=='bowl'||v.goal.state!=='altar-filled'||!v.solution.every(knownAction))return false;
 const expected=new Set(waterRules.map(r=>JSON.stringify(r)));
 for(const r of v.rules){
  if(!mapFields(r,['module','action','from','to','requires'])||!modules.includes(r.module)||!knownAction(r.action)||
     !known(r.from)||!known(r.to)||r.from.role!==r.to.role||!Array.isArray(r.requires)||r.requires.length>32||!r.requires.every(known)||
     !expected.delete(JSON.stringify([r.module,r.action.kind,r.action.target,r.action.item,r.from.role,r.from.state,r.to.state,
      r.requires.map(c=>[c.role,c.state])])))return false;
 }
 const active=Object.fromEntries(v.entities.map(e=>[e.role,e.initial]));
 for(const a of v.solution){
  const r=waterRules.find(rule=>rule[1]===a.kind&&rule[2]===a.target&&rule[3]===a.item);
  if(!r||active[r[4]]!==r[5]||r[7].some(([k,value])=>active[k]!==value))return false;
  active[r[4]]=r[6];
 }
 return active.bowl==='altar-filled';
}
const optionalPuzzleFields=['scale','portalConditions','definition','zOrder','sprinkle','trail'];
export const portalStates=['altar-empty','carried-empty','carried-filled','altar-filled'];
const validConditions=v=>Array.isArray(v)&&v.length<=16&&new Set(v.map(c=>c?.portalId)).size===v.length&&
 v.every(c=>mapFields(c,['portalId','propRole','requiredState'])&&region(c.portalId)&&c.propRole==='bowl'&&portalStates.includes(c.requiredState));
const validScale=v=>mapFields(v,roles)&&roles.every(k=>int(v[k],10,300));
const sprinkleId=id=>typeof id==='string'&&/^[a-z][a-z0-9-]{0,63}$/u.test(id);
export function assemblyCompletionIds(puzzles){
 return puzzles.flatMap(p=>[p.id,...(p.sprinkle?[p.sprinkle.id]:[]),...(p.trail?[p.trail.points.at(-1).id]:[]),...(p.trail?.epilogue?[p.trail.epilogue.id]:[])]);
}
const uniqueAssemblyIds=puzzles=>{
 const ids=puzzles.flatMap(p=>[p.id,...(p.sprinkle?[p.sprinkle.id]:[]),...(p.trail?.points??[]).map(pt=>pt.id),...(p.trail?.epilogue?[p.trail.epilogue.id]:[])]);
 return new Set(ids).size===ids.length;
};
export function validAssemblyTrailLinks(puzzles,flow){
 const triggers=flow?.triggers??[],cueIndexes=new Map(triggers.map((t,i)=>[t.id,i]));
 return puzzles.every(p=>{
  const unlock=p.sprinkle?.afterOfferingTriggerId;
  if(unlock){
   const oi=cueIndexes.get(unlock),offer=triggers[oi];
   if(offer?.kind!=='puzzle.completed'||offer.targetId!==p.id||
    !triggers.slice(oi+1).some(t=>t.kind==='puzzle.completed'&&t.targetId===p.sprinkle.id)||
    triggers.slice(0,oi).some(t=>t.kind==='puzzle.completed'&&t.targetId===p.sprinkle.id))return false;
  }
  if(!p.trail)return true;
  const i=cueIndexes.get(p.trail.afterTriggerId),cue=triggers[i],final=p.trail.points.at(-1).id;
  if(cue?.kind!=='puzzle.completed'||cue.targetId!==p.sprinkle.id||
   triggers.slice(0,i).some(t=>t.kind==='puzzle.completed'&&t.targetId===final))return false;
  const epilogue=p.trail.epilogue;
  if(!epilogue)return true;
  const j=cueIndexes.get(epilogue.afterTriggerId),later=triggers[j];
  return j>i&&later?.kind==='puzzle.completed'&&later.targetId===final&&
   !triggers.slice(0,j).some(t=>t.kind==='puzzle.completed'&&t.targetId===epilogue.id);
 });
}
const validSprinkle=v=>mapFields(v,['id','layout','binding'])&&sprinkleId(v.id)&&station(v.layout)&&pin(v.binding);
const validSprinkleStep=v=>{
 const order=Object.hasOwn(v??{},'afterOfferingTriggerId'),sight=Object.hasOwn(v??{},'requiresSpiritSight');
 const generated=v?.visual==='spirit-trace';
 return mapFields(v,['id','layout',generated?'visual':'binding',...(order?['afterOfferingTriggerId']:[]),...(sight?['requiresSpiritSight']:[])])&&
  (!order||sprinkleId(v.afterOfferingTriggerId))&&(!sight||typeof v.requiresSpiritSight==='boolean')&&
  (generated?v.requiresSpiritSight===true&&sprinkleId(v.id)&&station(v.layout):
   validSprinkle({id:v.id,layout:v.layout,binding:v.binding}));
};
const validGeneratedGround=(v,style)=>mapFields(v,['id','layout','visual'])&&v.visual===style&&sprinkleId(v.id)&&
 station(v.layout);
const validEpilogue=v=>{
 const generated=v?.visual==='gate-puddle';
 if(!mapFields(v,['id','layout',generated?'visual':'binding','afterTriggerId'])||!sprinkleId(v.afterTriggerId))return false;
 const {afterTriggerId,...point}=v;
 return generated?validGeneratedGround(point,'gate-puddle'):validSprinkle(point);
};
const validTrail=v=>{
 const cinematic=Object.hasOwn(v??{},'encounter'),epilogue=Object.hasOwn(v??{},'epilogue');
 return mapFields(v,['afterTriggerId','points',...(epilogue?['epilogue']:[]),...(cinematic?['encounter','encounterEndBeat']:[])])&&sprinkleId(v.afterTriggerId)&&
  (!cinematic||v.encounter==='cinematic-skip'&&sprinkleId(v.encounterEndBeat))&&Array.isArray(v.points)&&v.points.length>=2&&v.points.length<=8&&
  v.points.every((p,i)=>validSprinkle(p)||validGeneratedGround(p,i===v.points.length-1?'door-omen':'footprint'))&&
  (!epilogue||validEpilogue(v.epilogue));
};
const validWellPuzzle=p=>
 mapFields(p,[...puzzleFields,...optionalPuzzleFields.filter(k=>Object.hasOwn(p??{},k))])&&
 (!Object.hasOwn(p,'zOrder')||validRoleZOrder(p.zOrder,roles))&&
 (!Object.hasOwn(p,'definition')||validPuzzleDefinition(p.definition))&&
 (!Object.hasOwn(p,'sprinkle')||validSprinkleStep(p.sprinkle))&&
 (!Object.hasOwn(p,'trail')||Boolean(p.sprinkle)&&validTrail(p.trail))&&
 (!Object.hasOwn(p,'scale')||validScale(p.scale))&&(!Object.hasOwn(p,'portalConditions')||validConditions(p.portalConditions))&&ident(p.id)&&p.type===assemblyKind&&
 mapFields(p.layout,['altar','well'])&&station(p.layout.altar)&&station(p.layout.well)&&
 mapFields(p.attachments,['bowl','lid'])&&offset(p.attachments.bowl)&&offset(p.attachments.lid)&&
 mapFields(p.bindings,roles)&&roles.every(k=>bindingPin(p.bindings[k]))&&new Set(roles.map(k=>p.bindings[k].propId)).size===4;
const validSpiritPuzzle=p=>mapFields(p,[...puzzleFields,...['scale','zOrder'].filter(k=>Object.hasOwn(p??{},k))])&&
 (!Object.hasOwn(p,'zOrder')||validRoleZOrder(p.zOrder,['spirit']))&&
 ident(p.id)&&p.type===spiritAssemblyKind&&mapFields(p.layout,['spirit'])&&station(p.layout.spirit)&&
 mapFields(p.attachments,[])&&mapFields(p.bindings,['spirit'])&&bindingPin(p.bindings.spirit)&&
 (!Object.hasOwn(p,'scale')||mapFields(p.scale,['spirit'])&&int(p.scale.spirit,10,300));
export const validPuzzles=(v,{wellOnly=false}={})=>Array.isArray(v)&&v.length<=32&&
 v.every(p=>validWellPuzzle(p)||!wellOnly&&validSpiritPuzzle(p))&&
 uniqueAssemblyIds(v);
export function validateAssembly(v,type){
 const i=assemblyTypes.indexOf(type);
 const batch=i===0&&assemblySchemas.slice(2).includes(v?.schemaVersion), idx=batch?assemblySchemas.indexOf(v.schemaVersion):i;
 const fields=i===0?['title','mapId','intent',batch?'puzzles':'puzzleType']:['assemblyId','expectedRevision','puzzles'];
 if(i<0||!mapFields(v,['schemaVersion','projectId',...fields])||v.schemaVersion!==assemblySchemas[idx]||v.projectId!=='binari'||
  !(i===0?text(v.title,100)&&officialId(v.mapId)&&text(v.intent,2000)&&(batch?validAssemblyNotes(v.puzzles,idx===3)&&(idx!==4||v.puzzles.length===1):v.puzzleType===assemblyKind):
    officialId(v.assemblyId)&&int(v.expectedRevision,1,Number.MAX_SAFE_INTEGER-2)&&validPuzzles(v.puzzles,{wellOnly:true})))throw Error('NGS_ASSEMBLY_PAYLOAD_INVALID');
 return mapCanonical(v);
}
const obj=(properties,required=Object.keys(properties))=>({type:'object',additionalProperties:false,required,properties});
const string=(minLength,maxLength,pattern)=>({type:'string',minLength,maxLength,...(pattern?{pattern}:{})});
const integer=(minimum,maximum)=>({type:'integer',minimum,maximum});
const oid=string(81,81,'^request\\.official\\.[a-f0-9]{64}$');
const slug=string(2,80,'^[a-z0-9]+(?:[-._][a-z0-9]+)*$');
const pt=obj({regionId:string(1,32,'^[a-z][a-z0-9-]{0,31}$'),x:integer(10,90),y:integer(10,90)});
const ofs=obj({x:integer(-12,12),y:integer(-12,12)});
const pinSchema=obj({propId:slug,revision:integer(1,Number.MAX_SAFE_INTEGER-1),sha256:string(64,64,'^[a-f0-9]{64}$')});
const bindingPinSchema=obj({...pinSchema.properties,imageScalePercent:{enum:propImageScales}},pinSchema.required);
const stateName=string(1,64,'^[a-z][a-z0-9]*(?:[-._][a-z0-9]+)*$');
const ruleRef=obj({role:stateName,state:stateName});
const actionSchema=obj({kind:{enum:actions},target:stateName,item:{oneOf:[stateName,{type:'null'}]}});
export const puzzleDefinitionSchema=obj({
 schemaVersion:{const:'ngs.puzzle-definition.v1'},
 entities:{type:'array',minItems:4,maxItems:4,items:obj({role:stateName,initial:stateName,
  states:{type:'array',minItems:1,maxItems:4,items:obj({id:stateName,held:{type:'boolean'},payload:stateName})}})},
 rules:{type:'array',minItems:4,maxItems:4,items:obj({module:{enum:modules},action:actionSchema,from:ruleRef,to:ruleRef,
  requires:{type:'array',maxItems:32,items:ruleRef}})},
 goal:ruleRef,solution:{type:'array',minItems:4,maxItems:4,items:actionSchema},
});
const zSchema=keys=>({...obj(Object.fromEntries(keys.map(k=>[k,integer(propZMin,propZMax)])),[]),minProperties:1});
const groundKey=string(1,64,'^[a-z][a-z0-9-]{0,63}$');
const groundBase={id:groundKey,layout:pt};
const sprinkleSchema=obj({...groundBase,binding:pinSchema});
const generatedGroundSchema=obj({...groundBase,visual:{enum:['footprint','door-omen']}});
const sprinkleStepSchema={oneOf:[
 obj({...sprinkleSchema.properties,afterOfferingTriggerId:groundKey,requiresSpiritSight:{type:'boolean'}},sprinkleSchema.required),
 obj({...groundBase,visual:{const:'spirit-trace'},afterOfferingTriggerId:groundKey,requiresSpiritSight:{const:true}},['id','layout','visual','requiresSpiritSight'])
]};
const epilogueSchema={oneOf:[obj({...sprinkleSchema.properties,afterTriggerId:groundKey}),obj({...groundBase,visual:{const:'gate-puddle'},afterTriggerId:groundKey})]};
export const wellPuzzleSchema=obj({id:slug,type:{const:assemblyKind},layout:obj({altar:pt,well:pt}),attachments:obj({bowl:ofs,lid:ofs}),
 bindings:obj(Object.fromEntries(roles.map(k=>[k,bindingPinSchema]))),scale:obj(Object.fromEntries(roles.map(k=>[k,integer(10,300)]))),
 zOrder:zSchema(roles),definition:puzzleDefinitionSchema,sprinkle:sprinkleStepSchema,trail:obj({afterTriggerId:groundKey,points:{type:'array',minItems:2,maxItems:8,items:{oneOf:[sprinkleSchema,generatedGroundSchema]}},epilogue:epilogueSchema,encounter:{const:'cinematic-skip'},encounterEndBeat:groundKey},['afterTriggerId','points']),portalConditions:{type:'array',maxItems:16,items:obj({portalId:string(1,32,'^[a-z][a-z0-9-]{0,31}$'),propRole:{const:'bowl'},
 requiredState:{enum:portalStates}})}},puzzleFields);
export const spiritPuzzleSchema=obj({id:slug,type:{const:spiritAssemblyKind},layout:obj({spirit:pt}),attachments:obj({}),
 bindings:obj({spirit:bindingPinSchema}),scale:obj({spirit:integer(10,300)}),zOrder:zSchema(['spirit'])},puzzleFields);

export const validStoryPlaybackRate=v=>Number.isFinite(v)&&v>=0.1&&v<=2;
const storyWarpFacings=['n','ne','e','se','s','sw','w','nw'];
export const validStoryWarp=v=>mapFields(v,['regionId','x','y','facing'])&&region(v.regionId)&&
 ['x','y'].every(k=>Number.isInteger(v[k])&&v[k]>=0&&v[k]<=100)&&storyWarpFacings.includes(v.facing);
const propEventTarget=/^[a-z0-9][a-z0-9-]{0,63}:[a-z][a-z0-9-]{0,63}$/u;
const sceneFlagList=v=>Array.isArray(v)&&v.length>=1&&v.length<=16&&v.every(sprinkleId)&&new Set(v).size===v.length;
export function validAssemblySceneState(v,triggers=[]){
 if(!mapFields(v,['rules','waypoints'])||!Array.isArray(v.rules)||v.rules.length>64||!Array.isArray(v.waypoints)||v.waypoints.length>32)return false;
 const triggerIds=new Set(triggers.map(t=>t?.id)),events=new Set(),flags=new Set(),portals=new Set();
 for(const rule of v.rules){
  const prop=rule?.event==='prop.state';
  if(!mapFields(rule,['event','targetId','set',...(prop?['state']:[])])||
   !['prop.state','puzzle.completed','story.completed'].includes(rule.event)||!sceneFlagList(rule.set)||
   (prop?typeof rule.targetId!=='string'||!propEventTarget.test(rule.targetId)||!sprinkleId(rule.state):!sprinkleId(rule.targetId))||
   rule.event==='story.completed'&&!triggerIds.has(rule.targetId))return false;
  const key=[rule.event,rule.targetId,rule.state??''].join('|');
  if(events.has(key))return false;
  events.add(key);for(const flag of rule.set)flags.add(flag);
 }
 return v.waypoints.every(w=>{
  if(!mapFields(w,['portalId','requires'])||!region(w.portalId)||portals.has(w.portalId)||!sceneFlagList(w.requires)||!w.requires.every(id=>flags.has(id)))return false;
  portals.add(w.portalId);return true;
 });
}
export function validAssemblySceneStateLinks(puzzles,flow,graph=null){
 const config=flow?.sceneState;
 if(config===undefined)return true;
 if(!validAssemblySceneState(config,flow.triggers))return false;
 const puzzlesIds=new Set(puzzles.map(p=>p.id)),completionIds=new Set(assemblyCompletionIds(puzzles));
 return config.rules.every(r=>r.event==='prop.state'?puzzlesIds.has(r.targetId.split(':',1)[0]):
    r.event!=='puzzle.completed'||completionIds.has(r.targetId))&&
  (!graph||config.waypoints.every(w=>graph.connections.some(portal=>portal.id===w.portalId)));
}
export function validStoryFlow(v){
 if(v===null)return true;
 const fields=(o,k)=>o&&typeof o==='object'&&!Array.isArray(o)&&Object.keys(o).length===k.length&&k.every(x=>Object.hasOwn(o,x));
 const oid=x=>typeof x==='string'&&/^request\.official\.[a-f0-9]{64}$/u.test(x);
 const key=x=>typeof x==='string'&&/^[a-z][a-z0-9-]{0,63}$/u.test(x);
 const bounded=(n,l,r)=>Number.isInteger(n)&&n>=l&&n<=r;
 const sceneState=Object.hasOwn(v??{},'sceneState'),finish=Object.hasOwn(v??{},'finishAfterTriggerId');
 if(!fields(v,['storyId','storyRevision','storyOfficialId','triggers',...(sceneState?['sceneState']:[]),...(finish?['finishAfterTriggerId']:[])])||!oid(v.storyId)||!oid(v.storyOfficialId)||
    !Number.isSafeInteger(v.storyRevision)||v.storyRevision<1||!Array.isArray(v.triggers)||!v.triggers.length||v.triggers.length>32||sceneState&&!validAssemblySceneState(v.sceneState,v.triggers))return false;
 if(finish&&(!key(v.finishAfterTriggerId)||v.triggers.at(-1)?.id!==v.finishAfterTriggerId))return false;
 const validCutBgm=v=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length>=1&&Object.keys(v).length<=32&&Object.entries(v).every(([id,pin])=>key(id)&&pin!==null&&validBgm(pin));
 const validFades=v=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length>=1&&Object.keys(v).length<=32&&
  Object.entries(v).every(([id,f])=>key(id)&&fields(f,['inMs','outMs','overlap'])&&bounded(f.inMs,0,10000)&&bounded(f.outMs,0,10000)&&typeof f.overlap==='boolean');
 const seen=new Set();
 return v.triggers.every(t=>{
  const area=t?.kind==='area.enter';
  const warp=Object.hasOwn(t??{},'warp'),lock=Object.hasOwn(t??{},'lockControls'),rate=Object.hasOwn(t??{},'playbackRate'),fades=Object.hasOwn(t??{},'cinematicFades'),music=Object.hasOwn(t??{},'cinematicBgm');
  if(!fields(t,['id','kind','targetId','fromBeatId','toBeatId',...(area?['area']:[]),...(warp?['warp']:[]),...(lock?['lockControls']:[]),...(rate?['playbackRate']:[]),...(fades?['cinematicFades']:[]),...(music?['cinematicBgm']:[])])||
     music&&!validCutBgm(t.cinematicBgm)||fades&&!validFades(t.cinematicFades)||
     warp&&!validStoryWarp(t.warp)||lock&&typeof t.lockControls!=='boolean'||rate&&!validStoryPlaybackRate(t.playbackRate)||
     !['region.enter','area.enter','puzzle.completed'].includes(t.kind)||!['id','targetId','fromBeatId','toBeatId'].every(k=>key(t[k]))||seen.has(t.id)||
     area&&(!fields(t.area,['x','y','radius'])||!bounded(t.area.x,0,100)||!bounded(t.area.y,0,100)||!bounded(t.area.radius,1,35)))return false;
  seen.add(t.id);return true;
 });
}

const flowKey=string(1,64,'^[a-z][a-z0-9-]{0,63}$');
const storyWarpSchema=obj({regionId:string(1,32,'^[a-z][a-z0-9-]{0,31}$'),x:integer(0,100),y:integer(0,100),facing:{enum:storyWarpFacings}});
function exactBgmSchema(){return obj({id:{type:'string',pattern:'^(?:request[.]official|audio[.]import)[.][a-f0-9]{64}$'},sha256:{type:'string',pattern:'^[a-f0-9]{64}$'}});}
const fadeSchema=obj({inMs:integer(0,10000),outMs:integer(0,10000),overlap:{type:'boolean'}});
const flowTrigger=(kind,area)=>obj({id:flowKey,kind:{const:kind},targetId:flowKey,fromBeatId:flowKey,toBeatId:flowKey,
 ...(area?{area:obj({x:integer(0,100),y:integer(0,100),radius:integer(1,35)})}:{}),warp:storyWarpSchema,lockControls:{type:'boolean'},playbackRate:{type:'number',minimum:0.1,maximum:2},cinematicFades:{type:'object',minProperties:1,maxProperties:32,additionalProperties:fadeSchema},cinematicBgm:{type:'object',minProperties:1,maxProperties:32,additionalProperties:exactBgmSchema()}},
 ['id','kind','targetId','fromBeatId','toBeatId',...(area?['area']:[])]);
const sceneFlagListSchema={type:'array',minItems:1,maxItems:16,uniqueItems:true,items:flowKey};
const sceneRule=(event,prop)=>obj({event:{const:event},targetId:prop?string(3,129,'^[a-z0-9][a-z0-9-]{0,63}:[a-z][a-z0-9-]{0,63}$'):flowKey,
 set:sceneFlagListSchema,...(prop?{state:flowKey}:{})});
const sceneStateSchema=obj({rules:{type:'array',maxItems:64,items:{oneOf:[sceneRule('prop.state',true),sceneRule('puzzle.completed'),sceneRule('story.completed')]}},
 waypoints:{type:'array',maxItems:32,items:obj({portalId:string(1,32,'^[a-z][a-z0-9-]{0,31}$'),requires:sceneFlagListSchema})}});
const storyFlowSchema={oneOf:[{type:'null'},obj({storyId:oid,storyRevision:integer(1,Number.MAX_SAFE_INTEGER),
 storyOfficialId:oid,triggers:{type:'array',minItems:1,maxItems:32,items:{oneOf:[flowTrigger('region.enter'),flowTrigger('area.enter',true),flowTrigger('puzzle.completed')]}},sceneState:sceneStateSchema,finishAfterTriggerId:flowKey},['storyId','storyRevision','storyOfficialId','triggers'])]};
const bgmId='^(?:request[.]official|audio[.]import)[.][a-f0-9]{64}$',bgmSha='^[a-f0-9]{64}$';
const validBgm=v=>v===null||mapFields(v,['id','sha256'])&&typeof v.id==='string'&&new RegExp(bgmId,'u').test(v.id)&&typeof v.sha256==='string'&&new RegExp(bgmSha,'u').test(v.sha256);
const bgmSchema={oneOf:[{type:'null'},obj({id:{type:'string',pattern:bgmId},sha256:{type:'string',pattern:bgmSha}})]};
export function validAssemblyOutro(outro){
 const hasAudioFade=Object.hasOwn(outro??{},'audioFadeMs');
 const validMs=ms=>Number.isInteger(ms)&&ms>=0&&ms<=10000;
 const clips=outro?.clips;
 return mapFields(outro,['clips','bgm',...(hasAudioFade?['audioFadeMs']:[])])&&
  outro.bgm!==null&&validBgm(outro.bgm)&&(!hasAudioFade||validMs(outro.audioFadeMs))&&
  Array.isArray(clips)&&clips.length>=1&&clips.length<=8&&new Set(clips.map(c=>c?.sequenceId)).size===clips.length&&
  clips.every((c,i)=>mapFields(c,['sequenceId','playbackRate','fade',...(Object.hasOwn(c??{},'titleCard')?['titleCard']:[])])&&
   (!Object.hasOwn(c,'titleCard')||i===clips.length-1&&mapFields(c.titleCard,['title','subtitle'])&&
    [c.titleCard.title,c.titleCard.subtitle].every(v=>typeof v==='string'&&v.isWellFormed()&&v===v.trim()&&[...v].length>=1&&[...v].length<=60&&!/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(v)))&&
   typeof c.sequenceId==='string'&&/^request\.official\.[a-f0-9]{64}$/u.test(c.sequenceId)&&
   Number.isFinite(c.playbackRate)&&c.playbackRate>=.5&&c.playbackRate<=.7&&
   mapFields(c.fade,['inMs','outMs','overlap'])&&validMs(c.fade.inMs)&&validMs(c.fade.outMs)&&typeof c.fade.overlap==='boolean');
}
const outroSchema=obj({clips:{type:'array',minItems:1,maxItems:8,items:obj({sequenceId:oid,playbackRate:{type:'number',minimum:.5,maximum:.7},fade:fadeSchema,titleCard:obj({title:string(1,60),subtitle:string(1,60)})},['sequenceId','playbackRate','fade'])},bgm:exactBgmSchema(),audioFadeMs:integer(0,10000)},['clips','bgm']);
export function validCinematicTransitions(value,flow,outro){
 if(!Array.isArray(value)||value.length>128)return false;
 const edges=new Set(),scopes=new Set((Array.isArray(flow?.triggers)?flow.triggers:[]).map(t=>t?.id));
 const ending=Array.isArray(outro?.clips)?outro.clips:[];
 for(const row of value){
  if(!mapFields(row,['scopeId','fromSequenceId','toSequenceId','mode','durationMs'])||
     !(row.scopeId==='outro'||scopes.has(row.scopeId))||
     !officialId(row.fromSequenceId)||!officialId(row.toSequenceId)||
     !['fade','paperTurn','burnDissolve'].includes(row.mode)||
     !Number.isInteger(row.durationMs)||!(row.mode==='fade'?row.durationMs===0:row.durationMs>=100&&row.durationMs<=1800))return false;
  if(row.scopeId==='outro'&&!ending.some((clip,i)=>clip?.sequenceId===row.fromSequenceId&&ending[i+1]?.sequenceId===row.toSequenceId))return false;
  const id=JSON.stringify([row.scopeId,row.fromSequenceId,row.toSequenceId]);
  if(edges.has(id))return false;
  edges.add(id);
 }
 return true;
}
export const validAssemblyContent=v=>mapFields(v,['title','mapId','puzzles',...(Object.hasOwn(v??{},'storyFlow')?['storyFlow']:[]),...(Object.hasOwn(v??{},'bgm')?['bgm']:[]),...(Object.hasOwn(v??{},'outro')?['outro']:[]),...(Object.hasOwn(v??{},'cinematicTransitions')?['cinematicTransitions']:[])])&&(!Object.hasOwn(v??{},'cinematicTransitions')||validCinematicTransitions(v.cinematicTransitions,v.storyFlow,v.outro))&&(!Object.hasOwn(v??{},'outro')||v.outro===null&&v.storyFlow===null||Boolean(v.storyFlow?.finishAfterTriggerId)&&validAssemblyOutro(v.outro))&&(!Object.hasOwn(v??{},'bgm')||validBgm(v.bgm))&&(!Object.hasOwn(v??{},'storyFlow')||validStoryFlow(v.storyFlow))&&text(v.title,100)&&officialId(v.mapId)&&validPuzzles(v.puzzles)&&(!Object.hasOwn(v,'storyFlow')||validAssemblyTrailLinks(v.puzzles,v.storyFlow)&&validAssemblySceneStateLinks(v.puzzles,v.storyFlow));
export const assemblyContentSchema=obj({title:string(1,100),mapId:oid,puzzles:{type:'array',minItems:0,maxItems:32,items:{oneOf:[wellPuzzleSchema,spiritPuzzleSchema]}},storyFlow:storyFlowSchema,bgm:bgmSchema,outro:{oneOf:[outroSchema,{type:'null'}]},cinematicTransitions:{type:'array',maxItems:128,items:obj({scopeId:flowKey,fromSequenceId:oid,toSequenceId:oid,mode:{enum:['fade','paperTurn','burnDissolve']},durationMs:integer(0,1800)})}},['title','mapId','puzzles']);
const wellNoteSchema=obj({id:slug,type:{const:assemblyKind},intent:string(0,1000)});
const spiritNoteSchema=obj({id:slug,type:{const:spiritAssemblyKind},intent:string(0,1000),prop:pinSchema});
export const assemblyPayloadSchemas=assemblySchemas.map((schemaVersion,i)=>obj({schemaVersion:{const:schemaVersion},projectId:{const:'binari'},
 ...(i!==1?{title:string(1,100),mapId:oid,intent:string(1,2000),
  ...(i===0?{puzzleType:{const:assemblyKind}}:{puzzles:{type:'array',minItems:1,maxItems:i===4?1:8,items:i===3?{oneOf:[wellNoteSchema,spiritNoteSchema]}:wellNoteSchema}})}:
 {assemblyId:oid,expectedRevision:integer(1,Number.MAX_SAFE_INTEGER-2),puzzles:{type:'array',minItems:0,maxItems:32,items:wellPuzzleSchema}})}));
