"""Real scoped Filex for audio's three project-level domains under staged mounts."""
import json
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
import sqlite3
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from unittest.mock import patch

from concept_store import ConceptStore,encoded,digest
from media_store import UiAssetStore,title_call
from workflow_audio_store import AudioResult,sha
from test_workflow_audio_http import audio,wav
from test_scope_registry import UnifiedFixture
from test_title_workflow_http import OID,REPO
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.single_target_delete import SingleTargetDelete,PATH,EFFECT_CAPABILITY
from project_data_service.workflow_file_delete import EFFECT_ROOT,storage_provider


class AudioSplit(UnifiedFixture):
    def test_top_level_bgm_effect_and_tts_catalogs_and_retained_title_pin(self):
        store=AudioResult(ConceptStore(self.data/'concept'),self.data/'audio',
                  split={name:self.data/name for name in ('bgm','effect','tts')})
        self.assertFalse(json.loads(self.call('/v1/scopes/audio/capabilities','concept'))['workflowPinnedEffectFolderDeleteV1'])
        self.assertEqual(store.migrate_layout(),{'bgm':0,'effect':0,'tts':0})
        root=self.data
        self.assertEqual(store._catalog('tts')['itemIds'],[])
        bgm={'schemaVersion':'ngs.audio-import.v1','projectId':'binari','title':'Music','source':None,'artifact':audio(wav())}
        self.assertTrue(json.loads(self.call('/v1/scopes/audio/workflow/audio-import','concept',bgm))['resultRef'].startswith('canonical-files/binari/audio/bgm/'))
        self.assertEqual(len(store._catalog('bgm')['itemIds']),1)
        oid=OID('b')
        binding={'officialRequestId':oid,'taskId':'workflow.task.'+digest([oid,'audio_effect_generate']),
                 'projectId':'binari','payloadSha256':'e'*64,'kind':'effect','title':'Sound','durationSeconds':.5}
        raw=wav(.5)
        ack=json.loads(self.call('/v1/scopes/audio/workflow/audio-effect','concept',{'binding':binding,'artifact':audio(raw)}))
        self.assertEqual(ack['resultRef'],'canonical-files/binari/audio/effect/'+oid+'/metadata.json')
        self.assertFalse((root/'audio'/'effect').exists())
        metadata=(root/'effect'/oid/'metadata.json').read_bytes()
        self.assertEqual(store._catalog('effect')['entries'],{oid:{'sha256':sha(metadata)}})
        self.call('/v1/scopes/effect/workflow/audio-effect','concept',{},status=404)
        title=UiAssetStore(root/'ui');title.migrate_layout()
        content=json.loads((REPO/'contracts/title-generate.v1.fixture.json').read_text())['content']
        content['logo']=None
        for b in content['buttons']:b['asset']=None
        content['buttons'][1]['sound']={'asset':{'id':oid,'sha256':sha(raw)},'volume':.5}
        first={'id':OID('a'),'revision':1,'officialRequestId':OID('a'),'content':content}
        second=json.loads(json.dumps(first))
        second.update(revision=2,officialRequestId=OID('c'));second['content']['buttons'][1]['sound']=None
        with patch('media_store.title_verify_pins'):
            title_call(title,'publish',{'state':first,'expected':None})
            title_call(title,'publish',{'state':second,'expected':{'revision':1,'officialRequestId':OID('a')}})
        db=sqlite3.connect(':memory:',check_same_thread=False);db.row_factory=sqlite3.Row
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE workflow_runs(official_request_id,project_id,request_type,schema_version,state,reason,payload,payload_sha256,registered_at);
            CREATE TABLE workflow_tasks(official_request_id,task_id,task_key,task_type,worker_type,depends_on_task_id,task_input,status,result_ref,updated_at);
        """)
        class Planner:
            @contextmanager
            def snapshot(self):yield db
        def transport():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'concept'/'writer_token'),'writerScope':'audio'})
        def ready():
            with transport() as tx:return tx.capabilities()['workflowPinnedEffectFolderDeleteV1']
        pds=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        pds.single_target_delete=SingleTargetDelete({EFFECT_ROOT:storage_provider(Planner(),transport,ready,root=EFFECT_ROOT)},dedicated=(EFFECT_ROOT,))
        t=Thread(target=pds.serve_forever,daemon=True);t.start()
        def stop():pds.shutdown();pds.server_close();t.join()
        self.addCleanup(stop)
        target={'root':EFFECT_ROOT,'path':oid,'kind':'directory'}
        def formal(label,pin):
            op=OID(label);tid='workflow.task.'+digest([op,'file_delete'])
            expected={'sha256':pin}
            body={'schemaVersion':'ngs.file-delete.v1','projectId':'binari','target':target,'expected':expected}
            db.execute('INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?)',(op,'binari','file.delete','ngs.file-delete.v1',
              'planned',None,encoded(body).decode(),digest(body),1))
            db.execute('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?)',(op,tid,'file_delete','file.delete','file',None,
              encoded({'target':target,'expected':expected}).decode(),'running',None,2));db.commit()
            return {'target':target,'claim':{'officialRequestId':op,'projectId':'binari','taskId':tid,'payloadSha256':digest(body),'claimStamp':2}}
        def request(route,body=None,status=200):
            q=Request(f'http://127.0.0.1:{pds.server_port}'+route, data=encoded(body) if body else None, headers={'Content-Type':'application/json'})
            try:r=urlopen(q)
            except HTTPError as e:r=e
            with r:self.assertEqual(r.status,status);return json.load(r)
        self.assertEqual(request(EFFECT_CAPABILITY)['roots'],[EFFECT_ROOT])
        delete=formal('d',sha(metadata))
        self.assertEqual(request(PATH,delete,409)['error'],'STORAGE_DELETE_STALE_TARGET')
        remove_title={'operationId':'delete-title','target':{'root':'canonical-files/binari/ui/titles','path':OID('a'),'kind':'directory'},
                      'expected':{'sha256':title._metadata_hash('titles',OID('a'))}}
        title.remove_ui_folder(remove_title)
        self.assertEqual(request(PATH,formal('e','f'*64),409)['error'],'STORAGE_DELETE_STALE_TARGET')
        result=request(PATH,delete)
        self.assertEqual(request(PATH,delete),result)
        saved,=list((root/'effect'/'.versions').iterdir())
        self.assertEqual((saved/'target'/'audio.wav').read_bytes(),raw)
        self.assertEqual(store._catalog('effect')['itemIds'],[])
        self.assertEqual(store.migrate_layout(),{'bgm':1,'effect':0,'tts':0})
