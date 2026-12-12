"""Concept-only multi-file commit. Cooperating readers are isolated by the same lock.
No claim of multi-file atomicity for direct filesystem/Filex readers.
"""
import base64
import hashlib
import json
import os
import re
import shutil
from contextlib import ExitStack, contextmanager
from pathlib import Path
from server import Store, Conflict
from concept_lifecycle import ConceptLifecycle
from concept_markdown import ConceptMarkdown, ITEM_STORAGE

CONCEPT_PREFIX='canonical-files/binari/concept/'
CATALOG='meta/content.json'
def encoded(obj): return json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def digest(obj): return hashlib.sha256(encoded(obj)).hexdigest()


class ConceptStore(ConceptMarkdown, ConceptLifecycle, Store):
    namespace=CONCEPT_PREFIX
    def path(self,key):
        if not isinstance(key,str) or not key.startswith(self.namespace): raise ValueError('namespace')
        relative=key[len(self.namespace):]
        if relative!='metadata.json' and not re.fullmatch(r'sections/[A-Za-z0-9][A-Za-z0-9._-]{0,127}/(?:metadata\.json|fields/[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.json)',relative): raise ValueError('path')
        if relative=='metadata.json':relative=CATALOG
        else:
            relative=relative.removeprefix('sections/')
            self.category_id(relative.split('/')[0])
        path=self.root
        for part in relative.split('/'):
            path=path/part
            if path.is_symlink(): raise ValueError('symlink')
        return path
    def internal(self,name):
        path=self.root/name
        if path.is_symlink(): raise ValueError('symlink')
        return path
    def category_id(self,cid):
        if type(cid) is not str or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',cid) or cid.lower() in ('meta','sections'):
            raise ValueError('concept category id')
        return cid

    def lockfile(self,name):
        folder=self.internal('.locks')
        folder.mkdir(mode=0o700,exist_ok=True)
        return self.lifecycle_internal('.locks/'+name+'.lock')

    def category_lock(self,cid):
        return self.lock_at(self.lockfile(self.category_id(cid).lower()))

    @contextmanager
    def lock(self):
        with self.lock_at(self.lockfile('meta')):
            self.recover_batch()
            self.recover_lifecycle()
            self.recover_markdown()
            yield
    def recover_batch(self):
        journal=self.internal('.batch.json')
        if not journal.exists(): return
        record=json.loads(journal.read_bytes())
        stage=self.internal('.stage')
        for index,item in enumerate(record['files']):
            path=self.path(item['key'])
            actual=digest(json.loads(path.read_bytes())) if path.exists() else None
            if actual==item['afterHash']: continue
            if actual!=item['expectedHash']: raise Conflict('external change during recovery')
            content=(stage/str(index)).read_bytes()
            if digest(json.loads(content))!=item['afterHash']: raise Conflict('staged data changed')
            self.write(path,content)
        receipt={k:v for k,v in record.items() if k!='files'}
        receipt.update(status='committed',hashes={x['key']:x['afterHash'] for x in record['files']})
        self.write(self.receipt_path(record['requestId']),encoded(receipt))
        journal.unlink()
        fd=os.open(self.root,os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)
        shutil.rmtree(stage)
    def batch(self,request_id,input_hash,files,read_set):
        if not request_id or not input_hash or not isinstance(files,list) or not files or not isinstance(read_set,dict): raise ValueError('batch contract')
        plan=[]
        for item in files:
            key=item['path']; self.path(key)
            if key not in read_set or item['expectedHash']!=read_set[key] or not isinstance(item['body'],dict): raise ValueError('write basis')
            plan.append({'key':key,'expectedHash':item['expectedHash'],'afterHash':digest(item['body'])})
        if len({p['key'] for p in plan})!=len(plan): raise ValueError('duplicate path')
        payload_hash=digest({'files':files,'readSet':read_set})
        with self.lock():
            if self.modern_concept_authority():raise Conflict("concept markdown workflow required")
            receipt_path=self.receipt_path(request_id)
            if receipt_path.exists():
                record=json.loads(receipt_path.read_bytes())
                if record['inputHash']!=input_hash or record['payloadHash']!=payload_hash: raise Conflict('request reused')
                return record
            for key,expected in read_set.items():
                path=self.path(key)
                actual=digest(json.loads(path.read_bytes())) if path.exists() else None
                if actual!=expected: raise Conflict('read set changed')
            stage=self.internal('.stage')
            if stage.exists(): shutil.rmtree(stage) # abandoned pre-journal new bytes only
            stage.mkdir()
            for index,item in enumerate(files): self.write(stage/str(index),encoded(item['body']))
            record={'requestId':request_id,'inputHash':input_hash,'payloadHash':payload_hash,'status':'prepared','files':plan,'resultMetadata':next((x['body'].get('_pdsCurrent') for x in files if x['path']==self.namespace+'metadata.json'),None)}
            self.write(self.internal('.batch.json'),encoded(record))
            self.recover_batch()
            return json.loads(receipt_path.read_bytes())
    def snapshot_inputs(self,stack):
        catalog=self.path(self.namespace+'metadata.json')
        root=json.loads(catalog.read_bytes()) if catalog.exists() else {}
        documents={'metadata.json':root} if catalog.exists() else {}
        bodies={}
        items=set(root.get('sectionIds',[]))
        if not root:
            items.update(x.name for x in self.root.iterdir() if x.is_dir() and not x.name.startswith('.') and x.name not in ('meta','sections'))
        item_index=self.md_index(root) if ITEM_STORAGE in root else None
        for cid in sorted(items):
            self.category_id(cid)
            if cid in (item_index if item_index is not None else root.get('_markdownSections',{})):
                fd=os.open(self.md_path(cid),os.O_RDONLY|os.O_NOFOLLOW)
                stack.callback(os.close,fd)
                bodies[cid]=fd
                continue
            # Structured JSON is an internal document projection/input contract;
            # no old physical locations are read.
            folder=self.lifecycle_internal(cid)
            for path in sorted(folder.rglob('*.json')):
                key='sections/'+path.relative_to(self.root).as_posix()
                if any(k.startswith('.') for k in path.relative_to(self.root).parts):continue
                documents[key]=json.loads(self.path(self.namespace+key).read_bytes())
        return documents,bodies,item_index

    def finish_snapshot(self,documents,bodies,item_index=None):
        def read(cid):
            with os.fdopen(os.dup(bodies[cid]),'rb') as source:
                return source.read()
        md=self.md_snapshot_projection(documents,read,item_index=item_index)
        hashes={p:digest(v) for p,v in documents.items()}
        return {'sourceVersion':digest(hashes),'manifestHash':digest(hashes),'documents':documents,'hashes':hashes,'hashMode':'canonical-json','markdownSections':md}

    def snapshot_unlocked(self):
        with ExitStack() as stack:
            return self.finish_snapshot(*self.snapshot_inputs(stack))

    def snapshot(self):
        with ExitStack() as stack:
            with self.lock():
                inputs=self.snapshot_inputs(stack)
            return self.finish_snapshot(*inputs)

    def get(self,key):
        if isinstance(key,str) and key.startswith(self.namespace):
            relative=key.removeprefix(self.namespace)
            match=re.fullmatch(r'([A-Za-z0-9][A-Za-z0-9._-]{0,127})/content\.md',relative)
            if match:return self.markdown_current(match[1])['source'].encode()
            item_meta=re.fullmatch(r'([A-Za-z0-9][A-Za-z0-9._-]{0,127})/metadata[.]json',relative)
            if item_meta:
                with self.lock():
                    root=self._physical_root_metadata()
                    cid=item_meta[1]
                    if ITEM_STORAGE not in root or cid not in root['sectionIds']:raise FileNotFoundError(key)
                    return encoded(self.read_item_metadata(cid))
            if relative==CATALOG:
                with self.lock():
                    return self.lifecycle_internal(CATALOG).read_bytes()
        self.path(key)
        v=self.snapshot()['documents'].get(key.removeprefix(self.namespace))
        if v is None:raise FileNotFoundError(key)
        return encoded(v)
    def cas(self,*args,**kwargs): raise ValueError('concept requires batch/readSet')
