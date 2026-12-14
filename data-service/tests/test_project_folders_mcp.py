import base64,hashlib,json,os,tempfile,threading,unittest
from unittest.mock import patch
from pathlib import Path
from time import monotonic
from urllib.error import HTTPError
from urllib.request import Request,urlopen

from http.server import ThreadingHTTPServer
from project_data_service.http_server import Handler
from project_data_service.project_folders import configured
from project_data_service.project_folders_mcp import VERSION
from project_data_service import recursive_folders
from project_data_service.recursive_folders import CHUNK,MAX_LEGACY_BUFFERED_FILE


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()/'canonical-files';project=root/'binari';project.mkdir(parents=True)
        (project/'project.json').write_bytes(b'{}')
        (project/'.internal').mkdir();(project/'.internal/private').write_bytes(b'secret')
        self.file=project/'guide.bin';self.data=b'a'*CHUNK+b'last';self.file.write_bytes(self.data)
        self.sha=hashlib.sha256(self.data).hexdigest()
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);server.project_folders=configured(root,'127.0.0.1',validate_mount=False);t=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);t.start()
        self.addCleanup(t.join);self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        self.folders=server.project_folders
        self.url='http://127.0.0.1:'+str(server.server_port)+'/mcp'

    def http(self,body=None,**headers):
        h={'Content-Type':'application/json','Accept':'application/json, text/event-stream',
           'MCP-Protocol-Version':VERSION,**headers}
        req=Request(self.url,data=None if body is None else json.dumps(body).encode(),headers=h)
        try:r=urlopen(req,timeout=4)
        except HTTPError as e:r=e
        with r:
            raw=r.read()
            return r.code,json.loads(raw)if raw else None,r.headers

    def rpc(self,method,args=None):
        status,body,headers=self.http({'jsonrpc':'2.0','id':7,'method':method,**({'params':args}if args is not None else {})})
        self.assertEqual((status,body['id'],body['jsonrpc']),(200,7,'2.0'))
        self.assertIsNone(headers['Mcp-Session-Id'])
        return body

    def tool(self,name,**arguments):
        return self.rpc('tools/call',{'name':name,'arguments':arguments})['result']

    def value(self,name,**args):
        r=self.tool(name,**args)
        self.assertIs(r['isError'],False)
        self.assertEqual(json.loads(r['content'][0]['text']),r['structuredContent'])
        return r['structuredContent']

    def test_story_snapshot_cold_then_held_over_real_mcp(self):
        from project_data_service.story_sync_snapshot import StorySnapshots
        self.folders.story_snapshots=StorySnapshots(self.folders)
        name='npc_category_sync_v1_snapshot'
        response=self.tool(name,scope='binari',category='stories',action='begin')
        self.assertTrue(response['isError'])
        self.assertEqual(json.loads(response['content'][0]['text'])['error'],'STORIES_SNAPSHOT_NOT_READY')
        oid='request.official.'+'a'*64
        path=self.folders.root/'binari'/'stories'/oid/'overview'
        path.mkdir(parents=True)
        (path/'story.md').write_bytes(b'old')
        self.folders.story_snapshots.refresh('binari')
        active=self.value(name,scope='binari',category='stories',action='begin')
        (path/'story.md').write_bytes(b'new')
        self.assertFalse(self.folders.story_snapshots.refresh('binari'))
        pinned=self.value(name,scope='binari',category='stories',action='files',lease=active['lease'],folder=oid)
        self.assertEqual(pinned['files'][0]['sha256'],hashlib.sha256(b'old').hexdigest())
        self.value(name,scope='binari',category='stories',action='end',lease=active['lease'])
        self.assertTrue(self.folders.story_snapshots.refresh('binari'))
        follow=self.value(name,scope='binari',category='stories',action='begin',sha256=active['sha256'])
        self.assertNotEqual(active['sha256'],follow['sha256'])

    def test_pinned_chunk_conflict_recovers_through_live_mcp_without_manual_refresh(self):
        from project_data_service.story_sync_snapshot import StorySnapshots
        self.folders.story_snapshots = source = StorySnapshots(self.folders)
        relative = 'npcs/meta/content.json'
        path = self.file.parent / relative
        path.parent.mkdir(parents=True)
        previous=b'old'+b'a'*CHUNK
        path.write_bytes(previous)
        self.assertTrue(source.refresh('binari', 'npcs'))
        snapshot = 'npc_category_sync_v1_snapshot'
        args = dict(scope='binari', category='npcs')
        active = self.value(snapshot, **args, action='begin')
        path.write_bytes(b'new')
        chunk = self.tool('npc_folder_file_chunk', scope='binari', path=relative,
                          sha256=hashlib.sha256(previous).hexdigest(), offset=CHUNK)
        self.assertEqual(json.loads(chunk['content'][0]['text']), {'error':'FOLDER_SOURCE_CHANGED','status':409})
        denied = self.tool(snapshot, **args, action='begin')
        self.assertEqual(json.loads(denied['content'][0]['text'])['error'], 'STORIES_SNAPSHOT_SOURCE_CHANGED')
        self.value(snapshot, **args, action='end', lease=active['lease'])
        stop = threading.Event()
        worker = threading.Thread(target=source.run, args=(stop, 0.02), daemon=True)
        worker.start()
        try:
            deadline = monotonic() + 3
            while self.value(snapshot, **args, action='ready') != {'state':'ready'}:
                if monotonic() >= deadline:self.fail('scheduled recovery did not replace stale inventory')
                stop.wait(.02)
            new = self.value(snapshot, **args, action='begin', sha256=active['sha256'])
            entry = self.value(snapshot, **args, action='files', lease=new['lease'], folder='meta')['files'][0]
            content = self.value('npc_folder_file_chunk', scope='binari', path=relative, sha256=entry['sha256'], offset=0)
            self.assertEqual(base64.b64decode(content['base64']), b'new')
            self.value(snapshot, **args, action='end', lease=new['lease'])
        finally:
            stop.set()
            worker.join(3)

    def test_indexed_asset_catalog_omits_staging_and_updates_only_its_own_group(self):
        from project_data_service.story_sync_snapshot import StorySnapshots
        self.folders.story_snapshots=source=StorySnapshots(self.folders)
        root=self.folders.root/'binari'
        base=root/'background-layers'
        one,two,orphan=('background.layers.'+letter*64 for letter in 'abc')
        for name in (one,two,orphan):
            (base/name/'versions').mkdir(parents=True)
            (base/name/'versions'/'private.json').write_bytes(b'old provenance')
            (base/name/'source.json').write_bytes(name.encode())
        (base/'meta').mkdir()
        marker={'itemIds':[one,two],'entries':{one:{},two:{}}}
        (base/'meta'/'content.json').write_text(json.dumps(marker))
        (root/'assemblies'/'meta').mkdir(parents=True)
        (root/'assemblies'/'meta'/'content.json').write_text(json.dumps({'schemaVersion':'ngs.assembly-folder-catalog.v1','itemIds':[],'entries':{}}))
        self.assertTrue(source.refresh('binari','assemblies'))
        (root/'tts'/'voice2').mkdir(parents=True)
        (root/'tts'/'voice2'/'voice.wav').write_bytes(b'voice')
        self.assertTrue(source.refresh('binari','background-layers'))
        self.assertTrue(source.refresh('binari','tts'))
        tool='npc_category_sync_v1_snapshot'
        def acquire(category,**extra):
            return self.value(tool,scope='binari',category=category,action='begin',**extra)
        layer=acquire('background-layers')
        self.assertEqual(set(x['name'] for x in layer['folders']),{one,two,'meta'})
        before=self.value(tool,scope='binari',category='background-layers',action='files',lease=layer['lease'],folder=one)
        self.assertEqual([r['path'] for r in before['files']],[f'background-layers/{one}/source.json'])
        (base/one/'source.json').write_bytes(b'new')
        self.assertFalse(source.refresh('binari','background-layers'))
        self.assertTrue(source.refresh('binari','tts'))
        self.value(tool,scope='binari',category='background-layers',action='end',lease=layer['lease'])
        self.assertTrue(source.refresh('binari','background-layers'))
        next_layer=acquire('background-layers',sha256=layer['sha256'])
        before_hashes={r['name']:r['sha256'] for r in layer['folders']}
        self.assertEqual([r['name'] for r in next_layer['folders'] if before_hashes[r['name']]!=r['sha256']],[one])
        audio=acquire('tts')
        self.assertEqual(acquire('tts',sha256=audio['sha256']),{'sha256':audio['sha256']})

    def test_live_delete_confirmation_is_narrowed_to_one_story_folder(self):
        canonical=self.folders.root/'binari'/'stories'
        (canonical/'A').mkdir(parents=True)
        (canonical/'B').mkdir()
        (canonical/'B'/'story.md').write_bytes(b'unrelated')
        missing={'path':'stories/A/story.md','sha256':hashlib.sha256(b'old').hexdigest()}
        result=self.value('npc_folders_compare',scope='binari',folder='stories/A',files=[missing],includeDeleted=True)
        self.assertEqual(result,{'scope':'binari','groups':[],'deleted':[missing]})
        (canonical/'A'/'story.md').write_bytes(b'old')
        restored=self.value('npc_folders_compare',scope='binari',folder='stories/A',files=[missing],includeDeleted=True)
        self.assertEqual(restored['deleted'],[])

    def test_genuine_stateless_initialize_tool_list_and_discovery(self):
        base=self.rpc('initialize',{'protocolVersion':VERSION,'capabilities':{},'clientInfo':{'name':'fixture','version':'1'}})['result']
        self.assertEqual(base['protocolVersion'],VERSION)
        self.assertIn('tools',base['capabilities'])
        self.assertEqual(self.http({'jsonrpc':'2.0','method':'notifications/initialized'})[:2],(202,None))
        self.assertEqual(self.rpc('ping')['result'],{})
        tools=self.rpc('tools/list')['result']['tools']
        self.assertEqual({t['name']for t in tools},{'npc_project_folders_list','npc_project_sync_folders','npc_folders_compare','npc_folder_file_chunk','npc_category_sync_v1_snapshot'})
        self.assertTrue(all(t['annotations']['readOnlyHint'] and t['outputSchema']['type']=='object' for t in tools if t['name']!='npc_category_sync_v1_snapshot'))
        self.assertEqual(self.value('npc_project_folders_list'),{'projects':['binari']})

    def test_sync_discovery_only_lists_direct_visible_directories(self):
        project=self.file.parent
        (project/'zeta'/'nested').mkdir(parents=True)
        (project/'alpha').mkdir()
        (project/'beta').symlink_to(project/'alpha')
        listdir=os.listdir
        def shallow(fd):
            self.assertEqual(os.fstat(fd).st_ino,project.stat().st_ino)
            return listdir(fd)
        with patch.object(recursive_folders.os,'listdir',side_effect=shallow), \
             patch.object(recursive_folders,'_read',side_effect=AssertionError('file read')):
            self.assertEqual(self.value('npc_project_sync_folders',scope='binari'),
                             {'scope':'binari','folders':['alpha','zeta']})
        self.assertTrue(self.tool('npc_project_sync_folders',scope='binari/zeta')['isError'])

    def test_prop_documents_replica_includes_exact_sources_not_private_journals(self):
        project=self.file.parent
        scope=project/'prop-documents'
        item='request.official.'+'a'*64
        published=scope/item/'overview';published.mkdir(parents=True)
        (published/'metadata.json').write_bytes(b'{}')
        (published/'overview.md').write_bytes(b'# Exact source')
        private=scope/'.receipts';private.mkdir();(private/'internal.json').write_bytes(b'{}')
        self.assertIn('prop-documents',self.value('npc_project_sync_folders',scope='binari',catalogScopes=3)['folders'])
        view=self.value('npc_folders_compare',scope='binari',folder='prop-documents',files=[])
        self.assertEqual(sorted(row['path'] for group in view['groups'] for row in group['files']),[
            'prop-documents/'+item+'/overview/metadata.json','prop-documents/'+item+'/overview/overview.md'])

    def test_folder_compare_confines_inventory_and_deletion(self):
        project=self.file.parent
        (project/'target'/'nested').mkdir(parents=True)
        (project/'target'/'nested'/'new').write_bytes(b'new')
        (project/'target'/'same').write_bytes(self.data)
        (project/'unrelated').mkdir()
        (project/'unrelated'/'unsafe').symlink_to(self.file)
        gone={'path':'target/old','sha256':'a'*64}
        args={'scope':'binari','folder':'target','includeDeleted':True}
        with patch.object(recursive_folders,'_read',wraps=recursive_folders._read) as read:
            answer=self.value('npc_folders_compare',**args,files=[gone,{'path':'target/same','sha256':self.sha}])
            self.assertEqual([c.args[1] for c in read.call_args_list],['new','same'])
        self.assertEqual(answer,{'scope':'binari','groups':[{'folder':'target','files':[{
            'path':'target/nested/new','sha256':hashlib.sha256(b'new').hexdigest(),'size':3}]}],'deleted':[gone]})
        for folder,path in [('target','unrelated/old'),('target','target'),('','target/old'),('target/nested','target/nested/old'),('..','target/old')]:
            self.assertTrue(self.tool('npc_folders_compare',scope='binari',folder=folder,includeDeleted=True,
                                      files=[dict(gone,path=path)])['isError'])
        root_gone=dict(gone,path='legacy.bin')
        root=self.value('npc_folders_compare',scope='binari',folder='',includeDeleted=True,files=[root_gone])
        self.assertEqual(root['deleted'],[root_gone])
        self.assertEqual({r['path'] for group in root['groups'] for r in group['files']},{'guide.bin','project.json'})

    def test_concept_dedicated_scopes_and_chunk_use_new_catalog(self):
        project=self.file.parent
        domain=project/'concept'
        for child,name,raw in [('character','content.md',b'Character'),('expression','content.md',b'Expression'),('meta','content.json',b'{}'),('.locks','meta.lock',b'')]:
            (domain/child).mkdir(parents=True)
            (domain/child/name).write_bytes(raw)
        self.assertFalse((domain/'metadata.json').exists())
        self.assertEqual(self.value('npc_project_sync_folders',scope='binari')['folders'],
                         ['concept','concept/character','concept/expression','concept/meta'])
        src=configured(project.parent,'127.0.0.1')
        src.read_checkpoints=((('binari','concept'),'.concept-markdown.json'),)
        self.assertEqual(recursive_folders.compare(src,{'scope':'binari','folder':'concept','files':[]})['groups'],[])
        arg={'scope':'binari','folder':'concept/character','files':[]}
        actual=recursive_folders.compare(src,arg)['groups'][0]['files']
        self.assertEqual([row['path'] for row in actual],['concept/character/content.md'])
        self.assertEqual(recursive_folders.fetch(src,'binari',actual[0]['path'],actual[0]['sha256']),b'Character')
        arg.update(folder='concept/missing',files=[dict(path='concept/missing/content.md',sha256='a'*64)],includeDeleted=True)
        self.assertEqual(recursive_folders.compare(src,arg)['deleted'],arg['files'])
        (domain/'.concept-markdown.json').write_bytes(b'{}')
        with self.assertRaises(recursive_folders.FolderError):
            recursive_folders.compare(src,arg)

    def test_motion_opt_in_is_legacy_safe_and_targets_old_subtrees_exactly(self):
        domain=self.file.parent/'motion-presets'
        (domain/'presets').mkdir(parents=True)
        old_json=b'{"presetId":"walk"}'
        (domain/'presets'/'walk.json').write_bytes(old_json)
        (domain/'assets').mkdir()
        old_clip=b'legacy clip'
        (domain/'assets'/'clip.mp4').write_bytes(old_clip)
        names=lambda **extra:self.value('npc_project_sync_folders',scope='binari',**extra)['folders']
        self.assertEqual(names(motionPresetScopes=True),['motion-presets'])
        self.assertEqual(names(),['motion-presets'])
        self.assertEqual(len(self.value('npc_folders_compare',scope='binari',folder='motion-presets',files=[])['groups'][0]['files']),2)
        for child,name,raw in [('walk','metadata.json',old_json),('walk/directions','n.mp4',old_clip),('meta','content.json',b'{}')]:
            dest=domain/child
            dest.mkdir(parents=True,exist_ok=True)
            (dest/name).write_bytes(raw)
        self.assertEqual(names(),['motion-presets'])
        self.assertEqual(names(motionPresetScopes=True),
                         ['motion-presets','motion-presets/assets','motion-presets/meta','motion-presets/presets','motion-presets/walk'])
        (domain/'assets'/'clip.mp4').unlink();(domain/'assets').rmdir()
        (domain/'presets'/'walk.json').unlink();(domain/'presets').rmdir()
        src=configured(self.file.parent.parent,'127.0.0.1')
        src.read_checkpoints=((('binari','motion-presets'),'.motion-tx.json'),)
        args={'scope':'binari','folder':'motion-presets/walk','files':[]}
        and_this=[x['path'] for x in recursive_folders.compare(src,args)['groups'][0]['files']]
        self.assertEqual(and_this,['motion-presets/walk/directions/n.mp4','motion-presets/walk/metadata.json'])
        gone={'path':'motion-presets/assets/clip.mp4','sha256':hashlib.sha256(old_clip).hexdigest()}
        args.update(folder='motion-presets/assets',includeDeleted=True,files=[gone])
        self.assertEqual(recursive_folders.compare(src,args)['deleted'],[gone])
        with self.assertRaisesRegex(recursive_folders.FolderError,'FOLDER_COMPARE_INVALID'):
            recursive_folders.compare(src,{**args,'folder':'motion-presets/presets'})
        journal=domain/'.motion-tx.json';journal.write_bytes(b'{}')
        with self.assertRaisesRegex(recursive_folders.FolderError,'FOLDER_DOMAIN_COMMIT_IN_PROGRESS'):
            recursive_folders.compare(src,args)
        with self.assertRaisesRegex(recursive_folders.FolderError,'FOLDER_DOMAIN_COMMIT_IN_PROGRESS'):
            recursive_folders.fetch(src,'binari','motion-presets/walk/directions/n.mp4',gone['sha256'])
        journal.unlink()
        self.assertEqual(recursive_folders.fetch(src,'binari','motion-presets/walk/directions/n.mp4',gone['sha256']),old_clip)

    def test_cinematic_and_ui_catalog_scopes_fence_exact_subtrees(self):
        project=self.file.parent
        for rel in ('cinematics/meta/content.json','cinematics/scenes/scene1/source.png',
                    'cinematics/background-archive/sequences/animation/frame.png','cinematics/maps/map1/metadata.json',
                    'actors/actor1/metadata.json','cinematics/.actor-receipts/actor1/hidden.json',
                    'stories/story1/metadata.json','stories/.receipts/story1/hidden.json',
                    'ui-assets/asset1/metadata.json','ui-assets/meta/content.json',
                    'titles/title1/metadata.json'):
            path=project/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'fixture')
        roots=self.value('npc_project_sync_folders',scope='binari')['folders']
        self.assertEqual(roots,['actors','actors/actor1','cinematics','stories','titles','titles/title1','ui-assets'])
        active=self.value('npc_project_sync_folders',scope='binari',catalogScopes=True)['folders']
        self.assertIn('actors/actor1',active)
        self.assertIn('stories',active)
        legacy=self.value('npc_project_sync_folders',scope='binari',catalogScopes=3)
        self.assertEqual(set(legacy),{'scope','folders'})
        self.assertIn('actors/actor1',legacy['folders'])
        negotiated=self.value('npc_project_sync_folders',scope='binari',catalogScopes=3,actorScopes=True)
        self.assertEqual({key:value for key,value in negotiated.items() if key!='folders'},
                         {'scope':'binari','catalogScopes':3,'actorScopes':True})
        self.assertEqual(set(negotiated['folders']),set(active)|{'ui-assets/asset1','ui-assets/meta'})
        self.assertEqual(set(active),set(roots+['cinematics/@root','cinematics/background-archive','cinematics/maps',
            'cinematics/meta','cinematics/scenes/scene1']))
        source=configured(project.parent,'127.0.0.1')
        source.read_checkpoints=((('binari','cinematics'),'.scene-tx.json'),(('binari','ui','assets'),'.catalog-txn.json'))
        root_old={'path':'cinematics/sequence-archive.json','sha256':'a'*64}
        removed={'scope':'binari','folder':'cinematics/@root','files':[root_old],'includeDeleted':True}
        self.assertEqual(recursive_folders.compare(source,removed)['deleted'],[root_old])
        old=project/root_old['path'];old.write_bytes(b'old')
        self.assertEqual(recursive_folders.compare(source,removed)['groups'][0]['folder'],'cinematics/@root')
        for target in ('cinematics/scenes/scene1','actors/actor1','stories','cinematics/background-archive','ui-assets/asset1','titles/title1'):
            data=recursive_folders.compare(source,{'scope':'binari','folder':target,'files':[]})
            self.assertTrue(all(row['path'].startswith(target+'/') for row in data['groups'][0]['files']))
        journal=project/'cinematics'/'.scene-tx.json';journal.write_bytes(b'{}')
        with self.assertRaisesRegex(recursive_folders.FolderError,'FOLDER_DOMAIN_COMMIT_IN_PROGRESS'):
            recursive_folders.compare(source,removed)
        self.assertTrue(recursive_folders.compare(source,{'scope':'binari','folder':'ui-assets/asset1','files':[]})['groups'])
        with self.assertRaisesRegex(recursive_folders.FolderError,'FOLDER_COMPARE_INVALID'):
            recursive_folders.compare(source,{**removed,'folder':'cinematics/scenes/scene1/extra'})

    def test_asset_catalog_revision_two_preserves_old_reads_and_fences_direct_cleanup(self):
        project=self.file.parent;owner='a'*64
        for rel in ('cinematics/meta/content.json',f'cinematics/background-archive/{owner}/source.png',
                    'cinematics/background-archive/sequences/animation-a/frame.png','cinematics/background-archive/meta/content.json',
                    'props/chest/metadata.json','props/meta/content.json'):
            path=project/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'fixture')
        scopes=lambda **opts:set(self.value('npc_project_sync_folders',scope='binari',**opts)['folders'])
        self.assertEqual(scopes(),{'cinematics','props'})
        self.assertEqual(scopes(catalogScopes=True),{'cinematics','cinematics/@root','cinematics/meta','cinematics/background-archive','props'})
        self.assertEqual(scopes(catalogScopes=2)-scopes(catalogScopes=True),{
            f'cinematics/background-archive/{owner}','cinematics/background-archive/meta','cinematics/background-archive/@root',
            'cinematics/background-archive/sequences','props/chest','props/meta'})
        source=configured(project.parent,'127.0.0.1')
        source.read_checkpoints=((('binari','cinematics'),'.scene-tx.json'),(('binari','cinematics','background-archive'),None),
                                 (('binari','props'),'.catalog-txn.json'))
        cleanup={'scope':'binari','folder':'cinematics/background-archive/@root','includeDeleted':True,
            'files':[{'path':'cinematics/background-archive/'+owner+'.png','sha256':'f'*64}]}
        result=recursive_folders.compare(source,cleanup)
        self.assertEqual(result['deleted'],cleanup['files']);self.assertEqual(result['groups'],[])
        with self.assertRaisesRegex(recursive_folders.FolderError,'FOLDER_COMPARE_INVALID'):
            recursive_folders.compare(source,{**cleanup,'files':[{'path':f'cinematics/background-archive/{owner}/source.png','sha256':'f'*64}]})
        (project/'cinematics'/'.background-tx.json').write_bytes(b'{}')
        with self.assertRaisesRegex(recursive_folders.FolderError,'FOLDER_DOMAIN_COMMIT_IN_PROGRESS'):
            recursive_folders.compare(source,cleanup)
        self.assertTrue(recursive_folders.compare(source,{'scope':'binari','folder':'props/chest','files':[]})['groups'])

    def test_info_header_validation_is_identical_on_scoped_compare_and_pinned_read(self):
        info=self.file.parent/'info';info.mkdir()
        bad=b'[]';candidate=info/'project.json';candidate.write_bytes(bad)
        args={'scope':'binari','folder':'info','files':[]}
        self.assertTrue(self.tool('npc_folders_compare',**args)['isError'])
        self.assertTrue(self.tool('npc_folders_compare',scope='binari/info',files=[])['isError'])
        self.assertTrue(self.tool('npc_folder_file_chunk',scope='binari',path='info/project.json',
                                  sha256=hashlib.sha256(bad).hexdigest(),offset=0)['isError'])
        candidate.write_bytes(b'{}')
        self.assertEqual(self.value('npc_folders_compare',**args)['groups'][0]['files'][0]['path'],'info/project.json')
        (info/'icon.png').write_bytes(b'not a PNG')
        self.assertTrue(self.tool('npc_folders_compare',**args)['isError'])

    def test_large_project_icon_is_validated_before_returning_bounded_chunks(self):
        from test_project_folders import large_png
        folder=self.file.parent/'projectMeta';folder.mkdir()
        (folder/'project.json').write_bytes(b'{}')
        path=folder/'icon.png'
        icon=large_png();path.write_bytes(icon)
        digest=hashlib.sha256(icon).hexdigest()
        rows=self.value('npc_folders_compare',scope='binari',folder='projectMeta',files=[])['groups'][0]['files']
        self.assertIn({'path':'projectMeta/icon.png','sha256':digest,'size':len(icon)},rows)
        issued=[]
        for offset in range(0,len(icon),CHUNK):
            args={'scope':'binari','path':'projectMeta/icon.png','offset':offset,'sha256':digest}
            reply=self.value('npc_folder_file_chunk',**args)
            issued.append(base64.b64decode(reply['base64']))
            self.assertLessEqual(len(issued[-1]),CHUNK)
        self.assertEqual(b''.join(issued),icon)
        damaged=icon[:-20]+bytes([icon[-20]^1])+icon[-19:];path.write_bytes(damaged)
        self.assertTrue(self.tool('npc_folder_file_chunk',scope='binari',path='projectMeta/icon.png',offset=0,
                                  sha256=hashlib.sha256(damaged).hexdigest())['isError'])

    def test_project_meta_is_a_regular_multi_project_timer_scope_with_validated_headers(self):
        expected={}
        for project in ('binari','neighbor'):
            new=self.file.parent.parent/project/'projectMeta';new.mkdir(parents=True)
            data=('{"name":"'+project+'"}').encode();literal='projectMeta/project.json'
            (new/'project.json').write_bytes(data)
            expected[project]=(data,hashlib.sha256(data).hexdigest())
            folders=self.value('npc_project_sync_folders',scope=project)
            self.assertIn('projectMeta',folders['folders'])
            groups=self.value('npc_folders_compare',scope=project,folder='projectMeta',files=[])['groups']
            self.assertEqual(groups,[{'folder':'projectMeta','files':[{'path':literal,'sha256':expected[project][1],'size':len(data)}]}])
        self.assertEqual(self.value('npc_project_folders_list'),{'projects':['binari','neighbor']})
        self.assertTrue(self.tool('npc_folder_file_chunk',scope='neighbor',path='projectMeta/project.json',
                                  sha256=expected['binari'][1],offset=0)['isError'])

    def test_deleted_folder_requires_existing_project_and_refuses_links(self):
        project=self.file.parent
        old={'path':'removed/old','sha256':'a'*64}
        args={'scope':'binari','folder':'removed','includeDeleted':True,'files':[old]}
        self.assertEqual(self.value('npc_folders_compare',**args),{'scope':'binari','groups':[],'deleted':[old]})
        directed={'scope':'binari','folder':'removed','files':[]}
        self.assertTrue(self.tool('npc_folders_compare',**directed)['isError'])
        (project/'removed').symlink_to(project)
        self.assertTrue(self.tool('npc_folders_compare',**args)['isError'])
        project.rename(project.with_name('offline'))
        self.assertTrue(self.tool('npc_folders_compare',**args)['isError'])

    def test_scoped_moved_source_refuses_absence_and_ignores_unrelated_checkpoints(self):
        project=self.file.parent
        target=project/'target';target.mkdir()
        (target/'one').write_bytes(b'one')
        local=configured(project.parent,'127.0.0.1')
        local.read_checkpoints=((('binari','unrelated'),'.owned-tx.json'),)
        old={'path':'target/old','sha256':'a'*64}
        request={'scope':'binari','folder':'target','includeDeleted':True,'files':[old]}
        self.assertEqual(recursive_folders.compare(local,request)['deleted'],[old])
        original=recursive_folders._inventory
        def move(fd,**kwargs):
            out=original(fd,**kwargs)
            if kwargs['hash_files']:target.rename(project/'renamed')
            return out
        with patch.object(recursive_folders,'_inventory',side_effect=move), \
             self.assertRaisesRegex(recursive_folders.FolderError,'FOLDER_SOURCE_CHANGED'):
            recursive_folders.compare(local,request)

    def test_root_compare_blocks_root_but_not_scoped_compare(self):
        entered=threading.Event();release=threading.Event();completed=[]
        original=recursive_folders._inventory
        concept=self.file.parent/'concept';concept.mkdir()
        (concept/'style.json').write_bytes(b'{}')
        def inventory(*args,**kwargs):
            if kwargs.get('hash_files') and not entered.is_set():
                entered.set()
                if not release.wait(4):raise AssertionError('compare holder not released')
            return original(*args,**kwargs)
        def acquire_compare():
            completed.append(self.tool('npc_folders_compare',scope='binari',files=[]))
        capacity=recursive_folders._FolderCapacity('compare-root',1,wait_seconds=.12)
        with patch.object(recursive_folders,'_inventory',side_effect=inventory), \
             patch.object(recursive_folders,'_ROOT_COMPARE',capacity), \
             patch.object(recursive_folders,'_log_capacity') as log:
            holder=threading.Thread(target=acquire_compare,daemon=True);holder.start()
            try:
                self.assertTrue(entered.wait(3))
                scoped=self.value('npc_folders_compare',scope='binari/concept',files=[])
                self.assertEqual(scoped['groups'][0]['files'][0]['path'],'style.json')
                began=monotonic()
                rejected=self.tool('npc_folders_compare',scope='binari',files=[],includeDeleted=True)
                self.assertGreaterEqual(monotonic()-began,.10)
                self.assertTrue(rejected['isError'])
                self.assertEqual(json.loads(rejected['content'][0]['text']),{'error':'FOLDER_WAIT_TIMEOUT','status':503})
                busy=log.call_args
                self.assertEqual(busy.args,('pds_folder_busy',))
                data=busy.kwargs
                self.assertEqual((data['pool'],data['limit']),('compare-root',1))
                self.assertEqual((data['request']['operation'],data['request']['scope']),('mcp_compare','binari'))
                first,=data['holders']
                self.assertEqual((first['operation'],first['scope']),('mcp_compare','binari'))
                self.assertNotEqual(first['requestId'],data['request']['requestId'])
            finally:
                release.set();holder.join(6)
            self.assertEqual(len(completed),1)
            self.assertIs(completed[0]['isError'],False)
            self.assertEqual(log.call_count,3)
            last=log.call_args
            self.assertEqual(last.args,('pds_folder_busy_holder_released',))
            self.assertEqual(last.kwargs['request']['requestId'],first['requestId'])
            self.assertGreaterEqual(last.kwargs['heldMs'],first['heldMs'])
            self.value('npc_folders_compare',scope='binari',files=[])
            self.assertEqual(log.call_count,3)

    def test_root_file_transfers_do_not_take_scoped_file_slots(self):
        scoped=self.file.parent/'concept';scoped.mkdir()
        (scoped/'style.json').write_bytes(b'{}')
        root=recursive_folders._FolderCapacity('fetch-root',2,wait_seconds=.08)
        scoped_args={'scope':'binari/concept','path':'style.json',
                     'sha256':hashlib.sha256(b'{}').hexdigest(),'offset':0}
        with patch.object(recursive_folders,'_ROOT_FETCH',root), \
             root.hold('root_transfer_1','binari'),root.hold('root_transfer_2','binari'):
            reply=self.value('npc_folder_file_chunk',**scoped_args)
            self.assertEqual(base64.b64decode(reply['base64']),b'{}')
            blocked=self.tool('npc_folder_file_chunk',scope='binari',path='guide.bin',sha256=self.sha,offset=0)
            self.assertTrue(blocked['isError'])
            self.assertEqual(json.loads(blocked['content'][0]['text']),{'error':'FOLDER_WAIT_TIMEOUT','status':503})
        self.assertEqual(self.value('npc_folder_file_chunk',scope='binari',path='guide.bin',sha256=self.sha,offset=0)['size'],len(self.data))

    def test_scoped_comparisons_have_four_slots_and_keep_root_independent(self):
        scoped=self.file.parent/'concept';scoped.mkdir()
        (scoped/'style.json').write_bytes(b'{}')
        capacity=recursive_folders._FolderCapacity('compare-scoped',4,wait_seconds=.06)
        with patch.object(recursive_folders,'_SCOPED_COMPARE',capacity):
            with capacity.hold('fixture','binari/concept'),capacity.hold('fixture','binari/npcs'), \
                 capacity.hold('fixture','binari/props'):
                self.value('npc_folders_compare',scope='binari/concept',files=[])
                with capacity.hold('fixture','binari/cinematics'):
                    blocked=self.tool('npc_folders_compare',scope='binari/concept',files=[])
                    self.assertTrue(blocked['isError'])
                    self.assertEqual(json.loads(blocked['content'][0]['text']),{'error':'FOLDER_WAIT_TIMEOUT','status':503})
                    self.value('npc_folders_compare',scope='binari',files=[])

    def test_waiting_compare_succeeds_on_release_with_same_request(self):
        capacity=recursive_folders._FolderCapacity('compare-root',1,wait_seconds=.8)
        waiting=threading.Event();entered=threading.Event();finished=[]
        def log(event,**_):
            if event=='pds_folder_wait':waiting.set()
        def requested():
            entered.set()
            finished.append(self.tool('npc_folders_compare',scope='binari',files=[]))
        waiter=threading.Thread(target=requested,daemon=True)
        with patch.object(recursive_folders,'_ROOT_COMPARE',capacity),patch.object(recursive_folders,'_log_capacity',side_effect=log) as events:
            with capacity.hold('fixture','binari'):
                waiter.start()
                self.assertTrue(entered.wait(1))
                self.assertTrue(waiting.wait(1))
                self.assertTrue(waiter.is_alive())
            waiter.join(2)
        self.assertEqual(len(finished),1)
        self.assertFalse(finished[0]['isError'])
        queued=next(x for x in events.call_args_list if x.args==('pds_folder_wait',))
        acquired=next(x for x in events.call_args_list if x.args==('pds_folder_wait_acquired',))
        self.assertEqual(queued.kwargs['request'],acquired.kwargs['request'])
        self.assertEqual(list(capacity.waiting),[])
        self.assertEqual(capacity.active,{})

    def test_fetch_contention_reports_both_holders_and_releases_after_error(self):
        capacity=recursive_folders._FolderCapacity('fetch',2,wait_seconds=.03)
        with patch.object(recursive_folders,'_log_capacity') as log:
            with capacity.hold('http_whole_file','binari/a'):
                with self.assertRaisesRegex(RuntimeError,'test exit'):
                    with capacity.hold('mcp_file_chunk','binari/b'):
                        with self.assertRaisesRegex(recursive_folders.FolderError,'FOLDER_WAIT_TIMEOUT'):
                            with capacity.hold('mcp_file_chunk','binari/c'):self.fail('acquired third slot')
                        raise RuntimeError('test exit')
                with capacity.hold('mcp_file_chunk','binari/c'):pass
            waiting,busy,*released=log.call_args_list
            self.assertEqual(waiting.args,('pds_folder_wait',))
            self.assertEqual(busy.args,('pds_folder_busy',))
            self.assertEqual([h['scope'] for h in busy.kwargs['holders']],['binari/a','binari/b'])
            self.assertEqual({c.kwargs['request']['requestId'] for c in released},
                             {h['requestId'] for h in busy.kwargs['holders']})
            self.assertTrue(all(c.args==('pds_folder_busy_holder_released',) for c in released))

    def test_mount_missing_then_recovered_without_listener_restart(self):
        root=self.file.parent.parent
        away=root.with_name('not-mounted')
        root.rename(away)
        try:
            failure=self.tool('npc_project_folders_list')
            self.assertTrue(failure['isError'])
            self.assertEqual(json.loads(failure['content'][0]['text'])['status'],503)
            with self.assertRaises(HTTPError) as err:
                urlopen(self.url.removesuffix('/mcp')+'/v1/project-folders',timeout=3)
            self.assertEqual(err.exception.code,503)
        finally: away.rename(root)
        self.assertEqual(self.value('npc_project_folders_list'),{'projects':['binari']})

    def test_grouped_recursive_compare_and_hash_bound_bounded_chunks(self):
        b=self.value('npc_folders_compare',scope='binari',files=[])
        self.assertEqual(b['scope'],'binari')
        visible={x['path']:x for g in b['groups']for x in g['files']}
        self.assertEqual(set(visible),{'guide.bin','project.json'})
        self.assertEqual(self.value('npc_folders_compare',scope='binari',
            files=[{k:v for k,v in x.items()if k!='size'}for x in visible.values()]),{'scope':'binari','groups':[]})
        args={'scope':'binari','path':'guide.bin','sha256':self.sha}
        head=self.value('npc_folder_file_chunk',**args,offset=0)
        tail=self.value('npc_folder_file_chunk',**args,offset=head['nextOffset'])
        self.assertEqual((head['size'],head['offset'],head['nextOffset'],tail['offset'],tail['nextOffset']),
                         (len(self.data),0,CHUNK,CHUNK,None))
        self.assertEqual(base64.b64decode(head['base64'])+base64.b64decode(tail['base64']),self.data)
        self.file.write_bytes(self.data[:-1]+b'X')
        r=self.tool('npc_folder_file_chunk',**args,offset=CHUNK)
        self.assertTrue(r['isError']);self.assertEqual(json.loads(r['content'][0]['text'])['status'],409)

    def test_large_sparse_file_comparison_and_pinned_chunks_beyond_former_limit(self):
        size=MAX_LEGACY_BUFFERED_FILE+CHUNK+4
        with self.file.open('wb') as stream:
            stream.seek(size-4)
            stream.write(b'tail')
        digest=hashlib.sha256()
        with self.file.open('rb') as stream:
            while data:=stream.read(CHUNK):digest.update(data)
        h=digest.hexdigest()
        compare=self.value('npc_folders_compare',scope='binari',files=[])
        large=next(row for group in compare['groups'] for row in group['files'] if row['path']=='guide.bin')
        self.assertEqual(large,{'path':'guide.bin','sha256':h,'size':size})
        args={'scope':'binari','path':'guide.bin','sha256':h}
        with patch.object(recursive_folders.hashlib,'sha256',side_effect=AssertionError('file rehashed per chunk')):
            head=self.value('npc_folder_file_chunk',**args,offset=0)
            middle=self.value('npc_folder_file_chunk',**args,offset=MAX_LEGACY_BUFFERED_FILE)
            tail=self.value('npc_folder_file_chunk',**args,offset=middle['nextOffset'])
        self.assertEqual((len(base64.b64decode(head['base64'])),head['nextOffset']), (CHUNK,CHUNK))
        self.assertEqual((tail['size'],base64.b64decode(tail['base64']),tail['nextOffset']), (size,b'tail',None))
        pin=self.file.stat()
        with self.file.open('r+b') as stream:
            stream.seek(size-4);stream.write(b'edit')
        # Even a preserved mtime cannot reuse a stale identity/pin.
        os.utime(self.file,ns=(pin.st_atime_ns,pin.st_mtime_ns))
        self.assertTrue(self.tool('npc_folder_file_chunk',**args,offset=size-4)['isError'])
        self.assertEqual(json.loads(self.tool('npc_folder_file_chunk',**args,offset=size+1)['content'][0]['text'])['status'],409)
        digest=hashlib.sha256()
        with self.file.open('rb') as stream:
            while data:=stream.read(CHUNK):digest.update(data)
        current={**args,'sha256':digest.hexdigest()}
        self.assertEqual(json.loads(self.tool('npc_folder_file_chunk',**current,offset=size+1)['content'][0]['text'])['status'],416)

    def test_rejects_web_origins_and_unverified_inputs(self):
        empty={'jsonrpc':'2.0','id':7,'method':'tools/list'}
        for key,val,status in (('Origin','http://evil.invalid',403),('Host','bad',403),
                               ('Mcp-Session-Id','unexpected',400),('Accept','application/json',406)):
            self.assertEqual(self.http(empty,**{key:val})[0],status)
        self.assertEqual(self.http()[0],405)
        # Old display REST remains compatible, new recursive routes belong only to MCP here.
        for path,expected in (('/v1/project-folders',200),('/v1/folders/compare',404)):
            req=Request(self.url.removesuffix('/mcp')+path)
            try:r=urlopen(req,timeout=3)
            except HTTPError as e:r=e
            with r:self.assertEqual(r.code,expected)
        r=self.tool('npc_folders_compare',scope='binari/.internal',files=[])
        self.assertTrue(r['isError']);self.assertNotIn('structuredContent',r)
        self.assertEqual(self.rpc('tools/call',{'name':'execute','arguments':{}})['error']['code'],-32602)
        self.assertEqual(self.rpc('tools/call',{'name':'npc_project_folders_list','arguments':{'root':'/tmp'}})['error']['code'],-32602)

    def test_opt_in_deletion_delta_is_sorted_local_hashes_and_legacy_unchanged(self):
        name='npc_folders_compare';project=self.file.parent
        (project/'folder').mkdir();(project/'folder/new').write_bytes(b'new')
        supplied=[{'path':path,'sha256':sha} for path,sha in
                  [('z.png','c'*64),('guide.bin',self.sha),('a/one.png','a'*64),
                   ('a.png','b'*64),('project.json','d'*64)]]
        flags=next(tool for tool in self.rpc('tools/list')['result']['tools'] if tool['name']==name)
        self.assertEqual(flags['inputSchema']['properties']['includeDeleted'],{'type':'boolean','const':True})
        self.assertEqual(flags['inputSchema']['required'],['scope','files'])
        self.assertNotIn('deleted',flags['outputSchema']['required'])
        legacy=self.value(name,scope='binari',files=supplied)
        result=self.value(name,scope='binari',files=supplied,includeDeleted=True)
        self.assertEqual(legacy,{k:v for k,v in result.items() if k!='deleted'})
        self.assertEqual(result['deleted'],[
            {'path':'a.png','sha256':'b'*64},{'path':'a/one.png','sha256':'a'*64},{'path':'z.png','sha256':'c'*64}])
        self.assertEqual({r['path'] for g in result['groups'] for r in g['files']},{'project.json','folder/new'})
        self.assertEqual(self.value(name,scope='binari/folder',files=[],includeDeleted=True)['deleted'],[])
        self.assertFalse((project/'a.png').exists())
        self.assertEqual(self.file.read_bytes(),self.data)

    def test_confirmed_named_missing_empty_or_racing_scopes(self):
        from unittest.mock import patch
        from project_data_service import recursive_folders as rf
        name='npc_folders_compare';scope='binari/npcs/npc.test/animation-sequences'
        delta=[{'path':'idle/walk/nw.json','sha256':'a'*64}]
        legacy=self.tool(name,scope=scope,files=delta)
        self.assertEqual(json.loads(legacy['content'][0]['text']),
                         {'error':'FOLDER_SCOPE_NOT_FOUND','status':404})
        want={'scope':scope,'groups':[],'deleted':delta}
        self.assertEqual(self.value(name,scope=scope,files=delta,includeDeleted=True),want)
        directory=self.file.parent/'npcs/npc.test/animation-sequences';directory.mkdir(parents=True)
        self.assertEqual(self.value(name,scope=scope,files=delta,includeDeleted=True),want)
        again=rf._inventory
        def race(fd,**options):
            result=again(fd,**options)
            if options['hash_files']:directory.rename(directory.with_name('moved'))
            return result
        with patch.object(rf,'_inventory',side_effect=race):
            raced=self.tool(name,scope=scope,files=delta,includeDeleted=True)
        self.assertTrue(raced['isError']);self.assertNotIn('structuredContent',raced)
        self.assertEqual(json.loads(raced['content'][0]['text']),{'error':'FOLDER_SOURCE_CHANGED','status':409})
        configured_root=self.file.parent.parent
        away=configured_root.with_name('old-mount')
        configured_root.rename(away)
        try:
            failed=self.tool(name,scope=scope,files=delta,includeDeleted=True)
            self.assertTrue(failed['isError']);self.assertNotIn('structuredContent',failed)
            self.assertEqual(json.loads(failed['content'][0]['text'])['status'],503)
        finally:away.rename(configured_root)

    def test_no_tombstones_from_detached_canonical_root(self):
        from unittest.mock import patch
        from project_data_service import recursive_folders as rf
        root=self.file.parent.parent
        away=root.with_name('detached')
        old=rf._inventory
        def replace(fd,**options):
            result=old(fd,**options)
            if not options['hash_files']:
                root.rename(away)
                root.mkdir()
            return result
        with patch.object(rf,'_inventory',side_effect=replace):
            r=self.tool('npc_folders_compare',scope='binari',files=[{'path':'old.png','sha256':'a'*64}],
                        includeDeleted=True)
        self.assertTrue(r['isError']);self.assertNotIn('structuredContent',r)
        self.assertEqual(json.loads(r['content'][0]['text']),{'error':'FOLDER_SOURCE_CHANGED','status':409})

    def test_delete_delta_rejects_invalid_mixed_and_oversize_inputs(self):
        from project_data_service.recursive_folders import MAX_ENTRIES
        name='npc_folders_compare'
        for invalid in (False,1,None,'true'):
            rejected=self.rpc('tools/call',{'name':name,'arguments':{
                'scope':'binari','files':[],'includeDeleted':invalid}})
            self.assertEqual(rejected['error']['code'],-32602)
        pair={'path':'legitimate.png','sha256':'a'*64}
        for rows in ([pair,pair], [{**pair,'path':'../outside'}], [{**pair,'path':'.private'}],
                     [{**pair,'sha256':'invalid'}], [pair]*(MAX_ENTRIES+1)):
            failed=self.tool(name,scope='binari',files=rows,includeDeleted=True)
            self.assertTrue(failed['isError']);self.assertNotIn('structuredContent',failed)
            self.assertEqual(json.loads(failed['content'][0]['text'])['status'],400)

    def test_layer_catalog_sync_exposes_only_published_sets_and_current_files(self):
        project=self.file.parent
        owner='request.official.'+'7'*64
        bundle='background.layers.'+'a'*64
        orphan='background.layers.'+'b'*64
        base='background-layers'
        asset='c'*64+'.png'
        def write(path,raw):
            p=project/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        source=b'{"title":"layers"}'
        write(f'{base}/meta/content.json',json.dumps({
            'schemaVersion':'ngs.background-layer-folder-catalog.v1','itemIds':[bundle],
            'entries':{bundle:{'officialRequestId':owner,'revision':1,'sha256':hashlib.sha256(source).hexdigest()}}
        }).encode())
        write(f'{base}/{bundle}/source.json',source)
        write(f'{base}/{bundle}/{asset}',b'frame')
        write(f'{base}/{bundle}/versions/{owner}/receipt.json',b'internal')
        write(f'{base}/{orphan}/source.json',b'not published')
        roots=lambda **flags:set(self.value('npc_project_sync_folders',scope='binari',**flags)['folders'])
        self.assertEqual({scope for scope in roots(catalogScopes=3,backgroundLayerScopes=True) if scope.startswith(base)}, {base,f'{base}/meta',f'{base}/{bundle}'})
        self.assertFalse(any(scope.startswith(base) for scope in roots(catalogScopes=3)))
        result=self.value('npc_folders_compare',scope='binari',folder=f'{base}/{bundle}',files=[],includeDeleted=True)
        paths={f['path'] for group in result['groups'] for f in group['files']}
        self.assertEqual(paths,{f'{base}/{bundle}/source.json',f'{base}/{bundle}/{asset}'})

    def test_layer_catalog_gateway_accepts_unsorted_ids_without_domain_metadata_but_checks_scope(self):
        project=self.file.parent
        base=project/'background-layers'
        a='background.layers.'+'a'*64
        b='background.layers.'+'b'*64
        (base/'meta').mkdir(parents=True)
        for item in (a,b):
            (base/item).mkdir()
        catalog=base/'meta/content.json'
        def write(ids,entries):
            catalog.write_text(json.dumps({'itemIds':ids,'entries':entries,'schemaVersion':'writer-owned-version'}))
        def call():
            return self.tool('npc_project_sync_folders',scope='binari',catalogScopes=3,backgroundLayerScopes=True)
        entries={a:{'writerOwned':True},b:None}
        write([b,a],entries)
        result=call()
        self.assertFalse(result.get('isError',False))
        self.assertTrue(set('background-layers/'+i for i in (a,b))<=set(result['structuredContent']['folders']))
        for ids,invalid in (([a,a],entries),([a,'../bad'],entries),([a,b],{a:{}})):
            write(ids,invalid)
            error=call()
            self.assertTrue(error['isError'])
            self.assertEqual(json.loads(error['content'][0]['text'])['error'],'FOLDER_SOURCE_UNSAFE')

    def test_start_map_scope_exposes_only_saved_subtree_to_opt_in_receiver(self):
        project=self.file.parent
        def write(relative, raw):
            p=project/relative;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        base='cinematics/map-start'
        image=base+'/images/'+'d'*64+'.png'
        write('cinematics/meta/content.json',b'{}')
        write(base+'/placement.json',b'{}')
        write(image,b'image payload')
        ordinary=self.value('npc_project_sync_folders',scope='binari',catalogScopes=3)
        self.assertNotIn(base,ordinary['folders'])
        opted=self.value('npc_project_sync_folders',scope='binari',catalogScopes=3,mapStartScopes=True)
        self.assertTrue(opted['mapStartScopes'])
        self.assertIn(base,opted['folders'])
        found=self.value('npc_folders_compare',scope='binari',folder=base,files=[],includeDeleted=True)
        self.assertEqual({f['path'] for group in found['groups'] for f in group['files']},{base+'/placement.json',image})

    def test_map_assembly_revision3_discovery_uses_only_catalogs_and_exact_item_scopes(self):
        project=self.file.parent
        map_id='request.official.'+'a'*64
        assembly_id='request.official.'+'b'*64
        orphan='request.official.'+'c'*64
        def write(path,raw):
            p=project/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        write('cinematics/meta/content.json',b'{}')
        write(f'maps/{map_id}/16.json',b'map revision')
        write(f'maps/{orphan}/5.part.json',b'not committed')
        write(f'assemblies/{assembly_id}/7.json',b'assembly revision')
        write('assemblies/.hidden/secret.txt',b'internal')
        for kind,group,oid,revision,raw in (
            ('map','maps',map_id,16,b'map revision'),('assembly','assemblies',assembly_id,7,b'assembly revision')):
            write(group+'/meta/content.json',json.dumps({
                'schemaVersion':f'ngs.{kind}-folder-catalog.v1','itemIds':[oid],
                'entries':{oid:{'revision':revision,'sha256':hashlib.sha256(raw).hexdigest()}}
            }).encode())
        roots=lambda version:set(self.value('npc_project_sync_folders',scope='binari',catalogScopes=version)['folders'])
        with patch.object(recursive_folders,'_read',wraps=recursive_folders._read) as read:
            self.assertEqual(roots(3)-roots(2),{
                f'maps/{map_id}','maps/meta',
                })
            self.assertEqual([x.args[1] for x in read.call_args_list],['content.json'])
        source=configured(project.parent,'127.0.0.1',validate_mount=False)
        source.read_checkpoints=((('binari','cinematics'),'.scene-tx.json'),
            (('binari','maps'),'.catalog-txn.json'),(('binari','assemblies'),'.catalog-txn.json'))
        args={'scope':'binari','folder':f'maps/{map_id}','includeDeleted':True,'files':[]}
        with patch.object(recursive_folders,'_read',wraps=recursive_folders._read) as read:
            answer=recursive_folders.compare(source,args)
            self.assertEqual([x.args[1] for x in read.call_args_list],['16.json'])
            self.assertEqual(len(answer['groups'][0]['files']),1)
        write('assemblies/.catalog-txn.json',b'{}')
        self.assertEqual(recursive_folders.compare(source,args),answer)
        write('maps/.catalog-txn.json',b'{}')
        with self.assertRaisesRegex(recursive_folders.FolderError,'FOLDER_DOMAIN_COMMIT_IN_PROGRESS'):
            recursive_folders.compare(source,args)
        (project/'maps/.catalog-txn.json').unlink()
        (project/f'maps/{map_id}/16.json').unlink()
        (project/f'maps/{map_id}').rmdir()
        row=answer['groups'][0]['files'][0]
        self.assertEqual(recursive_folders.compare(source,{**args,'files':[{k:row[k] for k in ('path','sha256')} ]})['deleted'],
                         [{k:row[k] for k in ('path','sha256')}])
