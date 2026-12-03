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
              {'id':'first-shot','kind':'area.enter','targetId':'zone-2','area':{'x':50,'y':65,'radius':8},'fromBeatId':'intro','toBeatId':'arrival',
               'warp':{'regionId':'zone-1','x':46,'y':58,'facing':'nw'},'lockControls':True,'playbackRate':0.5}]}
        base_request={'target':{'path':aid},'expected':{'revision':1,'officialRequestId':aid},'content':{'title':'조립','mapId':mid,'puzzles':[]}}
        adapter,provider=AssemblyMetadata(),Provider()
        for invalid,reason in [
         ({**flow,'storyRevision':2},'ASSEMBLY_STORY_PIN_STALE'),
         ({**flow,'triggers':[{**flow['triggers'][0],'targetId':'missing'}]},'ASSEMBLY_STORY_TRIGGER_TARGET_MISSING'),
         ({**flow,'triggers':[{**flow['triggers'][0],'kind':'puzzle.completed','targetId':'water','area':None}]},'ASSEMBLY_STORY_TRIGGER_TARGET_MISSING'),
        ]:
            with self.assertRaisesRegex(CinematicConflict,reason):
                adapter.write(provider,upd,{**base_request,'content':{**base_request['content'],'storyFlow':invalid}})
        for field,value in [('x',-1),('y',101),('x',True),('facing','north'),('regionId','ZONE-1')]:
            with self.assertRaises(ValueError):
                adapter.validate({**base_request['content'],'storyFlow':{**flow,'triggers':[
                  {**flow['triggers'][0],'warp':{**flow['triggers'][0]['warp'],field:value}}]}})
        with self.assertRaises(ValueError):
            adapter.validate({**base_request['content'],'storyFlow':{**flow,'triggers':[{**flow['triggers'][0],'lockControls':1}]}})
        for playback_rate in (True,False,'0.5',0.09,2.01,None):
            with self.assertRaises(ValueError):
                adapter.validate({**base_request['content'],'storyFlow':{**flow,'triggers':[
                  {**flow['triggers'][0],'playbackRate':playback_rate}]}})
        invalid_destination={**flow,'triggers':[{**flow['triggers'][0],'warp':{**flow['triggers'][0]['warp'],'regionId':'missing'}}]}
        adapter.validate({**base_request['content'],'storyFlow':invalid_destination})
        with self.assertRaisesRegex(CinematicConflict,'ASSEMBLY_STORY_TRIGGER_TARGET_MISSING'):
            adapter.write(provider,upd,{**base_request,'content':{**base_request['content'],'storyFlow':invalid_destination}})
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

    def test_sprinkle_is_pinned_optional_and_has_its_own_completion_trigger(self):
        from test_prop_package_http import make
        from project_data_service.workflow_file_update import WorkflowFileUpdate
        from project_data_service.filex_cas_transport import FilexCASTransport
        oid=lambda ch:'request.official.'+ch*64
        aid,mid,sid,upd=map(oid,'abcd')
        store=CinematicProjectStore(self.data/'cinematics')
        graph={'title':'맵','regions':[{'id':f'zone-{n}'} for n in range(1,4)],'startRegionId':'zone-1',
              'connections':[{'id':f'edge-{n}','from':f'zone-{i}','to':f'zone-{j}'}
                for n,(i,j) in enumerate(((1,2),(2,1),(2,3)),1)]}
        map_row={'schemaVersion':'ngs.map-metadata.v1','projectId':'binari','mapId':mid,'officialRequestId':mid,'revision':1,'updatedAt':1,'graph':graph}
        map_revision(store,map_row,True)
        props={}
        for idx,name in enumerate(('table','bowl','well','lid','ground'),1):
            build=make(str(idx),prop_id='sprinkle-test-'+name)
            self.call('/v1/scopes/props/workflow/props','concept',{k:build[k] for k in ('candidate','manifest','media')})
            props[name]={'propId':build['manifest']['propId'],'revision':1,'sha256':build['candidate']['manifestSha256']}
        water={'id':'my-water','type':'binari.ritual-well-water-demo',
               'layout':{'altar':{'regionId':'zone-1','x':55,'y':65},'well':{'regionId':'zone-2','x':55,'y':65}},
               'attachments':{'bowl':{'x':0,'y':0},'lid':{'x':0,'y':0}},
               'bindings':{k:props[k] for k in ('table','bowl','well','lid')}}
        assembly={'schemaVersion':'ngs.assembly.v1','projectId':'binari','assemblyId':aid,'officialRequestId':aid,
                  'revision':1,'updatedAt':1,'title':'조립','map':{k:map_row[k] for k in ('mapId','revision','officialRequestId')},'puzzles':[water]}
        story={'schemaVersion':'ngs.story-metadata.v1','projectId':'binari','storyId':sid,'officialRequestId':sid,
               'revision':1,'title':'굿판 연출','intent':'물 뿌리기','script':{'roles':[{'id':'lead','label':'서진','description':'굿을 한다.'}],
               'beats':[{'id':'sprinkle-film','kind':'cinematic','roleId':None,'text':'','direction':'물 뿌리는 장면.'}]},
               'bindings':{'actors':[],'cinematics':[],'tts':[]}}
        base='/v1/scopes/cinematics'
        self.call(base+'/workflow/assemblies','media',assembly)
        self.call(base+'/workflow/stories','media',{'expected':None,'state':story})
        def factory(scope,auth):
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/auth/'writer_token'),'writerScope':scope})
        provider=WorkflowFileUpdate(None,writer_factory=lambda:factory('cinematics','media'),
                                    prop_factory=lambda:factory('props','concept'))
        adapter=AssemblyMetadata()
        ground={'id':'my-sprinkle','layout':{'regionId':'zone-3','x':47,'y':65},'binding':props['ground']}
        flow={'storyId':sid,'storyRevision':1,'storyOfficialId':sid,'triggers':[
              {'id':'watch-sprinkle','kind':'puzzle.completed','targetId':'my-sprinkle','fromBeatId':'sprinkle-film',
               'toBeatId':'sprinkle-film','playbackRate':0.5}]}
        def request(sprinkle):
            return {'target':{'path':aid},'expected':{'revision':1,'officialRequestId':aid},
                    'content':{'title':'조립','mapId':mid,'puzzles':[{**water,'sprinkle':sprinkle}],'storyFlow':flow}}
        for invalid,reason in [
          ({**ground,'binding':{**props['ground'],'sha256':'0'*64}},'FILE_UPDATE_ASSEMBLY_SPRINKLE_PROP_UNAVAILABLE'),
          ({**ground,'layout':{**ground['layout'],'regionId':'not-on-map'}},'FILE_UPDATE_ASSEMBLY_ROUTE_NOT_PLAYABLE')]:
            req=request(invalid)
            adapter.validate(req['content'])
            with self.assertRaisesRegex(CinematicConflict,reason):adapter.write(provider,upd,req)
        with self.assertRaises(ValueError):adapter.validate(request({**ground,'id':water['id']})['content'])
        req=request(ground)
        adapter.validate(req['content'])
        result=adapter.write(provider,upd,req)
        self.assertEqual(result['puzzles'],[{**water,'sprinkle':ground}])
        self.assertEqual(result['storyFlow'],flow)
        self.assertEqual(adapter.write(provider,upd,req),result)


        trail={'afterTriggerId':'watch-sprinkle','points':[
              {'id':'trace-first','layout':{'regionId':'zone-3','x':50,'y':60},'binding':props['ground']},
              {'id':'trace-last','layout':{'regionId':'zone-3','x':62,'y':60},'binding':props['ground']}]}
        def add_trail(value,story_flow,official_id):
            return adapter.write(provider,official_id,{'target':{'path':aid},
                'expected':{'revision':2,'officialRequestId':upd},
                'content':{'title':'조립','mapId':mid,'puzzles':[{**water,'sprinkle':ground,'trail':value}],'storyFlow':story_flow}})
        with self.assertRaisesRegex(CinematicConflict,'ASSEMBLY_TRAIL_REVEAL_CINEMATIC_MISSING'):
            add_trail(trail,flow,oid('e'))
        from base64 import b64encode
        from hashlib import sha256
        from struct import pack
        from test_workflow_native_media_http import image
        still=image(32,32,41);source=sha256(still).hexdigest()
        root=self.data/'cinematics'/'sources';root.mkdir(exist_ok=True)
        (root/f'{source}.png').write_bytes(still)
        def box(kind,data):return pack('>I4s',len(data)+8,kind)+data
        raw=box(b'ftyp',b'isom'+b'\0'*4)+box(b'moov',b'meta')+box(b'mdat',b'video')
        clip={'schemaVersion':'ngs.cinematic-result.v1','projectId':'binari','officialRequestId':oid('f'),'sourceSha256':source,
              'sha256':sha256(raw).hexdigest(),'bytes':len(raw),'mimeType':'video/mp4','width':512,'height':352,'fps':24,'frameCount':45}
        self.call(base+'/workflow/cinematics','media',{'manifest':clip,'base64':b64encode(raw).decode()})
        new_story={**story,'revision':2,'officialRequestId':oid('1'),
          'script':{**story['script'],'beats':story['script']['beats']+[
               {'id':beat,'kind':'cinematic','roleId':None,'text':'','direction':'굿터 연출.'} for beat in ('failure-film','final-film')]},
          'bindings':{**story['bindings'],'cinematics':[
               {'beatId':beat,'cinematicId':oid('f')} for beat in ('sprinkle-film','failure-film','final-film')]}}
        self.call(base+'/workflow/stories','media',{'expected':{'revision':1,'officialRequestId':sid},'state':new_story})
        ep={'id':'gate-puddle','layout':{'regionId':'zone-3','x':61,'y':72},'binding':props['ground'],'afterTriggerId':'failure'}
        trail={**trail,'epilogue':ep}
        with_trail={**flow,'storyRevision':2,'storyOfficialId':oid('1'),'triggers':flow['triggers']+[
               {'id':'failure','kind':'puzzle.completed','targetId':'trace-last','fromBeatId':'failure-film','toBeatId':'failure-film'},
               {'id':'final','kind':'puzzle.completed','targetId':'gate-puddle','fromBeatId':'final-film','toBeatId':'final-film'}]}
        scene={'rules':[
              {'event':'prop.state','targetId':'my-water:bowl','state':'carried-empty','set':['first-warp']},
              {'event':'puzzle.completed','targetId':'trace-last','set':['found-last-trace']},
              {'event':'story.completed','targetId':'failure','set':['saw-failure']}],
              'waypoints':[{'portalId':'edge-3','requires':['found-last-trace','saw-failure']}]}
        with_trail={**with_trail,'sceneState':scene}
        invalid_gate={**with_trail,'sceneState':{**scene,'waypoints':[{'portalId':'nowhere','requires':['first-warp']}]}}
        with self.assertRaisesRegex(CinematicConflict,'ASSEMBLY_STORY_TRIGGER_TARGET_MISSING'):
            add_trail(trail,invalid_gate,oid('e'))
        wrong={**trail,'epilogue':{**ep,'binding':{**props['ground'],'sha256':'0'*64}}}
        with self.assertRaisesRegex(CinematicConflict,'FILE_UPDATE_ASSEMBLY_TRAIL_PROP_UNAVAILABLE'):
            add_trail(wrong,with_trail,oid('e'))
        wrongly_ordered={**with_trail,'triggers':[with_trail['triggers'][2],*with_trail['triggers'][:2]]}
        with self.assertRaisesRegex(CinematicConflict,'ASSEMBLY_STORY_TRIGGER_TARGET_MISSING'):
            add_trail(trail,wrongly_ordered,oid('e'))
        updated=add_trail(trail,with_trail,oid('e'))
        self.assertEqual(updated['puzzles'],[{**water,'sprinkle':ground,'trail':trail}])
        self.assertEqual(updated['storyFlow'],with_trail)
