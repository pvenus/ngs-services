import tempfile,unittest
from pathlib import Path
from background_layer_store import CATALOG,CATALOG_SCHEMA,archive_path,call,dump,hash_parts,wire,sha,remove_background_layer_folder,LAYER_DELETE_ROOT
from media_store import CinematicProjectStore
from server import Conflict

class ArchiveTest(unittest.TestCase):
    def test_quarantines_only_partial_set_and_refuses_late_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=CinematicProjectStore(tmp)
            oid='request.official.'+'a'*64
            bundle='background.layers.'+hash_parts(['background.layer.workflow',oid])
            data={'parentId':oid,'bundleId':bundle}
            untouched=store.layout_path('background-layer-sets/unrelated.png')
            untouched.parent.mkdir()
            untouched.write_bytes(b'neighbour')
            src='background-layer-sets/'+bundle+'/a.png'
            store.write(store.layout_path(src),b'fixture')
            proof=call(store,'archive',data)
            self.assertEqual(call(store,'archive',data),proof)
            self.assertFalse(store.layout_path(src).exists())
            self.assertEqual(untouched.read_bytes(),b'neighbour')
            self.assertEqual(store.layout_path(archive_path(oid)+'/target/a.png').read_bytes(),b'fixture')
            with self.assertRaisesRegex(Conflict,'CANCELLED'):call(store,'set',data)

    def test_does_not_archive_catalogued_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=CinematicProjectStore(tmp)
            oid='request.official.'+'a'*64
            bundle='background.layers.'+hash_parts(['background.layer.workflow',oid])
            dump(store,CATALOG,{'schemaVersion':CATALOG_SCHEMA,'itemIds':[bundle],'entries':{bundle:{}}})
            with self.assertRaisesRegex(Conflict,'ALREADY_PUBLISHED'):call(store,'archive',{'parentId':oid,'bundleId':bundle})

    def test_published_layer_deletion_checks_pin_dependency_and_replay(self):
        from single_target_delete import PinnedDeleteRejected
        with tempfile.TemporaryDirectory() as tmp:
            store=CinematicProjectStore(tmp)
            bid='background.layers.'+'a'*64
            other='background.layers.'+'b'*64
            oid='request.official.'+'c'*64
            command={'operationId':'workflow.task.'+'d'*64,
                     'target':{'root':LAYER_DELETE_ROOT,'path':bid,'kind':'directory'},
                     'expected':{'revision':2,'officialRequestId':oid}}
            entries={}
            def add(id,**extra):
                row={'id':id,'revision':2,'officialRequestId':oid,**extra}
                dump(store,f'background-layer-sets/{id}/source.json',row)
                entries[id]={'sha256':sha(wire(row)),'revision':2,'officialRequestId':oid}
                dump(store,CATALOG,{'schemaVersion':CATALOG_SCHEMA,'entries':entries,'itemIds':sorted(entries)})
            add(bid);add(other,reference={'bundleId':bid})
            with self.assertRaises(PinnedDeleteRejected):
                remove_background_layer_folder(store,command)
            add(other)
            add(bid,assets=[{'id':x,'role':x} for x in ('original','far','middle','near')])
            with self.assertRaises(PinnedDeleteRejected):
                remove_background_layer_folder(store,command)
            self.assertTrue(store.layout_path(f'background-layer-sets/{bid}/source.json').exists())
            add(bid)
            with self.assertRaises(PinnedDeleteRejected):
                remove_background_layer_folder(store,{**command,'expected':{**command['expected'],'revision':1}})
            result=remove_background_layer_folder(store,command)
            self.assertIs(result['targetAbsent'],True)
            self.assertEqual(remove_background_layer_folder(store,command),result)
            self.assertTrue(store.layout_path(f'background-layer-sets/{other}/source.json').exists())
            self.assertFalse(store.layout_path(f'background-layer-sets/{bid}').exists())
            self.assertTrue(store.layout_path('background-layer-sets/.storage-quarantine/'+result['recoveryId']+'/target/source.json').exists())
            with self.assertRaisesRegex(Conflict,'DELETED'):
                call(store,'set',{'parentId':oid,'bundleId':bid})


    def test_only_unreferenced_formal_three_depth_variation_is_deletable(self):
        from single_target_delete import PinnedDeleteRejected
        with tempfile.TemporaryDirectory() as tmp:
            store=CinematicProjectStore(tmp)
            ids={k:'background.layers.'+k*64 for k in 'abc'}
            requests={k:'request.official.'+k*64 for k in 'abc'}
            assets=[{'id':x,'role':x,'sha256':str(i)*64}
                    for i,x in enumerate(('original','far','middle','near'))]
            source_depth={a['id']:a['sha256'] for a in assets[1:]}
            entries={}
            def add(k,**extra):
                bid=ids[k]
                row={'id':bid,'revision':1,'officialRequestId':requests[k],**extra}
                dump(store,f'background-layer-sets/{bid}/source.json',row)
                entries[bid]={'sha256':sha(wire(row)),'revision':1,'officialRequestId':requests[k]}
                dump(store,CATALOG,{'schemaVersion':CATALOG_SCHEMA,'entries':entries,'itemIds':sorted(entries)})
            def ref(k):
                return {'bundleId':ids[k],'officialRequestId':requests[k],'sha256':assets[0]['sha256']}
            def delete(k):
                return remove_background_layer_folder(store,{'operationId':'workflow.task.'+k*64,
                    'target':{'root':LAYER_DELETE_ROOT,'path':ids[k],'kind':'directory'},
                    'expected':{'officialRequestId':requests[k],'revision':1}})
            add('a',assets=assets)
            add('b',assets=assets,depthGroup='regenerate-three',reference=ref('a'),sourceDepthSha256={})
            with self.assertRaises(PinnedDeleteRejected):delete('b')
            add('b',assets=assets,depthGroup='regenerate-three',reference=ref('a'),sourceDepthSha256=source_depth)
            add('c',reference=ref('b'))
            with self.assertRaises(PinnedDeleteRejected):delete('a')
            with self.assertRaises(PinnedDeleteRejected):delete('b')
            self.assertTrue(delete('c')['targetAbsent'])
            self.assertTrue(delete('b')['targetAbsent'])
            self.assertTrue(store.layout_path(f'background-layer-sets/{ids["a"]}/source.json').exists())
