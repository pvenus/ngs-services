const route='http://127.0.0.1:8030/v1/audio/ownership/workflow-tts/voice';
// PDS opt-in is enabled only after installing and verifying the local audio model.
export async function ttsVoiceReady(fetcher=fetch){
 try{
  const r=await fetcher(route,{redirect:'error',signal:AbortSignal.timeout(1200)});
  if(!r.ok||!r.headers.get('content-type')?.startsWith('application/json'))return false;
  const v=await r.json();
  return v?.enabled===true&&v?.schemaVersion==='workflow.audio-tts-voice-write.v1';
 }catch{return false;}
}
export async function ttsDialogueReady(fetcher=fetch){
 try{
  const response=await fetcher('http://127.0.0.1:8030/v1/audio/ownership/workflow-tts/dialogue',{method:'GET',signal:AbortSignal.timeout(1800),redirect:'error'});
  if(!response.ok)return false;
  const row=await response.json();
  return row?.enabled===true&&row.schemaVersion==='workflow.audio-tts-dialogue-write.v2';
 }catch{return false;}
}
