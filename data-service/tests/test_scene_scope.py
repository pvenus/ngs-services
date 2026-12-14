import hashlib
import tempfile
import unittest
from pathlib import Path

from project_data_service import recursive_folders as folders
from project_data_service.project_folders import configured


class SceneScope(unittest.TestCase):
    def test_compare_only_selected_scene_and_respect_writer_fence(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp).resolve() / 'canonical-files' / 'binari'
            old = project / 'cinematics'
            (old / 'meta').mkdir(parents=True)
            (old / 'meta' / 'content.json').write_bytes(b'{}')
            target = 'scenes/' + 'a' * 64
            sibling = 'scenes/' + 'b' * 64
            for name in (target, sibling):
                item = project / name
                item.mkdir(parents=True)
                (item / 'source.png').write_bytes(b'fixture')
            source = configured(project.parent, '127.0.0.1', validate_mount=False)
            source.read_checkpoints = ((('binari', 'cinematics'), '.scene-tx.json'),)
            self.assertIn(target, folders.sync_folders(source, 'binari', catalog_scopes=3)['folders'])
            req = {'scope': 'binari', 'folder': target, 'files': []}
            result = folders.compare(source, req)['groups'][0]
            path = target + '/source.png'
            self.assertEqual([r['path'] for r in result['files']], [path])
            self.assertEqual(folders.fetch(source, 'binari', path, hashlib.sha256(b'fixture').hexdigest()), b'fixture')
            (old / '.scene-tx.json').write_bytes(b'{}')
            with self.assertRaisesRegex(folders.FolderError, 'FOLDER_DOMAIN_COMMIT_IN_PROGRESS'):
                folders.compare(source, req)
