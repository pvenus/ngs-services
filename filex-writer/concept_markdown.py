"""Scoped Markdown authority, with crash-recoverable switching and legacy read projection."""
import ctypes
import errno
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from server import Conflict
from single_target_delete import SingleTargetDelete, STAMP, identity

def encoded(v):
    return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()

def digest(v):return hashlib.sha256(encoded(v)).hexdigest()
def sha(b):return hashlib.sha256(b).hexdigest()
INDEX='_markdownSections'
ITEM_STORAGE='_sectionStorage'
ITEM_METADATA='item-metadata'
RANKS='_sectionOrderAuthoritative'
LIMIT=1024*1024
CID=re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}')

def publish_new_directory(stage,target,*,exchange=False):
    """Atomically publish an unused directory or exchange both files for an existing item."""
    libc=ctypes.CDLL(None,use_errno=True)
    a,b=os.fsencode(stage),os.fsencode(target)
    if sys.platform=='darwin' and hasattr(libc,'renamex_np'):
        rename=libc.renamex_np
        rename.argtypes=(ctypes.c_char_p,ctypes.c_char_p,ctypes.c_uint)
        rc=rename(a,b,2 if exchange else 4) # RENAME_SWAP / RENAME_EXCL
    elif sys.platform=='linux' and hasattr(libc,'renameat2'):
        rename=libc.renameat2
        rename.argtypes=(ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint)
        rc=rename(-100,a,-100,b,2 if exchange else 1) # AT_FDCWD, RENAME_EXCHANGE / RENAME_NOREPLACE
    else:raise OSError(errno.ENOTSUP,'atomic no-replace directory publication unavailable')
    if rc!=0:
        code=ctypes.get_errno()
        if code in (errno.EEXIST,errno.ENOTEMPTY):raise Conflict('concept copy destination already exists')
        raise OSError(code,os.strerror(code))

def parse(text):
    """A structured migration file has readable values, never a duplicate JSON body."""
    m=re.match(r'^<!-- ngs/category:({[^\n]*}) -->\n',text)
    if not m:return None
    meta=json.loads(m[1]);lines=text[m.end():]
    fields=[]
    for item in re.finditer(r'^<!-- ngs/field:({[^\n]*}) -->\n(#+ [^\n]*\n)?(`{3,})text\n([\s\S]*?)\n\3\n',lines,re.M):
        f=json.loads(item[1])
        f['value']=item[4]
        fields.append(f)
    if [f['id'] for f in fields]!=meta.pop('fieldIds'):raise ValueError('concept structured markdown fields')
    return meta,fields

