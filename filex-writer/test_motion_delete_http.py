import json
import subprocess
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from concept_store import digest,encoded
from motion_store import ScopedMotionStore
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.single_target_delete import SingleTargetDelete, PATH, SCHEMA, MOTION_CAPABILITY
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_file_delete import MOTION_ROOT,storage_provider
from test_cinematic_target_delete_http import CinematicTargetDeleteFixture,REPO
from test_motion_scoped_store import MotionScopedTests
from test_scope_registry import UnifiedFixture


class MotionDeleteHttp(UnifiedFixture):
    fixture=MotionScopedTests.fixture
    submit=MotionScopedTests.submit
    pds_call=CinematicTargetDeleteFixture.pds_call

    def test_formal_delete_preserves_existing_source_until_active_conversion_ends(self):
        root=self.data/'motion-presets';self.store=ScopedMotionStore(root)
        self.store.write(root/'meta'/'content.json',encoded({'schemaVersion':self.store.SCHEMA,'presetIds':[],'entries':{}}))
        body,_=self.fixture('walk')
        self.submit('fixture-uploads',body)
        target={'root':MOTION_ROOT,'path':'walk','kind':'directory'}
        db=self.root/'planner.sqlite'
        js="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {canonical,sha} from './workflow-planner/envelope.mjs';
const [db,target,hash]=process.argv.slice(1),store=new PlannerStore(db,{motionPresetConvert2dEnabled:true}), t=JSON.parse(target);
const request=(digit,requestType,payload)=>{
 const officialRequestId='request.official.'+digit.repeat(64),payloadSha256=sha(canonical(payload));
 store.stage({officialRequestId,projectId:'binari',requestType,schemaVersion:payload.schemaVersion,payload,payloadSha256,registeredAt:1,status:'registered'});
 store.acknowledge(officialRequestId);
 return {officialRequestId,payloadSha256};
};
request('1','motion-preset.convert-2d',{schemaVersion:'ngs.motion-preset-convert-2d.v1',projectId:'binari',
 sourcePresetId:'walk',variantPresetId:'walk-2d',label:'variant'});
const req=request('2','file.delete',{schemaVersion:'ngs.file-delete.v1',projectId:'binari',target:t,expected:{presetSha256:hash}});
store.db.prepare('UPDATE workflow_tasks SET status=?,updated_at=? WHERE official_request_id=?').run('running',5,req.officialRequestId);
const {task_id:taskId}=store.db.prepare('SELECT task_id FROM workflow_tasks WHERE official_request_id=?').get(req.officialRequestId);
console.log(JSON.stringify({...req,taskId,claimStamp:5,projectId:'binari'}));store.close();"""
        result=subprocess.run(['node','--input-type=module','-e',js,str(db),json.dumps(target),digest(body)],
                               check=True,capture_output=True,cwd=REPO)
        claim=json.loads(result.stdout)
        db.chmod(0o600);st=db.stat();planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino)
        factory=lambda:FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
          'endpoint':self.origin,'tokenFile':str(self.secret/'motion'/'writer_token'),'writerScope':'motion'})
        def ready():
            with factory() as client:return client.capabilities().get('workflowPinnedMotionPresetDeleteV1') is True
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.single_target_delete=SingleTargetDelete({MOTION_ROOT:storage_provider(planner,factory,ready,root=MOTION_ROOT)},dedicated=[MOTION_ROOT])
        t=Thread(target=app.serve_forever,kwargs={'poll_interval':.01},daemon=True);t.start()
        self.addCleanup(app.server_close);self.addCleanup(t.join);self.addCleanup(app.shutdown)
        self.origin_pds='http://127.0.0.1:'+str(app.server_port)
        self.assertEqual(self.pds_call(MOTION_CAPABILITY),{'enabled':True,'roots':[MOTION_ROOT],'schemaVersion':SCHEMA})
        packet={'claim':claim,'target':target}
        self.assertEqual(self.pds_call(PATH,packet,status=403)['error'],'STORAGE_DELETE_CLAIM_DENIED')
        self.assertTrue((root/'walk').is_dir())
        import sqlite3
        with sqlite3.connect(db) as conn:conn.execute("UPDATE workflow_tasks SET status='completed' WHERE official_request_id=?",('request.official.'+'1'*64,))
        response=self.pds_call(PATH,packet)
        self.assertEqual(self.pds_call(PATH,packet),response)
        self.assertTrue(response['targetAbsent'])
        self.assertEqual(self.store.snapshot()['documents'],{})
        self.assertEqual(len(list((root/'.versions').glob('*/target/directions/*.mp4'))),8)
