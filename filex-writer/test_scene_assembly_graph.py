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
const [path,officialRequestId,body]=process.argv.slice(1),payload=JSON.parse(body),s=new PlannerStore(path);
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
        prop_instance='prop-'+'1'*32
        zone_instance='zone-'+'2'*32
        map_objects={'props':[{'id':prop_instance,'propDocumentId':prop_id,'backgroundId':map_bindings[0]['backgroundId'],
                               'title':'온이의 태항아리','x':450,'y':700,'behavior':'inspect',
                               'activationStateId':one,'deactivationStateId':two,
                               'endSceneOn':{'stateId':one,'when':'close'}}],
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
                p['content']['mapBindings']=map_bindings
                p['content']['mapArrivals']=map_arrivals
                p['content']['mapWarps']=map_warps
                p['content']['mapObjects']=map_objects
                parent=p['content']['mainStates'][0]
                parent.update(entryStateId=one,exitStateId=two,
                              subStates=[{'id':one,'title':'내부 시작','x':0,'y':0},
                                         {'id':two,'title':'내부 종료','x':230,'y':0,'movementLocked':True,
                                          'onEnterActions':[{'type':'align'},{'type':'walk','durationMs':2000,'direction':'ne'}]}],
                              subTransitions=[{'from':one,'to':two}])
            return oid,subprocess.check_output(['node','--input-type=module','-e',stage_script,str(db),oid,json.dumps(p)],cwd=repo,text=True).strip()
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
        self.assertEqual(nested['mainStates'][0]['exitStateId'],two)
        self.assertEqual(nested['mainStates'][0]['subStates'][1]['id'],two)
        self.assertNotIn('parentId',nested['mainStates'][0]['subStates'][1])
        self.assertEqual(nested['mainStates'][0]['subTransitions'][0],{'from':one,'to':two})
        self.assertEqual(json.loads((folder/'data'/'2'/'dialogue-bindings.json').read_text()),{'storyId':story,'dialogueBindings':bindings})
        self.assertEqual(json.loads((folder/'data'/'2'/'actor-bindings.json').read_text()),{'actorBindings':actor_bindings})
        self.assertEqual(json.loads((folder/'data'/'2'/'map-bindings.json').read_text()),{'mapBindings':map_bindings,'mapArrivals':map_arrivals,'mapWarps':map_warps})
        self.assertEqual(json.loads((folder/'data'/'2'/'map-objects.json').read_text()),{'mapObjects':map_objects})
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
        self.assertFalse(any('.receipt.json' in name for name in paths))
