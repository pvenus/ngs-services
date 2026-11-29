"""Sterile PDS -> scoped Filex UI/title whole-folder delete with exact SHA binding."""
import json
import sqlite3
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from unittest.mock import patch

from media_store import UiAssetStore,title_call,title_wire,wire,sha
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.single_target_delete import SingleTargetDelete,PATH,UI_CAPABILITY,TITLE_CAPABILITY
from project_data_service.workflow_file_delete import storage_provider,UI_ROOT,TITLE_ROOT,digest
from test_scope_registry import UnifiedFixture
from test_title_workflow_http import OID,REPO
from test_ui_folder_catalog import UiFolderCatalogTests


class UiTitleDelete(UnifiedFixture):
    def folder_test_storage(self):
        return UiAssetStore(self.data/'ui')

    def test_http_deleted_title_releases_asset_and_archives_all_revisions(self):
        store=self.folder_test_storage()
        ui_caps='/v1/scopes/ui/capabilities'
        self.assertFalse(json.loads(self.call(ui_caps,'media'))['workflowPinnedUiAssetFolderDeleteV1'])
        store.migrate_layout()
        self.assertTrue(json.loads(self.call(ui_caps,'media'))['workflowPinnedUiAssetFolderDeleteV1'])
        content=json.loads((REPO/'contracts/title-generate.v1.fixture.json').read_text())['content']
        for b in content['buttons']:b['asset']=None
        art=UiFolderCatalogTests.asset(self,'b')
        store.ui_asset_publish(art)
        content['logo']={'id':OID('b'),'sha256':art['manifest']['sha256']}
        first={'id':OID('a'),'revision':1,'officialRequestId':OID('a'),'content':content}
        second={'id':OID('a'),'revision':2,'officialRequestId':OID('c'),'content':{**content,'logo':None}}
        with patch('media_store.title_verify_pins'):
            title_call(store,'publish',{'state':first,'expected':None})
            title_call(store,'publish',{'state':second,'expected':{'revision':1,'officialRequestId':OID('a')}})
        class Planner:
            @contextmanager
            def snapshot(self):yield db
        db=sqlite3.connect(':memory:',check_same_thread=False);db.row_factory=sqlite3.Row
        self.addCleanup(db.close)
        db.executescript("""
          CREATE TABLE workflow_runs(official_request_id,project_id,request_type,schema_version,state,reason,payload,payload_sha256,registered_at);
          CREATE TABLE workflow_tasks(official_request_id,task_id,task_key,task_type,worker_type,depends_on_task_id,task_input,status,result_ref,updated_at);
        """)
        def transport():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'ui'})
        def ready(k):
            with transport() as t:return t.capabilities().get(k) is True
        pairs=[(UI_ROOT,'workflowPinnedUiAssetFolderDeleteV1'),(TITLE_ROOT,'workflowPinnedTitleFolderDeleteV1')]
        svc=SingleTargetDelete({r:storage_provider(Planner(),transport,lambda k=k:ready(k),root=r) for r,k in pairs},
                               dedicated=(UI_ROOT,TITLE_ROOT))
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);server.single_target_delete=svc
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        def stop():server.shutdown();server.server_close();thread.join()
        self.addCleanup(stop)
        def local(route,body=None,status=200):
            req=Request(f'http://127.0.0.1:{server.server_port}'+route,data=None if body is None else wire(body),
                headers={} if body is None else {'Content-Type':'application/json'})
            try:
                with urlopen(req,timeout=7) as r:self.assertEqual(r.status,status);return json.load(r)
            except HTTPError as e:
                with e:self.assertEqual(e.code,status);return json.load(e)
        self.assertEqual(local(UI_CAPABILITY)['roots'],[UI_ROOT])
        self.assertEqual(local(TITLE_CAPABILITY)['roots'],[TITLE_ROOT])
        self.assertEqual(local(PATH)['roots'],[])
        def claim(d,root,oid,expected):
            operation=OID(d);task='workflow.task.'+digest([operation,'file_delete'])
            target={'root':root,'path':oid,'kind':'directory'};expected={'sha256':expected}
            raw=wire({'schemaVersion':'ngs.file-delete.v1','projectId':'binari','target':target,'expected':expected})
            db.execute('INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?)',
                (operation,'binari','file.delete','ngs.file-delete.v1','planned',None,raw.decode(),sha(raw),1))
            db.execute('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?)',
                (operation,task,'file_delete','file.delete','file',None,wire({'target':target,'expected':expected}).decode(),'running',None,2))
            db.commit()
            return {'target':target,'claim':{'officialRequestId':operation,'taskId':task,'payloadSha256':sha(raw),
                                            'projectId':'binari','claimStamp':2}}
        delete_ui=claim('d',UI_ROOT,OID('b'),sha(wire(art['manifest'])))
        stale=claim('e',TITLE_ROOT,OID('a'),sha(title_wire(first)+b'\n'))
        delete_title=claim('f',TITLE_ROOT,OID('a'),sha(title_wire(second)+b'\n'))
        self.assertEqual(local(PATH,delete_ui,409)['error'],'STORAGE_DELETE_STALE_TARGET')
        self.assertEqual(local(PATH,stale,409)['error'],'STORAGE_DELETE_STALE_TARGET')
        self.assertEqual(local(PATH,{**delete_title,'target':{**delete_title['target'],'root':UI_ROOT}},403)['error'],
                         'STORAGE_DELETE_CLAIM_DENIED')
        done=local(PATH,delete_title)
        self.assertEqual(local(PATH,delete_title),done)
        archived,=list((store.root/'titles'/'.versions').iterdir())
        self.assertEqual((archived/'target'/'.revisions'/'1.json').read_bytes(),title_wire(first)+b'\n')
        self.assertEqual((archived/'target'/'.revisions'/'2.json').read_bytes(),title_wire(second)+b'\n')
        self.assertEqual(store._catalog_read('titles')['itemIds'],[])
        done=local(PATH,delete_ui)
        self.assertEqual(local(PATH,delete_ui),done)
        self.assertEqual(store._catalog_read('assets')['itemIds'],[])
        self.assertEqual(len(list((store.root/'assets'/'.versions').iterdir())),1)
