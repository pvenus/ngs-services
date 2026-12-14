export const storyTypes=Object.freeze(['story.generate','story.update','story.revise','story.derive','character.design','prop.document']);
export const storySchemas=Object.freeze(['ngs.story-generate.v1','ngs.story-update.v1','ngs.story-revise.v1','ngs.story-derive','ngs.character-design','ngs.prop-document']);
export const storyTask='story_script';
export const storyPds='/v1/stories/ownership/workflow-story';
export const storyRef=(id,isCharacter=false,parent=null,design=null,isProp=false)=>isProp?'binari/prop-documents/'+id+'/overview/metadata.json':isCharacter?
 'binari/character-plans/'+(parent?parent+'/plans/'+id:id+'/overview')+'/metadata.json':
 'binari/stories/'+(design?design.story.id+'/'+design.kind+'s/'+id:id+'/overview')+'/metadata.json';
export const storyRequestId=(p,oid)=>['regenerate','regenerate-plan','link-npc','link-images'].includes(p.action)&&[storySchemas[4],storySchemas[5]].includes(p.schemaVersion)?p.source.id:p.storyId??oid;
export const storyCharacterParent=p=>p.schemaVersion===storySchemas[4]&&p.action==='plan'?p.source.id:
 p.schemaVersion===storySchemas[4]&&p.action==='regenerate-plan'?p.parentId:null;
