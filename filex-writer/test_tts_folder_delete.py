"""TTS retirement uses the same pinned Filex artifact boundary as effect deletion."""
import json
from unittest.mock import patch
from concept_store import ConceptStore, digest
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

    def test_derived_dialogue_protects_voice(self):
        b={'officialRequestId':ident('c'),'taskId':'workflow.task.'+digest([ident('c'),'tts_dialogue_generate']),
           'projectId':'binari','payloadSha256':'e'*64,'title':'Line','npcId':'npc.test',
           'actorId':ident('d'),'voice':{'id':ident('a'),'sha256':sha(self.raw)},
           'mode':'direct','spokenText':'이리 와.','direction':'','cue':'soft','language':'ko'}
        self.store.tts_dialogue_publish({'binding':b,'artifact':audio(self.raw)})
        with self.assertRaisesRegex(PinnedDeleteRejected,'generated dialogue'):
            self.store.remove_tts(self.cmd('a'))
        self.assertTrue(self.store.remove_tts(self.cmd('c',task='2'))['targetAbsent'])
        self.assertTrue(self.store.remove_tts(self.cmd('a'))['targetAbsent'])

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
