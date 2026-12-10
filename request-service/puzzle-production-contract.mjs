// Map-independent production records: select a registered puzzle design and
// bind its asset slots. No coordinates, effects, or mutable runtime state here.
export const puzzleRecipeTarget='puzzle-recipes';
export const puzzleRecipeRef='binari/cinematics/map-start/puzzle-recipes.json';
export const puzzleRecipeSchema='ngs.puzzle-production-catalog';
export const puzzleDesignId='binari.resonance-prologue';
export const puzzleDesignRevision=1;
export const puzzleAssetRoles=Object.freeze({bell:'방울',candle:'초',relay:'울림 변환 프랍',blocker:'방해 프랍',goal:'집결점'});
export const puzzleDesigns=Object.freeze([{id:puzzleDesignId,revision:puzzleDesignRevision,title:'폐가 · 울림 길',
 required:Object.freeze(['bell','candle','blocker','goal'])}]);
const keys=(v,k)=>v!==null&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===k.length&&k.every(x=>Object.hasOwn(v,x));
const id=v=>typeof v==='string'&&/^[a-z0-9-]{1,64}$/u.test(v);
const safeName=s=>typeof s==='string'&&s.trim()===s&&s.length>=1&&s.length<=80&&!/[\u0000-\u001f\u007f]/u.test(s);
const art=v=>v===null||keys(v,['propId','revision','sha256'])&&id(v.propId)&&Number.isSafeInteger(v.revision)&&v.revision>0&&
 typeof v.sha256==='string'&&/^[a-f0-9]{64}$/u.test(v.sha256);
const pin=v=>keys(v,['revision','officialRequestId'])&&Number.isSafeInteger(v.revision)&&v.revision>0&&
 typeof v.officialRequestId==='string'&&/^request\.official\.[a-f0-9]{64}$/u.test(v.officialRequestId);
export function validPuzzleRecipe(v){
 if(!keys(v,['id','title','design','resources'])||!id(v.id)||!safeName(v.title)||
    !keys(v.design,['id','revision'])||!keys(v.resources,Object.keys(puzzleAssetRoles)))return false;
 const design=puzzleDesigns.find(x=>x.id===v.design.id&&x.revision===v.design.revision);
 return !!design&&Object.entries(v.resources).every(([role,slots])=>keys(slots,['on','off'])&&
  art(slots.on)&&art(slots.off)&&(!design.required.includes(role)||slots.on!==null));
}
export function validPuzzleRecipes(v){
 return keys(v,['recipes'])&&Array.isArray(v.recipes)&&v.recipes.every(validPuzzleRecipe)&&new Set(v.recipes.map(r=>r.id)).size===v.recipes.length;
}
export function validPuzzleProduction(v){
 return keys(v,['catalog','recipe'])&&pin(v.catalog)&&validPuzzleRecipe(v.recipe);
}
export function puzzleProductionFrom(state,recipeId){
 if(state?.schemaVersion!==puzzleRecipeSchema||!validPuzzleRecipes(state.content))return null;
 const recipe=state.content.recipes.find(r=>r.id===recipeId);
 const p={catalog:{revision:state.revision,officialRequestId:state.officialRequestId},recipe};
 return validPuzzleProduction(p)?structuredClone(p):null;
}
export const stablePuzzleData=v=>JSON.stringify(v,function(_k,x){
 return x&&!Array.isArray(x)&&typeof x==='object'?Object.fromEntries(Object.keys(x).sort().map(k=>[k,x[k]])):x;
});
export function puzzleProductionMatches(production,catalog){
 if(!validPuzzleProduction(production))return false;
 const row=puzzleProductionFrom(catalog,production.recipe.id);
 return row!==null&&stablePuzzleData(row)===stablePuzzleData(production);
}
export function appliedRecipeGraphics(pieces,recipe){
 if(!validPuzzleRecipe(recipe))throw Error('제작된 퍼즐의 리소스 연결을 확인하세요.');
 return pieces.flatMap(row=>{
  const slot=recipe.resources[row.kind];
  return slot&&(slot.on||slot.off)?[{node:row.id,on:slot.on,off:slot.off}]:[];
 });
}
export function recipeGraphicsMatch(assembly){
 try{
  return !assembly.production||assembly.puzzles.every(p=>!p.placement||stablePuzzleData(p.placement.graphics)===
   stablePuzzleData(appliedRecipeGraphics(p.placement.pieces,assembly.production.recipe)));
 }catch{return false;}
}
