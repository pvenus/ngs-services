import json
import sqlite3
import unittest
from .workflow_adaptive_background_claims import TYPE,SCHEMA,STAGES,bind_adaptive_claim,checkpoint,digest,stage_key

class Claims(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:'); self.db.row_factory=sqlite3.Row
        self.addCleanup(self.db.close)
        self.req='request.official.'+'a'*64
        p=dict(schemaVersion=SCHEMA,projectId='binari',title='새 원본',scene='대숲 산문',source=None)
        self.h=digest(p); self.b='background.layers.'+digest([TYPE,self.req])
        self.db.execute('create table workflow_runs(official_request_id,state,reason,project_id,request_type,schema_version,payload,payload_sha256,registered_at)')
        self.db.execute('insert into workflow_runs values (?,?,?,?,?,?,?,?,?)',(self.req,'planned',None,'binari',TYPE,SCHEMA,json.dumps(p,ensure_ascii=False,sort_keys=True,separators=(',',':')),self.h,100))
        self.db.execute('create table workflow_tasks(official_request_id,task_key,task_id,worker_type,task_type,depends_on_task_id,task_input,status,result_ref,updated_at)')
        prior=None
        for i,(s,w) in enumerate(STAGES):
            k=stage_key(s);tid='workflow.task.'+digest([self.req,TYPE,k])
            self.db.execute('insert into workflow_tasks values (?,?,?,?,?,?,?,?,?,?)',(self.req,k,tid,w,TYPE+'.'+s,prior,
                json.dumps(dict(stage=s,bundleId=self.b,**({'reuse':None} if i==0 else {}))),'completed' if i==0 else 'running' if i==1 else 'pending',
                checkpoint(self.b,s) if i==0 else None,100))
            if i==1:self.claim=dict(officialRequestId=self.req,taskId=tid,projectId='binari',payloadSha256=self.h,claimStamp=100)
            prior=tid
    def test_exact_claim_requires_confirmed_predecessor(self):
        self.assertEqual(bind_adaptive_claim(self.db,self.claim)['stage'],'plan')
        with self.assertRaises(ValueError):bind_adaptive_claim(self.db,{**self.claim,'claimStamp':99})
        self.db.execute("update workflow_tasks set result_ref='unconfirmed' where task_key='background_layer_adaptive_source'")
        with self.assertRaises(ValueError):bind_adaptive_claim(self.db,self.claim)
