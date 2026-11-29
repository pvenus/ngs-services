"""Named portrait cleanup only owns the exact unchanged legacy planning receipt."""
import json
from hashlib import sha256

from npc_store import digest,encoded
from npc_planning_markdown import planning_write_bytes,markdown_path
from ownership_plan import plan
from test_npc_portrait_group_delete import PortraitDelete,aid,oid
from test_scope_registry import UnifiedFixture

class PairedDelete(UnifiedFixture):
    def perform(self,variant):
        s,owner,raw=PortraitDelete.setup_npc(self);prefix=owner+'/'
        meta=s.documents_unlocked()[prefix+'metadata.json'];request=oid('a')
        cid='category.add.'+digest([request,'named-portrait-plan'])[:32]
        other='category.art';shared='category.idle'
        root={'id':other,'uuid':'art','name':'아트','planningRole':'portrait.art','content':'기존 공용 아트'}
        idle={'id':shared,'uuid':'idle','name':'아이들','planningRole':'portrait.idle','content':'기존 아이들 연출'}
        paired={'id':cid,'uuid':cid.removeprefix('category.'),'name':'Happy 포트레이트 기획','planningRole':'custom','content':'원래 추가 외형 기획'}
        if variant=='title-edit':paired['name']='직접 이름 변경'
        original_hash=sha256(paired['content'].encode()).hexdigest()
        if variant=='body-edit':paired['content']='직접 본문 변경'
        if variant=='referenced':idle['privatePlanRef']=cid
        if variant=='not-custom':paired['planningRole']='portrait.idle'
        rows=[root,idle]+([] if variant=='no-plan' else [paired])
        meta['planningCategoryOrder']=[r['id'] for r in rows]
        meta['planningPreset']={'id':'npc.standard','visibleCategoryIds':[r['id'] for r in rows]}
        path='planning/'+cid+'.json';md=markdown_path(path)
        for doc in rows:
            key='planning/'+doc['id']+'.json'
            writes={key:encoded(doc)} if key==path and variant=='inline' else planning_write_bytes(key,doc)
            for filename,body in writes.items():s.write(s.safe(prefix+filename),body)
        s.write(s.safe(prefix+'metadata.json'),encoded(meta))
        owner_docs={k.removeprefix(prefix):v for k,v in s.documents_unlocked(owner).items() if k.startswith(prefix)}
        s.write(s.safe(prefix+'.owned-assets.json'),encoded(plan(owner,owner_docs)))
        tid='workflow.task.'+digest([request,'planning_add'])
        if variant!='no-receipt':
            receipt={'requestId':tid,'status':'committed','categoryId':cid,'sha256':original_hash,
                     'generationId':'other-generation' if variant=='wrong-receipt' else 'generation-fixture'}
            s.write(s.receipt_path(tid),encoded(receipt))
        expected_old={file:s.safe(prefix+file).read_bytes() for file in (path,md) if s.safe(prefix+file).is_file()}
        command={'operationId':'workflow.task.'+'f'*64,'target':{'root':'canonical-files/binari/npcs/portrait-groups',
            'path':owner+'/named-happy','kind':'directory'},'expected':{'sourceSha256':aid(raw['named'])[:-4]}}
        route='/v1/scopes/npc/storage/delete-target'
        result=json.loads(self.call(route,'npc',command))
        self.assertEqual(json.loads(self.call(route,'npc',command)),result)
        archive='.versions/portrait-group-'+result['recoveryId']+'/'
        latest=s.documents_unlocked()[prefix+'metadata.json']
        self.assertNotIn('happy',latest['namedPortraits'])
        self.assertEqual(s.safe(prefix+raw['clip_path']).read_bytes(),raw['clip'])
        for retained in (other,shared):
            self.assertIn(retained,latest['planningCategoryOrder'])
            self.assertIn(retained,latest['planningPreset']['visibleCategoryIds'])
            self.assertTrue(s.safe(prefix+'planning/'+retained+'.json').is_file())
        deleted=variant in ('paired','inline','body-edit')
        if variant!='no-plan':
            self.assertEqual(cid not in latest['planningCategoryOrder'],deleted)
            self.assertEqual(cid not in latest['planningPreset']['visibleCategoryIds'],deleted)
        for f,b in expected_old.items():
            self.assertEqual(s.safe(prefix+f).exists(),not deleted)
            self.assertEqual(s.safe(archive+f).exists(),deleted)
            self.assertEqual(s.safe((archive if deleted else prefix)+f).read_bytes(),b)
        self.assertEqual(s.safe(archive+'assets/portraits/happy/image.png').read_bytes(),raw['named'])

    def test_bound_markdown_and_indexes(self): self.perform('paired')
    def test_bound_legacy_inline_json(self): self.perform('inline')
    def test_no_plan_direct_v3(self): self.perform('no-plan')
    def test_unrelated_without_receipt(self): self.perform('no-receipt')
    def test_other_generation_receipt(self): self.perform('wrong-receipt')
    def test_preserve_renamed_plan(self): self.perform('title-edit')
    def test_archive_current_edited_private_plan(self): self.perform('body-edit')
    def test_preserve_shared_plan(self): self.perform('referenced')
    def test_preserve_roles(self): self.perform('not-custom')
