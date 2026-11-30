/** Explicit owner-local continuation of already published sources. Nothing is
 * discovered in the new-request UI, and a grant never permits another payload. */
import {closeSync,constants,fstatSync,openSync,readFileSync} from 'node:fs';
import {join} from 'node:path';
import {createHash,timingSafeEqual} from 'node:crypto';
import {canonicalNpcScale,npcScaleTypes} from './npc-animation-scale-envelope.mjs';

export const continuationFileName='npc-scale-continuation.private.json';
export function localScaleContinuation(directory,clock=Date.now){
 return value=>{
  if(value?.sourceId!=='local'||!npcScaleTypes.includes(value.requestType)||
    !/^ngs\.local\.[a-f0-9-]{36}$/u.test(value.idempotencyKey))return false;
  let fd;
  try{
   fd=openSync(join(directory,continuationFileName),constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
   const st=fstatSync(fd);
   if(!st.isFile()||st.uid!==process.getuid()||(st.mode&0o7777)!==0o600||st.nlink!==1||st.size>4096)return false;
   const grant=JSON.parse(readFileSync(fd,'utf8')),now=clock();
   if(!grant||Object.keys(grant).length!==3||grant.schemaVersion!=='ngs.local-scale-continuation.v1'||
      !Number.isSafeInteger(grant.expiresAt)||grant.expiresAt<now||grant.expiresAt>now+10*60_000||
      typeof grant.requestSha256!=='string'||!(/^[a-f0-9]{64}$/u).test(grant.requestSha256))return false;
   const payload=canonicalNpcScale(value.payload,'binari',value.requestType);
   const hash=createHash('sha256').update(JSON.stringify([value.idempotencyKey,value.requestType,payload])).digest();
   return timingSafeEqual(hash,Buffer.from(grant.requestSha256,'hex'));
  }catch{return false;}
  finally{if(fd!==undefined)closeSync(fd);}
 };
}
