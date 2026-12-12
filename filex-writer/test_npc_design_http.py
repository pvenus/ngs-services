"""No provider calls: real Request/Planner, HTTP PDS and scoped Filex imports."""
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import subprocess
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from urllib.request import Request,urlopen

import test_scope_registry
from fenced_store import ScopedNPCStore
from test_npc_design_workflow import image
from npc_store import encoded
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_npc_design import BASE,CAP,WorkflowNPCDesign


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
const registered=rs.register({sourceId:'local',requestType:'npc.design.generate',idempotencyKey:'npc-design-test',payload:p});
const row=rs.workflowList({limit:4}).requests[0];
store.stage(row);store.acknowledge(row.officialRequestId);
store.db.prepare("UPDATE workflow_tasks SET status='running',updated_at=?").run(row.registeredAt+1);
const taskId=store.db.prepare('SELECT task_id FROM workflow_tasks').get().task_id;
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
        result=pds(body={'claim':claim,'artifact':{'image':image(75,False),'cutout':image(75)}})
        self.assertEqual(pds('/reconcile',{'claim':claim}),{'state':'published','resultRef':result['resultRef']})
        # Workers atomically transition the claimed task once the Filex receipt matches.
        with sqlite3.connect(db) as sql:
            row=sql.execute('select status,save_started_at from workflow_tasks').fetchone()
            self.assertEqual(row[0],'running');self.assertTrue(row[1])
            sql.execute("UPDATE workflow_tasks SET status='completed',result_ref=?,save_started_at=NULL", (result['resultRef'],))
        self.assertEqual(pds('/result',{'officialRequestId':claim['officialRequestId']}),result)
        self.assertTrue(store.safe(npc+'/design/metadata.json').is_file())
