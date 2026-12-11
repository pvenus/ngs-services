"""TTS retirement uses the same pinned Filex artifact boundary as effect deletion."""
import json
import sqlite3
from contextlib import contextmanager
from unittest.mock import patch
from concept_store import ConceptStore, digest, encoded
from media_store import CinematicStore
from single_target_delete import PinnedDeleteRejected
from test_scope_registry import UnifiedFixture
from test_workflow_audio_http import audio,wav
from workflow_audio_store import AudioResult, sha


def ident(c): return 'request.official.' + c*64


class TtsFolderDelete(UnifiedFixture):
    def setUp(self):
        super().setUp()
        self.store=AudioResult(ConceptStore(self.data/'concept'),self.data/'audio',
                              split={kind:self.data/kind for kind in ['bgm','effect','tts']})
        self.store.migrate_layout()
        self.raw=wav(.5)
        for c in ('a','b'):
            b={'officialRequestId':ident(c),'taskId':'workflow.task.'+digest([ident(c),'tts_voice_generate']),
               'projectId':'binari','payloadSha256':'e'*64,'title':'Voice','npcId':'npc.test',
               'voiceDirection':'Elderly','referenceText':'이리 와.','performanceText':'[soft] 이리 와.',
               'language':'ko','planningSha256':'f'*64}
            self.store.tts_voice_publish({'binding':b,'artifact':audio(self.raw)})

    def cmd(self, c, task='1', pin=None):
        oid=ident(c)
        return {'operationId':'workflow.task.'+task*64,
                'target':{'root':'canonical-files/binari/tts','path':oid,'kind':'directory'},
                'expected':{'sha256':pin or self.store._catalog('tts')['entries'][oid]['sha256']}}

    def test_exact_metadata_pin_retires_one_package_and_replays(self):
        self.assertTrue(json.loads(self.call('/v1/scopes/audio/capabilities','concept'))['workflowPinnedTtsFolderDelete'])
        with self.assertRaises(PinnedDeleteRejected):
            self.store.remove_tts(self.cmd('a', pin='0'*64))
        command=self.cmd('a')
        first=json.loads(self.call('/v1/scopes/audio/storage/delete-target','concept',command))
        self.assertTrue(first['targetAbsent'])
        self.assertEqual(first,self.store.remove_tts(command))
        self.assertEqual(self.store._catalog('tts')['itemIds'],[ident('b')])
        version,=list((self.data/'tts'/'.versions').iterdir())
        self.assertEqual((version/'target'/'audio.wav').read_bytes(),self.raw)
        from workflow_audio_store import require_published_tts
        from server import Conflict
        with self.assertRaises(Conflict):
            require_published_tts(self.data/'tts',ident('a'),sha(self.raw),voice=True)
        require_published_tts(self.data/'tts',ident('b'),sha(self.raw),voice=True)

    def dialogue(self, child, parent='a'):
        b={'officialRequestId':ident(child),'taskId':'workflow.task.'+digest([ident(child),'tts_dialogue_generate']),
           'projectId':'binari','payloadSha256':'e'*64,'title':'Line','npcId':'npc.test',
           'actorId':ident('d'),'voice':{'id':ident(parent),'sha256':sha(self.raw)},
           'mode':'direct','spokenText':'이리 와.','direction':'','cue':'soft','language':'ko'}
        self.store.tts_dialogue_publish({'binding':b,'artifact':audio(self.raw)})
        return self.data/'tts'/ident(parent)/'dialogues'/ident(child)

    def test_single_dialogue_deletion_then_parent_cascades_including_flat_published_child(self):
        self.dialogue('c')
        child=self.dialogue('d')
        sibling=self.dialogue('e',parent='b')
        old=self.dialogue('f')
        root=self.data/'tts'
        old.rename(root/ident('f'))
        entries=self.store._catalog('tts')['entries']
        entries[ident('f')].pop('voiceId')
        self.store._save_index('tts',entries)
        self.assertEqual(self.store.migrate_layout()['tts'],6)
        self.assertTrue(self.store.remove_tts(self.cmd('c',task='2'))['targetAbsent'])
        self.assertTrue(child.exists())
        parent=self.cmd('a')
        first=self.store.remove_tts(parent)
        self.assertEqual(first,self.store.remove_tts(parent))
        self.assertFalse(child.exists())
        self.assertFalse((root/ident('f')).exists())
        self.assertTrue(sibling.exists())
        self.assertEqual(self.store._catalog('tts')['itemIds'],[ident('b'),ident('e')])
        versions=(root/'.versions').iterdir()
        group=next(v/'target'/'dialogues' for v in versions if (v/'target'/'dialogues').exists())
        self.assertEqual({p.name for p in group.iterdir()},{ident('d'),ident('f')})

    def test_voice_cascade_protects_story_bound_child_and_recovers_after_move(self):
        child=self.dialogue('c')
        (self.data/'cinematics'/'stories'/ident('d')).mkdir(parents=True)
        with patch('story_store.read',return_value={'bindings':{'tts':[{'voiceId':ident('c')}]}}):
            with self.assertRaisesRegex(PinnedDeleteRejected,'used by story'):
                self.store.remove_tts(self.cmd('a'))
        self.assertTrue(child.exists())
        deletion=self.cmd('a')
        with patch.object(self.store,'_save_index',side_effect=OSError('fixture after move')):
            with self.assertRaises(OSError):self.store.remove_tts(deletion)
        self.assertFalse(child.exists())
        self.assertTrue(self.store.remove_tts(deletion)['targetAbsent'])
        self.assertEqual(self.store._catalog('tts')['itemIds'],[ident('b')])
        self.assertFalse((self.data/'tts'/'.catalog-txn.json').exists())

    def test_planner_request_id_is_distinct_from_the_target_folder_id(self):
        from project_data_service.workflow_file_delete import TTS_ROOT,storage_provider
        from project_data_service.single_target_delete import SingleTargetDelete
        from project_data_service.filex_cas_transport import FilexCASTransport
        self.dialogue('c')
        db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE workflow_runs(official_request_id,project_id,request_type,schema_version,state,
              reason,payload,payload_sha256,registered_at);
            CREATE TABLE workflow_tasks(official_request_id,task_id,task_key,task_type,worker_type,
              depends_on_task_id,task_input,status,result_ref,updated_at,retry_count,retry_limit);
        """)
        class Planner:
            @contextmanager
            def snapshot(self):yield db
        def transport():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'concept'/'writer_token'),'writerScope':'audio'})
        target=self.cmd('a')['target']; expected=self.cmd('a')['expected']
        payload={'schemaVersion':'ngs.file-delete.v1','projectId':'binari','target':target,'expected':expected}
        oid=ident('7');tid='workflow.task.'+digest([oid,'file_delete'])
        db.execute('INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?)',(oid,'binari','file.delete',
            payload['schemaVersion'],'planned',None,encoded(payload).decode(),digest(payload),1))
        db.execute('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(oid,tid,'file_delete','file.delete',
            'file',None,encoded({'target':target,'expected':expected}).decode(),'running',None,2,0,3))
        provider=storage_provider(Planner(),transport,lambda:True,root=TTS_ROOT)
        claim={'officialRequestId':oid,'taskId':tid,'projectId':'binari','payloadSha256':digest(payload),'claimStamp':2}
        ack=SingleTargetDelete({TTS_ROOT:provider}).run({'target':target,'claim':claim},[])
        self.assertTrue(ack['targetAbsent'])
        self.assertEqual(self.store._catalog('tts')['itemIds'],[ident('b')])

    def test_actor_and_story_heads_protect_pins(self):
        for name in ('actors','stories'):
            (self.data/'cinematics'/name/ident('c')).mkdir(parents=True)
        cases=[
            ('actor_store.read',{'settings':{'tts':{'id':ident('a')}}}, 'actor'),
            ('story_store.read',{'bindings':{'tts':[{'voiceId':ident('a')}] }},'story')]
        for patch_name,value,kind in cases:
            with patch('actor_store.read',return_value=None),patch('story_store.read',return_value=None),patch(patch_name,return_value=value):
                with self.assertRaisesRegex(PinnedDeleteRejected,'used by '+kind):
                    self.store.remove_tts(self.cmd('a'))
        self.assertIn(ident('a'),self.store._catalog('tts')['itemIds'])
