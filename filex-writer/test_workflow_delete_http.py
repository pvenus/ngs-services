import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import HTTPError

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'data-service'))
from project_data_service.filex_npc_files import encode
from project_data_service.filex_npc_store import FilexNPCStore
from project_data_service.filex_npc_authority import FilexCurrentNPC
from project_data_service.pds_owned_transport import OwnedNPCTransport
from project_data_service.http_server import Handler as PDSHandler
from project_data_service.workflow_delete import WorkflowDelete, PATH
from fenced_store import FencedOwnedNPCStore
from npc_store import encoded, digest
from server import handler, Conflict
from ownership_plan import plan as owner_plan

class Tests(unittest.TestCase):
    def start(self, h):
        server=ThreadingHTTPServer(('127.0.0.1',0),h)
        t=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);t.start()
        self.addCleanup(server.server_close);self.addCleanup(t.join);self.addCleanup(server.shutdown)
        return server,'http://127.0.0.1:'+str(server.server_port)

    def setUp(self, owner='npc.test'):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        d=Path(t.name).resolve(); root=d/'files';root.mkdir()
        doc={'projectId':'ProjectBS','characters':[{'id':owner},{'id':'npc.other'}]}
        files=encode(doc); files['metadata.json']['_pdsCurrent']={'revision':1,'documentHash':digest(doc)}
        for n,v in files.items():
            p=root/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(encoded(v))
        for name in (owner,'npc.other'):
            (root/name/'.owned-assets.json').write_bytes(encoded(owner_plan(name,{'metadata.json':files[name+'/metadata.json']})))
        (root/owner/'nested/empty').mkdir(parents=True)
        self.writer=FencedOwnedNPCStore(root); self.original_token='a'*32
        self.g=self.writer.bootstrap(owner,self.writer.snapshot()['sourceVersion'])['generationId']
        self.other=self.writer.bootstrap('npc.other',self.writer.snapshot()['sourceVersion'])['generationId']
        self.legacy=self.writer.admit(owner,self.g,'old.lane')
        self.other_guard=self.writer.admit('npc.other',self.other,'unrelated')
        writer,url=self.start(handler(self.writer,self.original_token,workflow_delete=True));self.writer_url=url
        token=d/'writer-token';token.write_text(self.original_token);token.chmod(0o600)
        cfg={'schemaVersion':'pds-filex-cas.v1','projectId':'binari','scope':'npc','enabled':True,
             'endpoint':url,'tokenFile':str(token)}
        pds,self.base=self.start(PDSHandler);self.pds=pds;self.running=True
        self.source=FilexCurrentNPC(FilexNPCStore(lambda:OwnedNPCTransport(cfg)))
        self.b={'officialRequestId':'official.1','taskId':'workflow.delete.1','projectId':'binari','npcId':owner,
                'generationId':self.g,'expectedSourceVersion':self.writer.snapshot()['sourceVersion'],
                'expectedRevision':1,'payloadSha256':'c'*64}
        self.claim={'fixtureClaim':'recognized'}
        self.verifications=[]
        def verify(claim):
            self.verifications.append(claim)
            return dict(self.b) if self.running and claim==self.claim else None
        self.pds.workflow_delete=WorkflowDelete(self.source,verify)

    def post(self, body=None, path=PATH, headers=None, base=None):
        if body is None:body={'binding':self.b,'claim':self.claim}
        q=Request((base or self.base)+path,data=encoded(body),
                  headers={'Content-Type':'application/json',**(headers or {})})
        try:r=urlopen(q,timeout=3)
        except HTTPError as e:r=e
        with r:return r.code,json.load(r)

    def test_retired_replacement_route_never_modifies_existing_files(self):
        before=self.writer.owner_files('npc.test')
        self.assertEqual(self.post(),(410,{'error':'NPC_PLANNING_WORKFLOW_RETIRED'}))
        self.assertEqual(self.writer.owner_files('npc.test'),before)
        self.assertEqual(self.writer.state('npc.test')['state'],'active')
        self.assertEqual(self.post(headers={'Origin':'http://127.0.0.1'})[0],403)
