import base64,hashlib,json,sqlite3,struct,subprocess,zlib
from pathlib import Path
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_npc_spritesheet import WorkflowNpcSprite,WorkflowNpcSpriteUpscale,DIRECTIONS,resultref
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
  db.chmod(0o600);stat=db.stat(); verifier=PrivatePlannerClaim(str(db),stat.st_dev,stat.st_ino); verifier.file_save_handoff=True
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
   with sqlite3.connect(db) as saved:saved.execute("UPDATE workflow_tasks SET status='completed',result_ref=?,save_started_at=NULL WHERE task_id=?",(result,c['taskId']))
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
     c=claim(d,v,100+i,'split');command['claim']=c
    if d=='w':
     # A late SW derivative must not replace the original frozen by the W
     # render. Add one per edition only after its source has been read.
     from project_data_service.workflow_cinematic import CinematicConflict
     with self.assertRaises(CinematicConflict):
      svc.operate('publish',{**command,'referenceSha256':'9'*64})
     c=claim(d,v,200+i,'split');command['claim']=c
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
  # The remainder is the existing low-level edit replay fixture. The
  # canonical spritesheet publication above used the required save handoff.
  verifier.file_save_handoff=False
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
         'content':{'basis':[sha(rawA)]*15+[sha(relocated)],'frames':[{'index':15,'x':0,'y':0},{'index':0,'x':0,'y':0,'scaleX':135,'scaleY':80}]}}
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


 def test_v2v_claim_samples_both_endpoints_and_publishes_only_after_same_direction_upscale(self):
  self._verify_full_v2v_square_frames(16)

 def test_v2v_12_publishes_rectangular_atlases_with_square_frames(self):
  self._verify_full_v2v_square_frames(12)

 def test_v2v_9_uses_exact_square_cells_without_atlas_remainder(self):
  self._verify_full_v2v_square_frames(9)

 def _verify_full_v2v_square_frames(self,count):
  columns,rows,base_side={9:(3,3,341),12:(4,3,295),16:(4,4,256)}[count]
  side=base_side*2
  width,height=columns*base_side,rows*base_side
  who='npc.v2v-fixture'; oid='request.official.'+'1'*64; iid='animation.'+'2'*64
  rid=self.data/'npcs'/who
  plate=png(b'\x03\x08\x18\xff',8,12)
  def put(path,body):
   p=rid/path;p.parent.mkdir(parents=True,exist_ok=True)
   if type(body)is dict:body=json.dumps(body,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
   p.write_bytes(body)
   return sha(body)
  put('assets/portraits/representative/portrait.png',plate)
  direction_hashes={}
  for d in DIRECTIONS:
   raw=[png(bytes([i,6,20,255]),3,4) for i in range(25)]
   frames=[{'assetId':put(f'animation-items/{iid}/assets/raw/{d}/raw-{i}.png',b)+'.png',
            'sha256':sha(b),'bytes':len(b),'mimeType':'image/png','index':i} for i,b in enumerate(raw)]
   dg=put(f'animation-items/{iid}/raw/{d}.json',{'schemaVersion':'ngs.animation-native-png-sequence.v1',
     'npcId':who,'generationId':'sample','direction':d,'presetId':'walk','frameCount':25,'width':3,'height':4,'frames':frames})
   direction_hashes[d]={'rawSha256':dg}
  item={'schemaVersion':'ngs.npc-animation-item.v1','id':iid,'npcId':who,'motion':'walk','generationId':'sample',
        'sourcePresentation':'quarter','directions':direction_hashes}
  put(f'animation-items/{iid}/metadata.json',item)
  put('metadata.json',{'id':who,'animationItems':{iid:item},'portraitSets':{'representative':{'portraitAssetId':sha(plate)+'.png'}}})
  request=dict(schemaVersion='ngs.npc-animation-spritesheet.v1',projectId='binari',npcId=who,
               name='걷기',portraitName='standard-representative',v2vItemId=iid)
  if count!=16:request['v2vFrameCount']=count
  db=self.root/'v2v.sqlite'
  js="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {canonical,sha} from './workflow-planner/envelope.mjs';
const [path,oid,raw]=process.argv.slice(1),payload=JSON.parse(raw),s=new PlannerStore(path);
s.stage({officialRequestId:oid,projectId:'binari',requestType:'npc.animation.spritesheet',schemaVersion:payload.schemaVersion,payload,
 payloadSha256:sha(canonical(payload)),registeredAt:1,status:'registered'});
s.acknowledge(oid);s.close();"""
  subprocess.run(['node','--input-type=module','-e',js,str(db),oid,json.dumps(request)],cwd=Path(__file__).resolve().parents[1],capture_output=True,check=True)
  db.chmod(0o600); stat=db.stat(); verifier=PrivatePlannerClaim(str(db),stat.st_dev,stat.st_ino); verifier.file_save_handoff=True
  factory=lambda:FilexCASTransport({'endpoint':self.origin,'tokenFile':str(self.secret/'npc'/'writer_token'),
    'schemaVersion':'pds-filex-cas.v1','enabled':True,'projectId':'binari','writerScope':'npc'})
  svc=WorkflowNpcSprite(verifier,writer_factory=factory,readiness=lambda:True)
  request_sha=sha(json.dumps(request,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode())
  def claim(d,stage="prepare"):
   with sqlite3.connect(db) as c:
    key=f'npc_spritesheet_{d}_quarter_{stage}'
    task=c.execute('SELECT task_id FROM workflow_tasks WHERE task_key=?',(key,)).fetchone()[0]
    c.execute("UPDATE workflow_tasks SET status='running',updated_at=10 WHERE task_id=?",(task,))
   return dict(officialRequestId=oid,projectId='binari',taskId=task,claimStamp=10,payloadSha256=request_sha)
  def complete(c,ref):
   with sqlite3.connect(db) as conn:conn.execute("UPDATE workflow_tasks SET status='completed',result_ref=?,save_started_at=NULL WHERE task_id=?",(ref,c['taskId']))
  with sqlite3.connect(db) as conn:self.assertEqual(conn.execute('SELECT count(*) FROM workflow_tasks').fetchone(),(32,))
  for d in reversed(DIRECTIONS):
   c=claim(d)
   r=svc.operate('read',{'claim':c})
   self.assertEqual(r['reference']['direction'],'center')
   self.assertEqual(r['reference']['stage'],'original')
   self.assertEqual(r['v2vItemId'],iid)
   self.assertEqual(svc.operate('asset',{'claim':c}),plate)
   self.assertEqual([f['index'] for f in r['v2vFrames']],[round(i*24/(count-1)) for i in range(count)])
   for f in r['v2vFrames']:
    self.assertEqual(sha(svc.operate('asset',{'claim':c,'frameIndex':f['index']})),f['sha256'])
   if d=='nw':
    with self.assertRaises(ValueError):svc.operate('asset',{'claim':c,'frameIndex':1})
   final=claim(d,'assemble')
   request_pngs=[png(bytes([i,20,33,255]),side,side) for i in range(count)]
   base_sheet=png(b'\x11\x16\x21\xff',width,height)
   artifact={'sourceSheet':{'width':width,'height':height,**frame(base_sheet)},'variant':'quarter','width':side,'height':side,'columns':columns,'rows':rows,'frameCount':count,'sourceWidth':width*2,'sourceHeight':height*2,
             'frames':[frame(data) for data in request_pngs]}
   base_frame=png(b'\x11\x16\x21\xff',base_side,base_side)
   if d!='nw':artifact['sourceFrames']=[frame(base_frame)]*count
   command={'claim':final,'referenceSha256':sha(plate),'artifacts':[artifact]}
   with self.assertRaises(ValueError):svc.operate('publish',command)
   complete(c,'sprite.transient.'+'f'*64)
   front=claim(d,'render-sheet')
   with self.assertRaises(ValueError):svc.operate('read',{'claim':front})
   complete(front,'sprite.transient.'+'a'*64)
   with self.assertRaises(ValueError):svc.operate('publish',command)
   if d=='nw':
    with sqlite3.connect(db) as conn:
     other=conn.execute("SELECT task_id FROM workflow_tasks WHERE task_key='npc_spritesheet_n_quarter_upscale-sheet'").fetchone()[0]
     exact=conn.execute('SELECT depends_on_task_id FROM workflow_tasks WHERE task_id=?',(final['taskId'],)).fetchone()[0]
     conn.execute('UPDATE workflow_tasks SET depends_on_task_id=? WHERE task_id=?',(other,final['taskId']))
    with self.assertRaises(ValueError):svc.operate('publish',command)
    with sqlite3.connect(db) as conn:conn.execute('UPDATE workflow_tasks SET depends_on_task_id=? WHERE task_id=?',(exact,final['taskId']))
   complete(claim(d,'upscale-sheet'),'sprite.transient.'+'b'*64)
   if d=='n' and count!=16:
    malformed={**artifact,'sourceWidth':2048,'sourceHeight':2048}
    self.call('/v1/scopes/npc/workflow/npc-spritesheet/publish','npc',
     {'npcId':who,'officialRequestId':oid,'request':{**request,'direction':d,'variants':['quarter']},
      'referenceSha256':sha(plate),'artifacts':[malformed]},status=400)
   result=svc.operate('publish',command)
   m=json.loads((rid/f'spritesheets/{oid}/{d}/quarter/metadata.json').read_bytes())
   self.assertEqual(m['v2vItemId'],iid)
   self.assertEqual(m['artifacts']['quarter']['sourceSheet']['sha256'],sha(base_sheet))
   self.assertEqual((m['artifacts']['quarter']['width'],m['artifacts']['quarter']['height']),(side,side))
   self.assertEqual((rid/f'spritesheets/{oid}/{d}/quarter/source-sheet.png').read_bytes(),base_sheet)
   self.assertNotIn('motionPrompt',m)
   self.assertNotIn('upscaleFactor',m['artifacts']['quarter'])
   self.assertNotIn('scaleLevels',m['artifacts']['quarter'])
   independent=rid/f'spritesheets/{oid}/{d}/source'
   migrate={'npcId':who,'officialRequestId':oid,'direction':d,'sourceSha256':sha(base_sheet),'frames':[frame(base_frame)]*count}
   if d=='nw':
    self.assertFalse(independent.exists())
    self.call('/v1/scopes/npc/workflow/npc-spritesheet/materialize-source','npc',{**migrate,'sourceSha256':'1'*64},status=400)
    self.call('/v1/scopes/npc/workflow/npc-spritesheet/materialize-source','media',migrate,status=401)
    receipt=json.loads(self.call('/v1/scopes/npc/workflow/npc-spritesheet/materialize-source','npc',migrate))
    self.assertEqual(receipt['variant'],'source')
   base_meta=json.loads((independent/'metadata.json').read_bytes())
   self.assertEqual((base_meta['artifacts']['source']['width'],base_meta['artifacts']['source']['height']),(base_side,base_side))
   self.assertEqual((independent/'frames/raw-0.png').read_bytes(),base_frame)
   if d=='s':
    command_base='/v1/scopes/npc/workflow/npc-spritesheet/sequence-'
    p={'npcId':who,'officialRequestId':oid,'direction':d,'variant':'source',
       'editRequestId':'request.official.'+'b'*64,'expected':{'revision':1,'officialRequestId':oid},
       'content':{'basis':[sha(base_frame)]*count,'frames':[{'index':i,'x':0,'y':0} for i in range(1,count)]}}
    self.call(command_base+'position','npc',{**p,'artifact':{'frames':[]}})
    self.call(command_base+'reorder','npc',p)
    self.call(command_base+'delete-renumber','npc',p)
    self.assertEqual(json.loads((independent/'metadata.json').read_bytes())['artifacts']['source']['frameCount'],count-1)
    self.assertEqual(json.loads((rid/f'spritesheets/{oid}/{d}/quarter/metadata.json').read_bytes()),m)
    self.assertEqual((rid/f'spritesheets/{oid}/{d}/quarter/frames/raw-0.png').read_bytes(),request_pngs[0])
    # Source materialization is idempotent and must not reset a live edit.
    self.call('/v1/scopes/npc/workflow/npc-spritesheet/materialize-source','npc',migrate)
    self.assertEqual(json.loads((independent/'metadata.json').read_bytes())['artifacts']['source']['frameCount'],count-1)

   complete(final,result['resultRef'])
  self.assertEqual(svc.operate('result',{'officialRequestId':oid}),{'ok':True,'resultRef':resultref(oid,who)})

  artifact.pop('sourceFrames',None) # A direction replacement does not alter either source edition.
  # Regenerate the south variant in place through the very same four jobs.
  original_oid,original_sha=oid,request_sha
  d='s'; oid='request.official.'+'3'*64
  target=rid/f'spritesheets/{original_oid}/{d}/quarter'
  other=rid/f'spritesheets/{original_oid}/nw/quarter'
  neighbor=(other/'metadata.json').read_bytes()
  before=json.loads((target/'metadata.json').read_bytes())
  base_before=(target/'source-sheet.png').read_bytes()
  edited_base=target.parent/'source'
  source_before={str(path.relative_to(edited_base)):path.read_bytes() for path in edited_base.rglob('*') if path.is_file()}
  self.assertEqual(len(source_before),count) # One deletion; metadata remains

  scoped={**request,'selectedDirection':d,'replaceItemId':original_oid,
    'expectedFrameSha256':[f['sha256'] for f in before['artifacts']['quarter']['frames']]}
  subprocess.run(['node','--input-type=module','-e',js,str(db),oid,json.dumps(scoped)],cwd=Path(__file__).resolve().parents[1],capture_output=True,check=True)
  request_sha=sha(json.dumps(scoped,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode())
  with sqlite3.connect(db) as conn:
   self.assertEqual(conn.execute('SELECT count(*) FROM workflow_tasks WHERE official_request_id=?',(oid,)).fetchone(),(4,))
  def scoped_claim(stage):
   with sqlite3.connect(db) as c:
    task=c.execute('SELECT task_id FROM workflow_tasks WHERE official_request_id=? AND task_key=?',
      (oid,f'npc_spritesheet_{d}_quarter_{stage}')).fetchone()[0]
    c.execute("UPDATE workflow_tasks SET status='running',updated_at=10 WHERE task_id=?",(task,))
   return dict(officialRequestId=oid,projectId='binari',taskId=task,claimStamp=10,payloadSha256=request_sha)
  c=scoped_claim('prepare')
  self.assertEqual(svc.operate('read',{'claim':c})['v2vItemId'],iid)
  complete(c,'sprite.transient.'+'f'*64)
  complete(scoped_claim('render-sheet'),'sprite.transient.'+'a'*64)
  complete(scoped_claim('upscale-sheet'),'sprite.transient.'+'b'*64)
  final=scoped_claim('assemble')
  new_frames=[png(bytes([i,55,33,255]),side,side) for i in range(count)]
  new_base=png(b'\x19\x24\x30\xff',width,height)
  cmd={'claim':final,'referenceSha256':sha(plate),'artifacts':[{**artifact,'sourceSheet':{'width':width,'height':height,**frame(new_base)},'frames':[frame(b) for b in new_frames]}]}
  stale_target={'itemId':original_oid,'direction':d,'variant':'quarter','basis':scoped['expectedFrameSha256']}
  self.call('/v1/scopes/npc/workflow/npc-spritesheet/publish','npc',
    {'npcId':who,'officialRequestId':oid,'request':{**request,'direction':d,'variants':['quarter']},
    'replacement':stale_target,'referenceSha256':sha(plate),
    'artifacts':[{**cmd['artifacts'][0],'sourceFrames':[frame(base_frame)]*count}]},status=400)
  expected={'ok':True,'resultRef':resultref(original_oid,who,d,'quarter')}
  self.assertEqual(svc.operate('publish',cmd),expected)
  self.assertEqual(svc.operate('publish',cmd),expected)
  complete(final,expected['resultRef'])
  self.assertEqual(svc.operate('result',{'officialRequestId':oid}),{'ok':True,'resultRef':resultref(original_oid,who)})
  self.assertEqual((target/'frames/raw-0.png').read_bytes(),new_frames[0])
  self.assertEqual((target/'source-sheet.png').read_bytes(),base_before)
  self.assertEqual({str(path.relative_to(edited_base)):path.read_bytes() for path in edited_base.rglob('*') if path.is_file()},source_before)
  self.assertEqual((other/'metadata.json').read_bytes(),neighbor)
  self.assertFalse((rid/f'spritesheets/{oid}').exists())
  stale_target={'itemId':original_oid,'direction':d,'variant':'quarter','basis':scoped['expectedFrameSha256']}
  self.call('/v1/scopes/npc/workflow/npc-spritesheet/publish','npc',
   {'npcId':who,'officialRequestId':'request.official.'+'4'*64,'request':{**request,'direction':d,'variants':['quarter']},
    'replacement':stale_target,'referenceSha256':sha(plate),'artifacts':cmd['artifacts']},status=409)
  self.assertEqual((target/'frames/raw-0.png').read_bytes(),new_frames[0])
  oid,request_sha=original_oid,original_sha
  if count!=16:return
  # Explicit upscale binds one source direction, including completed edits.
  up=WorkflowNpcSpriteUpscale(verifier,writer_factory=factory)
  self.assertTrue(up.ready())
  self.call('/v1/scopes/concept/workflow/npc-spritesheet/upscale-source','concept',{},status=404)
  d='s'
  source=rid/f'spritesheets/{oid}/{d}/quarter'
  meta=source/'metadata.json'
  original=json.loads(meta.read_bytes())
  # Model an already-published historical sheet, the sole source allowed for the separate upgrade.
  original['artifacts']['quarter'].pop('sourceSheet')
  (source/'source-sheet.png').unlink()
  edited=png(bytes([11,17,20,255]),512,512)
  (source/'frames'/'raw-0.png').write_bytes(edited)
  original['artifacts']['quarter']['frames'][0]={'bytes':len(edited),'sha256':sha(edited),
     'edit':{'revision':2,'officialRequestId':'request.official.'+'6'*64}}
  meta.write_text(json.dumps(original))
  source_before=meta.read_bytes()
  upscale_oid='request.official.'+'9'*64
  upscale=dict(schemaVersion='ngs.npc-animation-spritesheet-upscale',projectId='binari',npcId=who,name='걷기 2배',
               sourceItemId=oid,direction=d,sourceVariant='quarter',
               sourceFrameSha256=[f['sha256'] for f in original['artifacts']['quarter']['frames']])
  subprocess.run(['node','--input-type=module','-e',js.replace("requestType:'npc.animation.spritesheet'","requestType:'npc.animation.spritesheet.upscale'"),
      str(db),upscale_oid,json.dumps(upscale)],cwd=Path(__file__).resolve().parents[1],capture_output=True,check=True)
  with sqlite3.connect(db) as conn:
   jobs=conn.execute("SELECT task_id,task_key,worker_type,depends_on_task_id FROM workflow_tasks WHERE official_request_id=?",(upscale_oid,)).fetchall()
   self.assertEqual(len(jobs),1)
   new_task,key,lane,parent=jobs[0]
   self.assertEqual((key,lane,parent),('npc_spritesheet_upscale','upscale',None))
   conn.execute("UPDATE workflow_tasks SET status='running',updated_at=500 WHERE task_id=?",(new_task,))
  c=dict(officialRequestId=upscale_oid,projectId='binari',taskId=new_task,claimStamp=500,
         payloadSha256=sha(json.dumps(upscale,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()))
  from project_data_service.workflow_cinematic import CinematicConflict
  with self.assertRaises(ValueError):up.operate('read',{'claim':{**c,'claimStamp':499}})
  wrong={**original,'artifacts':{'quarter':{**original['artifacts']['quarter'],'frames':original['artifacts']['quarter']['frames'][::-1]}}}
  meta.write_text(json.dumps(wrong))
  with self.assertRaises(CinematicConflict):up.operate('read',{'claim':c})
  meta.write_bytes(source_before)
  r=up.operate('read',{'claim':c})
  self.assertEqual(r['sourceFrameSha256'],upscale['sourceFrameSha256'])
  self.assertEqual(r['frames'][0]['sha256'],sha(edited))
  pin=r['manifestSha256']
  args={'claim':c,'manifestSha256':pin}
  self.assertEqual(up.operate('asset',{**args,'index':0}),edited)
  meta.write_text(json.dumps({**original,'name':'revision marker'}))
  with self.assertRaises(CinematicConflict):up.operate('asset',{**args,'index':0})
  meta.write_bytes(source_before)
  output=png(bytes([31,29,27,255]),1024,1024)
  new_artifact=dict(artifact,frames=[frame(output)]*16,width=1024,height=1024,upscaleFactor=2)
  new_artifact.pop("sourceSheet")
  pub=up.operate('publish',{**args,'artifact':new_artifact})
  new=rid/f'spritesheets/{upscale_oid}/{d}/quarter'
  self.assertEqual(meta.read_bytes(),source_before)
  self.assertEqual((source/'frames'/'raw-0.png').read_bytes(),edited)
  self.assertEqual((new/'frames'/'raw-0.png').read_bytes(),output)
  self.assertEqual(sorted(x.name for x in new.parent.parent.iterdir()),[d])
  result_meta=json.loads((new/'metadata.json').read_bytes())
  self.assertEqual(result_meta['upscaleSource'],{'itemId':oid,'direction':d,'variant':'quarter','manifestSha256':pin})
  self.assertEqual(result_meta['artifacts']['quarter']['upscaleFactor'],2)
  self.assertEqual(result_meta['v2vItemId'],iid)
  complete(c,pub['resultRef'])
  self.assertEqual(up.operate('result',{'officialRequestId':upscale_oid}),pub)
