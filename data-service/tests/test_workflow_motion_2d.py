"""Exercise the actual PDS claim route and live-role Filex HTTP batch."""
import base64
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib

from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.filex_read import canonical, digest
from project_data_service.http_server import Handler
from unittest.mock import patch
from project_data_service.motion_presets import MotionPresets, PREFIX
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service import workflow_motion_2d as m

ROOT=Path(__file__).resolve().parents[2]
OID='request.official.'+'a'*64
LABEL='걷기 2D'
SOURCE='walk'
TARGET='walk-stylized-2d'


def png(rgb,width=1,height=1):
    def part(tag,value):
        return struct.pack('!I',len(value))+tag+value+struct.pack('!I',zlib.crc32(tag+value))
    return m.PNG+part(b'IHDR',struct.pack('!IIBBBBB',width,height,8,2,0,0,0))+part(
        b'IDAT',zlib.compress((b'\0'+rgb*width)*height))+part(b'IEND',b'')


def asset(raw):
    return {'base64':base64.b64encode(raw).decode(),'sha256':m.sha(raw)}


class MotionHttp(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        outlines=self.root/'filex';outlines.mkdir()
        token=self.root/'test-token';token.write_text('fixture-only'*4+'\n');token.chmod(0o600)
        script='''from server import handler,ThreadingHTTPServer
from motion_store import MotionStore
import pathlib,sys
s=ThreadingHTTPServer(('127.0.0.1',0),handler(MotionStore(sys.argv[1]),pathlib.Path(sys.argv[2]).read_text().strip()))
print(s.server_port,flush=True)
s.serve_forever()
'''
        proc=subprocess.Popen([sys.executable,'-B','-c',script,str(outlines),str(token)],
                  cwd=ROOT/'filex-writer',stdout=subprocess.PIPE,text=True)
        def close():
            proc.terminate()
            proc.wait(timeout=5)
            proc.stdout.close()
        self.addCleanup(close)
        port=int(proc.stdout.readline())
        config={'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,'tokenFile':str(token),
                'endpoint':f'http://127.0.0.1:{port}'}
        self.motion=MotionPresets(lambda:FilexCASTransport(config))
        self.pdu={'schemaVersion':m.SCHEMA,'projectId':'binari','sourcePresetId':SOURCE,'variantPresetId':TARGET,'label':LABEL}
        self.hash=digest(self.pdu)
        self.db=self.root/'planner.sqlite'
        self.record('''CREATE TABLE workflow_runs(official_request_id TEXT PRIMARY KEY,project_id TEXT,request_type TEXT,
            schema_version TEXT,payload TEXT,payload_sha256 TEXT,state TEXT,reason TEXT,registered_at INTEGER)''')
        self.record('''CREATE TABLE workflow_tasks(task_id TEXT PRIMARY KEY,official_request_id TEXT,task_key TEXT,
            task_type TEXT,worker_type TEXT,task_input TEXT,depends_on_task_id TEXT,status TEXT,result_ref TEXT,updated_at INTEGER)''')
        self.db.chmod(0o600)
        self.record('INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?)',
                    (OID,'binari',m.REQUEST,m.SCHEMA,canonical(self.pdu).decode(),self.hash,'planned',None,1000))
        for k in m.TASKS:
            kind,worker=m.type_for(k)
            self.record('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?)',(m.task_id(OID,k),OID,k,kind,worker,
                canonical(m.expected_input(self.pdu,OID,k)).decode(),m.expected_parent(OID,k),'pending',None,1001))
        self.original={}
        fmt=b'\0\0\0\x18ftypmp42'
        for i,d in enumerate(m.DIRECTIONS):
            self.original[d]=fmt+b'source:'+d.encode()
        self.clip={d:fmt+b'2d:'+d.encode() for d in m.DIRECTIONS}
        self.source={'schemaVersion':'ngs.motion-preset.v1','presetId':SOURCE,'posePreset':'idle','label':'원본 3D',
            'policy':{'motionInstruction':'One stride','framingPolicy':{'schemaVersion':'ngs.animation-motion-safe-frame.v1',
                'maxHeightRatio':.8,'maxWidthRatio':.8,'offsetY':0,'allowUpscale':False},
                'equipmentPolicy':{'heldItems':'','weaponState':'','excludedItems':[]}},
            'directions':[{'direction':d,'assetId':m.sha(raw)+'.mp4','sha256':m.sha(raw),'bytes':len(raw),
                          'frameCount':3,'fps':6,'cycleCount':1,'durationSeconds':.5}
                          for d,raw in self.original.items()]}
        self.seed(self.source,'source-001',self.original)
        self.source_file=outlines/'presets'/f'{SOURCE}.json'
        self.source_bytes=self.source_file.read_bytes()
        s=self.db.stat()
        self.media={'frames':3,'fps':6,'duration':.5,'width':1,'height':1}
        service=m.WorkflowMotion2D(self.motion,PrivatePlannerClaim(str(self.db),s.st_dev,s.st_ino),
                                    self.root/'temp-stage',lambda p:self.media)
        class QuietHandler(Handler):
            # Only this isolated historical fixture binds the removed handler;
            # the actual service registry no longer exposes it.
            def do_GET(self):
                if self.path in m.ROUTES:return m.serve(self)
                return super().do_GET()
            def do_POST(self):
                if self.path in m.ROUTES:return m.serve(self)
                return super().do_POST()
            def log_message(self,*_):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),QuietHandler)
        server.workflow_motion_2d=service
        thread=threading.Thread(target=server.serve_forever,args=(.01,),daemon=True);thread.start()
        self.port=server.server_port
        self.service=service
        def shut():
            server.shutdown();thread.join(timeout=5);server.server_close()
        self.addCleanup(shut)

    def seed(self,preset,rid,raw,expected=None):
        self.motion.register({'requestId':rid,'expectedHash':expected,'preset':preset,
             'assets':{m.sha(v)+'.mp4':base64.b64encode(v).decode() for v in raw.values()}})

    def record(self,query,args=()):
        with sqlite3.connect(self.db) as c:c.execute(query,args)

    def state(self,k,status,result=None):
        self.record('UPDATE workflow_tasks SET status=?,result_ref=? WHERE task_key=?',(status,result,k))

    def claim(self,k):
        return {'officialRequestId':OID,'taskId':m.task_id(OID,k),'projectId':'binari',
                 'payloadSha256':self.hash,'claimStamp':1001}

    def request(self,body=None,*,read=False,headers=None,status=200,path=None):
        c=HTTPConnection('127.0.0.1',self.port,timeout=12)
        try:
            raw=body if body is None or type(body) is bytes else canonical(body)
            c.request('GET' if body is None else 'POST',path or m.PATH+('/read' if read else ''),body=raw,
                      headers={'Content-Type':'application/octet-stream' if type(body) is bytes else 'application/json',**(headers or {})})
            reply=c.getresponse();data=reply.read()
            self.assertEqual(reply.status,status,data[:512])
            if reply.getheader('Content-Type')=='application/octet-stream':
                self.assertEqual(int(reply.getheader('Content-Length')),len(data))
                return data
            return json.loads(data)
        finally:
            c.close()

    def initialize(self):
        self.state(m.IMAGE,'running')
        self.assertEqual(self.request({'claim':self.claim(m.IMAGE)},read=True),{'sourcePresetHash':digest(self.source)})
        image=png(b'\xff\0\0')
        reply=self.request({'claim':self.claim(m.IMAGE),'artifact':asset(image)})
        self.assertEqual(reply,{'ok':True,'resultRef':'motion.2d.image.'+m.sha(image)})
        self.state(m.IMAGE,'completed',reply['resultRef'])
        return image

    def upload_payload(self,claim,frames,records=None):
        if records is None:
            records=[{'bytes':len(x),'sha256':m.sha(x)} for x in frames]
        return m.framing(canonical({'claim':claim,'frames':records}))+b''.join(frames)

    def stage_frames(self,d,image=None):
        key=m.frames_key(d);self.state(key,'running')
        claim=self.claim(key)
        if image:
            read=self.request({'claim':claim},read=True)
            self.assertEqual(set(read),{'direction','sourcePresetHash','reference','image'})
            self.assertEqual(read['direction'],d)
            self.assertEqual(read['sourcePresetHash'],digest(self.source))
            self.assertEqual(base64.b64decode(read['reference']['base64']),self.original[d])
            self.assertEqual(read['image'],{**asset(image),'bytes':len(image)})
        frames=[png(bytes((i,2,3))) for i in range(3)]
        binary=self.upload_payload(claim,frames)
        ref=self.request(binary,path=m.FRAMES)
        self.assertEqual(ref,self.request(binary,path=m.FRAMES))
        records=[{'bytes':len(x),'sha256':m.sha(x)} for x in frames]
        meta={'direction':d,'sourcePresetHash':digest(self.source),'width':1,'height':1,'frames':records}
        self.assertEqual(ref,{'ok':True,'resultRef':'motion.2d.frames.'+d+'.'+digest(meta)})
        self.state(key,'completed',ref['resultRef'])
        enc=m.encode_key(d);self.state(enc,'running')
        response=self.request({'claim':self.claim(enc)},path=m.FRAME_READ)
        size=struct.unpack_from('!I',response)[0]
        self.assertEqual(json.loads(response[4:4+size]),{**meta,'fps':6})
        self.assertEqual(response[4+size:],b''.join(frames))

    def clips(self,*,omit=None):
        image=self.initialize()
        for d in m.DIRECTIONS:
            if d==omit:continue
            self.stage_frames(d,image)
            key=m.encode_key(d)
            ref=self.request({'claim':self.claim(key),'artifact':asset(self.clip[d])})['resultRef']
            self.assertEqual(ref,'motion.2d.clip.'+d+'.'+m.sha(self.clip[d]))
            self.state(key,'completed',ref)

    def test_actual_http_single_image_eight_frame_packets_and_clips_atomic_distinct_publication_and_replay(self):
        self.assertEqual(self.request(),{'enabled':True,'schemaVersion':'workflow.motion-preset-convert-2d.v1'})
        self.assertEqual(self.request(path=m.FRAMES),{'enabled':True,'schemaVersion':'workflow.motion-preset-convert-2d.frames.v1'})
        self.clips()
        self.assertEqual(len(self.motion.list()['presets']),1)
        self.state(m.FINAL,'running')
        body={'claim':self.claim(m.FINAL),'artifact':{}}
        result=self.request(body)
        self.assertEqual(self.request(body),result)
        found={x['presetId']:x for x in self.motion.list()['presets']}
        self.assertEqual(set(found),{SOURCE,TARGET})
        new=found[TARGET]
        self.assertEqual(result['resultRef'],'motion.2d.published.'+new['presetHash'])
        self.assertEqual(new['variant'],{'kind':'2d','sourcePresetId':SOURCE,'sourcePresetHash':digest(self.source)})
        self.assertEqual(new['label'],LABEL)
        self.assertEqual(self.source_file.read_bytes(),self.source_bytes)
        for row in new['directions']:
            d=row['direction']
            self.assertEqual((row['frameCount'],row['fps'],row['cycleCount'],row['durationSeconds']),(3,6,1,.5))
            self.assertEqual(base64.b64decode(self.motion.get(TARGET,d)['base64']),self.clip[d])
            self.assertEqual(base64.b64decode(self.motion.get(SOURCE,d)['base64']),self.original[d])
        with self.motion.factory() as t:
            rec=t.receipt(OID)
            self.assertEqual(rec['hashes'],{PREFIX+'presets/'+TARGET+'.json':new['presetHash']})
        with self.assertRaisesRegex(ValueError,'MOTION_PRESET_VARIANT_WORKFLOW_REQUIRED'):
            self.seed({**self.source,'presetId':TARGET},'unsafe-002',self.original,expected=new['presetHash'])

    def test_fixed_startup_discovers_existing_ports_only(self):
        fixture=self.root/'motion-config.json'
        fixture.write_bytes(canonical({'projectId':'binari','schemaVersion':'pds-filex-cas.v1',
              'enabled':True,'endpoint':'http://127.0.0.1:8096','tokenFile':str(self.root/'test-token')}))
        fixture.chmod(0o600)
        probe=self.root/'ffprobe'
        probe.write_text('not executed by startup')
        probe.chmod(0o500)
        args=(self.service.verifier,self.root,'127.0.0.1')
        with patch.object(m,'scope_config',return_value=json.loads(fixture.read_bytes())),patch.object(m,'FFPROBE',probe):
            self.assertIsInstance(m.configured(*args,'auto'),m.WorkflowMotion2D)
            self.assertIsNone(m.configured(*args,'0'))
            self.assertIsNone(m.configured(None,self.root,'127.0.0.1','auto'))
            self.assertIsNone(m.configured(self.service.verifier,self.root,'0.0.0.0','auto'))
            probe.chmod(0o522)
            self.assertIsNone(m.configured(*args,'auto'))
            with self.assertRaisesRegex(ValueError,'MOTION_2D_EXISTING_PORTS_UNAVAILABLE'):
                m.configured(*args,'1')
        self.assertFalse((self.root/'workflow-motion-convert-2d').exists())

    def test_source_change_in_filex_batch_window_rejects_with_neither_variant_nor_receipt(self):
        self.clips()
        self.state(m.FINAL,'running')
        body={'claim':self.claim(m.FINAL),'artifact':{}}
        original_factory=self.motion.factory
        moved=False
        class Interleaved:
            def __enter__(outer):
                outer.writer=original_factory().__enter__()
                return outer
            def __exit__(outer,*args):
                return outer.writer.__exit__(*args)
            def __getattr__(outer,name):
                return getattr(outer.writer,name)
            def call(outer,method,path,body=None,**kwargs):
                nonlocal moved
                if method=='POST' and path=='/v1/batch' and body['requestId']==OID and not moved:
                    moved=True
                    competing=MotionPresets(original_factory)
                    competing.register({'requestId':'competing-1','expectedHash':digest(self.source),
                       'preset':{**self.source,'label':'changed during CAS'},'assets':
                       {m.sha(v)+'.mp4':base64.b64encode(v).decode() for v in self.original.values()}})
                return outer.writer.call(method,path,body,**kwargs)
        self.motion.factory=Interleaved
        self.request(body,status=409)
        self.assertTrue(moved)
        self.assertEqual([x['presetId'] for x in self.motion.list()['presets']],[SOURCE])
        with original_factory() as t:self.assertIsNone(t.receipt(OID))

    def final_upload_interleaving(self,mutate,expected_status):
        self.clips()
        self.state(m.FINAL,'running')
        original_factory=self.motion.factory
        blocked=threading.Event()
        resume=threading.Event()
        self.addCleanup(resume.set)
        cas_timeouts=[]
        class SlowTransfer:
            def __enter__(outer):
                outer.writer=original_factory().__enter__()
                return outer
            def __exit__(outer,*args):
                return outer.writer.__exit__(*args)
            def __getattr__(outer,name):
                return getattr(outer.writer,name)
            def call(outer,method,path,body=None,**kwargs):
                if method=='POST' and path=='/v1/asset' and not blocked.is_set():
                    blocked.set()
                    if not resume.wait(3):
                        raise RuntimeError('fixture transfer was not resumed')
                if method=='POST' and path=='/v1/batch':
                    cas_timeouts.append(kwargs.get('timeout'))
                return outer.writer.call(method,path,body,**kwargs)
        self.motion.factory=SlowTransfer
        body={'claim':self.claim(m.FINAL),'artifact':{}}
        with ThreadPoolExecutor(max_workers=1) as child:
            pending=child.submit(self.request,body,status=expected_status)
            try:
                self.assertTrue(blocked.wait(2))
                # The transfer cannot continue until AFTER an independent
                # rollback-journal writer has completed a real commit.
                with sqlite3.connect(self.db,timeout=.2) as other:
                    other.execute('BEGIN IMMEDIATE')
                    mutate(other)
                self.assertFalse(pending.done())
            finally:
                resume.set()
            return pending.result(timeout=5),cas_timeouts

    def test_slow_filex_upload_does_not_hold_planner_reader(self):
        unrelated='request.official.'+'b'*64
        self.record('INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?)',
          (unrelated,'binari','unrelated','example.v1','{}','1'*64,'planned',None,1000))
        result,timeouts=self.final_upload_interleaving(lambda db:db.execute(
          "UPDATE workflow_runs SET state='completed' WHERE official_request_id=?",(unrelated,)),200)
        self.assertTrue(result['ok'])
        self.assertEqual(timeouts,[1.5])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT state FROM workflow_runs WHERE official_request_id=?',
                                         (unrelated,)).fetchone(),('completed',))

    def test_finalizer_claim_lost_during_upload_never_reaches_filex_cas(self):
        result,timeouts=self.final_upload_interleaving(lambda db:db.execute(
          "UPDATE workflow_tasks SET updated_at=updated_at+1 WHERE task_key=?",(m.FINAL,)),409)
        self.assertEqual(result,{'error':'MOTION_2D_OUTCOME_UNCONFIRMED'})
        self.assertEqual(timeouts,[])
        self.assertEqual([p['presetId'] for p in self.motion.list()['presets']],[SOURCE])
        with self.motion.factory() as t:
            self.assertIsNone(t.receipt(OID))

    def test_stale_clip_during_slow_probe_never_commits_local_intermediate(self):
        self.initialize()
        self.stage_frames('ne')
        k=m.encode_key('ne')
        def lost_during_decoding(_):
            with sqlite3.connect(self.db,timeout=.2) as other:
                other.execute('UPDATE workflow_tasks SET updated_at=updated_at+1 WHERE task_key=?',(k,))
            return self.media
        self.service.probe=lost_during_decoding
        self.request({'claim':self.claim(k),'artifact':asset(self.clip['ne'])},status=422)
        self.assertFalse((self.root/'temp-stage'/OID/'ne.mp4').exists())
        self.assertEqual([p['presetId'] for p in self.motion.list()['presets']],[SOURCE])

    def test_binary_frame_handoff_denies_foreign_stale_geometry_tamper_and_old_dispatch(self):
        self.initialize()
        k=m.frames_key('w'); enc=m.encode_key('w')
        self.state(k,'running')
        claim=self.claim(k)
        good=[png(bytes((i,2,3))) for i in range(3)]
        packet=self.upload_payload(claim,good)
        self.request(packet,path=m.FRAMES,headers={'Origin':'http://foreign.invalid'},status=403)
        self.request(packet,path=m.FRAMES,headers={'Content-Encoding':'gzip'},status=403)
        self.request({'claim':claim,'artifact':asset(self.clip['w'])},status=422)
        self.request(packet,path=m.FRAMES+'/no',status=405)
        self.request(packet+b'x',path=m.FRAMES,status=422)
        self.request(self.upload_payload({**claim,'claimStamp':1000},good),path=m.FRAMES,status=422)
        self.request(self.upload_payload(claim,good[:-1]),path=m.FRAMES,status=422)
        self.request(self.upload_payload(claim,[*good[:-1],png(b'\1\2\3',2)]),path=m.FRAMES,status=422)
        self.request(packet[:-1]+bytes([packet[-1]^1]),path=m.FRAMES,status=422)
        self.assertFalse((self.root/'temp-stage'/OID/'w.frames').exists())
        self.state(enc,'running')
        self.request({'claim':self.claim(enc)},path=m.FRAME_READ,status=422)
        self.request(self.upload_payload(self.claim(enc),good),path=m.FRAMES,status=422)
        ref=self.request(packet,path=m.FRAMES)['resultRef']
        self.request(self.upload_payload(claim,list(reversed(good))),path=m.FRAMES,status=422)
        self.state(k,'completed',ref.rsplit('.',1)[0]+'.'+'f'*64)
        self.request({'claim':self.claim(enc)},path=m.FRAME_READ,status=422)
        self.state(k,'completed',ref)
        self.request({'claim':self.claim(enc)},path=m.FRAME_READ)
        self.media={**self.media,'width':2}
        self.request({'claim':self.claim(enc),'artifact':asset(self.clip['w'])},status=422)
        self.assertFalse((self.root/'temp-stage'/OID/'w.mp4').exists())
        # A historical in-flight combined clip is not executable on this
        # release even if its old row/claim is otherwise plausible.
        old='motion_2d_e'
        inp={'sourcePresetId':SOURCE,'variantPresetId':TARGET,'direction':'e'}
        self.record('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?)',
            (m.task_id(OID,old),OID,old,m.REQUEST+'.clip','animation',
             canonical(inp).decode(),m.task_id(OID,m.IMAGE),'running',None,1001))
        self.request({'claim':self.claim(old)},read=True,status=422)

    def test_stalled_binary_upload_does_not_hold_sqlite_or_other_direction_and_stale_cannot_commit(self):
        self.initialize()
        slow=m.frames_key('n'); other=m.frames_key('ne')
        self.state(slow,'running');self.state(other,'running')
        frames=[png(bytes((i,2,3))) for i in range(3)]
        raw=self.upload_payload(self.claim(slow),frames)
        conn=HTTPConnection('127.0.0.1',self.port,timeout=8)
        self.addCleanup(conn.close)
        conn.putrequest('POST',m.FRAMES)
        conn.putheader('Content-Length',str(len(raw)))
        conn.putheader('Content-Type','application/octet-stream')
        conn.endheaders()
        conn.send(raw[:-len(frames[-1])])
        folder=self.root/'temp-stage'/OID
        deadline=time.monotonic()+4
        while not list(folder.glob('.frames-*')) and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertTrue(list(folder.glob('.frames-*')))
        with sqlite3.connect(self.db,timeout=.2) as writer:
            writer.execute('UPDATE workflow_tasks SET updated_at=updated_at+1 WHERE task_key=?',(slow,))
        # Per-direction locks, not the request-wide lock: NE can commit while
        # N is still waiting on its binary body.
        result=self.request(self.upload_payload(self.claim(other),frames),path=m.FRAMES)
        self.assertTrue(result['resultRef'].startswith('motion.2d.frames.ne.'))
        conn.send(raw[-len(frames[-1]):])
        r=conn.getresponse()
        self.assertEqual(r.status,422)
        self.assertEqual(json.loads(r.read()),{'error':'MOTION_2D_REJECTED'})
        self.assertFalse((folder/'n.frames').exists())
        self.assertTrue((folder/'ne.frames').exists())
        self.assertEqual(list(folder.glob('.frames-*')),[])

    def test_binary_frame_limits_are_independent_of_header_and_require_exact_counts(self):
        row={'bytes':m.MAX_FRAME,'sha256':'a'*64}
        self.assertEqual(m.frame_sizes([row]*8,8),m.MAX_PACK)
        self.assertEqual(m.frame_sizes([{**row,'bytes':1}]*1000,1000),1000)
        for rows,count in (([row]*9,9),([row]*2,3),([{**row,'bytes':True}]*2,2),
                           ([{**row,'bytes':m.MAX_FRAME+1}]*2,2),(list([row]*1001),1001)):
            with self.assertRaises(m.Rejected):
                m.frame_sizes(rows,count)

    def test_only_output_is_bounded_to_eight_mib(self):
        data=b'x'*(8*1024*1024)
        self.assertEqual(m.artifact_bytes(asset(data),m.MAX_OUTPUT),data)
        with self.assertRaisesRegex(ValueError,'MOTION_2D_REJECTED'):
            m.artifact_bytes(asset(data+b'x'),m.MAX_OUTPUT)
        self.assertEqual(m.MAX_REFERENCE,64*1024*1024)

    def test_reject_stale_claim_foreign_origin_bad_png_and_conflicting_result(self):
        self.state(m.IMAGE,'running')
        claim=self.claim(m.IMAGE)
        self.request({'claim':{**claim,'claimStamp':1000}},read=True,status=422)
        self.request({'claim':claim},read=True,headers={'Origin':'http://example.invalid'},status=403)
        self.request({'claim':claim},read=True)
        self.request({'claim':claim,'artifact':asset(b'spoof bytes')},status=422)
        item=asset(png(b'\1\2\3'))
        self.request({'claim':claim,'artifact':item})
        self.request({'claim':claim,'artifact':asset(png(b'\2\3\4'))},status=422)
        self.assertEqual(len(self.motion.list()['presets']),1)

    def test_reject_changed_timing_missing_or_tampered_dependency_without_catalog_change(self):
        self.clips(omit='nw')
        self.state(m.FINAL,'running')
        body={'claim':self.claim(m.FINAL),'artifact':{}}
        self.request(body,status=422)
        self.stage_frames('nw')
        key=m.encode_key('nw')
        art={'claim':self.claim(key),'artifact':asset(self.clip['nw'])}
        self.media={**self.media,'frames':2}
        self.request(art,status=422)
        self.media={**self.media,'frames':3}
        res=self.request(art)
        self.state(key,'completed',res['resultRef'])
        self.state(m.encode_key('w'),'completed','motion.2d.clip.w.'+'1'*64)
        self.request(body,status=422)
        self.assertEqual(len(self.motion.list()['presets']),1)

    def test_reject_source_change_after_basis_and_concurrent_existing_target(self):
        self.clips()
        self.state(m.FINAL,'running')
        body={'claim':self.claim(m.FINAL),'artifact':{}}
        foreign={**self.source,'presetId':TARGET,'label':'already occupied'}
        self.seed(foreign,'external-002',self.original)
        self.request(body,status=409)
        self.assertNotIn('variant',next(x for x in self.motion.list()['presets'] if x['presetId']==TARGET))
        switched={**self.source,'label':'changed 3D source'}
        self.seed(switched,'external-003',self.original,expected=digest(self.source))
        self.request(body,status=422)


class MediaProbe(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ffprobe') and shutil.which('ffmpeg'),'ffprobe/ffmpeg needed for real media metadata fixture')
    def test_real_mp4_timing_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/'valid.mp4'
            subprocess.run([shutil.which('ffmpeg'),'-v','error','-f','lavfi','-i','color=c=red:s=16x16:r=6',
                             '-frames:v','3','-c:v','mpeg4',str(file)],check=True,capture_output=True)
            meta=m.FFProbe(shutil.which('ffprobe'))(file)
            self.assertEqual(meta,{'frames':3,'fps':6.,'duration':.5,'width':16,'height':16})
            self.assertEqual(m.check_clip_timing(meta,{'frameCount':3,'fps':6,'durationSeconds':.5}),
                             {'width':16,'height':16})
