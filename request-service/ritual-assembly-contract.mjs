import {validPuzzleProduction,recipeGraphicsMatch} from './puzzle-production-contract.mjs';
import {mapPortalsMatchStart,validMapStartPin,mapStartExpected} from './map-start-contract.mjs';
export const ritualAssemblyTarget='ritual-assembly';
export const ritualAssemblyRef='binari/cinematics/map-start/ritual-assembly.json';
export const ritualAssemblySchema='ngs.ritual-assembly-placement';
export const ritualAssemblyType='binari.ritual-assembly';
export const ritualPuzzleType='binari.ritual-resonance';
export const ritualExternalType='binari.puzzle-result';
const fields=(v,k)=>v!==null&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===k.length&&k.every(x=>Object.hasOwn(v,x));
const id=v=>typeof v==='string'&&/^[a-z0-9-]{1,64}$/u.test(v);
const bound=(x,l,h)=>Number.isFinite(x)&&x>=l&&x<=h;
const officialPin=v=>mapStartExpected(v)&&v.revision>0;
const same=(a,b)=>a?.revision===b?.revision&&a?.officialRequestId===b?.officialRequestId;
const rows={
 bell:['heading','spread','strength','range'],
 candle:[],relay:['minInput','gain','phase'],
 blocker:['radius','bottom','propId','transmission'],goal:['required'],
};
function validPiece(p,ids,r){
 if(!p||!id(p.id)||!Object.hasOwn(rows,p.kind)||!ids.has(p.map)||
  !fields(p,['id','kind','map','x','y','h','active',...rows[p.kind]])||
  !bound(p.x,0,1000)||!bound(p.y,0,1000)||!bound(p.h,r.minHeight,r.maxHeight)||typeof p.active!=='boolean')return false;
 if(p.kind==='bell')return bound(p.heading,0,360)&&[60,120,180,240,300,360].includes(p.spread)&&bound(p.strength,0,1000)&&bound(p.range,.25,100);
 if(p.kind==='relay')return bound(p.minInput,0,10000)&&bound(p.gain,0,8)&&bound(p.phase,-180,180);
 if(p.kind==='blocker')return bound(p.transmission,0,1)&&bound(p.radius,.05,20)&&bound(p.bottom,0,p.h)&&typeof p.propId==='string'&&/^[a-z0-9-]{0,64}$/u.test(p.propId);
 if(p.kind==='goal')return bound(p.required,0,10000);
 return true;
}
const graphicPin=v=>v===null||fields(v,['propId','revision','sha256'])&&id(v.propId)&&
 Number.isSafeInteger(v.revision)&&v.revision>0&&typeof v.sha256==='string'&&/^[a-f0-9]{64}$/u.test(v.sha256);
