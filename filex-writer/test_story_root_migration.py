from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from media_store import CinematicProjectStore
from story_root_migration import prepare
from story_store import call, publication_proof, story_path, wire
from test_story_design_lifecycle import ident, pin, row

class StoryRootMigration(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)/'cinematics'
        root.mkdir()
        self.store=CinematicProjectStore(root)

    def seed(self, value):
        sid,oid=value['storyId'],value['officialRequestId']
        raw=wire(value)+b'\n'
        self.store.write(self.store.layout_path(f'stories/{sid}/metadata.json'),raw)
        self.store.write(self.store.layout_path(f'.story-receipts/{sid}/{oid}.json'),wire(publication_proof(value))+b'\n')
        return raw

    def publish(self, value, expected=None):
        return call(self.store,'publish',{'expected':expected,'state':value})

    def test_preserves_bytes_revisions_dependencies_and_update_without_old_writes(self):
        story={**row('a','메인'), 'revision':2, 'officialRequestId':ident('f')}
        original=self.seed(story)
        chapter={**row('b','공통 이름'),'design':{'kind':'chapter','story':pin(story),'chapter':None}}
        self.seed(chapter)
        self.assertEqual(prepare(self.store),{'heads':2,'receipts':2,'retired':0,'applied':False})
        self.assertFalse(story_path(self.store).exists())
        self.assertTrue(prepare(self.store,apply=True)['applied'])
        self.assertTrue(prepare(self.store,apply=True)['applied'])
        self.assertEqual(story_path(self.store,story['storyId'],'metadata.json').read_bytes(),original)
        for document in (story, chapter):
            self.assertEqual(call(self.store,'result',{k:document[k] for k in ('storyId','officialRequestId','revision')}),document)
        dialogue={**row('c','공통 이름'),'cast':[{'id':'hero','label':'명선','description':'선대','npcId':None}],
                  'design':{'kind':'dialogue','story':pin(story),'chapter':pin(chapter)}}
        self.assertEqual(self.publish(dialogue)['design']['chapter'],pin(chapter))
        self.assertTrue(story_path(self.store,dialogue['storyId'],'metadata.json').is_file())
        second={**story,'revision':3,'officialRequestId':ident('e')}
        self.assertEqual(self.publish(second,{k:story[k] for k in ('revision','officialRequestId')}),second)
        self.assertEqual(self.store.layout_path(f"stories/{story['storyId']}/metadata.json").read_bytes(),original)
        with self.assertRaises(ValueError):
            prepare(self.store,apply=True)

    def test_refuses_pending_and_bad_proof_before_any_write(self):
        story=row('a','메인')
        self.seed(story)
        pending=self.store.layout_path(f".story-pending/{story['storyId']}.json")
        self.store.write(pending,b'{}\n')
        with self.assertRaises(ValueError):
            prepare(self.store,apply=True)
        pending.unlink()
        self.store.write(self.store.layout_path(f".story-receipts/{story['storyId']}/{story['officialRequestId']}.json"),b'{}\n')
        with self.assertRaises(ValueError):
            prepare(self.store,apply=True)
        self.assertFalse(story_path(self.store).exists())
