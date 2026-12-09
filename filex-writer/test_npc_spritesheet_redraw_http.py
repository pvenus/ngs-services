import hashlib,json,sqlite3,subprocess
from pathlib import Path
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_npc_spritesheet_redraw import WorkflowNpcSpriteRedraw
from project_data_service.workflow_cinematic import CinematicConflict
from test_npc_spritesheet_http import png,frame,sha
from test_scope_registry import UnifiedFixture

class NpcSpriteRedrawHttp(UnifiedFixture):
 def test_claimed_redraw_only_replaces_one_frame_and_uses_adjacent_pin(self):
  self.check_claimed_redraw('quarter',9,448,352,3,3)
 def test_source_redraw_9_frames(self):
  self.check_claimed_redraw('source',9,341,341,3,3)
 def test_source_redraw_12_frames(self):
  self.check_claimed_redraw('source',12,256,341,4,3)
 def test_source_redraw_16_frames(self):
  self.check_claimed_redraw('source',16,256,256,4,4)
 def check_claimed_redraw(self,edition,count,width,height,columns,rows):
  npc='npc.fixture'; source='request.official.'+'a'*64
  prefix=f'{npc}/spritesheets/{source}/se/{edition}'
  folder=self.data/'npcs'/prefix
  (folder/'frames').mkdir(parents=True)
  prev,cur,other,new=(png(bytes((n,0,0,255)),width,height) for n in (10,20,30,40))
  raws=[prev,cur]+[other]*(count-2)
  frames=[]
  for i,raw in enumerate(raws):
   (folder/f'frames/raw-{i}.png').write_bytes(raw);frames.append({'sha256':sha(raw),'bytes':len(raw)})
  meta_file=folder/'metadata.json'
  meta={'schemaVersion':'ngs.npc-animation-spritesheet-result.v1','fps':16,'npcId':npc,'officialRequestId':source,'direction':'se','variants':[edition],'artifacts':{edition:{
   'width':width,'height':height,'columns':columns,'rows':rows,'frameCount':count,'frames':frames,
   **({'sourceWidth':1024,'sourceHeight':1024} if edition=='source' else {})}},'reference':{'stage':'sprite-quarter'}}
  meta_file.write_text(json.dumps(meta))
  payload={'schemaVersion':'ngs.npc-spritesheet-frame-redraw.v1','projectId':'binari',
   'target':{'root':'canonical-files/binari/npcs','kind':'spritesheet','path':prefix+'/frames/raw-1.png'},
   'expected':{'revision':1,'officialRequestId':source},'content':{'sha256':sha(cur),'previousSha256':sha(prev),'motionPrompt':'Raise the blade.'}}
  db=self.root/'planner.sqlite'
  js="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {canonical,sha} from './workflow-planner/envelope.mjs';
