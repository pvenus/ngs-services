from contextlib import closing
from functools import partial
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from request_progress import read_progress
from server import HOST, server
from test_server import started
from workflow_retry import EXHAUSTED, RetryConflict, workflow_retry, _canonical, _digest


OID='request.official.'+'a'*64
BID='request.official.'+'b'*64
KEY='npc_spritesheet_nw_pixel_split'


class WorkflowRetryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        self.planner,self.requests=(root/name for name in ('planner.sqlite','intake.sqlite'))
        for path in (self.planner,self.requests): path.touch(mode=0o600)
        with closing(sqlite3.connect(self.planner)) as db:
            db.executescript('''
                CREATE TABLE workflow_runs (official_request_id TEXT PRIMARY KEY,state TEXT,reason TEXT,updated_at INT,
                    payload_sha256 TEXT, project_id TEXT, request_type TEXT, schema_version TEXT, payload TEXT, registered_at INT);
                CREATE TABLE workflow_tasks (task_id TEXT PRIMARY KEY, official_request_id TEXT,task_key TEXT,
                    task_type TEXT,worker_type TEXT,status TEXT,depends_on_task_id TEXT,updated_at INT,
                    result_ref TEXT,save_started_at INT,retry_count INT,retry_limit INT,
                    task_input TEXT, depends_on_task_id_2 TEXT, depends_on_task_id_3 TEXT, depends_on_task_id_4 TEXT,
                    depends_on_task_id_5 TEXT, map_part_json TEXT, portrait_read_owner_pid INT);
            ''')
            for oid in (OID,BID):
                db.execute("INSERT INTO workflow_runs VALUES (?,'failed',?,10,'hash','binari','sprite','v1',NULL,NULL)",(oid,EXHAUSTED))
                db.execute("INSERT INTO workflow_tasks VALUES (?,?,'pre','npc.sprite.pixel','postprocess','completed',NULL,9,'sealed',NULL,0,3,NULL,NULL,NULL,NULL,NULL,NULL,NULL)",(oid+'pre',oid))
                db.execute("INSERT INTO workflow_tasks VALUES (?,?,?,'npc.sprite.split','postprocess','failed',?,10,NULL,NULL,3,3,NULL,NULL,NULL,NULL,NULL,NULL,NULL)",(oid+'target',oid,KEY,oid+'pre'))
            db.commit()
        with closing(sqlite3.connect(self.requests)) as db:
            db.execute('CREATE TABLE official_requests (official_request_id TEXT PRIMARY KEY,state TEXT,payload_sha256 TEXT,project_id TEXT,request_type TEXT,schema_version TEXT, payload_json TEXT, registered_at INT)')
            for oid in (OID,BID):
                db.execute("INSERT INTO official_requests VALUES (?,'failed','hash','binari','sprite','v1',NULL,NULL)",(oid,))
            db.commit()
        self.action=partial(workflow_retry,planner=self.planner,requests=self.requests,clock=lambda:20)

    def payload(self,action='reset',revision=10):
        return {'action':action,'requestId':OID,'taskKey':KEY,'revision':revision}

    def row(self):
        return read_progress(OID,self.planner)['tasks'][1]

    def test_exact_reset_holds_and_manual_start_reopens_both_ledgers(self):
        neighbor=read_progress(BID,self.planner)
        self.assertEqual(self.action(self.payload())['state'],'held')
        row=self.row()
        self.assertEqual((row['retryCount'],row['retryHeld'],row['updatedAt']),(0,True,20))
        self.assertEqual(read_progress(OID,self.planner)['workflowState'],'failed')
        with self.assertRaises(RetryConflict):self.action(self.payload())
        with self.assertRaises(RetryConflict):self.action(self.payload('restart'))
        self.assertEqual(self.action(self.payload('restart',row['retryRevision']))['state'],'pending')
        self.assertEqual(self.row()['status'],'pending')
        self.assertEqual(self.row()['retryCount'],0)
        self.assertEqual(read_progress(OID,self.planner)['workflowState'],'planned')
        self.assertEqual(read_progress(BID,self.planner),neighbor)
        with closing(sqlite3.connect(self.requests)) as db:
            self.assertEqual(dict(db.execute('SELECT official_request_id,state FROM official_requests')), {OID:'planned',BID:'failed'})
        self.assertEqual(read_progress(OID,self.planner)['tasks'][0]['status'],'completed')

    def test_planned_parent_stays_planned_and_failed_selector_cannot_claim_held_row(self):
        with sqlite3.connect(self.planner) as db:db.execute("UPDATE workflow_runs SET state='planned',reason=NULL WHERE official_request_id=?",(OID,))
        with sqlite3.connect(self.requests) as db:db.execute("UPDATE official_requests SET state='planned' WHERE official_request_id=?",(OID,))
        self.action(self.payload())
        with closing(sqlite3.connect(self.planner)) as db:
            predicate="status='pending' OR (status='failed' AND retry_count<retry_limit AND updated_at<=?)"
            self.assertFalse(db.execute('SELECT 1 FROM workflow_tasks WHERE task_id=? AND ('+predicate+')',(OID+'target',2_000_000_000_000)).fetchone())
        self.action(self.payload('restart',self.row()['retryRevision']))
        self.assertEqual(self.row()['status'],'pending')

    def test_ineligible_and_split_brain_states_do_not_change_data(self):
        with sqlite3.connect(self.requests) as db:db.execute("UPDATE official_requests SET state='cancelled' WHERE official_request_id=?",(OID,))
        with self.assertRaisesRegex(RetryConflict,'PARENT_CHANGED'):self.action(self.payload())
        self.assertEqual(self.row()['retryCount'],3)
        with self.assertRaises(ValueError):self.action({**self.payload(),'command':'bad'})

    def direct_portrait(self, suffix='v3'):
        kind='npc.portrait.add'
        key='npc_portrait_add'
        schema='ngs.npc-portrait-add.'+suffix
        inp={'npcId':'npc.gyeol-kkoma-r2-v04-normal','name':'비영안 족제비 · 아이들','requirements':'중앙 정면'}
        canonical_input=_canonical(inp)
        if suffix=='v3':
            inp['key']='weasel-idle'
        payload=_canonical({**inp,'projectId':'binari','schemaVersion':schema})
        task_id='workflow.task.'+_digest(_canonical([OID,key]))
        with sqlite3.connect(self.planner) as db:
            db.execute('DELETE FROM workflow_tasks WHERE official_request_id=?',(OID,))
            db.execute('UPDATE workflow_runs SET request_type=?,schema_version=?,payload=?,payload_sha256=?,registered_at=1 WHERE official_request_id=?',
                       (kind,schema,payload,_digest(payload),OID))
            db.execute("""INSERT INTO workflow_tasks
                (task_id,official_request_id,task_key,task_type,worker_type,status,updated_at,retry_count,retry_limit,task_input)
                VALUES(?,?,?,?, 'image','failed',10,30,30,?)""",(task_id,OID,key,kind,_canonical(inp)))
        with sqlite3.connect(self.requests) as db:
            db.execute('UPDATE official_requests SET request_type=?,schema_version=?,payload_json=?,payload_sha256=?,registered_at=1 WHERE official_request_id=?',
                       (kind,schema,payload,_digest(payload),OID))
        return key,task_id,payload,canonical_input

    def test_direct_portrait_uses_current_keyless_execution_without_changing_request(self):
        key,task_id,original,canonical_input=self.direct_portrait()
        request=lambda action,revision: {'action':action,'requestId':OID,'taskKey':key,'revision':revision}
        self.assertEqual(self.action(request('reset',10))['state'],'held')
        self.assertEqual(self.action(request('restart',read_progress(OID,self.planner)['tasks'][0]['retryRevision']))['state'],'pending')
        with sqlite3.connect(self.requests) as db:
            self.assertEqual(db.execute('SELECT official_request_id,state,schema_version,payload_json,payload_sha256 FROM official_requests WHERE official_request_id=?',(OID,)).fetchone(),
                             (OID,'planned','ngs.npc-portrait-add.v3',original,_digest(original)))
        with sqlite3.connect(self.planner) as db:
            state,schema,payload,sha=db.execute('SELECT state,schema_version,payload,payload_sha256 FROM workflow_runs WHERE official_request_id=?',(OID,)).fetchone()
            self.assertEqual((state,schema,sha),('planned','ngs.npc-portrait-add',_digest(payload)))
            self.assertEqual(json.loads(payload),{**json.loads(canonical_input),'projectId':'binari','schemaVersion':schema})
            self.assertEqual(db.execute('SELECT task_id,task_input,status,retry_count FROM workflow_tasks WHERE official_request_id=?',(OID,)).fetchone(),
                             (task_id,canonical_input,'pending',0))
        # A second exhausted attempt may be retried normally without adopting the old key.
        with sqlite3.connect(self.planner) as db:
            db.execute("UPDATE workflow_runs SET state='failed',reason=? WHERE official_request_id=?",(EXHAUSTED,OID))
            db.execute("UPDATE workflow_tasks SET status='failed',retry_count=30 WHERE official_request_id=?",(OID,))
        with sqlite3.connect(self.requests) as db:
            db.execute("UPDATE official_requests SET state='failed' WHERE official_request_id=?",(OID,))
        revision=read_progress(OID,self.planner)['tasks'][0]['updatedAt']
        self.assertEqual(self.action(request('reset',revision))['state'],'held')
        self.assertEqual(self.action(request('restart',read_progress(OID,self.planner)['tasks'][0]['retryRevision']))['state'],'pending')

    def test_direct_portrait_rejects_modified_projection_or_a_published_task(self):
        key,task_id,_,_=self.direct_portrait('v4')
        request={'action':'reset','requestId':OID,'taskKey':key,'revision':10}
        with sqlite3.connect(self.planner) as db:
            db.execute("UPDATE workflow_tasks SET result_ref='already-sealed' WHERE task_id=?",(task_id,))
        with self.assertRaisesRegex(RetryConflict,'TASK_CHANGED'):self.action(request)
        with sqlite3.connect(self.planner) as db:
            db.execute("UPDATE workflow_tasks SET task_input='{}',result_ref=NULL WHERE task_id=?",(task_id,))
        with self.assertRaisesRegex(RetryConflict,'GRAPH_CHANGED'):self.action(request)

    def test_only_exact_same_origin_http_can_mutate(self):
        with started(server(0,task_retry=self.action)) as port:
            def post(headers):
                with closing(http.client.HTTPConnection(HOST,port,timeout=3)) as conn:
                    conn.request('POST','/api/workflow-task-retry',json.dumps(self.payload()),
                        {'Content-Type':'application/json',**headers})
                    response=conn.getresponse()
                    return response.status,json.loads(response.read())
            origin=f'http://{HOST}:{port}'
            for h in ({},{'Origin':origin},{'Origin':'http://other.invalid','Sec-Fetch-Site':'same-origin'},
                      {'Origin':origin,'Sec-Fetch-Site':'same-site'}):
                self.assertEqual(post(h)[0],403)
            self.assertEqual(self.row()['retryCount'],3)
            good={'Origin':origin,'Sec-Fetch-Site':'same-origin'}
            self.assertEqual(post(good)[0],200)
            self.assertEqual(post(good)[0],409)
