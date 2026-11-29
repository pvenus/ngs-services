import hashlib,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from concept_store import digest,encoded
from motion_store import ScopedMotionStore
from server import Conflict


class MotionScopedTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.store=ScopedMotionStore(self.root)
        self.store.write(self.root/'meta'/'content.json',encoded({'schemaVersion':self.store.SCHEMA,'presetIds':[],'entries':{}}))

    def fixture(self,pid,suffix=b''):
        data={}
        dirs=[]
        for d in self.store.DIRECTIONS:
            raw=b'\x00\x00\x00\x18ftypisom001'+d.encode()+suffix
            sha=hashlib.sha256(raw).hexdigest();aid=sha+'.mp4'
            self.store.put_asset(aid,raw)
            data[d]=raw
            dirs.append({'direction':d,'assetId':aid,'sha256':sha,'bytes':len(raw)})
        return {'schemaVersion':'ngs.motion-preset.v1','presetId':pid,'label':pid,'directions':dirs},data

    def submit(self,rid,body,before=None,read=None):
        key=self.store.namespace+'presets/'+body['presetId']+'.json'
        return self.store.batch(rid,'h',[{'path':key,'body':body,'expectedHash':before}],{**(read or {}),key:before})

    def test_legacy_logical_snapshot_with_only_canonical_physical_paths(self):
        body,raw=self.fixture('walk')
        first=self.submit('request-a',body)
        self.assertEqual(first,self.submit('request-a',body))
        self.assertEqual(self.store.snapshot()['documents'],{'presets/walk.json':body})
        self.assertEqual(self.store.indexes()['entries']['walk']['sha256'],digest(body))
        self.assertFalse((self.root/'assets').exists())
        self.assertFalse((self.root/'presets').exists())
        self.assertEqual(len(list((self.root/'.incoming').glob('*.mp4'))),0)
        for d,payload in raw.items():self.assertEqual((self.root/'walk'/'directions'/(d+'.mp4')).read_bytes(),payload)
        row=body['directions'][0]
        self.assertEqual(self.store.asset(row['assetId'])['sha256'],row['sha256'])

    def test_same_basename_different_requests_use_cas(self):
        orig,_=self.fixture('walk')
        self.submit('request-b',orig)
        after,_=self.fixture('walk',b'v2')
        with self.assertRaises(Conflict):self.submit('request-c',after)
        self.submit('request-c',after,digest(orig))
        self.assertEqual(self.store.snapshot()['documents']['presets/walk.json'],after)
        self.assertFalse(list((self.root/'.locks').glob('previous.motion.*')))

    def test_journal_recovers_after_directory_swap(self):
        orig,_=self.fixture('walk')
        self.submit('request-d',orig)
        after,_=self.fixture('walk',b'v2')
        original_write=self.store.write
        canonical_index=self.root/'meta'/'content.json'
        def crash(path,data):
            if path==canonical_index:raise OSError('write interrupted')
            return original_write(path,data)
        with patch.object(self.store,'write',side_effect=crash):
            with self.assertRaisesRegex(OSError,'interrupted'):
                self.submit('request-e',after,digest(orig))
        self.assertTrue((self.root/self.store.JOURNAL).exists())
        restarted=ScopedMotionStore(self.root)
        self.assertEqual(restarted.snapshot()['documents']['presets/walk.json'],after)
        self.assertFalse((self.root/self.store.JOURNAL).exists())

    def test_migrate_legacy_data_and_keep_rpc_identity(self):
        (self.root/'meta'/'content.json').unlink()
        old,raw=self.fixture('run')
        self.submit('legacy-request',old)
        snap=self.store.snapshot()
        self.assertTrue((self.root/'presets'/'run.json').exists())
        self.assertEqual(self.store.migrate_layout(),{'presets':1,'assets':8})
        self.assertEqual(self.store.migrate_layout(),{'presets':1,'assets':8})
        self.assertEqual(self.store.snapshot(),snap)
        self.assertFalse((self.root/'assets').exists())
        self.assertFalse((self.root/'presets').exists())
        self.assertTrue((self.root/'.locks'/'legacy.motion-layout-v1'/'presets'/'run.json').exists())
        for d,value in raw.items():
            self.assertEqual((self.root/'run'/'directions'/(d+'.mp4')).read_bytes(),value)

    def test_distinct_presets_stage_concurrently_and_merge_catalog(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        run,_=self.fixture('run',b'a')
        walk,_=self.fixture('walk',b'b')
        barrier=threading.Barrier(2)
        original=self.store.write
        def match(path,data):
            if 'stage.motion.' in str(path) and path.name=='metadata.json':
                barrier.wait(timeout=3)
            return original(path,data)
        with patch.object(self.store,'write',side_effect=match):
            with ThreadPoolExecutor(max_workers=2) as pool:
                runs=[pool.submit(self.submit,'request-'+body['presetId'],body) for body in (run,walk)]
                for job in runs:job.result(timeout=8)
        self.assertEqual(self.store.indexes()['presetIds'],['run','walk'])

    def deletion(self,body,task='formal-delete',sha=None):
        return {'operationId':task,'target':{'root':self.store.namespace.rstrip('/'),'path':body['presetId'],'kind':'directory'},
                'expected':{'presetSha256':sha or digest(body)}}

    def test_delete_requires_current_pin_and_preserves_derived_source(self):
        from single_target_delete import PinnedDeleteRejected
        body,raw=self.fixture('walk')
        self.submit('request-src',body)
        variant,_=self.fixture('walk-2d',b'2d')
        variant['variant']={'kind':'2d','sourcePresetId':'walk','sourcePresetHash':digest(body)}
        self.submit('request-derived',variant)
        with self.assertRaises(PinnedDeleteRejected):self.store.remove_motion(self.deletion(body))
        with self.assertRaises(PinnedDeleteRejected):self.store.remove_motion(self.deletion(variant,sha='0'*64))
        self.assertEqual(self.store.indexes()['presetIds'],['walk','walk-2d'])
        self.store.remove_motion(self.deletion(variant,'rm-variant'))
        command=self.deletion(body,'rm-original')
        result=self.store.remove_motion(command)
        self.assertEqual(self.store.remove_motion(command),result)
        self.assertTrue(result['targetAbsent'])
        self.assertEqual(self.store.indexes()['presetIds'],[])
        self.assertFalse((self.root/'walk').exists())
        archives=list((self.root/'.versions').glob('*/target/metadata.json'))
        self.assertEqual(len(archives),2)
        self.assertTrue(any(p.read_bytes()==encoded(body) for p in archives))
        self.assertTrue(all(len(list((p.parent/'directions').glob('*.mp4')))==8 for p in archives))

    def test_delete_journal_finishes_index_after_interrupted_move(self):
        orig,_=self.fixture('run')
        self.submit('request-create',orig)
        command=self.deletion(orig)
        previous=self.store.write
        def crash(path,data):
            if path==self.root/'meta'/'content.json':raise OSError('catalog unavailable')
            return previous(path,data)
        with patch.object(self.store,'write',side_effect=crash):
            with self.assertRaisesRegex(OSError,'catalog unavailable'):self.store.remove_motion(command)
        self.assertFalse((self.root/'run').exists())
        restarted=ScopedMotionStore(self.root)
        self.assertEqual(restarted.snapshot()['documents'],{})
        self.assertEqual(restarted.remove_motion(command)['operationId'],'formal-delete')
