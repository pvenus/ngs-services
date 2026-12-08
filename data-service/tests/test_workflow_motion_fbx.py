"""Exercise the real claim-bound HTTP handler and an isolated real Filex store."""
import sqlite3
import threading
from http.server import ThreadingHTTPServer
import unittest

from project_data_service.filex_read import canonical, digest
from project_data_service.http_server import Handler
from project_data_service.workflow_motion_fbx import MotionFbx, PATH, KEY, KIND, SCHEMA, task_id, output_rows
import test_workflow_motion_2d as previous


class MotionFbxHttp(unittest.TestCase):
    setUp=previous.MotionHttp.setUp
    record=previous.MotionHttp.record
    seed=previous.MotionHttp.seed
    request=previous.MotionHttp.request

    def setup_fbx(self):
        oid=previous.OID
        fbx=previous.asset(b'Kaydara FBX Binary  \x00\x1a\x00'+b'\x00'*20)
        p={'projectId':'binari','schemaVersion':SCHEMA,'presetId':'walk-fbx-test','label':'걷기 FBX','posePreset':'idle',
           'fbxSha256':fbx['sha256'],'fbxBase64':fbx['base64']}
        self.record("UPDATE workflow_runs SET request_type=?,schema_version=?,payload=?,payload_sha256=?",
                    (KIND,SCHEMA,canonical(p).decode(),digest(p)))
        self.record("DELETE FROM workflow_tasks")
        self.record("ALTER TABLE workflow_tasks ADD COLUMN save_started_at INTEGER")
        task=task_id(oid,KEY)
        self.record("INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?,NULL)",
                    (task,oid,KEY,KIND,'file',canonical({k:p[k] for k in ('fbxSha256','label','posePreset','presetId')}).decode(),None,'running',None,1001))
        class Quiet(Handler):
            def log_message(self,*_):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Quiet)
        server.workflow_motion_fbx=MotionFbx(self.motion,self.service.verifier,
            lambda _:{'frames':3,'fps':6.0,'duration':0.5,'width':64,'height':64})
        thread=threading.Thread(target=server.serve_forever,args=(.01,),daemon=True);thread.start()
        self.port=server.server_port
        def shut():server.shutdown();thread.join(timeout=5);server.server_close()
        self.addCleanup(shut)
        return p,{'officialRequestId':oid,'taskId':task,'projectId':'binari','payloadSha256':digest(p),'claimStamp':1001}

    def test_signed_claim_publish_and_duplicate_ack_recovery(self):
        p,claim=self.setup_fbx()
        self.assertEqual(self.request(path=PATH),{'enabled':True})
        self.request({'claim':{**claim,'claimStamp':1000}},path=PATH+'/read',status=409)
        self.request({'claim':claim},path=PATH+'/read',headers={'Origin':'http://example.com'},status=403)
        self.assertEqual(self.request({'claim':claim},path=PATH+'/read'),{k:p[k] for k in ('fbxBase64','fbxSha256')})
        clips={k:previous.asset(raw) for k,raw in self.clip.items()}
        self.request({'claim':claim,'clips':{**clips,'n':{'sha256':'1'*64,'base64':clips['n']['base64']}}},
                     path=PATH+'/publish',status=503)
        self.assertEqual(set(self.motion.snapshot()['documents']),{'presets/walk.json'})
        result=self.request({'claim':claim,'clips':clips},path=PATH+'/publish')
        self.assertEqual(result,{'ok':True,'resultRef':'canonical-files/binari/motion-presets/presets/walk-fbx-test.json'})
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT status,result_ref,save_started_at FROM workflow_tasks").fetchone(),
                             ('completed',result['resultRef'],None))
        published=self.motion.snapshot()['documents']['presets/walk-fbx-test.json']
        self.assertEqual([v['direction'] for v in published['directions']],list(previous.m.DIRECTIONS))
        self.assertEqual(self.source_bytes,self.source_file.read_bytes())
        self.record("UPDATE workflow_tasks SET status='running',result_ref=NULL,updated_at=2000")
        self.assertEqual(self.request({'claim':{**claim,'claimStamp':2000}},path=PATH+'/read'),result)

    def test_blocks_incomplete_or_mismatched_direction_timing(self):
        clips={k:previous.asset(raw) for k,raw in self.clip.items()}
        def probe(path):
            return {'frames':3,'fps':6,'duration':.5,'width':64 if path.stem=='n' else 128,'height':64}
        with self.assertRaises(ValueError):output_rows({'n':clips['n']},probe)
        with self.assertRaises(ValueError):output_rows(clips,probe)


    def test_accepts_submillisecond_container_duration_rounding(self):
        clips={k:previous.asset(raw) for k,raw in self.clip.items()}
        def probe(path):
            return {'frames':17,'fps':24.0,'duration':.708008 if path.stem=='ne' else .708333,'width':512,'height':512}
        rows,_=output_rows(clips,probe)
        self.assertEqual({r['durationSeconds'] for r in rows},{17/24})
