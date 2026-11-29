"""Scoped current motion preset documents and immutable MP4 assets, no delete API."""
import base64,hashlib,json,os,re,shutil,threading,time
from datetime import datetime,timezone
from contextlib import contextmanager
from concept_store import ConceptStore,digest,encoded
from server import Conflict,OwnershipBusy
class MotionStore(ConceptStore):
    namespace='canonical-files/binari/motion-presets/'
    def modern_concept_authority(self):
        # Motion preset documents have no concept-wide metadata index. The
        # shared ConceptStore batch transaction still handles their exact files.
        return False
    def path(self,key):
        if not isinstance(key,str) or not key.startswith(self.namespace):raise ValueError('namespace')
        relative=key[len(self.namespace):]
        if not re.fullmatch(r'presets/[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.json',relative):raise ValueError('path')
        path=self.root
        for part in relative.split('/'):
            path=path/part
            if path.is_symlink():raise ValueError('symlink')
        return path
    def snapshot_inputs(self,stack):
        # Motion presets share the transaction implementation, not Concept's
        # physical meta/content.json or Markdown catalog layout.
        root=self.internal('presets')
        files={}
        for p in sorted(root.glob('*.json')):
            key='presets/'+p.name
            files[key]=json.loads(self.path(self.namespace+key).read_bytes())
        return files,{}
    def asset_path(self,aid):
        if not isinstance(aid,str)or not re.fullmatch(r'[a-f0-9]{64}\.mp4',aid):raise ValueError('asset id')
        path=self.internal('assets')/aid
        if path.is_symlink():raise ValueError('symlink')
        return path
    def asset(self,aid):
        with self.lock():
            data=self.asset_path(aid).read_bytes()
            if hashlib.sha256(data).hexdigest()!=aid[:-4]:raise Conflict('asset integrity')
            return {'assetId':aid,'sha256':aid[:-4],'bytes':len(data),'base64':base64.b64encode(data).decode()}
    def put_asset(self,aid,data):
        with self.lock():
            p=self.asset_path(aid)
            if len(data)<12 or data[4:8]!=b'ftyp' or hashlib.sha256(data).hexdigest()!=aid[:-4]:raise ValueError('asset invalid')
            if p.exists() and p.read_bytes()!=data:raise Conflict('asset collision')
            if not p.exists():self.write(p,data)
            return {'assetId':aid,'sha256':aid[:-4],'bytes':len(data)}


