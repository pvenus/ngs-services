// One project start map list and one point on one member.
export const mapStartRoot='canonical-files/binari/cinematics/map-start';
export const mapStartRef='binari/cinematics/map-start/placement.json';
export const mapStartPath='/api/map-start';
export const mapStartSchema='ngs.map-start-placement';
export const mapStartTarget='placement';
const keys=(v,k)=>v!==null&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===k.length&&k.every(x=>Object.hasOwn(v,x));
const oid=v=>typeof v==='string'&&/^request[.]official[.][a-f0-9]{64}$/u.test(v);
const bid=v=>typeof v==='string'&&/^background[.]layers[.][a-f0-9]{64}$/u.test(v);
const rev=v=>Number.isSafeInteger(v)&&v>0&&v<Number.MAX_SAFE_INTEGER;
const coord=v=>Number.isInteger(v)&&v>=0&&v<=1000;
export const validMapStartPin=v=>keys(v,['bundleId','placementRevision','placementOfficialRequestId'])&&bid(v.bundleId)&&rev(v.placementRevision)&&oid(v.placementOfficialRequestId);
export const mapStartExpected=v=>keys(v,['revision','officialRequestId'])&&(v.revision===0&&v.officialRequestId===null||rev(v.revision)&&oid(v.officialRequestId));
export function validMapStartContent(v){
 if(!keys(v,['layers','start'])||!Array.isArray(v.layers)||v.layers.length>24||!Array.from(v.layers).every(validMapStartPin))return false;
 const ids=new Set(v.layers.map(p=>p.bundleId));
 return ids.size===v.layers.length&&(v.layers.length===0?v.start===null:
  keys(v.start,['bundleId','x','y'])&&ids.has(v.start.bundleId)&&coord(v.start.x)&&coord(v.start.y));
}