class ConceptMarkdown:
    def md_path(self,cid):
        if type(cid)is not str or not CID.fullmatch(cid):raise ValueError('concept markdown category')
        return self.lifecycle_internal(self.category_id(cid)+'/content.md')

    def _physical_root_metadata(self):
        p=self.path(self.namespace+'metadata.json')
        return json.loads(p.read_bytes()) if p.exists() else {}

    def item_metadata_path(self,cid):
        self.md_path(cid)
        return self.lifecycle_internal(cid+'/metadata.json')

    def read_item_metadata(self,cid):
        raw=self.item_metadata_path(cid).read_bytes()
        if len(raw)>64*1024:raise Conflict('concept item metadata too large')
        v=json.loads(raw)
        if (type(v)is not dict or set(v)!={'id','title','mode','sha256','revision','savedAt','lastRequestId'} or
                v['id']!=cid or type(v['title']) is not str or not v['title'].strip() or
                v['mode'] not in ('authored','structured') or type(v['sha256']) is not str or
                not re.fullmatch('[a-f0-9]{64}',v['sha256']) or type(v['revision']) is not int or v['revision']<1 or
                type(v['savedAt']) is not str or v['lastRequestId'] is not None and
                (type(v['lastRequestId']) is not str or not re.fullmatch(r'workflow[.]task[.][a-f0-9]{64}',v['lastRequestId']))):
            raise Conflict('invalid concept item metadata')
        return v

    def md_index(self,root=None):
        root=self._physical_root_metadata() if root is None else root
        if ITEM_STORAGE not in root:return root.get(INDEX,{})
        if root[ITEM_STORAGE]!=ITEM_METADATA or INDEX in root:raise Conflict('duplicate or invalid concept metadata authority')
        ids=root['sectionIds']
        if type(ids)is not list or len(ids)!=len(set(ids)):raise Conflict('invalid concept roster')
        if root.get(RANKS) is not True:raise Conflict('invalid concept roster order authority')
        return {cid:{**self.read_item_metadata(cid),'priority':i} for i,cid in enumerate(ids,1)}

    def item_metadata_change(self,cid,value):
        rel=cid+'/metadata.json'
        raw=encoded({k:v for k,v in value.items() if k!='priority'})
        existing=self.item_metadata_path(cid)
        return dict(path=rel,beforeHash=sha(existing.read_bytes()) if existing.exists() else None,
                    after=raw.decode(),afterHash=sha(raw))

    def modern_concept_authority(self):
        root=self._physical_root_metadata()
        return bool(root.get(INDEX)) or root.get(RANKS) is True or ITEM_STORAGE in root

    def md_snapshot_projection(self,documents,read=None,*,item_index=None):
        metadata=documents.get('metadata.json',{})
        idx=metadata.pop(INDEX,{}) if item_index is None else item_index
        metadata.pop(ITEM_STORAGE,None)
        ranked=metadata.pop(RANKS,False)
        if ranked is not False and ranked is not True:raise Conflict('concept rank projection')
        proofs={}
        for cid,v in idx.items():
            raw=read(cid) if read is not None else self.md_path(cid).read_bytes()
            if sha(raw)!=v['sha256']:raise Conflict('concept markdown source changed')
            text=raw.decode('utf-8');base='sections/'+cid+'/'
            if any(k.startswith(base) for k in documents):raise Conflict('duplicate active concept authority')
            parsed=parse(text) if v.get('mode')=='structured' else None
            if v.get('mode')=='structured' and parsed is None:raise Conflict('missing structured markdown')
            if parsed:
                meta,fields=parsed
                if (meta['id'],meta['title'])!=(cid,v['title']):raise Conflict('concept markdown identity')
            else:
                summary={'schemaVersion':'npc-concept-summary.v1','keywords':['마스터 컨셉'],'sentence':v['title']}
                meta={'id':cid,'title':v['title'],'description':'','summary':summary}
                fields=[{'id':'content','label':'내용','value':text,'status':'proposal','sources':[],
                         'priority':1,'summary':summary}]
            documents[base+'metadata.json']={**meta,'priority':v['priority'],'fieldIds':[f['id']for f in fields]}
            for f in fields:documents[base+'fields/'+f['id']+'.json']=f
            proofs[cid]={'sha256':v['sha256'],'mode':v['mode']}
        if ranked:
            for priority,cid in enumerate(metadata['sectionIds'],1):
                meta=documents.get('sections/'+cid+'/metadata.json')
                if meta is None:raise Conflict('concept projection missing category')
                meta['priority']=priority
        return proofs

    def version_slot(self,stamp):
        if type(stamp) is not str or not STAMP.fullmatch(stamp):
            raise ValueError('concept version timestamp')
        return self.lifecycle_internal('.versions/'+stamp)

    def reserve_version(self):
        root=self.lifecycle_internal('.versions')
        root.mkdir(mode=0o700,exist_ok=True)
        st=root.lstat()
        if st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)!=0o700 or not stat.S_ISDIR(st.st_mode):
            raise Conflict('concept version directory permissions')
        now=time.time_ns()//1_000_000
        # Existing owner lock serializes operations; still handle same-ms and clock collision.
        for offset in range(1000):
            ms=now+offset
            stamp=datetime.fromtimestamp(ms//1000,timezone.utc).strftime('%Y%m%dT%H%M%S')+f'.{ms%1000:03d}Z'
            slot=self.version_slot(stamp)
            try:slot.mkdir(mode=0o700)
            except FileExistsError:continue
            return stamp
        raise Conflict('concept version time collision')

    def version_tree(self,folder,copy_to=None):
        if not folder.is_dir() or folder.is_symlink():raise Conflict('concept version source missing')
        entries={};total=0
        if copy_to is not None:copy_to.mkdir(mode=0o700)
        for src in sorted(folder.rglob('*')):
            rel=src.relative_to(folder).as_posix()
            flags=src.lstat()
            if len(entries)>=2048 or src.is_symlink() or not (stat.S_ISREG(flags.st_mode) or stat.S_ISDIR(flags.st_mode)):
                raise Conflict('concept version unsafe folder')
            if src.is_dir():
                entries[rel]=None
                if copy_to is not None:(copy_to/rel).mkdir(mode=0o700,exist_ok=False)
                continue
            if flags.st_nlink!=1 or flags.st_size+total>16*1024*1024:
                raise Conflict('concept version snapshot limit')
            data=src.read_bytes()
            if len(data)!=flags.st_size:raise Conflict('concept version size changed')
            total+=len(data);entries[rel]=sha(data)
            if copy_to is not None:self.write(copy_to/rel,data)
        return entries

    def read_version(self,stamp,hash_value,*,check_tree=True):
        slot=self.version_slot(stamp)
        raw=(slot/'record.json').read_bytes()
        if sha(raw)!=hash_value:raise Conflict('concept version record changed')
        record=json.loads(raw)
        if check_tree and self.version_tree(slot/'target')!=record['entries']:
            raise Conflict('concept version tree changed')
        return record

    def historical_version(self,rid,receipt):
        p=self.lifecycle_internal('.versions/legacy-map.json')
        if not p.is_file():return None
        row=json.loads(p.read_bytes()).get(sha(rid.encode()))
        if row is None:return None
        record=self.read_version(row['version'],row['recordHash'])
        before=record.get('legacyRecord')
        if (record.get('requestId')!=rid or record.get('categoryId')!=receipt['categoryId'] or
            not isinstance(before,dict) or sha(encoded(before))!=receipt['backupHash']):
            raise Conflict('legacy concept backup identity')
        return row['version'],before

    def delete_archive(self,stamp=None):
        return SingleTargetDelete(self,self.namespace.rstrip('/'),
            **({'archive':'.versions','slot':stamp} if stamp is not None else {}))

    def recover_markdown(self):
        jp=self.lifecycle_internal('.concept-markdown.json')
        if not jp.exists():return
        tx=json.loads(jp.read_bytes())
        backup=tx.get('backup')
        if backup:
            saved=self.lifecycle_internal('.markdown-removed/'+backup+'/record.json')
            if sha(saved.read_bytes())!=tx['backupHash']:raise Conflict('concept markdown backup changed')
        stamp=tx['receipt'].get('version')
        if stamp is not None:self.read_version(stamp,tx['receipt']['backupHash'],check_tree=tx.get('storageTarget') is None)
        if tx.get('storageTarget') is not None:
            # Same ConceptStore lock covers generic move and catalog projection.
            # The prepared catalog journal is not observable through cooperating reads.
            delete=self.delete_archive(stamp)
            tx['receipt']['storageDelete']=delete.remove_locked(tx['storageTarget'])
            if stamp is not None:self.read_version(stamp,tx['receipt']['backupHash'])
        for item in tx['changes']:
            to=self.lifecycle_internal(item['path']);data=to.read_bytes() if to.exists() else None
            before=sha(data) if data is not None else None
            if before==item['afterHash']:continue
            if before!=item['beforeHash']:raise Conflict('concept markdown recovery source changed')
            if 'staged' in item:
                staged=self.lifecycle_internal(item['staged'])
                if sha(staged.read_bytes())!=item['afterHash']:raise Conflict('concept staged file changed')
                os.replace(staged,to)
                for folder in (to.parent,staged.parent):
                    fd=os.open(folder,os.O_RDONLY)
                    try:os.fsync(fd)
                    finally:os.close(fd)
            elif item['after'] is None:
                to.unlink()
                fd=os.open(to.parent,os.O_RDONLY)
                try:os.fsync(fd)
                finally:os.close(fd)
            else:
                payload=item['after'].encode()
                if sha(payload)!=item['afterHash']:raise Conflict('concept markdown staged content changed')
                self.write(to,payload)
        self.write(self.receipt_path(tx['receipt']['requestId']),encoded(tx['receipt']))
        jp.unlink()
        fd=os.open(self.root,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)

    def markdown_previous(self,rid):
        if type(rid)is not str or not re.fullmatch(r'workflow\.task\.[a-f0-9]{64}',rid):raise ValueError('concept backup identifier')
        with self.lock():
            rec=self.receipt_path(rid)
            if not rec.is_file():raise FileNotFoundError('concept backup receipt')
            receipt=json.loads(rec.read_bytes())
            if receipt.get('operation')!='remove':raise Conflict('concept prior not removal')
            stamp=receipt.get('version')
            migrated=None if stamp is not None else self.historical_version(rid,receipt)
            if 'storageDelete' in receipt:
                self.verify_archived_delete(rid,receipt,stamp or (migrated[0] if migrated else None))
            if stamp is not None:
                record=self.read_version(stamp,receipt['backupHash'])
                return {k:record[k] for k in ('categoryId','payloadSha256','operation','title','placement','source')}
            if migrated:return {k:v for k,v in migrated[1].items() if k!='physical'}
            root=self.lifecycle_internal('.markdown-removed/'+sha(rid.encode())+'/record.json')
            raw=root.read_bytes()
            if receipt.get('backupHash')!=sha(raw):raise Conflict('concept markdown backup identity')
            return {k:v for k,v in json.loads(raw).items() if k!='physical'}

    def markdown_current(self,cid):
        """Scoped true canonical bytes, not a Markdown display reconstruction."""
        with self.lock():
            info=self.md_index().get(cid)
            if not info:raise FileNotFoundError('concept markdown target')
            handle=self.md_path(cid).open('rb')
        with handle:raw=handle.read()
        if sha(raw)!=info['sha256']:raise Conflict('concept markdown source mismatch')
        return {'categoryId':cid,'title':info['title'],'source':raw.decode('utf-8'),
                'sourceSha256':info['sha256'],'mode':info['mode']}

    def _flat_snapshot(self,cid):
        if type(cid) is not str or not re.fullmatch(r'request[.]official[.][a-f0-9]{64}',cid):
            raise ValueError('concept flat item identity')
        folder=self.lifecycle_internal(cid)
        if not folder.is_dir() or set(p.name for p in folder.iterdir())!={'content.md','metadata.json'}:
            raise Conflict('concept flat item folder')
        meta_file=self.item_metadata_path(cid);body=self.md_path(cid)
        if not meta_file.is_file() or not body.is_file() or not 0<meta_file.stat().st_size<=64*1024 or not 0<body.stat().st_size<=LIMIT:
            raise Conflict('concept flat item files')
        m=json.loads(meta_file.read_bytes());raw=body.read_bytes();decoded=raw.decode('utf-8')
        if (type(m) is not dict or set(m)!={'id','title','updatedAt','intent','officialRequestId','revision','markdownSha256'} or
            m['id']!=cid or type(m['title']) is not str or not m['title'].strip() or type(m['intent']) is not str or not m['intent'].strip() or
            type(m['updatedAt']) is not int or not 0<=m['updatedAt']<2**53 or
            type(m['revision']) is not int or not 1<=m['revision']<2**53-1 or type(m['officialRequestId']) is not str or
            not re.fullmatch(r'request[.]official[.][a-f0-9]{64}',m['officialRequestId']) or m['markdownSha256']!=sha(raw) or not decoded.strip()):
            raise Conflict('concept flat item metadata or body')
        return m,decoded

    def markdown_flat_current(self,cid):
        with self.lock():
            meta,source=self._flat_snapshot(cid)
        return {'categoryId':cid,'title':meta['title'],'source':source,'sourceSha256':meta['markdownSha256'],'sourceRevision':meta['revision']}

    def markdown_flat_update(self,p):
        if type(p) is not dict or set(p)!={'officialRequestId','categoryId','title','expectedSourceSha256','expectedSourceRevision','content'}:
            raise ValueError('concept flat revision fields')
        oid,cid,content=p['officialRequestId'],p['categoryId'],p['content']
        if (type(oid) is not str or not re.fullmatch(r'request[.]official[.][a-f0-9]{64}',oid) or oid==cid or
            type(p['expectedSourceRevision']) is not int or not 1<=p['expectedSourceRevision']<2**53-1 or
            type(p['expectedSourceSha256']) is not str or not re.fullmatch('[a-f0-9]{64}',p['expectedSourceSha256']) or
            type(p['title']) is not str or not p['title'].strip() or len(p['title'])>120 or
            type(content) is not str or not 0<len(content)<=12000 or
            content.splitlines()[0]!='# '+p['title'] or not re.search(r'^## [^#\s]',content,re.M) or
            re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]',content)):
            raise ValueError('concept flat revision binding')
        root=self.lifecycle_internal('.markdown-revisions')
        receipt=self.lifecycle_internal('.markdown-revisions/'+oid+'.json')
        h=digest(p)
        def read_receipt(f):
            return json.loads(f.read_bytes()) if f.exists() and 0<f.stat().st_size<=64*1024 else None
        with self.lock():
            current,_=self._flat_snapshot(cid)
            def committed(f,r):
                done={**r,'status':'committed'}
                self.write(f,encoded(done))
                return done
            record=read_receipt(receipt)
            if record is not None:
                if record.get('inputHash')!=h or record.get('metadata',{}).get('id')!=cid:
                    raise Conflict('concept flat revision changed retry')
                if record['status']=='committed':return record
                if record['status']!='prepared':raise Conflict('concept flat revision receipt')
                if record['metadata']==current:return committed(receipt,record)
            if (current['title']!=p['title'] or current['revision']!=p['expectedSourceRevision'] or
                current['markdownSha256']!=p['expectedSourceSha256']):
                raise Conflict('concept flat source changed')
            # Finalize any earlier, published-but-unacknowledged revision before superseding it.
            prior=self.lifecycle_internal('.markdown-revisions/'+current['officialRequestId']+'.json')
            pending=read_receipt(prior)
            if pending is not None and pending.get('metadata')==current and pending.get('status')=='prepared':
                committed(prior,pending)
            if record is None:
                m={**current,'revision':current['revision']+1,'officialRequestId':oid,
                   'updatedAt':max(current['updatedAt']+1,int(time.time()*1000)),'markdownSha256':sha(content.encode())}
                record={'inputHash':h,'metadata':m,'status':'prepared'}
                root.mkdir(mode=0o700,exist_ok=True)
                self.write(receipt,encoded(record))
            elif record['metadata']['revision']!=current['revision']+1:
                raise Conflict('concept flat revision receipt revision')
            target=self.lifecycle_internal(cid)
            with tempfile.TemporaryDirectory(prefix='.stage-',dir=root) as tmp:
                stage=Path(tmp)/'item';stage.mkdir(mode=0o755)
                self.write(stage/'content.md',content.encode())
                self.write(stage/'metadata.json',encoded(record['metadata']))
                publish_new_directory(stage,target,exchange=True)
                for parent in (target.parent,stage.parent):
                    fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY)
                    try:os.fsync(fd)
                    finally:os.close(fd)
            if self._flat_snapshot(cid)!=(record['metadata'],content):raise Conflict('concept flat verify')
            return committed(receipt,record)

    def markdown_exact_copy(self, packet):
        """Copy a pinned canonical item without changing the original or its catalog."""
        if type(packet) is not dict or set(packet)!={'officialRequestId','source'}:
            raise ValueError('concept copy fields')
        oid=packet['officialRequestId'];source=packet['source']
        if (type(oid) is not str or not re.fullmatch(r'request[.]official[.][a-f0-9]{64}',oid) or
            type(source) is not dict or set(source)!={'id','title','revision','markdownSha256'} or
            self.category_id(source['id'])!=source['id'] or source['id']==oid or
            type(source['title']) is not str or not source['title'].strip() or len(source['title'])>120 or
            type(source['revision']) is not int or not 1<=source['revision']<2**53 or
            type(source['markdownSha256']) is not str or not re.fullmatch('[a-f0-9]{64}',source['markdownSha256'])):
            raise ValueError('concept copy source')
        target=self.lifecycle_internal(oid)
        receipts=self.lifecycle_internal('.markdown-copies')
        proof=self.lifecycle_internal('.markdown-copies/'+digest({'id':source['id'],'revision':source['revision']})+'.json')
        def verify(folder,meta):
            if (not folder.is_dir() or folder.is_symlink() or set(p.name for p in folder.iterdir())!={'content.md','metadata.json'} or
                any((folder/name).is_symlink() for name in ('content.md','metadata.json')) or
                (folder/'content.md').stat().st_size>LIMIT or (folder/'metadata.json').stat().st_size>64*1024 or
                sha((folder/'content.md').read_bytes())!=meta['markdownSha256'] or
                json.loads((folder/'metadata.json').read_bytes())!=meta):
                raise Conflict('concept copy destination changed')
        with self.lock():
            if proof.exists() and proof.stat().st_size>64*1024:raise Conflict('concept copy proof invalid')
            record=json.loads(proof.read_bytes()) if proof.exists() else None
            if record is not None:
                if (type(record) is not dict or set(record)!={'source','metadata','status'} or record['source']!=source or
                    record['metadata'].get('id')!=oid or record['status'] not in ('prepared','committed')):
                    raise Conflict('concept copy source already mapped')
                if target.exists():
                    verify(target,record['metadata'])
                    if record['status']=='prepared':
                        record={**record,'status':'committed'}
                        self.write(proof,encoded(record))
                    return record
                if record['status']=='committed':raise Conflict('concept copy destination missing')
            elif target.exists():raise Conflict('concept copy destination already exists')
            # The owned source can be legacy indexed Markdown or already flat.
            metadata=self.item_metadata_path(source['id'])
            found=None
            if metadata.exists() and metadata.stat().st_size<=64*1024:
                found=json.loads(metadata.read_bytes())
            if type(found) is dict and 'markdownSha256' in found:
                if set(found)!={'id','title','updatedAt','intent','officialRequestId','revision','markdownSha256'}:
                    raise Conflict('concept flat copy source metadata')
                intent=found['intent']
                if type(intent) is not str or not intent.strip():raise Conflict('concept copy intent')
            else:
                info=self.md_index().get(source['id'])
                if info is None:raise FileNotFoundError('concept copy source not canonical Markdown')
                found={'id':source['id'],'title':info['title'],'revision':info.get('revision',self._physical_root_metadata()['revision']),'markdownSha256':info['sha256']}
                intent='기존 마스터 컨셉 원문 복제'
            if any(found.get(key)!=value for key,value in source.items()):
                raise Conflict('concept copy source changed')
            body=self.md_path(source['id'])
            if not body.is_file() or body.is_symlink() or not 0<body.stat().st_size<=LIMIT:
                raise Conflict('concept copy source body')
            raw=body.read_bytes()
            if sha(raw)!=source['markdownSha256'] or not raw.decode('utf-8').strip():
                raise Conflict('concept copy source hash')
            if record is None:
                new_meta={'id':oid,'title':source['title'],'updatedAt':int(time.time()*1000),'intent':intent,
                          'officialRequestId':oid,'revision':1,'markdownSha256':source['markdownSha256']}
                record={'source':source,'metadata':new_meta,'status':'prepared'}
                receipts.mkdir(mode=0o700,exist_ok=True)
                self.write(proof,encoded(record))
            new_meta=record['metadata']
            with tempfile.TemporaryDirectory(prefix='.stage-',dir=receipts) as tmp:
                stage=Path(tmp)/'item';stage.mkdir(mode=0o755)
                self.write(stage/'content.md',raw)
                self.write(stage/'metadata.json',encoded(new_meta))
                verify(stage,new_meta)
                if target.exists():raise Conflict('concept copy destination already exists')
                publish_new_directory(stage,target)
                for parent in (target.parent,stage.parent):
                    fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY)
                    try:os.fsync(fd)
                    finally:os.close(fd)
            verify(target,new_meta)
            committed={**record,'status':'committed'}
            self.write(proof,encoded(committed))
            return committed

    def scope_delete_command(self,rid,cid,*,historical=False):
        self.md_path(cid)
        return {'operationId':rid,'target':{'root':self.namespace.rstrip('/'),'path':('sections/' if historical else '')+cid,'kind':'directory'}}

    def verify_archived_delete(self,rid,receipt,stamp):
        recovery=receipt['storageDelete']['recoveryId']
        directory=self.version_slot(stamp) if stamp else self.lifecycle_internal('.storage-quarantine/'+recovery)
        row=json.loads((directory/'operation.json').read_bytes())
        current=self.scope_delete_command(rid,receipt['categoryId'])
        historical=self.scope_delete_command(rid,receipt['categoryId'],historical=True)
        if row.get('target') not in (current['target'],historical['target']):
            raise Conflict('concept archive target mismatch')
        command=historical if row['target']==historical['target'] else current
        if stamp is None:
            self.delete_archive().verify_recovery_locked(command,recovery)
            return
        # Committed concept backups have a receipt-bound record and full tree
        # hashes. Mount remapping may change virtual Unix inode IDs after a
        # restart; keep the inode fence for an in-progress move, not replay.
        expected=sha(json.dumps([self.namespace.rstrip('/'),rid],separators=(',',':')).encode())
        if recovery!=expected or row.get('operationId')!=rid or row.get('state')!='moved':
            raise Conflict('concept archive move proof')
        if receipt.get('version') is not None:
            record=self.read_version(stamp,receipt['backupHash'])
            if record.get('requestId')!=rid or record.get('categoryId')!=receipt['categoryId']:
                raise Conflict('concept archive record identity')
        elif self.historical_version(rid,receipt)[0]!=stamp:
            raise Conflict('concept historical archive stamp')

    def markdown_update(self,p,target):
        cid,rid,h=(p[k] for k in ('categoryId','requestId','inputHash'))
        with self.category_lock(cid):
            with self.lock():
                rp=self.receipt_path(rid)
                if rp.exists():
                    old=json.loads(rp.read_bytes())
                    if (old.get('inputHash'),old.get('categoryId'),old.get('operation'))!=(h,cid,'update'):
                        raise Conflict('concept markdown request reused')
                    return old
                current=self.md_index().get(cid)
            expected=p['expectedSourceSha256']
            raw=target.read_bytes()
            if current is None or current['sha256']!=expected or sha(raw)!=expected:
                raise Conflict('concept markdown overwrite source changed')
            text=p['content']
            if p['backup'] is not None:raise ValueError('concept markdown overwrite backup')
            if current['mode']=='structured':
                sm,before=parse(raw.decode())
                supplied=parse(text)
                if supplied is None:raise Conflict('concept overwrite missing structured fields')
                new,after=supplied
                immutable=lambda f:{k:v for k,v in f.items() if k not in ('value','summary')}
                if ((sm['id'],sm['title'])!=(new['id'],new['title']) or
                    [immutable(f) for f in before]!=[immutable(f) for f in after]):
                    raise Conflict('concept overwrite changed field identity')
            staged='.locks/stage.'+sha(rid.encode())
            payload=text.encode()
            new_hash=sha(payload)
            self.write(self.lifecycle_internal(staged),payload)
            journal=self.lifecycle_internal('.concept-markdown.json')
            with self.lock():
                root=self._physical_root_metadata()
                idx=self.md_index(root)
                latest=idx.get(cid)
                # Roster moves do not stale a content update; only item metadata can.
                basis=lambda v:{k:x for k,x in (v or {}).items() if k!='priority'}
                if basis(latest)!=basis(current):raise Conflict('concept overwrite index changed')
                changes=[dict(path=cid+'/content.md',beforeHash=expected,staged=staged,afterHash=new_hash)]
                if root.get(ITEM_STORAGE)==ITEM_METADATA:
                    changes.append(self.item_metadata_change(cid,{**latest,'sha256':new_hash,'revision':latest['revision']+1,
                                    'savedAt':p['metadata']['savedAt'],'lastRequestId':rid}))
                else:
                    idx[cid]={**latest,'sha256':new_hash}
                    root.update(revision=root['revision']+1,savedAt=p['metadata']['savedAt'],
                                note='Master category workflow update')
                    marker=self.lifecycle_internal('meta/content.json')
                    metadata=encoded(root)
                    changes.append(dict(path='meta/content.json',beforeHash=sha(marker.read_bytes()),
                                        after=metadata.decode(),afterHash=sha(metadata)))
                receipt=dict(requestId=rid,inputHash=h,operation='update',categoryId=cid,
                             status='committed',markdownSha256=new_hash,backupHash=None)
                self.write(journal,encoded(dict(changes=changes,receipt=receipt,backup=None,
                                               backupHash=None,storageTarget=None)))
                self.recover_markdown()
                self.lifecycle_internal(staged).unlink(missing_ok=True)
                return json.loads(rp.read_bytes())

    def markdown_commit(self,p):
        keys={'requestId','inputHash','operation','categoryId','sourceVersion','metadata','content','backup'}
        if type(p)is not dict or set(p) not in (keys,keys|{'storageTarget'},keys|{'expectedSourceSha256'}):
            raise ValueError('concept markdown contract')
        storage_target=p.get('storageTarget')
        generic=storage_target is not None
        rid,h,op,cid=(p[k]for k in ('requestId','inputHash','operation','categoryId'))
        if not all(type(x)is str and pat.fullmatch(x) for x,pat in ((rid,re.compile(r'workflow\.task\.[a-f0-9]{64}')),(h,re.compile('[a-f0-9]{64}')),(cid,CID))):
            raise ValueError('concept markdown identity')
        if op not in ('add','replace','migrate','remove','update'):raise ValueError('concept markdown operation')
        if op in ('remove','replace') and cid in ('experience','world','story','gameplay','character','timeSpace','expression','governance'):
            raise ValueError('required concept category cannot be removed')
        target=self.md_path(cid);path=target.relative_to(self.root).as_posix()
        if generic and (op!='remove' or storage_target!=self.scope_delete_command(rid,cid)):
            raise ValueError('concept markdown storage target')
        if 'storageTarget' in p and not generic:raise ValueError('concept markdown storage target')
        source_hash=p.get('expectedSourceSha256')
        if (op=='update' and (type(source_hash)is not str or not re.fullmatch(r'[a-f0-9]{64}',source_hash))
                or op!='update' and 'expectedSourceSha256'in p):
            raise ValueError('concept markdown update binding')
        text=p['content'];meta=p['metadata']
        if (op=='remove')!=(text is None) or text is not None and (type(text)is not str or not text.strip() or len(text.encode())>LIMIT):
            raise ValueError('concept markdown document')
        if op=='update':return self.markdown_update(p,target)
        with self.category_lock(cid),self.lock():
            rp=self.receipt_path(rid)
            if rp.exists():
                old=json.loads(rp.read_bytes())
                if (old.get('inputHash'),old.get('categoryId'),old.get('operation'))!=(h,cid,op) or generic!=('storageDelete' in old):
                    raise Conflict('concept markdown request reused')
                if generic:
                    stamp=old.get('version')
                    migrated=None if stamp is not None else self.historical_version(rid,old)
                    self.verify_archived_delete(rid,old,stamp or (migrated[0] if migrated else None))
                    if target.parent.exists():raise Conflict('concept markdown target recreated')
                if old.get('version') is not None:self.read_version(old['version'],old['backupHash'])
                return old
            snap=self.snapshot_unlocked();docs=snap['documents']
            if snap['sourceVersion']!=p['sourceVersion']:raise Conflict('concept markdown stale source')
            root=docs['metadata.json'];before_ids=root['sectionIds'];new_ids=meta['sectionIds']
            if (cid in before_ids)!=(op in ('remove','migrate','update')) or (cid in new_ids)!=(op!='remove'):
                raise Conflict('concept markdown target occupied or absent')
            if [x for x in before_ids if x!=cid]!=[x for x in new_ids if x!=cid] or meta['revision']!=root['revision']+1:
                raise Conflict('concept markdown unrelated order')
            # Independently preserve all non-hierarchy master metadata, and every
            # unrelated category/group/archive membership.
            before_doc=root['document'];after_doc=meta['document']
            if {k:v for k,v in before_doc.items()if k not in ('schemaVersion','hierarchy')}!={
                k:v for k,v in after_doc.items()if k not in ('schemaVersion','hierarchy')}:
                raise Conflict('concept markdown unrelated metadata')
            def unselected(d):
                h=d['hierarchy']
                return ([{**g,'categoryIds':[x for x in g['categoryIds']if x!=cid]}for g in h['groups']],
                        [x for x in h.get('archivedCategoryIds',[])if x!=cid],
                        [x for x in h.get('archivedItems',[])if x['categoryId']!=cid])
            if unselected(before_doc)!=unselected(after_doc):raise Conflict('concept markdown unrelated hierarchy')
            if op in ('migrate','update') and (before_ids!=new_ids or before_doc!=after_doc):
                raise Conflict('concept migration changed metadata')
            physical=self._physical_root_metadata()
            split=physical.get(ITEM_STORAGE)==ITEM_METADATA
            index=self.md_index(physical);current=index.get(cid)
            if (current is not None)!=target.is_file():raise Conflict('concept markdown unexpected physical target')
            base='sections/'+cid+'/'
            scoped={k:v for k,v in docs.items() if k.startswith(base)}
            backup_hash=None;backup_id=None;stamp=None
            versioned=op in ('remove','migrate')
            if not versioned and p['backup'] is not None:raise ValueError('concept markdown backup mode')
            if op=='migrate' and current is not None:raise Conflict('concept markdown already migrated')
            if op in ('add','replace') and self._md_scoped_bytes(cid):raise Conflict('concept markdown canonical target occupied')
            changes={}
            if op in ('migrate','remove') and not generic:
                changes.update({k:None for k in self._md_scoped_bytes(cid)})
            if text is not None:
                mode=current['mode'] if op=='update' else 'structured' if op=='migrate' else 'authored'
                if mode=='structured':
                    sm,fs=parse(text) or ({},[])
                    section_meta=scoped.get(base+'metadata.json')
                    old_fields={k:v for k,v in scoped.items()if '/fields/'in k}
                    new_fields={base+'fields/'+f['id']+'.json':f for f in fs}
                    if op=='migrate':
                        if not section_meta or sm!={k:v for k,v in section_meta.items() if k not in ('fieldIds','priority')} or new_fields!=old_fields:
                            raise Conflict('concept migration changed legacy content')
                    else:
                        immutable=lambda f:{k:v for k,v in f.items() if k not in ('value','summary')}
                        if ((sm.get('id'),sm.get('title'))!=(cid,current['title']) or
                            [f['id'] for f in fs]!=section_meta['fieldIds'] or
                            {k:immutable(v) for k,v in new_fields.items()}!={k:immutable(v) for k,v in old_fields.items()}):
                            raise Conflict('concept overwrite changed field identity')
                changes[path]=text
                title=(current['title'] if op=='update' else parse(text)[0]['title'] if mode=='structured' else meta.pop('targetTitle'))
                index[cid]={'title':title,'priority':(current['priority'] if op=='update' else
                    scoped[base+'metadata.json']['priority'] if op=='migrate' else new_ids.index(cid)+1),
                    'mode':mode,'sha256':sha(text.encode())}
            else:index.pop(cid,None)
            # Existing validation mandates contiguous priorities. Adjustment
            # is index/order metadata only, not another category's content.
            ranked=generic or self._physical_root_metadata().get(RANKS,False)
            for i,k in enumerate(new_ids,1) if op not in ('migrate','update') and not ranked else ():
                if k in index:index[k]['priority']=i
                elif k!=cid:
                    rel='sections/'+k+'/metadata.json';v=docs[rel]
                    if v['priority']!=i:changes[rel.removeprefix('sections/')]=encoded({**v,'priority':i}).decode()
            if split:
                if text is not None:
                    item={'id':cid,'revision':1,'savedAt':meta['savedAt'],'lastRequestId':rid,**index[cid]}
                    changes[cid+'/metadata.json']=encoded({k:v for k,v in item.items() if k!='priority'}).decode()
                changes['meta/content.json']=encoded({**meta,ITEM_STORAGE:ITEM_METADATA,RANKS:True}).decode()
            else:
                changes['meta/content.json']=encoded({**meta,INDEX:index,**({RANKS:True} if ranked else {})}).decode()
            record=[]
            for rel,body in sorted(changes.items(),key=lambda pair:pair[0]!=cid+'/content.md' or pair[1] is None):
                disk=self.lifecycle_internal(rel)
                data=disk.read_bytes() if disk.exists() else None
                record.append(dict(path=rel,beforeHash=sha(data) if data is not None else None,
                                   after=body,afterHash=sha(body.encode()) if body is not None else None))
            if versioned:
                stamp=self.reserve_version()
                slot=self.version_slot(stamp)
                entries=self.version_tree(target.parent,None if generic else slot/'target')
                v=p['backup']
                if type(v)is not dict or set(v)!={'categoryId','payloadSha256','operation','title','placement','source'} or v['categoryId']!=cid:
                    raise ValueError('concept markdown backup binding')
                raw=encoded({**v,'schemaVersion':'ngs.concept-folder-version.v1','version':stamp,
                    'requestId':rid,'catalogRevision':root['revision'],'indexEntry':current,'entries':entries})
                self.write(slot/'record.json',raw)
                backup_hash=sha(raw)
            receipt=dict(requestId=rid,inputHash=h,operation=op,categoryId=cid,status='committed',
                         markdownSha256=index.get(cid,{}).get('sha256'),backupHash=backup_hash)
            if stamp is not None:receipt['version']=stamp
            self.write(self.lifecycle_internal('.concept-markdown.json'),encoded(dict(changes=record,receipt=receipt,
                backup=backup_id,backupHash=backup_hash,storageTarget=storage_target)))
            self.recover_markdown()
            return json.loads(rp.read_bytes())

    def _md_scoped_bytes(self,cid):
        folder=self.md_path(cid).parent
        paths=list(folder.rglob('*'))
        if any(p.is_symlink()for p in paths):raise Conflict('concept markdown scope symlink')
        out={}
        for p in paths:
            if not p.is_file() or p.name=='.DS_Store':continue
            rel=p.relative_to(self.root).as_posix()
            if p!=self.md_path(cid):self.path(self.namespace+'sections/'+rel)
            out[rel]=p.read_bytes().decode('utf-8')
        return out


