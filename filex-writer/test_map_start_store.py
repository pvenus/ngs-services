from copy import deepcopy
from http.server import ThreadingHTTPServer
from threading import Thread
import json
import os
import subprocess
from test_scope_registry import UnifiedFixture
from test_prop_package_http import make
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.http_server import Handler
from project_data_service.workflow_delete_claim import PrivatePlannerClaim
from project_data_service.workflow_file_update import WorkflowFileUpdate
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from background_layer_store import BASE,CATALOG,CATALOG_SCHEMA,asset_path,dump,load,placement_receipt_path,sha,wire
from background_layer_store import MAP_START_ASSETS as ASSETS,MAP_START_META as META,MAP_PORTAL_META as PORTALS,map_start_call as call
from media_store import CinematicProjectStore
from server import Conflict

def oid(c):return 'request.official.'+c*64

class StartMapTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.seed(CinematicProjectStore(Path(tmp.name).resolve()))

    def seed(self,store,*,scaled_prop=False):
        self.store=store
        self.bid=bid='background.layers.'+'b'*64
        ids=('sky','distant-scenery','whole-ground','scene-props','left-foreground-props','right-foreground-props')
        art=[]; layout=[]
        for i,name in enumerate(ids):
            size=(4480,1040) if scaled_prop and name=='scene-props' else (300,200)
            raw=b'\x89PNG\r\n\x1a\n'+struct.pack('>I4sII',13,b'IHDR',*size)+name.encode()
            digest=sha(raw)
            self.store.write(self.store.layout_path(asset_path(bid,digest)),raw)
            art.append({'id':name,'sha256':digest,'bytes':len(raw),'width':size[0],'height':size[1]})
            layout.append({'id':name,'sha256':digest,'sourceBundleId':bid,'x':i*10,'y':25,'scale':100,'visible':True})
        row={'id':bid,'title':'폐가 입구','revision':1,'officialRequestId':oid('c'),'depthGroup':'detail-prop-sheet',
             'assets':art[:2],'placementAssets':art[2:]}
        pin={'revision':1,'officialRequestId':oid('c'),'sha256':sha(wire(row))}
        dump(self.store,f'{BASE}/{bid}/source.json',row)
        dump(self.store,CATALOG,{'schemaVersion':CATALOG_SCHEMA,'itemIds':[bid],'entries':{bid:pin}})
        self.old={'schemaVersion':'ngs.background-layer-placement.v1','projectId':'binari','bundleId':bid,
                  'revision':2,'officialRequestId':oid('d'),'updatedAt':10,'source':{'bundleId':bid,**pin},
                  'content':{'canvas':{'width':2560,'height':1440},'assets':layout,'hillZones':{'left':[],'right':[]}}}
        dump(self.store,placement_receipt_path(bid),self.old)
        self.content={'layers':[{'bundleId':bid,'placementRevision':2,'placementOfficialRequestId':oid('d')}],
                      'start':{'bundleId':bid,'x':450,'y':800}}

    def save(self,salt='a',revision=0,writer=None,content=None):
        return call(self.store,'metadata-update',{'expected':{'revision':revision,'officialRequestId':writer},
                    'officialRequestId':oid(salt),'content':self.content if content is None else content})

    def test_saved_members_and_single_start_share_one_head_without_modifying_the_source(self):
        state=self.save()
        self.assertEqual(load(self.store,META),state)
        self.assertEqual(self.save(),state)
        self.assertEqual(call(self.store,'revision',{'revision':1}),state)
        for p in state['snapshots'][self.bid]['set']['assets']:
            self.assertEqual(sha(self.store.layout_path(f'{ASSETS}/{p["sha256"]}.png').read_bytes()),p['sha256'])
        self.assertEqual(load(self.store,placement_receipt_path(self.bid)),self.old)
        newer=deepcopy(self.old);newer.update(revision=3,officialRequestId=oid('f'))
        newer['content']['assets'][2]['x']=200
        dump(self.store,placement_receipt_path(self.bid),newer)
        self.content['start']['x']=160
        changed=self.save('b',1,oid('a'))
        self.assertEqual(changed['snapshots'],state['snapshots'])
        self.assertEqual(changed['content']['start']['x'],160)
        with self.assertRaises(FileNotFoundError):
            call(self.store,'revision',{'revision':1})
        self.assertEqual(self.save('e',2,oid('b'),{'layers':[],'start':None})['snapshots'],{})
        self.assertEqual(load(self.store,placement_receipt_path(self.bid)),newer)

    def test_upscaled_prop_snapshot_uses_native_size(self):
        self.seed(self.store,scaled_prop=True)
        from background_layer_store import _placement_valid_content, _placement_verify_assets
        row=load(self.store,f'{BASE}/{self.bid}/source.json')
        placed=next(a for a in self.old['content']['assets'] if a['id']=='scene-props')
        placed['heightBand']={'start':100,'end':1040,'left':4100,'right':4480}
        _placement_valid_content(self.old['content'],self.bid)
        _placement_verify_assets(self.store,row,self.old['content']['assets'])
        placed['heightBand']['right']=4481
        with self.assertRaises(ValueError):
            _placement_verify_assets(self.store,row,self.old['content']['assets'])
        placed['heightBand']['right']=4480
        dump(self.store,placement_receipt_path(self.bid),self.old)
        state=self.save()
        props=next(p for p in state['snapshots'][self.bid]['set']['assets'] if p['id']=='scene-props')
        self.assertEqual((props['width'],props['height']),(4480,1040))
        self.assertNotIn('textureScale',props)
        raw=self.store.layout_path(f'{ASSETS}/{props["sha256"]}.png').read_bytes()
        self.assertEqual(struct.unpack_from('>II',raw,16),(4480,1040))

    def test_missing_start_stale_pin_and_cas_do_not_alter_head(self):
        with self.assertRaisesRegex(ValueError,'MAP_START_INVALID'):
            self.save('b',content={**self.content,'start':None})
        with self.assertRaisesRegex(Conflict,'MAP_START_PLACEMENT_STALE'):
            self.save('b',content={**self.content,'layers':[{**self.content['layers'][0],'placementRevision':4}]})
        self.assertIsNone(load(self.store,META))
        first=self.save()
        with self.assertRaisesRegex(Conflict,'FILE_UPDATE_REVISION_CONFLICT'):
            self.save('b')
        self.assertEqual(load(self.store,META),first)


    def portal_fixture(self, start):
        target='background.layers.'+'e'*64
        start['content']['layers'].append({**start['content']['layers'][0],'bundleId':target})
        dump(self.store,META,start)
        portal={'id':'portal-test','from':self.bid,'to':target,
                'point':{'x':500,'y':700},'arrival':{'x':350,'y':430},'range':75}
        return {'startMap':{k:start[k] for k in ('revision','officialRequestId')},'portals':[portal]}

    def recipe_fixture(self):
        if hasattr(self,'origin'):
            e=make('3')
            self.call('/v1/scopes/props/workflow/props','concept',{k:e[k] for k in ('candidate','manifest','media')})
            asset={'propId':e['manifest']['propId'],'revision':1,'sha256':e['candidate']['manifestSha256']}
        else:
            asset={'propId':'fixture-prop','revision':1,'sha256':'a'*64}
        roles=('bell','candle','relay','blocker','goal')
        return {'recipes':[{'id':'fixture-'+role,'title':'울림 '+role,'design':{'id':'binari.resonance-'+role,'revision':1},
                'resources':{k:{'on':asset if k==role else None,'off':None} for k in roles}} for role in roles]}


    def saved_recipe_fixture(self,content):
        catalog={'schemaVersion':'ngs.puzzle-production-catalog','projectId':'binari',
                 'revision':1,'officialRequestId':oid('7'),'content':content}
        dump(self.store,'map-start/puzzle-recipes.json',catalog)
        return catalog

    def ritual_fixture(self):
        start=StartMapTests.save(self)
        catalog_content=StartMapTests.recipe_fixture(self)
        catalog=StartMapTests.saved_recipe_fixture(self,catalog_content)
        published_by_role={r['design']['id'].removeprefix('binari.resonance-'):r for r in catalog_content['recipes']}
        portal=call(self.store,'metadata-update',{'target':'portals','expected':{'revision':0,'officialRequestId':None},
                    'officialRequestId':oid('8'),'content':{'startMap':{k:start[k] for k in ('revision','officialRequestId')},'portals':[]}})
        a={k:start[k] for k in ('revision','officialRequestId')}
        b={k:portal[k] for k in ('revision','officialRequestId')}
        piece=lambda id,kind,**extra: {'id':id,'kind':kind,'map':self.bid,'x':500,'y':750,'h':2,'active':True,**extra}
        design={'type':'binari.ritual-resonance','start':a,'portals':b,'maps':start['content']['layers'],
          'rules':{'grid':.5,'loss':.012,'wavelength':12,'minHeight':0,'maxHeight':6},
          'links':[{'from':'bell','to':'goal'}],
          'pieces':[piece('bell','bell',heading=0,spread=360,strength=100,range=6),
                    piece('goal','goal',required=100),piece('shade','blocker',bottom=0,radius=1,propId='',transmission=.4)],
          'modifiers':[{'from':'shade','to':'bell'}],'graphics':[]}
        production={'catalog':{k:catalog[k] for k in ('officialRequestId','revision')},
                    'recipes':[published_by_role[n['kind']] for n in design['pieces']],
                    'bindings':[{'node':n['id'],'recipeId':published_by_role[n['kind']]['id']} for n in design['pieces']]}
        design['graphics']=[{'node':n['id'],**published_by_role[n['kind']]['resources'][n['kind']]} for n in design['pieces']]
        return {'type':'binari.ritual-assembly','mapStart':a,'portals':b,'production':production,
          'puzzles':[{'id':'yard','type':design['type'],'required':True,'placement':design},
                     {'id':'dodge','type':'binari.puzzle-result','runtimeId':'dodge-minigame','required':False}],
          'effects':[{'sources':[{'puzzle':'dodge','goal':None}],'mode':'all','targetPuzzle':'yard','target':'shade','active':False}]}

    def test_ritual_head_does_not_change_start_or_portals_and_rejects_stale_details(self):
        content=self.ritual_fixture()
        before=load(self.store,META)
        portal=load(self.store,PORTALS)
        initial={'target':'ritual-assembly','expected':{'revision':0,'officialRequestId':None},'officialRequestId':oid('2'),'content':content}
        wrong=deepcopy(initial)
        wrong['content']['production']['bindings'][0]['recipeId']='fixture-goal'
        wrong['content']['production']['bindings'][1]['recipeId']='fixture-bell'
        with self.assertRaises((Conflict, ValueError)):
            call(self.store,'metadata-update',wrong)
        published=call(self.store,'metadata-update',initial)
        self.assertEqual(published,call(self.store,'metadata-update',initial))
        self.assertEqual(published,call(self.store,'revision',{'target':'ritual-assembly','revision':1}))
        self.assertEqual(published['route']['portals'],portal)
        self.assertEqual(load(self.store,META),before)
        self.assertEqual(load(self.store,PORTALS),portal)
        bad={**initial,'expected':{'revision':1,'officialRequestId':oid('2')},'officialRequestId':oid('4'),'content':deepcopy(content)}
        bad['content']['puzzles'][0]['placement']['maps'][0]['placementRevision']+=1
        with self.assertRaisesRegex(Conflict,'MAP_START_PLACEMENT_STALE'):
            call(self.store,'metadata-update',bad)
        self.assertEqual(call(self.store,'revision',{'target':'ritual-assembly','revision':1}),published)

    def test_presentation_head_does_not_modify_start_or_existing_portals(self):
        route = self.portal_fixture(self.save())
        portal_packet={'target':'portals','expected':{'revision':0,'officialRequestId':None},
                       'officialRequestId':oid('e'),'content':route}
        portals=call(self.store,'metadata-update',portal_packet)
        start=load(self.store,META)
        obstacle={'shape':'ellipse','x':410,'y':980,'width':120,'height':80,'angle':14}
        content={'mode':'3d','maps':[{'bundleId':self.bid,'strength':.8,'depthUnits':28,'obstacles':[obstacle]}]}
        packet={'target':'map-presentation','expected':{'revision':0,'officialRequestId':None},
                'officialRequestId':oid('f'),'content':content}
        state=call(self.store,'metadata-update',packet)
        self.assertEqual(call(self.store,'metadata-update',packet),state)
        self.assertEqual(call(self.store,'revision',{'target':'map-presentation','revision':1}),state)
        stale={**packet,'officialRequestId':oid('b')}
        with self.assertRaisesRegex(Conflict,'FILE_UPDATE_REVISION_CONFLICT'):
            call(self.store,'metadata-update',stale)
        unknown=deepcopy(stale)
        unknown['expected']={'revision':1,'officialRequestId':oid('f')}
        unknown['content']['maps'][0]['bundleId']='background.layers.'+'9'*64
        with self.assertRaisesRegex(Conflict,'MAP_PRESENTATION_UNKNOWN_MAP'):
            call(self.store,'metadata-update',unknown)
        self.assertEqual(load(self.store,META),start)
        self.assertEqual(load(self.store,PORTALS),portals)

    def test_portal_head_is_separate_and_pins_current_membership(self):
        content=self.portal_fixture(self.save())
        before=load(self.store,META)
        packet={'target':'portals','expected':{'revision':0,'officialRequestId':None},'officialRequestId':oid('e'),'content':content}
        state=call(self.store,'metadata-update',packet)
        self.assertEqual(state,call(self.store,'metadata-update',packet))
        self.assertEqual(state,call(self.store,'revision',{'target':'portals','revision':1}))
        self.assertEqual(load(self.store,META),before)
        following={**packet,'expected':{'revision':1,'officialRequestId':oid('e')},'officialRequestId':oid('b')}
        invalid=deepcopy(following);invalid['content']['portals'][0]['to']='background.layers.'+'a'*64
        with self.assertRaisesRegex(Conflict,'MAP_PORTAL_UNKNOWN_MAP'):
            call(self.store,'metadata-update',invalid)
        dump(self.store,META,{**before,'revision':2})
        with self.assertRaisesRegex(Conflict,'MAP_PORTAL_START_CHANGED'):
            call(self.store,'metadata-update',following)
        self.assertEqual(load(self.store,PORTALS),state)

    def test_production_catalog_still_reads_but_cannot_be_rewritten(self):
        content=StartMapTests.recipe_fixture(self)
        catalog=StartMapTests.saved_recipe_fixture(self,content)
        with self.assertRaisesRegex(ValueError,'PUZZLE_PRODUCTION_RETIRED'):
            call(self.store,'metadata-update',{'target':'puzzle-recipes','expected':{'revision':1,'officialRequestId':oid('7')},
                 'officialRequestId':oid('6'),'content':content})
        self.assertEqual(call(self.store,'revision',{'target':'puzzle-recipes','revision':1}),catalog)

