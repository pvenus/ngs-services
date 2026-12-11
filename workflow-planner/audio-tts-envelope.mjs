import {canonical,sha} from './envelope.mjs';

export const ttsVoiceType='audio.tts.voice.generate';
export const ttsVoiceModels=Object.freeze(['qwen3-tts','voxcpm2']);
export const ttsDialogueType='audio.tts.dialogue.generate';
export const ttsInvalid='NGS_AUDIO_TTS_PAYLOAD_INVALID';
export const ttsSchema=Object.freeze({
 [ttsVoiceType]:'ngs.audio-tts-voice.v1',
 [ttsDialogueType]:'ngs.audio-tts-dialogue.v1',
});
export const ttsTask=Object.freeze({[ttsVoiceType]:'tts_voice_generate',[ttsDialogueType]:'tts_dialogue_generate'});
export const ttsTypes=Object.keys(ttsSchema);
export const ttsRef=id=>'canonical-files/binari/tts/'+id+'/metadata.json';
const exact=(v,k)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===k.length&&k.every(x=>Object.hasOwn(v,x));
const idPattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$',shaPattern='^[a-f0-9]{64}$';
const matches=(v,p)=>typeof v==='string'&&new RegExp(p,'u').test(v);
const publishedId='^request\\.official\\.[a-f0-9]{64}$';
const pin=v=>exact(v,['id','sha256'])&&matches(v.id,publishedId)&&matches(v.sha256,shaPattern);
const text=(v,n)=>typeof v==='string'&&v.isWellFormed()&&v.length>0&&v.trim()===v&&v.normalize('NFC')===v&&
 !/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/u.test(v)&&Buffer.byteLength(v)<=n;
const INLINE_PREFIX='큐시트: ', INLINE_TAG=/(?<!\S)\[([A-Za-z]+(?:[ -][A-Za-z]+){0,3})\] /gu;
function directDirection(direction,spoken){
 if(direction==='')return true;
 if(typeof direction!=='string')return false;
 if(!direction.startsWith(INLINE_PREFIX))return text(direction,3200);
 if(!text(direction,16384))return false;
 const payload=direction.slice(INLINE_PREFIX.length), tags=[...payload.matchAll(INLINE_TAG)];
 return tags.length>0&&tags.every(x=>x[1].length<=32)&&payload.replace(INLINE_TAG,'')===spoken;
}
const ID={type:'string',pattern:idPattern},SHA={type:'string',pattern:shaPattern};
const object=properties=>({type:'object',additionalProperties:false,required:Object.keys(properties),properties});
const pinSchema=object({id:{type:'string',pattern:publishedId},sha256:SHA});
const schema=(type,properties)=>object({schemaVersion:{const:ttsSchema[type]},projectId:{const:'binari'},...properties});
export const ttsPayload={
 [ttsVoiceType]:schema(ttsVoiceType,{model:{type:'string',enum:ttsVoiceModels},label:{type:'string',minLength:1,maxLength:160},referenceText:{type:'string',minLength:1,maxLength:1100},voiceDirection:{type:'string',minLength:1,maxLength:3200}}),
 [ttsDialogueType]:{oneOf:[
  schema(ttsDialogueType,{actorId:{type:'string',pattern:publishedId},npcId:ID,story:pinSchema,lineId:ID,lineTextSha256:SHA,voice:pinSchema}),
  schema(ttsDialogueType,{actorId:{type:'string',pattern:publishedId},npcId:ID,story:pinSchema,lineId:ID,lineTextSha256:SHA,voice:pinSchema,performanceRequest:{type:'string',minLength:1,maxLength:3200}}),
  schema(ttsDialogueType,{mode:{const:'direct'},actorId:{type:'string',pattern:publishedId},npcId:ID,text:{type:'string',minLength:1,maxLength:3200},direction:{type:'string',maxLength:16384},voice:pinSchema}),
 ]},
};
export function validateTts(v,project,type){
 const wire=type===ttsDialogueType?ttsPayload[type].oneOf[v?.mode==='direct'?2:Object.hasOwn(v??{},'performanceRequest')?1:0]:ttsPayload[type];
 if(!wire||!exact(v,wire.required)||v.projectId!==project||project!=='binari'||v.schemaVersion!==ttsSchema[type]||
  !(type===ttsVoiceType?ttsVoiceModels.includes(v.model)&&text(v.label,160)&&text(v.referenceText,1100)&&/[가-힣]/u.test(v.referenceText)&&text(v.voiceDirection,3200):
   matches(v.actorId,publishedId)&&matches(v.npcId,idPattern)&&pin(v.voice)&&(v.mode==='direct'?
    text(v.text,3200)&&/[가-힣]/u.test(v.text)&&!/[\[\]\r\n\t]/u.test(v.text)&&directDirection(v.direction,v.text):
    matches(v.lineId,idPattern)&&pin(v.story)&&matches(v.lineTextSha256,shaPattern)&&(!Object.hasOwn(v,'performanceRequest')||text(v.performanceRequest,3200)))))
  throw Error(ttsInvalid);
 return canonical(v);
}

export function buildTtsPlan(row,payload=validateTts(row.payload,row.projectId,row.requestType),{historicalVoice=false}={}){
 if(!/^request\.official\.[a-f0-9]{64}$/u.test(row.officialRequestId)||ttsSchema[row.requestType]!==row.schemaVersion||sha(payload)!==row.payloadSha256)
  throw Error(ttsInvalid);
 const key=ttsTask[row.requestType];
 return {payload,tasks:[{id:'workflow.task.'+sha(canonical([row.officialRequestId,key])),key,type:row.requestType,
  workerType:'audio',dependsOn:null,input:row.requestType===ttsVoiceType&&!historicalVoice?{language:'ko',model:JSON.parse(payload).model}:{language:'ko'}}]};
}
