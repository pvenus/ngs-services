/** One locally generated sound effect; distinct from composition and separation. */
export const audioEffectType='audio.effect.generate';
export const audioEffectSchema='ngs.audio-effect-generate.v1';
export const audioEffectTask='audio_effect_generate';
export const audioEffectTrimType='audio.effect.trim';
export const audioEffectTrimTask='audio_effect_trim';
export const audioEffectStageRef=(id,hash)=>'workflow-stage/audio-effect/'+id+'/'+hash+'.wav';
export const audioEffectInvalid='NGS_AUDIO_EFFECT_PAYLOAD_INVALID';
export const audioEffectRef=id=>'canonical-files/binari/audio/effect/'+id+'/metadata.json';
export const audioEffectRefs=id=>['canonical-files/binari/effect/'+id+'/metadata.json',audioEffectRef(id)];
const fields=['durationSeconds','projectId','prompt','schemaVersion','title'];
const text=(v,max,control)=>typeof v==='string'&&v.isWellFormed()&&v===v.trim()&&[...v].length>0&&[...v].length<=max&&!control.test(v);
export function validateAudioEffect(v,projectId){
 if(!v||typeof v!=='object'||Array.isArray(v)||Object.keys(v).length!==fields.length||
   !fields.every(k=>Object.hasOwn(v,k))||projectId!=='binari'||v.projectId!==projectId||
   v.schemaVersion!==audioEffectSchema||!Number.isFinite(v.durationSeconds)||v.durationSeconds<.25||v.durationSeconds>8||
   !text(v.title,120,/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/u)||
   !text(v.prompt,2000,/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/u))throw Error(audioEffectInvalid);
 return JSON.stringify(Object.fromEntries(fields.map(k=>[k,v[k]])));
}
export const audioEffectPayload={type:'object',additionalProperties:false,required:fields,properties:{
 schemaVersion:{const:audioEffectSchema},projectId:{const:'binari'},durationSeconds:{type:'number',minimum:.25,maximum:8},
 title:{type:'string',minLength:1,maxLength:120},prompt:{type:'string',minLength:1,maxLength:2000},
}};
