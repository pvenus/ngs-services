"""Claim-bound access to a pinned NPC portrait and immutable Q4 MP4 result."""
import base64,hashlib,os
from .filex_writer_binding import writer
from .workflow_cinematic import need,keys,match,OFFICIAL,serve as serve_cinematic,renderer_ready
from .workflow_cinematic_sequence import exact_claim
from .workflow_cinematic import canonical,strict_json
from .workflow_cinematic_sequence import READY_FILE,READY_SCHEMA
from .workflow_save_reservation import optionally_save
FAMILY='npc.animation.i2v'
SCHEMA='ngs.npc-animation-i2v.v1'
TASK='npc.animation.i2v.render'
KEY='npc_i2v_render'
PATH='/v1/npcs/ownership/workflow-i2v'
CAP='workflow.npc-i2v-write.v1'
ROUTES=(PATH,PATH+'/read',PATH+'/asset',PATH+'/result')
WRITER='/v1/workflow/npc-i2v'
def sha(b):return hashlib.sha256(b).hexdigest()
def checked_graph(db,oid):
 need(match(oid,OFFICIAL))
 r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
 need(r is not None and r['request_type']==FAMILY and r['schema_version']==SCHEMA and r['project_id']=='binari' and r['state']=='planned' and r['reason'] in (None,'RS_COMPLETED'))
 raw=r['payload'].encode()
 p=strict_json(raw)
 fields=('schemaVersion','projectId','npcId','name','portrait','motionPrompt')
 need(keys(p,(*fields,*(k for k in ('seed','fps','steps','frameCount') if k in p))) and
  ('seed' not in p or type(p['seed']) is int and 0<=p['seed']<2**48) and
  ('frameCount' not in p or type(p['frameCount']) is int and p['frameCount'] in range(17,82,4)) and
  ('fps' not in p or type(p['fps']) is int and p['fps'] in (16,24)) and
  ('steps' not in p or type(p['steps']) is int and p['steps'] in (4,8,12,16,20)) and p['projectId']=='binari' and p['schemaVersion']==SCHEMA and sha(raw)==r['payload_sha256'])
 rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(oid,)).fetchall()
 need(len(rows)==1)
 t=rows[0]
 need(t['task_type']==TASK and t['task_key']==KEY and t['worker_type']=='animation' and t['depends_on_task_id'] is None and t['task_input']==r['payload']
  and t['task_id']=='workflow.task.'+sha(canonical([oid,KEY])))
 return r,t,p

class WorkflowNpcI2v:
 def __init__(self,planner,writer_factory=None,readiness=None):
  self.planner=planner
  self.writer_factory=writer_factory or (lambda:writer('npc'))
  self.readiness=readiness or (lambda:renderer_ready(os.environ.get('WORKFLOW_CINEMATIC_SEQUENCE_ANIMATION_READY_FILE',READY_FILE),schema=READY_SCHEMA))
 def ready(self):
  if not self.readiness():return False
  with self.planner.snapshot():pass
  with self.writer_factory() as tx:return tx.capabilities().get('workflowNpcI2vV1') is True
 def call(self,op,p):
  need(op in ('source','publish','result'))
  with self.writer_factory() as tx:
   value=tx.call('POST',WRITER+'/'+op,p,missing=True)
  if value is None:raise FileNotFoundError('NPC I2V asset or result')
  return value
 def operate(self,op,packet):
  if op=='result':
   need(keys(packet,('officialRequestId',)))
   oid=packet['officialRequestId']
   with self.planner.snapshot() as db:
    _,t,p=checked_graph(db,oid)
    need(t['status']=='completed')
   ref=f'binari/npcs/{p["npcId"]}/i2v-animations/{oid}/metadata.json'
   need(t['result_ref']==ref)
   m=self.call('result',{'npcId':p['npcId'],'officialRequestId':oid})
   need(m['officialRequestId']==oid and all(m.get(k)==p[k] for k in ('npcId','name','portrait','motionPrompt')) and all(k not in p or m.get(k)==p[k] for k in ('seed','fps','steps','frameCount')))
   return {'ok':True,'resultRef':ref}
  need(op in ('read','asset','publish') and keys(packet,('claim','artifact') if op=='publish' else ('claim',)))
  with exact_claim(self.planner,packet['claim'],checked_graph) as (oid,p):
   if op=='read':return p
   if op=='asset':
    a=self.call('source',{'npcId':p['npcId'],'portrait':p['portrait']})
    need(a.get('sha256')==p['portrait']['sha256'] and type(a.get('base64')) is str and len(a['base64'])<=4*((8*1024*1024+2)//3))
    raw=base64.b64decode(a['base64'],validate=True)
    need(sha(raw)==p['portrait']['sha256'] and raw.startswith(b'\x89PNG\r\n\x1a\n'))
    return raw
   with optionally_save(self.planner,packet['claim'],True,continuation=True):
    a=packet['artifact']
    m=self.call('publish',{'npcId':p['npcId'],'officialRequestId':oid,'request':p,'artifact':a})
    need(m['officialRequestId']==oid and m['sha256']==a['sha256'] and all(m.get(k)==p[k] for k in ('npcId','name','portrait','motionPrompt')) and all(k not in p or m.get(k)==p[k] for k in ('seed','fps','steps','frameCount')))
   return {'ok':True,'resultRef':f'binari/npcs/{p["npcId"]}/i2v-animations/{oid}/metadata.json'}

def serve(handler):
 return serve_cinematic(handler,attribute='workflow_npc_i2v',path=PATH,capability=CAP,implementation=WorkflowNpcI2v)
