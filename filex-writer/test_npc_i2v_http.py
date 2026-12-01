import base64,hashlib,json,sqlite3,subprocess
from pathlib import Path
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_npc_i2v import WorkflowNpcI2v
from test_cinematic_sequence_http import png
from test_scope_registry import UnifiedFixture

def sha(b):return hashlib.sha256(b).hexdigest()
class NpcI2vHttp(UnifiedFixture):
 def test_claim_selects_single_pinned_portrait_and_publishes_only_video_and_metadata(self):
  who='character.fixture'; oid='request.official.'+'c'*64
  root=self.data/'npcs'/who
  src=root/'assets/portraits/production/combat/ne/quarter.png'
  src.parent.mkdir(parents=True); still=png(0); src.write_bytes(still)
  pin={'referencePath':f'npcs/{who}/assets/portraits/production/combat/ne/quarter.png','sha256':sha(still)}
  meta={'id':who,'namedPortraits':{'combat':{'officialRequestId':oid}},
        'portraitProduction':{'combat':{'ne':{'quarter':{'officialRequestId':oid,'assetId':sha(still)+'.png'}}}}}
  (root/'metadata.json').write_text(json.dumps(meta))
  request={'schemaVersion':'ngs.npc-animation-i2v.v1','projectId':'binari','npcId':who,'portrait':pin,'name':'서진 시안','seed':0,'fps':24,'steps':20,'frameCount':29,'motionPrompt':'One test.\nSecond line.'}
  db=self.root/'planner.sqlite'
  js="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {canonical,sha} from './workflow-planner/envelope.mjs';
const [path,oid,raw]=process.argv.slice(1),payload=JSON.parse(raw),s=new PlannerStore(path);
const h=sha(canonical(payload));s.stage({officialRequestId:oid,projectId:'binari',requestType:'npc.animation.i2v',schemaVersion:payload.schemaVersion,payload,payloadSha256:h,registeredAt:1,status:'registered'});
s.acknowledge(oid);
const taskId=s.db.prepare('SELECT task_id FROM workflow_tasks').get().task_id;
s.db.prepare("UPDATE workflow_tasks SET status='running',updated_at=5").run();
console.log(JSON.stringify({officialRequestId:oid,projectId:'binari',taskId,payloadSha256:h,claimStamp:5}));s.close();"""
  claim=json.loads(subprocess.run(['node','--input-type=module','-e',js,str(db),oid,json.dumps(request)],
    cwd=Path(__file__).resolve().parents[1],capture_output=True,check=True).stdout)
  db.chmod(0o600);st=db.stat(); verifier=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
  factory=lambda:FilexCASTransport({'endpoint':self.origin,'tokenFile':str(self.secret/'npc'/'writer_token'),
     'schemaVersion':'pds-filex-cas.v1','enabled':True,'projectId':'binari','writerScope':'npc'})
  svc=WorkflowNpcI2v(verifier,writer_factory=factory,readiness=lambda:True)
  self.assertTrue(svc.ready())
  self.assertEqual(request,svc.operate('read',{'claim':claim}))
  self.assertEqual(still,svc.operate('asset',{'claim':claim}))
  legacy={'sourceId':'named-combat','direction':'ne','stage':'quarter','sha256':pin['sha256']}
  self.call('/v1/scopes/npc/workflow/npc-i2v/source','npc',{'npcId':who,'portrait':legacy},status=400)
  for invalid in (pin['referencePath'].replace(who,'character.other'),'/'+pin['referencePath'],
                  pin['referencePath'].replace('/combat/','/../'),pin['referencePath'].replace('quarter.png','metadata.json')):
   self.call('/v1/scopes/npc/workflow/npc-i2v/source','npc',{'npcId':who,'portrait':{**pin,'referencePath':invalid}},status=400)
  clip=b'0000ftyp'+b'a'*28
  a={'sha256':sha(clip),'bytes':len(clip),'base64':base64.b64encode(clip).decode(),'mimeType':'video/mp4',
      'width':480,'height':480,'fps':24,'frameCount':29,'seed':0,'steps':20}
  with self.assertRaises(ValueError):svc.operate('publish',{'claim':claim,'artifact':{**a,'seed':1}})
  for invalid in ({**a,'steps':19},{**a,'fps':16},{**a,'frameCount':17}):
   with self.assertRaises(ValueError):svc.operate('publish',{'claim':claim,'artifact':invalid})
  done=svc.operate('publish',{'claim':claim,'artifact':a})
  self.assertEqual(done,svc.operate('publish',{'claim':claim,'artifact':a}))
  folder=root/'i2v-animations'/oid
  self.assertEqual(sorted(p.name for p in folder.iterdir()),['metadata.json','video.mp4'])
  self.assertEqual((folder/'video.mp4').read_bytes(),clip)
  self.assertEqual(json.loads((folder/'metadata.json').read_text())['motionPrompt'],request['motionPrompt'])
  self.assertEqual(json.loads((folder/'metadata.json').read_text())['seed'],0)
  saved=json.loads((folder/'metadata.json').read_text());self.assertEqual((saved['fps'],saved['frameCount'],saved['steps']),(24,29,20))
  with sqlite3.connect(db) as c:c.execute("UPDATE workflow_tasks SET status='completed',result_ref=?",(done['resultRef'],))
  self.assertEqual(svc.operate('result',{'officialRequestId':oid}),done)
  self.call('/v1/scopes/concept/workflow/npc-i2v/source','concept',{'npcId':who,'portrait':pin},status=404)
  target={'root':'canonical-files/binari/npcs/animation-items','path':who+'/'+oid,'kind':'directory'}
  command={'operationId':'workflow.task.'+'d'*64,'target':target,'expected':{'officialRequestId':oid,'sha256':sha(clip)}}
  removed=json.loads(self.call('/v1/scopes/npc/storage/delete-target','npc',command))
  self.assertTrue(removed['targetAbsent'])
  self.assertEqual(removed,json.loads(self.call('/v1/scopes/npc/storage/delete-target','npc',command)))
  self.assertFalse(folder.exists())
  self.assertEqual(len(list((self.data/'npcs'/'.versions').glob('*/target/video.mp4'))),1)
