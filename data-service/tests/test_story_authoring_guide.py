import hashlib
import json
import unittest

from project_data_service.filex_read import FilexRead, STORY_GUIDE_BODY, STORY_GUIDE_ID, TTS_GUIDE_INDEX, CONCEPT_GUIDES_META
from project_data_service.workflow_story import WorkflowStory, CinematicConflict


class StoryGuideTests(unittest.TestCase):
    def fixture(self, *, archived=False, mismatch=False, split=False):
        content = '# Story guide\n\nLeave room for the player.\n'.encode()
        digest = hashlib.sha256(content).hexdigest()
        index = {
            'sectionIds': [STORY_GUIDE_ID],
            'document': {'hierarchy': {'archivedCategoryIds': [STORY_GUIDE_ID] if archived else []}},
            '_markdownSections': {STORY_GUIDE_ID: {
                'mode': 'authored', 'title': '스토리 작성 가이드', 'sha256': '0'*64 if mismatch else digest,
            }},
        }
        documents = {TTS_GUIDE_INDEX: json.dumps(index).encode(), STORY_GUIDE_BODY: content}
        if split:
            marker=index.pop('_markdownSections')[STORY_GUIDE_ID]
            index['_sectionStorage']='item-metadata'
            documents[TTS_GUIDE_INDEX]=json.dumps(index).encode()
            documents[CONCEPT_GUIDES_META[STORY_GUIDE_ID]]=json.dumps(
               {**marker,'id':STORY_GUIDE_ID,'revision':123,'savedAt':'then','lastRequestId':None}).encode()
        reads = []

        class Reader(FilexRead):
            def __init__(self):
                self.prefix = 'Files://fixture/'
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def call(self, method, path, body=None, limit=None):
                from urllib.parse import urlsplit, parse_qs
                self_path = parse_qs(urlsplit(path).query)['path'][0]
                key = self_path.removeprefix(self.prefix)
                reads.append(key)
                return documents[key]

        return WorkflowStory(None, source_reader=Reader), reads, {'sha256': digest, 'markdown': content.decode()}

    def test_exact_published_file_through_real_read_policy(self):
        story, reads, expected = self.fixture()
        self.assertEqual(story.authoring_guide(), expected)
        self.assertEqual(reads, [TTS_GUIDE_INDEX, STORY_GUIDE_BODY])

    def test_independent_sidecar_through_real_read_policy(self):
        for mismatch in (False,True):
            service, reads, expected=self.fixture(split=True,mismatch=mismatch)
            if mismatch:
                with self.assertRaises(CinematicConflict):service.authoring_guide()
            else:self.assertEqual(service.authoring_guide(),expected)
            self.assertEqual(reads,[TTS_GUIDE_INDEX,CONCEPT_GUIDES_META[STORY_GUIDE_ID],STORY_GUIDE_BODY])

    def test_archived_or_changed_file_is_not_treated_as_the_guide(self):
        for options, expected_reads in [
            ({'archived': True}, [TTS_GUIDE_INDEX]),
            ({'mismatch': True}, [TTS_GUIDE_INDEX, STORY_GUIDE_BODY]),
        ]:
            with self.subTest(**options):
                story, reads, _ = self.fixture(**options)
                with self.assertRaisesRegex(CinematicConflict, 'STORY_AUTHORING_GUIDE_UNAVAILABLE'):
                    story.authoring_guide()
                self.assertEqual(reads, expected_reads)


if __name__ == '__main__':
    unittest.main()
