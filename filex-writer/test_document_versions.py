"""Published documents keep one active Markdown and archive only deletion/migration."""
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

from document_versions_migration import migrate as consolidate
from media_store import CinematicProjectStore
from single_target_delete import SingleTargetDelete
from story_contract import wire
from story_nested_migration import migrate as rehome
from story_store import STORY_DELETE_ROOT, call, remove_story_folder


def oid(d):return 'request.official.'+d*64


class DocumentVersionsTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name).resolve()
        (self.root/'cinematics').mkdir(mode=0o700)

        self.store=CinematicProjectStore(self.root/'cinematics')
        self.stories=self.root/'stories'

    def make(self,d,title='원문',**extra):
        return {'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':oid(d),'officialRequestId':oid(d),
                'revision':1,'title':title,'intent':'검증','markdown':'# '+title+'\n\n본문\n',**extra}

    def publish(self,row,expected=None):
        return call(self.store,'publish',{'expected':expected,'state':row})

    def command(self,row):
        return {'operationId':'workflow.task.'+'d'*64,
                'target':{'root':STORY_DELETE_ROOT,'path':row['storyId'],'kind':'directory'},
                'expected':{key:row[key] for key in ('revision','officialRequestId')}}

    def test_nested_deletion_and_retry_share_one_verified_slot(self):
        story=self.make('a')
        self.publish(story)
        chapter=self.make('b','챕터',design={'kind':'chapter','story':{
          'id':story['storyId'],'officialRequestId':story['officialRequestId'],'revision':1},'chapter':None})
        self.publish(chapter)
        control=self.stories/story['storyId']
        folder=control/'chapters'/chapter['storyId']
        expected={f.name:f.read_bytes() for f in folder.iterdir()}
        self.assertFalse((self.stories/'.versions').exists())
        cmd=self.command(chapter)
        first=remove_story_folder(self.store,cmd)
        self.assertEqual(remove_story_folder(self.store,cmd),first)
        self.assertFalse(folder.exists())
        self.assertEqual((control/'overview'/'story.md').read_text(),story['markdown'])
        slot,=list((self.stories/'.versions').iterdir())
        self.assertEqual({f.name:f.read_bytes() for f in (slot/'target').iterdir()},expected)
        self.assertEqual(json.loads((slot/'operation.json').read_text())['target']['path'],
                         folder.relative_to(self.stories).as_posix())
        self.assertFalse((folder.parent/'.storage-quarantine').exists())
        self.assertTrue((self.stories/'.deleted'/(chapter['storyId']+'.json')).exists())

    def test_normal_regeneration_does_not_duplicate_active_markdown(self):
        row=self.make('a')
        self.publish(row)
        v={**row,'revision':2,'officialRequestId':oid('b'),'markdown':'# 고친 원문\n'}
        self.publish(v,{'revision':1,'officialRequestId':oid('a')})
        self.assertFalse((self.stories/'.versions').exists())
        overview=self.stories/row['storyId']/'overview'
        self.assertEqual({p.name for p in overview.iterdir()},{'story.md','metadata.json'})
        self.assertEqual((overview/'story.md').read_text(),v['markdown'])
        self.assertEqual(len(list((self.stories/'.receipts'/row['storyId']).glob('*.json'))),2)

    def test_explicit_migration_keeps_original_bytes_outside_catalog(self):
        row=self.make('a')
        self.publish(row)
        root=self.stories/row['storyId']
        files={p.name:p.read_bytes() for p in (root/'overview').iterdir()}
        for p in (root/'overview').iterdir():p.rename(root/p.name)
        (root/'overview').rmdir()
        self.assertEqual(rehome(self.store),{'documents':1,'directions':0})
        self.assertFalse((self.stories/'.versions').exists())
        self.assertEqual(rehome(self.store,apply=True),{'documents':1,'directions':0})
        self.assertEqual(rehome(self.store,apply=True),{'documents':0,'directions':0})
        slot,=list((self.stories/'.versions').iterdir())
        self.assertEqual({p.name:p.read_bytes() for p in (slot/'target').iterdir()}, files)
        self.assertEqual({p.name:p.read_bytes() for p in (root/'overview').iterdir()},files)
        self.assertFalse((self.stories/'.previous-layout').exists())

    def test_legacy_delete_consolidation_preserves_original_inode_and_replay(self):
        row=self.make('a')
        self.publish(row)
        command=self.command(row)
        self.store.write(self.stories/'.deleted'/(row['storyId']+'.json'),wire(command)+b'\n')
        op={k:v for k,v in command.items() if k!='expected'}
        legacy=SingleTargetDelete(SimpleNamespace(root=self.stories),STORY_DELETE_ROOT).remove_locked(op)
        old=self.stories/'.storage-quarantine'/legacy['recoveryId']/'target'
        inode=old.stat().st_ino
        self.assertEqual(remove_story_folder(self.store,command),legacy)
        self.assertEqual(consolidate(self.store),{'deleteArchives':1,'layoutSnapshots':0,'applied':False})
        self.assertFalse((self.stories/'.versions').exists())
        self.assertEqual(consolidate(self.store,apply=True),{'deleteArchives':1,'layoutSnapshots':0,'applied':True})
        self.assertEqual(consolidate(self.store,apply=True),{'deleteArchives':0,'layoutSnapshots':0,'applied':True})
        self.assertEqual(remove_story_folder(self.store,command),legacy)
        slot,=list((self.stories/'.versions').iterdir())
        archive=slot/'target'
        self.assertEqual(archive.stat().st_ino,inode)
        self.assertFalse(old.exists())
        self.assertEqual((archive/'overview'/'story.md').read_text(),row['markdown'])
