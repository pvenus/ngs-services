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
def frame(raw):
 return {'bytes':len(raw),'sha256':sha(raw),'base64':base64.b64encode(raw).decode()}
def atlas(variant,raw):
 return {'variant':variant,'frames':[frame(raw)]*16,'width':384,'height':256,'columns':4,'rows':4,'frameCount':16,'sourceWidth':1539,'sourceHeight':1027}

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
  rawA=png(b'\x22\x15\x60\xff',384,256);rawB=png(b'\xe0\xa0\x60\xff',384,256)
  def claim(d,variant,stamp,stage=''):
   key=f'npc_spritesheet_{d}_{variant}'+('_'+stage if stage else '')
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
    if v=='pixel':
     c=claim(d,v,25+i,'pixel')
     with self.assertRaises(ValueError):svc.operate('publish',{**command,'claim':c})
     complete(c,'sprite.transient.'+'c'*64)
    c=claim(d,v,40+i,'split')
    command['claim']=c
    with self.assertRaises(ValueError):svc.operate('read',{'claim':c})
    if i==0:
     from project_data_service.workflow_cinematic import CinematicConflict
     with self.assertRaisesRegex(CinematicConflict,'WORKFLOW_SPRITESHEET_ARTIFACT_INVALID'):
      svc.operate('publish',{**command,'artifacts':[dict(atlas(v,raw),width=100)]})
    if d=='w':
     # A late SW derivative must not replace the original frozen by the W
     # render. Add one per edition only after its source has been read.
     from project_data_service.workflow_cinematic import CinematicConflict
     with self.assertRaises(CinematicConflict):
      svc.operate('publish',{**command,'referenceSha256':'9'*64})
     late=rid/f'assets/portraits/production/combat/sw/sprite-{v}.png'
     late.write_bytes(prepared if v=='quarter' else pix_prepared)
    out=svc.operate('publish',command)
    self.assertEqual(out,svc.operate('publish',command))
    self.assertEqual(out['resultRef'],resultref(oid,who,d,v))
    folder=rid/'spritesheets'/oid/d/v
    self.assertEqual(sorted(p.name for p in folder.iterdir()),['frames','metadata.json'])
    self.assertEqual(len(list((folder/'frames').glob('*.png'))),16)
    self.assertTrue(all(p.read_bytes()==raw for p in (folder/'frames').glob('*.png')))
    if d=='w':
     ref=json.loads((folder/'metadata.json').read_bytes())['reference']
     self.assertTrue(ref['referencePath'].endswith('/sw/original.png'))
     self.assertEqual(ref['sha256'],sha(plate))
     late.unlink()
    complete(c,out['resultRef'])
  self.assertEqual(svc.operate('result',{'officialRequestId':oid}),{'ok':True,'resultRef':resultref(oid,who)})
  from project_data_service.workflow_file_update import WorkflowFileUpdate
  from project_data_service.workflow_cinematic import CinematicConflict
  rel=who+'/spritesheets/'+oid+'/n/quarter/frames/raw-15.png'
  edit_id='request.official.'+'c'*64
  edit=dict(schemaVersion='ngs.file-update.v1',projectId='binari',target=dict(root='canonical-files/binari/npcs',kind='spritesheet',path=rel),
            expected=dict(revision=1,officialRequestId=oid),content=dict(sha256=sha(rawA),x=2,y=-1))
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
  relocated=png(b'\x55\xaa\x03\xff',384,256)
  command={'claim':edit_claim,'artifact':frame(relocated)}
  out=update.operate('publish',command)
  self.assertEqual(out['resultRef'],'binari/npcs/'+rel)
  self.assertEqual(out,update.operate('publish',command))
  complete(edit_claim,out['resultRef'])
  self.assertEqual(update.operate('result',{'officialRequestId':edit_id}),out)
  output=self.data/'npcs'/rel
  folder=output.parent.parent
  metadata=json.loads((folder/'metadata.json').read_bytes())
  edited=metadata['artifacts']['quarter']['frames'][15]
  self.assertEqual(edited['edit'],{'revision':2,'officialRequestId':edit_id})
  self.assertEqual(output.read_bytes(),relocated)
  self.assertEqual((output.parent/'raw-0.png').read_bytes(),rawA)
  self.assertEqual((output.parent/'raw-8.png').read_bytes(),rawA)
  self.assertEqual((rid/'spritesheets'/oid/'n'/'pixel'/'frames'/'pixel-1.png').read_bytes(),rawB)
  stale=apply('request.official.'+'d'*64,edit)
  with self.assertRaises(CinematicConflict):update.operate('asset',{'claim':stale})
  with self.assertRaises(CinematicConflict):update.operate('publish',{**command,'claim':stale})
  self.assertEqual(svc.operate('result',{'officialRequestId':oid}),{'ok':True,'resultRef':resultref(oid,who)})
  # Batch Apply is three separately claimed steps; first two may only stage.
  batch_id='request.official.'+'e'*64
  batch={**edit,'target':{**edit['target'],'path':rel.rsplit('/',1)[0]},
         'content':{'basis':[sha(rawA)]*15+[sha(relocated)],'frames':[{'index':15,'x':0,'y':0},{'index':0,'x':3,'y':-2}]}}
  subprocess.run(['node','--input-type=module','-e',stage,str(db),batch_id,json.dumps(batch)],cwd=Path(__file__).resolve().parents[1],capture_output=True,check=True)
  def batch_claim(key,stamp):
   with sqlite3.connect(db) as c:
    item=c.execute('SELECT task_id FROM workflow_tasks WHERE official_request_id=? AND task_key=?',(batch_id,'sprite_frames_'+key)).fetchone()[0]
    c.execute("UPDATE workflow_tasks SET status='running',updated_at=? WHERE task_id=?",(stamp,item))
   return dict(officialRequestId=batch_id,projectId='binari',taskId=item,claimStamp=stamp,
               payloadSha256=sha(json.dumps(batch,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()))
  old_metadata=(folder/'metadata.json').read_bytes()
  p_claim=batch_claim('position',110)
  r_claim=batch_claim('reorder',111)
  d_claim=batch_claim('delete_renumber',112)
  self.assertEqual(update.operate('read',{'claim':p_claim}),{'width':384,'height':256})
  self.assertEqual(update.operate('asset',{'claim':p_claim,'index':0}),rawA)
  with self.assertRaises(ValueError):update.operate('asset',{'claim':p_claim,'index':1})
  with self.assertRaises(ValueError):update.operate('publish',{'claim':r_claim})
  with self.assertRaises(ValueError):update.operate('publish',{'claim':d_claim})
  p_packet={'claim':p_claim,'artifact':{'frames':[{'index':0,**frame(rawB)}]}}
  p_receipt=update.operate('publish',p_packet)
  self.assertEqual(update.operate('publish',p_packet),p_receipt)
  self.assertEqual(p_receipt['resultRef'],'ngs-private:npc-spritesheet/'+batch_id+'/position')
  complete(p_claim,p_receipt['resultRef'])
  with self.assertRaises(ValueError):update.operate('publish',{'claim':d_claim})
  r_receipt=update.operate('publish',{'claim':r_claim})
  self.assertEqual(r_receipt['resultRef'],'ngs-private:npc-spritesheet/'+batch_id+'/reorder')
  complete(r_claim,r_receipt['resultRef'])
  self.assertEqual((folder/'metadata.json').read_bytes(),old_metadata)
  self.assertEqual(output.read_bytes(),relocated)
  self.assertEqual((output.parent/'raw-0.png').read_bytes(),rawA)
  # Simulate losing the process just as the terminal durable journal
  # becomes available. The next exact publish must recover without rerender.
  from unittest.mock import patch
  from owned_store import OwnedNPCStore
  recover=OwnedNPCStore.recover_owned
  tripped=[]
  def interrupted_once(store):
   if not tripped and store.safe('.owned-tx.json').exists():
    tripped.append(True)
    raise OSError('injected process loss after durable journal')
   return recover(store)
  with patch.object(OwnedNPCStore,'recover_owned',interrupted_once):
   with self.assertRaises((ValueError,OSError)):update.operate('publish',{'claim':d_claim})
  self.assertEqual(tripped,[True])
  d_receipt=update.operate('publish',{'claim':d_claim})
  self.assertEqual(update.operate('publish',{'claim':d_claim}),d_receipt)
  self.assertEqual(d_receipt['resultRef'],'binari/npcs/'+batch['target']['path'])
  complete(d_claim,d_receipt['resultRef'])
  self.assertEqual(update.operate('result',{'officialRequestId':batch_id}),d_receipt)
  self.assertEqual(sorted(p.name for p in output.parent.glob('*.png')),['raw-0.png','raw-1.png'])
  self.assertEqual((output.parent/'raw-0.png').read_bytes(),relocated)
  self.assertEqual((output.parent/'raw-1.png').read_bytes(),rawB)
  after=json.loads((folder/'metadata.json').read_bytes())['artifacts']['quarter']
  self.assertEqual(after['sequenceEdit'],{'revision':2,'officialRequestId':batch_id})
  self.assertEqual((after['width'],after['height'],after['columns'],after['rows'],after['frameCount'],after['sourceFrameCount']),(384,256,4,4,2,16))
  self.assertEqual(after['frames'][0]['edit'],edited['edit'])
  self.assertEqual((rid/'spritesheets'/oid/'n'/'pixel'/'frames'/'pixel-1.png').read_bytes(),rawB)
  self.assertEqual(svc.operate('result',{'officialRequestId':oid}),{'ok':True,'resultRef':resultref(oid,who)})
  fn=output.parent/'raw-0.png'
  fn.write_bytes(rawB)
  with self.assertRaises(ValueError):svc.operate('result',{'officialRequestId':oid})
  self.call('/v1/scopes/concept/workflow/npc-spritesheet/result','concept',{'npcId':who,'officialRequestId':oid},status=404)
