"""A claim-bound prop read can use only the live Filex background-set original."""
import base64
import json
from unittest.mock import patch

import background_layer_store as layers
from media_store import CinematicProjectStore
from project_data_service.filex_cas_transport import FilexCASTransport
from project_data_service.workflow_framework import PROP_BACKGROUND_REFERENCE_READ
from project_data_service.workflow_prop_stage import RealPropAuthority,ReferenceChanged
from test_background_layer_workflow_http import png
from test_scope_registry import UnifiedFixture


class PropLayerReference(UnifiedFixture):
    def test_prop_pds_reads_exact_published_original_via_scoped_filex(self):
        store=CinematicProjectStore(self.data/'cinematics')
        bundle='background.layers.'+'c'*64
        official='request.official.'+'a'*64
        master='# '+layers.MASTER_TITLES[layers.MASTER]+'\nGround'
        master_pin=layers.sha(master.encode())
        layers.call(store,'pin',{'officialRequestId':official,'design':
                    {'categoryId':layers.MASTER,'sha256':master_pin,'markdown':master}})
        for i,(kind,role) in enumerate([('original','original'),*layers.WHOLE_SPLIT_SLOTS]):
            raw=png(i,role in ('middle','near'))
            if i==0: original=raw; digest=layers.sha(raw)
            layers.call(store,'publish',{'slot':{'parentId':official,'bundleId':bundle,'index':i,'id':kind,'role':role,
                'originalSha256':digest if i else None,'masterSha256':master_pin},'base64':base64.b64encode(raw).decode()})
        layers.call(store,'set',{'parentId':official,'bundleId':bundle,'expectedRevision':0,'title':'scene','scene':'fixture',
             'layers':[{'id':kind,'role':role,'direction':kind} for kind,role in layers.WHOLE_SPLIT_SLOTS],'publishedAt':1})
        pin={'bundleId':bundle,'revision':1,'officialRequestId':official,'sha256':digest}
        def bind(scope):
            self.assertEqual(scope,'cinematics')
            return FilexCASTransport({'schemaVersion':'pds-filex-cas.v1','projectId':'binari','enabled':True,
                'endpoint':self.origin,'tokenFile':str(self.secret/'media'/'writer_token'),'writerScope':scope})
        with bind('cinematics') as tx:
            with self.assertRaisesRegex(ValueError,'WORKFLOW_FRAMEWORK_PUBLICATION_REQUIRED'):
                tx.call('POST',PROP_BACKGROUND_REFERENCE_READ,pin)
        self.call('/v1/scopes/cinematics'+PROP_BACKGROUND_REFERENCE_READ[3:],'concept',pin,status=401)
        authority=object.__new__(RealPropAuthority)
        with patch('project_data_service.filex_writer_binding.writer',bind):
            result=authority.reference_artifact({'backgroundLayer':pin})
            self.assertEqual(base64.b64decode(result['base64']),original)
            with self.assertRaises(ReferenceChanged):
                authority.reference_artifact({'backgroundLayer':{**pin,'revision':2}})
