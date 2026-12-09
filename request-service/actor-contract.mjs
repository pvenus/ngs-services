// Shared Actor settings contain resource pins; Codex can never mutate these.
export const actorTypes=Object.freeze(['actor.generate','actor.update']);
export const actorSchemas=Object.freeze(['ngs.actor-generate.v1','ngs.actor-update.v1']);
export const actorDirections=Object.freeze(['nw','n','ne','w','e','sw','s','se']);
export const actorVariants=Object.freeze(['pixel','quarter']);
export const actorTask='actor_metadata';
export const actorPds='/v1/actors/ownership/workflow-actor';
export const actorRef=id=>'binari/cinematics/actors/'+id+'/metadata.json';
const safeIdPattern='^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,159}$';
const officialPattern='^request\\.official\\.[a-f0-9]{64}$';
const motionKeyPattern='^[a-zA-Z][a-zA-Z0-9_-]{0,63}$';
const safeId=new RegExp(safeIdPattern,'u'),official=new RegExp(officialPattern,'u'),motionKey=new RegExp(motionKeyPattern,'u');
const hash=/^[a-f0-9]{64}$/u,component=/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/u;
const exact=(v,ks)=>v!==null&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===ks.length&&ks.every(k=>Object.hasOwn(v,k));
const txt=(v,max)=>typeof v==='string'&&v.length>0&&v.length<=max&&v===v.trim()&&!/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/u.test(v)&&v.isWellFormed();
const ident=(v,re)=>typeof v==='string'&&re.test(v);
function validFolder(v,npc){
 if(typeof v!=='string'||v.length>700)return false;
 const p=v.split('/');
 if(p.length!==7||!p.every(x=>component.test(x))||p[0]!=='npcs'||p[1]!==npc)return false;
 if(p[2]==='spritesheets')return official.test(p[3])&&actorDirections.includes(p[4])&&['quarter','pixel','source'].includes(p[5])&&p[6]==='frames';
 if(!actorDirections.includes(p[6]))return false;
 if(p[2]==='animation-items')return /^animation\.[a-f0-9]{64}$/u.test(p[3])&&p[4]==='assets'&&p[5]==='raw';
 return p[2]==='assets'&&['animation-sequences','animation-alpha','animation-processed-directions','animation-frames'].includes(p[3])&&
  ['idle','combat','representative'].includes(p[4]);
}
export function validActorSettings(v){
 const hasMovement=v!==null&&typeof v==='object'&&Object.hasOwn(v,'movement');
 const hasScale=v!==null&&typeof v==='object'&&Object.hasOwn(v,'displayScalePercent');
 if(!exact(v,['name','npcId','tts','motions',...(hasMovement?['movement']:[]),...(hasScale?['displayScalePercent']:[])])||
    hasScale&&(!Number.isSafeInteger(v.displayScalePercent)||v.displayScalePercent<1||v.displayScalePercent>400)||
    hasMovement&&(!exact(v.movement,['walkSpeed','runSpeed'])||
      !Object.values(v.movement).every(n=>Number.isSafeInteger(n)&&n>=1&&n<=2000)||
      v.movement.runSpeed<v.movement.walkSpeed)||!txt(v.name,100)||!ident(v.npcId,safeId)||
    v.tts!==null&&(!exact(v.tts,['id','sha256'])||!ident(v.tts.id,safeId)||!ident(v.tts.sha256,hash))||
    !Array.isArray(v.motions)||v.motions.length>24)return false;
 const keys=new Set();
 return v.motions.every(m=>{
  const slots=s=>exact(s,actorDirections)&&actorDirections.every(d=>s[d]===null||exact(s[d],['folderPath'])&&validFolder(s[d].folderPath,v.npcId));
  const hasPercent=m!==null&&typeof m==='object'&&Object.hasOwn(m,'framePercent');
  const hasDuration=m!==null&&typeof m==='object'&&Object.hasOwn(m,'durationMs');
  const extra=[...(hasPercent?['framePercent']:[]),...(hasDuration?['durationMs']:[])];
  if(hasDuration&&(!Number.isSafeInteger(m.durationMs)||m.durationMs<100||m.durationMs>10000))return false;
  if(hasPercent&&(!Number.isSafeInteger(m.framePercent)||m.framePercent<0||m.framePercent>100))return false;
  if(!(exact(m,['key','slots',...extra])&&slots(m.slots)||exact(m,['key','variants',...extra])&&exact(m.variants,actorVariants)&&actorVariants.every(k=>slots(m.variants[k])))||
    !ident(m.key,motionKey)||keys.has(m.key.toLowerCase()))return false;
  keys.add(m.key.toLowerCase());return true;
 });
}
export const actorCanonical=value=>JSON.stringify(value,(_key,v)=>v!==null&&typeof v==='object'&&!Array.isArray(v)?
 Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
export function validateActor(p,type){
 const i=actorTypes.indexOf(type),fields=['schemaVersion','projectId','settings'];
 if(i<0||!exact(p,i===0?[...fields,'intent']:[...fields,'actorId','expectedRevision','expectedOfficialRequestId','characterNotes'])||
    p.schemaVersion!==actorSchemas[i]||p.projectId!=='binari'||!validActorSettings(p.settings)||
    !(i===0?txt(p.intent,4000):ident(p.actorId,official)&&ident(p.expectedOfficialRequestId,official)&&
      Number.isSafeInteger(p.expectedRevision)&&p.expectedRevision>=1&&p.expectedRevision<Number.MAX_SAFE_INTEGER&&txt(p.characterNotes,4000)))
  throw Error('NGS_ACTOR_PAYLOAD_INVALID');
 const body=actorCanonical(p);
 if(new TextEncoder().encode(body).length>44*1024)throw Error('NGS_ACTOR_PAYLOAD_INVALID');
 return body;
}
const obj=properties=>({type:'object',properties,required:Object.keys(properties),additionalProperties:false});
const string=(minLength,maxLength)=>({type:'string',minLength,maxLength});
const matching=pattern=>({type:'string',pattern});
const id=matching(officialPattern),nullable=v=>({anyOf:[{type:'null'},v]});
const slots=obj(Object.fromEntries(actorDirections.map(d=>[d,nullable(obj({folderPath:string(1,700)}))])));
const key=matching(motionKeyPattern);
const framePercent={type:'integer',minimum:0,maximum:100};
const durationMs={type:'integer',minimum:100,maximum:10000};
const motion=(p)=>({...obj({...p,framePercent,durationMs}),required:Object.keys(p)});
const speed={type:'integer',minimum:1,maximum:2000};
const settingsProps={name:string(1,100),npcId:matching(safeIdPattern),tts:nullable(obj({id:matching(safeIdPattern),sha256:matching('^[a-f0-9]{64}$')})),
 motions:{type:'array',maxItems:24,items:{anyOf:[motion({key,slots}),motion({key,variants:obj(Object.fromEntries(actorVariants.map(v=>[v,slots])))})]}},movement:obj({walkSpeed:speed,runSpeed:speed}),displayScalePercent:{type:'integer',minimum:1,maximum:400}};
const settings={...obj(settingsProps),required:Object.keys(settingsProps).filter(k=>!['movement','displayScalePercent'].includes(k))};
export const actorPayloadSchemas=actorSchemas.map((schema,i)=>obj({schemaVersion:{const:schema},projectId:{const:'binari'},settings,
 ...(i===0?{intent:string(1,4000)}:{actorId:id,expectedRevision:{type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER-1},
 expectedOfficialRequestId:id,characterNotes:string(1,4000)})}));
