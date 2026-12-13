"""Isolated by-owner Filex storage tests; no live data or generation."""
import unittest

from npc_design_manifest import slot
from npc_design_store import VARIANT_DELETE_ROOT,call,remove_design_variant

from single_target_delete import PinnedDeleteRejected
from test_npc_design_workflow import bind,image
import test_npc_design_workflow as fixture


class VariantDeleteTest(unittest.TestCase):
    write=fixture.DesignTest.write
    def setUp(self):
        fixture.DesignTest.setUp(self)
        self.write(self.first,self.art)
        self.base={'id':'cutout-'+'a'*64,'sha256':self.art['cutout']['sha256']}
        self.generated=image(68)
        self.variant={'id':'variant-'+'b'*64,'sha256':self.generated['sha256']}
        self.add_variant('b',self.base,self.generated)

    def add_variant(self,seed,source,art):
        return self.write(bind(seed,{'kind':'variant','intent':'새 이미지','npcId':self.npc,'source':source}),{'image':art})

    def command(self,pin,seed='1',owner=None):
        return {'operationId':'workflow.task.'+seed*64,
                'target':{'root':VARIANT_DELETE_ROOT,'path':(owner or self.npc)+'/'+pin['id'],'kind':'directory'},
                'expected':{'sha256':pin['sha256']}}

    def test_exact_folder_delete_replay_keeps_original_and_named_portrait(self):
        portrait=bind('c',{'kind':'portrait','intent':'표정','npcId':self.npc,'source':self.variant})
        self.write(portrait,{'image':image(90)})
        old=self.store.documents_unlocked()[self.npc+'/metadata.json']
        folder=self.store.safe(self.npc+'/'+slot(self.variant['id'])).parent
        command=self.command(self.variant)
        result=remove_design_variant(self.store,command)
        self.assertTrue(result['targetAbsent'])
        self.assertFalse(folder.exists())
        self.assertEqual(self.store.documents_unlocked()[self.npc+'/metadata.json'],old)
        self.assertEqual(remove_design_variant(self.store,command),result)
        paths=self.store.owner_files(self.npc)
        self.store.verify_owner_closure(self.npc,paths)
        self.assertTrue(self.store.safe(self.npc+'/'+slot(self.base['id'])).is_file())
        with self.assertRaises(PinnedDeleteRejected):
            remove_design_variant(self.store,self.command(self.variant,seed='2'))

    def test_locked_hash_owner_and_exact_folder_checks(self):
        command=self.command(self.variant)
        with self.assertRaises(ValueError):remove_design_variant(self.store,self.command(self.base))
        with self.assertRaises(PinnedDeleteRejected):remove_design_variant(self.store,self.command(self.variant,owner='npc.other'))
        with self.assertRaises(PinnedDeleteRejected):remove_design_variant(self.store,self.command({**self.variant,'sha256':'0'*64}))
        sibling=self.store.safe(self.npc+'/'+slot(self.variant['id'])).with_name('unexpected.png')
        self.store.write(sibling,b'extra file')
        with self.assertRaises(PinnedDeleteRejected):remove_design_variant(self.store,command)
        sibling.unlink()
        self.assertTrue(remove_design_variant(self.store,command)['targetAbsent'])

    def test_published_child_stays_independent_after_source_is_archived(self):
        from server import Conflict
        from base64 import b64decode
        art=image(77);nested={'id':'variant-'+'c'*64,'sha256':art['sha256']}
        child=bind('c',{'kind':'variant','intent':'후속 디자인','npcId':self.npc,'source':self.variant})
        self.write(child,{'image':art})
        parent_command=self.command(self.variant)
        result=remove_design_variant(self.store,parent_command)
        self.assertEqual(remove_design_variant(self.store,parent_command),result)
        parent_path=self.store.safe(self.npc+'/'+slot(self.variant['id']))
        child_path=self.store.safe(self.npc+'/'+slot(nested['id']))
        self.assertFalse(parent_path.parent.exists())
        self.assertEqual(child_path.read_bytes(),b64decode(art['base64']))
        marker=self.npc+'/design/metadata.json'
        design=self.store.documents_unlocked()[marker]
        self.assertEqual(design['archivedSources'],{self.variant['id']:self.variant['sha256']})
        self.assertEqual([v['id'] for v in design['variants']],[self.base['id'],nested['id']])
        self.assertEqual(design['variants'][1]['source'],self.variant)
        self.assertTrue(call(self.store,'result',{'binding':child})['ok'])
        stale=bind('d',{'kind':'variant','intent':'삭제된 출처','npcId':self.npc,'source':self.variant})
        with self.assertRaisesRegex(Conflict,'NPC_DESIGN_SOURCE_CHANGED'):
            call(self.store,'read',{'binding':stale})
        with self.assertRaisesRegex(Conflict,'NPC_DESIGN_SOURCE_CHANGED'):
            self.write(stale,{'image':image(78)})
        successor=bind('e',{'kind':'variant','intent':'남은 출처','npcId':self.npc,'source':nested})
        self.assertEqual(call(self.store,'read',{'binding':successor})['source']['base64'],art['base64'])
        self.write(successor,{'image':image(79)})
        self.store.verify_owner_closure(self.npc,self.store.owner_files(self.npc))
        self.assertTrue(remove_design_variant(self.store,self.command(nested,seed='2'))['targetAbsent'])
        design=self.store.documents_unlocked()[marker]
        self.assertEqual(design['archivedSources'],{nested['id']:nested['sha256']})
        self.assertEqual(design['variants'][1]['source'],nested)
        self.store.verify_owner_closure(self.npc,self.store.owner_files(self.npc))

    def test_interrupted_move_recovers_exact_archive(self):
        original=self.store.recover_owned
        calls=0
        def interrupt():
            nonlocal calls
            calls+=1
            if calls==2:raise RuntimeError('interrupted before commit')
            return original()
        self.store.recover_owned=interrupt
        command=self.command(self.variant)
        with self.assertRaises(RuntimeError):remove_design_variant(self.store,command)
        self.store.recover_owned=original
        self.assertTrue(remove_design_variant(self.store,command)['targetAbsent'])




