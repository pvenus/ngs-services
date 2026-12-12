"""Scoped full-art verification does not alter old Assembly Play lane requirements."""
from contextlib import nullcontext
from unittest import TestCase
from unittest.mock import Mock
from prop_package_store import PropPackageStore
from background_layer_store import valid_spatial_puzzles as filex_validate
from project_data_service.workflow_file_update import valid_spatial_puzzles as pds_validate

class SpatialPropPortrait(TestCase):
    def test_spatial_placement_opt_in_requires_explicit_scale(self):
        target='spatial-puzzles.'+'a'*64
        piece={'id':'piece-one','bundleId':'background.layers.'+'b'*64,'position':{'x':.5,'y':0,'z':3},
             'recipeId':'jar-recipe','design':{'id':'binari.resonance-candle','revision':1},
             'resources':{'on':{'propId':'jar-broken','revision':2,'sha256':'c'*64},'off':None}}
        content=lambda row:{'mapId':'request.official.'+'a'*64,'pieces':[row]}
        for validate in (filex_validate,pds_validate):
            self.assertTrue(validate(content(piece),target))
            self.assertTrue(validate(content({**piece,'inspectPortrait':True,'imageScalePercent':20}),target))
            self.assertFalse(validate(content({**piece,'inspectPortrait':True}),target))
            self.assertFalse(validate(content({**piece,'inspectPortrait':False,'imageScalePercent':20}),target))
            self.assertFalse(validate(content({**piece,'inspectPortrait':True,'imageScalePercent':21}),target))

    def test_art_only_pin_and_selected_variant_with_no_legacy_pixel_lane(self):
        from pathlib import Path
        store=Mock()
        store._legacy_gate.return_value=nullcontext(True)
        store._meta_lock.return_value=nullcontext()
        store._item_lock.return_value=nullcontext()
        store._catalog.return_value={'itemIds':['jar-broken']}
        store.beneath.return_value=Path('/fixture/props/jar-broken')
        store.release_locked.return_value={'media':{'detail':{'assetId':'original.png'}},
             'scaleVariants':[{'scalePercent':20,'spirit':{'assetId':'small.png'}}]}
        pin={'propId':'jar-broken','revision':2,'sha256':'c'*64}
        verify=lambda query:PropPackageStore.assembly_bindings(store,query)
        self.assertEqual(verify({'artPins':[{'prop':pin,'imageScalePercent':20}]}),{'ok':True})
        self.assertEqual([q.args[-1] for q in store.asset_locked.call_args_list],['original.png','small.png'])
        self.assertEqual(verify({'artPins':[{'prop':pin}]}),{'ok':True})
        with self.assertRaises(FileNotFoundError):verify({'artPins':[{'prop':pin,'imageScalePercent':30}]})
        with self.assertRaises(FileNotFoundError):verify({'pins':[pin]})
