import json
from test_scope_registry import UnifiedFixture
from test_assembly_workflow_http import CinematicProjectStore,map_revision
from project_data_service.workflow_file_update import AssemblyMetadata
from project_data_service.workflow_cinematic import CinematicConflict

class StoryFlowFixture(UnifiedFixture):
    def test_story_flow_cas_and_stale_trigger_guard(self):
        oid=lambda ch:'request.official.'+ch*64
        aid,mid,sid,upd=map(oid,'abcd')
        map_row={'schemaVersion':'ngs.map-metadata.v1','projectId':'binari','mapId':mid,'officialRequestId':mid,'revision':1,'updatedAt':1,
                 'graph':{'title':'맵','regions':[{'id':'zone-1'},{'id':'zone-2'}],'startRegionId':'zone-1','connections':[{'id':'edge-1','from':'zone-1','to':'zone-2'}]}}
        store=CinematicProjectStore(self.data/'cinematics');map_revision(store,map_row,True)
        assembly={'schemaVersion':'ngs.assembly.v1','projectId':'binari','assemblyId':aid,'officialRequestId':aid,
                  'revision':1,'updatedAt':1,'title':'조립','map':{k:map_row[k] for k in ('mapId','revision','officialRequestId')},'puzzles':[]}
        story={'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':sid,'officialRequestId':sid,
               'revision':1,'title':'굿판','intent':'검증','script':{'roles':[{'id':'lead','label':'서진','description':'굿을 한다.'}],
               'beats':[{'id':'intro','kind':'direction','roleId':None,'text':'','direction':'마당에 선다.'},
                        {'id':'arrival','kind':'cinematic','roleId':None,'text':'','direction':'방울이 울린다.'}]},
               'bindings':{'actors':[],'cinematics':[],'tts':[]}}
        base='/v1/scopes/cinematics'
        self.call(base+'/workflow/assemblies','media',assembly)
        self.call(base+'/workflow/stories','media',{'expected':None,'state':story})
        fixture=self
        class Provider:
            def storage(self,path,data,missing=False):
                from project_data_service.filex_cas_transport import FilexCASTransport
                with FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                    'endpoint':fixture.origin,'tokenFile':str(fixture.secret/'media'/'writer_token'),'writerScope':'cinematics'}) as tx:
                    return tx.call('POST',path,data,missing=True) if missing else tx.call('POST',path,data)
            def verify_prop_pins(self,values,**kwargs):assert values==[]
        flow={'storyId':sid,'storyOfficialId':sid,'storyRevision':1,'triggers':[
              {'id':'first-shot','kind':'area.enter','targetId':'zone-2','area':{'x':50,'y':65,'radius':8},'fromBeatId':'intro','toBeatId':'arrival'}]}
        base_request={'target':{'path':aid},'expected':{'revision':1,'officialRequestId':aid},'content':{'title':'조립','mapId':mid,'puzzles':[]}}
        adapter,provider=AssemblyMetadata(),Provider()
        for invalid,reason in [
         ({**flow,'storyRevision':2},'ASSEMBLY_STORY_PIN_STALE'),
         ({**flow,'triggers':[{**flow['triggers'][0],'targetId':'missing'}]},'ASSEMBLY_STORY_TRIGGER_TARGET_MISSING'),
         ({**flow,'triggers':[{**flow['triggers'][0],'kind':'puzzle.completed','targetId':'water','area':None}]},'ASSEMBLY_STORY_TRIGGER_TARGET_MISSING'),
        ]:
            with self.assertRaisesRegex(CinematicConflict,reason):
                adapter.write(provider,upd,{**base_request,'content':{**base_request['content'],'storyFlow':invalid}})
        from hashlib import sha256
        audio_id=oid('e');wav=b'RIFF' + bytes(4) + b'WAVE'
        bgm={'id':audio_id,'sha256':sha256(wav).hexdigest()}
        audio=self.data/'audio'/'bgm'/audio_id
        audio.mkdir(parents=True)
        (audio/'audio.wav').write_bytes(wav)
        (audio/'metadata.json').write_text(json.dumps({'officialRequestId':audio_id,'projectId':'binari','audio':{'sha256':bgm['sha256']}}))
        request={**base_request,'content':{**base_request['content'],'storyFlow':flow,'bgm':bgm}}
        adapter.validate(request['content'])
        result=adapter.write(provider,upd,request)
        self.assertEqual(result['storyFlow'],flow);self.assertEqual(result['bgm'],bgm);self.assertEqual(result['revision'],2)
        self.assertEqual(adapter.write(provider,upd,request),result)
        unchanged={**base_request,'expected':{'revision':2,'officialRequestId':upd}}
        next_=adapter.write(provider,oid('f'),unchanged)
        self.assertEqual(next_['storyFlow'],flow);self.assertEqual(next_['bgm'],bgm)
        bgm_only={**base_request,'expected':{'revision':3,'officialRequestId':oid('f')}}
        removed=adapter.write(provider,oid('1'),{**bgm_only,'content':{**bgm_only['content'],'bgm':None}})
        self.assertEqual(removed['storyFlow'],flow);self.assertIsNone(removed['bgm'])
