import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from project_data_service.project_folders import configured, FolderError
from project_data_service import story_sync_snapshot as snap


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name).resolve() / 'canonical-files'
        self.stories = root / 'binari' / 'stories'
        self.stories.mkdir(parents=True)
        self.now = 0
        self.manager = snap.StorySnapshots(configured(root,'127.0.0.1',validate_mount=False), clock=lambda:self.now)

    def get(self, action, **args):
        return self.manager.request(dict(scope='binari',action=action,**args))

    def item(self, name):
        return 'request.official.'+name.lower()*64

    def write(self, name, value=b'story'):
        p = self.stories / self.item(name) / 'overview' / 'story.md'
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(value)
        return p

    def test_flat_concept_uses_same_snapshot_and_does_not_treat_legacy_as_empty(self):
        concept=self.stories.parent/'concept'
        old=concept/'meta/content.json'
        old.parent.mkdir(parents=True)
        old.write_bytes(b'{}')
        args={'scope':'binari','category':'concept'}
        self.assertEqual(self.manager.request({**args,'action':'ready'}),{'state':'not-ready'})
        self.assertTrue(self.manager.refresh('binari','concept'))
        self.assertEqual(self.manager.request({**args,'action':'ready'}),{'state':'legacy'})
        (concept/'world').mkdir()
        (concept/'world'/'content.md').write_bytes(b'old content to preserve')
        parent=concept/('request.official.'+'a'*64)
        parent.mkdir()
        (parent/'content.md').write_bytes(b'document without metadata yet')
        self.manager.folders.read_checkpoints=((('binari','concept'),'.concept-markdown.json'),)
        self.assertTrue(self.manager.refresh('binari','concept'))
        self.assertEqual(self.manager.request({**args,'action':'ready'}),{'state':'ready'})
        current=self.manager.request({**args,'action':'begin'})
        self.assertEqual(self.manager.request({**args,'action':'files','lease':current['lease'],'folder':parent.name})['files'][0]['path'],
            'concept/'+parent.name+'/content.md')
        self.assertEqual([r['name'] for r in current['folders']],[parent.name])
        self.assertTrue(old.is_file())
        self.assertFalse(self.manager.refresh('binari','concept'))
        self.manager.request({**args,'action':'end','lease':current['lease']})
        self.assertTrue(self.manager.refresh('binari','stories'))
        self.assertEqual(self.get('begin')['folders'],[])

    def test_four_document_roots_exclude_non_documents_before_hash_and_legacy_owns_only_complement(self):
        from project_data_service import recursive_folders as files
        item = self.item('A')
        owned = {
            'stories': f'{item}/overview/story.md',
            'concept': f'{item}/content.md',
            'character-plans': f'{item}/overview/overview.md',
            'prop-documents': f'{item}/overview/overview.md',
        }
        media = f'{item}/directions/{self.item("D")}/source.png'
        for category, name in {**owned, 'stories/media': media}.items():
            path = self.stories.parent/category.split('/')[0]/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'data')
        seen = []
        read = files._read
        def tracked(fd, name, *args, **kwargs):
            seen.append(name)
            return read(fd, name, *args, **kwargs)
        with patch.object(files, '_read', side_effect=tracked):
            for category, name in owned.items():
                self.assertTrue(self.manager.refresh('binari', category))
                opened = self.get('begin', category=category)
                rows = self.get('files', category=category, lease=opened['lease'], folder=item)['files']
                self.assertEqual([row['path'] for row in rows], [category+'/'+name])
            self.assertNotIn('source.png', seen)
            seen.clear()
            legacy = files.compare(self.manager.folders, {'scope':'binari','folder':'stories',
                'files':[], 'includeDeleted':True,'excludeStoryDocuments':True})
            self.assertEqual([row['path'] for group in legacy['groups'] for row in group['files']], ['stories/'+media])
            self.assertEqual(seen,['source.png'])
        with self.assertRaisesRegex(FolderError,'COMPARE_INVALID'):
            files.compare(self.manager.folders, {'scope':'binari','folder':'stories',
                'files':[{'path':'stories/'+owned['stories'],'sha256':'a'*64}],
                'includeDeleted':True,'excludeStoryDocuments':True})

    def test_cold_start_and_swap_after_skipping_entire_sync(self):
        with self.assertRaisesRegex(FolderError, 'NOT_READY'):
            self.get('begin')
        self.write('A')
        d = self.write('D')
        self.assertTrue(self.manager.refresh('binari'))
        first = self.get('begin')
        d.unlink()
        d.parent.rmdir()
        self.write('E', b'new story')
        with patch.object(snap,'scan',side_effect=AssertionError('must skip scan')):
            self.assertFalse(self.manager.refresh('binari'))
        self.assertEqual(self.get('files',lease=first['lease'],folder=self.item('D'))['files'][0]['path'],'stories/'+self.item('D')+'/overview/story.md')
        self.get('end',lease=first['lease'])
        self.assertEqual(self.get('begin',sha256=first['sha256']),{'sha256':first['sha256']})
        self.assertTrue(self.manager.refresh('binari'))
        second = self.get('begin',sha256=first['sha256'])
        self.assertNotEqual(first['sha256'],second['sha256'])
        self.assertEqual([f['name'] for f in second['folders']],[self.item('A'),self.item('E')])
        self.assertEqual(self.get('files',lease=second['lease'],folder=self.item('E'))['files'][0]['sha256'],hashlib.sha256(b'new story').hexdigest())
        self.assertEqual(self.get('files',lease=second['lease'],folder=self.item('D'))['files'],[])

    def test_sync_that_starts_and_finishes_mid_scan_invalidates_whole_result(self):
        p = self.write('A')
        self.manager.refresh('binari')
        first = self.get('begin')
        self.get('end',lease=first['lease'])
        p.write_bytes(b'changed')
        real_scan = snap.scan
        def interleave(*args):
            current = real_scan(*args)
            lease = self.get('begin')['lease']
            self.get('end',lease=lease)
            return current
        with patch.object(snap,'scan',side_effect=interleave):
            self.assertFalse(self.manager.refresh('binari'))
        self.assertEqual(self.get('begin',sha256=first['sha256']),{'sha256':first['sha256']})

    def test_scan_error_preserves_previous_and_expired_lease_does_not_block(self):
        self.write('A')
        self.manager.refresh('binari')
        first = self.get('begin')
        self.now = snap.LEASE_SECONDS
        with patch.object(snap,'scan',side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                self.manager.refresh('binari')
        with self.assertRaisesRegex(FolderError,'LEASE_EXPIRED'):
            self.get('renew',lease=first['lease'])
        self.assertEqual(self.get('begin',sha256=first['sha256']),{'sha256':first['sha256']})
        self.assertTrue(self.manager.refresh('binari'))

    def test_advertised_file_mutation_blocks_reuse_and_refreshes_after_all_leases_end(self):
        from project_data_service import recursive_folders as files
        path = 'npcs/meta/content.json'
        source = self.stories.parent / path
        source.parent.mkdir(parents=True)
        source.write_bytes(b'old')
        args = dict(category='npcs')
        self.assertTrue(self.manager.refresh('binari', 'npcs'))
        local = self.get('begin', **args)
        space = self.get('begin', **args)
        old = self.get('files', **args, lease=local['lease'], folder='meta')['files'][0]
        source.write_bytes(b'new metadata')
        with self.assertRaisesRegex(FolderError, 'FOLDER_SOURCE_CHANGED'):
            files.fetch_chunk(self.manager.folders, 'binari', path, old['sha256'], 0)
        self.manager.mark_source_changed('binari', path, old['sha256'])
        with self.assertRaisesRegex(FolderError, 'STORIES_SNAPSHOT_SOURCE_CHANGED'):
            self.get('begin', **args, sha256=local['sha256'])
        with self.assertRaisesRegex(FolderError, 'STORIES_SNAPSHOT_SOURCE_CHANGED'):
            self.get('renew', **args, lease=space['lease'])
        self.get('end', **args, lease=local['lease'])
        self.assertFalse(self.manager.refresh('binari', 'npcs'))
        self.get('end', **args, lease=space['lease'])
        self.assertTrue(self.manager.refresh('binari', 'npcs'))
        self.manager.mark_source_changed('binari', path, old['sha256'])
        latest = self.get('begin', **args, sha256=local['sha256'])
        fresh = self.get('files', **args, lease=latest['lease'], folder='meta')['files'][0]
        self.assertNotEqual(fresh['sha256'], old['sha256'])
        self.assertEqual(files.fetch_chunk(self.manager.folders, 'binari', path, fresh['sha256'], 0)[0], b'new metadata')
        self.get('end', **args, lease=latest['lease'])
