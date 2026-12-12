import tempfile,unittest
from pathlib import Path
from concept_store import ConceptStore,CONCEPT_PREFIX,digest
from server import Conflict
class Test(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.s=ConceptStore(self.tmp.name)
 def tearDown(self):self.tmp.cleanup()
 def test_namespace(self):
  for key in ['canonical-files/binari/npcs/metadata.json',CONCEPT_PREFIX+'../x',CONCEPT_PREFIX+'characters/x.json']:
   with self.assertRaises(ValueError):self.s.path(key)
 def test_batch_full_fields_replay_and_conflict(self):
  key=CONCEPT_PREFIX+'sections/art/fields/rules.json';files=[{'path':key,'body':{'id':'rules','value':'old'},'expectedHash':None}]
  a=self.s.batch('initial','a',files,{key:None});self.assertEqual(a['status'],'committed');self.assertEqual(self.s.batch('initial','a',files,{key:None}),a)
  s=self.s.snapshot();self.assertEqual(s['documents']['sections/art/fields/rules.json']['value'],'old')
  with self.assertRaises(Conflict):self.s.batch('other','b',[{**files[0],'body':{'value':'new'}}],{key:None})
if __name__=='__main__':unittest.main()


class ScopedConcurrency(unittest.TestCase):
 def test_pinned_reader_does_not_block_distinct_item_updates(self):
  from concurrent.futures import ThreadPoolExecutor
  from contextlib import ExitStack
  from concept_markdown import encoded,sha
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory).resolve()
   store=ConceptStore(root)
   texts={'character':'old character','expression':'old expression'}
   catalog={'revision':1,'sectionIds':list(texts),'document':{},'_markdownSections':{}}
   for i,(cid,body) in enumerate(texts.items(),1):
    store.write(store.md_path(cid),body.encode())
    catalog['_markdownSections'][cid]=dict(title=cid,priority=i,sha256=sha(body.encode()),mode='authored')
   store.write(root/'meta'/'content.json',encoded(catalog))
   def commit(arg):
    i,cid=arg
    return store.markdown_commit(dict(requestId='workflow.task.'+str(i)*64,inputHash='a'*64,
     operation='update',categoryId=cid,sourceVersion='same snapshot',
     metadata={'savedAt':'fixture'},content='new '+cid,backup=None,
     expectedSourceSha256=sha(texts[cid].encode())))
   with ExitStack() as stack:
    with store.lock():inputs=store.snapshot_inputs(stack)
    with ThreadPoolExecutor(2) as pool:
     self.assertTrue(all(r['status']=='committed' for r in pool.map(commit,enumerate(texts,1))))
    before=store.finish_snapshot(*inputs)
    self.assertEqual(before['documents']['metadata.json']['revision'],1)
    for cid in texts:
     self.assertEqual(before['documents']['sections/'+cid+'/fields/content.json']['value'],texts[cid])
     self.assertEqual(store.markdown_current(cid)['source'],'new '+cid)
   self.assertEqual(store.snapshot()['documents']['metadata.json']['revision'],3)
   self.assertEqual({p.name for p in (root/'.locks').iterdir()},{'character.lock','expression.lock','meta.lock'})
   self.assertFalse((root/'.versions').exists())

class ConceptItemSidecars(unittest.TestCase):
 def test_split_migration_preserves_snapshot_bytes_and_independent_revisions(self):
  from unittest.mock import patch
  import sys
  import json
  from concept_markdown import encoded,sha
  with patch.object(sys,'path',[str(Path(__file__).resolve().parents[1]/'tools'),*sys.path]):
   from migrate_concept_item_metadata import convert
  with tempfile.TemporaryDirectory() as directory:
   base=Path(directory).resolve();root=base/'concept';root.mkdir(mode=0o700)
   store=ConceptStore(root)
   docs={'story':'# 줄거리\n\n공백 유지.\n','expression':'# 미술\n\n시각 규칙.\n'}
   rows={}
   for i,(cid,body) in enumerate(docs.items(),1):
    store.write(store.md_path(cid),body.encode())
    rows[cid]={'title':cid,'mode':'authored','sha256':sha(body.encode()),'priority':i}
   catalog={'revision':123,'savedAt':'then','sectionIds':list(docs),'document':{},'_markdownSections':rows}
   index=root/'meta'/'content.json';store.write(index,encoded(catalog))
   store.write(root/'.versions'/'fixture'/'record.json',b'{}')
   old=store.snapshot()
   self.assertFalse(convert(root,base/'backup')['applied'])
   self.assertFalse((root/'story'/'metadata.json').exists())
   self.assertTrue(convert(root,base/'backup',True)['applied'])
   new=store.snapshot()
   self.assertEqual(new,old)
   self.assertEqual(convert(root,base/'backup'),{'alreadyApplied':True,'items':2})
   physical=json.loads(index.read_bytes())
   self.assertNotIn('_markdownSections',physical)
   self.assertEqual(physical['revision'],123)
   before=index.read_bytes()
   body=docs['story']
   for cid in docs:
    self.assertEqual(store.md_path(cid).read_bytes(),docs[cid].encode())
    self.assertEqual(store.read_item_metadata(cid)['revision'],123)
   self.assertEqual((root/'.versions'/'fixture'/'record.json').read_bytes(),b'{}')
   req='workflow.task.'+'a'*64
   p=dict(requestId=req,inputHash='b'*64,operation='update',categoryId='story',
    sourceVersion=new['sourceVersion'],metadata={'savedAt':'now'},content=body+'추가\n',backup=None,
    expectedSourceSha256=sha(body.encode()))
   first=store.markdown_commit(p)
   self.assertEqual(store.markdown_commit(p),first)
   self.assertEqual(index.read_bytes(),before)
   self.assertEqual(store.read_item_metadata('expression')['revision'],123)
   self.assertEqual(store.read_item_metadata('story')['revision'],124)
   self.assertEqual(store.read_item_metadata('story')['lastRequestId'],req)
   self.assertEqual(store.markdown_current('story')['source'],p['content'])
   self.assertEqual(store.get(CONCEPT_PREFIX+'story/metadata.json'),encoded(store.read_item_metadata('story')))
   with self.assertRaises(Conflict):store.markdown_commit({**p,'requestId':'workflow.task.'+'c'*64})
   store.item_metadata_path('story').unlink()
   with self.assertRaises(FileNotFoundError):store.snapshot()