const slugPattern='^[a-z][a-z0-9_-]{0,63}$';
const officialPattern='^request\\.official\\.[a-f0-9]{64}$',hashPattern='^[a-f0-9]{64}$';
const slug=new RegExp(slugPattern,'u'),official=new RegExp(officialPattern,'u'),hash=new RegExp(hashPattern,'u');
const exact=(v,ks)=>v!==null&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===ks.length&&ks.every(k=>Object.hasOwn(v,k));
const txt=(v,max)=>typeof v==='string'&&v.length>0&&v.length<=max&&v===v.trim()&&!/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/u.test(v)&&v.isWellFormed();
const ident=(v,re)=>typeof v==='string'&&v===v.trim()&&re.test(v);
const canonical=value=>JSON.stringify(value,(_key,v)=>v!==null&&typeof v==='object'&&!Array.isArray(v)?
 Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
const size=v=>new TextEncoder().encode(v).length;
const castRoleId=x=>ident(x,slug);
export const storyNpcId=v=>typeof v==='string'&&/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$/u.test(v);
export function validStoryCast(v){
 if(!Array.isArray(v)||v.length>16)return false;
 const ids=new Set();
 return v.every(r=>exact(r,['id','label','description','npcId'])&&castRoleId(r.id)&&!ids.has(r.id)&&
  Boolean(ids.add(r.id))&&txt(r.label,100)&&txt(r.description,300)&&(r.npcId===null||storyNpcId(r.npcId)));
}
export function validStoryScript(v){
 if(!exact(v,['roles','beats'])||!Array.isArray(v.roles)||v.roles.length>32||!Array.isArray(v.beats)||v.beats.length<1||v.beats.length>128)return false;
 const roles=new Set(),beats=new Set();
 for(const r of v.roles){
  if(!exact(r,['id','label','description'])||!ident(r.id,slug)||roles.has(r.id)||!txt(r.label,100)||!txt(r.description,1000))return false;
  roles.add(r.id);
 }
 for(const b of v.beats){
  if(!exact(b,['id','kind','roleId','text','direction'])||!ident(b.id,slug)||beats.has(b.id)||!['dialogue','direction','cinematic'].includes(b.kind)||
   !txt(b.direction,1000)||!(b.kind==='dialogue'?roles.has(b.roleId)&&txt(b.text,4000):b.roleId===null&&b.text===''))return false;
  beats.add(b.id);
 }
 return size(canonical(v))<=40*1024;
}
export function validStoryBindings(v,script){
 if(!exact(v,['actors','cinematics','tts']))return false;
 for(const [name,owner,ref,pattern,ids] of [
  ['actors','roleId','actorId',official,script.roles.map(x=>x.id)],
  ['cinematics','beatId','cinematicId',official,script.beats.filter(x=>x.kind==='cinematic').map(x=>x.id)],
  ['tts','beatId','voiceId',official,script.beats.filter(x=>x.kind==='dialogue').map(x=>x.id)]]){
  const rows=v[name], allowed=new Set(ids),seen=new Set();
  if(!Array.isArray(rows)||rows.length>allowed.size)return false;
  for(const row of rows){
   if(!exact(row,name==='tts'?[owner,ref,'sha256']:[owner,ref])||!allowed.has(row[owner])||seen.has(row[owner])||
      !ident(row[ref],pattern)||name==='tts'&&!ident(row.sha256,hash))return false;
   seen.add(row[owner]);
  }
 }
 return true;
}
const characterLinks=v=>Array.isArray(v)&&v.length<=16&&new Set(v.map(r=>r?.id)).size===v.length&&
 v.every(r=>exact(r,['kind','id'])&&['character-overview','character-plan'].includes(r.kind)&&ident(r.id,official));

const propIds=v=>Array.isArray(v)&&v.length<=128&&new Set(v).size===v.length&&v.every(id=>typeof id==='string'&&id.length>=2&&id.length<=80&&id===id.trim()&&/^[a-z0-9]+(?:[-._][a-z0-9]+)*$/u.test(id));
const backgroundIds=v=>Array.isArray(v)&&v.length<=128&&new Set(v).size===v.length&&v.every(id=>typeof id==='string'&&id.length===82&&/^background\.layers\.[a-f0-9]{64}$/u.test(id));

const propDocumentIds=v=>Array.isArray(v)&&v.length<=128&&v.every((x=>ident(x,official)))&&new Set(v).size===v.length;
export function validateStory(v,type){
 if(type===storyTypes[5]){
  const mode=v?.action;
  if(!(['generate','regenerate','link-images'].includes(mode)&&exact(v,['schemaVersion','projectId','action','title','intent','source',...(mode==='link-images'?['imagePropIds']:[])])&&
   v.schemaVersion===storySchemas[5]&&v.projectId==='binari'&&txt(v.title,100)&&txt(v.intent,4000)&&
   (mode==='generate'?v.source===null:designPin(v.source))&&(mode!=='link-images'||propIds(v.imagePropIds))))throw Error('NGS_STORY_PAYLOAD_INVALID');
  return canonical(v);
 }
 if(v&&Object.hasOwn(v,'propDocumentReferences')){
  if(!(type===storyTypes[1]&&exact(v,['schemaVersion','projectId','storyId','expectedRevision','expectedOfficialRequestId','propDocumentReferences'])&&
   v.schemaVersion===storySchemas[1]&&v.projectId==='binari'&&(x=>ident(x,official))(v.storyId)&&(x=>ident(x,official))(v.expectedOfficialRequestId)&&
   Number.isSafeInteger(v.expectedRevision)&&v.expectedRevision>=1&&v.expectedRevision<Number.MAX_SAFE_INTEGER&&propDocumentIds(v.propDocumentReferences)))throw Error('NGS_STORY_PAYLOAD_INVALID');
  return canonical(v);
 }
 if(v&&Object.hasOwn(v,'propReferences')){
  if(!(type===storyTypes[1]&&exact(v,['schemaVersion','projectId','storyId','expectedRevision','expectedOfficialRequestId','propReferences'])&&
   v.schemaVersion===storySchemas[1]&&v.projectId==='binari'&&(x=>ident(x,official))(v.storyId)&&(x=>ident(x,official))(v.expectedOfficialRequestId)&&
   Number.isSafeInteger(v.expectedRevision)&&v.expectedRevision>=1&&v.expectedRevision<Number.MAX_SAFE_INTEGER&&propIds(v.propReferences)))throw Error('NGS_STORY_PAYLOAD_INVALID');
  return canonical(v);
 }
 if(v&&Object.hasOwn(v,'backgroundReferences')){
  if(!(type===storyTypes[1]&&exact(v,['schemaVersion','projectId','storyId','expectedRevision','expectedOfficialRequestId','backgroundReferences'])&&
   v.schemaVersion===storySchemas[1]&&v.projectId==='binari'&&(x=>ident(x,official))(v.storyId)&&(x=>ident(x,official))(v.expectedOfficialRequestId)&&
   Number.isSafeInteger(v.expectedRevision)&&v.expectedRevision>=1&&v.expectedRevision<Number.MAX_SAFE_INTEGER&&backgroundIds(v.backgroundReferences)))throw Error('NGS_STORY_PAYLOAD_INVALID');
  return canonical(v);
 }
 if(type===storyTypes[4]){
  if(!characterRequest(v))throw Error('NGS_STORY_PAYLOAD_INVALID');
  return canonical(v);
 }
 if(v&&Object.hasOwn(v,'storyReferences')){
  const {storyReferences}=v;
  if(type!==storyTypes[1]||!exact(v,['schemaVersion','projectId','storyId','expectedRevision','expectedOfficialRequestId','storyReferences'])||
    v.schemaVersion!==storySchemas[1]||v.projectId!=='binari'||!ident(v.storyId,official)||!ident(v.expectedOfficialRequestId,official)||
    !Number.isSafeInteger(v.expectedRevision)||v.expectedRevision<1||v.expectedRevision>=Number.MAX_SAFE_INTEGER||
    !Array.isArray(storyReferences)||storyReferences.length>16||new Set(storyReferences).size!==storyReferences.length||
    storyReferences.some(id=>!ident(id,official)||id===v.storyId))throw Error('NGS_STORY_PAYLOAD_INVALID');
  return canonical(v);
 }
 if(v&&Object.hasOwn(v,'characterReferences')){
  const {characterReferences}=v;
  if(type!==storyTypes[1]||!exact(v,['schemaVersion','projectId','storyId','expectedRevision','expectedOfficialRequestId','characterReferences'])||
    v.schemaVersion!==storySchemas[1]||v.projectId!=='binari'||!ident(v.storyId,official)||!ident(v.expectedOfficialRequestId,official)||
    !Number.isSafeInteger(v.expectedRevision)||v.expectedRevision<1||v.expectedRevision>=Number.MAX_SAFE_INTEGER||
    !characterLinks(characterReferences)||characterReferences.some(r=>r.id===v.storyId))
   throw Error('NGS_STORY_PAYLOAD_INVALID');
  return canonical(v);
 }
 if(v&&Object.hasOwn(v,'references')){
  const {references,...rest}=v;
  if(type===storyTypes[1]||!(validStoryReferences(references)||type===storyTypes[2]&&Array.isArray(references)&&!references.length)||references.some(r=>r.id===rest.storyId||[storyTypes[0],storyTypes[2]].includes(type)&&['chapter','dialogue'].includes(r.kind)||rest.design?.kind==='chapter')||
     size(canonical(v))>44*1024)throw Error('NGS_STORY_PAYLOAD_INVALID');
  validateStory(rest,type);return canonical(v);
 }
 if(type===storyTypes[3]){
  if(!derivedStory(v)||size(canonical(v))>44*1024)throw Error('NGS_STORY_PAYLOAD_INVALID');
  return canonical(v);
 }
 const i=storyTypes.indexOf(type),base=['schemaVersion','projectId'],pin=['storyId','expectedRevision','expectedOfficialRequestId'];
 const hasCast=v!==null&&typeof v==='object'&&Object.hasOwn(v,'cast');
 if(i<0||!exact(v,i===0?[...base,'title','intent',...(hasCast?['cast']:[])]:i===1?[...base,...pin,'script','bindings']:[...base,...pin,'instructions','cast',...(v&&Object.hasOwn(v,'title')?['title']:[])])||
  v.schemaVersion!==storySchemas[i]||v.projectId!=='binari'||!(
   i===0?txt(v.title,100)&&txt(v.intent,4000)&&(!hasCast||validStoryCast(v.cast)):
   ident(v.storyId,official)&&ident(v.expectedOfficialRequestId,official)&&
    Number.isSafeInteger(v.expectedRevision)&&v.expectedRevision>=1&&v.expectedRevision<Number.MAX_SAFE_INTEGER&&
    (i===1?validStoryScript(v.script)&&validStoryBindings(v.bindings,v.script):(!Object.hasOwn(v,'title')||txt(v.title,100))&&txt(v.instructions,4000)&&validStoryCast(v.cast))))
  throw Error('NGS_STORY_PAYLOAD_INVALID');
 const raw=canonical(v);
 if(size(raw)>44*1024)throw Error('NGS_STORY_PAYLOAD_INVALID');
 return raw;
}
const obj=properties=>({type:'object',properties,required:Object.keys(properties),additionalProperties:false});
const str=(minLength,maxLength)=>({type:'string',minLength,maxLength});
const match=pattern=>({type:'string',pattern});
const array=(items,minItems,maxItems)=>({type:'array',items,minItems,maxItems});
const id=match(officialPattern),slugSchema=match(slugPattern);
const dialogue=obj({id:slugSchema,kind:{const:'dialogue'},roleId:slugSchema,text:str(1,4000),direction:str(1,1000)});
const cue=obj({id:slugSchema,kind:{enum:['direction','cinematic']},roleId:{type:'null'},text:{const:''},direction:str(1,1000)});
export const storyScriptSchema=obj({roles:array(obj({id:slugSchema,label:str(1,100),description:str(1,1000)}),0,32),
 beats:array({oneOf:[dialogue,cue]},1,128)});
const bindingSchema=obj({actors:array(obj({roleId:slugSchema,actorId:id}),0,32),
 cinematics:array(obj({beatId:slugSchema,cinematicId:id}),0,128),
 tts:array(obj({beatId:slugSchema,voiceId:id,sha256:match(hashPattern)}),0,128)});
const castSchema=array(obj({id:slugSchema,label:str(1,100),description:str(1,300),
 npcId:{oneOf:[match('^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$'),{type:'null'}]}}),0,16);
const envelope=(i,fields)=>obj({schemaVersion:{const:storySchemas[i]},projectId:{const:'binari'},...fields});
const primary={title:str(1,100),intent:str(1,4000)};
const pin={storyId:id,expectedRevision:{type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER-1},expectedOfficialRequestId:id};
const designPinSchema=obj({id,revision:pin.expectedRevision,officialRequestId:id});
const chapterDesign=obj({kind:{const:'chapter'},story:designPinSchema,chapter:{type:'null'}});
const dialogueDesign=obj({kind:{const:'dialogue'},story:designPinSchema,chapter:designPinSchema});
const baseStoryPayloadSchemas=[{oneOf:[envelope(0,primary),envelope(0,{...primary,cast:castSchema})]},
 envelope(1,{...pin,script:storyScriptSchema,bindings:bindingSchema}),
 {oneOf:[envelope(2,{...pin,instructions:str(1,4000),cast:castSchema}),
  envelope(2,{...pin,instructions:str(1,4000),cast:castSchema,title:primary.title})]},
 {oneOf:[envelope(3,{...primary,design:chapterDesign}),envelope(3,{...primary,...pin,design:chapterDesign}),envelope(3,{...primary,design:dialogueDesign,cast:castSchema})]}];

const designId=(id=>ident(id,official));
const designPin=p=>exact(p,['id','revision','officialRequestId'])&&designId(p.id)&&designId(p.officialRequestId)&&Number.isSafeInteger(p.revision)&&p.revision>=1;
export function validStoryDesign(v){
 return exact(v,['kind','story','chapter'])&&designPin(v.story)&&
 (v.kind==='chapter'?v.chapter===null:v.kind==='dialogue'&&designPin(v.chapter)&&v.chapter.id!==v.story.id);
}
const derivedStory=v=>v?.design?.kind==='chapter'?
 exact(v,['schemaVersion','projectId','title','intent','design',...(Object.hasOwn(v,'storyId')?['storyId','expectedRevision','expectedOfficialRequestId']:[])])&&
 v.schemaVersion===storySchemas[3]&&v.projectId==='binari'&&txt(v.title,100)&&txt(v.intent,4000)&&validStoryDesign(v.design)&&
 (!Object.hasOwn(v,'storyId')||v.storyId!==v.design.story.id&&designPin({id:v.storyId,revision:v.expectedRevision,officialRequestId:v.expectedOfficialRequestId})&&v.expectedRevision<Number.MAX_SAFE_INTEGER):
 exact(v,['schemaVersion','projectId','title','intent','design','cast'])&&v.schemaVersion===storySchemas[3]&&
 v.projectId==='binari'&&txt(v.title,100)&&txt(v.intent,4000)&&validStoryDesign(v.design)&&validStoryCast(v.cast)&&
 v.cast.length>0&&new Set(v.cast.map(x=>x.npcId).filter(Boolean)).size===v.cast.filter(x=>x.npcId!==null).length;

export const validStoryReferences=refs=>Array.isArray(refs)&&refs.length>=1&&refs.length<=16&&
 new Set(refs.map(r=>r?.id)).size===refs.length&&refs.every(r=>exact(r,['id','revision','officialRequestId','kind'])&&
  ['story','chapter','dialogue','character-overview','character-plan'].includes(r.kind)&&designPin({id:r.id,revision:r.revision,officialRequestId:r.officialRequestId}));

const referencesSchema=array(obj({...designPinSchema.properties,kind:{enum:['story','chapter','dialogue','character-overview','character-plan']}}),1,16);
const storyLinkKinds={enum:['story','character-overview','character-plan']};
const initialReferencesSchema=array(obj({...designPinSchema.properties,kind:storyLinkKinds}),1,16);
const reviseReferencesSchema=array(obj({...designPinSchema.properties,kind:storyLinkKinds}),0,16);
const withReferences=(v,refs)=>v.oneOf?{oneOf:v.oneOf.map(row=>withReferences(row,refs))}:{...v,properties:{...v.properties,references:refs}};
export const storyPayloadSchemas=[
 ...baseStoryPayloadSchemas.map((v,i)=>{
  if(i===3)return {oneOf:[...v.oneOf.slice(0,2),withReferences(v.oneOf[2],referencesSchema)]};
  if(i!==1)return withReferences(v,i===0?initialReferencesSchema:i===2?reviseReferencesSchema:referencesSchema);
  const {script,bindings,...base}=v.properties;
  return {oneOf:[v,obj({...base,characterReferences:array(obj({id,kind:{enum:['character-overview','character-plan']}}),0,16)}),
   obj({...base,propDocumentReferences:array(id,0,128)}),obj({...base,storyReferences:array(id,0,16)})]};
 }),
 {oneOf:[
  envelope(4,{...primary,action:{enum:['generate','regenerate','plan']},
   source:{oneOf:[designPinSchema,{type:'null'}]},sourceNpcId:{oneOf:[match('^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$'),{type:'null'}]}}),
  envelope(4,{...primary,action:{const:'link-npc'},source:designPinSchema,sourceNpcId:{type:'null'},imageNpcIds:{type:'array',items:match('^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$'),uniqueItems:true}}),
  envelope(4,{...primary,action:{const:'regenerate-plan'},source:designPinSchema,sourceNpcId:{type:'null'},parentId:id}),
 ]},
 {oneOf:[
  envelope(5,{...primary,action:{const:'generate'},source:{type:'null'}}),
  envelope(5,{...primary,action:{const:'regenerate'},source:designPinSchema}),
  envelope(5,{...primary,action:{const:'link-images'},source:designPinSchema,imagePropIds:array(match('^[a-z0-9]+(?:[-._][a-z0-9]+)*$'),0,128)}),
 ]},
];

export const characterRoot='character-plans';
export const validCharacterRecord=v=>exact(v,['kind','category','base','sourceNpcId',...(v&&Object.hasOwn(v,'imageNpcIds')?['imageNpcIds']:[])])&&
 (!Object.hasOwn(v,'imageNpcIds')||v.kind==='overview'&&validCharacterImageLinks(v.imageNpcIds)&&v.imageNpcIds.length>0)&&
 (v.sourceNpcId===null||storyNpcId(v.sourceNpcId))&&
 (v.kind==='overview'?v.category===null&&v.base===null:v.kind==='plan'&&(v.category===null||txt(v.category,100))&&designPin(v.base));
const validCharacterImageLinks=ids=>Array.isArray(ids)&&ids.every(storyNpcId)&&new Set(ids).size===ids.length&&JSON.stringify(ids).length<=32*1024;
function characterRequest(v){
 const mode=v?.action;
 return exact(v,['schemaVersion','projectId','action','title','intent','source','sourceNpcId',...(mode==='regenerate-plan'?['parentId']:mode==='link-npc'?['imageNpcIds']:[])])&&
 v.schemaVersion===storySchemas[4]&&v.projectId==='binari'&&txt(v.title,100)&&txt(v.intent,4000)&&
 (v.sourceNpcId===null||storyNpcId(v.sourceNpcId))&&
 (mode==='generate'?v.source===null:mode==='link-npc'?designPin(v.source)&&v.sourceNpcId===null&&validCharacterImageLinks(v.imageNpcIds):mode==='regenerate'?designPin(v.source):
  ['plan','regenerate-plan'].includes(mode)&&designPin(v.source)&&v.sourceNpcId===null&&
  (mode==='plan'||designId(v.parentId)&&v.parentId!==v.source.id));
}
