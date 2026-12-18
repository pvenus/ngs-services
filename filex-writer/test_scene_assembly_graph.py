"""The actual planner claim and File Worker save through PDS and scoped Filex."""
import hashlib,json,os,shutil,subprocess
from http.server import ThreadingHTTPServer
from threading import Thread
from pathlib import Path
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_file_update import WorkflowFileUpdate,PATH
from project_data_service.project_folders import ProjectFolders
from project_data_service.story_sync_snapshot import scan
from test_scope_registry import UnifiedFixture

class SceneAssemblyGraph(UnifiedFixture):
    def test_scene_graph_publish_edit_and_missing_reference(self):
        repo=Path(__file__).resolve().parents[1]
        worker=Path(os.environ.get('NGS_WORKERS_SOURCE',repo.parent/'ngs-workers'))/'workflow-production'/'file'/'cinematic-playback-worker.mjs'
        db=self.root/'planner.sqlite'
        stage_script="""import {PlannerStore} from './workflow-planner/planner.mjs';
import {canonical,sha} from './workflow-planner/envelope.mjs';
import {readFileSync} from 'node:fs';
const [path,officialRequestId,bodyPath]=process.argv.slice(1),payload=JSON.parse(readFileSync(bodyPath,'utf8')),s=new PlannerStore(path);
s.stage({officialRequestId,requestType:'file.update',projectId:'binari',schemaVersion:payload.schemaVersion,payload,payloadSha256:sha(canonical(payload)),registeredAt:1,status:'registered'});
s.acknowledge(officialRequestId);
console.log(s.db.prepare('SELECT task_id FROM workflow_tasks WHERE official_request_id=?').get(officialRequestId).task_id);
s.close();"""
        state='state-4765e24e-be60-400e-b5de-0cacc89f7342'
        dest='state-4c5c3b4e-d728-40c8-8dd1-ea305cb9d83d'
        one='state-11111111-1111-4111-8111-111111111111'
        two='state-22222222-2222-4222-8222-222222222222'
        identity='assembly.scene.'+'a'*64
        doc='request.official.'+'c'*64
        story='request.official.'+'d'*64
        map_bindings=[{'stateId':one,'backgroundId':'background.layers.'+'a'*64,'bundleId':'background.layers.'+'b'*64,
                       'sourceSha256':'c'*64,'placementRevision':3,'placementOfficialRequestId':story}]
        map_arrivals=[{'stateId':one,'backgroundId':map_bindings[0]['backgroundId'],'kind':'start','x':450,'y':800,'facing':'ne'},
                      {'stateId':two,'backgroundId':map_bindings[0]['backgroundId'],'kind':'travel','fade':{'outMs':250,'inMs':0},'x':530,'y':920,'facing':'s'}]
        map_warps=[{'id':'portal-test','from':map_bindings[0]['backgroundId'],'to':'background.layers.'+'e'*64,
                    'point':{'x':310,'y':490},'arrival':{'x':530,'y':920},'range':70,'facing':'ne'}]
        prop_id='request.official.'+'3'*64
        story_head=self.data/'stories'/story/'overview'/'metadata.json'
        story_head.parent.mkdir(parents=True,exist_ok=True)
        from assembly_contract import wire
        story_head.write_bytes(wire({'storyId':story,'propDocumentReferences':[prop_id]})+b'\n')
        player='request.official.'+'9'*64
        actor_head=self.data/'actors'/player/'metadata.json'
        actor_head.parent.mkdir(parents=True)
        actor_head.write_bytes(wire({'schemaVersion':'ngs.actor-metadata.v1','projectId':'binari','actorId':player,
            'officialRequestId':player,'revision':1,'settings':{'name':'명선 플레이','npcId':'npc-myeongseon','tts':None,'motions':[]},
            'intent':'플레이 액터','characterNotes':'테스트 액터'})+b'\n')
        base_prop='jar-base'
        document=self.data/'prop-documents'/prop_id/'overview'/'metadata.json'
        document.parent.mkdir(parents=True)
        document.write_bytes(wire({'storyId':prop_id,'propDocument':{'imagePropIds':[base_prop]}})+b'\n')
        from test_prop_package_http import make
        from prop_package_contract import manifest as prop_manifest,wire as prop_wire,sha as prop_sha
        import base64
        prop_pins={}
        prop_asset_paths={}
        for index,slot in enumerate(('detail','start','complete','placement','alternate','foreign')):
            name=base_prop if slot=='start' else f'jar-variant-{index}'
            fixture=make('1',prop_id=name);m=fixture['manifest'];raws=fixture['media']
            m['media']={'detail':m['media']['detail']}
            if name!=base_prop and slot!='foreign':m['sourceProp']={'propId':base_prop,'revision':1,'sha256':'d'*64}
            release=prop_manifest(m);head_sha=prop_sha(release);detail=m['media']['detail']
            folder=self.data/'props'/name
            (folder/'releases'/'1').mkdir(parents=True)
            (folder/'releases'/'1'/'manifest.json').write_bytes(release)
            (folder/'metadata.json').write_bytes(prop_wire({'schemaVersion':'ngs.prop-pointer.v1','projectId':'binari',
              'propId':name,'title':m['title'],'revision':1,'sha256':head_sha,**({'sourceProp':m['sourceProp']} if 'sourceProp' in m else {})}))
            (folder/'assets').mkdir()
            asset=folder/'assets'/detail['assetId']
            asset.write_bytes(base64.b64decode(raws[detail['assetId']]))
            prop_asset_paths[slot]=asset
            prop_pins[slot]={'propId':name,'revision':1,'sha256':head_sha,'imageSha256':detail['sha256']}
        prop_images={slot:prop_pins[slot] for slot in ('start','complete','detail','placement')}
        from test_workflow_native_media_http import image
        raw_image=image(24,24,12)
        digest=hashlib.sha256(raw_image).hexdigest()
        direction_ids=['request.official.'+letter*64 for letter in ('e','f')]
        for index,direction_id in enumerate(direction_ids):
            segments=(story,'directions') if index==0 else ('directions',)
            folder=self.data.joinpath('stories',*segments,direction_id)
            folder.mkdir(parents=True)
            (folder/'metadata.json').write_bytes(wire({
                'schemaVersion':'ngs.cinematic-source-result.v1','projectId':'binari','officialRequestId':direction_id,
                'title':'굿 시작','sha256':digest,'bytes':len(raw_image),'width':24,'height':24,'storyOwnerId':story,
                'storyDirection':{'storyId':doc,'revision':1,'beatIds':['opening']}}))
            (folder/'source.png').write_bytes(raw_image)
        cinema=[{'stateId':one,'fadeInMs':1000,'fadeOutMs':500,'crossfadeMs':200,
                 'cuts':[{'directionId':direction_id,'sha256':digest,'durationMs':duration,
                          'framing':framing,'pushPercent':8}
                         for direction_id,duration,framing in zip(direction_ids,[1200,3500],['cover-to-fit','push-in'])],
                 'subtitles':[{'startMs':1000,'endMs':2300,'text':'온이가 태어나던 날'},
                              {'startMs':2300,'endMs':4700,'text':'달이 유난히 밝았다.'}],
                 'bgm':{'id':'audio.import.'+'a'*64,'sha256':'f'*64,'gainPercent':80,'afterGainPercent':60,
                        'fadeInMs':1000,'fadeOutMs':1200,'loop':True,'loopEndMs':16000,'loopBlendMs':500},
                 'effect':{'id':doc,'sha256':'f'*64,'minGainPercent':12,'maxGainPercent':21,'cycleMs':250}}]
        prop_instance='prop-'+'1'*32
        zone_instance='zone-'+'2'*32
        map_objects={'props':[{'id':prop_instance,'propDocumentId':prop_id,'backgroundId':map_bindings[0]['backgroundId'],
                               'title':'온이의 태항아리','x':450,'y':700,'behavior':'inspect',
                               'activationStateId':one,'deactivationStateId':two,
                               'endSceneOn':{'stateId':one,'when':'close'},'images':prop_images,'heightMm':1350,'collisionDisabled':True,'collisionByState':{'start':True,'complete':False},'scalePercent':120}],
                     'zones':[{'id':zone_instance,'backgroundId':map_bindings[0]['backgroundId'],
                               'title':'굿 시작 지점','x':440,'y':690,'width':120,'height':70}],
                     'stateWarps':[{'id':'state-warp-'+'3'*32,'backgroundId':map_bindings[0]['backgroundId'],
                                   'title':'굿 시작 워프','x':440,'y':690,'endsStateId':one,'snapFacing':'ne','fade':{'outMs':240,'inMs':280}}],
                     'events':[{'sourceId':zone_instance,'from':one,'to':two,'when':'enter'},
                               {'sourceId':prop_instance,'from':one,'to':two,'when':'interact'}]}
        actor_bindings=[{'speaker':'명선','characterId':story,'portraits':[
            {'emotion':'차분함','npcId':'npc-myeongseon','media':'named-portrait/calm','sha256':'1'*64}]}]
        bindings=[{'id':'dialogue-'+one,'stateId':one,'trigger':'onEnter','presentation':'portrait',
                   'lines':[{'dialogueId':doc,'officialRequestId':doc,'revision':1,'lineId':line} for line in ('line-1','line-2')]}]
        def staged(letter,current=None):
            oid='request.official.'+letter*64
            p={'schemaVersion':'ngs.file-update.v1','projectId':'binari','target':{'root':'canonical-files/binari/assemblies','kind':'scene-graph','path':identity if current else 'new'},
               'expected':{'revision':1,'officialRequestId':current} if current else {'revision':0,'officialRequestId':None},
               'content':{'title':'새 조립' if not current else '수정한 조립','initialMainStateId':state,
                    'mainStates':[{'id':sid,'title':title,'x':x,'y':30,'entryStateId':None,'exitStateId':None,
                                   'subStates':[],'subTransitions':[]} for sid,title,x in ((state,'시작',24),(dest,'완료',300))],
                    'mainTransitions':[{'from':state,'to':dest}],'storyId':story,'dialogueBindings':[],'actorBindings':[],'mapBindings':[],
                    'references':[{'stateId':dest,'kind':'prop','id':'missing.prop'}]}}
            if current:
                p['content']['dialogueBindings']=bindings
                p['content']['actorBindings']=actor_bindings
                p['content']['playerActorId']=player
                p['content']['mapBindings']=map_bindings
                p['content']['mapArrivals']=map_arrivals
                p['content']['mapWarps']=map_warps
                p['content']['mapObjects']=map_objects
                p['content']['cinematicBindings']=cinema
                parent=p['content']['mainStates'][0]
                parent.update(x=-8400,y=16000,entryStateId=one,exitStateId=two,
                              subStates=[{'id':one,'title':'내부 시작','x':-16000,'y':20000},
                                         {'id':two,'title':'내부 종료','x':230,'y':0,'movementLocked':True,'playerActorId':player,
                                          'onEnterActions':[{'type':'align'},{'type':'walk','durationMs':2000,'direction':'ne'}]}],
                              subTransitions=[{'from':one,'to':two,'trigger':{'type':'puzzle-signal','puzzleId':'market','signal':'purchase-open'}}])
            return stage_payload(oid,p)
        def stage_payload(oid,p):
            payload_path=self.root/'scene-request.json'
            payload_path.write_text(json.dumps(p,ensure_ascii=False),encoding='utf8')
            tid=subprocess.check_output(['node','--input-type=module','-e',stage_script,str(db),oid,str(payload_path)],cwd=repo,text=True).strip()
            return oid,tid
        oid,tid=staged('a')
        db.chmod(0o600);stat=db.stat()
        planner=PrivatePlannerClaim(str(db),stat.st_dev,stat.st_ino)
        def factory():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':'cinematics'})
        app=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.workflow_file_update=WorkflowFileUpdate(planner,writer_factory=factory)
        thread=Thread(target=app.serve_forever,daemon=True);thread.start()
        def stop():app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop)
        def run(oid,tid):
            script="""import {pathToFileURL} from 'node:url';
const [worker,dbPath,officialRequestId,taskId,url]=process.argv.slice(1);
const {runManifestMutationFromPath}=await import(pathToFileURL(worker));
const result=await runManifestMutationFromPath({dbPath,officialRequestId,taskId,operation:'file.update',pds:{
 updateExactMetadata:async claim=>{
  const r=await fetch(url,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({claim})});
  const data=await r.json();
  if(!r.ok)throw Error(JSON.stringify(data));return data;
 },
}}); console.log(JSON.stringify(result));"""
            return json.loads(subprocess.check_output(['node','--input-type=module','-e',script,str(worker),str(db),oid,tid,
                f'http://127.0.0.1:{app.server_port}'+PATH],cwd=repo,text=True))
        result=run(oid,tid)
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual(result['resultRef'],f'binari/assemblies/{identity}/metadata.json')
        folder=self.data/'assemblies'/identity
        metadata=json.loads((folder/'metadata.json').read_bytes())
        self.assertEqual(metadata['id'],identity)
        self.assertEqual(metadata['revision'],1)
        self.assertNotIn('content',metadata)
        for name,digest in metadata['files'].items():
            self.assertEqual(hashlib.sha256((folder/'data'/'1'/name).read_bytes()).hexdigest(),digest)
        self.assertEqual(json.loads((folder/'data'/'1'/'references.json').read_text())['references'][0]['id'],'missing.prop')
        oid2,tid2=staged('b',oid)
        result=run(oid2,tid2)
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual(json.loads((folder/'metadata.json').read_bytes())['revision'],2)
        self.assertTrue((folder/'data'/'1'/'scene-states.json').is_file())
        nested=json.loads((folder/'data'/'2'/'scene-states.json').read_text())
        self.assertEqual(set(nested),{'mainStates','mainTransitions','initialMainStateId'})
        saved_scene=nested['mainStates'][0]
        self.assertEqual((saved_scene['x'],saved_scene['y']),(-8400,16000))
        child=saved_scene['subStates'][0]
        self.assertEqual((child['x'],child['y']),(-16000,20000))
        self.assertEqual(nested['mainStates'][0]['exitStateId'],two)
        self.assertEqual(nested['mainStates'][0]['subStates'][1]['id'],two)
        self.assertNotIn('parentId',nested['mainStates'][0]['subStates'][1])
        self.assertEqual(nested['mainStates'][0]['subStates'][1]['playerActorId'],player)
        self.assertEqual(nested['mainStates'][0]['subTransitions'][0],{'from':one,'to':two,'trigger':{'type':'puzzle-signal','puzzleId':'market','signal':'purchase-open'}})
        self.assertEqual(json.loads((folder/'data'/'2'/'dialogue-bindings.json').read_text()),{'storyId':story,'dialogueBindings':bindings})
        self.assertEqual(json.loads((folder/'data'/'2'/'actor-bindings.json').read_text()),{'actorBindings':actor_bindings,'playerActorId':player})
        self.assertEqual(json.loads((folder/'data'/'2'/'map-bindings.json').read_text()),{'mapBindings':map_bindings,'mapArrivals':map_arrivals,'mapWarps':map_warps})
        self.assertEqual(json.loads((folder/'data'/'2'/'map-objects.json').read_text()),{'mapObjects':map_objects})
        cine_file=folder/'data'/'2'/'cinematic-bindings.json'
        self.assertEqual(json.loads(cine_file.read_text()),{'cinematicBindings':cinema})
        self.assertEqual(json.loads((folder/'metadata.json').read_bytes())['files'][cine_file.name],
                         hashlib.sha256(cine_file.read_bytes()).hexdigest())
        mirror_source=self.root/'canonical-files'; domain=mirror_source/'binari'/'assemblies'
        (domain/'meta').mkdir(parents=True)
        (domain/'meta'/'content.json').write_text(json.dumps({'schemaVersion':'ngs.assembly-folder-catalog.v1','itemIds':[],'entries':{}}))
        shutil.copytree(folder,domain/identity)
        result=scan(ProjectFolders(mirror_source,validate_mount=False),'binari','assemblies')
        paths={row[0] for row in result.folders[identity].rows}
        self.assertIn('assemblies/'+identity+'/metadata.json',paths)
        self.assertIn('assemblies/'+identity+'/data/2/references.json',paths)
        self.assertIn('assemblies/'+identity+'/data/2/dialogue-bindings.json',paths)
        self.assertIn('assemblies/'+identity+'/data/2/actor-bindings.json',paths)
        self.assertIn('assemblies/'+identity+'/data/2/map-bindings.json',paths)
        self.assertIn('assemblies/'+identity+'/data/2/map-objects.json',paths)
        self.assertIn('assemblies/'+identity+'/data/2/cinematic-bindings.json',paths)
        self.assertFalse(any('.receipt.json' in name for name in paths))

        from copy import deepcopy
        from assembly_store import scene_graph_valid as filex_valid
        from project_data_service.workflow_file_update import scene_graph_valid as pds_valid
        content=json.loads((folder/'data'/'2'/'.receipt.json').read_bytes())['content']
        validators="""import assert from 'node:assert/strict';
import {validSceneAssemblyGraph as rs} from './request-service/file-update-envelope.mjs';
import {validSceneAssemblyGraph as planner} from './workflow-planner/file-update-envelope.mjs';
const [source]=process.argv.slice(1);
const content=JSON.parse(source);
for(const validate of [rs,planner]){
 assert.equal(validate(content),true);
 const malformed=structuredClone(content);
 malformed.mapObjects.props[0].images.placement.revision=0;
 assert.equal(validate(malformed),false);
 const old=structuredClone(content);
 delete old.mapObjects.props[0].images.placement;
 assert.equal(validate(old),true);
}"""
        subprocess.check_call(['node','--input-type=module','-e',validators,json.dumps(content)],cwd=repo)
        for validate in (pds_valid,filex_valid):
            self.assertTrue(validate(content))
            old=deepcopy(content);del old['mapObjects']['props'][0]['images']['placement']
            self.assertTrue(validate(old))
            for slot in ('detail','placement'):
                wrong=deepcopy(content);wrong['mapObjects']['props'][0]['images'][slot]['imageSha256']='nope'
                self.assertFalse(validate(wrong))
            wrong=deepcopy(content);wrong['mapObjects']['props'][0]['images']['placement']['unverified']=True
            self.assertFalse(validate(wrong))
            wrong=deepcopy(content);wrong['mapObjects']['props'][0]['collisionDisabled']=1
            self.assertFalse(validate(wrong))
            for field,value in (('collisionByState',{'hidden':True}),('collisionByState',{'start':1}),('scalePercent',24),('scalePercent',401)):
                wrong=deepcopy(content);wrong['mapObjects']['props'][0][field]=value
                self.assertFalse(validate(wrong))
            for height in (-1,10001,0.5,True):
                wrong=deepcopy(content);wrong['mapObjects']['props'][0]['heightMm']=height
                self.assertFalse(validate(wrong))
            self.assertFalse(validate({**content,'playerActorId':'npc-myeongseon'}))
            wrong=deepcopy(content);wrong['mainStates'][0]['subStates'][1]['playerActorId']='npc-myeongseon'
            self.assertFalse(validate(wrong))
            for invalid in (
                lambda bindings:bindings.append(deepcopy(bindings[0])),
                lambda bindings:bindings[0]['cuts'][1].update(directionId=direction_ids[0]),
                lambda bindings:bindings[0].update(fadeInMs=1201),
                lambda bindings:bindings[0].update(crossfadeMs=1201),
                lambda bindings:bindings[0]['subtitles'][1].update(startMs=2299),
                lambda bindings:bindings[0]['subtitles'][1].update(endMs=4701),
                lambda bindings:bindings[0]['bgm'].update(loop=False),
                lambda bindings:bindings[0]['effect'].update(minGainPercent=22),
            ):
                bad=deepcopy(content)
                invalid(bad['cinematicBindings'])
                self.assertFalse(validate(bad))
        from assembly_store import scene_graph_call
        from media_store import CinematicProjectStore
        from server import Conflict
        store=CinematicProjectStore(self.data/'cinematics')
        store.production_roots={key:self.data/key for key in ("titles","actors","assemblies")}
        request={'id':identity,'expected':{'revision':2,'officialRequestId':oid2},
                 'officialRequestId':'request.official.'+'7'*64,'content':deepcopy(content)}
        for slot in ('detail','placement'):
            request['content']=deepcopy(content)
            request['content']['mapObjects']['props'][0]['images'][slot]['imageSha256']='0'*64
            with self.assertRaisesRegex(Conflict,'SCENE_PROP_DETAIL_VARIANT_UNAVAILABLE'):
                scene_graph_call(store,'publish',request)
        request['content']=deepcopy(content)
        request['content']['mapObjects']['props'][0]['images']['placement']=prop_pins['foreign']
        with self.assertRaisesRegex(Conflict,'SCENE_PROP_DETAIL_VARIANT_UNAVAILABLE'):
            scene_graph_call(store,'publish',request)
        request['content']['mapObjects']['props'][0]['images']['placement']=prop_pins['alternate']
        asset=prop_asset_paths['alternate']
        original=asset.read_bytes()
        asset.write_bytes(b'tampered')
        try:
            with self.assertRaisesRegex(Conflict,'SCENE_PROP_DETAIL_VARIANT_UNAVAILABLE'):
                scene_graph_call(store,'publish',request)
        finally:asset.write_bytes(original)
        self.assertEqual(json.loads((folder/'metadata.json').read_bytes())['revision'],2)
        request['content']=deepcopy(content)
        # A changed digest may not claim a file belonging to another story or tampered pixels.
        scope_path=self.data/'stories'/'directions'/direction_ids[1]/'metadata.json'
        meta=json.loads(scope_path.read_bytes())
        meta['storyOwnerId']='request.official.'+'8'*64
        scope_path.write_bytes(wire(meta))
        request['content']['cinematicBindings'][0]['stateId']=two
        with self.assertRaisesRegex(Conflict,'SCENE_STORY_CINEMATIC_PIN_UNAVAILABLE'):
            scene_graph_call(store,'publish',request)
        meta['storyOwnerId']=story
        scope_path.write_bytes(wire(meta))
        (scope_path.parent/'source.png').write_bytes(image(24,24,33))
        with self.assertRaisesRegex(Conflict,'SCENE_STORY_CINEMATIC_PIN_UNAVAILABLE'):
            scene_graph_call(store,'publish',request)
        # Existing broken pins can still be displayed and unrelated edits saved.
        request['content']=deepcopy(content)
        request['content']['title']='기존 참조를 보존한 수정'
        saved=scene_graph_call(store,'publish',request)
        self.assertEqual(saved['revision'],3)
        self.assertEqual(saved['content']['cinematicBindings'],cinema)

        # Two logical maps may share one exact placement. Their refs remain independent.
        modern=deepcopy(content)
        current='map.instance.'+'1'*64
        past='map.instance.'+'2'*64
        artwork={k:v for k,v in map_bindings[0].items() if k!='stateId'}
        modern['maps']=[{'id':current,'title':'Current','background':artwork},
                        {'id':past,'title':'Past','background':deepcopy(artwork)}]
        modern['mapBindings']=[{'stateId':one,'mapId':current},{'stateId':two,'mapId':past}]
        for i,row in enumerate(modern['mapArrivals']):
            del row['backgroundId'];row['mapId']=(current,past)[i]
        modern['mapWarps'][0].update({'from':current,'to':past})
        for kind in ('props','zones','stateWarps'):
            for row in modern['mapObjects'][kind]:
                del row['backgroundId'];row['mapId']=past
        def case(change):
            value=deepcopy(modern);change(value);return value
        cases=[
            (True,content),
            (True,modern),
            (True,case(lambda c:c['mapArrivals'][0].update(mapId='map.instance.'+'3'*64))),
            (False,case(lambda c:c['maps'].append(c['maps'][1]))),
            (False,case(lambda c:c['mapBindings'][0].update(backgroundId=artwork['backgroundId']))),
            (False,case(lambda c:c['mapObjects']['props'][0].update(backgroundId=artwork['backgroundId']))),
            (False,case(lambda c:c['mapWarps'][0].update(to=artwork['backgroundId']))),
            (False,case(lambda c:c['maps'][0]['background'].update(bundleId=artwork['backgroundId']))),
            (False,case(lambda c:c['maps'][0]['background'].update(placementRevision=0))),
            (False,case(lambda c:c.pop('maps'))),
        ]
        for validator in (filex_valid,pds_valid):
            for accepted,graph in cases:self.assertEqual(validator(graph),accepted)
        js_checks="""import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
import {validSceneAssemblyGraph as rs} from './request-service/file-update-envelope.mjs';
import {validSceneAssemblyGraph as planner} from './workflow-planner/file-update-envelope.mjs';
const [cases,worker]=process.argv.slice(1);
const {validSceneAssemblyGraph: workerValidate}=await import(pathToFileURL(worker));
for(const validate of [rs,planner,workerValidate])
 for(const [valid,content] of JSON.parse(cases))assert.equal(validate(content),valid);
"""
        subprocess.check_call(['node','--input-type=module','-e',js_checks,json.dumps(cases),
                               str(worker.with_name('file-update-envelope.mjs'))],cwd=repo)
        oid_map='request.official.'+'4'*64
        update={'schemaVersion':'ngs.file-update.v1','projectId':'binari',
            'target':{'root':'canonical-files/binari/assemblies','kind':'scene-graph','path':identity},
            'expected':{'revision':3,'officialRequestId':saved['officialRequestId']},'content':modern}
        _,map_ticket=stage_payload(oid_map,update)
        self.assertEqual(run(oid_map,map_ticket)['state'],'completed')
        published_map=scene_graph_call(store,'revision',{'id':identity,'revision':4})
        self.assertEqual(published_map['content'],modern)
        self.assertEqual(json.loads((folder/'data'/'4'/'map-bindings.json').read_bytes()),
                         {k:modern[k] for k in ('maps','mapBindings','mapArrivals','mapWarps')})
        self.assertEqual(scene_graph_call(store,'revision',{'id':identity,'revision':2})['content'],content)

        # Formal playback metadata is immutable authored data, published and synced separately.
        formal=deepcopy(modern)
        # Realistic authored recipe media proof reaches the maximum leaf depth 14.
        clip={'id':'audio.import.'+'7'*64,'sha256':'e'*64}
        recipe={'propId':prop_instance,'type':'ritual','params':{'states':[
            {'id':'buried','transitions':[{'id':'dig','steps':[{'type':'effect','variants':[
                {'id':'ground-reveal','media':{'effect':clip}}]}]}]}]}}
        overdeep=0
        for _ in range(12):overdeep=[overdeep]
        playback={'schemaVersion':'ngs.scene-playback.v1',
                  'actions':[{'stateId':one,'type':'walk','params':{'durationMs':2000,'speed':0.5}}],
                  'propRecipes':[recipe],
                  'audioCues':[{'id':'audio.import.'+'7'*64,'sha256':'e'*64,'loop':True}]}
        formal['playback']=playback
        def attack(apply):
            graph=deepcopy(formal);apply(graph['playback']);return graph
        rejected=[
            attack(lambda f:f.update(schemaVersion='ngs.scene-playback.v2')),
            attack(lambda f:f.update(unknown=[])),
            attack(lambda f:f['actions'].append('walk')),
            attack(lambda f:f['actions'][0].update(sample='/tmp/dialogue.wav')),
            attack(lambda f:f['actions'][0].update(sample='C:'+chr(92)+'Temp')),
            attack(lambda f:f['audioCues'][0].update(sample='loop.wav')),
            attack(lambda f:f['audioCues'][0].update(sample='relative/subfolder')),
            attack(lambda f:f['audioCues'][0].update(sample='file:background')),
            attack(lambda f:f['audioCues'][0].update(sample='data:audio')),
            attack(lambda f:f['audioCues'][0].update(sample='dir%2Ftrack')),
            attack(lambda f:f['audioCues'][0].update(url='signed-id')),
            attack(lambda f:f['actions'][0].update(**{'constructor':{}})),
            attack(lambda f:f['actions'][0].update(**{'__proto__':{}})),
            attack(lambda f:f['actions'][0].update(text='x'*2049)),
            attack(lambda f:f['actions'][0].update(speed=2**54)),
            attack(lambda f:f['actions'][0].update(nested=overdeep)),
            attack(lambda f:f.update(actions=[{}]*385)),
        ]
        formal_cases=[(True,modern),(True,formal),*((False,graph) for graph in rejected)]
        for validator in (filex_valid,pds_valid):
            for accepted,graph in formal_cases:self.assertEqual(validator(graph),accepted)
        subprocess.check_call(['node','--input-type=module','-e',js_checks,json.dumps(formal_cases),
                               str(worker.with_name('file-update-envelope.mjs'))],cwd=repo)
        oid_formal='request.official.'+'5'*64
        formal_update={**update,'expected':{'revision':4,'officialRequestId':oid_map},'content':formal}
        _,formal_ticket=stage_payload(oid_formal,formal_update)
        self.assertEqual(run(oid_formal,formal_ticket)['state'],'completed')
        formal_saved=scene_graph_call(store,'revision',{'id':identity,'revision':5})
        self.assertEqual(formal_saved['content'],formal)
        playback_file=folder/'data'/'5'/'playback.json'
        self.assertEqual(json.loads(playback_file.read_bytes()),playback)
        head=json.loads((folder/'metadata.json').read_bytes())
        self.assertEqual(head['files']['playback.json'],hashlib.sha256(playback_file.read_bytes()).hexdigest())
        self.assertNotIn('playback',json.loads((folder/'data'/'5'/'scene-states.json').read_bytes()))
        self.assertNotIn('playback',scene_graph_call(store,'revision',{'id':identity,'revision':4})['content'])
        shutil.rmtree(domain/identity)
        shutil.copytree(folder,domain/identity)
        result=scan(ProjectFolders(mirror_source,validate_mount=False),'binari','assemblies')
        paths={row[0] for row in result.folders[identity].rows}
        self.assertIn('assemblies/'+identity+'/data/5/playback.json',paths)

        # Independent player-actor frames are valid, even when two use the same
        # asset or a draft is not in use. Scene states store only stable frame IDs.
        frames=deepcopy(formal)
        del frames['playerActorId']
        del frames['mainStates'][0]['subStates'][1]['playerActorId']
        first,second,draft=['actor-frame-'+i*32 for i in ('1','2','3')]
        frames['playerActorFrames']=[
            {'id':first,'title':'서진 · 현재','actorId':player},
            {'id':second,'title':'서진 · 기억','actorId':player},
            {'id':draft,'title':'추가 인물','actorId':None},
        ]
        frames['worldActorFrames']=[{'id':'world-actor-frame-'+'4'*32,'title':'장터 주인','actorId':player,
            'placement':{'mapId':'map.instance.'+'8'*64,'x':510,'y':699,'facing':'s','memoryId':'market'}}]
        frames['defaultPlayerActorFrameId']=first
        frames['mainStates'][0]['playerActorFrameId']=first
        frames['mainStates'][0]['subStates'][1]['playerActorFrameId']=second
        def frame_case(mutate):
            graph=deepcopy(frames);mutate(graph);return graph
        def many_frames(c,n):
            c['playerActorFrames'].extend({'id':f'actor-frame-{1000+i:032x}','title':'미연결','actorId':None} for i in range(n))
        def empty_frames(c):
            c['playerActorFrames']=[]
            c['defaultPlayerActorFrameId']=None
            del c['mainStates'][0]['playerActorFrameId']
            del c['mainStates'][0]['subStates'][1]['playerActorFrameId']
        frame_cases=[
            (True,formal),(True,frames),(True,frame_case(empty_frames)),
            (True,frame_case(lambda c:c.pop('defaultPlayerActorFrameId'))),
            (True,frame_case(lambda c:many_frames(c,157))),
            (False,frame_case(lambda c:many_frames(c,158))),
            (False,frame_case(lambda c:c.update(playerActorId=player))),
            (False,frame_case(lambda c:c['mainStates'][0].update(playerActorId=player))),
            (False,frame_case(lambda c:c['mainStates'][0]['subStates'][1].update(playerActorId=player))),
            (False,frame_case(lambda c:c.update(defaultPlayerActorFrameId='actor-frame-'+'0'*32))),
            (False,frame_case(lambda c:c['mainStates'][0]['subStates'][1].update(playerActorFrameId=None))),
            (False,frame_case(lambda c:c['mainStates'][0]['subStates'][1].update(playerActorFrameId='actor-frame-'+'0'*32))),
            (False,frame_case(lambda c:c.pop('playerActorFrames'))),
            (False,frame_case(lambda c:c['playerActorFrames'].append(c['playerActorFrames'][0]))),
            (False,frame_case(lambda c:c['playerActorFrames'][2].update(id=draft+'\n'))),
            (False,frame_case(lambda c:c['playerActorFrames'][2].update(actorId=player+'\n'))),
            (False,frame_case(lambda c:c['playerActorFrames'][2].update(title=' 외곽 공백 '))),
            (False,frame_case(lambda c:c['playerActorFrames'][2].update(title='😀'*51))),
            (False,frame_case(lambda c:c['worldActorFrames'][0]['placement'].update(x=1001))),
            (False,frame_case(lambda c:c['worldActorFrames'][0]['placement'].update(memoryId='../other'))),
            (False,frame_case(lambda c:c['worldActorFrames'].append(c['worldActorFrames'][0]))),
            (False,frame_case(lambda c:c['worldActorFrames'][0].update(controlsPlayer=True))),
        ]
        for validator in (filex_valid,pds_valid):
            for accepted,graph in frame_cases:self.assertEqual(validator(graph),accepted)
        subprocess.check_call(['node','--input-type=module','-e',js_checks,json.dumps(frame_cases),
                               str(worker.with_name('file-update-envelope.mjs'))],cwd=repo)
        oid_frames='request.official.'+'6'*64
        frame_update={**update,'expected':{'revision':5,'officialRequestId':oid_formal},'content':frames}
        _,frame_ticket=stage_payload(oid_frames,frame_update)
        self.assertEqual(run(oid_frames,frame_ticket)['state'],'completed')
        self.assertEqual(scene_graph_call(store,'revision',{'id':identity,'revision':6})['content'],frames)
        self.assertEqual(scene_graph_call(store,'revision',{'id':identity,'revision':5})['content'],formal)
        location=folder/'data'/'6'
        self.assertEqual(json.loads((location/'actor-bindings.json').read_bytes()),
                         {k:frames[k] for k in ('actorBindings','playerActorFrames','defaultPlayerActorFrameId','worldActorFrames')})
        self.assertEqual(json.loads((location/'scene-states.json').read_bytes())['mainStates'],frames['mainStates'])
        unavailable=frame_case(lambda c:c['playerActorFrames'][2].update(actorId='request.official.'+'0'*64))
        with self.assertRaisesRegex(Conflict,'SCENE_PLAYER_ACTOR_UNAVAILABLE'):
            scene_graph_call(store,'publish',{'id':identity,'expected':{'revision':6,'officialRequestId':oid_frames},
                                              'officialRequestId':'request.official.'+'9'*64,'content':unavailable})

        unavailable_world=frame_case(lambda c:c['worldActorFrames'][0].update(actorId='request.official.'+'0'*64))
        with self.assertRaisesRegex(Conflict,'SCENE_PLAYER_ACTOR_UNAVAILABLE'):
            scene_graph_call(store,'publish',{'id':identity,'expected':{'revision':6,'officialRequestId':oid_frames},
                                              'officialRequestId':'request.official.'+'9'*64,'content':unavailable_world})

        # Megabyte test through the real planner -> worker -> PDS -> Filex route.
        # Many valid elements, not padding or a relaxed field validator.
        big=deepcopy(content)
        ids=[f'state-{i:08x}-1111-4111-8111-111111111111' for i in range(60)]
        big['mainStates'][0]['subStates'] += [{'id':i,'title':'장면 설명','x':220,'y':440} for i in ids]
        for i in range(2,12):
            new_id='request.official.'+f'{4100+i:064x}'
            good=self.data/'stories'/story/'directions'/direction_ids[0]
            target=good.with_name(new_id);target.mkdir()
            meta=json.loads((good/'metadata.json').read_bytes());meta['officialRequestId']=new_id
            (target/'metadata.json').write_bytes(wire(meta))
            shutil.copyfile(good/'source.png',target/'source.png')
        cuts=[{**cinema[0]['cuts'][0],'directionId':i,'durationMs':4000} for i in
              [direction_ids[0],*['request.official.'+f'{4100+j:064x}' for j in range(2,12)]]]
        big['cinematicBindings']=[{**cinema[0],'stateId':state_id,'cuts':cuts,
             'subtitles':[{'startMs':j*1200,'endMs':j*1200+900,'text':'조'*240} for j in range(32)]} for state_id in ids[:32]]
        big['references']=[{'stateId':ids[0],'kind':'prop','id':'p'*228+f'{j:012d}'} for j in range(240)]
        big['dialogueBindings']=[{**bindings[0],'lines':[{**bindings[0]['lines'][0],'lineId':f'line-{j+1}'} for j in range(240)]}]
        big['actorBindings']=[{**actor_bindings[0],'portraits':[
             {'emotion':'감'*75+str(j),'npcId':'n'*120,'media':'named-portrait/'+'a'*63,'sha256':'f'*64} for j in range(240)]}]
        big['mapObjects']['props'] += [{**map_objects['props'][0],'id':'prop-'+f'{987+j:032x}'} for j in range(63)]
        oid_big='request.official.'+'e'*64
        aid_big='assembly.scene.'+'e'*64
        payload={'schemaVersion':'ngs.file-update.v1','projectId':'binari',
             'target':{'root':'canonical-files/binari/assemblies','kind':'scene-graph','path':'new'},
             'expected':{'revision':0,'officialRequestId':None},'content':big}
        self.assertGreater(len(wire(payload)),1024*1024)
        _,ticket=stage_payload(oid_big,payload)
        self.assertEqual(run(oid_big,ticket)['state'],'completed')
        published=scene_graph_call(store,'revision',{'id':aid_big,'revision':1})
        self.assertEqual(published['content'],big)
        mb_case=os.environ.get('NGS_SCENE_SIZE_TEST_EXPORT')
        if mb_case:Path(mb_case).write_bytes(wire(payload))
        print('SCENE_MB_OFFICIAL_PUBLISH_AND_READBACK',len(wire(payload)),flush=True)

        # The independent puzzle graph is written as its own resource, not copied into the host.
        independent=deepcopy(frames)
        outer=independent['mainStates'][0]
        source_id,return_id,continuation_id,entry_id,end_id=[
            f'state-{x:08x}-1111-4111-8111-111111111111' for x in range(700,705)]
        st=lambda sid,title:{'id':sid,'title':title,'x':40,'y':80}
        outer['subStates'] += [st(source_id,'장터 시작'),st(return_id,'장터 복귀'),st(continuation_id,'다음 씬')]
        outer['subTransitions'].append({'from':return_id,'to':continuation_id})
        independent['puzzleScenes']=[{'id':'market-fixture','title':'독립 장터','entryStateId':entry_id,
            'completionStateId':end_id,'states':[st(entry_id,'입장'),st(end_id,'완료')],
            'transitions':[{'from':entry_id,'to':end_id,'trigger':{'type':'puzzle-signal','puzzleId':'market-fixture','signal':'purchase-complete'}}],
            'dialogueBindings':[],'puzzle':{'type':'market','params':{'graphControl':True,'coins':0,'props':[],
                'inspection':{},'stateBridge':{},'noticeStates':[]}}}]
        independent['playback']['actions'].append({'type':'memory','stateId':source_id,'params':{'id':'market-fixture',
            'puzzleSceneId':'market-fixture','returnStateId':return_id,'continuationStateId':continuation_id,'triggerProp':'trigger-fixture'}})
        checked={'id':'reaction-checked','title':'안감 확인 반응','stateId':entry_id,
            'trigger':{'type':'prop-state','propId':'cloth-fixture','state':'lining-checked'},
            'dialogue':{'presentation':'portrait','lines':[
                {'dialogueId':doc,'revision':1,'officialRequestId':doc,'lineId':'line-1'},
                {'dialogueId':doc,'revision':1,'officialRequestId':doc,'lineId':'line-2'}]}}
        buy={**checked,'id':'reaction-buy','title':'구매 전 반응',
            'trigger':{'type':'prop-button','propId':'cloth-fixture','buttonIndex':1}}
        buy_checked={**buy,'id':'reaction-buy-checked','trigger':{**buy['trigger'],'propState':'lining-checked'}}
        def scope(obj):return obj['puzzleScenes'][0]
        legacy=deepcopy(independent)
        legacy_reactions=deepcopy(independent)
        scope(legacy_reactions)['reactions']=[checked,buy,buy_checked]
        stateful_button={'id':'fixture-buy-button','label':'사기','index':1,'initialState':'idle',
            'action':{'type':'set-button-state','stateId':'pressed'}}
        market=scope(independent)['puzzle']['params']
        market['props']=[{'id':'cloth-fixture','inspection':{'buttons':[stateful_button]}}]
        market['stateBridge']['unlock']={'propId':'cloth-fixture','buttonIndex':1,'buttonState':'pressed'}
        button_state={**buy,'id':'reaction-buy-pressed','trigger':{'type':'prop-button-state',
            'propId':'cloth-fixture','buttonIndex':1,'state':'pressed'}}
        scope(independent)['reactions']=[checked,buy,buy_checked,button_state]
        invalid=deepcopy(independent); scope(invalid)['transitions'][0]['to']=return_id
        invalid_outside=deepcopy(independent); scope(invalid_outside)['reactions'][0]['stateId']=return_id
        invalid_terminal=deepcopy(independent); scope(invalid_terminal)['reactions'][0]['stateId']=end_id
        invalid_collision=deepcopy(independent); scope(invalid_collision)['reactions'][0]['id']=entry_id
        invalid_scope_collision=deepcopy(independent); scope(invalid_scope_collision)['reactions'][0]['id']='market-fixture'
        invalid_duplicate=deepcopy(independent); scope(invalid_duplicate)['reactions'][2]['trigger'].pop('propState')
        invalid_lines=deepcopy(independent); scope(invalid_lines)['reactions'][0]['dialogue']['lines'][1]['lineId']='line-3'
        invalid_button=deepcopy(independent); scope(invalid_button)['reactions'][1]['trigger']['buttonIndex']=0
        invalid_dst=deepcopy(independent); scope(invalid_dst)['reactions'][0]['to']=end_id
        invalid_action=deepcopy(independent)
        scoped_button=lambda obj:scope(obj)['puzzle']['params']['props'][0]['inspection']['buttons'][0]
        scoped_button(invalid_action)['action']['stateId']='idle'
        no_initial_state=deepcopy(independent); scoped_button(no_initial_state).pop('initialState')
        invalid_button_state=deepcopy(independent); scope(invalid_button_state)['reactions'][3]['trigger']['state']=''
        button_state_has_condition=deepcopy(independent); scope(button_state_has_condition)['reactions'][3]['trigger']['propState']='lining-checked'
        invalid_unlock=deepcopy(independent); scope(invalid_unlock)['puzzle']['params']['stateBridge']['unlock']['buttonState']={'id':'pressed'}
        bad_host_button=deepcopy(independent)
        bad_host_button['playback']['propRecipes'].append({'type':'inspect','propId':'fixture-host-prop',
            'params':{'inspectionPuzzles':{'buttons':[stateful_button]}}})
        forgeries=(invalid,invalid_outside,invalid_terminal,invalid_collision,invalid_scope_collision,invalid_duplicate,
            invalid_lines,invalid_button,invalid_dst,invalid_action,no_initial_state,invalid_button_state,
            button_state_has_condition,invalid_unlock,bad_host_button)
        for validator in (filex_valid,pds_valid):
            self.assertTrue(validator(legacy))
            self.assertTrue(validator(legacy_reactions))
            self.assertTrue(validator(independent))
            for forged in forgeries:self.assertFalse(validator(forged))
        pairs=[(True,legacy),(True,legacy_reactions),(True,independent),*((False,f) for f in forgeries)]
        modules=[worker.with_name('file-update-envelope.mjs'),repo/'request-service/file-update-envelope.mjs']
        relay=os.environ.get('NGS_FILE_UPDATE_RELAY')
        if relay:modules.append(Path(relay))
        for module in modules:
            subprocess.check_call(['node','--input-type=module','-e',js_checks,json.dumps(pairs),str(module)],cwd=repo)
        oid_independent='request.official.'+'c'*64
        separate={**update,'expected':{'revision':6,'officialRequestId':oid_frames},'content':independent}
        _,ticket=stage_payload(oid_independent,separate)
        result=run(oid_independent,ticket)
        self.assertEqual(result['state'],'completed',result)
        archive=folder/'data'/'7'
        self.assertEqual(json.loads((archive/'puzzle-scenes.json').read_text()),{'puzzleScenes':independent['puzzleScenes']})
        host=json.loads((archive/'scene-states.json').read_text())
        self.assertNotIn(entry_id,json.dumps(host))
        self.assertNotIn('reaction-checked',json.dumps(host))
        self.assertNotIn('reaction-checked',(archive/'playback.json').read_text())
        self.assertEqual(scene_graph_call(store,'revision',{'id':identity,'revision':7})['content'],independent)

        # Craft mechanics and their explicit mount are authored separately from playback actions.
        craft=deepcopy(independent)
        placement=craft['mapObjects']['props'][0]['id']
        puzzle=scope(craft)
        puzzle.pop('reactions')
        puzzle['id']='kite-craft'
        puzzle['title']='연 제작'
        puzzle['puzzle']={'type':'mechanics','params':{
            'mechanics':[{'id':'craft-cut','stateId':entry_id,'placementId':placement,'kind':'cut',
                         'settings':{},'completedSignal':'paper-cut'}],
            'placements':[{'placementId':placement,'size':{'width':16,'height':24},'collision':'box','initialState':'idle',
                           'states':[{'id':'idle','disabled':False},{'id':'complete','disabled':True}]}],
            'propEffects':[{'stateId':end_id,'placementId':placement,'propState':'complete'}]}}
        puzzle['transitions'][0]['trigger']={'type':'puzzle-signal','puzzleId':'craft-cut','signal':'paper-cut'}
        craft['playback']['actions']=[a for a in craft['playback']['actions'] if a['type']!='memory']
        craft['puzzleMounts']=[{'id':'mount-kite-craft','puzzleSceneId':puzzle['id'],'stateId':source_id,
            'triggerProp':placement,'returnStateId':return_id,'continuationStateId':continuation_id}]
        def craft_case(fn):
            g=deepcopy(craft);fn(g,scope(g)['puzzle']['params']['mechanics'][0]);return g
        invalid_cases=(
            craft_case(lambda g,m:m.update(stateId=source_id)),
            craft_case(lambda g,m:m.update(placementId='missing')),
            craft_case(lambda g,m:m.update(kind='test-only')),
            craft_case(lambda g,m:m.update(settings={'constructor':{}})),
            craft_case(lambda g,m:m.update(failedSignal='undeclared')),
            craft_case(lambda g,m:m.update(completedSignal='mismatch')),
            craft_case(lambda g,m:g['puzzleMounts'][0].update(triggerProp='missing')),
            craft_case(lambda g,m:g['puzzleMounts'][0].update(continuationStateId=end_id)),
            craft_case(lambda g,m:g['puzzleMounts'].append(g['puzzleMounts'][0])),
            craft_case(lambda g,m:g.pop('puzzleMounts')),
            craft_case(lambda g,m:scope(g)['puzzle']['params']['placements'][0].update(initialState='missing')),
            craft_case(lambda g,m:scope(g)['puzzle']['params']['placements'][0]['size'].update(width=0)),
            craft_case(lambda g,m:scope(g)['puzzle']['params']['placements'][0]['states'][0].update(disabled=0)),
            craft_case(lambda g,m:scope(g)['puzzle']['params']['propEffects'][0].update(propState='missing')),
        )
        for validator in (filex_valid,pds_valid):
            self.assertTrue(validator(craft))
            for invalid_craft in invalid_cases:self.assertFalse(validator(invalid_craft))
        subprocess.check_call(['node','--input-type=module','-e',js_checks,
            json.dumps([(True,craft),*((False,x) for x in invalid_cases)]),str(worker.with_name('file-update-envelope.mjs'))],cwd=repo)
        oid_craft='request.official.'+'d'*64
        _,ticket=stage_payload(oid_craft,{**update,'expected':{'revision':7,'officialRequestId':oid_independent},'content':craft})
        result=run(oid_craft,ticket)
        self.assertEqual(result['state'],'completed',result)
        archive=folder/'data'/'8'
        self.assertEqual(json.loads((archive/'puzzle-scenes.json').read_text()),
                         {k:craft[k] for k in ('puzzleScenes','puzzleMounts')})
        self.assertNotIn('craft-cut',(archive/'playback.json').read_text())
        self.assertNotIn(entry_id,(archive/'scene-states.json').read_text())
        self.assertEqual(scene_graph_call(store,'revision',{'id':identity,'revision':8})['content'],craft)

        # A real market return hands off to the independently mounted craft,
        # with no direct shortcut to the final continuation.
        chained=deepcopy(independent)
        chain_host=chained['mainStates'][0]
        chain_host['subTransitions']=[e for e in chain_host['subTransitions']
                                       if not (e['from']==return_id and e['to']==continuation_id)]
        kite_entry,kite_complete,kite_return=[
            f'state-{x:08x}-1111-4111-8111-111111111111' for x in range(705,708)]
        chain_host['subStates'].append(st(kite_return,'연 복귀'))
        chain_host['subTransitions'].append({'from':kite_return,'to':continuation_id})
        kite=deepcopy(puzzle)
        kite.update(entryStateId=kite_entry,completionStateId=kite_complete,
                    states=[st(kite_entry,'연 시작'),st(kite_complete,'연 끝')])
        kite['transitions'][0].update({'from':kite_entry,'to':kite_complete})
        kite['puzzle']['params']['mechanics'][0]['stateId']=kite_entry
        kite['puzzle']['params']['propEffects'][0]['stateId']=kite_complete
        chained['puzzleScenes'].append(kite)
        chained['puzzleMounts']=[{**craft['puzzleMounts'][0],'stateId':return_id,'returnStateId':kite_return}]
        bad_chain=deepcopy(chained)
        bad_chain['puzzleMounts'][0]['stateId']=continuation_id
        for validator in (filex_valid,pds_valid):
            self.assertTrue(validator(chained))
            self.assertFalse(validator(bad_chain))
        subprocess.check_call(['node','--input-type=module','-e',js_checks,
            json.dumps([(True,chained),(False,bad_chain)]),str(worker.with_name('file-update-envelope.mjs'))],cwd=repo)
