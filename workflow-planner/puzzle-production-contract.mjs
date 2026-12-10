// Each new production record is one reusable component appearance.
// Only assembly gives the appearance a position, effect values or runtime state.
export const puzzleRecipeTarget='puzzle-recipes';
export const puzzleRecipeRef='binari/cinematics/map-start/puzzle-recipes.json';
export const puzzleRecipeSchema='ngs.puzzle-production-catalog';
export const puzzleDesignId='binari.resonance-prologue';
export const puzzleDesignRevision=1;
export const puzzleAssetRoles=Object.freeze({bell:'방울',candle:'초',relay:'울림 변환 프랍',blocker:'방해 프랍',goal:'집결점'});
export const puzzleDesigns=Object.freeze([
 {role:'bell',title:'방울 · 울림 발생',inputs:'배치 활성화, 방향·각도·높이·세기·거리',outputs:'지정 구간으로 울림을 보냄. 방해 상태에 따라 약해짐.'},
 {role:'candle',title:'초 · 소리 길 연결',inputs:'앞 지점에서 도착한 울림, 다음 연결 지점',outputs:'다음 초·집결점·포털로 울림을 전달.'},
 {role:'relay',title:'울림 변환',inputs:'도착한 울림, 작동 최소값·증폭·위상 설정',outputs:'조건을 넘으면 세기와 위상을 바꾼 울림을 전달.'},
 {role:'blocker',title:'울림 방해',inputs:'활성 상태 또는 연결한 다른 퍼즐의 완료 신호',outputs:'연결된 방울의 울림을 약화. 별도 연결이 없으면 범위에 닿는 경로를 차단·감쇠.'},
 {role:'goal',title:'울림 집결점',inputs:'도착한 울림의 합, 완료 기준값',outputs:'합이 설정값 이상이면 완료 상태. 다른 퍼즐의 입력으로 연결 가능.'},
].map(d=>Object.freeze({...d,id:'binari.resonance-'+d.role,revision:puzzleDesignRevision,required:Object.freeze([d.role])})));
const archivedDesign={id:puzzleDesignId,revision:puzzleDesignRevision,required:['bell','candle','blocker','goal']};
export const recipeDesign=recipe=>[...puzzleDesigns,archivedDesign].find(d=>d.id===recipe?.design?.id&&d.revision===recipe?.design?.revision);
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
 const design=recipeDesign(v);
 return !!design&&Object.entries(v.resources).every(([role,slots])=>keys(slots,['on','off'])&&
  art(slots.on)&&art(slots.off)&&(!design.required.includes(role)||slots.on!==null)&&(!design.role||design.role===role||(!slots.on&&!slots.off)));
}
export function validPuzzleRecipes(v){
 return keys(v,['recipes'])&&Array.isArray(v.recipes)&&v.recipes.every(validPuzzleRecipe)&&new Set(v.recipes.map(r=>r.id)).size===v.recipes.length;
}
export function validPuzzleProduction(v){
 if(keys(v,['catalog','recipe']))return pin(v.catalog)&&validPuzzleRecipe(v.recipe)&&!recipeDesign(v.recipe).role;
 if(!keys(v,['catalog','recipes','bindings'])||!pin(v.catalog)||!validPuzzleRecipes({recipes:v.recipes})||
    !v.recipes.length||!v.recipes.every(r=>recipeDesign(r).role)||!Array.isArray(v.bindings)||!v.bindings.length)return false;
 const ids=new Set(v.recipes.map(r=>r.id));
 return v.bindings.every(b=>keys(b,['node','recipeId'])&&id(b.node)&&ids.has(b.recipeId))&&
    new Set(v.bindings.map(b=>b.node)).size===v.bindings.length&&new Set(v.bindings.map(b=>b.recipeId)).size===ids.size;
}
export function puzzleProductionFrom(state,selected,bindings){
 if(state?.schemaVersion!==puzzleRecipeSchema||!validPuzzleRecipes(state.content))return null;
 const catalog={revision:state.revision,officialRequestId:state.officialRequestId};
 const find=id=>state.content.recipes.find(r=>r.id===id);
 const p=Array.isArray(selected)?{catalog,recipes:[...new Set(selected)].map(find),bindings}:{catalog,recipe:find(selected)};
 return validPuzzleProduction(p)?structuredClone(p):null;
}
export const stablePuzzleData=v=>JSON.stringify(v,function(_k,x){
 return x&&!Array.isArray(x)&&typeof x==='object'?Object.fromEntries(Object.keys(x).sort().map(k=>[k,x[k]])):x;
});
export function puzzleProductionMatches(production,catalog){
 if(!validPuzzleProduction(production))return false;
 const row=production.recipe?puzzleProductionFrom(catalog,production.recipe.id):
    puzzleProductionFrom(catalog,production.recipes.map(r=>r.id),production.bindings);
 return row!==null&&stablePuzzleData(row)===stablePuzzleData(production);
}
export function appliedRecipeGraphics(pieces,source){
 const production=validPuzzleProduction(source)?source:null;
 const legacy=production?.recipe??(!production&&validPuzzleRecipe(source)?source:null);
 const pins=new Map(production?.recipes?.map(r=>[r.id,r]));
 const nodes=new Map(production?.bindings?.map(b=>[b.node,b.recipeId]));
 if(!production&&!legacy)throw Error('제작된 퍼즐의 리소스 연결을 확인하세요.');
 return pieces.flatMap(row=>{
  const recipe=legacy??pins.get(nodes.get(row.id));
  if(!recipe||!legacy&&recipeDesign(recipe).role!==row.kind)throw Error('개별 요소의 제작본 종류가 그리드의 요소와 달라요.');
  const slot=recipe.resources[row.kind];
  return slot&&(slot.on||slot.off)?[{node:row.id,on:slot.on,off:slot.off}]:[];
 });
}
export function recipeGraphicsMatch(assembly){
 try{
  const p=assembly.production;
  if(!p)return true;
  if(p.bindings){
   const ids=assembly.puzzles.flatMap(row=>row.placement?.pieces.map(piece=>piece.id)??[]);
   if(ids.length!==p.bindings.length||new Set(ids).size!==ids.length)return false;
  }
  return assembly.puzzles.every(row=>!row.placement||stablePuzzleData(row.placement.graphics)===
   stablePuzzleData(appliedRecipeGraphics(row.placement.pieces,p)));
 }catch{return false;}
}