LEGACY=('.markdown-removed','.storage-quarantine')
HASH=re.compile('[0-9a-f]{64}')

def safe_legacy_path(relative,cid):
    base='sections/'+cid+'/'
    if not relative.startswith(base):raise Conflict('legacy concept backup escaped category')
    rel=relative[len(base):]
    if not all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',p) for p in rel.split('/')):
        raise Conflict('legacy concept backup path invalid')
    return rel

def load_records(store):
    records={}
    for path in sorted((store.root/'.requests').glob('*.json')):
        x=json.loads(path.read_bytes());rid=x.get('requestId')
        if isinstance(rid,str) and re.fullmatch(r'workflow\.task\.[a-f0-9]{64}',rid):
            records[sha(rid.encode())]=x
    return records

def collect(store):
    old=store.lifecycle_internal(LEGACY[0])
    quarantine=store.lifecycle_internal(LEGACY[1])
    receipts=load_records(store)
    archives=set(p.name for p in quarantine.iterdir()) if quarantine.exists() else set()
    selected=[]
    if not old.exists():
        if archives:raise Conflict('legacy quarantine is not mapped')
        return selected
    for slot in sorted(old.iterdir()):
        if slot.is_symlink() or not HASH.fullmatch(slot.name) or not slot.is_dir() or set(p.name for p in slot.iterdir())!={'record.json'}:
            raise Conflict('unknown legacy concept backup entry')
        record_path=store.lifecycle_internal(LEGACY[0]+'/'+slot.name+'/record.json')
        raw=record_path.read_bytes();record=json.loads(raw)
        receipt=receipts.get(slot.name);cid=record['categoryId']
        store.md_path(cid)
        if not receipt or receipt.get('backupHash')!=sha(raw) or raw!=encoded(record) or receipt.get('categoryId')!=cid:
            raise Conflict('legacy concept receipt mismatch')
        recovery=receipt.get('storageDelete',{}).get('recoveryId')
        if recovery:
            if recovery not in archives:raise Conflict('unpaired legacy concept quarantine')
            archives.remove(recovery)
            store.delete_archive().verify_recovery_locked(store.scope_delete_command(receipt['requestId'],cid,historical=True),recovery)
            q=store.lifecycle_internal(LEGACY[1]+'/'+recovery)
            if set(p.name for p in q.iterdir())!={'target','operation.json'}:raise Conflict('unknown quarantine member')
            entries=store.version_tree(q/'target')
            operation=json.loads((q/'operation.json').read_bytes())
            payload=(q/'target',operation)
        else:
            files=record.get('physical')
            if not isinstance(files,dict) or not files:raise Conflict('legacy content cannot be reconstructed')
            payload={safe_legacy_path(k,cid):v.encode('utf-8') for k,v in files.items()}
            entries={k:sha(v) for k,v in payload.items()}
            for name in payload:
                parent=Path(name).parent
                while str(parent)!='.':
                    entries[parent.as_posix()]=None;parent=parent.parent
        selected.append((record_path.stat().st_mtime_ns//1_000_000,slot.name,receipt,record,entries,payload))
    if archives:raise Conflict('unmapped legacy concept quarantine entries')
    return sorted(selected)

def date_key(ms):
    return datetime.fromtimestamp(ms//1000,timezone.utc).strftime('%Y%m%dT%H%M%S')+f'.{ms%1000:03d}Z'

def consolidate(store,*,apply=False,retire=False):
    # A normal writer lock also finishes prepared mutations before copying history.
    with store.lock():
        selected=collect(store)
        if not apply:
            return {'total':len(selected),'deleted':sum(x[3]['operation']=='remove' for x in selected),
                    'converted':sum(x[3]['operation']=='migrate' for x in selected)}
        versions=store.lifecycle_internal('.versions');versions.mkdir(mode=0o700,exist_ok=True)
        if versions.stat().st_mode&0o777!=0o700 or versions.stat().st_uid!=os.getuid():raise Conflict('unsafe version root')
        index=store.lifecycle_internal('.versions/legacy-map.json')
        mapping=json.loads(index.read_bytes()) if index.is_file() else {}
        for ms,key,receipt,record,entries,payload in selected:
            rid=receipt['requestId']
            if key not in mapping:
                # The stored millisecond is used as-is unless an existing slot collides.
                stamp=date_key(ms)
                while store.version_slot(stamp).exists():
                    ms+=1;stamp=date_key(ms)
                slot=store.version_slot(stamp);slot.mkdir(mode=0o700)
                target=slot/'target'
                if isinstance(payload,tuple):
                    old,operation=payload
                    store.version_tree(old,target)
                    store.write(slot/'operation.json',encoded({**operation,'identity':identity(target.stat())}))
                else:
                    target.mkdir(mode=0o700)
                    for name,data in payload.items():store.write(target/name,data)
                raw=encoded({'schemaVersion':'ngs.concept-folder-version.v1','version':stamp,
                     'requestId':rid,'categoryId':record['categoryId'],'operation':record['operation'],
                     'title':record['title'],'placement':record['placement'],'legacyRecord':record,'entries':entries})
                store.write(slot/'record.json',raw)
                mapping[key]={'version':stamp,'recordHash':sha(raw)}
                store.write(index,encoded(mapping))
            stamp,verified=store.historical_version(rid,receipt)
            if verified!=record:raise Conflict('legacy version copy mismatch')
            if 'storageDelete' in receipt:
                store.delete_archive(stamp).verify_recovery_locked(store.scope_delete_command(rid,record['categoryId'],historical=True),
                                                                 receipt['storageDelete']['recoveryId'])
        if retire and selected:
            rollback=store.lifecycle_internal('.versions/.legacy-source')
            rollback.mkdir(mode=0o700,exist_ok=False)
            moved=[]
            try:
                for name in LEGACY:
                    src=store.lifecycle_internal(name)
                    if src.exists():
                        dst=rollback/name
                        os.rename(src,dst)
                        moved.append((src,dst))
                for parent in (rollback,versions,store.root):
                    fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                    try:os.fsync(fd)
                    finally:os.close(fd)
            except OSError:
                for src,dst in reversed(moved):os.rename(dst,src)
                rollback.rmdir()
                raise
        return {'verified':len(selected),'legacyRootsRetired':bool(retire and selected)}
