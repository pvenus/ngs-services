import sqlite3
from contextlib import contextmanager
import unittest

from project_data_service.filex_read import canonical, digest
from project_data_service.workflow_file_delete import authorize_for, LAYER_ROOT
from project_data_service.single_target_delete import ClaimDenied


class Gate(unittest.TestCase):
    def test_family_claim_checks_active_child_not_independent_background(self):
        official=lambda k:'request.official.'+k*64
        bundle=lambda k:'background.layers.'+k*64
        run=official('a')
        target={'root':LAYER_ROOT,'path':bundle('b'),'kind':'directory'}
        expected={'officialRequestId':official('b'),'revision':1,'family':[
            {'id':bundle('c'),'revision':2,'officialRequestId':official('c')}]}
        spec={'schemaVersion':'ngs.file-delete.v1','projectId':'binari','target':target,'expected':expected}
        payload_hash=digest(spec)
        task='workflow.task.'+digest([run,'file_delete'])
        with sqlite3.connect(':memory:') as db:
            db.row_factory=sqlite3.Row
            db.executescript("""
            CREATE TABLE workflow_runs(official_request_id,project_id,request_type,schema_version,state,reason,payload,payload_sha256,registered_at);
            CREATE TABLE workflow_tasks(official_request_id,task_id,task_key,task_type,worker_type,depends_on_task_id,task_input,status,result_ref,updated_at,retry_count,retry_limit);
            """)
            db.execute("INSERT INTO workflow_runs VALUES (?,'binari','file.delete','ngs.file-delete.v1','planned',NULL,?,?,1)",
                (run,canonical(spec).decode(),payload_hash))
            inputs=canonical({'target':target,'expected':expected}).decode()
            db.execute("INSERT INTO workflow_tasks VALUES (?,?,'file_delete','file.delete','file',NULL,?,'running',NULL,2,0,30)",(run,task,inputs))
            for k in ('c','d'):
                db.execute("INSERT INTO workflow_runs VALUES (?,'binari','background.layer.workflow','ngs.background-layer.v1','awaiting_rs',NULL,?,NULL,1)",
                    (official(k),canonical({'reference':{'bundleId':bundle(k)}}).decode()))
            class Planner:
                @contextmanager
                def snapshot(self):yield db
            claim={'officialRequestId':run,'projectId':'binari','taskId':task,'payloadSha256':payload_hash,'claimStamp':2}
            authorize=authorize_for(Planner(),LAYER_ROOT)
            with self.assertRaises(ClaimDenied):
                with authorize(claim):self.fail('active child was admitted')
            db.execute("UPDATE workflow_runs SET reason='cancelled' WHERE official_request_id=?",(official('c'),))
            with authorize(claim) as binding:
                self.assertEqual(binding,{'operationId':task,'target':target,'expected':expected})
