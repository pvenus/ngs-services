// Stable official request schema for the project-specific authoring profile.
// RS admits exact metadata and reference pins; the trusted worker revalidates
// pins against the original files before reading or publishing content.
import {canonical} from './one-stop-envelope.mjs';
import {conceptCategorySchema,validRequiredSections,conceptCategoryAddIdPattern,conceptCategoryGroupIdPattern} from './concept-category-envelope.mjs';
export const cardProjectId='card-company';
export const cardAuthoringSchema='ngs.card-authoring.v1';
export const cardOperations=Object.freeze({character:'card.character.generate',frame:'card.frame.generate',card:'card.original.generate',variant:'card.variant.generate',deck:'deck.overview.generate',detail:'deck.card-detail.generate'});
export const cardAuthoringTypes=Object.freeze(Object.values(cardOperations));
export const cardRequestInvalid='NGS_CARD_AUTHORING_PAYLOAD_INVALID';
const invalid=()=>Error(cardRequestInvalid);
const object=x=>x!==null&&typeof x==='object'&&!Array.isArray(x);
const keyset=(x,required,optional=[])=>object(x)&&required.every(k=>Object.hasOwn(x,k))&&Object.keys(x).every(k=>required.includes(k)||optional.includes(k));
const uuid='[a-f0-9-]{36}',id=kind=>new RegExp('^'+kind+'\\.'+uuid+'$');
const hash=/^[a-f0-9]{64}$/;
const pinned=(x,kind)=>keyset(x,['id','revision','sha256'])&&typeof x.id==='string'&&id(kind).test(x.id)&&Number.isSafeInteger(x.revision)&&x.revision>0&&typeof x.sha256==='string'&&hash.test(x.sha256);
const text=(x,min,max)=>typeof x==='string'&&x.isWellFormed()&&x===x.trim()&&x.length>=min&&x.length<=max&&!/[\u0000-\u0008\u000b-\u001f\u007f]/u.test(x);
export function validateCardAuthoring(value,projectId,type){
 const common=['schemaVersion','projectId','kind','title','brief','conceptId','conceptPin'];
 const kind=value?.kind,docs=['deck','detail'].includes(kind);
 if(projectId!==cardProjectId||value?.projectId!==projectId||value?.schemaVersion!==cardAuthoringSchema||
    !Object.hasOwn(cardOperations,kind)||cardOperations[kind]!==type||
    !keyset(value,[...common,...(docs?['references']:['count']),...(kind==='detail'?['parent']:kind==='variant'?['source']:[])],docs?['target']:[])||
    !text(value.title,1,120)||!text(value.brief,docs?0:1,docs?4000:2400)||
    typeof value.conceptId!=='string'||!id('concept').test(value.conceptId)||!pinned(value.conceptPin,'concept')||value.conceptPin.id!==value.conceptId)throw invalid();
 if(docs){
  if(!Array.isArray(value.references)||value.references.length>12||
     !value.references.every(x=>pinned(x,'(?:card|variant)'))||
     new Set(value.references.map(x=>x.id)).size!==value.references.length||
     kind==='detail'&&(!pinned(value.parent,'deck')||value.references.length!==1)||
     Object.hasOwn(value,'target')&&!pinned(value.target,kind))throw invalid();
 }else if(!Number.isInteger(value.count)||value.count<1||value.count>(kind==='card'?1:100)||
    kind==='variant'&&!pinned(value.source,'card'))throw invalid();
 return canonical(value);
}
export function validateCardConcept(value,projectId){
 const base=['schemaVersion','projectId','operation','categoryId','groupId','title','outline','requirements'];
 const add=value?.operation==='add';
 if(projectId!==cardProjectId||value?.projectId!==projectId||value?.schemaVersion!==conceptCategorySchema||
    !['add','update'].includes(value.operation)||!keyset(value,[...base,...(add?['requiredSections']:['expectedRevision','expectedSha256'])])||
    !text(value.title,1,120)||/[\t\r\n\u2028\u2029]/u.test(value.title)||
    typeof value.categoryId!=='string'||
    (add?!(new RegExp(conceptCategoryAddIdPattern)).test(value.categoryId)||typeof value.groupId!=='string'||!new RegExp(conceptCategoryGroupIdPattern).test(value.groupId)||
      !text(value.outline,1,4000)||!text(value.requirements,0,4000)||!validRequiredSections(value.requiredSections):
      !id('concept').test(value.categoryId)||value.groupId!==null||value.outline!==''||!text(value.requirements,1,4000)||
      !Number.isSafeInteger(value.expectedRevision)||value.expectedRevision<1||typeof value.expectedSha256!=='string'||!hash.test(value.expectedSha256)))
  throw Error('NGS_CONCEPT_CATEGORY_PAYLOAD_INVALID');
 return canonical(value);
}
const str=(maxLength,minLength=0)=>({type:'string',minLength,maxLength});
const idShape=kind=>({type:'string',pattern:id(kind).source});
const shape=(properties,optional=[])=>({type:'object',additionalProperties:false,properties,required:Object.keys(properties).filter(k=>!optional.includes(k))});
const pinShape=kind=>shape({id:idShape(kind),revision:{type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER},sha256:{type:'string',pattern:hash.source}});
export const cardPayloadSchemas=Object.fromEntries(Object.entries(cardOperations).map(([kind,type])=>{
 const docs=['deck','detail'].includes(kind);
 return [type,shape({schemaVersion:{const:cardAuthoringSchema},projectId:{const:cardProjectId},kind:{const:kind},title:str(120,1),brief:str(docs?4000:2400,docs?0:1),conceptId:idShape('concept'),conceptPin:pinShape('concept'),
  ...(docs?{references:{type:'array',minItems:kind==='detail'?1:0,maxItems:kind==='detail'?1:12,uniqueItems:true,items:pinShape('(?:card|variant)')},
   ...(kind==='detail'?{parent:pinShape('deck')}:{}),target:pinShape(kind)}:{count:{type:'integer',minimum:1,maximum:kind==='card'?1:100},...(kind==='variant'?{source:pinShape('card')}: {})})},docs?['target']:[])];
}));
const ccBase={schemaVersion:{const:conceptCategorySchema},projectId:{const:cardProjectId},title:str(120,1)};
export const cardConceptPayloadSchema={oneOf:[
 shape({...ccBase,operation:{const:'add'},categoryId:{type:'string',pattern:conceptCategoryAddIdPattern},groupId:{type:'string',pattern:conceptCategoryGroupIdPattern},outline:str(4000,1),requirements:str(4000),requiredSections:{type:'array',minItems:1,maxItems:16,uniqueItems:true,items:str(80,1)}}),
 shape({...ccBase,operation:{const:'update'},categoryId:idShape('concept'),groupId:{type:'null'},outline:{const:''},requirements:str(4000,1),expectedRevision:{type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER},expectedSha256:{type:'string',pattern:hash.source}}),
]};