class VariantDeleteHTTP(unittest.TestCase):
    def setUp(self):
        from test_scope_registry import UnifiedFixture
        UnifiedFixture.setUp(self)
        from fenced_store import ScopedNPCStore
        from npc_store import encoded
        self.store=ScopedNPCStore(self.data/'npcs')
        self.store.write(self.store.safe('metadata.json'),encoded({'characterOrder':[],'schemaVersion':1,
              'projectId':'ProjectBS','actId':'act01','masterRevision':1,'storyRevision':1,'_pdsCurrent':{'revision':1}}))

    def test_official_intake_plan_pds_filex_ready_then_guarded_atomic_delete(self):
        from http.server import ThreadingHTTPServer
        from pathlib import Path
        from threading import Thread
        from urllib.error import HTTPError
        from urllib.request import Request,urlopen
        import json,sqlite3,subprocess
        from npc_store import encoded
        from project_data_service.filex_cas_transport import FilexCASTransport
        from project_data_service.http_server import Handler
        from project_data_service.single_target_delete import SingleTargetDelete,NPC_DESIGN_VARIANT_CAPABILITY,PATH
        from project_data_service.workflow_delete_claim import PrivatePlannerClaim
        from project_data_service.workflow_file_delete import NPC_DESIGN_VARIANT_ROOT,storage_provider
        first=bind('a',{'kind':'original','intent':'이름: 명선'})
        art={'image':image(100,False),'cutout':image(100)}
        owner=first['npcId']
        fixture.DesignTest.write(self,first,art)
        source={'id':'cutout-'+'a'*64,'sha256':art['cutout']['sha256']}
        selected={'id':'variant-'+'b'*64,'sha256':image(68)['sha256']}
        fixture.DesignTest.write(self,bind('b',{'kind':'variant','intent':'다른 옷','npcId':owner,'source':source}),
                                 {'image':image(68)})
        db=(self.root/'variant-planner.sqlite').resolve()
        target={'root':VARIANT_DELETE_ROOT,'path':owner+'/'+selected['id'],'kind':'directory'}
        self.assertEqual(VARIANT_DELETE_ROOT,NPC_DESIGN_VARIANT_ROOT)
        js="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {openOfficialInbox} from './request-service/official-inbox.mjs';
