"""Use the existing authenticated Filex test service; no real model or database writes."""
import hashlib
import unittest

from native_pixel_direction import named_animation as canonical
from ownership_plan import plan
from npc_document import decode
import test_workflow_motion_regeneration as old
from test_workflow_native_media_http import image
from test_workflow_native_media_http import digest,encoded

def identity(name):return {'id':'animation.'+hashlib.sha256(name.lower().encode()).hexdigest(),'name':name}
def asset(b):return hashlib.sha256(b).hexdigest()+'.png'

class NamedItem(old.RegenerationTests):
    def prepare_source(self):
        owner=self.owner;p=owner+'/';s=self.writer
        with s.lock():
            docs=s.documents_unlocked();meta=docs[p+'metadata.json'];root=docs['metadata.json']
            center=s.safe(p+'assets/portraits/representative/portrait.png').read_bytes()
            center_aid=asset(center);stamp='request.official.'+'a'*64
            sid='standard-representative';pin={'sourceId':sid,'sourceSha256':center_aid[:-4],'officialRequestId':stamp}
            ref=image(36,24,10);quarter=image(36,24,11)
            data={asset(ref):ref,asset(quarter):quarter}
            groups={}
            for d in ('center','n','ne','e','se','s','sw','w','nw'):
                stages={};prev=center_aid
                for k in (('quarter','pixel-source','pixel') if d=='center' else ('original','quarter','pixel-source','pixel')):
                    ref_aid=asset(quarter if k=='quarter' else ref)
                    stages[k]={'assetId':ref_aid,'sourceSha256':prev[:-4],'officialRequestId':stamp,'width':36,'height':24}
                    prev=ref_aid
                groups[d]=stages
            meta={**meta,'portraitExpansions':{sid:{'sourceSha256':pin['sourceSha256'],'officialRequestId':stamp,
                                                       'registeredAt':1,'directions':groups}}}
            docs[p+'metadata.json']=meta
            manifest=plan(owner,{k.removeprefix(p):v for k,v in docs.items() if k.startswith(p)})
            for path,row in manifest['slots'].items():
                if path.startswith('assets/portraits/expansions/'):s.write(s.safe(p+path),data[row['assetId']])
            s.write(s.safe(p+'metadata.json'),encoded(meta))
            doc=decode(docs);doc.pop('_pdsCurrent',None)
            s.write(s.safe('metadata.json'),encoded({**root,'_pdsCurrent':{**root['_pdsCurrent'],'documentHash':digest(doc)}}))
            s.write(s.safe(p+'.owned-assets.json'),encoded(manifest))
        return pin

    def packet_named(self,label,source,salt='1',direction='e'):
        a=self.bind('animation',salt,animation=label,portraitExpansion=source,direction=direction)
        if 'sourcePresentation' in label:
            variant=hashlib.sha256((label['sourcePresentation']+':'+a['motion']).encode()).hexdigest()[:16]
            a['taskId']='workflow.task.'+digest([a['officialRequestId'],'animation_motion_'+variant+'_'+direction])
        ref=self.writer_call(old.ANIMATION+'/read',a)
        packet,buffers=self.raw(a,count=2,width=64,height=40)
        raw={**packet['artifact'],'source':{k:ref[k] for k in ('generationId','portraitAssetId','resultBasisSha256')}}
        return a,raw,buffers

    def test_new_named_group_is_independent_atomic_and_collision_safe(self):
        self.seed_original()
        p=self.owner+'/';pin=self.prepare_source();one=identity('Wind 다정');two=identity('Wind 다른 동작')
        before=self.canonical()
        packets={d:self.packet_named(one,pin,'1',d) for d in ('n','ne','e','se','s','sw','w','nw')}
        self.assertEqual(self.canonical(),before)
        first,original,buffers=packets['e']
        wrong={**original,'source':{**original['source'],'resultBasisSha256':'6'*64}}
        with self.assertRaisesRegex(ValueError,'HTTP_400'):self.writer_call(old.ANIMATION,first,wrong)
        for a,raw,_ in packets.values():
            self.assertEqual(self.writer_call(old.ANIMATION,a,raw),{'ok':True})
        self.assertEqual(self.writer_call(old.ANIMATION,first,original),{'ok':True})
        with self.assertRaisesRegex(ValueError,'HTTP_400'):
            self.writer_call(old.FRAMES+'/read',self.bind('frames','1',animation=one,portraitExpansion=pin))
        a,raw,_=self.packet_named(two,pin,'2')
        self.assertEqual(self.writer_call(old.ANIMATION,a,raw),{'ok':True})
        full=self.canonical()
        meta=full[0]['documents'][p+'metadata.json']
        self.assertEqual(set(meta['animationItems']),{one['id'],two['id']})
        for item,dirs in ((one,set(packets)),(two,{'e'})):
            group=meta['animationItems'][item['id']]
            self.assertEqual(group,full[0]['documents'][p+canonical.root(item)+'metadata.json'])
            self.assertEqual(set(group['directions']),dirs)
            for d in dirs:
                self.assertEqual(group['directions'][d],canonical.proofs(*(full[0]['documents'][p+x] for x in canonical.manifests(item,d))))
            named_files=[k for k in full[1] if k.startswith(p+canonical.root(item))]
            self.assertEqual(len(named_files),1+3*len(dirs))
            self.assertTrue(all('/alpha/' not in k and '/pixel/' not in k and '/reduced/' not in k for k in named_files))
        self.assertEqual(full[1][p+canonical.asset_root(one,'raw','e')+'raw-0.png'],buffers[0])
        untouched={k:val for k,val in before[1].items() if k not in (p+'metadata.json',p+'.owned-assets.json')}
        self.assertEqual({k:full[1][k] for k in untouched},untouched)
        self.assertEqual(full[2],before[2])
        for label in (identity('WIND 다정'),{'id':one['id'],'name':'Spoof'}):
            with self.assertRaisesRegex(ValueError,'HTTP_400'):
                self.writer_call(old.ANIMATION+'/read',self.bind('animation','4',animation=label,portraitExpansion=pin))
        self.assertEqual(self.canonical(),full)
        slot=self.writer.safe(p+canonical.asset_root(one,'raw','e')+'raw-0.png')
        slot.write_bytes(b'damaged')
        with self.assertRaisesRegex(ValueError,'HTTP_400'):self.writer_call(old.ANIMATION,first,original)

    def test_dual_named_originals_read_their_own_exact_portrait_bytes(self):
        self.seed_original()
        pin=self.prepare_source()
        handles={}
        for source,label in [('quarter','축소'),('pixel','픽셀')]:
            item={**identity('걷기 · '+label),'sourcePresentation':source}
            a,raw,_=self.packet_named(item,pin,'1')
            handles[source]=raw['source']['portraitAssetId']
            self.assertEqual(handles[source],asset(image(36,24,11 if source=='quarter' else 10)))
            self.assertEqual(self.writer_call(old.ANIMATION,a,raw),{'ok':True})
        self.assertNotEqual(*handles.values())

    def test_partial_named_item_moves_as_one_folder_and_cannot_be_republished(self):
        from workflow_native_media import ANIMATION_DELETE_ROOT
        self.seed_original();pin=self.prepare_source()
        first=identity('영안 발동');second=identity('걷기')
        a,raw,buffers=self.packet_named(first,pin,'1')
        b,other,_=self.packet_named(second,pin,'2')
        self.assertEqual(self.writer_call(old.ANIMATION,a,raw),{'ok':True})
        self.assertEqual(self.writer_call(old.ANIMATION,b,other),{'ok':True})
        store=self.writer;owner=self.owner
        prefix=owner+'/'+canonical.root(first)
        group=store.snapshot()['documents'][prefix+'metadata.json']
        self.assertEqual(set(group['directions']),{'e'})
        command={'operationId':'workflow.task.'+'f'*64,
            'target':{'root':ANIMATION_DELETE_ROOT,'path':owner+'/'+first['id'],'kind':'directory'},
            'expected':{'officialRequestId':a['officialRequestId'],'sha256':digest(group)}}
        factory=self.pds.workflow_native_media.source.store.factory
        with factory() as conn:
            self.assertIs(conn.capabilities()['workflowPinnedNpcAnimationItemDeleteV1'],True)
            with self.assertRaises(Exception):
                conn.call('POST','/v1/storage/delete-target',{**command,'expected':{**command['expected'],'sha256':'a'*64}})
            result=conn.call('POST','/v1/storage/delete-target',command)
            self.assertTrue(result['targetAbsent'])
            self.assertEqual(conn.call('POST','/v1/storage/delete-target',command),result)
        self.assertFalse(store.safe(prefix.rstrip('/')).exists())
        current=store.snapshot()['documents']
        self.assertEqual(set(current[owner+'/metadata.json']['animationItems']),{second['id']})
        record=__import__('json').loads(store.receipt_path(command['operationId']).read_bytes())
        archived=store.archive_version_dir(record['npcAnimationArchiveVersion'])/'target'
        self.assertEqual((archived/'assets/raw/e/raw-0.png').read_bytes(),buffers[0])
        self.assertEqual((archived/'metadata.json').read_bytes(),encoded(group))
        with self.assertRaisesRegex(ValueError,'HTTP_400'):
            self.writer_call(old.ANIMATION+'/read',self.bind('animation','1',animation=first,portraitExpansion=pin,direction='n'))
        c,raw,_=self.packet_named(first,pin,'3','n')
        self.assertEqual(self.writer_call(old.ANIMATION,c,raw),{'ok':True})

if __name__=='__main__':unittest.main()
