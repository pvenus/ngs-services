"""Official claim-bound SpriteSheet PNG redraw, separate from frame batch editing."""
import base64
import hashlib
import re
from .filex_read import canonical,digest
from .filex_writer_binding import writer
from .workflow_cinematic import WorkflowCinematic,CinematicConflict,need,keys,match,serve as serve_workflow
from .workflow_cinematic_sequence import exact_claim,strict_json,OFFICIAL
from .workflow_file_update import valid_pin
from .workflow_save_reservation import save_handoff

PATH='/v1/npcs/ownership/workflow-spritesheet-frame-redraw'
CAP='workflow.npc-spritesheet-frame-redraw.v1'
ROUTES=(PATH,*(PATH+'/'+x for x in ('read','asset','publish','result')))
TYPE='npc.animation.spritesheet.frame.redraw'
TASK=TYPE+'.render'
SCHEMA='ngs.npc-spritesheet-frame-redraw.v1'
KEY='npc_spritesheet_frame_redraw_render'
HASH=r'[a-f0-9]{64}'
TARGET=re.compile(r'((?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120})/spritesheets/(request\.official\.[a-f0-9]{64})/(n|ne|e|se|s|sw|w|nw)/(?:(quarter|source)/frames/raw|(pixel)/frames/pixel)-([0-9]|1[0-5])\.png')

def validate(p):
    need(keys(p,('schemaVersion','projectId','target','expected','content')) and p['schemaVersion']==SCHEMA and p['projectId']=='binari')
    t,e,c=p['target'],p['expected'],p['content']
    need(keys(t,('root','path','kind')) and t['root']=='canonical-files/binari/npcs' and t['kind']=='spritesheet' and type(t['path'])is str and valid_pin(e))
    m=TARGET.fullmatch(t['path'])
    need(m is not None and keys(c,('sha256','previousSha256','motionPrompt')) and match(c['sha256'],HASH) and
         (c['previousSha256'] is None if m[6]=='0' else match(c['previousSha256'],HASH)))
    prompt=c['motionPrompt']
    need(type(prompt)is str and 0<len(prompt)<=1000 and prompt==prompt.strip() and
         not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]',prompt) and len(prompt.encode())<=2000)
    return m

def planned(db,oid):
    need(match(oid,OFFICIAL))
    row=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
    need(row is not None and row['project_id']=='binari' and row['request_type']==TYPE and row['schema_version']==SCHEMA and
         row['state']=='planned' and row['reason'] in (None,'RS_COMPLETED'))
    raw=row['payload'].encode()
    need(len(raw)<=8192 and hashlib.sha256(raw).hexdigest()==row['payload_sha256'])
    p=strict_json(raw)
    target=validate(p)
    need(target[2]!=oid and canonical(p)==raw)
    tasks=db.execute('SELECT * FROM workflow_tasks WHERE official_request_id=? LIMIT 2',(oid,)).fetchall()
    need(len(tasks)==1)
    task=tasks[0]
    need(task['task_id']=='workflow.task.'+digest([oid,KEY]) and task['task_key']==KEY and task['task_type']==TASK and
         task['worker_type']=='image' and task['task_input'].encode()==raw and
         all(task[k] is None for k in task.keys() if k.startswith('depends_on_task_id')))
    return row,task,p

def result_ref(p):return 'binari/npcs/'+p['target']['path']

class WorkflowNpcSpriteRedraw(WorkflowCinematic):
    def __init__(self,planner,*,writer_factory=None):
        super().__init__(planner,writer_factory=writer_factory or (lambda:writer('npc')))
    def ready(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:return tx.capabilities().get('workflowNpcSpriteSheetFrameRedrawV1') is True
    def transact(self,op,oid,p,extra=None):
        m=validate(p)
        packet={'npcId':m[1],'officialRequestId':m[2],'direction':m[3],'variant':m[4] or m[5],'frame':int(m[6]),
                'redrawRequestId':oid,'expected':p['expected'],'content':p['content']}
        with self.writer_factory() as tx:
            try:out=tx.call('POST','/v1/workflow/npc-spritesheet/redraw-'+op,{**packet,**(extra or {})},missing=True)
            except ValueError as error:
                if str(error)=='KNOWLEDGE_SOURCE_CHANGED':raise CinematicConflict('NPC_SPRITESHEET_FRAME_REDRAW_SOURCE_CHANGED') from None
                raise
        if out is None:raise FileNotFoundError('SpriteSheet redraw')
        if op=='read':
            need(keys(out,('width','height')) and all(type(out[x])is int and 0<out[x]<=4096 for x in out))
            return {**p,**out}
        if op=='asset':
            field='sha256' if extra['source']=='current' else 'previousSha256'
            need(keys(out,('base64',)) and p['content'][field] is not None)
            raw=base64.b64decode(out['base64'],validate=True)
            need(hashlib.sha256(raw).hexdigest()==p['content'][field])
            return raw
        if op=='inspect' and out=={'status':'prepared'}:return out
        need(keys(out,('inputSha256','sha256','status')) and out['status']=='committed' and
             out['inputSha256']==digest(packet) and match(out['sha256'],HASH))
        return {'ok':True,'resultRef':result_ref(p)}
    def operate(self,op,packet):
        if op=='result' and keys(packet,('officialRequestId',)):
            oid=packet['officialRequestId']
            with self.planner.snapshot() as db:
                _,task,p=planned(db,oid)
                need(task['status']=='completed' and task['result_ref']==result_ref(p))
            return self.transact('proof',oid,p)
        if op in ('read','result'):need(keys(packet,('claim',)))
        elif op=='asset':need(keys(packet,('claim','source')) and packet['source'] in ('current','previous'))
        else:need(op=='publish' and keys(packet,('claim','artifact')) and keys(packet['artifact'],('base64','bytes','sha256')))
        claim=packet['claim']
        with exact_claim(self.planner,claim,planned) as (oid,p):
            if op=='result':
                proof=self.transact('inspect',oid,p)
                if proof.get('status')!='prepared':return proof
                with save_handoff(self.planner,claim,continuation=True):
                    return self.transact('recover',oid,p)
            if op=='publish':
                with save_handoff(self.planner,claim,continuation=True):
                    return self.transact('publish',oid,p,{'artifact':packet['artifact']})
            return self.transact(op,oid,p,{'source':packet['source']} if op=='asset' else None)

def serve(handler):
    return serve_workflow(handler,attribute='workflow_npc_spritesheet_redraw',path=PATH,capability=CAP,
                          body_limits={PATH:8*1024*1024,PATH+'/publish':8*1024*1024})
