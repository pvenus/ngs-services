import sqlite3
from contextlib import contextmanager
import unittest

from project_data_service.filex_read import canonical, digest
from project_data_service.workflow_file_delete import authorize_for, NPC_ANIMATION_ITEM_ROOT
from project_data_service.single_target_delete import ClaimDenied

class Gate(unittest.TestCase):
    def test_only_exact_active_generation_blocks_deletion(self):
        run='request.official.'+'a'*64
        original='request.official.'+'b'*64
        unrelated='request.official.'+'c'*64
        owner='npc.seojin'
        target={'root':NPC_ANIMATION_ITEM_ROOT,'path':owner+'/animation.'+'1'*64,'kind':'directory'}
        expected={'officialRequestId':original,'sha256':'d'*64}
        spec={'schemaVersion':'ngs.file-delete.v1','projectId':'binari','target':target,'expected':expected}
        hash=digest(spec)
        tid='workflow.task.'+digest([run,'file_delete'])
        input=canonical({'target':target,'expected':expected}).decode()
        with sqlite3.connect(':memory:') as db:
            db.row_factory=sqlite3.Row
            db.executescript("""
            CREATE TABLE workflow_runs(official_request_id,project_id,request_type,schema_version,state,reason,payload,payload_sha256,registered_at);
            CREATE TABLE workflow_tasks(official_request_id,task_id,task_key,task_type,worker_type,depends_on_task_id,task_input,status,result_ref,updated_at,retry_count,retry_limit);
            """)
            db.execute("INSERT INTO workflow_runs VALUES (?,'binari','file.delete','ngs.file-delete.v1','planned',NULL,?,?,1)",
                (run,canonical(spec).decode(),hash))
            db.execute("INSERT INTO workflow_tasks VALUES (?,?,'file_delete','file.delete','file',NULL,?,'running',NULL,2,0,30)",(run,tid,input))
            for oid in (original,unrelated):
                db.execute("INSERT INTO workflow_runs VALUES (?,'binari','npc.animation.generate-named','ngs.npc-animation.generate.v1','planned',NULL,?,NULL,1)",
                    (oid,canonical({'npcId':owner}).decode()))
                db.execute("INSERT INTO workflow_tasks VALUES (?,?,'animation_motion','npc.animation-native-png','animation',NULL,'{}','saving',NULL,2,0,30)",(oid,oid))
            class Planner:
                @contextmanager
                def snapshot(self):
                    yield db
            claim={'officialRequestId':run,'projectId':'binari','taskId':tid,'payloadSha256':hash,'claimStamp':2}
            authorize=authorize_for(Planner(),NPC_ANIMATION_ITEM_ROOT)
            with self.assertRaises(ClaimDenied):
                with authorize(claim): self.fail('a saving target was admitted')
            db.execute("UPDATE workflow_runs SET reason='cancelled' WHERE official_request_id=?",(original,))
            with authorize(claim) as binding:
                self.assertEqual(binding,{'operationId':tid,'target':target,'expected':expected})
