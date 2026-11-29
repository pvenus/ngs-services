import json
import sqlite3
from contextlib import contextmanager
from hashlib import sha256
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from unittest.mock import patch

from fenced_store import ScopedNPCStore
from npc_store import encoded,digest
from ownership_plan import plan
from test_scope_registry import UnifiedFixture
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.single_target_delete import SingleTargetDelete,PATH,NPC_PORTRAIT_GROUP_CAPABILITY
from project_data_service.workflow_file_delete import NPC_PORTRAIT_GROUP_ROOT,storage_provider

def aid(b):return sha256(b).hexdigest()+'.png'
def oid(ch):return 'request.official.'+ch*64

class PortraitDelete(UnifiedFixture):
    def setup_npc(self,reference=False):
        s=ScopedNPCStore(self.data/'npcs');owner='npc.fixture';folder=owner+'/'
        rep=b'representative';idle=b'idle';combat=b'combat';named=b'named';direction=b'direction';pixel=b'pixel'
        meta={'id':owner,'portraitSets':{'representative':{'portraitAssetId':aid(rep)},
                'idle':{'portraitAssetId':aid(idle)},'combat':{'portraitAssetId':aid(combat)}},
              'activePortraitId':aid(rep),'portraits':[{'assetId':aid(rep)},{'assetId':aid(idle)}],
              'namedPortraits':{'happy':{'assetId':aid(named),'name':'Happy','officialRequestId':oid('a')}},
              'portraitEightWay':{'named-happy':{'e':{'assetId':aid(direction),'sourceSha256':aid(named)[:-4],
                  'officialRequestId':oid('a'),'registeredAt':1}}},
              'portraitProduction':{'happy':{'center':{'pixel':{'assetId':aid(pixel),'sourceSha256':aid(named)[:-4],
                  'officialRequestId':oid('a'),'width':1,'height':1}}}},
              'poseViewKeys':['idle/portrait/n']}
        if reference:meta['outsideGroupReference']=aid(named)
        docs={'metadata.json':meta,'pose-views/idle/portrait/n.json':{'assetId':aid(direction)}}
        files={aid(x):x for x in (rep,idle,combat,named,direction,pixel)}
        manifest=plan(owner,docs)
        for path,b in docs.items():s.write(s.safe(folder+path),encoded(b))
        s.write(s.safe('metadata.json'),encoded({'characterOrder':[owner],'_pdsCurrent':{'revision':1}}))
        s.write(s.safe(s.state_path(owner)),encoded({'npcId':owner,'state':'active','generationId':'generation-fixture'}))
        for path,row in manifest['slots'].items():s.write(s.safe(folder+path),files[row['assetId']])
        s.write(s.safe(folder+'.owned-assets.json'),encoded(manifest))
        return s,owner,dict(rep=rep,idle=idle,combat=combat,named=named,direction=direction,pixel=pixel)

    def test_real_worker_claim_route_and_named_backup_then_standard_portrait_delete(self):
        s,owner,raw=self.setup_npc()
        route='/v1/scopes/npc/storage/delete-target'
        db=sqlite3.connect(':memory:',check_same_thread=False);db.row_factory=sqlite3.Row
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE workflow_runs(official_request_id,project_id,request_type,schema_version,state,reason,payload,payload_sha256,registered_at);
            CREATE TABLE workflow_tasks(official_request_id,task_id,task_key,task_type,worker_type,depends_on_task_id,task_input,status,result_ref,updated_at,retry_count DEFAULT 0,retry_limit DEFAULT 3);
        """)
        class Planner:
            @contextmanager
            def snapshot(self):yield db
        def transport():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'npc'/'writer_token'),'writerScope':'npc'})
        def ready():
            with transport() as tx:return tx.capabilities()['workflowPinnedNpcPortraitGroupDeleteV1']
        pds=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        pds.single_target_delete=SingleTargetDelete({NPC_PORTRAIT_GROUP_ROOT:storage_provider(Planner(),transport,ready,root=NPC_PORTRAIT_GROUP_ROOT)},dedicated=(NPC_PORTRAIT_GROUP_ROOT,))
        thread=Thread(target=pds.serve_forever,daemon=True);thread.start()
        def stop():pds.shutdown();pds.server_close();thread.join()
        self.addCleanup(stop)
        def formal(ch,sourceId,sourceSha256):
            op=oid(ch);tid='workflow.task.'+digest([op,'file_delete'])
            target={'root':NPC_PORTRAIT_GROUP_ROOT,'path':owner+'/'+sourceId,'kind':'directory'}
            expected={'sourceSha256':sourceSha256}
            body={'schemaVersion':'ngs.file-delete.v1','projectId':'binari','target':target,'expected':expected}
            db.execute('INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?)',(op,'binari','file.delete','ngs.file-delete.v1',
              'planned',None,encoded(body).decode(),digest(body),1))
            db.execute('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?,0,3)',(op,tid,'file_delete','file.delete','file',None,
              encoded({'target':target,'expected':expected}).decode(),'running',None,2));db.commit()
            return {'target':target,'claim':{'officialRequestId':op,'projectId':'binari','taskId':tid,'payloadSha256':digest(body),'claimStamp':2}}
        def request(path,body=None,status=200):
            q=Request(f'http://127.0.0.1:{pds.server_port}'+path,data=encoded(body) if body else None,headers={'Content-Type':'application/json'})
            try:r=urlopen(q)
            except HTTPError as e:r=e
            with r:self.assertEqual(r.status,status);return json.load(r)
        self.assertEqual(request(NPC_PORTRAIT_GROUP_CAPABILITY)['roots'],[NPC_PORTRAIT_GROUP_ROOT])
        blocked=formal('1','standard-representative',aid(raw['rep'])[:-4])
        self.assertEqual(request(PATH,blocked,403)['error'],'STORAGE_DELETE_CLAIM_DENIED')
        self.call(route,'npc',{'operationId':blocked['claim']['taskId'],'target':blocked['target'],
                              'expected':{'sourceSha256':aid(raw['rep'])[:-4]}},status=400)
        stale=formal('2','named-happy','f'*64)
        self.assertEqual(request(PATH,stale,409)['error'],'STORAGE_DELETE_STALE_TARGET')
        clean=formal('3','named-happy',aid(raw['named'])[:-4])
        db.execute('INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?)',(oid('4'),'binari','npc.portrait.eight-way','ngs.npc-portrait-eight-way.v1',
                  'planned',None,encoded({'npcId':owner,'sourceId':'named-happy'}).decode(),'x',1))
        db.execute('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?,0,3)',(oid('4'),'depends','eight','image','image',None,'{}','pending',None,2));db.commit()
        self.assertEqual(request(PATH,clean,403)['error'],'STORAGE_DELETE_CLAIM_DENIED')
        db.execute("UPDATE workflow_tasks SET status='completed' WHERE task_id='depends'");db.commit()
        result=request(PATH,clean)
        self.assertEqual(request(PATH,clean),result)
        archive=s.safe('.versions/portrait-group-'+result['recoveryId'])
        self.assertEqual((archive/'assets/portraits/happy/image.png').read_bytes(),raw['named'])
        self.assertEqual((archive/'assets/portraits/eight-way/named-happy/e.png').read_bytes(),raw['direction'])
        self.assertEqual((archive/'assets/portraits/production/happy/center/pixel.png').read_bytes(),raw['pixel'])
        self.assertFalse(s.safe(owner+'/assets/portraits/happy/image.png').exists())
        self.assertEqual(s.safe(owner+'/assets/pose-views/idle/portrait/n/image.png').read_bytes(),raw['direction'])
        for ch,pose in [('5','idle'),('6','combat')]:
            result=request(PATH,formal(ch,'standard-'+pose,aid(raw[pose])[:-4]))
            self.assertEqual(s.safe('.versions/portrait-group-'+result['recoveryId']+'/assets/portraits/'+pose+'/portrait.png').read_bytes(),raw[pose])
        meta=json.loads(s.safe(owner+'/metadata.json').read_bytes())
        self.assertEqual(set(meta['portraitSets']),{'representative'})
        self.assertEqual(meta['activePortraitId'],aid(raw['rep']))
        self.assertEqual(meta['portraits'],[{'assetId':aid(raw['rep'])}])
        self.assertEqual(meta['namedPortraits'],{})
        self.assertEqual(meta['portraitProduction'],{})
        self.assertEqual(meta['poseViewKeys'],[])

    def test_external_current_reference_prevents_mutation(self):
        s,owner,raw=self.setup_npc(reference=True)
        before=s.safe(owner+'/metadata.json').read_bytes()
        result=self.call('/v1/scopes/npc/storage/delete-target','npc',{'operationId':'workflow.task.'+'7'*64,
          'target':{'root':NPC_PORTRAIT_GROUP_ROOT,'path':owner+'/named-happy','kind':'directory'},
          'expected':{'sourceSha256':aid(raw['named'])[:-4]}},status=409)
        self.assertEqual(json.loads(result)['error'],'PINNED_DELETE_REJECTED_BEFORE_MOVE')
        self.assertEqual(s.safe(owner+'/metadata.json').read_bytes(),before)
        self.assertFalse(s.safe('.versions').exists())
