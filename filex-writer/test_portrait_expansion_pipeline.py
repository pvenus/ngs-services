"""Sterile Filex/PDS claim-bound publishing fixture, including superseded tasks."""
from base64 import b64encode
import json
import sqlite3
from hashlib import sha256
from types import SimpleNamespace

from test_scope_registry import UnifiedFixture
from test_prop_package_http import png
from ownership_plan import plan
from fenced_store import ScopedNPCStore
from npc_store import digest,encoded
from project_data_service.workflow_named_portrait import WorkflowPortraitProduction,EXPANSION_SCHEMA,SIX_EXPANSION_SCHEMA,SIX_RAW_SCHEMA,PROD_TYPE
from project_data_service.workflow_delete_claim import PrivatePlannerClaim,ClaimDenied
from project_data_service.filex_cas_transport import FilexCASTransport

class Expansion(UnifiedFixture):
    def test_expansion_pin_geometry_newest_and_group_delete(self):
        s=ScopedNPCStore(self.data/'npcs');owner='npc.fixture';folder=owner+'/'
        center=png(12,8,120);pin=sha256(center).hexdigest();aid=pin+'.png'
        representative=png(12,8,119);rep=sha256(representative).hexdigest()+'.png'
        meta={'id':owner,'portraitSets':{'representative':{'portraitAssetId':rep},'idle':{'portraitAssetId':aid}},
              'activePortraitId':rep,'portraits':[{'assetId':rep},{'assetId':aid}]}
        s.write(s.safe(folder+'metadata.json'),encoded(meta))
        s.write(s.safe('metadata.json'),encoded({'characterOrder':[owner],'_pdsCurrent':{'revision':1}}))
        s.write(s.safe(s.state_path(owner)),encoded({'npcId':owner,'state':'active','generationId':'9'*48}))
        manifest=plan(owner,{'metadata.json':meta})
        for path,row in manifest['slots'].items():s.write(s.safe(folder+path),center if row['assetId']==aid else representative)
        s.write(s.safe(folder+'.owned-assets.json'),encoded(manifest))
        path=self.root/'plan.db'
        db=sqlite3.connect(path);self.addCleanup(db.close);path.chmod(0o600)
        db.executescript("""
        CREATE TABLE workflow_runs(official_request_id,project_id,request_type,schema_version,state,reason,payload,payload_sha256,registered_at);
        CREATE TABLE workflow_tasks(official_request_id,task_id,task_key,task_type,worker_type,depends_on_task_id,task_input,status,result_ref,updated_at,retry_count DEFAULT 0,retry_limit DEFAULT 3,save_started_at,depends_on_task_id_2,depends_on_task_id_3,depends_on_task_id_4,depends_on_task_id_5);
        """)
        planner=PrivatePlannerClaim(str(path),path.stat().st_dev,path.stat().st_ino)
        def factory():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'npc'/'writer_token'),'writerScope':'npc'})
        svc=WorkflowPortraitProduction(planner,SimpleNamespace(store=SimpleNamespace(factory=factory)))
        self.assertTrue(svc.ready())
        source='standard-idle'
        req_body={'schemaVersion':EXPANSION_SCHEMA,'projectId':'binari','npcId':owner,'portraits':[{'id':source,'sha256':pin}]}
        def task(ch,n,stage,d,dep=None,*,schema=EXPANSION_SCHEMA):
            body=dict(req_body,schemaVersion=schema)
            oid='request.official.'+ch*64
            key='portrait8raw_0_'+d if schema==SIX_RAW_SCHEMA else 'portrait8p_0_'+stage.replace('-','_')+'_'+d
            tid='workflow.task.'+digest([oid,key]);stamp=max(2,n)
            db.execute('INSERT INTO workflow_runs SELECT ?,?,?,?,?,?,?,?,? WHERE NOT EXISTS(SELECT 1 FROM workflow_runs WHERE official_request_id=?)',
                (oid,'binari','npc.portrait.eight-way',schema,'planned',None,encoded(body).decode(),digest(body),n,oid))
            lane='postprocess' if stage in ('quarter','pixel','sprite-quarter','sprite-pixel') else 'image'
            inp={'npcId':owner,'sourceId':source,'sourceSha256':pin,'stage':stage,'direction':d}
            if schema==SIX_RAW_SCHEMA:inp['raw']=True
            db.execute('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?,0,3,NULL,NULL,NULL,NULL,NULL)',(oid,tid,key,PROD_TYPE,lane,dep,encoded(inp).decode(),'running',None,stamp));db.commit()
            return {'officialRequestId':oid,'taskId':tid,'projectId':'binari','payloadSha256':digest(body),'claimStamp':stamp}
        def build(c,color,raw_draft=False):
            b=svc.operate('read',{'claim':c})
            out=png(12,8,color) if raw_draft else png(b['width'],b['height'],color)
            return out,{'basis':b['basis'],'base64':b64encode(out).decode(),'sha256':sha256(out).hexdigest()},b
        def publish(c,a):return svc.operate('publish',{'claim':c,'artifact':a})
        ordinal=0
        dirs=('center','n','ne','e','se','s','sw','w','nw')
        completed={}
        for d in dirs:
            last=None;upstream=pin
            for stage in (('quarter','pixel-source','pixel') if d=='center' else ('original','quarter','pixel-source','pixel')):
                c=task('a',1,stage,d,last)
                out,a,b=build(c,2+ordinal,raw_draft=stage=='pixel-source');ordinal+=1
                self.assertEqual((b['width'],b['height']),(12,8) if stage=='original' else (3,2))
                self.assertEqual(b['reference']['sha256'],upstream)
                self.assertEqual(publish(c,a)['resultRef'],f'binari/npcs/{owner}/assets/portraits/expansions/{source}/{d}/{stage}.png')
                last=c['taskId'];upstream=a['sha256'];completed[(d,stage)]=out
        group=lambda:json.loads(s.safe(folder+'metadata.json').read_bytes())['portraitExpansions'][source]
        self.assertEqual(sum(map(len,group()['directions'].values())),35)
        self.assertEqual(db.execute("SELECT count(*) FROM workflow_tasks WHERE status='completed'").fetchone()[0],35)
        self.assertEqual(s.safe(folder+'assets/portraits/idle/portrait.png').read_bytes(),center)
        prior_group=group()
        for d in ('n','ne','se','s','sw','nw'):
            c=task('0',2,'original',d,schema=SIX_RAW_SCHEMA)
            b=svc.operate('read',{'claim':c})
            self.assertTrue(b['raw'])
            self.assertEqual(b['reference']['sha256'],pin)
            # Provider bytes and dimensions are not rewritten, even if their canvas differs from the source.
            raw=png(14,9,65)
            a={'basis':b['basis'],'base64':b64encode(raw).decode(),'sha256':sha256(raw).hexdigest()}
            slot=f"assets/portraits/raw-expansions/{c['officialRequestId']}/{source}/{d}.png"
            self.assertEqual(publish(c,a)['resultRef'],f'binari/npcs/{owner}/{slot}')
            self.assertEqual(s.safe(folder+slot).read_bytes(),raw)
        self.assertEqual(group(),prior_group)
        self.assertEqual(s.safe(folder+'assets/portraits/expansions/'+source+'/ne/pixel.png').read_bytes(),
                         completed[('ne','pixel')])
        from workflow_native_media import source_binding
        pin_done={'sourceId':source,'sourceSha256':pin,'officialRequestId':'request.official.'+'a'*64}
        anim_oid='request.official.'+'e'*64
        stage='motion_'+sha256(b'walk').hexdigest()[:16]+'_e'
        binding={'officialRequestId':anim_oid,'taskId':'workflow.task.'+digest([anim_oid,'animation_'+stage]),
                 'projectId':'binari','npcId':owner,'payloadSha256':'f'*64,'motion':'walk','direction':'e',
                 'posePreset':'idle','assetSetSha256':'8'*64,'regeneration':True,'portraitExpansion':pin_done}
        # Real exact PDS claim and Filex TCP calls: legacy or partially
        # generated directions cannot silently become animation inputs.
        from project_data_service.workflow_native_media import NativeMedia
        from project_data_service.pds_owned_transport import OwnedNPCTransport
        from project_data_service.filex_npc_authority import FilexCurrentNPC
        from project_data_service.filex_npc_store import FilexNPCStore
        from unittest.mock import patch
        mobile={'presetId':'walk','posePreset':'idle','assetSetSha256':'8'*64}
        req={'schemaVersion':'ngs.npc-animation.regenerate.v3','projectId':'binari',
             'npcId':owner,'motionSelection':[mobile],'portrait':pin_done}
        ph=digest(req); binding['payloadSha256']=ph
        anim_claim={k:binding[k] for k in ('officialRequestId','taskId','projectId','npcId','payloadSha256')}
        anim_claim['claimStamp']=11
        db.execute('INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?)',
                   (anim_oid,'binari','npc.animation.regenerate',req['schemaVersion'],'planned',None,encoded(req).decode(),ph,10))
        motion_input={'npcId':owner,'direction':'e','motion':'walk','posePreset':'idle','assetSetSha256':'8'*64,'output':'native-png'}
        db.execute('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?,0,3,NULL,NULL,NULL,NULL,NULL)',
                   (anim_oid,binding['taskId'],'animation_'+stage,'npc.animation-native-png','animation',None,
                    encoded(motion_input).decode(),'running',None,11));db.commit()
        def owned():
            return OwnedNPCTransport({'scope':'npc','schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'npc'/'writer_token'),'writerScope':'npc'})
        media=NativeMedia(FilexCurrentNPC(FilexNPCStore(owned)),planner)
        with patch.object(media,'_selected_source',return_value={'referenceSha256':'a'*64,'referencePresetHash':'b'*64}):
            inputs=media.run('animation','read',{'claim':anim_claim})
            source_bytes=media.run('animation','asset',{'claim':anim_claim,'assetId':inputs['portraitAssetId']})
        self.assertEqual(source_bytes,completed[('e','pixel')])
        from test_workflow_native_media_http import NativeFixture
        generated,frames=NativeFixture.raw(self,anim_claim,count=2,width=48,height=32)
        generated['artifact']['source']={k:inputs[k] for k in ('generationId','portraitAssetId','resultBasisSha256')}
        with patch.object(media,'_selected_source',return_value={'referenceSha256':'a'*64,'referencePresetHash':'b'*64}):
            self.assertEqual(media.run('animation','publish',generated),{'ok':True})
        frame_claim={**anim_claim,'taskId':'workflow.task.'+digest([anim_oid,'frames_'+stage]),'claimStamp':12}
        db.execute("UPDATE workflow_tasks SET status='completed',result_ref=task_id WHERE task_id=?",(anim_claim['taskId'],))
        frame_input={**motion_input,'input':motion_input['output']};del frame_input['output']
        db.execute('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?,0,3,NULL,NULL,NULL,NULL,NULL)',
                   (anim_oid,frame_claim['taskId'],'frames_'+stage,'npc.frames-postprocess','postprocess',anim_claim['taskId'],
                    encoded(frame_input).decode(),'running',None,12));db.commit()
        with patch.object(media,'_selected_source',return_value={'referenceSha256':'a'*64,'referencePresetHash':'b'*64}):
            view=media.run('frames','read',{'claim':frame_claim})
            self.assertEqual(media.run('frames','publish',NativeFixture.corrected(self,frame_claim,view['sequence'])),{'ok':True})
        db.execute("UPDATE workflow_tasks SET status='completed' WHERE official_request_id=?",(anim_oid,));db.commit()
        self.assertEqual(inputs['portraitAssetId'],sha256(completed[('e','pixel')]).hexdigest()+'.png')
        self.assertNotEqual(inputs['portraitAssetId'],sha256(completed[('e','original')]).hexdigest()+'.png')
        self.assertNotEqual(source_binding(anim_oid,'e','walk','idle','8'*64,pin_done),
                            source_binding(anim_oid,'e','walk','idle','8'*64,'idle'))
        with self.assertRaises(ValueError):
            s.workflow_media_read('animation',{**binding,'portraitExpansion':{**pin_done,'officialRequestId':anim_oid}})
        ordinal=0
        dirs=('center','n','ne','se','s','sw','nw')
        completed={}
        for d in dirs:
            last=None;upstream=pin;original_task=None;original_sha=None
            for stage in (('quarter','pixel-source','pixel') if d=='center' else ('original','quarter','pixel-source','pixel','sprite-quarter','sprite-pixel')):
                sprite=stage in ('sprite-quarter','sprite-pixel')
                c=task('7',2,stage,d,original_task if sprite else last,schema=SIX_EXPANSION_SCHEMA)
                out,a,b=build(c,2+ordinal,raw_draft=stage=='pixel-source');ordinal+=1
                self.assertEqual((b['width'],b['height']),(12,8) if stage=='original' else (3,2))
                self.assertEqual(b['reference']['sha256'],original_sha if sprite else upstream)
                self.assertEqual(publish(c,a)['resultRef'],f'binari/npcs/{owner}/assets/portraits/expansions/{source}/{d}/{stage}.png')
                last=c['taskId'];upstream=a['sha256'];completed[(d,stage)]=out
                if stage=='original':original_task=last;original_sha=upstream
        group=lambda:json.loads(s.safe(folder+'metadata.json').read_bytes())['portraitExpansions'][source]
        self.assertEqual(sum(map(len,group()['directions'].values())),39)
        self.assertEqual(db.execute("SELECT count(*) FROM workflow_tasks WHERE status='completed'").fetchone()[0],82)
        self.assertEqual(s.safe(folder+'assets/portraits/idle/portrait.png').read_bytes(),center)
        pin_done={**pin_done,'officialRequestId':'request.official.'+'7'*64}
        # Named V2V must read the 1/4 and pixel assets even when sprite-only
        # variants coexist. Side views keep using their selected diagonals.
        saved=s.safe(folder+'metadata.json').read_bytes()
        for track in ('quarter','pixel'):
            for d in ('n','ne','e','se','s','sw','w','nw'):
                side={'e':'se','w':'sw'}.get(d)
                slot=sha256((track+':walk').encode()).hexdigest()[:16]
                anim={**binding,'direction':d,'portraitExpansion':pin_done,'finalOnly':True,
                      'taskId':'workflow.task.'+digest([anim_oid,'animation_motion_'+slot+'_'+d]),
                      'animation':{'id':'animation.'+sha256(b'walk').hexdigest(),'name':'Walk','sourcePresentation':track},
                      **({'portraitSourceDirection':side} if side else {})}
                view=s.workflow_media_read('animation',anim)
                self.assertEqual(view['portraitAssetId'],sha256(completed[(side or d,track)]).hexdigest()+'.png')
                self.assertNotEqual(view['portraitAssetId'],sha256(completed[(side or d,'sprite-'+track)]).hexdigest()+'.png')
        self.assertEqual(s.safe(folder+'metadata.json').read_bytes(),saved)
        docs=s.documents_unlocked(owner)
        incomplete=json.loads(saved)
        del incomplete['portraitExpansions'][source]['directions']['n']['pixel-source']
        with self.assertRaisesRegex(ValueError,'complete portrait direction required'):
            s._regen_expanded_portrait(owner,docs,incomplete,pin_done,'n','quarter',diagonal=True)
        changed=json.loads(saved)
        changed['portraitExpansions'][source]['directions']['n']['quarter']['sourceSha256']='0'*64
        with self.assertRaisesRegex(ValueError,'portrait expansion provenance'):
            s._regen_expanded_portrait(owner,docs,changed,pin_done,'n','quarter',diagonal=True)
        # The one-direction request starts from the same center, stages both branches
        # privately, and publishes only when all six results are available.
        repair_oid='request.official.'+'f'*64
        schema='ngs.npc-portrait-regenerate-direction'
        req={'schemaVersion':schema,'projectId':'binari','npcId':owner,'portrait':pin_done,
             'target':{'direction':'n','sha256':sha256(completed[('n','original')]).hexdigest()}}
        db.execute('INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?)',
            (repair_oid,'binari','npc.portrait.regenerate-direction',schema,'planned',None,encoded(req).decode(),digest(req),20))
        original_group=group()
        parent=None;expected=pin;new={};original_task=None;original_sha=None
        for i,step in enumerate(('original','quarter','pixel-source','pixel','sprite-quarter','sprite-pixel')):
            key='portrait8p_0_'+step.replace('-','_')+'_n';tid='workflow.task.'+digest([repair_oid,key])
            stamp=21+i;sprite=step in ('sprite-quarter','sprite-pixel');lane='postprocess' if step in ('quarter','pixel') or sprite else 'image'
            inp={'npcId':owner,'sourceId':source,'sourceSha256':pin,'stage':step,'direction':'n',
                 'repair':{'portraitRequestId':pin_done['officialRequestId'],'targetSha256':req['target']['sha256']}}
            db.execute('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?,0,3,NULL,NULL,NULL,NULL,NULL)',
                        (repair_oid,tid,key,PROD_TYPE,lane,original_task if sprite else parent,encoded(inp).decode(),'running',None,stamp));db.commit()
            c={'officialRequestId':repair_oid,'taskId':tid,'projectId':'binari','payloadSha256':digest(req),'claimStamp':stamp}
            out,a,scope=build(c,210+i)
            self.assertEqual(scope['reference']['sha256'],original_sha if sprite else expected)
            self.assertEqual(scope['repair']['targetSha256'],req['target']['sha256'])
            if i==5:
                from portrait_assets import portrait_production
                from server import Conflict
                with self.assertRaises(Conflict):portrait_production(s,{**inp,'registeredAt':20,'officialRequestId':repair_oid},{**a,'basis':'0'*64})
                self.assertEqual(group(),original_group)
            self.assertTrue(publish(c,a)['ok'])
            expected=a['sha256'];new[step]=out;parent=tid
            if step=='original':original_task=parent;original_sha=expected
            if i<5:
                self.assertEqual(group(),original_group)
                self.assertEqual(s.safe(folder+'assets/portraits/expansions/'+source+'/n/'+step+'.png').read_bytes(),completed[('n',step)])
        for d in dirs:
            if d!='n':self.assertEqual(group()['directions'][d],original_group['directions'][d])
        for step,out in new.items():
            self.assertEqual(s.safe(folder+'assets/portraits/expansions/'+source+'/n/'+step+'.png').read_bytes(),out)
        self.assertEqual(group()['officialRequestId'],original_group['officialRequestId'])
        self.assertEqual(s.safe(folder+'assets/portraits/idle/portrait.png').read_bytes(),center)
        # Existing broad expansion digest remains usable and resolves the new target bytes only.
        with s.lock():
            d=s.documents_unlocked(owner)
            self.assertTrue(d[folder+'metadata.json']['portraitExpansions'][source]['directions']['n'])
        delayed=task('b',2,'original','s');_,stale,_=build(delayed,91)
        fresh=task('c',3,'quarter','center');out,good,_=build(fresh,92);publish(fresh,good)
        self.assertEqual(set(group()['directions']),{'center'})
        self.assertEqual(group()['registeredAt'],3)
        with self.assertRaises(ValueError):
            s.workflow_media_read('animation',{**binding,'portraitExpansion':{**pin_done,
                'officialRequestId':'request.official.'+'c'*64}})

        self.assertFalse(s.safe(folder+'assets/portraits/expansions/'+source+'/s/pixel.png').exists())
        with self.assertRaises(Exception):publish(delayed,stale)
        self.assertEqual(s.safe(folder+'assets/portraits/idle/portrait.png').read_bytes(),center)
        # Six-way siblings are both claim-bound to the exact directional original
        # and publish before the ordinary quarter is even seeded.
        raw_claim=task('d',4,'original','n',schema=SIX_EXPANSION_SCHEMA)
        _,a,_=build(raw_claim,95);publish(raw_claim,a)
        origin=a['sha256']
        sprite_paths=[]
        for i,stage in enumerate(('sprite-pixel','sprite-quarter')):
            claim=task('d',4,stage,'n',raw_claim['taskId'],schema=SIX_EXPANSION_SCHEMA)
            sprite,a,b=build(claim,96+i)
            self.assertEqual((b['width'],b['height']),(3,2))
            self.assertEqual(b['reference']['sha256'],origin)
            result=publish(claim,a)
            sprite_path=result['resultRef'].removeprefix('binari/npcs/')
            self.assertEqual(s.safe(sprite_path).read_bytes(),sprite)
            self.assertEqual(group()['directions']['n'][stage]['sourceSha256'],origin)
            sprite_paths.append(sprite_path)
        self.assertEqual(set(group()['directions']['n']),{'original','sprite-pixel','sprite-quarter'})
        fresh=task('1',5,'quarter','center');out,good,_=build(fresh,103);publish(fresh,good)
        self.assertTrue(all(not s.safe(p).exists() for p in sprite_paths))
        command={'operationId':'workflow.task.'+'f'*64,'target':{'root':'canonical-files/binari/npcs/portrait-groups','path':owner+'/'+source,'kind':'directory'},'expected':{'sourceSha256':pin}}
        deleted=json.loads(self.call('/v1/scopes/npc/storage/delete-target','npc',command))
        archive='.versions/portrait-group-'+deleted['recoveryId']
        self.assertEqual(s.safe(archive+'/assets/portraits/expansions/'+source+'/center/quarter.png').read_bytes(),out)
        self.assertEqual(s.safe(folder+'assets/portraits/representative/portrait.png').read_bytes(),representative)
        self.assertEqual(s.safe(folder+'assets/animation-sequences/idle/walk/e/raw-0.png').read_bytes(),frames[0])

    def test_direct_portrait_uses_request_text_and_creates_no_planning_document(self):
        from test_npc_portrait_group_delete import PortraitDelete
        from npc_planning_markdown import planning_write_bytes
        from project_data_service.workflow_cinematic import Denied
        from project_data_service.workflow_named_portrait import WorkflowNamedPortrait, ADD_SCHEMA
        s,owner,_=PortraitDelete.setup_npc(self);prefix=owner+'/'
        meta=s.documents_unlocked(owner)[prefix+'metadata.json']
        reference='category.art'
        meta['planningCategoryOrder']=[reference]
        meta.update(name='테스트 NPC',role='마을 주민',slug='fixture')
        art={'id':reference,'uuid':'art','name':'공용 아트','planningRole':'portrait.art','content':'짙은 먹색과 한지 질감.'}
        for fn,raw in planning_write_bytes('planning/'+reference+'.json',art).items():
            s.write(s.safe(prefix+fn),raw)
        s.write(s.safe(prefix+'metadata.json'),encoded(meta))
        docs={k.removeprefix(prefix):v for k,v in s.documents_unlocked(owner).items() if k.startswith(prefix)}
        s.write(s.safe(prefix+'.owned-assets.json'),encoded(plan(owner,docs)))
        path=self.root/'direct.db';db=sqlite3.connect(path);self.addCleanup(db.close);path.chmod(0o600)
        db.executescript("""
        CREATE TABLE workflow_runs(official_request_id,project_id,request_type,schema_version,state,reason,payload,payload_sha256,registered_at);
        CREATE TABLE workflow_tasks(official_request_id,task_id,task_key,task_type,worker_type,depends_on_task_id,task_input,status,result_ref,updated_at,save_started_at);
        """)
        planner=PrivatePlannerClaim(str(path),path.stat().st_dev,path.stat().st_ino)
        def factory():
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'npc'/'writer_token'),'writerScope':'npc'})
        svc=WorkflowNamedPortrait(planner,SimpleNamespace(store=SimpleNamespace(factory=factory)))
        inp={'npcId':owner,'key':'focused','name':'집중','requirements':'턱을 당기고 오른쪽을 바라봅니다.\n기존 의복은 그대로 둡니다.'}
        oid='request.official.'+'d'*64;body={'schemaVersion':'ngs.npc-portrait-add.v3','projectId':'binari',**inp}
        tid='workflow.task.'+digest([oid,'npc_portrait_add']);ph=digest(body)
        db.execute('INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?)',
                   (oid,'binari','npc.portrait.add','ngs.npc-portrait-add.v3','planned',None,encoded(body).decode(),ph,1))
        db.execute('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?,NULL)',
                   (oid,tid,'npc_portrait_add','npc.portrait.add','image',None,encoded(inp).decode(),'running',None,2));db.commit()
        claim={'officialRequestId':oid,'taskId':tid,'projectId':'binari','payloadSha256':ph,'claimStamp':2}
        before={p:x for p,x in s.owner_files(owner).items() if '/planning/' in p}
        from project_data_service.workflow_delete_claim import ClaimDenied
        with self.assertRaises((Denied,ClaimDenied)):svc.operate('read',{'claim':claim,'folderKey':'np-'+tid.rsplit('.',1)[1][:40]})
        self.assertEqual(before,{p:x for p,x in s.owner_files(owner).items() if '/planning/' in p})

        old_rows=s.documents_unlocked(owner)[prefix+'metadata.json']['namedPortraits'].copy()
        # Two new requests can have exactly the same visible name as the
        # existing portrait but each claims its own independent directory.
        v4={k:v for k,v in inp.items() if k!='key'}
        new_plates={}
        for n,char in enumerate('ef',130):
            request='request.official.'+char*64
            ticket='workflow.task.'+digest([request,'npc_portrait_add'])
            key='np-'+ticket.rsplit('.',1)[1][:40]
            body={'schemaVersion':ADD_SCHEMA,'projectId':'binari',**v4};ph=digest(body)
            db.execute('INSERT INTO workflow_runs VALUES(?,?,?,?,?,?,?,?,?)',
                       (request,'binari','npc.portrait.add',ADD_SCHEMA,'planned',None,encoded(body).decode(),ph,1))
            db.execute('INSERT INTO workflow_tasks VALUES(?,?,?,?,?,?,?,?,?,?,NULL)',
                       (request,ticket,'npc_portrait_add','npc.portrait.add','image',None,encoded(v4).decode(),'running',None,n));db.commit()
            claim={'officialRequestId':request,'taskId':ticket,'projectId':'binari','payloadSha256':ph,'claimStamp':n}
            with self.assertRaises(Denied):svc.operate('read',{'claim':claim})
            with self.assertRaises(Denied):svc.operate('read',{'claim':claim,'folderKey':'focused'})
            packet={'claim':claim,'folderKey':key}
            data=svc.operate('read',packet)
            self.assertEqual(data['key'],key)
            self.assertEqual(data['poseDirection'],inp['requirements'])
            self.assertEqual(data['artDirection'],art['content'])
            new_img=png(12,8,n)
            artifact={'basis':data['basis'],'base64':b64encode(new_img).decode(),'sha256':sha256(new_img).hexdigest()}
            with self.assertRaises(Denied):svc.operate('publish',{**packet,'folderKey':'focused','artifact':artifact})
            result=svc.operate('publish',{**packet,'artifact':artifact})
            self.assertEqual(result['resultRef'],f'binari/npcs/{owner}/assets/portraits/{key}/image.png')
            new_plates[key]=new_img
        self.assertEqual(len(new_plates),2)
        for key,new_img in new_plates.items():
            self.assertEqual(s.safe(prefix+'assets/portraits/'+key+'/image.png').read_bytes(),new_img)
        rows=s.documents_unlocked(owner)[prefix+'metadata.json']['namedPortraits']
        self.assertEqual({k:v for k,v in rows.items() if k not in new_plates},old_rows)
        self.assertEqual({k:rows[k]['name'] for k in new_plates},{k:inp['name'] for k in new_plates})
        self.assertFalse(s.safe(prefix+'assets/portraits/focused/image.png').exists())
        self.assertEqual(db.execute("SELECT count(*) FROM workflow_tasks WHERE status='completed'").fetchone()[0],2)