class ScopedMotionStore(MotionStore):
    """Project catalog plus one publishable folder for each motion preset."""
    SCHEMA='ngs.motion-preset-catalog.v1'
    CATALOG='meta/content.json'
    JOURNAL='.motion-tx.json'
    DIRECTIONS=('n','ne','e','se','s','sw','w','nw')

    def __init__(self,root):
        super().__init__(root)
        self._local=threading.local()

    @contextmanager
    def lock(self):
        # Keep the legacy write and the layout decision in one critical section.
        if getattr(self._local,'holding',False):
            yield
            return
        with super().lock():
            self._local.holding=True
            try:yield
            finally:self._local.holding=False

    def modern(self):
        index=self.lifecycle_internal(self.CATALOG)
        return index.exists()

    def owner(self,pid):
        if (type(pid) is not str or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',pid)
            or pid.lower() in ('meta','assets','presets')):
            raise ValueError('motion preset id')
        return pid

    def data_path(self,relative):
        return self.lifecycle_internal(relative)

    def indexes(self):
        value=json.loads(self.data_path(self.CATALOG).read_bytes())
        ids=value.get('presetIds');entries=value.get('entries')
        if (value.get('schemaVersion')!=self.SCHEMA or type(ids) is not list
            or type(entries) is not dict or len(ids)!=len(set(ids)) or set(ids)!=set(entries)):
            raise Conflict('motion catalog invalid')
        for pid in ids:self.owner(pid)
        return value

    @staticmethod
    def entry(body):
        return {'sha256':digest(body),'label':body['label'],
                'assetIds':sorted({row['assetId'] for row in body['directions']})}

    def writes_for(self,pid,body):
        if (type(body) is not dict or body.get('schemaVersion')!='ngs.motion-preset.v1'
            or body.get('presetId')!=pid or type(body.get('label')) is not str or not body['label']):
            raise ValueError('motion preset body')
        directions=body.get('directions')
        if (type(directions) is not list or len(directions)!=len(self.DIRECTIONS)
            or {x.get('direction') for x in directions if type(x) is dict}!=set(self.DIRECTIONS)):
            raise ValueError('motion direction set')
        for row in directions:
            aid=row.get('assetId');sha=row.get('sha256');count=row.get('bytes')
            if (type(sha) is not str or not re.fullmatch('[a-f0-9]{64}',sha) or aid!=sha+'.mp4'
                or type(count) is not int or count<=12):
                raise ValueError('motion asset binding')
        return directions

    def metadata_at(self,folder,pid):
        value=json.loads(self.data_path(folder+'/metadata.json').read_bytes())
        self.writes_for(pid,value)
        return value

    def read_motion(self,index,pid):
        body=self.metadata_at(pid,pid)
        if self.entry(body)!=index['entries'][pid]:
            raise Conflict('motion preset catalog drift')
        return body

    def snapshot_inputs(self,stack):
        if not self.modern():return super().snapshot_inputs(stack)
        index=self.indexes()
        return {'presets/'+pid+'.json':self.read_motion(index,pid) for pid in index['presetIds']},{}

    def recover_batch(self):
        self.recover_motion()
        super().recover_batch()

    @staticmethod
    def sync_dir(path):
        fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)

    def rename(self,src,dst):
        os.replace(src,dst)
        self.sync_dir(dst.parent)
        if src.parent!=dst.parent:self.sync_dir(src.parent)

    def folder_fingerprint(self,folder,pid):
        body=self.metadata_at(folder,pid)
        if ({p.name for p in self.data_path(folder).iterdir()}!={'directions','metadata.json'} or
            {p.name for p in self.data_path(folder+'/directions').iterdir()}!={d+'.mp4' for d in self.DIRECTIONS}):
            raise Conflict('motion folder has unexpected files')
        for row in self.writes_for(pid,body):
            data=self.data_path(folder+'/directions/'+row['direction']+'.mp4').read_bytes()
            if len(data)!=row['bytes'] or hashlib.sha256(data).hexdigest()!=row['sha256'] or data[4:8]!=b'ftyp':
                raise Conflict('motion prepared assets changed')
        return self.entry(body)

    def recover_motion(self):
        journal=self.data_path(self.JOURNAL)
        if not journal.exists():return
        tx=json.loads(journal.read_bytes())
        if tx.get('kind')=='layout-v1':
            self.recover_layout(tx['catalog'])
            return
        if tx.get('kind')=='delete-v1':
            self.recover_delete_motion(tx)
            return
        pid=self.owner(tx['presetId']);key=digest([pid,tx['receipt']['requestId']])
        stage='.locks/stage.motion.'+key;prev='.locks/previous.motion.'+key
        target=self.data_path(pid);pending=self.data_path(stage);previous=self.data_path(prev)
        index=self.indexes()
        if index['entries'].get(pid) not in (tx['before'],tx['after']):raise Conflict('motion catalog changed')
        if pending.exists():
            if self.folder_fingerprint(stage,pid)!=tx['after']:raise Conflict('motion staging changed')
            if target.exists():
                if previous.exists() or self.entry(self.metadata_at(pid,pid))!=tx['before']:
                    raise Conflict('motion target changed')
                self.rename(target,previous)
            elif tx['before'] is not None and (not previous.exists() or self.entry(self.metadata_at(prev,pid))!=tx['before']):
                raise Conflict('motion previous folder missing')
            self.rename(pending,target)
        elif not target.is_dir() or self.folder_fingerprint(pid,pid)!=tx['after']:
            raise Conflict('motion published target changed')
        index['entries'][pid]=tx['after'];index['presetIds']=sorted(index['entries'])
        self.write(self.data_path(self.CATALOG),encoded(index))
        receipt=tx['receipt']
        self.write(self.receipt_path(receipt['requestId']),encoded(receipt))
        journal.unlink()
        self.sync_dir(self.root)
        if previous.exists():shutil.rmtree(previous)

    def archive_slot(self):
        root=self.data_path('.versions')
        root.mkdir(mode=0o700,exist_ok=True)
        ms=time.time_ns()//1_000_000
        for tick in range(ms,ms+1000):
            stamp=datetime.fromtimestamp(tick//1000,timezone.utc).strftime('%Y%m%dT%H%M%S')+f'.{tick%1000:03d}Z'
            if not self.data_path('.versions/'+stamp).exists():return stamp
        raise Conflict('motion archive stamp collision')

    def remove_motion(self,command):
        from single_target_delete import PinnedDeleteRejected,validate_target
        if type(command) is not dict or set(command)!={'operationId','target','expected'}:
            raise ValueError('motion delete command')
        target=validate_target(command['target']);pid=self.owner(target['path'])
        from single_target_delete import OPERATION
        rid=command['operationId'];expected=command['expected']
        if (target['root']!=self.namespace.rstrip('/') or target['kind']!='directory'
            or type(rid) is not str or not OPERATION.fullmatch(rid) or type(expected) is not dict
            or set(expected)!={'presetSha256'} or type(expected['presetSha256']) is not str
            or not re.fullmatch('[a-f0-9]{64}',expected['presetSha256'])):
            raise ValueError('motion delete binding')
        with self.lock_at(self.lockfile('owner-motion-'+pid.lower())),self.lock():
            if not self.modern():raise PinnedDeleteRejected('motion catalog unavailable')
            index=self.indexes();current=index['entries'].get(pid);rp=self.receipt_path(rid)
            if rp.exists():
                old=json.loads(rp.read_bytes())
                if old.get('kind')!='delete-v1' or old.get('command')!=command or current is not None or self.data_path(pid).exists():
                    raise PinnedDeleteRejected('motion delete replay changed')
                self.verify_archive(old,pid)
                return old['result']
            if current is None or current['sha256']!=expected['presetSha256']:
                raise PinnedDeleteRejected('motion delete stale selection')
            for other in index['presetIds']:
                if other==pid:continue
                if self.read_motion(index,other).get('variant',{}).get('sourcePresetId')==pid:
                    raise PinnedDeleteRejected('motion preset has a derived variant')
            if self.folder_fingerprint(pid,pid)!=current:
                raise PinnedDeleteRejected('motion delete folder changed')
            tx={'kind':'delete-v1','command':command,'archiveVersion':self.archive_slot(),'entry':current}
            self.write(self.data_path(self.JOURNAL),encoded(tx))
            return self.recover_delete_motion(tx)

    def verify_archive(self,tx,pid):
        # Recovery during a move pins the inode. A completed archive can be
        # re-verified by the recorded operation and full bytes after a remount.
        from contextlib import ExitStack
        from single_target_delete import DIRFD,open_dir,read_record
        command=tx['command'];target=command['target'];rid=command['operationId']
        slot=tx['archiveVersion']
        identity=hashlib.sha256(json.dumps([target['root'],rid],separators=(',',':')).encode()).hexdigest()
        with ExitStack() as stack:
            base=os.open(self.root,DIRFD);stack.callback(os.close,base);dev=os.fstat(base).st_dev
            versions=open_dir(stack,base,'.versions',dev,private=True)
            entry=open_dir(stack,versions,slot,dev,private=True);record=read_record(entry)
        if (tx['result']['recoveryId']!=identity or not record
            or (record.get('operationId'),record.get('target'),record.get('state'))!=(rid,target,'moved')
            or self.folder_fingerprint('.versions/'+slot+'/target',pid)!=tx['entry']):
            raise Conflict('motion archive changed')

    def recover_delete_motion(self,tx):
        from single_target_delete import SingleTargetDelete
        command=tx['command'];target=command['target'];rid=command['operationId']
        pid=self.owner(target['path']);index=self.indexes()
        current=index['entries'].get(pid)
        if current not in (None,tx['entry']):raise Conflict('motion delete catalog changed')
        folder=self.data_path(pid)
        if folder.exists() and self.folder_fingerprint(pid,pid)!=tx['entry']:
            raise Conflict('motion delete folder changed')
        slot=tx['archiveVersion']
        archive=SingleTargetDelete(self,self.namespace.rstrip('/'),archive='.versions',slot=slot)
        result=archive.remove_locked({'operationId':rid,'target':target})
        if self.folder_fingerprint('.versions/'+slot+'/target',pid)!=tx['entry']:
            raise Conflict('motion delete archive changed')
        index['entries'].pop(pid,None);index['presetIds']=sorted(index['entries'])
        self.write(self.data_path(self.CATALOG),encoded(index))
        self.write(self.receipt_path(rid),encoded({**tx,'result':result}))
        self.data_path(self.JOURNAL).unlink()
        self.sync_dir(self.root)
        return result

    def recover_layout(self,index):
        stage='.locks/stage.motion-layout-v1'
        backup='.locks/legacy.motion-layout-v1'
        for pid in index['presetIds']:
            item=self.owner(pid);src=self.data_path(stage+'/'+item);dst=self.data_path(item)
            if src.exists():
                if dst.exists():raise Conflict('motion layout destination already exists')
                if self.folder_fingerprint(stage+'/'+item,item)!=index['entries'][item]:
                    raise Conflict('motion layout stage does not match catalog')
                self.rename(src,dst)
            if self.folder_fingerprint(item,item)!=index['entries'][item]:
                raise Conflict('motion layout bytes do not match catalog')
        self.data_path(backup).mkdir(mode=0o700,exist_ok=True)
        for legacy in ('presets','assets'):
            src=self.data_path(legacy);dst=self.data_path(backup+'/'+legacy)
            if src.exists():
                if dst.exists():raise Conflict('motion layout duplicate legacy backup')
                self.rename(src,dst)
            elif not dst.is_dir():raise Conflict('motion layout legacy backup missing')
        self.write(self.data_path(self.CATALOG),encoded(index))
        self.data_path(self.JOURNAL).unlink()
        self.sync_dir(self.root)
        shutil.rmtree(self.data_path(stage),ignore_errors=True)

    def migrate_layout(self):
        """Operator-only, idempotent cutover. No production API exposes it."""
        with self.lock():
            if self.modern():
                index=self.indexes()
                return {'presets':len(index['presetIds']),
                        'assets':sum(len(self.writes_for(pid,self.read_motion(index,pid))) for pid in index['presetIds'])}
            docs,_=super().snapshot_inputs(None)
            if not docs:raise Conflict('motion layout source empty')
            assets=self.data_path('assets')
            files={p.name for p in assets.iterdir()}
            expected=set()
            staged={}
            for path,body in docs.items():
                pid=self.owner(path.removeprefix('presets/').removesuffix('.json'))
                directions=self.writes_for(pid,body)
                if self.data_path(pid).exists():raise Conflict('motion layout destination already exists')
                staged[pid]=(body,directions)
                expected.update(row['assetId'] for row in directions)
            if files!=expected or {p.name for p in self.data_path('presets').iterdir()}!={x.removeprefix('presets/') for x in docs}:
                raise Conflict('motion layout unexpected source files')
            stage=self.data_path('.locks/stage.motion-layout-v1')
            if stage.exists():shutil.rmtree(stage)
            stage.mkdir(mode=0o700)
            entries={}
            for pid,(body,directions) in staged.items():
                for row in directions:
                    raw=super().asset_path(row['assetId']).read_bytes()
                    if len(raw)!=row['bytes'] or hashlib.sha256(raw).hexdigest()!=row['sha256'] or raw[4:8]!=b'ftyp':
                        raise Conflict('motion layout and source bytes differ')
                    self.write(stage/pid/'directions'/(row['direction']+'.mp4'),raw)
                self.write(stage/pid/'metadata.json',encoded(body))
                entries[pid]=self.entry(body)
            index={'schemaVersion':self.SCHEMA,'presetIds':sorted(entries),'entries':entries}
            self.write(self.data_path(self.JOURNAL),encoded({'kind':'layout-v1','catalog':index}))
            self.recover_motion()
            return {'presets':len(entries),'assets':sum(len(directions) for _,directions in staged.values())}

    def asset(self,aid):
        if not self.modern():
            with self.lock():
                if not self.modern():return super().asset(aid)
        if type(aid) is not str or not re.fullmatch(r'[0-9a-f]{64}\.mp4',aid):raise ValueError('motion asset id')
        data=self.source_asset(aid)
        if hashlib.sha256(data).hexdigest()!=aid[:-4] or data[4:8]!=b'ftyp':raise Conflict('motion asset integrity')
        return {'assetId':aid,'sha256':aid[:-4],'bytes':len(data),'base64':base64.b64encode(data).decode()}

    def source_asset(self,aid):
        # Select and open a pinned file under the catalog lock; stream outside it.
        try:
            with self.data_path('.incoming/'+aid).open('rb') as source:return source.read()
        except FileNotFoundError:pass
        handle=None
        with self.lock():
            index=self.indexes()
            for pid,entry in index['entries'].items():
                if aid not in entry['assetIds']:continue
                d=next(x['direction'] for x in self.read_motion(index,pid)['directions'] if x['assetId']==aid)
                handle=self.data_path(pid+'/directions/'+d+'.mp4').open('rb')
                break
        if handle is None:raise FileNotFoundError(aid)
        with handle:return handle.read()

    def put_asset(self,aid,data):
        if not self.modern():
            with self.lock():
                if not self.modern():return super().put_asset(aid,data)
        if (type(aid) is not str or not re.fullmatch(r'[0-9a-f]{64}\.mp4',aid) or len(data)<=12
            or data[4:8]!=b'ftyp' or hashlib.sha256(data).hexdigest()!=aid[:-4]):
            raise ValueError('motion asset invalid')
        p=self.data_path('.incoming/'+aid)
        with self.lock_at(self.lockfile('upload-'+aid[:-4])):
            if p.exists() and p.read_bytes()!=data:raise Conflict('motion asset collision')
            if not p.exists():self.write(p,data)
        return {'assetId':aid,'sha256':aid[:-4],'bytes':len(data)}

    def batch(self,request_id,input_hash,files,read_set):
        if not self.modern():
            with self.lock():
                if not self.modern():return super().batch(request_id,input_hash,files,read_set)
        if (type(request_id) is not str or not request_id or type(input_hash) is not str or not input_hash
            or type(files) is not list or len(files)!=1 or type(read_set) is not dict):
            raise ValueError('motion preset batch')
        item=files[0];key=item['path']
        self.path(key)
        pid=self.owner(key.removeprefix(self.namespace+'presets/').removesuffix('.json'))
        body=item['body'];directions=self.writes_for(pid,body)
        if (key not in read_set or read_set[key]!=item['expectedHash'] or
            set(item)!={'path','expectedHash','body'}):raise ValueError('motion preset batch basis')
        for path in read_set:self.path(path)
        payload_hash=digest({'files':files,'readSet':read_set})
        rp=self.receipt_path(request_id)
        def checked():
            if rp.exists():
                receipt=json.loads(rp.read_bytes())
                if receipt['inputHash']!=input_hash or receipt['payloadHash']!=payload_hash:raise Conflict('request reused')
                return receipt,None
            index=self.indexes()
            for path,expect in read_set.items():
                rel=path.removeprefix(self.namespace+'presets/').removesuffix('.json')
                found=index['entries'].get(rel)
                if (found['sha256'] if found is not None else None)!=expect:raise Conflict('motion read set changed')
            return None,index['entries'].get(pid)
        with self.lock_at(self.lockfile('owner-motion-'+pid.lower())):
            with self.lock():
                old,before=checked()
                if old is not None:return old
            token=digest([pid,request_id])
            stage=self.data_path('.locks/stage.motion.'+token)
            if stage.exists():shutil.rmtree(stage)
            stage.mkdir(mode=0o700)
            journal=self.data_path(self.JOURNAL)
            try:
                for row in directions:
                    raw=self.source_asset(row['assetId'])
                    if len(raw)!=row['bytes'] or hashlib.sha256(raw).hexdigest()!=row['sha256'] or raw[4:8]!=b'ftyp':
                        raise Conflict('motion uploaded asset changed')
                    self.write(stage/'directions'/(row['direction']+'.mp4'),raw)
                self.write(stage/'metadata.json',encoded(body))
                with self.lock():
                    old,now=checked()
                    if old is not None:return old
                    if before!=now:raise Conflict('motion preset changed while staging')
                    receipt={'requestId':request_id,'inputHash':input_hash,'payloadHash':payload_hash,
                             'status':'committed','hashes':{key:digest(body)},'resultMetadata':None}
                    self.write(journal,encoded({'presetId':pid,'before':before,'after':self.entry(body),'receipt':receipt}))
                    self.recover_motion()
                for aid in self.entry(body)['assetIds']:
                    # A published canonical path can serve any concurrent
                    # consumer of the now redundant content-addressed upload.
                    try:
                        with self.lock_at(self.lockfile('upload-'+aid[:-4])):
                            self.data_path('.incoming/'+aid).unlink(missing_ok=True)
                    except (OSError,OwnershipBusy):
                        pass # Committed data stays valid; scratch is private.
                return receipt
            finally:
                # A committed journal owns the stage; an abandoned preparation does not.
                if stage.exists() and not journal.exists():shutil.rmtree(stage,ignore_errors=True)
