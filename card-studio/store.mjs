import {DatabaseSync} from 'node:sqlite';
import {mkdirSync,writeFileSync,readFileSync,renameSync,existsSync,realpathSync,rmSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {PROJECT,categories,operations,selectWorker,id,safeId,hash,text,validateBatch,workerInput,knowledge,pin,validPin,validateDocument} from './contract.mjs';
import {inspectPNG} from './png.mjs';
const now=()=>new Date().toISOString(),json=JSON.stringify,parse=r=>r?JSON.parse(r.record):null;
const documentKind=k=>['concept','deck','detail'].includes(k);
const imageKind=k=>['character','frame','card','variant'].includes(k);
export class CardStore{
 constructor(root){
  this.root=resolve(root);if(!this.root.endsWith('/card-company'))throw Error('CARD_PROJECT_ROOT_REQUIRED');
  mkdirSync(this.root,{recursive:true,mode:0o700});if(realpathSync(this.root)!==this.root)throw Error('CARD_PROJECT_ROOT_SYMLINK');
  for(const c of Object.values(categories))mkdirSync(join(this.root,c.root),{recursive:true,mode:0o700});
  this.db=new DatabaseSync(join(this.root,'catalog.sqlite'));this.db.exec('PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000; CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY,kind TEXT NOT NULL,record TEXT NOT NULL); CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,status TEXT NOT NULL,record TEXT NOT NULL);');
  this.db.prepare("UPDATE jobs SET status='interrupted',record=json_set(record,'$.status','interrupted','$.error','PROCESS_INTERRUPTED') WHERE status='running'").run();
 }
 atomic(path,bytes){const t=path+'.'+id('temp');writeFileSync(t,bytes,{mode:0o600,flag:'wx'});renameSync(t,path)}
 path(kind,assetId,parentId){
  if(!safeId(assetId)||!assetId.startsWith(kind+'.'))throw Error('CARD_ID_INVALID');
  if(kind==='variant'){if(!safeId(parentId)||!parentId.startsWith('card.'))throw Error('CARD_PARENT_INVALID');return join(this.root,'cards',parentId,'variants',assetId);}
  if(kind==='detail'){if(!safeId(parentId)||!parentId.startsWith('deck.'))throw Error('CARD_PARENT_INVALID');return join(this.root,'decks',parentId,'card-details',assetId);}
  if(!categories[kind])throw Error('CARD_ID_INVALID');
  return join(this.root,categories[kind].root,assetId,...(kind==='deck'?['overview']:[]));
 }
 file(r){return join(this.path(r.kind,r.id,r.parentId),r.kind==='deck'?'overview.md':r.kind==='detail'?'detail.md':r.kind==='concept'?'concept.md':'source.png');}
 saveRecord(r){
  const folder=this.path(r.kind,r.id,r.parentId);mkdirSync(folder,{recursive:true,mode:0o700});
  const metadata={...r};delete metadata.markdown;this.atomic(join(folder,'metadata.json'),json(metadata,null,2));
  this.db.prepare('INSERT INTO records VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET record=excluded.record').run(r.id,r.kind,json(documentKind(r.kind)?metadata:r));return r;
 }
 record(i){if(!safeId(i))throw Error('CARD_ID_INVALID');const r=parse(this.db.prepare('SELECT record FROM records WHERE id=?').get(i));if(r&&documentKind(r.kind)){const markdown=readFileSync(this.file(r),'utf8');if(hash(markdown)!==r.sha256)throw Error('CARD_DOCUMENT_HASH_MISMATCH');return {...r,markdown};}return r;}
 resolvePin(p,kinds){
  if(!validPin(p))throw Error('CARD_REFERENCE_INVALID');const r=this.record(p.id);
  if(!r||!kinds.includes(r.kind)||r.revision!==p.revision||r.sha256!==p.sha256)throw Error('CARD_REFERENCE_CHANGED');return r;
 }
 concept(v){
  const current=v.id?this.record(v.id):null;if(v.id&&(!current||current.kind!=='concept'||current.revision!==v.expectedRevision))throw Error('CARD_CONCEPT_REVISION_CONFLICT');
  const r={id:current?.id??id('concept'),kind:'concept',project:PROJECT,title:text(v.title,'CARD_TITLE',120),markdown:text(v.markdown,'CARD_CONCEPT',12000),revision:(current?.revision??0)+1,updatedAt:now()};r.sha256=hash(r.markdown);
  const dir=this.path(r.kind,r.id);mkdirSync(dir,{recursive:true,mode:0o700});this.atomic(this.file(r),r.markdown);return this.saveRecord(r);
 }
 enqueue(v,official=null){
  const b=validateBatch(v),concept=this.record(b.conceptId);if(!concept||concept.kind!=='concept')throw Error('CARD_CONCEPT_REQUIRED');
  const source=b.source?this.resolvePin(b.source,['card']):null;if(source)this.image(source.id);
  const worker=selectWorker(operations[b.kind]),batchId=id('batch'),created=now(),jobs=[];
  this.db.exec('BEGIN IMMEDIATE');try{
   for(let n=1;n<=b.count;n++){
    const assetId=id(b.kind),job={id:id('job'),batchId,assetId,kind:b.kind,...(source?{parentId:source.id}:{}),status:'queued',operation:operations[b.kind],worker:worker.id,...(official?{officialKey:official.officialKey,officialDigest:official.officialDigest}:{}),input:workerInput(b.kind,b.title,b.brief,concept,n,b.count,source?pin(source):null),createdAt:created,attempts:0};
    this.putJob(job);jobs.push(job);
   }this.db.exec('COMMIT');
  }catch(e){this.db.exec('ROLLBACK');throw e}return {batchId,jobs};
 }
 request(command){
  const request=command?.payload,key=command?.idempotencyKey;
  if(typeof key!=='string'||!/^[a-f0-9-]{36}$/.test(key)||request?.projectId!==PROJECT)throw Error('REQUEST_SUBMIT_INVALID');
  const digest=hash(json(command)),prior=this.db.prepare("SELECT record FROM jobs WHERE json_extract(record,'$.officialKey')=? ORDER BY rowid LIMIT 1").get(key);
  if(prior){const j=parse(prior);if(j.officialDigest!==digest)throw Error('OFFICIAL_REQUEST_IDEMPOTENCY_CONFLICT');return {officialRequestId:j.id,status:'registered'};}
  const official={officialKey:key,officialDigest:digest};
  if(command.requestType==='concept.category.workflow'){
   if(!['add','update'].includes(request.operation))throw Error('CONCEPT_CATEGORY_REQUEST_INVALID');
   let target;
   if(request.operation==='update'){
    target={id:request.categoryId,revision:request.expectedRevision,sha256:request.expectedSha256};
    try{this.resolvePin(target,['concept'])}catch{throw Error('CONCEPT_CATEGORY_TARGET_CHANGED')}
   }
   const intake=this.enqueueDocument({kind:'concept',title:request.title,brief:request.operation==='add'?request.outline:request.requirements,references:[],...(target?{target}:{})},{...official,conceptRequest:request});
   return {officialRequestId:intake.jobs[0].id,status:'registered'};
  }
  const {projectId,...input}=request;
  const operation=operations[input.kind];
  if(!operation||operation!==command.requestType||input.kind==='concept')throw Error('CARD_REQUEST_UNSUPPORTED');
  const allowed=documentKind(input.kind)?['kind','title','brief','conceptId','references','parent','target']:['kind','title','brief','conceptId','count','source'];
  if(Object.keys(input).some(k=>!allowed.includes(k)))throw Error('REQUEST_SUBMIT_INVALID');
  const intake=documentKind(input.kind)?this.enqueueDocument(input,official):this.enqueue(input,official);
  return {officialRequestId:intake.jobs[0].id,status:'registered'};
 }
 enqueueDocument(v,official=null){
  if(v.kind==='concept'&&!official?.conceptRequest)throw Error('CONCEPT_CATEGORY_REQUEST_INVALID');
  const b=validateDocument(v),concept=b.conceptId?this.record(b.conceptId):null;if(b.kind!=='concept'&&(!concept||concept.kind!=='concept'))throw Error('CARD_CONCEPT_REQUIRED');
  const references=b.references.map(p=>{const r=this.resolvePin(p,['card','variant']);this.image(r.id);return pin(r);});
  const parent=b.parent?this.resolvePin(b.parent,['deck']):null,target=b.target?this.resolvePin(b.target,[b.kind]):null;
  if(target&&target.parentId!==parent?.id)throw Error('CARD_DOCUMENT_PARENT_CHANGED');
  const worker=selectWorker(operations[b.kind]),job={id:id('job'),batchId:id('batch'),assetId:target?.id??id(b.kind),kind:b.kind,...(parent?{parentId:parent.id}:{}),status:'queued',operation:operations[b.kind],worker:worker.id,...(official?{officialKey:official.officialKey,officialDigest:official.officialDigest}:{}),input:{project:PROJECT,kind:b.kind,title:b.title,brief:b.brief,...(official?.conceptRequest?{conceptRequest:official.conceptRequest}:{}),...(concept?{concept:{...pin(concept),markdown:concept.markdown}}:{}),references,...(parent?{parent:{...pin(parent),title:parent.title,markdown:parent.markdown}}:{}),...(target?{target:{...pin(target),title:target.title,markdown:target.markdown}}:{}),variant:1,total:1},createdAt:now(),attempts:0};
  if(target&&this.db.prepare("SELECT id FROM jobs WHERE json_extract(record,'$.assetId')=? AND status IN ('queued','running')").get(target.id))throw Error('CARD_DOCUMENT_BUSY');
  this.putJob(job);return {batchId:job.batchId,jobs:[job]};
 }
 putJob(job){this.db.prepare('INSERT INTO jobs VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET status=excluded.status,record=excluded.record').run(job.id,job.status,json(job));return job}
 job(i){if(!safeId(i))throw Error('CARD_ID_INVALID');return parse(this.db.prepare('SELECT record FROM jobs WHERE id=?').get(i));}
 claim(available=['card-image','card-document']){
  this.db.exec('BEGIN IMMEDIATE');try{
   // Validate the persisted knowledge selection before dispatch; never silently reroute.
   const waiting=this.db.prepare("SELECT record FROM jobs WHERE status='queued' ORDER BY rowid").all().map(parse);
   let r;
   for(const j of waiting){
    let worker;try{worker=selectWorker(j.operation)}catch{}
    if(!worker||j.worker!==worker.id){j.status='failed';j.error='CARD_JOB_CONTRACT_CHANGED';this.putJob(j);continue;}
    if(available.includes(worker.worker)){r=j;break}
   }
   if(r){r.status='running';r.startedAt=now();r.attempts++;this.putJob(r)}
   this.db.exec('COMMIT');return r;
  }catch(e){this.db.exec('ROLLBACK');throw e}
 }
 transition(i,action){
  const j=this.job(i);if(!j)throw Error('CARD_JOB_NOT_FOUND');if(action==='cancel'&&['queued','failed','interrupted'].includes(j.status))j.status='cancelled';
  else if(action==='retry'&&['failed','interrupted','cancelled'].includes(j.status)){if(j.error==='CARD_JOB_CONTRACT_CHANGED')throw Error('CARD_JOB_CONTRACT_CHANGED');j.status='queued';delete j.error;}else throw Error('CARD_JOB_STATE_CONFLICT');return this.putJob(j);
 }
 workerData(job){
  const input=job.input;
  if(job.kind==='variant'){
   const source=this.resolvePin(input.source,['card']),raw=this.image(source.id);
   if(raw.length>8*1024*1024)throw Error('CARD_REFERENCE_TOO_LARGE');
   const {source:ignored,...rest}=input;return {...rest,reference:{assetId:source.sha256+'.png',sha256:source.sha256,base64:raw.toString('base64')}};
  }
  if(documentKind(job.kind)){
   if(input.parent)this.resolvePin(pin(input.parent),['deck']);
   if(input.target)this.resolvePin(pin(input.target),[job.kind]);
   const references=input.references.map(p=>{const r=this.resolvePin(p,['card','variant']),raw=this.image(r.id);if(raw.length>8*1024*1024)throw Error('CARD_REFERENCE_TOO_LARGE');return {id:r.id,revision:r.revision,sha256:r.sha256,title:r.title,kind:r.kind,base64:raw.toString('base64')};});
   return {...input,references};
  }
  return input;
 }
 publish(job,bytes){
  const r=this.job(job.id);if(!r||r.status!=='running')throw Error('CARD_JOB_STATE_CONFLICT');
  if(documentKind(r.kind))return this.publishDocument(r,bytes);
  if(!imageKind(r.kind))throw Error('CARD_KIND_INVALID');
  if(r.kind==='variant')this.resolvePin(r.input.source,['card']);
  const geometry=inspectPNG(bytes,r.kind==='variant'?'card':r.kind);
  const record={id:r.assetId,kind:r.kind,...(r.parentId?{parentId:r.parentId}:{}),title:r.input.title,project:PROJECT,revision:1,sha256:hash(bytes),geometry,source:{jobId:r.id,batchId:r.batchId,conceptId:r.input.concept.id,conceptRevision:r.input.concept.revision,conceptSha256:r.input.concept.sha256,variant:r.input.variant,...(r.input.source?{reference:r.input.source}:{})},createdAt:now()};
  mkdirSync(this.path(r.kind,r.assetId,r.parentId),{recursive:true,mode:0o700});this.atomic(this.file(record),bytes);this.saveRecord(record);r.status='complete';r.result=record.id;this.putJob(r);return record;
 }
 publishDocument(job,markdown){
  const b=job.input;markdown=text(markdown,'CARD_DOCUMENT',job.kind==='concept'?12000:16000);if(b.parent)this.resolvePin(pin(b.parent),['deck']);if(b.target)this.resolvePin(pin(b.target),[job.kind]);for(const p of b.references)this.resolvePin(p,['card','variant']);
  const current=b.target?this.record(b.target.id):null;
  const record={id:job.assetId,kind:job.kind,...(job.parentId?{parentId:job.parentId}:{}),title:b.title,project:PROJECT,revision:(current?.revision??0)+1,sha256:hash(markdown),markdown,references:b.references,source:{jobId:job.id,batchId:job.batchId,...(b.concept?{concept:pin(b.concept)}:{}),...(b.parent?{parent:pin(b.parent)}:{}),...(b.target?{previous:pin(b.target)}:{})},createdAt:current?.createdAt??now(),updatedAt:now()};
  const folder=this.path(record.kind,record.id,record.parentId);mkdirSync(folder,{recursive:true,mode:0o700});
  const prior=current&&readFileSync(this.file(current)),priorMeta=current&&readFileSync(join(folder,'metadata.json'));
  try{this.atomic(this.file(record),markdown);this.saveRecord(record);}
  catch(e){if(prior){this.atomic(this.file(current),prior);this.atomic(join(folder,'metadata.json'),priorMeta);}else {rmSync(this.file(record),{force:true});rmSync(join(folder,'metadata.json'),{force:true});}throw e}
  job.status='complete';job.result=record.id;this.putJob(job);return record;
 }
 fail(job,error){const r=this.job(job.id);if(r?.status==='running'){r.status='failed';r.error=String(error?.message??error).slice(0,400);this.putJob(r)}}
 importAsset(v,bytes){
  if(!['character','frame','card'].includes(v.kind))throw Error('CARD_KIND_INVALID');const geometry=inspectPNG(bytes,v.kind);
  const r={id:id(v.kind),kind:v.kind,title:text(v.title,'CARD_TITLE',120),project:PROJECT,revision:1,sha256:hash(bytes),geometry,source:{type:'user-import'},createdAt:now()};
  mkdirSync(this.path(r.kind,r.id),{recursive:true,mode:0o700});this.atomic(this.file(r),bytes);return this.saveRecord(r);
 }
 image(i){const r=this.record(i);if(!r||!imageKind(r.kind))throw Error('CARD_ASSET_NOT_FOUND');const b=readFileSync(this.file(r));if(hash(b)!==r.sha256)throw Error('CARD_ASSET_HASH_MISMATCH');return b}
 state(){return {project:PROJECT,categories,knowledge,records:this.db.prepare('SELECT id FROM records ORDER BY rowid DESC').all().map(x=>this.record(x.id)),jobs:this.db.prepare('SELECT record FROM jobs ORDER BY rowid DESC').all().map(parse)}}
}