const terminal=(v,dir)=>typeof v==='string'&&new RegExp('^'+dir+':portal-[a-z0-9]{1,32}$','u').test(v);
function acyclic(map){
 const marks=new Map();
 function visit(id){
  if(marks.get(id)===1)return false;if(marks.get(id)===2)return true;
  marks.set(id,1);for(const next of map.get(id)??[])if(!visit(next))return false;marks.set(id,2);return true;
 }
 return [...map.keys()].every(visit);
}
export function validRitualAssembly(draft,start=null,portals=null){
 if(!fields(draft,['type','mapStart','portals','puzzles','effects',...(draft?.production?['production']:[])])||draft.type!==ritualAssemblyType||draft.production&&!validPuzzleProduction(draft.production)||
  !officialPin(draft.mapStart)||!officialPin(draft.portals)||!Array.isArray(draft.puzzles)||!draft.puzzles.length||!Array.isArray(draft.effects)||
  (start||portals)&&(!same(draft.mapStart,start)||!same(draft.portals,portals)||!mapPortalsMatchStart(portals?.content,start)))return false;
 const byPuzzle=new Map(), dependencies=new Map(), targets=new Set();
 for(const puzzle of draft.puzzles){
  if(!id(puzzle?.id)||byPuzzle.has(puzzle.id)||typeof puzzle.required!=='boolean')return false;
  if(puzzle.type===ritualExternalType){
   if(!fields(puzzle,['id','type','required','runtimeId'])||!id(puzzle.runtimeId))return false;
   byPuzzle.set(puzzle.id,new Map());dependencies.set(puzzle.id,new Set());continue;
  }
  if(!fields(puzzle,['id','type','required','placement'])||puzzle.type!==ritualPuzzleType)return false;
  const p=puzzle.placement;
  if(!fields(p,['type','start','portals','maps','rules','pieces','links','modifiers','graphics'])||p.type!==ritualPuzzleType||
   !officialPin(p.start)||!officialPin(p.portals)||!same(draft.mapStart,p.start)||!same(draft.portals,p.portals)||
   !Array.isArray(p.maps)||!p.maps.length||!p.maps.every(validMapStartPin)||
   new Set(p.maps.map(v=>v.bundleId)).size!==p.maps.length||
   start&&!p.maps.every(m=>start.content.layers.some(s=>s.bundleId===m.bundleId))||
   !Array.isArray(p.pieces)||!Array.isArray(p.links)||!Array.isArray(p.modifiers)||!Array.isArray(p.graphics))return false;
  const ids=new Set(p.maps.map(m=>m.bundleId)),r=p.rules;
  if(!fields(r,['grid','loss','wavelength','minHeight','maxHeight'])||!bound(r.grid,.25,5)||!bound(r.loss,0,1)||
   !bound(r.wavelength,.1,100)||!bound(r.minHeight,0,6)||!bound(r.maxHeight,r.minHeight,20))return false;
  const nodes=new Map(), wires=new Map();
  for(const n of p.pieces){
   if(!validPiece(n,ids,r)||nodes.has(n.id))return false;
   nodes.set(n.id,n);
  }
  if(!p.pieces.some(n=>n.kind==='goal'&&n.active))return false;
  if(portals)for(const t of portals.content.portals)if(ids.has(t.from)&&ids.has(t.to)){
   nodes.set('out:'+t.id,{kind:'out',map:t.from});nodes.set('in:'+t.id,{kind:'in',map:t.to});
   wires.set('out:'+t.id,['in:'+t.id]);
  }
  for(const l of p.links){
   if(!fields(l,['from','to'])||wires.has(l.from)||l.from===l.to)return false;
   const a=nodes.get(l.from)??(!portals&&terminal(l.from,'in')?{kind:'in'}:null);
   const b=nodes.get(l.to)??(!portals&&terminal(l.to,'out')?{kind:'out'}:null);
   if(!a||!b||a.map&&b.map&&a.map!==b.map||!['bell','candle','relay','in'].includes(a.kind)||
     !['candle','relay','goal','out'].includes(b.kind))return false;
   wires.set(l.from,[l.to]);
  }
  const modified=new Set();
  for(const wire of p.modifiers){
   const a=nodes.get(wire?.from),b=nodes.get(wire?.to);
   if(!fields(wire,['from','to'])||a?.kind!=='blocker'||b?.kind!=='bell'||a.map!==b.map||modified.has(a.id))return false;
   modified.add(a.id);
  }
  const illustrated=new Set();
  for(const graphic of p.graphics){
   if(!fields(graphic,['node','on','off'])||!id(graphic.node)||!nodes.has(graphic.node)||illustrated.has(graphic.node)||
    !graphicPin(graphic.on)||!graphicPin(graphic.off)||!graphic.on&&!graphic.off)return false;
   illustrated.add(graphic.node);
  }
  if(!acyclic(wires))return false;
  byPuzzle.set(puzzle.id,nodes);dependencies.set(puzzle.id,new Set());
 }
 if(!draft.puzzles.some(p=>p.required&&p.type===ritualPuzzleType))return false;
 for(const e of draft.effects){
  if(!fields(e,['sources','mode','targetPuzzle','target','active'])||!['all','any'].includes(e.mode)||typeof e.active!=='boolean'||
    !Array.isArray(e.sources)||!e.sources.length||!id(e.target)||!byPuzzle.get(e.targetPuzzle)?.has(e.target)||
    targets.has(e.targetPuzzle+':'+e.target))return false;
  targets.add(e.targetPuzzle+':'+e.target);
  const seen=new Set();
  for(const s of e.sources){
   if(!fields(s,['puzzle','goal'])||s.puzzle===e.targetPuzzle||!byPuzzle.has(s.puzzle)||
    s.goal!==null&&byPuzzle.get(s.puzzle).get(s.goal)?.kind!=='goal'||seen.has(s.puzzle+':'+s.goal))return false;
   seen.add(s.puzzle+':'+s.goal);dependencies.get(s.puzzle).add(e.targetPuzzle);
  }
 }
 return acyclic(dependencies)&&recipeGraphicsMatch(draft);
}
