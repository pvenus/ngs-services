"""Claim-bound additional NPC reference portrait; PDS owns terminal save."""
import hashlib
import re
import time
from .filex_cas_transport import PortraitPrewriteBusy
from .filex_read import canonical,digest
from .workflow_cinematic import MAX_BODY,WorkflowCinematic,keys,match,need,serve as serve_internal
from .workflow_cinematic_sequence import exact_claim,strict_json
from .workflow_save_reservation import save_handoff

BASE='/v1/npcs/ownership/workflow-portrait-add'
RPC='/v1/workflow/npc-portrait-add'
ROUTES=(BASE,BASE+'/read')
TYPE='npc.portrait.add'
SCHEMA='ngs.npc-portrait-add.v1'
PROD_SCHEMA='ngs.npc-portrait-add.v2'
DIRECT_SCHEMA='ngs.npc-portrait-add.v3'
AUTO_SCHEMA='ngs.npc-portrait-add.v4'
TASK='npc_portrait_add'
PLAN='planning_add'
def category(oid):return 'category.add.'+digest([oid,'named-portrait-plan'])[:32]
FIELDS=('npcId','key','name','requirements')
CAP='workflowNamedPortraitV1'
def valid_text(v,n,single=False):
    return type(v)is str and 1<=len(v)<=n and v==v.strip() and not re.search(
        r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]' if not single else
        r'[\x00-\x1f\x7f-\x9f\ud800-\udfff\u2028\u2029]',v)

def portrait_filex_call(factory,path,packet):
    # FILEX_WRITE_BUSY is emitted only when lock acquisition expires before
    # the protected operation begins. Keep the exact same reservation/bytes.
    # A generic storage, connection or uncertain outcome must not be replayed.
    for attempt in range(6):
        try:
            with factory() as tx:return tx.call('POST',path,packet)
        except PortraitPrewriteBusy:
            if attempt==5:raise
            time.sleep(0.15*(attempt+1))

