"""PDS authorization and short save handoff for one scaled direction."""
from contextlib import nullcontext
import hashlib
import re
import sqlite3

from .database import DataError
from .filex_read import canonical,digest
from .workflow_cinematic import Denied,need,keys
from .workflow_cinematic_sequence import exact_claim,strict_json
from .workflow_delete_claim import ClaimDenied
from .workflow_save_reservation import save_handoff

PATH='/v1/npcs/ownership/workflow-animation-scale'
WRITER='/v1/workflow/animation-scale'
SCHEMA='ngs.npc-animation-scale.v1'
TYPES={'npc.animation.upscale':('up','npc.animation.scale-up','animation'),
       'npc.animation.downscale':('down','npc.animation.scale-down','postprocess')}
DIRECTIONS=('n','ne','e','se','s','sw','w','nw')
CAP='workflowNpcAnimationScaleV1'
MAX_PACKET=12*1024*1024
OFFICIAL=r'request\.official\.[a-f0-9]{64}'
HASH=r'[a-f0-9]{64}'
NPC=r'(?:npc|character|entity|enemy)\.[a-z0-9._-]{2,80}'
ITEM=r'animation\.[a-f0-9]{64}'
ROUTES={PATH+'/'+x for x in ('capability','read','frame','stage','publish')}

def match(rule,value):return type(value) is str and re.fullmatch(rule,value) is not None

def scale_graph(db,oid,task_id):
    row=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
    need(row is not None and row['project_id']=='binari' and row['state']=='planned' and row['reason'] is None
         and row['request_type'] in TYPES and row['schema_version']==SCHEMA)
    raw=row['payload'].encode();p=strict_json(raw)
    need(canonical(p)==raw and hashlib.sha256(raw).hexdigest()==row['payload_sha256'] and
         keys(p,('schemaVersion','projectId','npcId','animationId','expected','pixelPostprocess')) and
         p['schemaVersion']==SCHEMA and p['projectId']=='binari' and match(NPC,p['npcId']) and match(ITEM,p['animationId']) and
         keys(p['expected'],('officialRequestId','sha256')) and match(OFFICIAL,p['expected']['officialRequestId']) and
         match(HASH,p['expected']['sha256']) and type(p['pixelPostprocess']) is bool)
    mode,task_type,lane=TYPES[row['request_type']]
    need(mode=='down' or p['pixelPostprocess'] is False)
    task=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? AND task_id=?',(oid,task_id)).fetchone()
    need(task is not None and task['task_type']==task_type and task['worker_type']==lane and task['depends_on_task_id'] is None)
    direction=next((d for d in DIRECTIONS if task['task_key']=='npc_animation_scale_'+d),None)
    need(direction is not None and task_id=='workflow.task.'+digest([oid,task['task_key']]))
    inp={k:p[k] for k in ('npcId','animationId','expected','pixelPostprocess')}|{'direction':direction}
    need(canonical(inp)==task['task_input'].encode())
    return row,task,{'input':inp,'mode':mode,'registeredAt':row['registered_at']}

class NPCAnimationScale:
    def __init__(self,planner,writer_factory):
        self.planner,self.writer_factory=planner,writer_factory

    def capability(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:need(tx.capabilities().get(CAP) is True)
        return {'enabled':True,'schemaVersion':SCHEMA}

    def call(self,phase,packet):
        fields={'read':('claim',),'frame':('claim','index'),'stage':('claim','index','sha256','base64'),
                'publish':('claim','manifest')}
        need(keys(packet,fields[phase]))
        claim=packet['claim'];need(type(claim) is dict and 'taskId' in claim)
        def graph(db,oid):return scale_graph(db,oid,claim['taskId'])
        with exact_claim(self.planner,claim,graph) as (_,bound):
            binding={**bound,**{k:claim[k] for k in ('officialRequestId','taskId','claimStamp')}}
        args={k:v for k,v in packet.items() if k!='claim'}
        with (save_handoff(self.planner,claim,require_reservation=True) if phase=='publish' else nullcontext()) as save:
            with self.writer_factory() as tx:
                result=tx.call('POST',WRITER+'/'+phase,{'binding':binding,**args})
            need(type(result) is dict)
            if phase=='publish':
                need(keys(result,('ok','resultRef')) and result['ok'] is True and
                     match(r'npc\.animation-scale\.[a-f0-9]{64}',result['resultRef']))
                save.complete(result['resultRef'])
        if phase=='read':
            need(keys(result,('manifest',)) and type(result['manifest']) is dict)
            return {'input':bound['input'],'manifest':result['manifest']}
        if phase=='frame':
            need(keys(result,('index','sha256','base64')) and result['index']==packet['index'] and match(HASH,result['sha256']) and
                 type(result['base64']) is str and len(result['base64'])<=MAX_PACKET)
        if phase=='stage':need(result=={'ok':True,'index':packet['index'],'sha256':packet['sha256']})
        return result

def serve(handler):
    svc=getattr(handler.server,'workflow_npc_animation_scale',None)
    if not isinstance(svc,NPCAnimationScale):return handler.respond(404,{'error':'NPC_ANIMATION_SCALE_DISABLED'})
    path=handler.path;cap=path==PATH+'/capability'
    if (path not in ROUTES or handler.command!=('GET' if cap else 'POST') or
        handler.server.server_address[0]!='127.0.0.1' or handler.client_address[0]!='127.0.0.1' or
        handler.headers.get_all('Host')!=['127.0.0.1:'+str(handler.server.server_port)] or
        handler.headers.get('Origin') is not None or handler.headers.get('Transfer-Encoding') is not None or
        not cap and handler.headers.get('Content-Type')!='application/json'):
        return handler.respond(403,{'error':'NPC_ANIMATION_SCALE_INTERNAL_ONLY'})
    try:
        if cap:return handler.respond(200,svc.capability())
        phase=path.rsplit('/',1)[-1]
        handler.connection.settimeout(30)
        return handler.respond(200,svc.call(phase,handler.read_json(MAX_PACKET if phase=='stage' else 256*1024)))
    except ClaimDenied:return handler.respond(403,{'error':'NPC_ANIMATION_SCALE_CLAIM_DENIED'})
    except (Denied,DataError,ValueError,KeyError,TypeError):return handler.respond(409,{'error':'NPC_ANIMATION_SCALE_NOT_CONFIRMED'})
    except (OSError,sqlite3.Error):return handler.respond(503,{'error':'NPC_ANIMATION_SCALE_OUTCOME_UNCONFIRMED'})