const [path,oid,raw]=process.argv.slice(1),payload=JSON.parse(raw),s=new PlannerStore(path);
const h=sha(canonical(payload));s.stage({officialRequestId:oid,projectId:'binari',requestType:'npc.animation.spritesheet.frame.redraw',schemaVersion:payload.schemaVersion,payload,payloadSha256:h,registeredAt:1,status:'registered'});
s.acknowledge(oid);s.close();"""
  def stage(ident,p):
   oid='request.official.'+ident*64
   subprocess.run(['node','--input-type=module','-e',js,str(db),oid,json.dumps(p)],cwd=Path(__file__).resolve().parents[1],check=True)
   with sqlite3.connect(db) as c:
    item=c.execute('SELECT task_id FROM workflow_tasks WHERE official_request_id=?',(oid,)).fetchone()[0]
    c.execute("UPDATE workflow_tasks SET status='running',updated_at=50 WHERE task_id=?",(item,))
   return {'officialRequestId':oid,'projectId':'binari','taskId':item,'claimStamp':50,
    'payloadSha256':hashlib.sha256(json.dumps(p,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()}
  claim=stage('b',payload)
  db.chmod(0o600);stat=db.stat();verifier=PrivatePlannerClaim(str(db),stat.st_dev,stat.st_ino);verifier.file_save_handoff=True
  factory=lambda:FilexCASTransport({'endpoint':self.origin,'tokenFile':str(self.secret/'npc'/'writer_token'),
   'schemaVersion':'pds-filex-cas.v1','enabled':True,'projectId':'binari','writerScope':'npc'})
  svc=WorkflowNpcSpriteRedraw(verifier,writer_factory=factory)
  self.assertTrue(svc.ready())
  with self.assertRaises(ValueError):svc.operate('read',{'claim':{**claim,'claimStamp':51}})
  with self.assertRaises(FileNotFoundError):svc.operate('result',{'claim':claim})
  with sqlite3.connect(db) as c:
   self.assertEqual(c.execute('SELECT status,save_started_at FROM workflow_tasks').fetchone(),('running',None))
  self.assertEqual(svc.operate('read',{'claim':claim}),{**payload,'width':width,'height':height})
  self.assertEqual(svc.operate('asset',{'claim':claim,'source':'current'}),cur)
  self.assertEqual(svc.operate('asset',{'claim':claim,'source':'previous'}),prev)
  wrong=stage('c',{**payload,'content':{**payload['content'],'previousSha256':sha(other)}})
  with self.assertRaises(CinematicConflict):svc.operate('read',{'claim':wrong})
  (folder/'frames/raw-0.png').write_bytes(other)
  command={'claim':claim,'artifact':frame(new)}
  with self.assertRaises(CinematicConflict):svc.operate('publish',command)
  with sqlite3.connect(db) as c:c.execute("UPDATE workflow_tasks SET status='running',updated_at=51 WHERE task_id=?",(claim['taskId'],))
  claim['claimStamp']=51
  (folder/'frames/raw-0.png').write_bytes(prev)
  result=svc.operate('publish',command)
  self.assertEqual(result,{'ok':True,'resultRef':'binari/npcs/'+payload['target']['path']})
  self.assertEqual(svc.operate('result',{'claim':claim}),result)
  with sqlite3.connect(db) as c:c.execute("UPDATE workflow_tasks SET status='completed',result_ref=?,save_started_at=NULL WHERE task_id=?",(result['resultRef'],claim['taskId']))
  self.assertEqual(svc.operate('result',{'officialRequestId':claim['officialRequestId']}),result)
  self.assertEqual([(folder/f'frames/raw-{i}.png').read_bytes() for i in range(count)],[prev,new]+[other]*(count-2))
  updated=json.loads(meta_file.read_bytes())
  self.assertEqual(updated['reference'],meta['reference'])
  updated_frames=updated['artifacts'][edition]['frames']
  self.assertEqual(updated_frames[1],{'sha256':sha(new),'bytes':len(new),'edit':{'revision':2,'officialRequestId':claim['officialRequestId']}})
  self.assertEqual(updated_frames[:1]+updated_frames[2:],frames[:1]+frames[2:])
  first=stage('d',{**payload,'target':{**payload['target'],'path':prefix+'/frames/raw-0.png'},
                  'content':{**payload['content'],'sha256':sha(prev),'previousSha256':None}})
  self.assertEqual(svc.operate('asset',{'claim':first,'source':'current'}),prev)
  with self.assertRaises(FileNotFoundError):svc.operate('asset',{'claim':first,'source':'previous'})
  # Inject the crash window after atomic PNG replacement but before the
  # metadata and terminal receipt writes. Retry recovers without a model call.
  packet={'npcId':npc,'officialRequestId':source,'direction':'se','variant':edition,'frame':0,
   'redrawRequestId':first['officialRequestId'],'expected':payload['expected'],
   'content':{**payload['content'],'sha256':sha(prev),'previousSha256':None}}
  receipt={'inputSha256':sha(json.dumps(packet,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()),
   'sha256':sha(other),'status':'prepared'}
  receipts=self.data/'npcs'/'.requests'
  proof=receipts/(sha(('spritesheet-frame-redraw:'+first['officialRequestId']).encode())+'.json')
  proof.write_text(json.dumps(receipt))
  with self.assertRaises(FileNotFoundError):svc.operate('result',{'claim':first})
  (folder/'frames/raw-0.png').write_bytes(other)
  recovered=svc.operate('result',{'claim':first})
  self.assertEqual(recovered,{'ok':True,'resultRef':'binari/npcs/'+prefix+'/frames/raw-0.png'})
  self.assertEqual(json.loads(proof.read_bytes()),{**receipt,'status':'committed'})
  final=json.loads(meta_file.read_bytes())['artifacts'][edition]['frames']
  self.assertEqual(final[0]['sha256'],sha(other))
  self.assertEqual(final[1:],updated_frames[1:])
  if edition=='source':
   batch={'npcId':npc,'officialRequestId':source,'direction':'se','variant':'source',
    'editRequestId':'request.official.'+'e'*64,'expected':{'revision':1,'officialRequestId':source},
    'content':{'basis':[f['sha256'] for f in final],
    'frames':[{'index':j,'x':0,'y':0} for j in range(count-1,0,-1)]}}
   seq='/v1/scopes/npc/workflow/npc-spritesheet/sequence-'
   self.assertEqual(json.loads(self.call(seq+'context','npc',batch)),{'width':width,'height':height})
   self.call(seq+'position','npc',{**batch,'artifact':{'frames':[]}})
   self.call(seq+'reorder','npc',batch)
   self.call(seq+'delete-renumber','npc',batch)
   source_after=json.loads(meta_file.read_bytes())['artifacts']['source']
   self.assertEqual(source_after['frameCount'],count-1)
   self.assertEqual(source_after['sourceFrameCount'],count)
   self.assertEqual(source_after['frames'],list(reversed(final[1:])))

