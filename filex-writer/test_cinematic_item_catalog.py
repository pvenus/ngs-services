import tempfile
import unittest
from pathlib import Path

from assembly_contract import STATE
from assembly_store import ASSEMBLY_DELETE_ROOT,call,remove_assembly_folder
from media_store import cinematic_item_activate_latest_only as activate_latest_only,cinematic_item_get_catalog as get_catalog,cinematic_item_migrate as migrate,cinematic_item_journal_path as journal_path
from map_store import MAP_SCHEMA,map_revision,remove_map_folder,MAP_DELETE_ROOT
from media_store import CinematicProjectStore

MAP='request.official.'+'a'*64
ASSEMBLY='request.official.'+'b'*64
MAP2='request.official.'+'2'*64
ASM2='request.official.'+'3'*64
MAP3='request.official.'+'4'*64
ASM3='request.official.'+'5'*64

class CatalogFixture(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.store=CinematicProjectStore(Path(tmp.name))
        self.graph={'title':'Test','regions':[{'id':'zone-1'}],'startRegionId':'zone-1','connections':[]}
        self.create_map(1,MAP)
        self.create_assembly(1,ASSEMBLY)
    def create_map(self,n,oid):
        return map_revision(self.store,{'schemaVersion':MAP_SCHEMA,'projectId':'binari','mapId':MAP,
            'revision':n,'officialRequestId':oid,'updatedAt':n,'graph':self.graph},True)
    def create_assembly(self,n,oid,*,metadata=False):
        value={'schemaVersion':STATE,'projectId':'binari','assemblyId':ASSEMBLY,'revision':n,'officialRequestId':oid,
               'updatedAt':n,'title':'Assembly','map':{'mapId':MAP,'revision':1,'officialRequestId':MAP},'puzzles':[]}
        if not metadata:return call(self.store,'publish',value)
        return call(self.store,'metadata-update',{'expected':{'revision':2,'officialRequestId':ASM2},'state':value})
    def test_cutover_and_next_publish_keep_only_original_and_ports(self):
        maps=self.store.root/'maps'/MAP;assemblies=self.store.root/'assemblies'/ASSEMBLY
        self.assertEqual(migrate(self.store,'maps',dry_run=True),{'items':1})
        self.assertIsNone(get_catalog(self.store,'maps'))
        self.assertEqual(migrate(self.store,'maps'),{'items':1})
        self.assertEqual(migrate(self.store,'assemblies'),{'items':1})
        self.create_map(2,MAP2);self.create_assembly(2,ASM2)
        old_map=(maps/'1.json').read_bytes()
        originals={path:path.read_bytes() for root in (maps,assemblies) for path in root.glob('2*.json')}
        report=activate_latest_only(self.store,'maps')
        self.assertEqual(report,{'items':1,'oldFiles':4,'missingCurrentMap':[],'incompatibleCurrentMap':[]})
        self.assertTrue((maps/'1.json').exists())
        for group in ('maps','assemblies'):activate_latest_only(self.store,group,dry_run=False)
        self.assertTrue(all(path.read_bytes()==raw for path,raw in originals.items()))
        self.assertFalse((maps/'1.json').exists());self.assertFalse((assemblies/'1.json').exists())
        latest=call(self.store,'map',{'mapId':MAP})
        self.assertEqual(latest['officialRequestId'],MAP2)
        # Even if a stale old file appears manually, a missing active original
        # is absent, not a fallback or an admissible explicit revision.
        saved=(maps/'2.json').read_bytes()
        (maps/'2.json').unlink();(maps/'1.json').write_bytes(old_map)
        with self.assertRaises(FileNotFoundError):call(self.store,'map',{'mapId':MAP})
        with self.assertRaises(FileNotFoundError):map_revision(self.store,{'mapId':MAP,'revision':1})
        (maps/'2.json').write_bytes(saved);(maps/'1.json').unlink()
        self.assertEqual(call(self.store,'head',{'assemblyId':ASSEMBLY})['map']['mapId'],MAP)
        self.assertEqual(self.create_map(3,MAP3)['revision'],3)
        advanced=self.create_assembly(3,ASM3,metadata=True)
        self.assertEqual(self.create_assembly(3,ASM3,metadata=True),advanced)
        self.assertFalse((maps/'2.json').exists());self.assertFalse((maps/'map-start'/'2.portals.json').exists())
        self.assertFalse((assemblies/'2.json').exists())
        self.assertEqual(get_catalog(self.store,'maps')['entries'][MAP]['revision'],3)
        self.assertEqual(get_catalog(self.store,'assemblies')['entries'][ASSEMBLY]['revision'],3)
        self.assertFalse((self.store.root/'maps'/'.versions').exists())
        self.assertFalse((self.store.root/'assemblies'/'.versions').exists())
        for i,(remove,scope,oid,publisher,group) in enumerate((
                (remove_map_folder,MAP_DELETE_ROOT,MAP,MAP3,'maps'),
                (remove_assembly_folder,ASSEMBLY_DELETE_ROOT,ASSEMBLY,ASM3,'assemblies')),1):
            command={'operationId':'workflow.task.'+str(i)*64,'target':{'root':scope,'path':oid,'kind':'directory'},
                     'expected':{'revision':3,'officialRequestId':publisher}}
            out=remove(self.store,command)
            self.assertTrue(out['ok'])
            self.assertEqual(remove(self.store,command),out)
            self.assertEqual(get_catalog(self.store,group)['itemIds'],[])
            archive=self.store.root/group/'.storage-quarantine'
            self.assertEqual(len(list(archive.rglob('3.json'))),1)
            self.assertFalse(journal_path(self.store,group).exists())

    def test_catalog_reconciles_durable_map_if_failure_after_committing_content(self):
        maps=self.store.root/'maps'/MAP
        migrate(self.store,'maps')
        old=self.store.write
        def fail_index(path,content):
            if path==self.store.root/'maps/meta/content.json':raise OSError('power loss')
            old(path,content)
        self.store.write=fail_index
        with self.assertRaisesRegex(OSError,'power loss'):self.create_map(2,MAP2)
        self.assertTrue((maps/'2.json').exists())
        self.assertTrue(journal_path(self.store,'maps').exists())
        self.assertEqual(get_catalog(self.store,'maps')['entries'][MAP]['revision'],1)
        self.store.write=old
        with self.store.lock():pass
        self.assertEqual(get_catalog(self.store,'maps')['entries'][MAP]['revision'],2)
        self.assertFalse(journal_path(self.store,'maps').exists())
