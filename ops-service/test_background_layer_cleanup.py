import hashlib,json,sqlite3,tempfile,unittest
from pathlib import Path
from background_layer_cleanup import freeze,RetryConflict

ROOT='request.official.'+'1'*64
CHILD='request.official.'+'2'*64
OTHER='request.official.'+'3'*64
def encoded(value):
    buf=json.dumps(value,separators=(',',':'));return buf,hashlib.sha256(buf.encode()).hexdigest()

class ScopedCancellation(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.planner,self.inbox=[Path(tmp.name).resolve()/x for x in ('p.sqlite','i.sqlite')]
        for path in (self.planner,self.inbox):path.touch(mode=0o600)
        with sqlite3.connect(self.planner) as c:
            c.executescript("""CREATE TABLE workflow_runs(official_request_id,state,reason,payload,payload_sha256,updated_at);
                CREATE TABLE workflow_tasks(official_request_id,status,save_started_at);""")
        with sqlite3.connect(self.inbox) as c:
            c.execute("CREATE TABLE official_requests(official_request_id,source_id,project_id,request_type,state,payload_json,payload_sha256)")
        self.add(ROOT,'background.layer.workflow',{'layers':[{}, {}, {}]})
        bundle='background.layers.'+hashlib.sha256(encoded(['background.layer.workflow',ROOT])[0].encode()).hexdigest()
        self.add(CHILD,'background.layer.image',{'parentId':ROOT,'bundleId':bundle})
        self.add(OTHER,'background.layer.workflow',{'layers':[{}, {}, {}]})

    def add(self,oid,kind,payload):
        raw,sha=encoded(payload)
        with sqlite3.connect(self.planner) as c:c.execute("INSERT INTO workflow_runs VALUES(?,'planned',NULL,?,?,0)",(oid,raw,sha))
        with sqlite3.connect(self.inbox) as c:c.execute("INSERT INTO official_requests VALUES(?,'local','binari',?,'planned',?,?)",(oid,kind,raw,sha))

    def test_refuses_active_and_then_cancels_exactly_and_replays(self):
        with sqlite3.connect(self.planner) as c:c.execute("INSERT INTO workflow_tasks VALUES(?,'running',NULL)",(CHILD,))
        with self.assertRaisesRegex(RetryConflict,'WORKER_ACTIVE'):freeze(ROOT,self.planner,self.inbox)
        with sqlite3.connect(self.inbox) as c:self.assertEqual(c.execute("SELECT DISTINCT state FROM official_requests").fetchall(),[('planned',)])
        with sqlite3.connect(self.planner) as c:c.execute("UPDATE workflow_tasks SET status='failed'")
        out=freeze(ROOT,self.planner,self.inbox)
        self.assertEqual(freeze(ROOT,self.planner,self.inbox),out)
        with sqlite3.connect(self.inbox) as c:self.assertEqual(dict(c.execute("SELECT official_request_id,state FROM official_requests")),{ROOT:'cancelled',CHILD:'cancelled',OTHER:'planned'})
        with sqlite3.connect(self.planner) as c:self.assertEqual(dict(c.execute("SELECT official_request_id,state FROM workflow_runs")),{ROOT:'not_claimable',CHILD:'not_claimable',OTHER:'planned'})

    def test_refuses_completed_graph_before_publication_receipt(self):
        with sqlite3.connect(self.planner) as c:c.execute("INSERT INTO workflow_tasks VALUES(?,'completed',NULL)",(ROOT,))
        with self.assertRaisesRegex(RetryConflict,'PUBLICATION_IN_FLIGHT'):freeze(ROOT,self.planner,self.inbox)
