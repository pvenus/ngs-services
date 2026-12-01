import base64,hashlib,json,sqlite3,struct,subprocess,zlib
from pathlib import Path
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_npc_spritesheet import WorkflowNpcSprite,DIRECTIONS,resultref
from test_scope_registry import UnifiedFixture

def sha(b):return hashlib.sha256(b).hexdigest()
def png(pixel,width,height):
 def chunk(kind,data):
  blob=kind+data
  return struct.pack('>I',len(data))+blob+struct.pack('>I',zlib.crc32(blob))
 data=(b'\x00'+pixel*width)*height
 return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(data))+chunk(b'IEND',b'')
def atlas(variant,raw):
 return {'variant':variant,'bytes':len(raw),'sha256':sha(raw),'base64':base64.b64encode(raw).decode(),
         'width':1344,'height':1056,'columns':3,'rows':3,'frameCount':9}

class NpcSpriteHttp(UnifiedFixture):
 def test_independent_claims_pinned_sources_and_terminal_readback(self):
  who='npc.fixture'; oid='request.official.'+'a'*64
  rid=self.data/'npcs'/who
  plate=png(b'\xca\x42\x05\xff',12,13)
  for d in ('n','ne','se','s','sw','nw'):
   p=rid/f'assets/portraits/production/combat/{d}/original.png'
   p.parent.mkdir(parents=True);p.write_bytes(plate)
  prepared=png(b'\x42\x05\xca\xff',448,352)
  pix_prepared=png(b'\x05\xca\x42\xff',448,352)
  target=rid/'assets/portraits/production/combat/n'
  (target/'sprite-quarter.png').write_bytes(prepared)
  (target/'sprite-pixel.png').write_bytes(pix_prepared)
  request={'schemaVersion':'ngs.npc-animation-spritesheet.v1','projectId':'binari','npcId':who,
           'name':'달리기','portraitName':'named-combat','variants':['quarter','pixel'],'motionPrompt':'Run once.\nKeep body in frame.'}
  db=self.root/'planner.sqlite'
  js="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {canonical,sha} from './workflow-planner/envelope.mjs';