const [db,inbox,owner,pinValue,targetValue]=process.argv.slice(1),pin=JSON.parse(pinValue),target=JSON.parse(targetValue);
const rs=openOfficialInbox(inbox,{}),store=new PlannerStore(db);
for(const [requestType,payload] of [
 ['file.delete',{schemaVersion:'ngs.file-delete.v1',projectId:'binari',target,expected:{sha256:pin.sha256}}],
 ['npc.design.generate',{schemaVersion:'ngs.npc-design-generate',projectId:'binari',kind:'variant',npcId:owner,source:pin,intent:'다른 버전'}],
]){
 const ack=rs.register({sourceId:'local',requestType,idempotencyKey:'fixture-'+requestType,payload});
 const row=rs.workflowList({limit:8}).requests.find(x=>x.requestType===requestType);
 store.stage(row);store.acknowledge(row.officialRequestId);
 if(requestType!=='file.delete')continue;
 store.db.prepare("UPDATE workflow_tasks SET status='running',updated_at=? WHERE official_request_id=?")
  .run(row.registeredAt+1,row.officialRequestId);
 const taskId=store.db.prepare('SELECT task_id FROM workflow_tasks WHERE official_request_id=?').get(row.officialRequestId).task_id;
 const {officialRequestId,projectId,payloadSha256}=row;
 console.log(JSON.stringify({officialRequestId,projectId,payloadSha256,taskId,claimStamp:row.registeredAt+1}));
}
store.close();"""
        cmd=subprocess.run(['node','--input-type=module','-e',js,str(db),str(self.root/'inbox'),owner,json.dumps(selected),
              json.dumps(target)],cwd=Path(__file__).resolve().parents[1],capture_output=True)
        self.assertEqual(cmd.returncode,0,cmd.stderr.decode())
        claim=json.loads(cmd.stdout);db.chmod(0o600);st=db.stat()
        planner=PrivatePlannerClaim(str(db),st.st_dev,st.st_ino);planner.file_save_handoff=True
        transport=lambda:FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                    'endpoint':self.origin,'tokenFile':str(self.secret/'npc'/'writer_token'),'writerScope':'npc'})
        def ready():
            with transport() as channel:return channel.capabilities()['workflowPinnedNpcDesignVariantDelete']
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.single_target_delete=SingleTargetDelete({VARIANT_DELETE_ROOT:storage_provider(planner,transport,ready,root=VARIANT_DELETE_ROOT)},
                              dedicated=(VARIANT_DELETE_ROOT,),planner=planner)
        thread=Thread(target=app.serve_forever,daemon=True);thread.start()
        def stop():app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop)
        def pds(path,body=None,status=200):
            q=Request(f'http://127.0.0.1:{app.server_port}'+path,data=encoded(body) if body else None,
                      headers={'Content-Type':'application/json'})
            try:r=urlopen(q,timeout=8)
            except HTTPError as exc:r=exc
            with r:
                result=json.load(r)
                self.assertEqual(r.status,status,result)
                return result
        self.assertEqual(pds(NPC_DESIGN_VARIANT_CAPABILITY)['roots'],[VARIANT_DELETE_ROOT])
        packet={'claim':claim,'target':target}
        self.assertEqual(pds(PATH,packet,409)['error'],'STORAGE_DELETE_STALE_TARGET')
        self.assertTrue(self.store.safe(owner+'/'+slot(selected['id'])).is_file())
        with sqlite3.connect(db) as sql:
            sql.execute("UPDATE workflow_tasks SET status='completed' WHERE task_key='npc_design_generate'")
        # A source is still in use when the generated raw image awaits alpha publication.
        self.assertEqual(pds(PATH,packet,409)['error'],'STORAGE_DELETE_STALE_TARGET')
        child=bind('c',{'kind':'variant','intent':'게시된 후속 변형','npcId':owner,'source':selected})
        child_art=image(79)
        fixture.DesignTest.write(self,child,{'image':child_art})
        with sqlite3.connect(db) as sql:
            sql.execute("UPDATE workflow_tasks SET status='completed' WHERE task_key='npc_design_remove_background'")
        reply=pds(PATH,packet)
        self.assertEqual(reply['operationId'],claim['taskId'])
        self.assertTrue(reply['targetAbsent'])
        self.assertFalse(self.store.safe(owner+'/'+slot(selected['id'])).exists())
        self.assertTrue(self.store.safe(owner+'/'+slot('variant-'+'c'*64)).is_file())
        doc=self.store.documents_unlocked()[owner+'/design/metadata.json']
        self.assertEqual(doc['variants'][-1]['source'],selected)
        self.assertEqual(doc['archivedSources'],{selected['id']:selected['sha256']})
