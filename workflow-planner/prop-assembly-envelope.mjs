import {createHash} from 'node:crypto';
export const assemblyPropGenerate='prop.assembly.generate',assemblyPropRevise='prop.assembly.revise',assemblyPropImage='prop.assembly.image';
export const assemblyPropTypes=[assemblyPropGenerate,assemblyPropRevise];
export const assemblyPropInvalid='ASSEMBLY_PROP_REQUEST_INVALID',assemblyPropUnavailable='ASSEMBLY_PROP_WORKFLOW_UNAVAILABLE';
export const assemblyPropConcept='category.add.4505e48c36767b11429c5d98bb118d45';
export const assemblyPropSchemas={[assemblyPropGenerate]:'ngs.prop-assembly-generate.v1',[assemblyPropRevise]:'ngs.prop-assembly-revise.v1'};
const kinds=['roof','pillar','wall','house'],slots=['original','sprite-sheet'];
const exact=(v,f)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===f.length&&f.every(k=>Object.hasOwn(v,k));
const text=(v,max)=>typeof v==='string'&&v.trim()===v&&v.isWellFormed()&&v.length>0&&Buffer.byteLength(v)<=max&&!/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/u.test(v);
const rev=v=>Number.isSafeInteger(v)&&v>=1&&v<Number.MAX_SAFE_INTEGER;
const hash=v=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
const refKeys=['itemId','revision','artifactKind','sha256'];
const keys=['schemaVersion','projectId','name','propKind','requirements','reference'];
const layerId=/^background\.layers\.[a-f0-9]{64}$/u,target=/^prop\.assembly\.[a-f0-9]{64}$/u,asset=/^[a-z][a-z0-9-]{0,35}$/u;
export function validateAssemblyProp(type,v,project='binari'){
 const modify=type===assemblyPropRevise;
 if(!assemblyPropTypes.includes(type)||!exact(v,modify?[...keys,'targetId','expectedRevision']:keys)||v.schemaVersion!==assemblyPropSchemas[type]||
    v.projectId!==project||project!=='binari'||!text(v.name,320)||[...v.name].length>105||/[\t\r\n\u2028\u2029]/u.test(v.name)||!kinds.includes(v.propKind)||!text(v.requirements,3200)||[...v.requirements].length>1400||
    modify&&(!target.test(v.targetId)||!rev(v.expectedRevision))||
    !exact(v.reference,refKeys)||!layerId.test(v.reference.itemId)||!rev(v.reference.revision)||
    !asset.test(v.reference.artifactKind)||!hash(v.reference.sha256))throw Error(assemblyPropInvalid);
 return v;
}
const object=properties=>({type:'object',properties,required:Object.keys(properties),additionalProperties:false});
const string=(maxLength)=>({type:'string',minLength:1,maxLength});
const revision={type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER-1};
export const assemblyPropJsonSchemas=Object.fromEntries(assemblyPropTypes.map(type=>[type,object({
 schemaVersion:{const:assemblyPropSchemas[type]},projectId:{const:'binari'},name:string(105),propKind:{enum:kinds},requirements:string(1400),
 reference:object({itemId:{type:'string',pattern:layerId.source},revision,artifactKind:{type:'string',pattern:asset.source},sha256:{type:'string',pattern:'^[a-f0-9]{64}$'}}),
 ...(type===assemblyPropRevise?{targetId:{type:'string',pattern:target.source},expectedRevision:revision}:{}),
})]));
const digest=v=>createHash('sha256').update(JSON.stringify(v)).digest('hex');
export const assemblyPropId=parent=>'prop.assembly.'+digest([assemblyPropGenerate,parent]);
export const assemblyPropResultRef=(bundleId,parentId,index,id)=>'binari/cinematics/assembly-props/'+bundleId+'/versions/'+parentId+'/0'+String(index)+'-'+id+'.json';
export function buildAssemblyPropWorkflow(parent,id){
 const ids=slots.map((slot,index)=>'workflow.task.'+digest([id,assemblyPropImage,index,slot]));
 return slots.map((slot,index)=>({id:ids[index],key:'prop_assembly_render_'+index,type:assemblyPropImage,
 workerType:'image',dependsOn:index?ids[0]:null,input:{index,id:slot,role:slot}}));
}