class WorkflowNamedPortrait(WorkflowCinematic):
    def __init__(self,planner,source):
        super().__init__(planner,writer_factory=source.store.factory)

    def ready(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:return tx.capabilities().get(CAP)is True

    def graph(self,db,oid):
        r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
        need(r is not None and r['request_type']==TYPE and r['schema_version'] in (SCHEMA,PROD_SCHEMA,DIRECT_SCHEMA,AUTO_SCHEMA) and r['project_id']=='binari'
             and r['state']=='planned' and r['reason'] is None)
        raw=r['payload'].encode();p=strict_json(raw)
        auto=r['schema_version']==AUTO_SCHEMA
        fields=tuple(k for k in FIELDS if not auto or k!='key')
        need(keys(p,('schemaVersion','projectId',*fields)) and p['schemaVersion']==r['schema_version'] and p['projectId']=='binari'
             and hashlib.sha256(raw).hexdigest()==r['payload_sha256'] and canonical(p)==raw
             and match(p['npcId'],r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}')
             and (auto or (match(p['key'],r'[a-z0-9][a-z0-9_-]{0,47}') and not match(p['key'],r'con|prn|aux|nul|com[1-9]|lpt[1-9]')))
             and valid_text(p['name'],100,True) and valid_text(p['requirements'],3500))
        inp={k:p[k] for k in fields}
        tasks=db.execute("SELECT * FROM workflow_tasks WHERE official_request_id=? AND task_key IN ('planning_add','npc_portrait_add') LIMIT 2",(oid,)).fetchall()
        direct=r['schema_version'] in (DIRECT_SCHEMA,AUTO_SCHEMA)
        need(len(tasks)==(1 if direct else 2))
        if direct:
            need(db.execute('SELECT count(*) FROM workflow_tasks WHERE official_request_id=?',(oid,)).fetchone()[0]==1)
        t=next((q for q in tasks if q['task_key']==TASK),None)
        docid=None if direct else 'workflow.task.'+digest([oid,PLAN])
        if not direct:
            doc=next((q for q in tasks if q['task_key']==PLAN),None)
            need(doc is not None and doc['task_id']==docid and doc['task_type']=='npc.planning.add'
                 and doc['worker_type']=='document' and doc['depends_on_task_id'] is None and doc['status']=='completed'
                 and strict_json(doc['task_input'].encode())=={'npcId':p['npcId'],'categoryId':category(oid)})
        need(t is not None and t['task_id']=='workflow.task.'+digest([oid,TASK]) and t['task_type']==TYPE
             and t['worker_type']=='image' and t['depends_on_task_id']==docid and strict_json(t['task_input'].encode())==inp)
        return r,t,inp

    def _bound_graph(self,db,oid):
        r,t,inp=self.graph(db,oid)
        return r,t,(inp,r['schema_version'])

    def operate(self,op,p):
        need(op in ('read','publish') and type(p) is dict and 'claim' in p)
        with exact_claim(self.planner,p['claim'],self._bound_graph) as (oid,verified):
            inp,schema=verified
            auto=schema==AUTO_SCHEMA
            fields=('claim','artifact') if op=='publish' else ('claim',)
            need(keys(p,(*fields,'folderKey') if auto else fields))
            if auto:
                # Validate the worker's opaque key against this exact claimed task.
                need(p['folderKey']=='np-'+digest([oid,TASK])[:40])
                inp={**inp,'key':p['folderKey']}
            direct=schema in (DIRECT_SCHEMA,AUTO_SCHEMA)
            binding={**{k:inp[k] for k in ('npcId','key','name')},'officialRequestId':oid,
                     **({'requirements':inp['requirements']} if direct else {'categoryId':category(oid)})}
            if op=='read':
                return {**inp,**portrait_filex_call(self.writer_factory,RPC+'/read',{'binding':binding})}
            need(keys(p['artifact'],('basis','base64','sha256')))
            result={'ok':True,'resultRef':f"binari/npcs/{inp['npcId']}/assets/portraits/{inp['key']}/image.png"}
            with save_handoff(self.planner,p['claim'],require_reservation=True) as reservation:
                need(portrait_filex_call(self.writer_factory,RPC,{'binding':binding,'artifact':p['artifact']})==result)
                reservation.complete(result['resultRef'])
            return result

def serve(handler):
    return serve_internal(handler,attribute='workflow_named_portrait',path=BASE,
                          capability='workflow.npc-portrait-add.v1',body_limits={BASE:MAX_BODY})

EIGHT_TYPE='npc.portrait.eight-way'
EIGHT_SCHEMA='ngs.npc-portrait-eight-way.v1'
EXPANSION_SCHEMA='ngs.npc-portrait-eight-way.v2'
SIX_EXPANSION_SCHEMA='ngs.npc-portrait-six-way.v1'
EIGHT_BASE='/v1/npcs/ownership/workflow-portrait-eight-way'
EIGHT_RPC='/v1/workflow/npc-portrait-eight-way'
EIGHT_ROUTES=(EIGHT_BASE,EIGHT_BASE+'/read')
EIGHT_IDS=r'(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})'
EIGHT_DIRECTIONS=('n','ne','e','se','s','sw','w','nw')
class WorkflowPortraitEightWay(WorkflowNamedPortrait):
    def ready(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:return tx.capabilities().get('workflowPortraitEightWayV1')is True

    def graph(self,db,oid,taskid):
        r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
        need(r is not None and r['request_type']==EIGHT_TYPE and r['schema_version']==EIGHT_SCHEMA and
             r['project_id']=='binari' and r['state']=='planned' and r['reason'] is None)
        raw=r['payload'].encode();p=strict_json(raw)
        need(keys(p,('schemaVersion','projectId','npcId','portraits')) and p['schemaVersion']==EIGHT_SCHEMA and
             p['projectId']=='binari' and hashlib.sha256(raw).hexdigest()==r['payload_sha256'] and canonical(p)==raw and
             match(p['npcId'],r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}') and
             type(p['portraits'])is list and 1<=len(p['portraits'])<=32 and
             all(keys(s,('id','sha256')) and match(s['id'],EIGHT_IDS) and match(s['sha256'],r'[a-f0-9]{64}') for s in p['portraits']))
        need(len({s['id'] for s in p['portraits']})==len(p['portraits']))
        t=db.execute('SELECT * FROM workflow_tasks WHERE task_id=? AND official_request_id=?',(taskid,oid)).fetchone()
        need(t is not None and t['task_type']==EIGHT_TYPE and t['worker_type']=='image' and t['depends_on_task_id'] is None)
        pos=re.fullmatch(r'portrait8_([0-9]{1,2})_(n|ne|e|se|s|sw|w|nw)',t['task_key'])
        need(pos is not None)
        i=int(pos[1]);direction=pos[2]
        need(i<len(p['portraits']) and t['task_key']==f'portrait8_{i}_{direction}' and
             t['task_id']=='workflow.task.'+digest([oid,t['task_key']]))
        inp={'npcId':p['npcId'],'source':p['portraits'][i],'direction':direction}
        need(strict_json(t['task_input'].encode())==inp)
        return r,t,{**inp,'registeredAt':r['registered_at']}

    def operate(self,op,p):
        need(op in ('read','publish') and keys(p,('claim','artifact') if op=='publish' else ('claim',))
             and type(p['claim'])is dict and type(p['claim'].get('taskId'))is str)
        with exact_claim(self.planner,p['claim'],lambda db,oid:self.graph(db,oid,p['claim']['taskId'])) as (oid,scoped):
            registered=scoped['registeredAt'];inp={k:v for k,v in scoped.items() if k!='registeredAt'}
            b={'npcId':inp['npcId'],'sourceId':inp['source']['id'],'sourceSha256':inp['source']['sha256'],
               'direction':inp['direction'],'registeredAt':registered,'officialRequestId':oid}
            if op=='read':
                with self.writer_factory() as tx:return {**inp,**tx.call('POST',EIGHT_RPC+'/read',{'binding':b})}
            need(keys(p['artifact'],('basis','base64','sha256')))
            result={'ok':True,'resultRef':f"binari/npcs/{b['npcId']}/assets/portraits/eight-way/{b['sourceId']}/{b['direction']}.png"}
            with save_handoff(self.planner,p['claim'],require_reservation=True) as reservation:
                with self.writer_factory() as tx:need(tx.call('POST',EIGHT_RPC,{'binding':b,'artifact':p['artifact']})==result)
                reservation.complete(result['resultRef'])
            return result

def serve_eight(handler):
    return serve_internal(handler,attribute='workflow_portrait_eight_way',path=EIGHT_BASE,
                          capability='workflow.npc-portrait-eight-way.v1',body_limits={EIGHT_BASE:MAX_BODY})

PROD_TYPE='npc.portrait.production-stage'
PROD_BASE='/v1/npcs/ownership/workflow-portrait-production'
PROD_RPC='/v1/workflow/npc-portrait-production'
PROD_ROUTES=(PROD_BASE,PROD_BASE+'/read')
PROD_STAGES=('original','quarter','pixel-source','pixel')
PROD_DIRECTIONS=('center',*EIGHT_DIRECTIONS)
SPRITE_STAGES=('sprite-quarter','sprite-pixel')
def prod_key(stage,direction):
    return 'portrait_prod_'+stage.replace('-','_')+'_'+direction

class WorkflowPortraitProduction(WorkflowNamedPortrait):
    def ready(self):
        with self.planner.snapshot():pass
        with self.writer_factory() as tx:return tx.capabilities().get('workflowPortraitProductionV1') is True

    def expansion_graph(self,db,r,oid,taskid):
        raw=r['payload'].encode();p=strict_json(raw)
        need(r['project_id']=='binari' and r['state']=='planned' and r['reason'] is None and keys(p,('schemaVersion','projectId','npcId','portraits')) and
             p['schemaVersion']==r['schema_version'] and r['schema_version'] in (EXPANSION_SCHEMA,SIX_EXPANSION_SCHEMA) and p['projectId']=='binari' and canonical(p)==raw and hashlib.sha256(raw).hexdigest()==r['payload_sha256'] and
             match(p['npcId'],r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}') and
             type(p['portraits'])is list and 1<=len(p['portraits'])<=32 and
             all(keys(s,('id','sha256')) and match(s['id'],EIGHT_IDS) and match(s['sha256'],r'[a-f0-9]{64}') for s in p['portraits']))
        need(len({s['id'] for s in p['portraits']})==len(p['portraits']))
        t=db.execute('SELECT * FROM workflow_tasks WHERE task_id=? AND official_request_id=?',(taskid,oid)).fetchone()
        need(t is not None)
        pos=re.fullmatch(r'portrait8p_([0-9]{1,2})_(original|quarter|pixel_source|pixel|sprite_quarter|sprite_pixel)_(center|n|ne|e|se|s|sw|w|nw)',t['task_key'])
        need(pos is not None)
        i,stage,d=int(pos[1]),pos[2].replace('_','-'),pos[3];j=(PROD_STAGES+SPRITE_STAGES).index(stage)
        need(stage not in SPRITE_STAGES or (p['schemaVersion']==SIX_EXPANSION_SCHEMA and d!='center'))
        need(p['schemaVersion']!=SIX_EXPANSION_SCHEMA or d not in ('e','w'))
        def key(s):return f'portrait8p_{i}_{s.replace("-", "_")}_{d}'
        need(i<len(p['portraits']) and (stage,d)!=('original','center') and t['task_key']==key(stage) and
             t['task_id']=='workflow.task.'+digest([oid,key(stage)]) and t['task_type']==PROD_TYPE and
             t['worker_type']==('postprocess' if stage in ('quarter','pixel',*SPRITE_STAGES) else 'image') and
             all(t['depends_on_task_id_'+str(i)] is None for i in range(2,6)))
        pin=p['portraits'][i]
        inp={'npcId':p['npcId'],'sourceId':pin['id'],'sourceSha256':pin['sha256'],'stage':stage,'direction':d}
        need(strict_json(t['task_input'].encode())==inp)
        if j==0 or (j==1 and d=='center'):
            need(t['depends_on_task_id'] is None)
        else:
            predecessor='original' if stage in SPRITE_STAGES else PROD_STAGES[j-1];parent='workflow.task.'+digest([oid,key(predecessor)])
            need(t['depends_on_task_id']==parent)
            row=db.execute('SELECT task_key,status,result_ref FROM workflow_tasks WHERE task_id=? AND official_request_id=?',(parent,oid)).fetchone()
            ref=f"binari/npcs/{p['npcId']}/assets/portraits/expansions/{pin['id']}/{d}/{predecessor}.png"
            need(row is not None and row['task_key']==key(predecessor) and row['status']=='completed' and row['result_ref']==ref)
        # Don't invalidate an expansion already pinned by unfinished animation work.
        from .workflow_file_delete import active_portrait_expansion_animation
        need(not active_portrait_expansion_animation(db,p['npcId'],pin['id'],other_than=oid))
        return r,t,{**inp,'registeredAt':r['registered_at']}

    def repair_graph(self,db,r,oid,taskid):
        from .registry_contract import valid_portrait_direction_repair
        raw=r['payload'].encode();p=strict_json(raw)
        need(r['state']=='planned' and r['reason'] is None and r['project_id']=='binari' and
             valid_portrait_direction_repair(p) and canonical(p)==raw and hashlib.sha256(raw).hexdigest()==r['payload_sha256'])
        t=db.execute('SELECT * FROM workflow_tasks WHERE task_id=? AND official_request_id=?',(taskid,oid)).fetchone()
        need(t is not None)
        d=p['target']['direction'];pin=p['portrait']
        def key(stage):return 'portrait8p_0_'+stage.replace('-','_')+'_'+d
        stages=[x for x in PROD_STAGES if key(x)==t['task_key']]
        need(len(stages)==1)
        stage=stages[0];idx=PROD_STAGES.index(stage)
        inp={'npcId':p['npcId'],'sourceId':pin['sourceId'],'sourceSha256':pin['sourceSha256'],'stage':stage,'direction':d,
             'repair':{'portraitRequestId':pin['officialRequestId'],'targetSha256':p['target']['sha256'],
                       'reference':p['reference'],'requirements':p['requirements']}}
        task=lambda k:'workflow.task.'+digest([oid,k])
        need(t['task_id']==task(key(stage)) and t['task_type']==PROD_TYPE and
             t['worker_type']==('postprocess' if stage in ('quarter','pixel') else 'image') and strict_json(t['task_input'].encode())==inp)
        pred=PROD_STAGES[idx-1] if idx else None
        parent=task(key(pred)) if pred else None
        need(t['depends_on_task_id']==parent and all(t['depends_on_task_id_'+str(i)] is None for i in range(2,6)))
        if pred:
            row=db.execute('SELECT status,result_ref FROM workflow_tasks WHERE task_id=? AND official_request_id=?',(parent,oid)).fetchone()
            ref=f"binari/npcs/{p['npcId']}/assets/portraits/expansions/{pin['sourceId']}/{d}/{pred}.png"
            need(row is not None and row['status']=='completed' and row['result_ref']==ref)
        from .workflow_file_delete import active_portrait_expansion_animation
        need(not active_portrait_expansion_animation(db,p['npcId'],pin['sourceId'],other_than=oid))
        return r,t,{**inp,'registeredAt':r['registered_at']}

    def graph(self,db,oid,taskid):
        r=db.execute('SELECT * FROM workflow_runs WHERE official_request_id=?',(oid,)).fetchone()
        if r is not None and r['request_type']=='npc.portrait.regenerate-direction' and r['schema_version']=='ngs.npc-portrait-regenerate-direction.v1':
            return self.repair_graph(db,r,oid,taskid)
        if r is not None and r['request_type']==EIGHT_TYPE and r['schema_version'] in (EXPANSION_SCHEMA,SIX_EXPANSION_SCHEMA):
            return self.expansion_graph(db,r,oid,taskid)
        r,center,p=super().graph(db,oid)
        need(r['schema_version']==PROD_SCHEMA and center['status']=='completed' and
             center['result_ref']==f"binari/npcs/{p['npcId']}/assets/portraits/{p['key']}/image.png")
        rows=db.execute('SELECT * FROM workflow_tasks WHERE task_id=? AND official_request_id=?',(taskid,oid)).fetchone()
        need(rows is not None)
        i=strict_json(rows['task_input'].encode())
        need(keys(i,('npcId','key','stage','direction')) and i['npcId']==p['npcId'] and i['key']==p['key'] and
             i['stage'] in PROD_STAGES and i['direction'] in PROD_DIRECTIONS and (i['stage'],i['direction'])!=('original','center'))
        stage,d=i['stage'],i['direction'];index=PROD_STAGES.index(stage);key=prod_key(stage,d)
        dep_key=TASK if index==0 or (stage,d)==('quarter','center') else prod_key(PROD_STAGES[index-1],d)
        parent='workflow.task.'+digest([oid,dep_key])
        need(rows['task_id']=='workflow.task.'+digest([oid,key]) and rows['task_key']==key and rows['task_type']==PROD_TYPE
             and rows['worker_type']==('postprocess' if stage in ('quarter','pixel') else 'image') and rows['depends_on_task_id']==parent)
        depends=db.execute("SELECT task_key,status,result_ref FROM workflow_tasks WHERE task_id=? AND official_request_id=?",(parent,oid)).fetchone()
        ref=center['result_ref'] if dep_key==TASK else f"binari/npcs/{i['npcId']}/assets/portraits/production/{i['key']}/{d}/{PROD_STAGES[index-1]}.png"
        need(depends is not None and depends['task_key']==dep_key and depends['status']=='completed' and depends['result_ref']==ref)
        return r,rows,i

    def operate(self,op,p):
        need(op in ('read','publish') and keys(p,('claim','artifact') if op=='publish' else ('claim',))
             and type(p['claim']) is dict and type(p['claim'].get('taskId')) is str)
        with exact_claim(self.planner,p['claim'],lambda db,oid:self.graph(db,oid,p['claim']['taskId'])) as (oid,scoped):
            i={k:v for k,v in scoped.items() if k!='registeredAt'}
            binding={**scoped,'officialRequestId':oid}
            if op=='read':
                return {**i,**portrait_filex_call(self.writer_factory,PROD_RPC+'/read',{'binding':binding})}
            need(keys(p['artifact'],('basis','base64','sha256')))
            group="expansions/"+i["sourceId"] if "sourceId" in i else "production/"+i["key"]
            result={'ok':True,'resultRef':f"binari/npcs/{i['npcId']}/assets/portraits/{group}/{i['direction']}/{i['stage']}.png"}
            with save_handoff(self.planner,p['claim'],require_reservation=True) as reservation:
                need(portrait_filex_call(self.writer_factory,PROD_RPC,{'binding':binding,'artifact':p['artifact']})==result)
                reservation.complete(result['resultRef'])
            return result

def serve_production(handler):
    return serve_internal(handler,attribute='workflow_portrait_production',path=PROD_BASE,
                          capability='workflow.npc-portrait-production.v1',body_limits={PROD_BASE:MAX_BODY})
