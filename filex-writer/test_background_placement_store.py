"""CAS, exact catalog provenance, and immutable map metadata tests."""
from copy import deepcopy
from http.server import ThreadingHTTPServer
import json
import os
import subprocess
from threading import Thread
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from background_layer_store import BASE, CATALOG, CATALOG_SCHEMA, asset_path, dump, load, sha, wire
from background_layer_store import placement_call as call, placement_receipt_path as receipt_path
from media_store import CinematicProjectStore
from server import Conflict
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_file_update import WorkflowFileUpdate
from test_scope_registry import UnifiedFixture


class BackgroundPlacementStore(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name)/'cinematics').mkdir();self.seed(CinematicProjectStore(Path(tmp.name).resolve()/'cinematics'))

    def seed(self, store):
        self.store = store
        self.detail_id = 'background.layers.'+'a'*64
        self.ground_id = 'background.layers.'+'b'*64
        self.detail_oid = 'request.official.'+'c'*64
        self.ground_oid = 'request.official.'+'d'*64
        def art(bid, key):
            data = b'\x89PNG\r\n\x1a\n' + struct.pack('>I4sII', 13, b'IHDR', 300, 200) + key.encode()
            checksum = sha(data)
            self.store.write(self.store.layout_path(asset_path(bid, checksum)), data)
            return {'id': key, 'sha256': checksum, 'bytes':len(data), 'width':300, 'height':200}
        ground_assets = [art(self.ground_id, k) for k in ('original', 'whole-ground')]
        detail_assets = [art(self.detail_id, k) for k in ('sky', 'distant-scenery', 'prop-sheet')]
        source = {'id': self.ground_id, 'revision': 3, 'officialRequestId': self.ground_oid, 'assets': ground_assets}
        detail = {'id': self.detail_id, 'revision': 1, 'officialRequestId': self.detail_oid, 'assets': detail_assets,
                  'depthGroup': 'detail-prop-sheet',
                  'placementAssets':[art(self.detail_id, k) for k in ('whole-ground','scene-props','left-foreground-props','right-foreground-props')],
                  'reference': {'bundleId': self.ground_id, 'officialRequestId': self.ground_oid,
                                'sha256': ground_assets[0]['sha256']}}
        self.detail = detail
        self.pin = {'revision': 1, 'officialRequestId': self.detail_oid}
        entries = {}
        for row in (source, detail):
            bid = row['id']
            dump(self.store, f'{BASE}/{bid}/source.json', row)
            entries[bid] = {'revision': row['revision'], 'officialRequestId': row['officialRequestId'], 'sha256': sha(wire(row))}
        dump(self.store, CATALOG, {'schemaVersion': CATALOG_SCHEMA, 'itemIds': list(entries), 'entries': entries})
        self.content = {'canvas': {'width': 2560, 'height': 1440}, 'assets': []}
        for i, (key, raw) in enumerate(zip(('sky', 'distant-scenery', 'whole-ground', 'scene-props',
                            'left-foreground-props', 'right-foreground-props'),
                            [*detail_assets[:2], *detail['placementAssets']])):
            self.content['assets'].append({'id': key, 'sourceBundleId': self.detail_id,
                                'sha256': raw['sha256'], 'x': i-3, 'y': i*50, 'scale': 100, 'visible': i != 1})

    def save(self, salt='e', expected=None, content=None):
        return call(self.store, 'metadata-update', {'bundleId': self.detail_id, 'expected': expected or self.pin,
                   'officialRequestId': 'request.official.'+salt*64, 'content': content or self.content})

    def test_cas_and_complete_receipts_without_image_changes(self):
        source_path = self.store.layout_path(f'{BASE}/{self.detail_id}/source.json')
        before = source_path.read_bytes()
        first = self.save()
        self.assertEqual(first['revision'], 2)
        self.assertEqual(first['source']['sha256'], sha(before))
        self.assertEqual(load(self.store, receipt_path(self.detail_id)), first)
        self.assertEqual(self.save(), first)
        with self.assertRaisesRegex(Conflict, 'FILE_UPDATE_REVISION_CONFLICT'):
            self.save('f')
        changed = deepcopy(self.content)
        changed['assets'].reverse()
        changed['assets'][0]['y'] = -99
        result = self.save('f', {k: first[k] for k in self.pin}, changed)
        self.assertEqual(result['revision'], 3)
        self.assertEqual(result['content'], changed)
        self.assertEqual(call(self.store, 'revision', {'bundleId': self.detail_id, 'revision': 2}), first)
        self.assertEqual(self.save(), first)
        self.assertEqual(load(self.store, receipt_path(self.detail_id)), result)
        self.assertEqual(source_path.read_bytes(), before)

    def test_partial_layout_forged_hash_bad_crop_and_unpublished_members_never_create_head(self):
        for edit in [lambda a: a.pop(), lambda a: a[0].update(sha256='f'*64),
                     lambda a: a[3].update(crop={'width':400}), lambda a: a[2].update(sourceBundleId=self.ground_id)]:
            changed = deepcopy(self.content)
            edit(changed['assets'])
            with self.assertRaisesRegex(ValueError, 'BACKGROUND_PLACEMENT_INVALID'):
                self.save(content=changed)
        self.assertIsNone(load(self.store, receipt_path(self.detail_id)))
        row = deepcopy(self.detail)
        row['assets'].pop(0)
        catalog = load(self.store, CATALOG)
        catalog['entries'][self.detail_id]['sha256'] = sha(wire(row))
        dump(self.store, f'{BASE}/{self.detail_id}/source.json', row)
        dump(self.store, CATALOG, catalog)
        with self.assertRaisesRegex(ValueError, 'BACKGROUND_PLACEMENT_INVALID'):
            self.save()

    def test_prop_band_does_not_accept_non_prop_or_height_outside_png(self):
        for index,band in ((0,{'start':0,'end':100}),(3,{'start':0,'end':201}),(3,{'start':10,'end':10}),(3,{'start':0,'end':100,'left':5,'right':301}),(3,{'start':0,'end':100,'left':5})):
            changed=deepcopy(self.content)
            changed['assets'][index]['heightBand']=band
            with self.assertRaisesRegex(ValueError,'BACKGROUND_PLACEMENT_INVALID'):
                self.save(content=changed)
        changed=deepcopy(self.content)
        changed['assets'][3]['heightBand']={'start':0,'end':200}
        self.assertEqual(self.save(content=changed)['content'],changed)

    def test_prop_rotation_rejects_invalid_angles_without_changing_live_record(self):
        content=deepcopy(self.content)
        content['assets'][3]['heightBand']={'start':0,'end':80,'angle':-180}
        saved=self.save(content=content)
        self.assertEqual(saved['content'],content)
        for angle in (-181,181,1.5,True,'20',None):
            candidate=deepcopy(content)
            candidate['assets'][3]['heightBand']['angle']=angle
            with self.assertRaisesRegex(ValueError,'BACKGROUND_PLACEMENT_INVALID'):
                self.save('f',{k:saved[k] for k in self.pin},candidate)
            self.assertEqual(load(self.store,receipt_path(self.detail_id)),saved)

    def test_interrupted_write_can_only_resume_exact_revision(self):
        first = self.save()
        self.store.layout_path(receipt_path(self.detail_id)).unlink()
        with self.assertRaisesRegex(FileNotFoundError, 'BACKGROUND_PLACEMENT_REVISION_NOT_FOUND'):
            call(self.store, 'revision', {'bundleId': self.detail_id, 'revision': 2})
        with self.assertRaisesRegex(Conflict, 'FILE_UPDATE_REVISION_CONFLICT'):
            self.save('f')
        self.assertEqual(self.save(), first)

