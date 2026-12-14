import hashlib
import json
import unittest
from project_data_service.flat_concept_references import CINEMATIC, NPC, reference_snapshot
from project_data_service.filex_read import TTS_GUIDE_ROOT, TTS_GUIDE_INDEX, MASTER_CONCEPT_COPY_IDS, reference_mapping

class ReferenceTest(unittest.TestCase):
    def test_coexisting_catalog_switches_exact_id_only_and_digest_mismatch_hard_fails(self):
        target='request.official.'+'f'*64
        text='# 시네마틱 영상 디자인\n'
        meta={'id':target,'title':'시네마틱 영상 디자인','updatedAt':123,'revision':2,
              'officialRequestId':'request.official.'+'e'*64,'intent':'modify',
              'markdownSha256':hashlib.sha256(text.encode()).hexdigest()}
        base=TTS_GUIDE_ROOT+target+'/'
        docs={TTS_GUIDE_INDEX:b'{}',base+'content.md':text.encode(),base+'metadata.json':json.dumps(meta).encode()}
        class Source:
            concept_targets={CINEMATIC:target}
            def __enter__(self):return self
            def __exit__(self,*exc):pass
            def get(self,key,limit):
                if key not in docs:raise FileNotFoundError(key)
                return docs[key]
        def legacy():self.fail('legacy reader consulted after explicit switch')
        v=reference_snapshot(legacy,(CINEMATIC,),Source)
        self.assertEqual(v['document']['sections'],[{'id':CINEMATIC,'title':meta['title'],'fields':[{'id':'content','value':text}]}])
        docs[base+'content.md']=b'invalid'
        with self.assertRaisesRegex(ValueError,'HASH_OR_BODY'):reference_snapshot(legacy,(CINEMATIC,),Source)
        del docs[base+'content.md']
        with self.assertRaises(FileNotFoundError):reference_snapshot(legacy,(CINEMATIC,),Source)
        Source.concept_targets={}
        self.assertEqual(reference_snapshot(lambda:'legacy',(NPC,),Source),'legacy')

    def test_mapping_requires_all_distinct_official_ids(self):
        roles=MASTER_CONCEPT_COPY_IDS
        values={role:'request.official.'+f'{i:064x}' for i,role in enumerate(roles)}
        encode=lambda m:{'NGS_CONCEPT_REFERENCE_TARGETS':json.dumps(m)}
        self.assertEqual(reference_mapping(encode(values)),values)
        with self.assertRaisesRegex(ValueError,'REFERENCE_MAP'):reference_mapping(encode({CINEMATIC:values[CINEMATIC]}))
        values[NPC]=values[CINEMATIC]
        with self.assertRaisesRegex(ValueError,'REFERENCE_MAP'):reference_mapping(encode(values))

    def test_broad_reader_keeps_only_semantic_ids_for_legacy_planning_wire(self):
        from project_data_service.flat_concept_references import projected_current
        from project_data_service.filex_read import STRUCTURED_CONCEPT_IDS
        mapping={role:'request.official.'+f'{i:064x}' for i,role in enumerate(MASTER_CONCEPT_COPY_IDS)}
        docs={}
        for role,target in mapping.items():
            if role in STRUCTURED_CONCEPT_IDS:
                fields={'expression':['visualStyle','visualProhibitions'],'world':['eraCulture','prohibitions']}.get(role,[])
                raw=('<!-- ngs/category:'+json.dumps({'id':role,'fieldIds':fields})+' -->\n'+
                     ''.join('<!-- ngs/field:'+json.dumps({'id':key})+' -->\n```text\nvalue\n```\n' for key in fields)).encode()
            else:
                raw=b'# Design guide\n'
            base=TTS_GUIDE_ROOT+target+'/'
            docs[base+'content.md']=raw
            docs[base+'metadata.json']=json.dumps({'id':target,'title':role,'updatedAt':42,'revision':1,
                    'officialRequestId':target,'intent':'copy','markdownSha256':hashlib.sha256(raw).hexdigest()}).encode()
        class Source:
            concept_targets=mapping
            def __enter__(self):return self
            def __exit__(self,*exc):pass
            def get(self,key,limit):
                assert key!=TTS_GUIDE_INDEX
                if key not in docs:raise FileNotFoundError(key)
                return docs[key]
        def legacy():self.fail('broad projection used legacy after switch')
        wire=projected_current(legacy,reader_factory=Source,targets=mapping)
        self.assertEqual(len(wire['document']['sections']),22)
        doc={row['id']:row for row in wire['document']['sections']}
        self.assertEqual([f['id'] for f in doc['expression']['fields']],['visualStyle','visualProhibitions'])
        self.assertEqual([f['id'] for f in doc['world']['fields']],['eraCulture','prohibitions'])
        public=projected_current(legacy,expose_new_ids=True,reader_factory=Source,targets=mapping)
        self.assertEqual({row['id'] for row in public['document']['sections']},set(mapping.values()))
