import {createHash,randomUUID} from 'node:crypto';
export const PROJECT='card-company';
export const categories=Object.freeze({concept:{label:'마스터 컨셉',root:'master-concepts'},frame:{label:'UI',root:'ui-assets'},character:{label:'캐릭터',root:'characters'},card:{label:'카드',root:'cards'},deck:{label:'덱',root:'decks'}});
export const operations=Object.freeze({character:'card.character.generate',frame:'card.frame.generate',card:'card.original.generate',variant:'card.variant.generate',deck:'deck.overview.generate',detail:'deck.card-detail.generate',concept:'card.concept.generate'});
export const hash=value=>createHash('sha256').update(value).digest('hex');
export const id=kind=>`${kind}.${randomUUID()}`;
export const safeId=value=>typeof value==='string'&&/^[a-z]+\.[a-f0-9-]{36}$/.test(value);
export const knowledge=Object.freeze([
 {id:'card-static-illustration',role:'static character card illustration',operation:operations.character,output:'PNG 2:3 opaque illustration',worker:'card-image',score:100},
 {id:'card-transparent-frame',role:'card UI border variations',operation:operations.frame,output:'PNG 2:3 RGBA with transparent interior',worker:'card-image',score:100},
 {id:'card-original',role:'original collectible card illustration',operation:operations.card,output:'PNG 2:3 art',worker:'card-image',score:100},
 {id:'card-variant',role:'variant of a pinned original card image',operation:operations.variant,output:'PNG 2:3 art',worker:'card-image',score:100},
 {id:'card-concept',role:'generate or revise one master concept document',operation:operations.concept,output:'one Markdown document',worker:'card-document',score:100},
 {id:'deck-overview',role:'deck planning document from selected pinned artwork',operation:operations.deck,output:'one Markdown document',worker:'card-document',score:100},
 {id:'deck-detail',role:'one card detail document from pinned deck overview and selected artwork',operation:operations.detail,output:'one Markdown document',worker:'card-document',score:100},
]);
export function selectWorker(operation){const matches=knowledge.filter(x=>x.operation===operation).sort((a,b)=>b.score-a.score);if(matches.length!==1||matches[0].score<80)throw Error('CARD_WORKER_UNSUPPORTED');return matches[0]}
export function text(value,label,max=2500,{optional=false}={}){if(typeof value!=='string'||!value.isWellFormed()||(!optional&&!value.trim())||value.length>max||Buffer.byteLength(value)>max*4||/[\u0000-\u0008\u000b-\u001f\u007f]/u.test(value))throw Error(`${label}_INVALID`);return value.trim()}
export const pin=r=>({id:r.id,revision:r.revision,sha256:r.sha256});
export const validPin=v=>v&&Object.keys(v).sort().join(',')==='id,revision,sha256'&&safeId(v.id)&&Number.isSafeInteger(v.revision)&&v.revision>0&&/^[a-f0-9]{64}$/.test(v.sha256);
export function validateBatch(v){const kind=v?.kind;if(!['character','frame','card','variant'].includes(kind))throw Error('CARD_KIND_INVALID');const count=Number(v.count);if(!Number.isInteger(count)||count<1||count>100||kind==='card'&&count!==1)throw Error('CARD_COUNT_INVALID');if(!safeId(v.conceptId))throw Error('CARD_CONCEPT_REQUIRED');if(kind==='variant'&&!validPin(v.source)||kind!=='variant'&&v.source!==undefined)throw Error('CARD_REFERENCE_REQUIRED');return {kind,count,title:text(v.title,'CARD_TITLE',120),brief:text(v.brief,'CARD_BRIEF',2400),conceptId:v.conceptId,...(kind==='variant'?{source:v.source}:{})};}
export function workerInput(kind,title,brief,concept,variant,total,source){return {project:PROJECT,kind,title,brief,concept:{...pin(concept),markdown:concept.markdown},variant,total,aspect:'2:3',...(source?{source}:{})};}
export function validateDocument(v){
 if(!v||!['concept','deck','detail'].includes(v.kind)||v.kind!=='concept'&&!safeId(v.conceptId)||v.kind==='concept'&&v.conceptId!==undefined||!Array.isArray(v.references)||v.references.length>12||!v.references.every(validPin)||new Set(v.references.map(x=>x.id)).size!==v.references.length||v.kind==='concept'&&v.references.length)throw Error('CARD_DOCUMENT_INPUT_INVALID');
 if(v.kind==='detail'&&(!validPin(v.parent)||v.references.length!==1)||v.kind!=='detail'&&v.parent!==undefined)throw Error('CARD_DOCUMENT_PARENT_REQUIRED');
 if(v.target!==undefined&&!validPin(v.target))throw Error('CARD_DOCUMENT_TARGET_INVALID');
 return {kind:v.kind,title:text(v.title,'CARD_TITLE',120),brief:text(v.brief??'','CARD_BRIEF',4000,{optional:v.kind!=='concept'}),...(v.conceptId?{conceptId:v.conceptId}:{}),references:v.references,...(v.parent?{parent:v.parent}:{}),...(v.target?{target:v.target}:{})};
}
