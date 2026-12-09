"""Local claim-bound SpriteSheet references, atomic publish and complete readback."""
import base64
import hashlib
import logging
import re
from http.client import HTTPException
import os
from pathlib import Path

from .filex_writer_binding import writer
from .filex_cas_transport import SpriteFilexRefusal
from .workflow_cinematic import CinematicConflict,Denied,CLAIM,HASH,OFFICIAL,SAFE_INT,canonical,keys,match,need,serve as serve_cinematic,strict_json
from .prop_animation_ready import renderer_ready
from .workflow_save_reservation import optionally_save,save_handoff
from .workflow_framework import sprite_scale_writer

FAMILY='npc.animation.spritesheet'
SCHEMA='ngs.npc-animation-spritesheet.v1'
TASK=FAMILY+'.render'
DIRECTIONS=('n','ne','e','se','s','sw','w','nw')
PATH='/v1/npcs/ownership/workflow-spritesheet'
CAP='workflow.npc-spritesheet-write.v1'
ROUTES=(PATH,PATH+'/read',PATH+'/asset',PATH+'/result')
UPSCALE_PATH=PATH+'-upscale'
UPSCALE_CAP='workflow.npc-spritesheet-upscale-write'
UPSCALE_ROUTES=tuple(UPSCALE_PATH+suffix for suffix in ('','/read','/asset','/result'))
UPSCALE_TYPE=FAMILY+'.upscale'
UPSCALE_SCHEMA='ngs.npc-animation-spritesheet-upscale'
UPSCALE_KEY='npc_spritesheet_upscale'
UPSCALE_FIELDS=('schemaVersion','projectId','npcId','name','sourceItemId','direction','sourceVariant','sourceFrameSha256')
WRITER='/v1/workflow/npc-spritesheet'
SLOTS=Path.home()/'Workspaces/Workers/runtime/image-worker-slots'
MARKER='npc-spritesheet-ready.json'
READY='workflow.npc-spritesheet-renderer-ready.v3'
PROVIDER='codex-native-imagegen'
FIELDS=('schemaVersion','projectId','npcId','name','portraitName','variants','motionPrompt')
V2V_FIELDS=FIELDS[:5]+('v2vItemId',)
V2V_ID=r'animation\.[a-f0-9]{64}'
LOG=logging.getLogger(__name__)
MAX_BODY=108*1024*1024
MAX_PNG=5*1024*1024
def sha(raw):return hashlib.sha256(raw).hexdigest()
def resultref(oid,npc,d=None,v=None):return f'binari/npcs/{npc}/spritesheets/{oid}'+(f'/{d}/{v}/metadata.json' if d else '')
def checked_graph(db,oid,*,allow_published_legacy=False):
 need(match(oid,OFFICIAL))
 run=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
 need(run is not None and run['request_type']==FAMILY and run['schema_version']==SCHEMA and run['project_id']=='binari'
      and run['state']=='planned' and run['reason'] in (None,'RS_COMPLETED'))
 raw=run['payload'].encode()
 p=strict_json(raw)
 from_v2v='v2vItemId' in p
 selected='selectedDirection' in p
 routing=('selectedDirection','replaceItemId','expectedFrameSha256')
 production={k:v for k,v in p.items() if k not in routing}
 replacement=p.get('replaceItemId');basis=p.get('expectedFrameSha256')
 need((selected and match(replacement,OFFICIAL) and replacement!=oid and type(basis)is list and
       1<=len(basis)<=16 and all(match(h,HASH) for h in basis)) or not any(k in p for k in routing))
 item_id=replacement or oid
 scope=(p.get('selectedDirection'),) if selected else DIRECTIONS
 need((not selected or scope[0] in DIRECTIONS) and sha(raw)==run['payload_sha256'] and canonical(p)==raw and keys(production,V2V_FIELDS+(('v2vFrameCount',) if 'v2vFrameCount' in p else ()) if from_v2v else FIELDS)
      and p['schemaVersion']==SCHEMA and p['projectId']=='binari'
      and match(p['npcId'],r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}'))
 if from_v2v:
  need(type(p.get('v2vFrameCount',16)) is int and p.get('v2vFrameCount',16) in (9,12,16) and match(p['v2vItemId'],V2V_ID) and match(p['portraitName'],r'(?:standard-representative|named-[a-z0-9][a-z0-9_-]{0,47})'))
  variants=['quarter']
 else:
  variants=p['variants']
  need(match(p['portraitName'],r'(?:standard-(?:idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})')
       and type(variants)is list and 1<=len(variants)<=2 and all(v in ('quarter','pixel') for v in variants) and len(set(variants))==len(variants) and (not selected or len(variants)==1))
 rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 41',(oid,)).fetchall()
 staged=from_v2v and any(r['task_type']==FAMILY+'.prepare' for r in rows)
 published_legacy=allow_published_legacy and from_v2v and all(r['status']=='completed' for r in rows) and any(r['task_type']==FAMILY+'.upscale' for r in rows)
 legacy=any(r['task_type']==FAMILY+'.postprocess' for r in rows)
 need(not (from_v2v and legacy))
 need(not from_v2v or staged or allow_published_legacy and all(r['status']=='completed' for r in rows))
 need(len(rows)==len(scope)*(4 if staged else 2*len(variants)+(0 if legacy or 'pixel' not in variants else 1)))
 by_id={r['task_id']:r for r in rows}
 mapped={}
 for direction in scope:
  for variant in variants:
   if staged:
    archived=allow_published_legacy and run['reason']=='RS_COMPLETED' and any(r['task_type']==FAMILY+'.render-half' for r in rows)
    stage_keys=('prepare','front','back','assemble') if archived else ('prepare','render-sheet','upscale-sheet','assemble')
    keys_by_stage={stage:f'npc_spritesheet_{direction}_{variant}_{stage}' for stage in stage_keys}
    ids={stage:'workflow.task.'+sha(canonical([oid,key])) for stage,key in keys_by_stage.items()}
    for index,(stage,key) in enumerate(keys_by_stage.items()):
     row=by_id.get(ids[stage])
     half=stage in ('front','back')
     if archived:
      primary=ids['prepare'] if half else ids['front'] if stage=='assemble' else None
      second=ids['back'] if stage=='assemble' else None
     else:
      primary=ids[stage_keys[index-1]] if index else None
      second=None
     worker=('image' if half or stage=='render-sheet' else 'upscale' if stage=='upscale-sheet' else 'postprocess')
     task_input={**production,'direction':direction,'variant':variant,**({'motionHalf':stage} if half else {})}
     need(row is not None and row['task_key']==key and row['task_type']==FAMILY+'.'+('render-half' if half else stage)
          and row['worker_type']==worker and row['depends_on_task_id']==primary and row['depends_on_task_id_2']==second
          and all(row[col] is None for col in row.keys() if col.startswith('depends_on_task_id_') and col!='depends_on_task_id_2')
          and row['task_input']==canonical(task_input).decode())
     if row['status']=='completed':
      need(row['result_ref']==resultref(item_id,p['npcId'],direction,variant) if stage=='assemble' else
           match(row['result_ref'],r'sprite\.transient\.[a-f0-9]{64}'))
     mapped[ids[stage]]=(row,task_input)
    continue
   prior=None
   for stage in (('render','postprocess') if legacy else (('render','upscale') if published_legacy else (('render','pixel','split') if variant=='pixel' else ('render','split')))):
    finish=stage in ('postprocess','split','upscale')
    key=f'npc_spritesheet_{direction}_{variant}'+('' if stage=='render' else '_'+stage)
    task_id='workflow.task.'+sha(canonical([oid,key]))
    row=by_id.get(task_id)
    task_input={**production,'direction':direction,'variant':variant}
    need(row is not None and row['task_key']==key and row['task_type']==(FAMILY+'.'+stage)
         and row['worker_type']==('image' if stage=='render' else 'upscale' if stage=='upscale' else 'postprocess') and row['depends_on_task_id']==prior
         and row['task_input']==canonical(task_input).decode()
         and all(row[c] is None for c in row.keys() if c.startswith('depends_on_task_id_')))
    if row['status']=='completed':
     need(row['result_ref']==resultref(item_id,p['npcId'],direction,variant) if finish else
          match(row['result_ref'],r'sprite\.transient\.[a-f0-9]{64}'))
    mapped[task_id]=(row,task_input)
    prior=task_id
 return run,mapped,p

def available_renderer():
 root=Path(os.environ.get('WORKFLOW_NPC_SPRITESHEET_READY_ROOT',SLOTS))
 return any(renderer_ready(root/str(slot)/MARKER,schema=READY,provider=PROVIDER) for slot in (1,2,3,4))

class WorkflowNpcSprite:
 def __init__(self,planner,writer_factory=None,readiness=None):
  self.planner=planner
  self.writer_factory=writer_factory or (lambda:writer('npc'))
  self.readiness=readiness or available_renderer
 def ready(self):
  if not self.readiness():return False
  with self.planner.snapshot():pass
  with self.writer_factory() as tx:return tx.capabilities().get('workflowNpcSpriteSheetV1') is True
 def call(self,op,p):
  with self.writer_factory() as tx:value=tx.call('POST',WRITER+'/'+op,p,missing=True)
  if value is None:raise FileNotFoundError('NPC SpriteSheet source or result')
  return value
 def checked_source(self,p,frame_index=None):
  v2v='v2vItemId' in p
  request={k:p[k] for k in ('npcId','portraitName','direction','variants')}
  if v2v:request.update({k:p[k] for k in ('v2vItemId','v2vFrameCount') if k in p})
  if frame_index is not None:
   need(v2v and type(frame_index)is int and 0<=frame_index<=999)
   request['frameIndex']=frame_index
  a=self.call('source',request)
  if frame_index is not None:
   frame=a['frame']
   need(frame['index']==frame_index and match(frame['sha256'],HASH))
   digest=frame['sha256']
  else:
   ref=a['reference']
   need(keys(ref,('referencePath','sha256','direction','stage')) and match(ref['sha256'],HASH) and
        ref['referencePath'].startswith('npcs/'+p['npcId']+'/assets/portraits/') and
        (ref['direction']=='center' and ref['stage']=='original' if v2v else
         ref['direction'] in (p['direction'],{'e':'se','w':'sw'}.get(p['direction'])) and
         ref['stage'] in ('original','quarter','pixel','sprite-quarter','sprite-pixel')))
   digest=ref['sha256']
  need(type(a['base64'])is str and len(a['base64'])<=4*((MAX_PNG+2)//3))
  raw=base64.b64decode(a['base64'],validate=True)
  need(sha(raw)==digest and raw.startswith(b'\x89PNG\r\n\x1a\n'))
  if frame_index is not None:return None,raw,None
  frames=a.get('v2vFrames')
  if v2v:
   need(type(frames)is list and len(frames)==p.get('v2vFrameCount',16) and all(keys(frame,('index','sha256','width','height'))
        and type(frame['index'])is int and match(frame['sha256'],HASH)
        and all(type(frame[k])is int and 0<frame[k]<=4096 for k in ('width','height')) for frame in frames))
   indexes=[frame['index'] for frame in frames]
   need(indexes[0]==0 and indexes[-1]<=999 and indexes==sorted(set(indexes)))
  return ref,raw,frames
 def operate(self,op,packet):
  if op=='result':
   need(keys(packet,('officialRequestId',)))
   oid=packet['officialRequestId']
   with self.planner.snapshot() as db:
    _,mapped,p=checked_graph(db,oid,allow_published_legacy=True)
    need(all(row['status']=='completed' for row,_ in mapped.values()))
   variants=['quarter'] if 'v2vItemId' in p else p['variants']
   if 'replaceItemId' in p:
    target={'itemId':p['replaceItemId'],'direction':p['selectedDirection'],'variant':variants[0],'basis':p['expectedFrameSha256']}
    receipt=self.call('result',{'officialRequestId':oid,'npcId':p['npcId'],'replacement':target})
    need(receipt.get('status')=='committed' and receipt.get('target')==target)
    return {'ok':True,'resultRef':resultref(target['itemId'],p['npcId'])}
   summary=self.call('result',{'officialRequestId':oid,'npcId':p['npcId'],'variants':variants,
     **({'direction':p['selectedDirection']} if 'selectedDirection' in p else {})})['directions']
   directions=[(d,v) for d in ((p['selectedDirection'],) if 'selectedDirection' in p else DIRECTIONS) for v in variants]
   need(type(summary)is list and len(summary)==len(directions))
   for (direction,variant),m in zip(directions,summary):
    need(m['officialRequestId']==oid and m['direction']==direction and m['variants']==[variant]
         and all(m[k]==p[k] for k in p if k not in ('schemaVersion','variants','selectedDirection')))
   return {'ok':True,'resultRef':resultref(oid,p['npcId'])}
  need(op in ('read','asset','publish') and keys(packet,('claim','referenceSha256','artifacts') if op=='publish' else ('claim',)) or
       (op=='asset' and keys(packet,('claim','frameIndex')) and type(packet['frameIndex'])is int))
  c=packet['claim'];need(keys(c,CLAIM) and c['projectId']=='binari' and match(c['officialRequestId'],OFFICIAL)
      and match(c['taskId'],r'workflow\.task\.[a-f0-9]{64}') and match(c['payloadSha256'],HASH)
      and type(c['claimStamp'])is int and 0<c['claimStamp']<=SAFE_INT)
  oid=c['officialRequestId']
  with self.planner.snapshot() as db:
   run,mapped,official=checked_graph(db,oid)
   need(c['taskId'] in mapped)
   row,p=mapped[c['taskId']]
   parents=[row[k] for k in row.keys() if k.startswith('depends_on_task_id') and row[k] is not None]
   need(run['reason'] is None and run['payload_sha256']==c['payloadSha256'] and
      row['status']=='running' and row['result_ref'] is None and row['updated_at']==c['claimStamp']
      and 0<=run['registered_at']<=c['claimStamp'] and all(mapped[parent][0]['status']=='completed' for parent in parents))
  variant=p.pop('variant')
  p['variants']=[variant]
  if op in ('read','asset'):
   need(row['task_type']==FAMILY+('.prepare' if 'v2vItemId' in p else '.render'))
   ref,raw,frames=self.checked_source(p,packet.get('frameIndex'))
   if op=='asset':return raw
   return {**p,'reference':ref,'referenceSha256':ref['sha256'],**({'v2vFrames':frames} if frames is not None else {})}
  stages=('.assemble',) if 'v2vItemId' in p else ('.postprocess','.split')
  need(row['task_type'] in tuple(FAMILY+stage for stage in stages) and match(packet['referenceSha256'],HASH))
  need(all(('frames' in a)==(row['task_type']!=FAMILY+'.postprocess') for a in packet['artifacts']))
  try:
   target=({'itemId':official['replaceItemId'],'direction':p['direction'],'variant':variant,'basis':official['expectedFrameSha256']}
           if 'replaceItemId' in official else None)
   with optionally_save(self.planner,c,True,continuation=True):
    value=self.call('publish',{'npcId':p['npcId'],'officialRequestId':oid,'request':p,
     'referenceSha256':packet['referenceSha256'],'artifacts':packet['artifacts'],**({'replacement':target} if target else {})})
    if target:need(value.get('status')=='committed' and value.get('target')==target)
    else:need(value['officialRequestId']==oid and value['direction']==p['direction'] and value['reference']['sha256']==packet['referenceSha256'])
  except SpriteFilexRefusal as exc:
   LOG.warning('sprite publish rejected: task=%s reason=%s',c['taskId'],exc)
   raise CinematicConflict(str(exc)) from exc
  except Denied:raise
  except (OSError,ValueError,HTTPException) as exc:
   code=str(exc)
   if not re.fullmatch(r'FILEX_CAS_(?:HTTP_[1-5][0-9]{2}|HTTP_ERROR|RESPONSE_LIMIT|REDIRECT_DENIED)',code):code='STORAGE_OR_RECEIPT_UNCONFIRMED'
   LOG.warning('sprite publish unconfirmed: task=%s reason=%s',c['taskId'],code)
   raise ValueError('WORKFLOW_SPRITESHEET_STORAGE_UNCONFIRMED') from exc
  return {'ok':True,'resultRef':resultref(official.get('replaceItemId',oid),p['npcId'],p['direction'],variant)}

def checked_upscale(db,oid):
 need(match(oid,OFFICIAL))
 run=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
 need(run is not None and run['request_type']==UPSCALE_TYPE and run['schema_version']==UPSCALE_SCHEMA and run['project_id']=='binari'
      and run['state']=='planned' and run['reason'] in (None,'RS_COMPLETED'))
 raw=run['payload'].encode()
 p=strict_json(raw)
 need(keys(p,UPSCALE_FIELDS) and p['schemaVersion']==UPSCALE_SCHEMA and p['projectId']=='binari'
      and match(p['npcId'],r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}')
      and type(p['name']) is str and 0<len(p['name'].encode('utf-16-le'))<=180 and p['name'].strip()==p['name']
      and not re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]',p['name'])
      and match(p['sourceItemId'],OFFICIAL) and p['sourceItemId']!=oid and p['direction'] in DIRECTIONS and p['sourceVariant']=='quarter'
      and type(p['sourceFrameSha256']) is list and len(p['sourceFrameSha256'])==16 and all(match(h,HASH) for h in p['sourceFrameSha256'])
      and sha(raw)==run['payload_sha256'] and canonical(p)==raw)
 rows=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(oid,)).fetchall()
 need(len(rows)==1)
 row=rows[0]
 task_id='workflow.task.'+sha(canonical([oid,UPSCALE_KEY]))
 need(row['task_id']==task_id and row['task_key']==UPSCALE_KEY and row['task_type']==UPSCALE_TYPE and row['worker_type']=='upscale'
      and row['depends_on_task_id'] is None and row['task_input']==raw.decode()
      and all(row[c] is None for c in row.keys() if c.startswith('depends_on_task_id_')))
 return run,row,p

class WorkflowNpcSpriteUpscale(WorkflowNpcSprite):
 def ready(self):
  with self.planner.snapshot():pass
  with self.writer_factory() as tx:return tx.capabilities().get('workflowNpcSpriteSheetUpscale') is True

 def operate(self,op,packet):
  fields={'read':('claim',),'asset':('claim','manifestSha256','index'),
          'publish':('claim','manifestSha256','artifact'),'result':('officialRequestId',)}
  need(op in fields and keys(packet,fields[op]))
  if op=='result':
   oid=packet['officialRequestId']
   with self.planner.snapshot() as db:
    _,row,p=checked_upscale(db,oid)
    ref=resultref(oid,p['npcId'],p['direction'],p['sourceVariant'])
    need(row['status']=='completed' and row['result_ref']==ref)
  else:
   c=packet['claim']
   need(keys(c,CLAIM) and c['projectId']=='binari' and match(c['officialRequestId'],OFFICIAL)
        and match(c['taskId'],r'workflow\.task\.[a-f0-9]{64}') and match(c['payloadSha256'],HASH)
        and type(c['claimStamp'])is int and 0<c['claimStamp']<=SAFE_INT)
   oid=c['officialRequestId']
   with self.planner.snapshot() as db:
    run,row,p=checked_upscale(db,oid)
    need(run['reason'] is None and run['registered_at']<=c['claimStamp'] and run['payload_sha256']==c['payloadSha256']
         and row['task_id']==c['taskId'] and row['status']=='running' and row['result_ref'] is None and row['updated_at']==c['claimStamp'])
   if op in ('asset','publish'):need(match(packet['manifestSha256'],HASH))
   if op=='asset':need(type(packet['index']) is int and 0<=packet['index']<16)
   if op=='publish':need(type(packet['artifact']) is dict)
   ref=resultref(oid,p['npcId'],p['direction'],p['sourceVariant'])
  args={k:v for k,v in packet.items() if k not in ('claim','officialRequestId')}
  args.update(npcId=p['npcId'],officialRequestId=oid,request=p)
  method='upscale-'+('source' if op=='read' else op)
  try:
   with sprite_scale_writer(WRITER+'/'+method):
    if op=='publish':
     with save_handoff(self.planner,c,require_reservation=True):
      value=self.call(method,args)
      validate_upscale_receipt(value,oid,p,args['manifestSha256'])
     return {'ok':True,'resultRef':ref}
    value=self.call(method,args)
  except SpriteFilexRefusal as exc:
   raise CinematicConflict(str(exc)) from exc
  if op=='asset':
   need(keys(value,('base64',)) and type(value['base64']) is str and len(value['base64'])<=4*((MAX_PNG+2)//3))
   data=base64.b64decode(value['base64'],validate=True)
   need(0<len(data)<=MAX_PNG and data.startswith(b'\x89PNG\r\n\x1a\n') and sha(data)==p['sourceFrameSha256'][packet['index']])
   return data
  if op=='read':
   need(keys(value,('manifestSha256','frames')) and match(value['manifestSha256'],HASH)
        and type(value['frames']) is list and len(value['frames'])==16)
   for i,f in enumerate(value['frames']):
    need(keys(f,('index','sha256','bytes','width','height')) and type(f['index']) is int and f['index']==i
         and f['sha256']==p['sourceFrameSha256'][i] and type(f['bytes'])is int and 0<f['bytes']<=MAX_PNG
         and (f['width'],f['height'])==(512,512))
   return {**p,**value}
  validate_upscale_receipt(value,oid,p)
  return {'ok':True,'resultRef':ref}

def validate_upscale_receipt(value,oid,p,manifest=None):
 proof=value.get('upscaleSource')
 need(value.get('officialRequestId')==oid and value.get('direction')==p['direction'] and value.get('npcId')==p['npcId']
      and value.get('name')==p['name'] and value.get('upscaleRequestSha256')==sha(canonical(p))
      and keys(proof,('itemId','direction','variant','manifestSha256')) and proof['itemId']==p['sourceItemId']
      and proof['direction']==p['direction'] and proof['variant']==p['sourceVariant'] and match(proof['manifestSha256'],HASH)
      and (manifest is None or proof['manifestSha256']==manifest))

def serve(handler):
 return serve_cinematic(handler,attribute='workflow_npc_spritesheet',path=PATH,capability=CAP,body_limits={PATH:MAX_BODY},implementation=WorkflowNpcSprite)

def serve_upscale(handler):
 return serve_cinematic(handler,attribute='workflow_npc_spritesheet_upscale',path=UPSCALE_PATH,capability=UPSCALE_CAP,body_limits={UPSCALE_PATH:MAX_BODY},implementation=WorkflowNpcSpriteUpscale)