class MapStartWorkflow(UnifiedFixture):
    def test_real_official_inbox_planner_worker_pds_and_canonical_readback(self):
        self.run_chain(False)

    def test_point_portals_use_the_same_official_save_pipeline(self):
        self.run_chain(True)

    def test_ritual_assembly_uses_the_same_official_save_pipeline(self):
        self.run_chain(False,ritual=True)

    def test_spatial_puzzles_use_the_same_official_pipeline_and_independent_metadata(self):
        self.run_chain(False,spatial=True)

    def run_chain(self,portals,ritual=False,spatial=False):
        store=CinematicProjectStore(self.data/'cinematics')
        store.maps_root=self.data/'maps'
        StartMapTests.seed(self,store)
        repo = Path(__file__).resolve().parents[1]
        worker = Path(os.environ.get('MAP_START_TEST_WORKERS', repo.parent/'workers'))
        db = self.root/'planner.sqlite'
        db.touch(mode=0o600)
        subprocess.check_call(["node","--input-type=module","-e",
            "import { PlannerStore } from './workflow-planner/planner.mjs'; new PlannerStore(process.argv[1]).close();",
            str(db)],cwd=repo)
        st = db.stat()
        planner = PrivatePlannerClaim(str(db), st.st_dev, st.st_ino)
        def for_scope(key,scope):
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/key/'writer_token'),'writerScope':scope})
        def factory():return for_scope('media','cinematics')
        def prop_factory():return for_scope('concept','props')
        app = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        app.workflow_file_update = WorkflowFileUpdate(planner,writer_factory=factory,prop_factory=prop_factory)
        thread = Thread(target=app.serve_forever,daemon=True)
        thread.start()
        def stop():
            app.shutdown();app.server_close();thread.join()
        self.addCleanup(stop)
        payload = {'schemaVersion':'ngs.file-update.v1','projectId':'binari',
                   'target':{'root':'canonical-files/binari/maps/start-map-workspace/map-start','path':'placement','kind':'metadata'},
                   'expected':{'revision':0,'officialRequestId':None},'content':self.content}
        if spatial or ritual or recipes:payload['target']['root']='canonical-files/binari/cinematics/map-start'
        if spatial:
            from media_store import cinematic_item_migrate
            from map_store import updating,map_base
            catalog=StartMapTests.recipe_fixture(self)
            StartMapTests.saved_recipe_fixture(self,catalog)
            cinematic_item_migrate(self.store,'maps')
            for mid,mode in ((oid('9'),'3d'),(oid('8'),'2d')):
                with updating(self.store,'maps',mid):
                    self.store.write(map_base(self.store,mid)/'1.json',wire({'schemaVersion':'ngs.map-metadata.v1',
                       'projectId':'binari','mapId':mid,'officialRequestId':mid,'revision':1,'updatedAt':1,
                       'graph':{'title':mode,'mode':mode,'layers':self.content['layers']}}))
            self.start_original=StartMapTests.save(self)
            self.portals_original=call(self.store,'metadata-update',{'target':'portals','expected':payload['expected'],
                 'officialRequestId':oid('5'),'content':{'startMap':{'revision':1,'officialRequestId':oid('a')},'portals':[]}})
            recipe=catalog['recipes'][1]
            payload['target']['path']='spatial-puzzles.'+'9'*64
            payload['content']={'mapId':oid('9'),'pieces':[{'id':'candle-first','bundleId':self.bid,'position':{'x':-1.5,'y':.5,'z':6},
               'recipeId':recipe['id'],'design':recipe['design'],'resources':recipe['resources']['candle']}]}
            old={'target':'spatial-puzzles.'+'8'*64,'expected':payload['expected'],'officialRequestId':oid('6'),
                 'content':{'mapId':oid('8'),'pieces':[]}}
            with self.assertRaisesRegex(Conflict,'SPATIAL_PUZZLE_MAP_CHANGED'):call(self.store,'metadata-update',old)
            forged=deepcopy(payload['content'])
            forged['pieces'][0]['recipeId']='missing-recipe'
            with self.assertRaisesRegex(Conflict,'SPATIAL_PUZZLE_RECIPE_CHANGED'):
                call(self.store,'metadata-update',{'target':payload['target']['path'],'expected':payload['expected'],'officialRequestId':oid('6'),'content':forged})
        if ritual:
            payload['target']['path']='ritual-assembly'
            payload['content']=StartMapTests.ritual_fixture(self)
        if portals:
            start=StartMapTests.save(self)
            payload['target']['path']='portals'
            payload['content']=StartMapTests.portal_fixture(self,start)
        script = r"""
import {PlannerStore,pollOnce} from './workflow-planner/planner.mjs';
import {openOfficialInbox} from './request-service/official-inbox.mjs';
import {fileUpdateRef} from './workflow-planner/file-update-envelope.mjs';
import assert from 'node:assert/strict';
const [db,inboxDb,url,workerPath,raw]=process.argv.slice(1), payload=JSON.parse(raw);
const {runManifestMutationFromPath}=await import(workerPath);
const inbox=openOfficialInbox(inboxDb);
const reg=inbox.register({sourceId:'local',requestType:'file.update',idempotencyKey:'placement-fixture',payload});
assert.equal(reg.status,'registered');
const store=new PlannerStore(db);
const rs={call:async(tool,v)=>{
 if(tool==='request_workflow_list')return inbox.workflowList(v);
 if(tool==='request_update_status')return inbox.updateStatus(v);
 throw Error(tool);
}};
const accepted=await pollOnce(store,rs);
assert.equal(accepted.pollError,false);
const task=store.db.prepare('SELECT task_id,worker_type FROM workflow_tasks WHERE official_request_id=?').get(reg.officialRequestId);
assert.equal(task?.worker_type,'file');
async function call(path, body){
 const r=await fetch(url+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 const data=await r.json();
 assert.equal(r.status,200,JSON.stringify(data));
 return data;
}
const result=await runManifestMutationFromPath({dbPath:db,officialRequestId:reg.officialRequestId,taskId:task.task_id,
 operation:'file.update',pds:{updateExactMetadata:claim=>call('',{claim})}});
assert.equal(result.state,'completed',JSON.stringify(result));
assert.equal(result.resultRef,fileUpdateRef(payload));
const receipt=await call('/result',{officialRequestId:reg.officialRequestId});
assert.deepEqual(receipt,{ok:true,resultRef:fileUpdateRef(payload)});
console.log(JSON.stringify(reg));
store.close();
"""
        registered=json.loads(subprocess.check_output(['node','--input-type=module','-e',script,
             str(db),str(self.root/'inbox.sqlite'),f'http://127.0.0.1:{app.server_port}/v1/storage/workflow-file-update',
             (worker/'workflow-production/file/cinematic-playback-worker.mjs').resolve().as_uri(),
             json.dumps(payload)],cwd=repo))
        receipt=json.loads(self.call('/v1/scopes/cinematics/workflow/map-start/revision','media',{'revision':1,**({'target':payload['target']['path']} if payload['target']['path']!='placement' else {})}))
        self.assertEqual(receipt['officialRequestId'],registered['officialRequestId'])
        self.assertEqual(receipt['content'],payload['content'])
        self.assertEqual(receipt,load(self.store,'map-start/'+payload['target']['path']+'.json'))
        if not (spatial or ritual or recipes):
            filename=payload['target']['path']+'.json'
            self.assertEqual(receipt,json.loads((self.data/'maps'/'start-map-workspace'/'map-start'/filename).read_text()))
            self.assertFalse((self.data/'cinematics'/'map-start'/filename).exists())
        if spatial:
            self.assertEqual(load(self.store,META),self.start_original)
            self.assertEqual(load(self.store,PORTALS),self.portals_original)
            self.assertEqual(receipt['schemaVersion'],'ngs.map-spatial-puzzles')
        self.assertEqual(load(self.store,placement_receipt_path(self.bid)),self.old)
