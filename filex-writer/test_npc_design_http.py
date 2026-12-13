"""No provider calls: real Request/Planner, HTTP PDS and scoped Filex imports."""
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import subprocess
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from urllib.error import HTTPError
from urllib.request import Request,urlopen

import test_scope_registry
from fenced_store import ScopedNPCStore
from test_npc_design_workflow import image
from npc_store import encoded
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_npc_design import BASE,CAP,ALPHA_CAP,WorkflowNPCDesign


class NPCDesignHTTP(TestCase):
    def setUp(self):
        test_scope_registry.UnifiedFixture.setUp(self)

    def test_claimed_original_and_published_proof(self):
        store=ScopedNPCStore(self.data/'npcs')
        store.write(store.safe('metadata.json'),encoded({'characterOrder':[],'schemaVersion':1,'projectId':'ProjectBS',
                    'actId':'act01','masterRevision':1,'storyRevision':1,'_pdsCurrent':{'revision':1}}))
        db=(self.root/'planner.sqlite').resolve()
        js="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {openOfficialInbox} from './request-service/official-inbox.mjs';
const [file,inbox]=process.argv.slice(1);
const p={schemaVersion:'ngs.npc-design-generate',projectId:'binari',kind:'original',intent:'이름: 명선\\n전신'};
const rs=openOfficialInbox(inbox,{}),store=new PlannerStore(file);
rs.register({sourceId:'local',requestType:'npc.design.generate',idempotencyKey:'npc-design-test',payload:p});
const row=rs.workflowList({limit:4}).requests[0];
store.stage(row);store.acknowledge(row.officialRequestId);
store.db.prepare("UPDATE workflow_tasks SET status='running',updated_at=? WHERE task_key='npc_design_generate' AND official_request_id=?").run(row.registeredAt+1,row.officialRequestId);
const taskId=store.db.prepare("SELECT task_id FROM workflow_tasks WHERE task_key='npc_design_generate' AND official_request_id=?").get(row.officialRequestId).task_id;
const {officialRequestId,projectId,payloadSha256}=row;
console.log(JSON.stringify({officialRequestId,projectId,payloadSha256,taskId,claimStamp:row.registeredAt+1}));
store.close();"""
        cmd=subprocess.run(['node','--input-type=module','-e',js,str(db),str(self.root/'inbox')],cwd=Path(__file__).resolve().parents[1],check=True,capture_output=True)
        claim=json.loads(cmd.stdout);db.chmod(0o600);st=db.stat()
        planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino);planner.file_save_handoff=True
        writer={'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,'endpoint':self.origin,
                'tokenFile':str(self.secret/'npc'/'writer_token'),'writerScope':'npc'}
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.workflow_npc_design=WorkflowNPCDesign(planner,SimpleNamespace(store=SimpleNamespace(factory=lambda:FilexCASTransport(writer))))
        t=Thread(target=app.serve_forever,daemon=True);t.start()
        def stop():app.shutdown();app.server_close();t.join()
        self.addCleanup(stop)
        def pds(suffix='',body=None):
            url=f'http://127.0.0.1:{app.server_port}'+BASE+suffix
            request=Request(url,data=None if body is None else json.dumps(body).encode(),
                            headers={} if body is None else {'Content-Type':'application/json'})
            with urlopen(request,timeout=8) as r:return json.load(r)
        npc='npc.design-'+claim['officialRequestId'].split('.')[-1]
        self.assertEqual(pds('/readiness'),{'enabled':True,'schemaVersion':CAP})
        value=pds('/read',{'claim':claim})
        self.assertEqual(value,{'kind':'original','intent':'이름: 명선\n전신','npcId':npc,'source':None})
        self.assertEqual(pds('/alpha/readiness'),{'enabled':True,'schemaVersion':ALPHA_CAP})
        self.assertEqual(pds('/raw/result',{'claim':claim}),{'state':'absent'})
        source=image(75,False);cutout=image(75)
        private='ngs-private:npc-design/'+claim['officialRequestId']+'/raw'
        raw_result=pds('/raw',{'claim':claim,'artifact':{'image':source}})
        self.assertEqual(raw_result,{'ok':True,'resultRef':private})
        self.assertEqual(pds('/raw/reconcile',{'claim':claim}),{'state':'published','resultRef':private})
        retried_raw={**claim,'claimStamp':claim['claimStamp']+1}
        with sqlite3.connect(db) as sql:
            sql.execute("UPDATE workflow_tasks SET updated_at=?,save_started_at=NULL WHERE task_id=?",
                        (retried_raw['claimStamp'],claim['taskId']))
        self.assertEqual(pds('/raw/result',{'claim':retried_raw}),{'state':'published','resultRef':private})
        with sqlite3.connect(db) as sql:
            post=sql.execute("select task_id from workflow_tasks where worker_type='postprocess'").fetchone()[0]
            alpha_claim={**claim,'taskId':post,'claimStamp':claim['claimStamp']+1}
            sql.execute("UPDATE workflow_tasks SET status='running',updated_at=? WHERE task_id=?",(alpha_claim['claimStamp'],post))
        with self.assertRaises(HTTPError) as error:pds('/alpha/read',{'claim':alpha_claim})
        self.assertEqual(error.exception.code,503)
        with sqlite3.connect(db) as sql:
            sql.execute("UPDATE workflow_tasks SET status='completed',result_ref=?,save_started_at=NULL WHERE task_id=?",
                        (private,claim['taskId']))
        self.assertFalse(store.safe(npc+'/design/metadata.json').exists())
        self.assertEqual(pds('/alpha/read',{'claim':alpha_claim}),source)
        # Fail an alpha attempt (opaque image), then reclaim only the second
        # stage. Neither its retry nor its successful publish rewrites raw bytes.
        with self.assertRaises(HTTPError):pds('/alpha',{'claim':alpha_claim,'artifact':{'image':source}})
        alpha_claim['claimStamp']+=1000000
        with sqlite3.connect(db) as sql:
            sql.execute("UPDATE workflow_tasks SET status='running',updated_at=? WHERE task_id=?",(alpha_claim['claimStamp'],post))
        self.assertEqual(pds('/alpha/read',{'claim':alpha_claim}),source)
        result=pds('/alpha',{'claim':alpha_claim,'artifact':{'image':cutout}})
        self.assertEqual(pds('/alpha/reconcile',{'claim':alpha_claim}),{'state':'published','resultRef':result['resultRef']})
        with sqlite3.connect(db) as sql:
            row=sql.execute('select status,save_started_at from workflow_tasks where task_id=?',(post,)).fetchone()
            self.assertEqual(row[0],'running');self.assertTrue(row[1])
            sql.execute("UPDATE workflow_tasks SET status='completed',result_ref=?,save_started_at=NULL WHERE task_id=?",(result['resultRef'],post))
        self.assertEqual(pds('/result',{'officialRequestId':claim['officialRequestId']}),result)
        self.assertEqual(store.safe(npc+'/design/original/image.png').read_bytes(),__import__('base64').b64decode(source['base64']))
        self.assertEqual(store.safe('.npc-design-raw/'+claim['officialRequestId'].split('.')[-1]+'/raw.png').read_bytes(),
                         __import__('base64').b64decode(source['base64']))

        # New formal portrait request uses one image-stage claim end to end.
        portrait_js=js.replace("kind:'original',intent:'이름: 명선", "kind:'portrait',npcId:process.argv[3],source:{id:process.argv[4],sha256:process.argv[5]},intent:'이름: 초상").replace("'npc-design-test'","'npc-portrait-direct'")
        # Use a separate formal inbox for this second request, retaining the
        # existing owner and its already-published source in Filex.
        args=['node','--input-type=module','-e',portrait_js,str(db),str(self.root/'portrait-inbox'),npc,
              'cutout-'+claim['officialRequestId'].split('.')[-1],cutout['sha256']]
        portrait_claim=json.loads(subprocess.run(args,cwd=Path(__file__).resolve().parents[1],check=True,capture_output=True).stdout)
        oid=portrait_claim['officialRequestId']
        with sqlite3.connect(db) as sql:
            self.assertEqual(sql.execute('SELECT task_key FROM workflow_tasks WHERE official_request_id=?',(oid,)).fetchall(),[('npc_design_generate',)])
        self.assertEqual(pds('/read',{'claim':portrait_claim})['source']['sha256'],cutout['sha256'])
        self.assertEqual(pds('/raw/result',{'claim':portrait_claim}),{'state':'absent'})
        png=image(93,False)
        saved=pds('/raw',{'claim':portrait_claim,'artifact':{'image':png}})
        self.assertEqual(pds('/raw/reconcile',{'claim':portrait_claim}),{'state':'published','resultRef':saved['resultRef']})
        with sqlite3.connect(db) as sql:
            sql.execute("UPDATE workflow_tasks SET status='completed',result_ref=?,save_started_at=NULL WHERE task_id=?",
                        (saved['resultRef'],portrait_claim['taskId']))
        self.assertEqual(pds('/result',{'officialRequestId':oid}),saved)
        self.assertEqual(store.safe(saved['resultRef'].removeprefix('binari/npcs/')).read_bytes(),__import__('base64').b64decode(png['base64']))
        self.assertFalse(store.safe('.npc-design-raw/'+oid.split('.')[-1]).exists())
