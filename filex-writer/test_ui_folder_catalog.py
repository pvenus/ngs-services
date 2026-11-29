"""Owner/group partitioning is additive; published URL and pinned bytes remain exact."""
import base64
import errno
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch

from media_store import UiAssetStore, title_call, title_wire, wire, sha, Conflict
from test_title_workflow_http import OID, png, REPO


class UiFolderCatalogTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.store = UiAssetStore(self.root)
        self.title_content = json.loads((REPO / 'contracts/title-generate.v1.fixture.json').read_text())['content']
        self.title_content['logo'] = None
        for b in self.title_content['buttons']: b['asset'] = None

    def asset(self, digit, color=5, *, historical=False):
        data = png(color)
        return {'manifest': {'schemaVersion': 'ngs.ui-asset-result.v1', 'projectId': 'binari',
                'officialRequestId': OID(digit), 'kind': 'logo', 'title': 'fixture',
                'sha256': sha(data), 'bytes': len(data), 'width': 1, 'height': 1,
                'origin': 'manual' if historical else 'imagegen', 'designSha256': None if historical else 'f'*64}, 'base64': base64.b64encode(data).decode()}

    def title(self, revision, digit, *, name='검증용 타이틀'):
        return {'id': OID('a'), 'revision': revision, 'officialRequestId': OID(digit),
                'content': {**self.title_content, 'displayName': name}}

    def test_bootstrap_existing_preserves_immutable_public_bytes_and_updates_only_changed_item(self):
        art = self.asset('b',historical=True)
        old=self.root/'assets'/OID('b');old.mkdir(parents=True)
        (old/'manifest.json').write_bytes(wire(art['manifest']))
        (old/'asset.png').write_bytes(base64.b64decode(art['base64']))
        initial = self.title(1, 'a')
        with patch('media_store.title_verify_pins'):
            title_call(self.store, 'publish', {'expected': None, 'state': initial})
        files = {
            self.root / 'assets' / OID('b') / 'asset.png',
            self.root / 'assets' / OID('b') / 'manifest.json',
            self.root / 'titles' / OID('a') / 'metadata.json',
            self.root / 'titles' / OID('a') / '.revisions' / '1.json',
        }
        before = {p: p.read_bytes() for p in files}
        self.assertEqual(self.store.migrate_layout(), {'assets': 1, 'titles': 1})
        self.assertEqual(self.store.migrate_layout(), {'assets': 1, 'titles': 1})
        self.assertEqual({p: p.read_bytes() for p in files}, before)
        assets = self.store._catalog_read('assets')
        self.assertEqual(assets['entries'], {OID('b'): {'sha256': sha(wire(art['manifest']))}})
        next_title = self.title(2, 'c', name='두 번째')
        with patch('media_store.title_verify_pins'):
            self.assertEqual(title_call(self.store, 'publish', {'expected':
                {'revision': 1, 'officialRequestId': OID('a')}, 'state': next_title}), next_title)
        self.assertEqual(self.store._catalog_read('titles')['entries'], {
            OID('a'): {'sha256': sha(title_wire(next_title) + b'\n')}})
        self.assertEqual(title_call(self.store, 'revision', {'id': OID('a'), 'revision': 1}), initial)
        self.assertEqual(self.store._catalog_read('assets'), assets)
        self.assertEqual((self.root / 'titles' / OID('a') / '.revisions' / '1.json').read_bytes(),
                         title_wire(initial) + b'\n')
        with self.assertRaises(Conflict):
            self.store.ui_asset_publish(self.asset('b', 30))

    def test_interrupted_catalog_write_completes_from_durable_journal_on_retry(self):
        self.assertEqual(self.store.migrate_layout(), {'assets': 0, 'titles': 0})
        art = self.asset('b')
        writer = self.store.write
        def fail_once(path, raw):
            if path == self.store._group_catalog_path('assets'):
                raise OSError(errno.EIO, 'fixture interrupt')
            return writer(path, raw)
        with patch.object(self.store, 'write', side_effect=fail_once), self.assertRaises(OSError):
            self.store.ui_asset_publish(art)
        self.assertTrue((self.root / 'assets' / '.catalog-txn.json').is_file())
        self.assertEqual(self.store.ui_asset_result({'officialRequestId': OID('b')}), art['manifest'])
        self.assertFalse((self.root / 'assets' / '.catalog-txn.json').exists())
        self.assertEqual(self.store._catalog_read('assets')['itemIds'], [OID('b')])

    def test_distinct_owner_payloads_prepare_in_parallel_then_merge_catalog(self):
        self.store.migrate_layout()
        ready = Barrier(2)
        writer = self.store.write
        def interleave(path, raw):
            if path.name == 'asset.png' and path.parent.name.startswith('.stage-'):
                ready.wait(timeout=3)
            return writer(path, raw)
        with patch.object(self.store, 'write', side_effect=interleave), ThreadPoolExecutor(2) as pool:
            ids = list(pool.map(lambda d: self.store.ui_asset_publish(self.asset(d))['officialRequestId'], ('b', 'c')))
        self.assertEqual(self.store._catalog_read('assets')['itemIds'], sorted(ids))
        self.assertEqual(len(list((self.root / 'assets' / '.locks').glob('request.official.*.lock'))), 2)

    def test_interruption_after_archive_recovery_recognizes_exact_replay(self):
        self.store.migrate_layout()
        art = self.asset('b')
        self.store.ui_asset_publish(art)
        payload={'operationId':'deletion-interrupted','target':{'root':'canonical-files/binari/ui/assets',
                 'path':OID('b'),'kind':'directory'},'expected':{'sha256':sha(wire(art['manifest']))}}
        writer = self.store.write
        def fail_once(path, raw):
            if path == self.store._group_catalog_path('assets'):
                raise OSError(errno.EIO, 'fixture interrupt')
            return writer(path, raw)
        with patch.object(self.store, 'write', side_effect=fail_once), self.assertRaises(OSError):
            self.store.remove_ui_folder(payload)
        self.assertTrue((self.root / 'assets' / '.catalog-txn.json').is_file())
        self.assertTrue(self.store.remove_ui_folder(payload)['targetAbsent'])
        self.assertFalse((self.root / 'assets' / '.catalog-txn.json').exists())
        self.assertEqual(self.store._catalog_read('assets')['itemIds'], [])
        self.assertEqual(len(list((self.root / 'assets' / '.versions').iterdir())), 1)
        with self.assertRaises(Conflict):
            self.store.ui_asset_publish(art)

    def test_title_cannot_publish_after_asset_deleted_during_prevalidation(self):
        from threading import Event
        self.store.migrate_layout()
        art=self.asset('b')
        self.store.ui_asset_publish(art)
        state=self.title(1,'a')
        state['content']['logo']={'id':OID('b'),'sha256':art['manifest']['sha256']}
        ready,proceed=Event(),Event()
        def pretend_prevalidated(store,content):
            self.assertEqual(store.ui_asset_result({'officialRequestId':OID('b')}),art['manifest'])
            ready.set()
            self.assertTrue(proceed.wait(3))
        payload={'operationId':'deletion-race','target':{'root':'canonical-files/binari/ui/assets',
                 'path':OID('b'),'kind':'directory'},'expected':{'sha256':sha(wire(art['manifest']))}}
        with patch('media_store.title_verify_pins',side_effect=pretend_prevalidated),ThreadPoolExecutor(1) as pool:
            publish=pool.submit(title_call,self.store,'publish',{'expected':None,'state':state})
            self.assertTrue(ready.wait(3))
            self.assertTrue(self.store.remove_ui_folder(payload)['targetAbsent'])
            proceed.set()
            with self.assertRaisesRegex(Conflict,'TITLE_PIN_UNAVAILABLE'):
                publish.result(timeout=3)
        self.assertEqual(self.store._catalog_read('titles')['itemIds'],[])
