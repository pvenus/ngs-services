// Existing authorized Local NGS transport; no separate listener.
import {CardStore} from './store.mjs';import {openCardWorkflow} from './workflow-task.mjs';import {selectWorker} from './contract.mjs';
import {resolve,join} from 'node:path';import {existsSync,readFileSync} from 'node:fs';import {pathToFileURL} from 'node:url';
export async function createCardProjectFeature({root,rendererModule,renderer:injected=null,documentRenderer:injectedDocument=null,workflowDb}={}){
 const store=new CardStore(root);const workflow=workflowDb?openCardWorkflow(workflowDb):null;let renderer=injected,document=injectedDocument,closeRenderer=null,busy=false,active=null,closing=false;
 if(rendererModule){const m=await import(pathToFileURL(resolve(rendererModule)));closeRenderer=m.close;if(!renderer&&await m.probe())renderer=m.createRenderer();if(!document&&m.createDocumentRenderer&&await m.probeDocument())document=m.createDocumentRenderer();}
 const header=join(store.root,'project.json');if(!existsSync(header))store.atomic(header,JSON.stringify({id:'card-company',name:'DECK//HACK (가칭)',profile:'card-company',categories:['concept','frame','character','card','deck']},null,2));const registration=JSON.parse(readFileSync(header,'utf8'));if(registration.id!=='card-company'||registration.profile!=='card-company')throw Error('CARD_PROJECT_REGISTRATION_INVALID');const profile={projectId:registration.id,name:registration.name,iconUrl:null,needsRefresh:false};
 async function tick(){
  const available=[...(renderer?['image']:[]),...(document?['document']:[])];
  if(closing||busy||!available.length||!workflow)return;busy=true;
  let row,j;
  try{
   row=workflow.claim(available);if(!row)return;active=new AbortController();
   j=store.startOfficialTask(store.prepareOfficialTask(row));
   if(j.status!=='complete'){
    const worker=selectWorker(j.operation);if(worker.id!==j.worker||row.worker_type!==(worker.worker==='card-image'?'image':'document'))throw Error('CARD_WORKER_BINDING_CHANGED');
    const run=worker.worker==='card-image'?renderer:document;if(!run)throw Error('CARD_WORKER_UNAVAILABLE');
    store.publish(j,await run(store.workerData(j),{signal:active.signal}));
   }
   workflow.finish(row,store.publication(j));
  }catch(e){if(j)store.fail(j,e);if(row)workflow.fail(row,e);else throw e}
  finally{active=null;busy=false;if(closing){store.db.close();workflow?.close()}}
 }

 const timer=setInterval(()=>tick().catch(e=>console.error('card worker:',e.message)),800);timer.unref();
 return {profile,state:()=>{const {jobs:internal,...state}=store.state();return {...state,workerReady:!!renderer&&!!workflow,documentWorkerReady:!!document&&!!workflow}},image:id=>store.image(id),preflight:v=>store.preflight(v),close(){if(closing)return;closing=true;clearInterval(timer);active?.abort();closeRenderer?.();if(!busy){store.db.close();workflow?.close()}}};
}
