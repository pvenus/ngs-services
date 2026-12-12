"""Classic map optionally inspects the exact prop pin, without requiring old maps to change."""
from unittest import TestCase
from map_store import validate_decorations
from project_data_service.workflow_map import validate_decorations as validate_pds

class MapPropPortraitContract(TestCase):
    def test_portrait_inspection_is_canonical_opt_in(self):
        base={'id':'jar','regionId':'yard','prop':{'propId':'broken-jar','revision':2,'sha256':'e'*64},
              'anchor':{'x':430,'y':750},'scale':100,'visibility':'both','imageScalePercent':20}
        regions=[{'id':'yard'}]
        for placement in (base,{**base,'inspectPortrait':True}):
            self.assertEqual(validate_pds([placement],{'yard'}),[placement])
            validate_decorations({'regions':regions,'decorations':[placement]})
        for value in (False,None,'true',1,{}):
            placement={**base,'inspectPortrait':value}
            with self.assertRaises(ValueError):validate_pds([placement],{'yard'})
            with self.assertRaises(ValueError):validate_decorations({'regions':regions,'decorations':[placement]})
