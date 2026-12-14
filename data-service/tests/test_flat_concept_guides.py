import hashlib
import json
import os
from pathlib import Path
import unittest

from project_data_service.filex_read import (
    CONCEPT_GUIDES_META, STORY_GUIDE_BODY, STORY_GUIDE_ID, TTS_GUIDE_BODY,
    TTS_GUIDE_ID, TTS_GUIDE_INDEX,
)
from project_data_service.workflow_audio_tts import AudioTtsDialogue
from project_data_service.workflow_story import WorkflowStory, CinematicConflict


class Reader:
    def __init__(self, docs):
        self.docs = docs

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def get(self, path, limit):
        if path not in self.docs:
            raise FileNotFoundError(path)
        assert len(self.docs[path]) <= limit
        return self.docs[path]


class FlatGuideTests(unittest.TestCase):
    def guides(self, docs):
        return (
            WorkflowStory(None, source_reader=lambda: Reader(docs)).authoring_guide,
            AudioTtsDialogue(None, None, lambda: Reader(docs)).acting_guide,
        )

    def test_both_guides_can_resolve_stable_ids_without_root_or_mode(self):
        body = b'# A guide\n'
        docs = {body_path:body for body_path in (STORY_GUIDE_BODY,TTS_GUIDE_BODY)}
        docs.update({CONCEPT_GUIDES_META[cid]:json.dumps({
            'id':cid,'title':'Renewed title','updatedAt':43,'intent':'guidance','revision':1,
            'officialRequestId':'request.official.'+'a'*64,'markdownSha256':hashlib.sha256(body).hexdigest(),
        }).encode() for cid in (STORY_GUIDE_ID,TTS_GUIDE_ID)})
        for resolve in self.guides(docs):
            result = resolve()
            self.assertEqual(result['sha256'], hashlib.sha256(body).hexdigest())
            self.assertEqual(result['markdown'].strip(), '# A guide')
        docs[STORY_GUIDE_BODY]=b'# Wrong revision'
        with self.assertRaises(CinematicConflict):
            self.guides(docs)[0]()

    def test_wrong_item_identity_and_broken_old_catalog_fail_closed(self):
        for docs in (
            {CONCEPT_GUIDES_META[STORY_GUIDE_ID]:b'{"id":"other","title":"Guide","updatedAt":4}',
                STORY_GUIDE_BODY:b'# Guide'},
            {TTS_GUIDE_INDEX:b'invalid JSON'},
        ):
            with self.assertRaises(CinematicConflict):
                self.guides(docs)[0]()

    @unittest.skipUnless(os.environ.get('NGS_CONCEPT_REHEARSAL'),'local staging copy not requested')
    def test_real_rehearsal_guides(self):
        root = Path(os.environ['NGS_CONCEPT_REHEARSAL'])
        docs = {}
        for cid, body in [(STORY_GUIDE_ID,STORY_GUIDE_BODY),(TTS_GUIDE_ID,TTS_GUIDE_BODY)]:
            docs[CONCEPT_GUIDES_META[cid]] = (root/'concept'/cid/'metadata.json').read_bytes()
            docs[body] = (root/'concept'/cid/'content.md').read_bytes()
        for resolve in self.guides(docs):
            self.assertTrue(resolve()['markdown'].strip())
