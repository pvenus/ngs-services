from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import TestCase

from prop_package_contract import sha
from prop_package_store import PropPackageStore
from test_prop_package_http import make


class PropFolderCatalogTests(TestCase):
    def setUp(self):
        work=TemporaryDirectory();self.addCleanup(work.cleanup)
        root=Path(work.name).resolve()/'props';root.mkdir()
        self.store=PropPackageStore(root)

    def publish(self,char='a',prop='lantern'):
        e=make(char,prop_id=prop)
        self.store.publish({k:e[k] for k in ('manifest','candidate','media')})
        return {k:self.store.head(prop)[k] for k in ('propId','revision','sha256')}

    def test_bootstrap_preserves_all_existing_data(self):
        q=self.publish()
        prop=self.store.root/'lantern'
        before={str(p.relative_to(prop)):p.read_bytes() for p in prop.rglob('*') if p.is_file()}
        self.assertEqual(self.store.migrate_layout(),{'props':1})
        self.assertEqual(self.store.migrate_layout(),{'props':1})
        self.assertEqual(self.store._catalog()['entries'],{'lantern':{'sha256':sha(before['metadata.json'])}})
        self.assertEqual(self.store.read(q)['manifest']['propId'],'lantern')
        self.assertEqual(before,{str(p.relative_to(prop)):p.read_bytes() for p in prop.rglob('*') if p.is_file()})

    def test_distinct_prop_lock_does_not_block(self):
        self.store.migrate_layout()
        finished=Event();errors=[]
        def job():
            try:self.publish('b','lantern-two')
            except BaseException as error:errors.append(error)
            finally:finished.set()
        with self.store._item_lock('lantern'):
            t=Thread(target=job);t.start()
            self.assertTrue(finished.wait(5))
        t.join()
        self.assertFalse(errors)
        self.assertEqual(self.store._catalog()['itemIds'],['lantern-two'])

    def test_recovery_after_pointer_write_before_catalog_write(self):
        self.store.migrate_layout()
        original=self.store.write
        def interrupted(path,content):
            if path==self.store.root/'meta'/'content.json':raise OSError('test interruption')
            original(path,content)
        self.store.write=interrupted
        with self.assertRaises(OSError):self.publish()
        self.store.write=original
        self.assertTrue(self.store.head('lantern'))
        self.assertEqual(self.store._catalog()['itemIds'],['lantern'])
        self.assertFalse((self.store.root/'.catalog-txn.json').exists())

    def test_delete_timestamp_backup_and_replay(self):
        self.store.migrate_layout()
        q=self.publish()
        command={'operationId':'delete-test','target':{'root':'canonical-files/binari/props','path':'lantern','kind':'directory'},
                 'expected':{k:q[k] for k in ('revision','sha256')}}
        receipt=self.store.remove_package(command)
        self.assertEqual(self.store.remove_package(command),receipt)
        version,=list((self.store.root/'.versions').iterdir())
        self.assertRegex(version.name,r'^\d{8}T\d{6}\.\d{3}Z$')
        self.assertTrue((version/'target'/'metadata.json').is_file())
        self.assertEqual(self.store._catalog()['itemIds'],[])
