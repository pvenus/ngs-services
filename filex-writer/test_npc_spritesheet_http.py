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
 def test_eight_serial_claims_pinned_sources_atomic_publish_and_terminal_readback(self):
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
  artifacts=[atlas('quarter',rawA),atlas('pixel',rawB)]
  def claim(d,stamp):
   with sqlite3.connect(db) as c:
    item=c.execute('SELECT task_id FROM workflow_tasks WHERE task_key=?',('npc_spritesheet_'+d,)).fetchone()[0]
    c.execute("UPDATE workflow_tasks SET status='running',updated_at=? WHERE task_id=?",(stamp,item))
   return {'officialRequestId':oid,'projectId':'binari','taskId':item,'claimStamp':stamp,
           'payloadSha256':sha(json.dumps(request,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode())}
  with self.assertRaises(ValueError):svc.operate('read',{'claim':claim('e',2)})
  with self.assertRaises(ValueError):svc.operate('result',{'officialRequestId':oid})
  for i,d in enumerate(DIRECTIONS):
   c=claim(d,3+i); r=svc.operate('read',{'claim':c})
   self.assertEqual(r['direction'],d)
   self.assertEqual(r['reference']['direction'],{'e':'se','w':'sw'}.get(d,d))
   selected=prepared if d=='n' else plate
   self.assertEqual(r['reference']['stage'],'sprite-quarter' if d=='n' else 'original')
   self.assertEqual(svc.operate('asset',{'claim':c}),selected)
   command={'claim':c,'referenceSha256':sha(selected),'artifacts':artifacts}
   if d=='n':
    source=svc.call('source',{'npcId':who,'portraitName':'named-combat','direction':'n','variants':['pixel']})
    self.assertEqual(source['reference']['stage'],'sprite-pixel')
    self.assertEqual(base64.b64decode(source['base64']),pix_prepared)
   if d=='n':
    with self.assertRaises(ValueError):svc.operate('publish',{**command,'artifacts':[artifacts[0],{**artifacts[1],'width':100}]})
    with self.assertRaises(ValueError):svc.operate('publish',{**command,'referenceSha256':'d'*64})
    with self.assertRaises(ValueError):svc.operate('publish',{**command,'artifacts':[{**a,'width':1600,'height':1280,'columns':5,'rows':4,'frameCount':20} for a in artifacts]})
    self.assertFalse((rid/'spritesheets'/oid).exists())
   out=svc.operate('publish',command)
   self.assertEqual(out,svc.operate('publish',command))
   self.assertEqual(out['resultRef'],resultref(oid,who,d))
   folder=rid/'spritesheets'/oid/d
   self.assertEqual(sorted(p.name for p in folder.iterdir()),['metadata.json','pixel.png','quarter.png'])
   self.assertEqual((folder/'quarter.png').read_bytes(),rawA)
   self.assertEqual((folder/'pixel.png').read_bytes(),rawB)
   with sqlite3.connect(db) as saved:saved.execute("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?",(out['resultRef'],c['taskId']))
  self.assertEqual(svc.operate('result',{'officialRequestId':oid}),{'ok':True,'resultRef':resultref(oid,who)})
  fn=rid/'spritesheets'/oid/'n'/'quarter.png'
  fn.write_bytes(rawB)
  with self.assertRaises(ValueError):svc.operate('result',{'officialRequestId':oid})
  self.call('/v1/scopes/concept/workflow/npc-spritesheet/result','concept',{'npcId':who,'officialRequestId':oid},status=404)
