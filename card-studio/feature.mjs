// Existing authorized Local NGS transport; no separate listener.
import {CardStore} from './store.mjs';import {selectWorker} from './contract.mjs';
import {resolve,join} from 'node:path';import {existsSync,readFileSync} from 'node:fs';import {pathToFileURL} from 'node:url';
export async function createCardProjectFeature({root,rendererModule,renderer:injected=null,documentRenderer:injectedDocument=null}={}){
 const store=new CardStore(root);let renderer=injected,document=injectedDocument,closeRenderer=null,busy=false,active=null,closing=false;
 if(rendererModule){const m=await import(pathToFileURL(resolve(rendererModule)));closeRenderer=m.close;if(!renderer&&await m.probe())renderer=m.createRenderer();if(!document&&m.createDocumentRenderer&&await m.probeDocument())document=m.createDocumentRenderer();}
 const header=join(store.root,'project.json');if(!existsSync(header))store.atomic(header,JSON.stringify({id:'card-company',name:'DECK//HACK (가칭)',profile:'card-company',categories:['concept','frame','character','card','deck']},null,2));const registration=JSON.parse(readFileSync(header,'utf8'));if(registration.id!=='card-company'||registration.profile!=='card-company')throw Error('CARD_PROJECT_REGISTRATION_INVALID');const profile={projectId:registration.id,name:registration.name,iconUrl:null,needsRefresh:false};
 async function tick(){
  const available=[...(renderer?['card-image']:[]),...(document?['card-document']:[])];
  if(closing||busy||!available.length)return;busy=true;
  try{const j=store.claim(available);if(!j)return;active=new AbortController();
   try{const worker=selectWorker(j.operation);if(worker.id!==j.worker)throw Error('CARD_WORKER_BINDING_CHANGED');const run=worker.worker==='card-image'?renderer:document;if(!run)throw Error('CARD_WORKER_UNAVAILABLE');
    store.publish(j,await run(store.workerData(j),{signal:active.signal}));
   }catch(e){store.fail(j,e)}finally{active=null}
  }finally{busy=false;if(closing)store.db.close()}
 }
 const timer=setInterval(()=>tick().catch(e=>console.error('card worker:',e.message)),800);timer.unref();
 return {profile,state:()=>({...store.state(),workerReady:!!renderer,documentWorkerReady:!!document}),image:id=>store.image(id),mutate(action,v){switch(action){case 'request':return store.request(v);case 'import':return store.importAsset(v,Buffer.from(v.base64??'','base64'));case 'job':return store.transition(v.id,v.action);default:throw Error('CARD_ACTION_UNSUPPORTED')}},close(){if(closing)return;closing=true;clearInterval(timer);active?.abort();closeRenderer?.();if(!busy)store.db.close()}};
}
