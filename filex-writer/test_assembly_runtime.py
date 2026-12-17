"""Scoped HTTP publisher and project replica inventory; no live content."""
import base64
import hashlib
import json
import unittest

from assembly_contract import wire
from project_data_service.project_folders import ProjectFolders
from project_data_service.story_sync_snapshot import scan
import test_scope_registry as scope_tests

class AssemblyRuntimeTest(unittest.TestCase):
    setUp = scope_tests.UnifiedFixture.setUp
    call = scope_tests.UnifiedFixture.call
    route='/v1/scopes/cinematics/workflow/assemblies/runtime/'

    def fixture(self, formal=True):
        self.aid='assembly.scene.'+'1'*64
        self.pin={'assemblyId': self.aid, 'revision':2, 'officialRequestId':'request.official.'+'2'*64}
        self.folder=self.data/'assemblies'/self.aid/'data'/'2'
        self.folder.mkdir(parents=True)
        graph={'schemaVersion':'ngs.scene-playback.v1','actions':[],'propRecipes':[],'audioCues':[]}
        raw=wire(graph)+b'\n'
        self.meta={'id':self.aid,'revision':2,'projectId':'binari','schemaVersion':'ngs.scene-assembly',
                   'officialRequestId':self.pin['officialRequestId'],'files':{'playback.json':hashlib.sha256(raw).hexdigest()} if formal else {}}
        (self.folder.parents[1]/'metadata.json').write_bytes(wire(self.meta)+b'\n')
        (self.folder/'playback.json').write_bytes(raw)
        root='Map/art-'+'e'*64
        def row(path,data):
            return({'path':path,'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)},data)
        doc={'schemaVersion':'ngs.unity-assembly-package.v2','assemblyId':self.aid,'revision':2}
        paths={'Actor/PointRouteActor.json':{},'Map/route.json':{},'actors-runtime.json':{},'scene-runtime.json':{},
               'dialogue-runtime.json':{},'assembly-package.json':doc,root+'/placement-render-plan.json':{},
               root+'/map-spatial-placement.json':{}}
        self.rows=[row(k,wire(v)) for k,v in sorted(paths.items())]
        self.manifest={'schemaVersion':'ngs.unity-assembly-preload.v1','files':[r for r,_ in self.rows]}
        return self.pin

    def upload(self,row,raw,status=200,token='media'):
        return self.call(self.route+'object',token,
            {**self.pin,'sha256':row['sha256'],'bytes':row['bytes'],'base64':base64.b64encode(raw).decode()},status)

    def seal(self,status=200,**overrides):
        return self.call(self.route+'seal','media',{**self.pin,'manifest':self.manifest,**overrides},status)

    def test_scoped_atomic_seal_and_retry(self):
        self.fixture()
        row,raw=self.rows[0]
        self.upload(row,raw,status=401,token='concept')
        self.call(self.route+'seal','media',{**self.pin,'manifest':self.manifest},status=401,extra={'Origin':'https://foreign.example'})
        self.upload(row,raw)
        self.assertFalse((self.folder/'runtime').exists())
        self.assertTrue((self.folder/'.runtime-stage'/'objects'/row['sha256']).exists())
        self.assertFalse(any('/runtime/' in p for p in self.snapshot_paths()))
        self.seal(status=404)  # an object not uploaded
        self.assertFalse((self.folder/'runtime').exists())
        other=b'abandoned'
        self.upload({'sha256':hashlib.sha256(other).hexdigest(),'bytes':len(other)},other)
        for entry,data in self.rows:self.upload(entry,data)
        ack=self.seal()
        self.assertEqual(ack,self.seal())
        self.upload(row,raw)  # idempotent after sealing
        self.assertFalse((self.folder/'.runtime-stage').exists())
        self.assertEqual({p.name for p in (self.folder/'runtime'/'objects').iterdir()},
                         {entry['sha256'] for entry,_ in self.rows})
        self.assertEqual(json.loads((self.folder/'runtime'/'manifest.json').read_bytes()),{**self.pin,'manifest':self.manifest})
        paths=self.snapshot_paths()
        self.assertIn(f'assemblies/{self.aid}/data/2/runtime/manifest.json',paths)
        self.assertIn(f'assemblies/{self.aid}/data/2/runtime/objects/'+row['sha256'],paths)
        self.assertFalse(any('runtime-stage' in p for p in paths))
        changed={**self.manifest,'files':sorted([*self.manifest['files'],dict(row,path='Map/self-portals.json')],key=lambda x:x['path'])}
        self.seal(409,manifest=changed)

    def snapshot_paths(self):
        # The existing fixture mounts individual scopes under its own data path;
        # PDS snapshot expects canonical-files/binari and supports the same files
        # without following a symlink, so copy this small test fixture read-only.
        root=self.root/'canonical-files'
        root.mkdir(exist_ok=True)
        import shutil
        target=root/'binari'/'assemblies'
        if target.exists():shutil.rmtree(target)
        shutil.copytree(self.data/'assemblies',target)
        snap=scan(ProjectFolders(root),'binari','assemblies')
        return [path for f in snap.folders.values() for path,*_ in f.rows]

    def test_publication_cli_uses_existing_scoped_credential(self):
        self.fixture()
        from importlib.util import module_from_spec,spec_from_file_location
        from pathlib import Path
        p=Path(__file__).resolve().parents[1]/'tools'/'formal-runtime'/'seal.py'
        spec=spec_from_file_location('runtime_seal_cli',p)
        module=module_from_spec(spec);spec.loader.exec_module(module)
        package=self.root/'compile-output'
        package.mkdir()
        for row,raw in self.rows:
            target=package/row['path'];target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(raw)
        (package/'preload-manifest.json').write_bytes(wire(self.manifest))
        receipt=module.publish(package,self.origin,self.tokens['media'],self.pin)
        self.assertEqual(receipt,{'sealed':True,**self.pin,'files':len(self.rows)})

    def test_invalid_assets_fixture_paths_and_formal_revision_are_rejected(self):
        self.fixture()
        row,raw=self.rows[0]
        self.upload(row,b'X'+raw[1:],status=400)
        injected={**self.manifest,'files':sorted([*self.manifest['files'],dict(row,path='AdventurePlaytest/playtest.json')],key=lambda x:x['path'])}
        self.seal(400,manifest=injected)
        self.seal(409,revision=1)
        p=self.folder.parents[1]/'metadata.json'
        p.write_bytes(wire({**self.meta,'files':{}})+b'\n')
        self.assertIn(b'ASSEMBLY_RUNTIME_FORMAL_PLAYBACK_REQUIRED',self.upload(row,raw,status=409))
        self.assertFalse((self.folder/'runtime').exists())

if __name__=='__main__': unittest.main()
