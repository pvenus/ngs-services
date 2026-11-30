"""Use the existing authenticated Filex test service; no real model or database writes."""
import hashlib
import unittest

from native_pixel_direction import named_animation as canonical
from ownership_plan import plan
from npc_document import decode
import test_workflow_motion_regeneration as old
from test_workflow_native_media_http import image
from test_workflow_native_media_http import digest,encoded

def identity(name):return {'id':'animation.'+hashlib.sha256(name.lower().encode()).hexdigest(),'name':name}
def asset(b):return hashlib.sha256(b).hexdigest()+'.png'

class NamedItem(old.RegenerationTests):
    def prepare_source(self, distinct=False, six=False):
        owner=self.owner;p=owner+'/';s=self.writer
        with s.lock():
            docs=s.documents_unlocked();meta=docs[p+'metadata.json'];root=docs['metadata.json']
            center=s.safe(p+'assets/portraits/representative/portrait.png').read_bytes()
            center_aid=asset(center);stamp='request.official.'+'a'*64
            sid='standard-representative';pin={'sourceId':sid,'sourceSha256':center_aid[:-4],'officialRequestId':stamp}
            ref=image(36,24,10);quarter=image(36,24,11)
            data={asset(ref):ref,asset(quarter):quarter}
            groups={}
            for i,d in enumerate(('center','n','ne','e','se','s','sw','w','nw')):
                if six and d in ("e","w"):continue

                if distinct:
                    ref,quarter=image(36,24,40+i),image(36,24,60+i)
                    data.update({asset(ref):ref,asset(quarter):quarter})
                stages={};prev=center_aid
                for k in (('quarter','pixel-source','pixel') if d=='center' else ('original','quarter','pixel-source','pixel')):
                    ref_aid=asset(quarter if k=='quarter' else ref)
                    stages[k]={'assetId':ref_aid,'sourceSha256':prev[:-4],'officialRequestId':stamp,'width':36,'height':24}
                    prev=ref_aid
                groups[d]=stages
            meta={**meta,'portraitExpansions':{sid:{'sourceSha256':pin['sourceSha256'],'officialRequestId':stamp,
                                                       'registeredAt':1,'directions':groups}}}
            docs[p+'metadata.json']=meta
            manifest=plan(owner,{k.removeprefix(p):v for k,v in docs.items() if k.startswith(p)})
            for path,row in manifest['slots'].items():
                if path.startswith('assets/portraits/expansions/'):s.write(s.safe(p+path),data[row['assetId']])
            s.write(s.safe(p+'metadata.json'),encoded(meta))
            doc=decode(docs);doc.pop('_pdsCurrent',None)
            s.write(s.safe('metadata.json'),encoded({**root,'_pdsCurrent':{**root['_pdsCurrent'],'documentHash':digest(doc)}}))
            s.write(s.safe(p+'.owned-assets.json'),encoded(manifest))
        return pin

    def packet_named(self,label,source,salt='1',direction='e',source_direction=None):
        a=self.bind('animation',salt,animation=label,portraitExpansion=source,direction=direction)
        if source_direction:a['portraitSourceDirection']=source_direction
        if 'sourcePresentation' in label:
            variant=hashlib.sha256((label['sourcePresentation']+':'+a['motion']).encode()).hexdigest()[:16]
            a['taskId']='workflow.task.'+digest([a['officialRequestId'],'animation_motion_'+variant+'_'+direction])
        ref=self.writer_call(old.ANIMATION+'/read',a)
        packet,buffers=self.raw(a,count=2,width=64,height=40)
        raw={**packet['artifact'],'source':{k:ref[k] for k in ('generationId','portraitAssetId','resultBasisSha256')}}
        return a,raw,buffers

    def test_new_named_group_is_independent_atomic_and_collision_safe(self):
        self.seed_original()
        p=self.owner+'/';pin=self.prepare_source();one=identity('Wind 다정');two=identity('Wind 다른 동작')
        before=self.canonical()
        packets={d:self.packet_named(one,pin,'1',d) for d in ('n','ne','e','se','s','sw','w','nw')}
        self.assertEqual(self.canonical(),before)
        first,original,buffers=packets['e']
        wrong={**original,'source':{**original['source'],'resultBasisSha256':'6'*64}}
        with self.assertRaisesRegex(ValueError,'HTTP_400'):self.writer_call(old.ANIMATION,first,wrong)
        for a,raw,_ in packets.values():
            self.assertEqual(self.writer_call(old.ANIMATION,a,raw),{'ok':True})
        self.assertEqual(self.writer_call(old.ANIMATION,first,original),{'ok':True})
        with self.assertRaisesRegex(ValueError,'HTTP_400'):
            self.writer_call(old.FRAMES+'/read',self.bind('frames','1',animation=one,portraitExpansion=pin))
        a,raw,_=self.packet_named(two,pin,'2')
        self.assertEqual(self.writer_call(old.ANIMATION,a,raw),{'ok':True})
        full=self.canonical()
        meta=full[0]['documents'][p+'metadata.json']
        self.assertEqual(set(meta['animationItems']),{one['id'],two['id']})
        for item,dirs in ((one,set(packets)),(two,{'e'})):
            group=meta['animationItems'][item['id']]
            self.assertEqual(group,full[0]['documents'][p+canonical.root(item)+'metadata.json'])
            self.assertEqual(set(group['directions']),dirs)
            for d in dirs:
                self.assertEqual(group['directions'][d],canonical.proofs(*(full[0]['documents'][p+x] for x in canonical.manifests(item,d))))
            named_files=[k for k in full[1] if k.startswith(p+canonical.root(item))]
            self.assertEqual(len(named_files),1+3*len(dirs))
            self.assertTrue(all('/alpha/' not in k and '/pixel/' not in k and '/reduced/' not in k for k in named_files))
        self.assertEqual(full[1][p+canonical.asset_root(one,'raw','e')+'raw-0.png'],buffers[0])
        untouched={k:val for k,val in before[1].items() if k not in (p+'metadata.json',p+'.owned-assets.json')}
        self.assertEqual({k:full[1][k] for k in untouched},untouched)
        self.assertEqual(full[2],before[2])
        for label in (identity('WIND 다정'),{'id':one['id'],'name':'Spoof'}):
            with self.assertRaisesRegex(ValueError,'HTTP_400'):
                self.writer_call(old.ANIMATION+'/read',self.bind('animation','4',animation=label,portraitExpansion=pin))
        self.assertEqual(self.canonical(),full)
        slot=self.writer.safe(p+canonical.asset_root(one,'raw','e')+'raw-0.png')
        slot.write_bytes(b'damaged')
        with self.assertRaisesRegex(ValueError,'HTTP_400'):self.writer_call(old.ANIMATION,first,original)

    def test_dual_named_originals_read_their_own_exact_portrait_bytes(self):
        self.seed_original()
        pin=self.prepare_source()
        handles={}
        for source,label in [('quarter','축소'),('pixel','픽셀')]:
            item={**identity('걷기 · '+label),'sourcePresentation':source}
            a,raw,_=self.packet_named(item,pin,'1')
            handles[source]=raw['source']['portraitAssetId']
            self.assertEqual(handles[source],asset(image(36,24,11 if source=='quarter' else 10)))
            self.assertEqual(self.writer_call(old.ANIMATION,a,raw),{'ok':True})
        self.assertNotEqual(*handles.values())

    def test_diagonal_portrait_sources_keep_east_west_motion_and_slots(self):
        self.seed_original();pin=self.prepare_source(distinct=True)
        for presentation,base in [('quarter',60),('pixel',40)]:
            item={**identity('대각선 걷기 '+presentation),'sourcePresentation':presentation}
            for direction,source_direction,index in [('e','se',4),('w','sw',6),('n',None,1)]:
                a,raw,_=self.packet_named(item,pin,'1',direction,source_direction)
                self.assertEqual(raw['source']['portraitAssetId'],asset(image(36,24,base+index)))
                if source_direction:
                    with self.assertRaisesRegex(ValueError,'HTTP_400'):
                        self.writer_call(old.ANIMATION+'/read',{**a,'portraitSourceDirection':'n'})
                    legacy={k:v for k,v in a.items() if k!='portraitSourceDirection'}
                    old_ref=self.writer_call(old.ANIMATION+'/read',legacy)
                    self.assertNotEqual(old_ref['portraitAssetId'],raw['source']['portraitAssetId'])
                self.assertEqual(self.writer_call(old.ANIMATION,a,raw),{'ok':True})
            group=self.writer.snapshot()['documents'][self.owner+'/'+canonical.root(item)+'metadata.json']
            self.assertEqual(set(group['directions']),{'e','w','n'})

    def test_final_only_real_pds_filex_handoff(self):
        import sqlite3
        from test_workflow_native_media_http import ANIM
        self.seed_original();pin=self.prepare_source(distinct=True,six=True)
        p=self.owner+'/';presentation='pixel';direction='e'
        name='최종 걷기'
        item={**identity(name+' · 픽셀'),'sourcePresentation':presentation}
        preset=self.pick['presetId']
        self.pds.workflow_native_media.verifier.file_save_handoff=True
        with sqlite3.connect(self.db) as db:
            db.execute('ALTER TABLE workflow_tasks ADD COLUMN save_started_at INTEGER')
        for salt,dims in [('2',(768,432)),('3',(384,216))]:
            oid='request.official.'+salt*64
            req={'schemaVersion':'ngs.npc-animation.generate.v4','projectId':'binari','npcId':self.owner,
                 'motionSelection':[self.pick],'portrait':pin,'animationNames':[{'presetId':preset,'name':name}],
                 'presentations':[presentation]}
            key='animation_motion_'+hashlib.sha256((presentation+':'+preset).encode()).hexdigest()[:16]+'_'+direction
            tid='workflow.task.'+digest([oid,key])
            inp={'npcId':self.owner,'direction':direction,'motion':preset,'posePreset':self.pick['posePreset'],
                 'assetSetSha256':self.pick['assetSetSha256'],'output':'native-png','animation':item}
            with sqlite3.connect(self.db) as db:
                db.execute("""INSERT INTO workflow_runs (official_request_id,payload_sha256,project_id,payload,request_type,schema_version,registered_at,state,reason)
                              VALUES(?,?,'binari',?,'npc.animation.generate-named',?,1,'planned',NULL)""",
                           (oid,digest(req),encoded(req).decode(),req['schemaVersion']))
                db.execute("""INSERT INTO workflow_tasks (task_id,official_request_id,task_key,task_type,worker_type,task_input,updated_at,status)
                              VALUES(?,?,?,'npc.animation-native-png','animation',?,111,'running')""",(tid,oid,key,encoded(inp).decode()))
            claim={'taskId':tid,'officialRequestId':oid,'projectId':'binari','npcId':self.owner,'payloadSha256':digest(req),'claimStamp':111}
            code,view=self.post({'claim':claim},path=ANIM+'/read')
            self.assertEqual(code,200,view)
            self.assertEqual(view['portraitAssetId'],asset(image(36,24,44)))
            packet,buffers=self.raw(claim,count=2,width=dims[0],height=dims[1])
            packet['artifact']['source']={k:view[k] for k in ('generationId','portraitAssetId','resultBasisSha256')}
            self.assertNotEqual(self.post(packet,path=ANIM)[0],200)
            stem=key.removeprefix('animation_')
            up='workflow.task.'+digest([oid,'npc_upscale_'+stem])
            finish='workflow.task.'+digest([oid,'npc_finish_'+stem])
            with sqlite3.connect(self.db) as db:
                db.execute("UPDATE workflow_tasks SET status='completed',result_ref=? WHERE task_id=?",('npc.transient.'+'1'*64,tid))
                shared={k:v for k,v in inp.items() if k!='output'}
                db.execute("""INSERT INTO workflow_tasks (task_id,official_request_id,task_key,task_type,worker_type,task_input,
                           updated_at,status,result_ref,depends_on_task_id) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                           (up,oid,'npc_upscale_'+stem,'npc.animation-render-upscale','postprocess',
                            encoded({**shared,'stage':'upscale'}).decode(),112,'completed','npc.transient.'+'2'*64,tid))
                db.execute("""INSERT INTO workflow_tasks (task_id,official_request_id,task_key,task_type,worker_type,task_input,
                           updated_at,status,depends_on_task_id) VALUES(?,?,?,?,?,?,?,?,?)""",
                           (finish,oid,'npc_finish_'+stem,'npc.animation-render-finish','postprocess',
                            encoded({**shared,'stage':'finish'}).decode(),113,'running',up))
            packet['claim']={**claim,'taskId':finish,'claimStamp':113}
            status,ack=self.post(packet,path=ANIM+'/finish')
            self.assertEqual(status,200 if salt=='3' else 409,ack)
            with sqlite3.connect(self.db) as db:
                self.assertEqual(db.execute('SELECT status,result_ref,save_started_at FROM workflow_tasks WHERE task_id=?',(finish,)).fetchone(),
                    ('completed',finish,None) if salt=='3' else ('failed',None,None))
            path=p+canonical.root(item)
            files={k:v for k,v in self.writer.owner_files(self.owner).items() if k.startswith(path)}
            if salt=='2':self.assertEqual(files,{})
            else:
                self.assertEqual(set(files),{path+'metadata.json',p+canonical.manifests(item,'e')[0],path+'assets/raw/e/raw-0.png',path+'assets/raw/e/raw-1.png'})
                self.assertEqual(files[path+'assets/raw/e/raw-0.png'],buffers[0])
                docs=self.writer.snapshot()['documents']
                media=docs[p+canonical.manifests(item,'e')[0]]
                self.assertEqual((media['width'],media['height'],media['frameCount']), (384,216,2))

    def test_partial_named_item_moves_as_one_folder_and_cannot_be_republished(self):
        from workflow_native_media import ANIMATION_DELETE_ROOT
        self.seed_original();pin=self.prepare_source()
        first=identity('영안 발동');second=identity('걷기')
        a,raw,buffers=self.packet_named(first,pin,'1')
        b,other,_=self.packet_named(second,pin,'2')
        self.assertEqual(self.writer_call(old.ANIMATION,a,raw),{'ok':True})
        self.assertEqual(self.writer_call(old.ANIMATION,b,other),{'ok':True})
        store=self.writer;owner=self.owner
        prefix=owner+'/'+canonical.root(first)
        group=store.snapshot()['documents'][prefix+'metadata.json']
        self.assertEqual(set(group['directions']),{'e'})
        command={'operationId':'workflow.task.'+'f'*64,
            'target':{'root':ANIMATION_DELETE_ROOT,'path':owner+'/'+first['id'],'kind':'directory'},
            'expected':{'officialRequestId':a['officialRequestId'],'sha256':digest(group)}}
        factory=self.pds.workflow_native_media.source.store.factory
        with factory() as conn:
            self.assertIs(conn.capabilities()['workflowPinnedNpcAnimationItemDeleteV1'],True)
            with self.assertRaises(Exception):
                conn.call('POST','/v1/storage/delete-target',{**command,'expected':{**command['expected'],'sha256':'a'*64}})
            result=conn.call('POST','/v1/storage/delete-target',command)
            self.assertTrue(result['targetAbsent'])
            self.assertEqual(conn.call('POST','/v1/storage/delete-target',command),result)
        self.assertFalse(store.safe(prefix.rstrip('/')).exists())
        current=store.snapshot()['documents']
        self.assertEqual(set(current[owner+'/metadata.json']['animationItems']),{second['id']})
        record=__import__('json').loads(store.receipt_path(command['operationId']).read_bytes())
        archived=store.archive_version_dir(record['npcAnimationArchiveVersion'])/'target'
        self.assertEqual((archived/'assets/raw/e/raw-0.png').read_bytes(),buffers[0])
        self.assertEqual((archived/'metadata.json').read_bytes(),encoded(group))
        with self.assertRaisesRegex(ValueError,'HTTP_400'):
            self.writer_call(old.ANIMATION+'/read',self.bind('animation','1',animation=first,portraitExpansion=pin,direction='n'))
        c,raw,_=self.packet_named(first,pin,'3','n')
        self.assertEqual(self.writer_call(old.ANIMATION,c,raw),{'ok':True})

    def test_scale_uses_current_8way_bindings_and_pds_finalizes_exact_task(self):
        import base64
        import sqlite3
        from contextlib import contextmanager
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from project_data_service.workflow_npc_animation_scale import NPCAnimationScale
        self.seed_original();pin=self.prepare_source()
        item=identity('축소할 걷기')
        for direction in ('n','ne','e','se','s','sw','w','nw'):
            b,raw,_=self.packet_named(item,pin,'1',direction)
            self.assertEqual(self.writer_call(old.ANIMATION,b,raw),{'ok':True})
        store=self.writer;owner=self.owner;prefix=owner+'/'+canonical.root(item)
        source=store.snapshot()['documents'][prefix+'metadata.json']
        old_bytes=store.safe(prefix+'assets/raw/e/raw-0.png').read_bytes()
        for mode,request,lane,geometry,pixel in (
                ('down','npc.animation.downscale','postprocess',(16,10),True),
                ('up','npc.animation.upscale','animation',(128,80),False)):
            with TemporaryDirectory() as tmp:
                path=Path(tmp)/'planner.sqlite'
                oid='request.official.'+('e' if mode=='down' else 'f')*64
                key='npc_animation_scale_e';tid='workflow.task.'+digest([oid,key])
                req={'schemaVersion':'ngs.npc-animation-scale.v1','projectId':'binari','npcId':owner,
                     'animationId':item['id'],'expected':{'officialRequestId':source['officialRequestId'],'sha256':digest(source)},
                     'pixelPostprocess':pixel}
                inp={k:req[k] for k in ('npcId','animationId','expected','pixelPostprocess')}|{'direction':'e'}
                with sqlite3.connect(path) as db:
                    db.executescript("""
                    CREATE TABLE workflow_runs(official_request_id,project_id,request_type,schema_version,state,reason,payload,payload_sha256,registered_at);
                    CREATE TABLE workflow_tasks(official_request_id,task_id,task_key,task_type,worker_type,depends_on_task_id,task_input,status,result_ref,updated_at,save_started_at);
                    """)
                    db.execute("INSERT INTO workflow_runs VALUES (?,'binari',?,'ngs.npc-animation-scale.v1','planned',NULL,?,?,1)",
                        (oid,request,encoded(req).decode(),digest(req)))
                    db.execute("INSERT INTO workflow_tasks VALUES (?,?,?,?,?,NULL,?,'running',NULL,2,NULL)",
                        (oid,tid,key,'npc.animation.scale-'+mode,lane,encoded(inp).decode()))
                class Planner:
                    def check_path(self):pass
                    @contextmanager
                    def snapshot(self):
                        db=sqlite3.connect(path);db.row_factory=sqlite3.Row
                        try:yield db
                        finally:db.close()
                planner=Planner();planner.path=path
                svc=NPCAnimationScale(planner,self.pds.workflow_native_media.source.store.factory)
                self.assertTrue(svc.capability()['enabled'])
                claim={'officialRequestId':oid,'projectId':'binari','taskId':tid,'payloadSha256':digest(req),'claimStamp':2}
                reply=svc.call('read',{'claim':claim})
                self.assertEqual(reply['input'],inp)
                frames=reply['manifest']['frames'];self.assertEqual(len(frames),2)
                self.assertEqual(base64.b64decode(svc.call('frame',{'claim':claim,'index':0})['base64']),old_bytes)
                result=[]
                for i in range(len(frames)):
                    data=image(*geometry,30+i);sha=hashlib.sha256(data).hexdigest()
                    self.assertEqual(svc.call('stage',{'claim':claim,'index':i,'sha256':sha,'base64':base64.b64encode(data).decode()}),
                        {'ok':True,'index':i,'sha256':sha})
                    result.append({'index':i,'sha256':sha,'bytes':len(data)})
                meta={'width':geometry[0],'height':geometry[1],'fps':reply['manifest']['fps'],'frameCount':len(result),'frames':result}
                saved=svc.call('publish',{'claim':claim,'manifest':meta})
                with sqlite3.connect(path) as db:
                    self.assertEqual(db.execute('select status,result_ref,save_started_at from workflow_tasks').fetchone(),
                        ('completed',saved['resultRef'],None))
                docs=store.snapshot()['documents'];self.assertEqual(docs[prefix+'metadata.json'],source)
                dest=next(x for x in docs[owner+'/metadata.json']['animationItems'].values() if x['officialRequestId']==oid)
                manifests=docs[owner+'/'+canonical.manifests(dest,'e')[0]]
                self.assertEqual((manifests['width'],manifests['height'],manifests['frameCount'],manifests['fps']),
                    (*geometry,len(frames),meta['fps']))
                self.assertEqual(store.safe(prefix+'assets/raw/e/raw-0.png').read_bytes(),old_bytes)

if __name__=='__main__':unittest.main()
