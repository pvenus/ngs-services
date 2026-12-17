import tempfile,unittest
from pathlib import Path
from background_layer_store import CATALOG,CATALOG_SCHEMA,archive_path,call,dump,hash_parts,wire,sha,remove_background_layer_folder,LAYER_DELETE_ROOT
from media_store import CinematicProjectStore
from server import Conflict

class ArchiveTest(unittest.TestCase):
    def test_quarantines_only_partial_set_and_refuses_late_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/'cinematics').mkdir();store=CinematicProjectStore(Path(tmp)/'cinematics')
            oid='request.official.'+'a'*64
            bundle='background.layers.'+hash_parts(['background.layer.workflow',oid])
            data={'parentId':oid,'bundleId':bundle}
            untouched=store.layout_path('background-layers/unrelated.png')
            untouched.parent.mkdir()
            untouched.write_bytes(b'neighbour')
            src='background-layers/'+bundle+'/a.png'
            store.write(store.layout_path(src),b'fixture')
            proof=call(store,'archive',data)
            self.assertEqual(call(store,'archive',data),proof)
            self.assertFalse(store.layout_path(src).exists())
            self.assertEqual(untouched.read_bytes(),b'neighbour')
            self.assertEqual(store.layout_path(archive_path(oid)+'/target/a.png').read_bytes(),b'fixture')
            with self.assertRaisesRegex(Conflict,'CANCELLED'):call(store,'set',data)

    def test_does_not_archive_catalogued_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/'cinematics').mkdir();store=CinematicProjectStore(Path(tmp)/'cinematics')
            oid='request.official.'+'a'*64
            bundle='background.layers.'+hash_parts(['background.layer.workflow',oid])
            dump(store,CATALOG,{'schemaVersion':CATALOG_SCHEMA,'itemIds':[bundle],'entries':{bundle:{}}})
            with self.assertRaisesRegex(Conflict,'ALREADY_PUBLISHED'):call(store,'archive',{'parentId':oid,'bundleId':bundle})

    def test_published_layer_deletion_checks_exact_pin_and_replay(self):
        from single_target_delete import PinnedDeleteRejected
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/'cinematics').mkdir();store=CinematicProjectStore(Path(tmp)/'cinematics')
            bid='background.layers.'+'a'*64
            other='background.layers.'+'b'*64
            oid='request.official.'+'c'*64
            command={'operationId':'workflow.task.'+'d'*64,
                     'target':{'root':LAYER_DELETE_ROOT,'path':bid,'kind':'directory'},
                     'expected':{'revision':2,'officialRequestId':oid}}
            entries={}
            def add(id,**extra):
                row={'id':id,'revision':2,'officialRequestId':oid,**extra}
                dump(store,f'background-layers/{id}/source.json',row)
                entries[id]={'sha256':sha(wire(row)),'revision':2,'officialRequestId':oid}
                dump(store,CATALOG,{'schemaVersion':CATALOG_SCHEMA,'entries':entries,'itemIds':sorted(entries)})
            add(bid,depthGroup='regenerate-three',assets=[{'id':x,'role':x} for x in ('original','far','middle','near')])
            add(other,reference={'bundleId':bid})
            with self.assertRaises(PinnedDeleteRejected):
                remove_background_layer_folder(store,{**command,'expected':{**command['expected'],'revision':1}})
            result=remove_background_layer_folder(store,command)
            self.assertIs(result['targetAbsent'],True)
            self.assertEqual(remove_background_layer_folder(store,command),result)
            self.assertTrue(store.layout_path(f'background-layers/{other}/source.json').exists())
            self.assertFalse(store.layout_path(f'background-layers/{bid}').exists())
            self.assertTrue(store.layout_path('background-layers/.storage-quarantine/'+result['recoveryId']+'/target/source.json').exists())
            with self.assertRaisesRegex(Conflict,'DELETED'):
                call(store,'set',{'parentId':oid,'bundleId':bid})


    def test_reference_chain_protects_base_but_allows_intermediate_and_later_variations(self):
        from single_target_delete import PinnedDeleteRejected
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/'cinematics').mkdir();store=CinematicProjectStore(Path(tmp)/'cinematics')
            ids={k:'background.layers.'+k*64 for k in 'abc'}
            requests={k:'request.official.'+k*64 for k in 'abc'}
            assets=[{'id':x,'role':x,'sha256':str(i)*64}
                    for i,x in enumerate(('original','far','middle','near'))]
            source_depth={a['id']:a['sha256'] for a in assets[1:]}
            entries={}
            def add(k,**extra):
                bid=ids[k]
                row={'id':bid,'revision':1,'officialRequestId':requests[k],**extra}
                dump(store,f'background-layers/{bid}/source.json',row)
                entries[bid]={'sha256':sha(wire(row)),'revision':1,'officialRequestId':requests[k]}
                dump(store,CATALOG,{'schemaVersion':CATALOG_SCHEMA,'entries':entries,'itemIds':sorted(entries)})
            def ref(k):
                return {'bundleId':ids[k],'officialRequestId':requests[k],'sha256':assets[0]['sha256']}
            def delete(k):
                return remove_background_layer_folder(store,{'operationId':'workflow.task.'+k*64,
                    'target':{'root':LAYER_DELETE_ROOT,'path':ids[k],'kind':'directory'},
                    'expected':{'officialRequestId':requests[k],'revision':1}})
            add('a',assets=assets)
            add('b',assets=assets,depthGroup='regenerate-three',reference=ref('a'),sourceDepthSha256=source_depth)
            add('c',assets=assets,depthGroup='regenerate-three',reference=ref('b'),sourceDepthSha256=source_depth)
            self.assertTrue(delete('b')['targetAbsent'])
            with self.assertRaisesRegex(PinnedDeleteRejected,'initial 3-layer split'):
                delete('a')
            self.assertTrue(store.layout_path(f'background-layers/{ids["a"]}/source.json').exists())
            self.assertFalse(store.layout_path(f'background-layers/.deleted/{ids["a"]}.json').exists())
            kept=store.layout_path(f'background-layers/{ids["c"]}/source.json')
            self.assertTrue(kept.exists())
            self.assertIn(ids["b"],kept.read_text())
            self.assertTrue(delete('c')['targetAbsent'])

    def test_whole_background_delete_pins_all_descendants_and_resumes_after_unpublish(self):
        from unittest.mock import patch
        from single_target_delete import PinnedDeleteRejected,SingleTargetDelete
        from background_layer_store import load
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/'cinematics').mkdir();store=CinematicProjectStore(Path(tmp)/'cinematics')
            bid=lambda k:'background.layers.'+k*64
            rid=lambda k:'request.official.'+k*64
            assets=[{'id':x,'role':x,'sha256':str(i)*64} for i,x in enumerate(('original','far','middle','near'))]
            ref=lambda k:{'bundleId':bid(k),'officialRequestId':rid(k),'sha256':assets[0]['sha256']}
            base=lambda k:{'id':bid(k),'revision':1,'officialRequestId':rid(k),'assets':assets}
            rows=[base('a'),{**base('b'),'depthGroup':'regenerate-three','reference':ref('a')},
                  {**base('c'),'depthGroup':'detail-prop-sheet','reference':ref('b')},
                  {**base('d'),'sceneReference':ref('a')}]
            entries={}
            for row in rows:
                dump(store,f'background-layers/{row["id"]}/source.json',row)
                entries[row['id']]={'sha256':sha(wire(row)),'revision':1,'officialRequestId':row['officialRequestId']}
            catalog={'schemaVersion':CATALOG_SCHEMA,'entries':entries,'itemIds':sorted(entries)}
            dump(store,CATALOG,catalog)
            expected={'revision':1,'officialRequestId':rid('a'),'family':[
                {'id':bid(k),'revision':1,'officialRequestId':rid(k)} for k in 'bc']}
            command={'operationId':'workflow.task.'+'a'*64,
                     'target':{'root':LAYER_DELETE_ROOT,'path':bid('a'),'kind':'directory'},'expected':expected}
            for family in [[],[expected['family'][0]],expected['family']+[{'id':bid('d'),'revision':1,'officialRequestId':rid('d')}],
                           [expected['family'][0],{**expected['family'][1],'revision':2}]]:
                with self.assertRaises(PinnedDeleteRejected):
                    remove_background_layer_folder(store,{**command,'expected':{**expected,'family':family}})
            with self.assertRaisesRegex(PinnedDeleteRejected,'requires a main background'):
                remove_background_layer_folder(store,{**command,'target':{**command['target'],'path':bid('b')},
                    'expected':{**expected,'officialRequestId':rid('b'),'family':expected['family'][1:]}})
            self.assertEqual(load(store,CATALOG),catalog)
            with patch.object(SingleTargetDelete,'remove_locked',side_effect=OSError('interrupted')):
                with self.assertRaisesRegex(OSError,'interrupted'):remove_background_layer_folder(store,command)
            self.assertEqual(load(store,CATALOG)['itemIds'],[bid('d')])
            result=remove_background_layer_folder(store,command)
            self.assertTrue(result['targetAbsent'])
            self.assertEqual(remove_background_layer_folder(store,command),result)
            self.assertFalse(any(store.layout_path(f'background-layers/{bid(k)}/source.json').exists() for k in 'abc'))
            self.assertEqual(load(store,f'background-layers/{bid("d")}/source.json'),rows[-1])

    def test_protects_whole_ground_baseline_with_or_without_props(self):
        from background_layer_store import protected_three_layer_baseline,WHOLE_SPLIT_SLOTS
        for count in (2,3):
            layers=[{'id':i,'role':r} for i,r in WHOLE_SPLIT_SLOTS[:count]]
            source={'layers':layers,'assets':[{'id':'original','role':'original'},*layers]}
            if count==2:source['skippedLayers']={'whole-props':'no_props'}
            self.assertTrue(protected_three_layer_baseline(source))
            self.assertFalse(protected_three_layer_baseline({**source,'depthGroup':'regenerate-three'}))

    def test_archiving_ordinary_set_retains_normal_comparison_in_vision_set(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/'cinematics').mkdir();store=CinematicProjectStore(Path(tmp)/'cinematics')
            source='background.layers.'+'a'*64
            vision='background.layers.'+'b'*64
            oid='request.official.'+'c'*64
            original=sha(b'original'); normal=b'ordinary-png'; normal_sha=sha(normal)
            source_row={'id':source,'revision':1,'officialRequestId':oid,
                        'assets':[{'sha256':original},{'sha256':normal_sha}]}
            vision_row={'id':vision,'revision':1,'officialRequestId':'request.official.'+'d'*64,
                        'depthGroup':'vision-six','sourceLayerSha256':{'far':normal_sha},
                        'reference':{'bundleId':source,'officialRequestId':oid,'sha256':original}}
            entries={}
            for row in [source_row,vision_row]:
                dump(store,f'background-layers/{row["id"]}/source.json',row)
                entries[row['id']]={'sha256':sha(wire(row)),'revision':1,'officialRequestId':row['officialRequestId']}
            dump(store,CATALOG,{'schemaVersion':CATALOG_SCHEMA,'itemIds':list(entries),'entries':entries})
            store.write(store.layout_path(f'background-layers/{source}/{normal_sha}.png'),normal)
            command={'operationId':'workflow.task.'+'e'*64,
                     'target':{'root':LAYER_DELETE_ROOT,'kind':'directory','path':source},
                     'expected':{'revision':1,'officialRequestId':oid}}
            self.assertTrue(remove_background_layer_folder(store,command)['targetAbsent'])
            self.assertEqual(store.layout_path(f'background-layers/{vision}/{normal_sha}.png').read_bytes(),normal)
            self.assertEqual(json.loads(store.layout_path(f'background-layers/{vision}/source.json').read_text()),vision_row)
