// Project profile adapter for the existing RS → Planner → worker task graph.
import {canonical,sha} from './envelope.mjs';
import {readFileSync,lstatSync,realpathSync,readdirSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {homedir} from 'node:os';
export const cardProject='card-company';
export const cardTypes=Object.freeze(['concept.category.workflow','card.character.generate','card.frame.generate','card.original.generate','card.variant.generate','deck.overview.generate','deck.card-detail.generate']);
const documents=new Set(['concept.category.workflow','deck.overview.generate','deck.card-detail.generate']);
export function cardPlan(row,payload){
 const count=documents.has(row.requestType)?1:row.payload.count;
 if(row.projectId!==cardProject||!cardTypes.includes(row.requestType)||!Number.isSafeInteger(count)||count<1||count>100)throw Error('WORKFLOW_ROW_INVALID');
 return {payload,tasks:Array.from({length:count},(_,i)=>{
  const key='card_authoring_'+(i+1);
  return {id:'workflow.task.'+sha(canonical([row.officialRequestId,key])),key,type:'card.authoring',workerType:documents.has(row.requestType)?'document':'image',dependsOn:null,input:{ordinal:i+1,total:count}};
 })};
}
export const cardRoot=()=>resolve(homedir(),'Workspaces','NGS','data','card-company');
// The task result is an immutable publication receipt, stored beside the
// current asset, not a fabricated RS ID. Verify that exact receipt and original.
export function verifyCardPublication(root,{officialRequestId,taskId,resultRef}){
 try{
  const pattern=/^card-company\/publication\/([a-f0-9]{64})\.json$/;
  const matched=pattern.exec(resultRef);if(!matched||taskId!=='workflow.task.'+matched[1])return false;
  const receipt=join(root,'publications',matched[1]+'.json');
  if(realpathSync(receipt)!==receipt||!lstatSync(receipt).isFile())return false;
  const r=JSON.parse(readFileSync(receipt,'utf8'));
  if(r.officialRequestId!==officialRequestId||r.taskId!==taskId||!/^([a-z]+)\.[a-f0-9-]{36}$/.test(r.assetId)||!Number.isSafeInteger(r.revision)||r.revision<1||! /^[a-f0-9]{64}$/.test(r.sha256))return false;
  const kind=r.assetId.split('.')[0],roots={concept:'master-concepts',frame:'ui-assets',character:'characters',card:'cards',deck:'decks'};
  const folder=kind==='variant'&&/^card\.[a-f0-9-]{36}$/.test(r.parentId)?join(root,'cards',r.parentId,'variants',r.assetId):kind==='detail'&&/^deck\.[a-f0-9-]{36}$/.test(r.parentId)?join(root,'decks',r.parentId,'card-details',r.assetId):roots[kind]?join(root,roots[kind],r.assetId,...(kind==='deck'?['overview']:[])):null;
  if(!folder)return false;
  const file=join(folder,kind==='concept'?'concept.md':kind==='deck'?'overview.md':kind==='detail'?'detail.md':'source.png');
  const metadata=join(folder,'metadata.json');
  if(realpathSync(file)!==file||realpathSync(metadata)!==metadata)return false;
  const m=JSON.parse(readFileSync(metadata,'utf8'));
  if(m.id!==r.assetId||!Number.isSafeInteger(m.revision)||m.revision<r.revision||sha(readFileSync(file))!==m.sha256)return false;
  if(m.revision===r.revision)return m.sha256===r.sha256;
  // Later approved document revisions may publish before the prior RS
  // completion acknowledgement. Prove the historical pin through each
  // immutable publication receipt rather than copying old original bytes.
  const versions=new Map();
  for(const name of readdirSync(join(root,'publications'))){
   if(!/^[a-f0-9]{64}\.json$/.test(name))continue;
   const path=join(root,'publications',name);if(realpathSync(path)!==path)continue;
   const x=JSON.parse(readFileSync(path,'utf8'));
   if(x.assetId===r.assetId&&x.taskId==='workflow.task.'+name.slice(0,-5)&&x.revision>r.revision&&x.revision<=m.revision)versions.set(x.revision,x);
  }
  let current={id:m.id,revision:m.revision,sha256:m.sha256};
  while(current.revision>r.revision){
   const x=versions.get(current.revision);if(!x||x.sha256!==current.sha256||x.previous?.id!==r.assetId||x.previous.revision!==current.revision-1)return false;current=x.previous;
  }
  return current.sha256===r.sha256;
 }catch{return false;}
}
