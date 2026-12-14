// One project start map list and one point on one member.
export const mapStartRoot='canonical-files/binari/maps/start-map-workspace/map-start';
export const mapStartRef='binari/maps/start-map-workspace/map-start/placement.json';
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

export const mapPortalTarget='portals';
export const mapPortalRef='binari/maps/start-map-workspace/map-start/portals.json';
export const mapPortalSchema='ngs.map-point-portals';
export const mapPortalLimit=96;
export const mapPortalPoint=v=>keys(v,['x','y'])&&coord(v.x)&&coord(v.y);
const portalFields=Object.keys({id:0,from:0,to:0,point:0,arrival:0,range:0});
export function validMapPortalContent(v){
 if(!keys(v,['startMap','portals'])||!mapStartExpected(v.startMap)||v.startMap.revision<1||
  !Array.isArray(v.portals)||v.portals.length>mapPortalLimit)return false;
 const ids=new Set();
 return Array.from(v.portals).every(row=>{
  if(!keys(row,portalFields)||typeof row.id!=='string'||!/^portal-[a-z0-9]{1,32}$/u.test(row.id)||
   ids.has(row.id)||!bid(row.from)||!bid(row.to)||row.from===row.to||!mapPortalPoint(row.point)||!mapPortalPoint(row.arrival)||
   !Number.isInteger(row.range)||row.range<8||row.range>360)return false;
  ids.add(row.id);return true;
 });
}
export function mapPortalsMatchStart(content,startMap){
 if(!validMapPortalContent(content)||!startMap||!validMapStartContent(startMap.content)||
  startMap.revision!==content.startMap.revision||startMap.officialRequestId!==content.startMap.officialRequestId)return false;
 const ids=new Set(startMap.content.layers.map(p=>p.bundleId));
 return content.portals.every(p=>ids.has(p.from)&&ids.has(p.to));
}

export const mapPresentationTarget='map-presentation';
export const mapPresentationRef='binari/maps/start-map-workspace/map-start/map-presentation.json';
export const mapPresentationSchema='ngs.map-presentation';
export function validMapPresentation(v){
 if(!keys(v,['mode','maps'])||!['2d','3d'].includes(v.mode)||!Array.isArray(v.maps)||v.maps.length>24)return false;
 const seen=new Set();
 return v.maps.every(m=>{
  if(!keys(m,['bundleId','strength','depthUnits','obstacles'])||!bid(m.bundleId)||seen.has(m.bundleId)
   ||!Number.isFinite(m.strength)||m.strength<0||m.strength>1||!Number.isFinite(m.depthUnits)
   ||(m.depthUnits!==0&&(m.depthUnits<8||m.depthUnits>72))||!Array.isArray(m.obstacles)||m.obstacles.length>64)return false;
  seen.add(m.bundleId);
  return m.obstacles.every(o=>keys(o,['shape','x','y','width','height','angle'])&&['box','ellipse'].includes(o.shape)
   &&[o.x,o.y,o.width,o.height,o.angle].every(Number.isFinite)&&o.x>=0&&o.y>=0&&o.width>=1&&o.height>=1
   &&o.x+o.width<=2560&&o.y+o.height<=1440&&Math.abs(o.angle)<=180);
 });
}