const [path,oid,raw]=process.argv.slice(1),payload=JSON.parse(raw),s=new PlannerStore(path);
const h=sha(canonical(payload));s.stage({officialRequestId:oid,projectId:'binari',requestType:'npc.animation.spritesheet',schemaVersion:payload.schemaVersion,payload,payloadSha256:h,registeredAt:1,status:'registered'});
s.acknowledge(oid);s.close();"""
  subprocess.run(['node','--input-type=module','-e',js,str(db),oid,json.dumps(request)],cwd=Path(__file__).resolve().parents[1],capture_output=True,check=True)
  db.chmod(0o600);stat=db.stat(); verifier=PrivatePlannerClaim(str(db),stat.st_dev,stat.st_ino)
  factory=lambda:FilexCASTransport({'endpoint':self.origin,'tokenFile':str(self.secret/'npc'/'writer_token'),
     'schemaVersion':'pds-filex-cas.v1','enabled':True,'projectId':'binari','writerScope':'npc'})
  svc=WorkflowNpcSprite(verifier,writer_factory=factory,readiness=lambda:True)
  self.assertTrue(svc.ready())
  self.assertFalse(WorkflowNpcSprite(verifier,writer_factory=factory,readiness=lambda:False).ready())
  rawA=png(b'\x22\x15\x60\xff',1344,1056);rawB=png(b'\xe0\xa0\x60\xff',1344,1056)
  def claim(d,variant,stamp,finish=False):
   key=f'npc_spritesheet_{d}_{variant}'+('_postprocess' if finish else '')
   with sqlite3.connect(db) as c:
    item=c.execute('SELECT task_id FROM workflow_tasks WHERE task_key=?',(key,)).fetchone()[0]
    c.execute("UPDATE workflow_tasks SET status='running',updated_at=? WHERE task_id=?",(stamp,item))
   return {'officialRequestId':oid,'projectId':'binari','taskId':item,'claimStamp':stamp,
           'payloadSha256':sha(json.dumps(request,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode())}
  def complete(c,result):
   with sqlite3.connect(db) as saved:saved.execute("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?",(result,c['taskId']))
  with self.assertRaises(ValueError):svc.operate('result',{'officialRequestId':oid})
  for i,d in enumerate(reversed(DIRECTIONS)):
   for v in ('pixel','quarter'):
    c=claim(d,v,3+i)
    r=svc.operate('read',{'claim':c})
    self.assertEqual(r['variants'],[v])
    self.assertEqual(r['direction'],d)
    self.assertEqual(r['reference']['direction'],{'e':'se','w':'sw'}.get(d,d))
    selected=(pix_prepared if v=='pixel' else prepared) if d=='n' else plate
    self.assertEqual(svc.operate('asset',{'claim':c}),selected)
    raw=rawA if v=='quarter' else rawB
    command={'claim':c,'referenceSha256':sha(selected),'artifacts':[atlas(v,raw)]}
    with self.assertRaises(ValueError):svc.operate('publish',command)
    complete(c,'sprite.transient.'+'b'*64)
    c=claim(d,v,30+i,True)
    command['claim']=c
    with self.assertRaises(ValueError):svc.operate('read',{'claim':c})
    if i==0:
     with self.assertRaises(ValueError):svc.operate('publish',{**command,'artifacts':[dict(atlas(v,raw),width=100)]})
    out=svc.operate('publish',command)
    self.assertEqual(out,svc.operate('publish',command))
    self.assertEqual(out['resultRef'],resultref(oid,who,d,v))
    folder=rid/'spritesheets'/oid/d/v
    self.assertEqual(sorted(p.name for p in folder.iterdir()),['metadata.json',v+'.png'])
    self.assertEqual((folder/(v+'.png')).read_bytes(),raw)
    complete(c,out['resultRef'])
  self.assertEqual(svc.operate('result',{'officialRequestId':oid}),{'ok':True,'resultRef':resultref(oid,who)})
  from project_data_service.workflow_file_update import WorkflowFileUpdate
  from project_data_service.workflow_cinematic import CinematicConflict
  rel=who+'/spritesheets/'+oid+'/n/quarter'
  edit_id='request.official.'+'c'*64
  offsets=[dict(x=0,y=0) for _ in range(9)];offsets[0]=dict(x=2,y=-1);offsets[1]=dict(x=-3,y=4)
  edit=dict(schemaVersion='ngs.file-update.v1',projectId='binari',target=dict(root='canonical-files/binari/npcs',kind='spritesheet',path=rel),
            expected=dict(revision=1,officialRequestId=oid),content=dict(sha256=sha(rawA),offsets=offsets))
  stage=js.replace("requestType:'npc.animation.spritesheet'","requestType:'file.update'")
  def apply(edit_id, edit):
   subprocess.run(['node','--input-type=module','-e',stage,str(db),edit_id,json.dumps(edit)],cwd=Path(__file__).resolve().parents[1],capture_output=True,check=True)
   with sqlite3.connect(db) as c:
    item=c.execute("SELECT task_id FROM workflow_tasks WHERE official_request_id=?",(edit_id,)).fetchone()[0]
    c.execute("UPDATE workflow_tasks SET status='running',updated_at=100 WHERE task_id=?",(item,))
   return dict(officialRequestId=edit_id,projectId='binari',taskId=item,claimStamp=100,
               payloadSha256=sha(json.dumps(edit,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()))
  edit_claim=apply(edit_id,edit)
  update=WorkflowFileUpdate(verifier,npc_factory=factory)
  self.assertEqual(update.operate('asset',{'claim':edit_claim}),rawA)
  # Stand-in for the separately tested worker rendering. Filex receives and
  # pins the output but does not run any pixel transformation itself.
  points=bytearray((1344*4+1)*1056)
  for x,y in ((2,0),(448,4),(896,0)):
   n=y*(1344*4+1)+1+x*4;points[n:n+4]=b'\x22\x15\x60\xff'
  block=zlib.compress(points)
  def chunk(kind,data):
   return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data))
  relocated=rawA[:33]+chunk(b'IDAT',block)+chunk(b'IEND',b'')
  command={'claim':edit_claim,'artifact':atlas('quarter',relocated)}
  out=update.operate('publish',command)
  self.assertEqual(out,update.operate('publish',command))
  complete(edit_claim,out['resultRef'])
  self.assertEqual(update.operate('result',{'officialRequestId':edit_id}),out)
  folder=self.data/'npcs'/rel
  metadata=json.loads((folder/'metadata.json').read_bytes())
  self.assertEqual(metadata['edit'],{'revision':2,'officialRequestId':edit_id})
  output=folder/('quarter-'+metadata['artifacts']['quarter']['sha256']+'.png')
  self.assertFalse((folder/'quarter.png').exists())
  raw=output.read_bytes()
  decoded=zlib.decompress(raw[41:-16])
  stride=1344*4+1
  def pixel(x,y):return decoded[y*stride+1+x*4:y*stride+5+x*4]
  self.assertEqual(pixel(1,0),b'\x00'*4)
  self.assertEqual(pixel(2,0),b'\x22\x15\x60\xff')
  self.assertEqual(pixel(448,3),b'\x00'*4)
  self.assertEqual(pixel(448,4),b'\x22\x15\x60\xff')
  self.assertEqual(pixel(896,0),b'\x22\x15\x60\xff')
  self.assertEqual((rid/'spritesheets'/oid/'n'/'pixel'/'pixel.png').read_bytes(),rawB)
  stale=apply('request.official.'+'d'*64,edit)
  with self.assertRaises(CinematicConflict):update.operate('asset',{'claim':stale})
  with self.assertRaises(CinematicConflict):update.operate('publish',{**command,'claim':stale})
  self.assertEqual(svc.operate('result',{'officialRequestId':oid}),{'ok':True,'resultRef':resultref(oid,who)})
  fn=output
  fn.write_bytes(rawB)
  with self.assertRaises(ValueError):svc.operate('result',{'officialRequestId':oid})
  self.call('/v1/scopes/concept/workflow/npc-spritesheet/result','concept',{'npcId':who,'officialRequestId':oid},status=404)
