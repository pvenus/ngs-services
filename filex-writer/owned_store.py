"""Opt-in NPC current-slot writer. Readers MUST take the inherited lock.
JSON, binary slots and manifests recover through one roll-forward journal.
No existing deployment selects this implementation automatically.
"""
import base64,copy,hashlib,json,os,re,shutil,stat,time
from datetime import datetime, timezone
from pathlib import Path
from contextlib import contextmanager
from npc_store import NPCStore,NPC_PREFIX,encoded,digest
from server import Store,Conflict
from ownership_plan import plan as ownership_plan
from npc_document import decode, ID, POSE_VIEW_KEY, FRAME_SET_KEY, ANIMATION_KEY
import native_pixel_direction as directional
from npc_planning_markdown import planning_projection,PLANNING,markdown_path

class OwnedNPCStore(NPCStore):
    def safe(self,relative):
        if not isinstance(relative,str) or not relative or relative.startswith('/') or any(x in ('','..','.') for x in relative.split('/')):raise ValueError('relative path')
        p=self.root
        for part in self.physical_relative(relative).split('/'):
            p=p/part
            if p.is_symlink():raise ValueError('symlink')
        return p
    @contextmanager
    def lock(self):
        with self.catalog_lock():
            self.recover_batch();self.recover_delete();self.recover_owned()
            yield
    def catalog_lock(self):
        return Store.lock(self)
    def manifests(self):
        out={}
        for p in self.root.glob('*/.owned-assets.json'):
            self.safe(p.relative_to(self.root).as_posix())
            out[p.parent.name]=json.loads(p.read_bytes())
        return out
    def asset_path(self,asset_id, *, slot_paths=None):
        if not isinstance(asset_id,str) or not re.fullmatch(r'[0-9a-f]{64}\.(png|jpg|webp|mp4)',asset_id):raise ValueError('asset id')
        if slot_paths is None:
            slot_paths=self.asset_slot_paths(self.manifests())
        if asset_id in slot_paths:return self.safe(slot_paths[asset_id])
        # Staged bytes are accepted only for publication validation. They are
        # excluded from snapshot/publication. Legacy source remains read-only
        # until an explicit migration cleanup separately authorizes removal.
        for prefix in ('.pending-assets/',) if self.catalog_path!='metadata.json' else ('.pending-assets/','assets/'):
            p=self.safe(prefix+asset_id)
            if p.exists():return p
        raise FileNotFoundError(asset_id)
    @staticmethod
    def asset_slot_paths(manifests):
        # Request-local index only: preserve first-owner/slot lookup semantics.
        # Never cache across snapshots, writes, restores or generation changes.
        paths={}
        for owner,manifest in manifests.items():
            for path,item in manifest['slots'].items():
                paths.setdefault(item['assetId'],owner+'/'+path)
        return paths
    def put_asset(self,asset_id,data):
        if not re.fullmatch(r'[0-9a-f]{64}\.(png|jpg|webp|mp4)',str(asset_id)) or hashlib.sha256(data).hexdigest()!=asset_id.split('.')[0]:raise ValueError('asset hash')
        with self.lock():
            p=self.safe('.pending-assets/'+asset_id)
            if p.exists() and p.read_bytes()!=data:raise Conflict('asset collision')
            if not p.exists():self.write(p,data)
            return {'assetId':asset_id,'sha256':asset_id.split('.')[0],'bytes':len(data),'staged':True}
    def documents_unlocked(self,owner=None):
        # The public catalog and each indexed owner's metadata are the
        # authority for the aggregate NPC document. I2V and SpriteSheet have
        # independent readers and must not enter this snapshot or its CAS hash.
        def read(rel):
            value=json.loads(self.path(NPC_PREFIX+rel).read_bytes())
            if PLANNING.fullmatch(rel) and 'contentFormat' not in value and self.safe(markdown_path(rel)).exists():
                raise Conflict('NPC_PLANNING_UNBOUND_MARKDOWN')
            return planning_projection(rel,value,lambda key:self.safe(key).read_bytes())

        def keys(value,pattern,label):
            if (not isinstance(value,list) or
                any(not isinstance(key,str) or not pattern.fullmatch(key) for key in value) or len(set(value))!=len(value)):
                raise ValueError(label)
            return value

        try:catalog=read('metadata.json')
        except FileNotFoundError:return {}  # An uninitialized scope has an empty snapshot.
        if not isinstance(catalog,dict):raise ValueError('NPC_ORDER_INVALID')
        order=keys(catalog.get('characterOrder'),ID,'NPC_ORDER_INVALID')
        documents={'metadata.json':catalog}
        fields=(
            ('planningCategoryOrder','planning',ID),
            ('poseViewKeys','pose-views',POSE_VIEW_KEY),
            ('animationSlotKeys','animations',ANIMATION_KEY),
            ('animationFrameSetKeys','animation-frames',FRAME_SET_KEY),
            ('animationExperimentKeys','animation-experiments',re.compile(r'eight-up-run-4x2(?:-matched-reference)?')),
        )
        # Native V2V manifests predate per-owner indexes. Keep those exact
        # namespaces for existing CAS/ownership users without a recursive walk.
        legacy_patterns=(
            'animation-sequences/*/*/*.json','animation-alpha/*/*/*.json',
            'animation-processed/*/*.json','animation-processed-directions/*/*/*.json',
        )
        for npc in order if owner is None else ([owner] if owner in order else []):
            prefix=npc+'/'
            meta=read(prefix+'metadata.json')
            if not isinstance(meta,dict) or meta.get('id')!=npc:raise ValueError('NPC_FILE_ID_MISMATCH')
            documents[prefix+'metadata.json']=meta
            design=self.safe(prefix+'design/metadata.json')
            if design.is_file():
                from npc_design_manifest import LIMIT
                if design.stat().st_size>LIMIT:raise ValueError('NPC_DESIGN_MANIFEST_SIZE')
                documents[prefix+'design/metadata.json']=json.loads(design.read_bytes())
            for field,folder,pattern in fields:
                for key in keys(meta.get(field,[]),pattern,field):
                    rel=f'{prefix}{folder}/{key}.json'
                    documents[rel]=read(rel)
            npc_folder=self.safe(npc)
            for pattern in legacy_patterns:
                for path in sorted(npc_folder.glob(pattern)):
                    rel=path.relative_to(self.root).as_posix()
                    if not any(part.startswith('.') for part in rel.split('/')):
                        documents[rel]=read(rel)
            groups=meta.get('animationItems',{})
            if not isinstance(groups,dict):raise ValueError('NPC_ANIMATION_ITEMS_INVALID')
            for item,info in groups.items():
                base=f'{prefix}animation-items/{item}/'
                rel=base+'metadata.json'
                documents[rel]=read(rel)
                directions=info.get('directions') if isinstance(info,dict) else None
                if not isinstance(directions,dict):raise ValueError('NPC_ANIMATION_ITEM_DIRECTIONS_INVALID')
                for direction in directions:
                    rel=base+f'raw/{direction}.json'
                    documents[rel]=read(rel)
        return documents
    def documents_snapshot_unlocked(self):
        documents=self.documents_unlocked()
        hashes={k:digest(v) for k,v in documents.items()}
        version=digest(hashes)
        return {'sourceVersion':version,'manifestHash':version,'documents':documents,
                'hashes':hashes,'hashMode':'canonical-json'}
    def documents_snapshot(self):
        with self.lock():return self.documents_snapshot_unlocked()
    def snapshot_unlocked(self):
        snapshot=self.documents_snapshot_unlocked()
        documents=snapshot['documents'];refs=set();manifests=self.manifests()
        for owner in documents.get('metadata.json',{}).get('characterOrder',[]):
            if owner in manifests:refs.update(x['assetId']for x in manifests[owner]['slots'].values())
            else:refs.update(re.findall(r'[0-9a-f]{64}\.(?:png|jpg|webp|mp4)',encoded({k:v for k,v in documents.items()if k.startswith(owner+'/')}).decode()))
        assets=[];slot_paths=self.asset_slot_paths(manifests)
        for aid in sorted(refs):
            b=self.asset_path(aid,slot_paths=slot_paths).read_bytes()
            if hashlib.sha256(b).hexdigest()!=aid.split('.')[0]:raise Conflict('asset integrity')
            assets.append({'assetId':aid,'sha256':aid.split('.')[0],'size':len(b),'mimeType':{'png':'image/png','jpg':'image/jpeg','webp':'image/webp','mp4':'video/mp4'}[aid.split('.')[-1]]})
        return {**snapshot,'assets':assets}
    def recover_owned(self):
        journal=self.safe('.owned-tx.json')
        if not journal.exists():return
        tx=json.loads(journal.read_bytes());stage=self.safe('.owned-stage')
        # Verify the complete staged set BEFORE the first write or deletion.
        for i,item in enumerate(tx['writes']):
            staged=stage/str(i)
            if not staged.exists() and item.get('publishByRename'):
                staged=self.safe(item['path']) # A previous attempt already renamed it.
            if hashlib.sha256(staged.read_bytes()).hexdigest()!=item['sha256']:raise Conflict('staged bytes corrupt')
        receipt=tx['receipt']
        if receipt is None:
            if tx['requestId'] is not None or tx['removes']:raise Conflict('invalid current-write journal')
        if tx.get('move') is not None:
            if receipt.get('npcDesignVariantDeleteBinding'):
                from npc_design_store import recover_design_variant_move
                recover_design_variant_move(self,tx)
            elif receipt.get('npcAnimationDeleteBinding'):
                from workflow_native_media import recover_named_animation_move
                recover_named_animation_move(self,tx)
            else:self.recover_owner_folder_move(tx)
        if receipt is not None and receipt.get('backupId'):
            self.verified_backup(receipt['backupId'])
        for i,item in enumerate(tx['writes']):
            p=self.safe(item['path']);actual=hashlib.sha256(p.read_bytes()).hexdigest()if p.exists()else None
            if actual==item['sha256']:continue
            if actual!=item['before']:raise Conflict('concurrent file change')
            if item.get('publishByRename'):
                self.publish_prepared_file(stage/str(i),p)
            else:
                self.write(p,(stage/str(i)).read_bytes())
        for item in tx['removes']:
            p=self.safe(item['path'])
            if p.exists():
                if hashlib.sha256(p.read_bytes()).hexdigest()!=item['sha256']:raise Conflict('concurrent removal change')
                p.unlink()
            fd=os.open(p.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
        # Receipts become visible only after all bytes and documents committed.
        if receipt is not None:self.write(self.receipt_path(tx['requestId']),encoded(receipt))
        journal.unlink()
        if tx.get('move') is not None or tx['removes'] or any(item.get('publishByRename') for item in tx['writes']):
            # The committed receipt was durable before journal removal; never
            # discard stage bytes ahead of the removal becoming durable.
            fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
        shutil.rmtree(stage)
    def publish_prepared_file(self,source,target):
        target.parent.mkdir(parents=True,exist_ok=True)
        os.replace(source,target)
        # Persist both sides of the rename and any newly created ancestors.
        folders={source.parent}
        current=target.parent
        while current!=self.root:
            folders.add(current)
            current=current.parent
        for folder in sorted(folders,key=lambda p:len(p.parts),reverse=True)+[self.root]:
            fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)

    @contextmanager
    def stage_owner_payload(self,owner,assets):
        yield

    def prepared_owned_entry(self,rel,data):
        return None

    def commit_owned(self,request_id,receipt,writes,removes=(),*,move=None):
        # Called only under writer lock. This private method is not an RPC.
        # Receiptless current writes retain the same integrity journal but cannot remove files.
        if (receipt is None) != (request_id is None) or (receipt is None and removes) or (move is not None and (receipt is None or removes)):
            raise ValueError('invalid current-write transaction')
        stage=self.safe('.owned-stage')
        if stage.exists():shutil.rmtree(stage) # no journal means never committed
        stage.mkdir();entries=[]
        for rel,b in sorted(writes.items()):
            p=self.safe(rel);prepared=self.prepared_owned_entry(rel,b)
            before=p.read_bytes()if p.exists()else None
            if before==b:continue # unchanged current assets are not rewritten or versioned
            before_hash=hashlib.sha256(before).hexdigest() if before is not None else None
            if prepared is not None and prepared[0].is_file():
                source,sha=prepared
                # The complete source was already fsynced under the owner lock.
                # Move it into the journal before publishing that journal.
                os.replace(source,stage/str(len(entries)))
                entries.append({'path':rel,'before':before_hash,'sha256':sha,'publishByRename':True})
                continue
            i=len(entries);self.write(stage/str(i),b)
            entries.append({'path':rel,'before':before_hash,'sha256':hashlib.sha256(b).hexdigest()})
        removal=[]
        for rel in sorted(set(removes)-set(writes)):
            p=self.safe(rel)
            if p.exists():removal.append({'path':rel,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
        if any(item.get('publishByRename') for item in entries):
            fd=os.open(stage,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
        self.write(self.safe('.owned-tx.json'),encoded({'requestId':request_id,'receipt':receipt,'writes':entries,'removes':removal,**({'move':move} if move is not None else {})}))
        self.recover_owned();return receipt
    def batch(self,request_id,input_hash,files,read_set):
        if not request_id or not input_hash or not files or not isinstance(read_set,dict):raise ValueError('batch contract')
        payload_hash=digest({'files':files,'readSet':read_set})
        with self.lock():
            rp=self.receipt_path(request_id)
            if rp.exists():
                r=json.loads(rp.read_bytes())
                if r['inputHash']!=input_hash or r['payloadHash']!=payload_hash:raise Conflict('request reused')
                return r
            before=self.snapshot_unlocked();after=copy.deepcopy(before['documents']);writes={};keys=set()
            directional_canvas=None
            for key,expected in read_set.items():
                self.path(key);rel=key.removeprefix(NPC_PREFIX)
                if before['hashes'].get(rel)!=expected:raise Conflict('read set changed')
            for item in files:
                key=item['path'];self.path(key)
                if key in keys or key not in read_set or item['expectedHash']!=read_set[key] or not isinstance(item['body'],dict):raise ValueError('batch contract')
                rel=key.removeprefix(NPC_PREFIX);owner,_,target=rel.partition('/')
                body=item['body']
                if target=='design/metadata.json':raise ValueError('NPC design requires the exact workflow route')
                if target.startswith('animation-items/') or rel.endswith('/metadata.json') and body.get('animationItems')!=before['documents'].get(rel,{}).get('animationItems'):
                    raise ValueError('named animations require the exact workflow route')
                if PLANNING.fullmatch(rel) and (self.safe(markdown_path(rel)).exists() or
                   'contentFormat' in body or 'contentSha256' in body):
                    raise Conflict('NPC_PLANNING_MARKDOWN_WORKFLOW_REQUIRED')
                if body.get('schemaVersion')==directional.WORKFLOW_SCHEMA:
                    raise ValueError('workflow frames require their exact owner route')
                if target.startswith(directional.NAMESPACE):
                    guard=getattr(getattr(self,'_local',None),'publication',None)
                    directional.require(len(files)==1 and guard and
                        (owner,request_id,body.get('requestId'),body.get('generationId'))==
                        (guard['npcId'],guard.get('stageRequestId'),guard.get('stageRequestId'),guard['generationId']),
                        'guarded single stage')
                    directional.validate_basis(owner,target,body,before['documents'],digest)
                    directional_canvas=(owner,'assets/'+target.removesuffix('.json')+'/',body['canvas'])
                elif body.get('schemaVersion')==directional.SCHEMA:
                    raise ValueError('direction pixel scope')
                keys.add(key);after[rel]=body;writes[rel]=encoded(body)
            owners={k.removeprefix(NPC_PREFIX).split('/')[0]for k in keys if k!=NPC_PREFIX+'metadata.json'};removes=[]
            for owner in owners:
                docs={k[len(owner)+1:]:v for k,v in after.items()if k.startswith(owner+'/')}
                manifest=ownership_plan(owner,docs)
                # Fetch ALL required bytes before touching existing stable slots.
                for slot,item in manifest['slots'].items():
                    b=self.asset_path(item['assetId']).read_bytes()
                    if hashlib.sha256(b).hexdigest()!=item['sha256']:raise Conflict('asset integrity')
                    if directional_canvas and owner==directional_canvas[0] and slot.startswith(directional_canvas[1]):
                        directional.validate_png_canvas(b,directional_canvas[2])
                    writes[owner+'/'+slot]=b
                    if self.safe('.pending-assets/'+item['assetId']).exists():removes.append('.pending-assets/'+item['assetId'])
                previous=self.manifests().get(owner,{'slots':{}})
                removes.extend(owner+'/'+slot for slot in previous['slots']if slot not in manifest['slots'])
                writes[owner+'/.owned-assets.json']=encoded(manifest)
            receipt={'requestId':request_id,'inputHash':input_hash,'payloadHash':payload_hash,'status':'committed','hashes':{i['path']:digest(i['body'])for i in files},'resultMetadata':next((i['body'].get('_pdsCurrent')for i in files if i['path']==NPC_PREFIX+'metadata.json'),None)}
            return self.commit_owned(request_id,receipt,writes,removes)
    def owner_files(self,owner):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',str(owner)):raise ValueError('owner')
        return self.scoped_owner_files(self.safe(owner),owner)
    def scoped_owner_files(self,root,owner,*,single_volume=False):
        out={}
        if not root.exists():return out
        if single_volume:
            import stat
            root_stat=root.stat(follow_symlinks=False)
            if not stat.S_ISDIR(root_stat.st_mode) or root_stat.st_dev!=self.root.stat().st_dev:
                raise Conflict('owner folder type')
        for p in sorted(root.rglob('*')):
            self.safe(p.relative_to(self.root).as_posix())
            if single_volume:
                st=p.stat(follow_symlinks=False)
                if st.st_dev!=root_stat.st_dev or not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode) and st.st_nlink==1):
                    raise Conflict('owner folder entry type')
            if p.is_file():out[owner+'/'+p.relative_to(root).as_posix()]=p.read_bytes()
        return out
    def recover_owner_folder_move(self,tx):
        # Private legacy-compatible owner journal, never callable as a generic
        # arbitrary-path RPC. Catalog and generation writes follow the move;
        # every lock user runs this recovery before observing the canonical tree.
        from single_target_delete import SingleTargetDelete
        receipt=tx['receipt'];command=tx['move'];owner=receipt['deletedCharacter']
        expected={'operationId':receipt['requestId'],'target':{'root':NPC_PREFIX.rstrip('/'),'path':owner,'kind':'directory'}}
        if command!=expected or tx['removes'] or tx['requestId']!=command['operationId'] or not receipt.get('workflowDeleteBindingHash'):
            raise Conflict('owner folder journal binding')
        stamp=self.receipt_archive_version(receipt)
        manifest,_=self.verified_restorable_backup(receipt['backupId'],prepared_owner=owner if stamp else None)
        if manifest['characterId']!=owner or digest(manifest)!=receipt['backupManifestHash']:
            raise Conflict('owner folder backup changed')
        wanted={path:sha for path,sha in manifest['files'].items() if path!='metadata.json'}
        def verified(root):
            return {path:hashlib.sha256(value).hexdigest() for path,value in
                    self.scoped_owner_files(root,owner,single_volume=True).items()}==wanted
        original=self.safe(owner)
        if original.exists() and not verified(original):
            raise Conflict('owner folder changed before quarantine')
        archive=SingleTargetDelete(self,NPC_PREFIX.rstrip('/'),archive='.versions',slot=stamp) if stamp else SingleTargetDelete(self,NPC_PREFIX.rstrip('/'))
        applied=archive.remove_locked(command)
        if applied['recoveryId']!=receipt['storageRecoveryId'] or not verified(self.archived_owner_path(receipt)):
            raise Conflict('owner folder quarantine unverified')

    def archive_version_dir(self,stamp):
        from single_target_delete import STAMP
        if type(stamp) is not str or not STAMP.fullmatch(stamp):raise ValueError('NPC archive version')
        return self.safe('.versions/'+stamp)

    def reserve_archive_version(self,ms=None):
        base=self.safe('.versions')
        base.mkdir(mode=0o700,exist_ok=True)
        st=base.lstat()
        if st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)!=0o700 or not stat.S_ISDIR(st.st_mode):
            raise Conflict('NPC version directory permissions')
        now=time.time_ns()//1_000_000 if ms is None else ms
        for offset in range(1000):
            candidate=now+offset
            stamp=datetime.fromtimestamp(candidate//1000,timezone.utc).strftime('%Y%m%dT%H%M%S')+f'.{candidate%1000:03d}Z'
            try:self.archive_version_dir(stamp).mkdir(mode=0o700)
            except FileExistsError:continue
            return stamp
        raise Conflict('NPC version time collision')

    def archive_index_path(self,backup_id):
        if not re.fullmatch('[0-9a-f]{64}',str(backup_id)):raise ValueError('backup id')
        return self.safe('.versions/by-id/'+backup_id+'.json')

    def archive_reference(self,backup_id):
        marker=self.archive_index_path(backup_id)
        if not marker.exists():return None
        row=json.loads(marker.read_bytes())
        if (not isinstance(row,dict) or set(row)!={'version','backupId','manifestHash'}
            or row['backupId']!=backup_id or not re.fullmatch('[0-9a-f]{64}',str(row['manifestHash']))):
            raise Conflict('NPC version reference')
        self.archive_version_dir(row['version'])
        return row

    def receipt_archive_version(self,receipt):
        row=self.archive_reference(receipt['backupId'])
        stamp=receipt.get('archiveVersion')
        if row is None:
            if stamp is None:return None
            raise Conflict('NPC archive version receipt')
        if ((stamp is not None and stamp!=row['version'])
                or row['manifestHash']!=receipt.get('backupManifestHash')):
            raise Conflict('NPC archive version receipt')
        return row['version']

    def archived_owner_path(self,receipt):
        stamp=self.receipt_archive_version(receipt)
        recovery=receipt.get('storageRecoveryId')
        if not re.fullmatch('[0-9a-f]{64}',str(recovery)):raise Conflict('NPC archive recovery ID')
        return self.safe('.versions/'+stamp+'/target' if stamp else '.storage-quarantine/'+recovery+'/target')

    def verify_archived_move_record(self,receipt,owner):
        from contextlib import ExitStack
        from single_target_delete import DIRFD,open_dir,read_record
        stamp=self.receipt_archive_version(receipt)
        if stamp is None:return
        req=receipt['requestId'];root_scope=NPC_PREFIX.rstrip('/')
        expected=hashlib.sha256(json.dumps([root_scope,req],separators=(',',':')).encode()).hexdigest()
        if expected!=receipt['storageRecoveryId']:raise Conflict('NPC archive recovery ID mismatch')
        with ExitStack() as stack:
            root=os.open(self.root,DIRFD);stack.callback(os.close,root);dev=os.fstat(root).st_dev
            base=open_dir(stack,root,'.versions',dev,private=True)
            slot=open_dir(stack,base,stamp,dev,private=True)
            record=read_record(slot)
        if not record or (record.get('operationId'),record.get('target'),record.get('state'))!=(req,{'root':root_scope,'path':owner,'kind':'directory'},'moved'):
            raise Conflict('NPC archive move receipt mismatch')

    def verified_legacy_backup(self,backup_id):
        self.archive_index_path(backup_id) # Exact identifier only.
        base='.deleted/'+backup_id
        m=json.loads(self.safe(base+'/manifest.json').read_bytes());data={}
        for rel,h in m['files'].items():
            b=self.safe(base+'/files/'+rel).read_bytes()
            if hashlib.sha256(b).hexdigest()!=h:raise Conflict('backup integrity')
            data[rel]=b
        return m,data

    def verified_backup(self,backup_id,*,prepared_owner=None):
        row=self.archive_reference(backup_id)
        if row is None:return self.verified_legacy_backup(backup_id)
        slot='.versions/'+row['version']
        m=json.loads(self.safe(slot+'/manifest.json').read_bytes())
        owner=m.get('characterId')
        if (m.get('schemaVersion')!='npc-owned-backup.v1' or digest(m)!=row['manifestHash']
                or not isinstance(owner,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',owner)):
            raise Conflict('NPC archive manifest binding')
        source=self.safe(slot+'/target')
        if not source.exists() and prepared_owner==owner:
            source=self.safe(owner)
        if not source.is_dir():raise Conflict('NPC archive target missing')
        data=self.scoped_owner_files(source,owner,single_volume=True)
        data['metadata.json']=self.safe(slot+'/catalog.json').read_bytes()
        if {rel:hashlib.sha256(b).hexdigest() for rel,b in data.items()}!=m['files']:
            raise Conflict('NPC archive tree integrity')
        return m,data

    def verify_owner_closure(self,owner,files):
        """Verify declared current dependencies, not historic provenance/shared data."""
        docs={k[len(owner)+1:]:planning_projection(k,json.loads(v),files.__getitem__) for k,v in files.items() if k.startswith(owner+'/') and k.endswith('.json') and not any(x.startswith('.') for x in k.split('/'))}
        expected=ownership_plan(owner,docs)
        manifest_path=owner+'/.owned-assets.json'
        if manifest_path not in files or json.loads(files[manifest_path])!=expected:raise Conflict('owner closure manifest mismatch')
        for slot,item in expected['slots'].items():
            data=files.get(owner+'/'+slot)
            if data is None or hashlib.sha256(data).hexdigest()!=item['sha256']:raise Conflict('owner closure missing or corrupt asset')
        return {'slotCount':len(expected['slots']),'ownerManifestHash':digest(expected),'nonSlotReferences':expected['nonSlotReferences'],'scope':'declared-current-owner-dependencies'}
    def verified_restorable_backup(self,backup_id,*,prepared_owner=None):
        manifest,data=self.verified_backup(backup_id,prepared_owner=prepared_owner)
        owner=manifest.get('characterId')
        if manifest.get('schemaVersion')!='npc-owned-backup.v1':raise Conflict('backup not restorable owned schema')
        if not isinstance(owner,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',owner):raise Conflict('backup owner identity')
        if not {'metadata.json',owner+'/metadata.json'}<=set(data):raise Conflict('incomplete backup owner')
        if any(path!='metadata.json' and not path.startswith(owner+'/') for path in data):raise Conflict('backup outside owner scope')
        if json.loads(data[owner+'/metadata.json']).get('id')!=owner:raise Conflict('backup owner identity')
        self.verify_owner_closure(owner,data)
        return manifest,data
    def stage_owner_backup(self,request_id,owner,expected_source,*,single_volume=False):
        files=self.scoped_owner_files(self.safe(owner),owner,single_volume=True) if single_volume else self.owner_files(owner)
        closure=self.verify_owner_closure(owner,files)
        files['metadata.json']=self.safe('metadata.json').read_bytes()
        bid=hashlib.sha256(request_id.encode()).hexdigest()
        manifest={'schemaVersion':'npc-owned-backup.v1','characterId':owner,'sourceVersion':expected_source,'files':{k:hashlib.sha256(v).hexdigest() for k,v in files.items()}}
        if self.archive_reference(bid) is not None or self.safe('.deleted/'+bid+'/manifest.json').exists():
            prior,data=self.verified_restorable_backup(bid,prepared_owner=owner if single_volume else None)
            if prior!=manifest or data!=files:raise Conflict('staged backup changed')
        else:
            stamp=self.reserve_archive_version()
            slot='.versions/'+stamp
            self.write(self.safe(slot+'/catalog.json'),files['metadata.json'])
            if not single_volume:
                shutil.copytree(self.safe(owner),self.safe(slot+'/target'))
            self.write(self.safe(slot+'/manifest.json'),encoded(manifest))
            self.write(self.archive_index_path(bid),encoded({'version':stamp,'backupId':bid,'manifestHash':digest(manifest)}))
            self.verified_restorable_backup(bid,prepared_owner=owner if single_volume else None)
        return bid,manifest,files,closure
    def delete_character(self,request_id,input_hash,character_id,expected_source,metadata_after,*,move=None):
        payload_hash=digest([character_id,expected_source,metadata_after])
        with self.lock():
            rp=self.receipt_path(request_id)
            if rp.exists():
                r=json.loads(rp.read_bytes())
                if r['inputHash']!=input_hash or r['payloadHash']!=payload_hash:raise Conflict('request reused')
                return r
            # The catalog CAS uses the metadata digest; scoped backup verifies the target data.
            s=self.documents_snapshot_unlocked() if move is not None else self.snapshot_unlocked()
            if s['sourceVersion']!=expected_source:raise Conflict('stale delete')
            old=s['documents']['metadata.json'];expected=copy.deepcopy(old)
            if character_id not in old['characterOrder']:raise ValueError('unknown owner')
            if character_id not in self.manifests():raise ValueError('ownership migration required')
            expected['characterOrder']=[x for x in old['characterOrder']if x!=character_id];expected['generationEpoch']=request_id
            check=copy.deepcopy(metadata_after);check['_pdsCurrent']=expected.get('_pdsCurrent');expected.setdefault('_pdsCurrent',None)
            if check!=expected:raise ValueError('delete metadata contract')
            checkdocs={k:v for k,v in s['documents'].items()if not k.startswith(character_id+'/')};checkdocs['metadata.json']=metadata_after
            self.check_document_hash(checkdocs)
            backup_id,manifest,files,closure=(self.stage_owner_backup(request_id,character_id,expected_source,single_volume=True)
                                          if move is not None else self.stage_owner_backup(request_id,character_id,expected_source))
            receipt={'requestId':request_id,'inputHash':input_hash,'payloadHash':payload_hash,'status':'committed','backupVerified':True,'backupId':backup_id,'backupManifestHash':digest(manifest),'backupFileCount':len(files),'deletedCharacter':character_id,'resultMetadata':metadata_after.get('_pdsCurrent'),'ownerManifestHash':digest(self.manifests()[character_id]),'dependencyClosure':closure}
            if move is not None:
                storage_id=hashlib.sha256(json.dumps([NPC_PREFIX.rstrip('/'),request_id],separators=(',',':')).encode()).hexdigest()
                row=self.archive_reference(backup_id)
                return self.commit_owned(request_id,{**receipt,'storageRecoveryId':storage_id,**({'archiveVersion':row['version']} if row else {})},
                                         {'metadata.json':encoded(metadata_after)},move=move)
            return self.commit_owned(request_id,receipt,{'metadata.json':encoded(metadata_after)},[k for k in files if k!='metadata.json'])
    def restore_character(self,request_id,input_hash,backup_id,expected_source,metadata_after):
        # Candidate endpoint deliberately NOT exposed until PDS CAS routing is integrated.
        payload_hash=digest([backup_id,expected_source,metadata_after])
        with self.lock():
            self.verified_restorable_backup(backup_id)
            rp=self.receipt_path(request_id)
            if rp.exists():
                r=json.loads(rp.read_bytes())
                if r['inputHash']!=input_hash or r['payloadHash']!=payload_hash:raise Conflict('request reused')
                return r
            s=self.snapshot_unlocked()
            if s['sourceVersion']!=expected_source:raise Conflict('stale restore')
            m,files=self.verified_restorable_backup(backup_id);owner=m['characterId'];old=s['documents']['metadata.json']
            if owner in old['characterOrder'] or self.owner_files(owner):raise Conflict('restore owner exists')
            expected=copy.deepcopy(old);expected['characterOrder']=[*old['characterOrder'],owner];expected['generationEpoch']=request_id
            check=copy.deepcopy(metadata_after);check['_pdsCurrent']=expected.get('_pdsCurrent');expected.setdefault('_pdsCurrent',None)
            if check!=expected:raise ValueError('restore metadata contract')
            writes={k:v for k,v in files.items()if k!='metadata.json'};writes['metadata.json']=encoded(metadata_after)
            checkdocs=copy.deepcopy(s['documents'])
            checkdocs.update({k:planning_projection(k,json.loads(v),writes.__getitem__)for k,v in writes.items()if k.endswith('.json') and not any(x.startswith('.')for x in k.split('/'))})
            self.check_document_hash(checkdocs)
            receipt={'requestId':request_id,'inputHash':input_hash,'payloadHash':payload_hash,'status':'committed','restoredCharacter':owner,'backupId':backup_id,'backupVerified':True,'backupManifestHash':digest(m)}
            return self.commit_owned(request_id,receipt,writes)

    def check_document_hash(self,docs):
        expected=docs['metadata.json'].get('_pdsCurrent',{}).get('documentHash')
        value=decode(docs);value.pop('_pdsCurrent',None)
        if expected is not None and digest(value)!=expected:raise Conflict('document hash')
