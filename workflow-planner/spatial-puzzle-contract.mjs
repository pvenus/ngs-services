import {recipeDesign} from './puzzle-production-contract.mjs';
import {mapFields,officialId,validMapState,validMapLayout,mapCanonical} from './map-contract.mjs';
export const spatialPuzzleSchema='ngs.map-spatial-puzzles';
export const spatialPuzzleTarget=mapId=>officialId(mapId)?'spatial-puzzles.'+mapId.slice(-64):null;
export const isSpatialPuzzleTarget=id=>typeof id==='string'&&/^spatial-puzzles[.][a-f0-9]{64}$/.test(id);
export const spatialPuzzleRef=id=>'binari/cinematics/map-start/'+id+'.json';
export const spatialStep=.5;
export const validSpatialImageScale=n=>Number.isInteger(n)&&(n===5||n>=10&&n<=100&&n%10===0);
const bid=v=>typeof v==='string'&&/^background[.]layers[.][a-f0-9]{64}$/.test(v);
const id=v=>typeof v==='string'&&/^[a-z0-9-]{1,64}$/.test(v);
const prop=v=>mapFields(v,['propId','revision','sha256'])&&id(v.propId)&&Number.isSafeInteger(v.revision)&&v.revision>0&&
 typeof v.sha256==='string'&&/^[a-f0-9]{64}$/.test(v.sha256);
export const validSpatialPosition=v=>mapFields(v,['x','y','z'])&&[v.x,v.y,v.z].every(n=>Number.isFinite(n)&&Number.isSafeInteger(n/spatialStep));
export const snapSpatial=value=>Math.round(value/spatialStep)*spatialStep||0;
export function spatialPuzzleBinding(recipe){
 const role=recipeDesign(recipe)?.role;
 const media=role&&recipe.resources?.[role];
 if(!id(recipe?.id)||!media||!prop(media.on)||media.off!==null&&!prop(media.off))return null;
 return {recipeId:recipe.id,design:{...recipe.design},resources:structuredClone(media)};
}
const binding=row=>({recipeId:row.recipeId,design:row.design,resources:row.resources});
export function validSpatialPuzzles(value,target){
 if(!mapFields(value,['mapId','pieces'])||!officialId(value.mapId)||
    (target!==undefined&&spatialPuzzleTarget(value.mapId)!==target)||!Array.isArray(value.pieces))return false;
 const seen=new Set();
 return Array.from(value.pieces).every(row=>{
  if(!mapFields(row,['id','bundleId','position','recipeId','design','resources',
   ...['imageScalePercent','inspectPortrait'].filter(key=>row&&Object.hasOwn(row,key))])||
   (Object.hasOwn(row,'imageScalePercent')&&!validSpatialImageScale(row.imageScalePercent))||
   (Object.hasOwn(row,'inspectPortrait')&&(row.inspectPortrait!==true||!validSpatialImageScale(row.imageScalePercent)))||!id(row.id)||seen.has(row.id)||!bid(row.bundleId)||
    !validSpatialPosition(row.position)||!id(row.recipeId)||!mapFields(row.design,['id','revision'])||!recipeDesign(row)?.role||
    !mapFields(row.resources,['on','off'])||!prop(row.resources.on)||row.resources.off!==null&&!prop(row.resources.off))return false;
  seen.add(row.id);return true;
 });
}
export function spatialPuzzleMatchesMap(content,map){
 return validSpatialPuzzles(content)&&validMapState(map)&&validMapLayout(map.graph)&&map.graph.mode==='3d'&&
  content.mapId===map.mapId&&content.pieces.every(row=>map.graph.layers.some(pin=>pin.bundleId===row.bundleId));
}
export function spatialPuzzleBindingsMatch(content,prior,catalog){
 const recipes=new Map((catalog?.content?.recipes??[]).map(row=>[row.id,row]));
 const before=new Map((prior?.content?.pieces??[]).map(row=>[row.id,row]));
 return content.pieces.every(row=>{
  const old=before.get(row.id);
  const canonical=mapCanonical(binding(row));
  return old&&mapCanonical(binding(old))===canonical||
   mapCanonical(spatialPuzzleBinding(recipes.get(row.recipeId)))===canonical;
 });
}