class BackgroundPlacementWorkflow(UnifiedFixture):
    def test_real_official_inbox_planner_worker_pds_and_canonical_readback(self):
        BackgroundPlacementStore.seed(self, CinematicProjectStore(self.data/'cinematics'))
        repo = Path(__file__).resolve().parents[1]
        worker = Path(os.environ.get('PLACEMENT_TEST_WORKERS', repo.parent/'placement-workers'))
        db = self.root/'planner.sqlite'
        db.touch(mode=0o600)
        subprocess.check_call(["node","--input-type=module","-e",
            "import { PlannerStore } from './workflow-planner/planner.mjs'; new PlannerStore(process.argv[1]).close();",
            str(db)],cwd=repo)
        st = db.stat()
        planner = PrivatePlannerClaim(str(db), st.st_dev, st.st_ino)
        def factory():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        app = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.workflow_file_update = WorkflowFileUpdate(planner,writer_factory=factory)
        thread = Thread(target=app.serve_forever,daemon=True)
        thread.start()
        def stop():
            app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop)
        self.content['assets'][3]['heightBand']={'start':0,'end':200,'left':30,'right':250,'angle':-27}
        self.content['hillZones']={'left':[{'x':200,'y':600,'width':300,'height':100,'angle':-12}],
                                   'right':[{'x':1700,'y':600,'width':300,'height':100}]}
        payload = {'schemaVersion':'ngs.file-update.v1','projectId':'binari',
                   'target':{'root':'canonical-files/binari/background-layers','path':self.detail_id,'kind':'metadata'},
                   'expected': self.pin, 'content': self.content}
        script = r"""
import {PlannerStore,pollOnce} from './workflow-planner/planner.mjs';
import {openOfficialInbox} from './request-service/official-inbox.mjs';
import {fileUpdateRef} from './workflow-planner/file-update-envelope.mjs';
import assert from 'node:assert/strict';
const [db,inboxDb,url,workerPath,raw]=process.argv.slice(1), payload=JSON.parse(raw);
const {runManifestMutationFromPath}=await import(workerPath);
const inbox=openOfficialInbox(inboxDb);
const reg=inbox.register({sourceId:'local',requestType:'file.update',idempotencyKey:'placement-fixture',payload});
assert.equal(reg.status,'registered');
const store=new PlannerStore(db);
const rs={call:async(tool,v)=>{
 if(tool==='request_workflow_list')return inbox.workflowList(v);
 if(tool==='request_update_status')return inbox.updateStatus(v);
 throw Error(tool);
}};
const accepted=await pollOnce(store,rs);
assert.equal(accepted.pollError,false);
const task=store.db.prepare('SELECT task_id,worker_type FROM workflow_tasks WHERE official_request_id=?').get(reg.officialRequestId);
assert.equal(task?.worker_type,'file');
async function call(path, body){
 const r=await fetch(url+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 const data=await r.json();
 assert.equal(r.status,200,JSON.stringify(data));
 return data;
}
const result=await runManifestMutationFromPath({dbPath:db,officialRequestId:reg.officialRequestId,taskId:task.task_id,
 operation:'file.update',pds:{updateExactMetadata:claim=>call('',{claim})}});
assert.equal(result.state,'completed',JSON.stringify(result));
assert.equal(result.resultRef,fileUpdateRef(payload));
const receipt=await call('/result',{officialRequestId:reg.officialRequestId});
assert.deepEqual(receipt,{ok:true,resultRef:fileUpdateRef(payload)});
console.log(JSON.stringify(reg));
store.close();
"""
        registered=json.loads(subprocess.check_output(['node','--input-type=module','-e',script,
             str(db),str(self.root/'inbox.sqlite'),f'http://127.0.0.1:{app.server_port}/v1/storage/workflow-file-update',
             (worker/'workflow-production/file/cinematic-playback-worker.mjs').resolve().as_uri(),
             json.dumps(payload)],cwd=repo))
        receipt=json.loads(self.call('/v1/scopes/cinematics/workflow/background-placements/revision','media',
            {'bundleId':self.detail_id,'revision':2}))
        self.assertEqual(receipt['officialRequestId'],registered['officialRequestId'])
        self.assertEqual(receipt['content'],self.content)
        self.assertEqual(receipt, load(self.store, receipt_path(self.detail_id)))
        self.assertIsNone(load(self.store, receipt_path(self.detail_id, 2)))  # Current placement is latest-only.
        self.assertEqual(receipt['source']['sha256'],
                         sha(self.store.layout_path(f'{BASE}/{self.detail_id}/source.json').read_bytes()))


if __name__ == '__main__':
    unittest.main()
