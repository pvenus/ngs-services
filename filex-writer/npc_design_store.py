"""Atomic original/create, image variation and direct center-portrait publication."""
from base64 import b64decode,b64encode
from datetime import datetime,timezone
from hashlib import sha256
import json
import secrets
import struct
import zlib
from npc_design_manifest import OFFICIAL,NPC,SHA,LIMIT,PORTRAIT,check,design_manifest,exact,match,name,pin,slot
from npc_store import encoded,digest
from npc_document import decode
from ownership_plan import plan
from media_validation import _png,png
from prop_package_contract import prop_id,MAX_REVISION
from prop_package_store import PropPackageStore
from server import Conflict

BASE='/v1/workflow/npc-design'
MAX=8*1024*1024
MAX_BODY=4*((MAX+2)//3)+128*1024
DIRECT_KINDS=('portrait','representative')


def slug(oid):return oid.rsplit('.',1)[1]
def owner_for(oid):return 'npc.design-'+slug(oid)
def portrait_key(oid):return 'design-'+slug(oid)[:40]
def result_ref(b):
    return 'binari/npcs/'+b['npcId']+('/assets/portraits/'+portrait_key(b['officialRequestId'])+'/image.png'
                                     if b['kind']=='portrait' else '/assets/portraits/representative/portrait.png' if b['kind']=='representative' else '/design/metadata.json')

def valid_source(source,kind):
    if kind=='representative':
        return exact(source,('id','sha256')) and match(source['id'],r'named-portrait/design-[a-f0-9]{40}') and match(source['sha256'],SHA)
    return (kind in ('variant','portrait') and pin(source) and source['id']!='original' or
            kind=='portrait' and exact(source,('id','sha256')) and match(source['sha256'],SHA) and match(source['id'],PORTRAIT))

PROP_PIN=('propId','revision','sha256','imageSha256')

def validate(b):
    fields=('officialRequestId','taskId','kind','npcId','source','name')
    if type(b)is dict and b.get('kind')=='variant' and 'propReference' in b:
        fields+=('propReference',)
        ref=b['propReference']
        check(exact(ref,PROP_PIN) and prop_id(ref['propId']) and type(ref['revision']) is int and
              1<=ref['revision']<=MAX_REVISION and all(match(ref[k],SHA) for k in ('sha256','imageSha256')))
    check(exact(b,fields) and match(b['officialRequestId'],OFFICIAL) and
          match(b['taskId'],r'workflow\.task\.[a-f0-9]{64}') and b['taskId']=='workflow.task.'+digest([b['officialRequestId'],'npc_design_generate']) and
          match(b['npcId'],NPC) and name(b['name']) and (b['kind']=='original' and b['npcId']==owner_for(b['officialRequestId']) and b['source'] is None
              or valid_source(b['source'],b['kind'])))

def pixels(a,cutout=False):
    check(exact(a,('sha256','base64')) and match(a['sha256'],SHA) and
          type(a['base64'])is str and 0<len(a['base64'])<=4*((MAX+2)//3))
    raw=b64decode(a['base64'],validate=True)
    check(0<len(raw)<=MAX and sha256(raw).hexdigest()==a['sha256'])
    try:
        if not cutout:
            png(raw);return raw
        w,h,depth,color,_,scan=_png(raw,with_scanlines=True)
        check(depth==8 and color==6)
        opaque=transparent=False;prev=bytearray(w);stride=4*w+1
        for y in range(h):
            offset=y*stride;f=scan[offset];row=bytearray(w)
            for x in range(w):
                left=row[x-1] if x else 0;up=prev[x];diag=prev[x-1] if x else 0
                v=scan[offset+4+4*x]
                if f==1:v+=left
                elif f==2:v+=up
                elif f==3:v+=(left+up)//2
                elif f==4:
                    p=left+up-diag;dl,du,dd=abs(p-left),abs(p-up),abs(p-diag)
                    v+=left if dl<=du and dl<=dd else up if du<=dd else diag
                row[x]=v&255
                opaque|=row[x]>0;transparent|=row[x]==0
                if opaque and transparent:return raw
            prev=row
    except (ArithmeticError,IndexError,struct.error,zlib.error,UnboundLocalError) as exc:
        raise ValueError('NPC_DESIGN_PNG') from exc
    raise ValueError('NPC_DESIGN_CUTOUT_ALPHA')

def _rgba_rows(data):
    w, h, depth, color, _, scan = _png(data, with_scanlines=True)
    check(depth == 8 and color == 6 and w <= 4096 and h <= 4096 and w*h <= 8388608)
    stride = w*4
    prev = bytes(stride)
    for y in range(h):
        offset = (stride+1)*y
        f = scan[offset]
        row = bytearray(scan[offset+1:offset+1+stride])
        if f:
            for x in range(stride):
                a = row[x-4] if x >= 4 else 0
                b = prev[x]
                c = prev[x-4] if x >= 4 else 0
                if f == 1:
                    v = a
                elif f == 2:
                    v = b
                elif f == 3:
                    v = (a+b)//2
                else:
                    p = a+b-c
                    da, db, dc = abs(p-a), abs(p-b), abs(p-c)
                    v = a if da <= db and da <= dc else b if db <= dc else c
                row[x] = (row[x]+v)&255
        prev = bytes(row)
        yield prev


def _verify_original_frame(raw, framed, original_dimensions, output_dimensions):
    """Allow previously rendered matte inputs to close at their original size."""
    if raw[25] != 6:
        check(output_dimensions == original_dimensions)
        return
    w, h = original_dimensions
    rows = list(_rgba_rows(raw))
    left, top, right, bottom, clear = w, h, 0, 0, False
    for y, row in enumerate(rows):
        alpha = row[3::4]
        clear |= 0 in alpha
        visible = alpha.strip(b'\x00')
        if visible:
            lx = len(alpha)-len(alpha.lstrip(b'\x00'))
            rx = len(alpha.rstrip(b'\x00'))
            left, right = min(left,lx), max(right,rx)
            top, bottom = min(top,y), y+1
    if not clear:
        check(output_dimensions == original_dimensions)
        return
    check(right > left and bottom > top)
    ww, hh = right-left, bottom-top
    mx, my = (ww+17)//18, (hh+17)//18
    check(output_dimensions == (ww+2*mx,hh+2*my))
    blank = bytes((ww+2*mx)*4)
    side = bytes(mx*4)
    for y, row in enumerate(_rgba_rows(framed)):
        expected = blank if y < my or y >= my+hh else side + rows[top+y-my][left*4:right*4] + side
        check(row == expected)


def legacy_design(store,npc,meta):
    row=meta.get('portraitSets',{}).get('representative',{})
    aid=row.get('portraitAssetId');rid=row.get('requestId')
    if not (match(aid,r'[a-f0-9]{64}[.]png') and isinstance(rid,str) and 1<=len(rid)<=150 and
            any(p.get('assetId')==aid for p in meta.get('portraits',[]))):
        raise FileNotFoundError('NPC_DESIGN_SOURCE_UNAVAILABLE')
    path=store.safe(npc+'/assets/portraits/representative/portrait.png')
    check(0<path.stat().st_size<=MAX)
    raw=path.read_bytes();h=aid[:-4]
    if sha256(raw).hexdigest()!=h:raise Conflict('NPC_DESIGN_LEGACY_SOURCE_CHANGED')
    pixels({'sha256':h,'base64':b64encode(raw).decode('ascii')},True)
    item='cutout-'+digest(['legacy-representative-cutout',npc,h])
    original={'id':'original','sha256':h,'name':'기존 대표 포트레이트 원본'}
    cutout={'id':item,'sha256':h,'name':'기존 대표 포트레이트 · 누끼','source':{'id':'original','sha256':h},'locked':True}
    manifest={'npcId':npc,'original':original,'variants':[cutout],
              'legacy':{'representativeRequestId':rid,'assetId':aid,'sha256':h}}
    return manifest,{npc+'/'+slot('original'):raw,npc+'/'+slot(item):raw}


def read_source(store,b,docs,state):
    npc=b['npcId']; prefix=npc+'/'
    store.require_no_cleanup(state)
    if state['state']!='active' or state['npcId']!=npc or prefix+'metadata.json' not in docs:
        raise Conflict('NPC_DESIGN_OWNER_UNAVAILABLE')
    manifest=docs.get(prefix+'design/metadata.json');virtual={}
    source=b['source'];item=source['id']
    if b['kind'] in ('portrait','representative') and match(item,PORTRAIT):
        # Use the same canonical slots as the public center-portrait picker.
        # Do not accept a free path, a directional/postprocessed lane, or another owner's bytes.
        meta=docs[prefix+'metadata.json']
        if item.startswith('named-portrait/'):
            key=item.split('/')[1]
            asset=meta.get('namedPortraits',{}).get(key,{}).get('assetId')
            relative='assets/portraits/'+key+'/image.png'
        else:
            key=item.split('/')[1]
            asset=meta.get('portraitSets',{}).get(key,{}).get('portraitAssetId')
            relative='assets/portraits/'+key+'/portrait.png'
        h=source['sha256']
        owned=store.manifests().get(npc,{}).get('slots',{}).get(relative)
        if asset!=h+'.png' or owned!={'assetId':asset,'sha256':h}:
            raise Conflict('NPC_DESIGN_SOURCE_CHANGED')
        path=store.safe(prefix+relative)
        check(0<path.stat().st_size<=MAX)
        raw=path.read_bytes()
        if sha256(raw).hexdigest()!=h:raise Conflict('NPC_DESIGN_SOURCE_CHANGED')
        png(raw)
        return raw,manifest,virtual
    if manifest is None:manifest,virtual=legacy_design(store,npc,docs[prefix+'metadata.json'])
    rows=design_manifest(npc,manifest)
    if not any(r['id']==source['id'] and r['sha256']==source['sha256'] for r in rows):
        raise Conflict('NPC_DESIGN_SOURCE_CHANGED')
    relative=prefix+slot(source['id'])
    if relative in virtual:raw=virtual[relative]
    else:
        path=store.safe(relative)
        check(0<path.stat().st_size<=MAX)
        raw=path.read_bytes()
    if sha256(raw).hexdigest()!=source['sha256']:raise Conflict('NPC_DESIGN_SOURCE_CHANGED')
    return raw,manifest,virtual

def read_prop_reference(store,ref):
    # Resolve only a published, exact prop variant, never a path from the caller.
    # Read only during rendering; a later prop deletion cannot break committed NPCs.
    root=store.root.parent/'props'
    if not root.exists():raise FileNotFoundError('NPC_DESIGN_PROP_REFERENCE_MISSING')
    props=PropPackageStore(root)
    pin={k:ref[k] for k in ('propId','revision','sha256')}
    with props._item_lock(pin['propId']):
        manifest=props.release_locked(pin,props.head_locked(pin['propId']))
        detail=manifest['media']['detail']
        if ('sourceProp' not in manifest or detail['mediaType']!='image/png' or
            detail['sha256']!=ref['imageSha256'] or detail['bytes']>MAX):
            raise Conflict('NPC_DESIGN_PROP_REFERENCE_CHANGED')
        raw=props.asset_locked(pin['propId'],manifest,detail['assetId'])
        png(raw)
    return {**ref,'base64':b64encode(raw).decode('ascii')}

def call(store,op,p):
    pub=op=='publish';fence=op=='reconcile'
    check(op in ('publish','read','result','reconcile') and exact(p,{'binding'}|({'artifact','claimStamp'} if pub else {'claimStamp'} if fence else set())|({'profile'} if pub and p.get('binding',{}).get('kind')=='original' else set())))
    b=p['binding'];validate(b)
    npc=b['npcId'];prefix=npc+'/';order_key='metadata.json';meta_key=prefix+'metadata.json'
    marker=prefix+'design/metadata.json'
    oid=b['officialRequestId'];claim=p.get('claimStamp')
    rid=b['taskId'];fence_path='.npc-design-fences/'+slug(oid)+'.json'
    result={'ok':True,'resultRef':result_ref(b)}
    if pub or fence:check(type(claim)is int and 0<claim<2**53)
    if pub:
        a=p['artifact'];check(exact(a,('image','cutout') if b['kind']=='original' else ('image',)))
        raw=pixels(a['image'],b['kind']=='variant');cutout=pixels(a['cutout'],True) if 'cutout' in a else None
        hashes={k:v['sha256'] for k,v in a.items()}
    with store.lock():
        store.require_no_migration()
        docs=store.documents_unlocked(npc)
        root=docs[order_key]
        try:state=store.state(npc)
        except FileNotFoundError:state=None
        try:prior=store.receipt(rid)
        except FileNotFoundError:prior=None
        if prior is not None:
            if prior.get('npcDesignBinding')!=b or not state or state['state']!='active' or state['generationId']!=prior.get('generationId'):
                raise Conflict('NPC_DESIGN_REPLAY_CHANGED')
            check(prior.get('status')=='committed' and prior.get('resultRef')==result['resultRef'])
            if pub and hashes!=prior.get('hashes'):raise Conflict('NPC_DESIGN_ALREADY_PUBLISHED')
            for rel,h in prior['paths'].items():
                path=store.safe(rel)
                check(0<path.stat().st_size<=MAX and sha256(path.read_bytes()).hexdigest()==h)
            if b['kind']=='portrait':
                row=docs.get(meta_key,{}).get('namedPortraits',{}).get(portrait_key(oid),{})
                check(row.get('assetId')==prior['hashes']['image']+'.png' and row.get('officialRequestId')==oid)
            elif b['kind']=='representative':
                meta=docs.get(meta_key,{})
                check(meta.get('portraitSets',{}).get('representative',{}).get('requestId')==rid and
                      meta.get('activePortraitId')==prior['hashes']['image']+'.png')
            else:
                rows=design_manifest(npc,docs[marker])
                check(all(any(prefix+slot(row['id'])==key and row['sha256']==h for row in rows) for key,h in prior['paths'].items()))
            if fence:return {'state':'published','resultRef':result['resultRef']}
            if op=='read':raise Conflict('NPC_DESIGN_ALREADY_PUBLISHED')
            return result
        if op=='result':raise FileNotFoundError('NPC_DESIGN_RECEIPT_UNAVAILABLE')
        fp=store.safe(fence_path)
        rejected=json.loads(fp.read_bytes())['claimStamp'] if fp.is_file() else 0
        if fence:
            if claim>rejected:store.write(fp,encoded({'claimStamp':claim}))
            return {'state':'absent_fenced'}
        if pub and claim<=rejected:raise Conflict('NPC_DESIGN_CLAIM_FENCED')
        if b['kind']=='original':
            if state is not None or npc in root['characterOrder'] or store.safe(npc).exists():
                raise Conflict('NPC_DESIGN_OWNER_EXISTS')
            source=None
        else:
            if state is None:raise FileNotFoundError('NPC_DESIGN_OWNER_UNAVAILABLE')
            source,package,virtual=read_source(store,b,docs,state)
        if op=='read':
            result={'source':None if source is None else {**b['source'],'base64':b64encode(source).decode('ascii')}}
            if 'propReference' in b:result['propReference']=read_prop_reference(store,b['propReference'])
            return result
        writes={};representative={};meta=docs.get(meta_key);row={'id':'original','name':b['name'],'sha256':hashes['image']}
        if b['kind']=='original':
            profile=p['profile']
            check(type(profile)is dict and profile.get('id')==npc and profile.get('name')==b['name'] and
                  profile.get('portraits')==[] and profile.get('activePortraitId') is None and profile.get('status')=='proposal')
            meta=profile
            state={'npcId':npc,'generationId':secrets.token_hex(24),'state':'active','leases':{},'finished':{},
                   'retiredRequestIds':[],'previousGenerationId':None}
            writes[store.state_path(npc)]=encoded(state)
            root={**root,'characterOrder':[*root['characterOrder'],npc],'generationEpoch':rid}
            locked={'id':'cutout-'+slug(oid),'sha256':hashes['cutout'],'name':'투명 기준본','locked':True,
                    'source':{'id':'original','sha256':hashes['image']}}
            package={'npcId':npc,'original':row,'variants':[locked]}
            media={prefix+slot('original'):raw,prefix+slot(locked['id']):cutout}
        else:
            if b['kind']=='variant':
                row={**row,'id':'variant-'+slug(oid),'source':b['source']}
                package={**package,'variants':[*package['variants'],row]}
                media={prefix+slot(row['id']):raw}
            elif b['kind']=='portrait':
                key=portrait_key(oid);rows=meta.get('namedPortraits',{})
                check(key not in rows)
                meta={**meta,'namedPortraits':{**rows,key:{'name':b['name'],'assetId':hashes['image']+'.png','officialRequestId':oid}}}
                media={prefix+'assets/portraits/'+key+'/image.png':raw}
            else:
                sets=meta.get('portraitSets',{});aid=b['source']['sha256']+'.png'
                if 'representative' in sets or meta.get('activePortraitId') is not None:
                    raise Conflict('NPC_DESIGN_REPRESENTATIVE_ALREADY_SELECTED')
                check(raw==source and hashes['image']==b['source']['sha256'])
                chosen=meta['namedPortraits'][b['source']['id'].split('/')[1]]
                inventory=[r for r in meta.get('portraits',[]) if r.get('assetId')!=aid]
                meta={**meta,'portraitSets':{**sets,'representative':{'portraitAssetId':aid,'requestId':rid}},
                      'portraits':[*inventory,{'assetId':aid,'label':chosen['name'],'sourceRef':rid}],'activePortraitId':aid}
                media={prefix+'assets/portraits/representative/portrait.png':raw}
        if b['kind']!='original':media={**virtual,**media}
        if any(store.safe(k).exists() for k in media):raise Conflict('NPC_DESIGN_SLOT_EXISTS')
        before={k.removeprefix(prefix):v for k,v in docs.items() if k.startswith(prefix)}
        if b['kind']!='original' and store.manifests().get(npc)!=plan(npc,before):
            raise Conflict('NPC_DESIGN_OWNER_CHANGED')
        docs[meta_key]=meta
        if package is not None:
            docs[marker]=package
            design_manifest(npc,package)
            check(len(encoded(package))<=LIMIT)
        manifest=plan(npc,{k.removeprefix(prefix):v for k,v in docs.items() if k.startswith(prefix)})
        if b['kind'] in ('original','portrait','representative'):
            all_docs=store.documents_unlocked()
            document=decode({**all_docs,**docs,order_key:root});document.pop('_pdsCurrent',None)
            root={**root,'_pdsCurrent':{'revision':root.get('_pdsCurrent',{}).get('revision',0)+1,
                  'savedAt':datetime.now(timezone.utc).isoformat(),'note':'NPC design image publish',
                  'operationHash':digest([b,hashes]),'documentHash':digest(document)}}
            writes.update({meta_key:encoded(meta),order_key:encoded(root)})
        writes.update({**media,**representative})
        if package is not None and (b['kind'] in ('original','variant') or virtual):
            writes[marker]=encoded(package)
        writes[prefix+'.owned-assets.json']=encoded(manifest)
        receipt={**result,'requestId':rid,'status':'committed','npcDesignBinding':b,'hashes':hashes,
                 'generationId':state['generationId'],'paths':{k:sha256(v).hexdigest() for k,v in media.items()}}
        store.commit_owned(rid,receipt,writes)
        return result


def migrate_legacy(store,p):
    """Scoped operator import. Pinned bytes may only come from this owner's existing representative."""
    check(exact(p,('entries','apply')) and type(p['apply'])is bool and type(p['entries'])is list and 1<=len(p['entries'])<=128)
    entries=p['entries']
    check(all(exact(item,('npcId','representativeRequestId','sha256')) and match(item['npcId'],NPC) and
              type(item['representativeRequestId'])is str and 1<=len(item['representativeRequestId'])<=150 and
              match(item['sha256'],SHA) for item in entries))
    check(len({item['npcId'] for item in entries})==len(entries))
    with store.lock():
        store.require_no_migration()
        result=[];ready=[]
        for item in entries:
            owner=item['npcId'];prefix=owner+'/';marker=prefix+'design/metadata.json'
            state=store.state(owner);store.require_no_cleanup(state)
            if state['state']!='active' or state['npcId']!=owner:raise Conflict('NPC_DESIGN_OWNER_UNAVAILABLE')
            docs=store.documents_unlocked(owner);meta=docs[prefix+'metadata.json']
            old=meta.get('portraitSets',{}).get('representative',{})
            if old.get('requestId')!=item['representativeRequestId'] or old.get('portraitAssetId')!=item['sha256']+'.png':
                raise Conflict('NPC_DESIGN_LEGACY_SOURCE_CHANGED')
            if marker in docs:
                design_manifest(owner,docs[marker])
                result.append({'npcId':owner,'status':'preserved'})
                continue
            package,media=legacy_design(store,owner,meta)
            before={k.removeprefix(prefix):v for k,v in docs.items() if k.startswith(prefix)}
            if store.manifests().get(owner)!=plan(owner,before) or any(store.safe(k).exists() for k in media):
                raise Conflict('NPC_DESIGN_OWNER_CHANGED')
            expected=plan(owner,{**before,'design/metadata.json':package})
            ready.append((owner,package,media,expected))
            result.append({'npcId':owner,'status':'migrated' if p['apply'] else 'ready'})
        if p['apply']:
            for owner,package,media,expected in ready:
                prefix=owner+'/'
                store.commit_owned(None,None,{**media,prefix+'design/metadata.json':encoded(package),
                                             prefix+'.owned-assets.json':encoded(expected)})
        return {'ok':True,'applied':p['apply'],'entries':result}


VARIANT_DELETE_ROOT='canonical-files/binari/npcs/design-variants'
VARIANT_DELETE_PATH=NPC+r'/variant-[a-f0-9]{64}'
TASK=r'workflow\.task\.[a-f0-9]{64}'


def _variant_move(operation,owner,variant):
    return {'operationId':operation,'target':{'root':VARIANT_DELETE_ROOT,
            'path':owner+'/'+slot(variant).removesuffix('/image.png'),'kind':'directory'}}


def _variant_archive(store,stamp):
    from single_target_delete import SingleTargetDelete
    return SingleTargetDelete(store,VARIANT_DELETE_ROOT,archive='.versions',slot=stamp)


def _variant_folder_matches(folder,wanted):
    import os,stat
    try:
        fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            if os.listdir(fd)!=['image.png']:return False
            with os.fdopen(os.open('image.png',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd),'rb') as f:
                info=os.fstat(f.fileno())
                return (stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_dev==os.fstat(fd).st_dev
                        and 0<info.st_size<=MAX and sha256(f.read(MAX+1)).hexdigest()==wanted)
        finally:os.close(fd)
    except OSError:return False


def recover_design_variant_move(store,tx):
    """Recover an interrupted exact directory move before publishing revised owner documents."""
    receipt=tx['receipt'];where=receipt.get('npcDesignVariantDeleteTarget')
    task=receipt.get('requestId');wanted=receipt.get('npcDesignVariantArchiveSha256')
    if (not match(where,VARIANT_DELETE_PATH) or not match(task,TASK) or not match(wanted,SHA) or
        tx['requestId']!=task or tx['removes'] or tx['move']!=_variant_move(task,*where.split('/'))):
        raise Conflict('NPC_DESIGN_VARIANT_DELETE_JOURNAL_BINDING')
    source=store.safe(tx['move']['target']['path'])
    if source.exists() and not _variant_folder_matches(source,wanted):
        raise Conflict('NPC_DESIGN_VARIANT_DELETE_BYTES_CHANGED')
    stamp=receipt['npcDesignVariantArchiveVersion']
    actual=_variant_archive(store,stamp).remove_locked(tx['move'])
    if actual!=receipt['result'] or not _variant_folder_matches(store.archive_version_dir(stamp)/'target',wanted):
        raise Conflict('NPC_DESIGN_VARIANT_DELETE_ARCHIVE_CHANGED')


def remove_design_variant(store,command):
    from single_target_delete import PinnedDeleteRejected
    check(exact(command,('operationId','target','expected')))
    target=command['target'];expected=command['expected'];task=command['operationId']
    check(exact(target,('root','path','kind')) and target['root']==VARIANT_DELETE_ROOT and target['kind']=='directory'
          and match(target['path'],VARIANT_DELETE_PATH) and exact(expected,('sha256',)) and match(expected['sha256'],SHA)
          and match(task,TASK))
    owner,variant=target['path'].split('/');prefix=owner+'/';relative=slot(variant)
    binding=digest(command);move=_variant_move(task,owner,variant);wanted=expected['sha256']
    marker=prefix+'design/metadata.json'
    with store.lock():
        store.require_no_migration()
        try:state=store.state(owner)
        except FileNotFoundError as exc:raise PinnedDeleteRejected('NPC_DESIGN_VARIANT_OWNER_MISSING') from exc
        store.require_no_cleanup(state)
        docs=store.documents_unlocked(owner)
        if (state.get('npcId')!=owner or state.get('state')!='active' or owner not in docs['metadata.json']['characterOrder']
            or docs.get(prefix+'metadata.json',{}).get('id')!=owner or marker not in docs):
            raise PinnedDeleteRejected('NPC_DESIGN_VARIANT_OWNER_CHANGED')
        package=docs[marker];rows=design_manifest(owner,package)
        directory=store.safe(move['target']['path'])
        prior=store.receipt_path(task)
        if prior.exists():
            receipt=json.loads(prior.read_bytes())
            if (receipt.get('npcDesignVariantDeleteBinding')!=binding or receipt.get('generationId')!=state['generationId']
                or receipt.get('npcDesignVariantArchiveSha256')!=wanted or any(row['id']==variant for row in rows)
                or directory.exists()):
                raise PinnedDeleteRejected('NPC_DESIGN_VARIANT_DELETE_REPLAY_CHANGED')
            stamp=receipt['npcDesignVariantArchiveVersion']
            _variant_archive(store,stamp).verify_recovery_locked(move,receipt['result']['recoveryId'])
            if not _variant_folder_matches(store.archive_version_dir(stamp)/'target',wanted):
                raise Conflict('NPC_DESIGN_VARIANT_DELETE_ARCHIVE_CHANGED')
            return receipt['result']
        selected=next((row for row in rows if row['id']==variant),None)
        if not selected or selected['sha256']!=wanted or selected.get('locked'):
            raise PinnedDeleteRejected('NPC_DESIGN_VARIANT_DELETE_SOURCE_CHANGED')
        before={path.removeprefix(prefix):body for path,body in docs.items() if path.startswith(prefix)}
        current=plan(owner,before)
        if store.manifests().get(owner)!=current:raise Conflict('NPC_DESIGN_VARIANT_DELETE_OWNER_MANIFEST')
        if current['slots'].get(relative)!={'assetId':wanted+'.png','sha256':wanted}:
            raise PinnedDeleteRejected('NPC_DESIGN_VARIANT_DELETE_SLOT_CHANGED')
        # Keep each published child byte-for-byte, including its original source pin.
        # The removed pin is history only: read_source still resolves active rows and their own bytes.
        remaining=[row for row in package['variants'] if row['id']!=variant]
        pinned_by_remaining={row['source']['id'] for row in remaining}
        historical={item:h for item,h in {**package.get('archivedSources',{}),variant:wanted}.items()
                    if item in pinned_by_remaining}
        updated={**package,'variants':remaining}
        updated.pop('archivedSources',None)
        if historical:updated['archivedSources']=historical
        design_manifest(owner,updated)
        next_plan=plan(owner,{**before,'design/metadata.json':updated})
        if (next_plan['slots']!={k:v for k,v in current['slots'].items() if k!=relative} or
            next_plan['nonSlotReferences']!=current['nonSlotReferences']):
            raise Conflict('NPC_DESIGN_VARIANT_DELETE_SLOT_SCOPE')
        if not _variant_folder_matches(directory,wanted):
            raise PinnedDeleteRejected('NPC_DESIGN_VARIANT_DELETE_BYTES_CHANGED')
        stamp=store.reserve_archive_version()
        result={'ok':True,'operationId':task,'targetAbsent':True,
                'recoveryId':sha256(json.dumps([VARIANT_DELETE_ROOT,task],separators=(',',':')).encode()).hexdigest()}
        receipt={'requestId':task,'generationId':state['generationId'],'npcDesignVariantDeleteBinding':binding,
                 'npcDesignVariantDeleteTarget':target['path'],'npcDesignVariantArchiveVersion':stamp,
                 'npcDesignVariantArchiveSha256':wanted,'result':result}
        store.commit_owned(task,receipt,{marker:encoded(updated),prefix+'.owned-assets.json':encoded(next_plan)},move=move)
        return result


STAGE_OPS=('raw/publish','raw/result','raw/reconcile','alpha/read','alpha/publish','alpha/reconcile')
ROUTES=(BASE+'/read',BASE+'/result',BASE+'/import-legacy',*(BASE+'/'+op for op in STAGE_OPS))

def raw_ref(b):return 'ngs-private:npc-design/'+b['officialRequestId']+'/raw'

def raw_paths(b):
    path='.npc-design-raw/'+slug(b['officialRequestId'])
    return path+'/receipt.json',path+'/raw.png',path+'/fence.json'

def raw_record(store,b):
    metadata,path,_=raw_paths(b);rp=store.safe(metadata);fp=store.safe(path)
    if not rp.exists():
        if fp.exists():raise Conflict('NPC_DESIGN_RAW_UNBOUND')
        return None
    receipt=json.loads(rp.read_bytes())
    check(exact(receipt,('binding','sha256','bytes','width','height','generationId')) and receipt['binding']==b and
          match(receipt['sha256'],SHA) and type(receipt['bytes'])is int and 0<receipt['bytes']<=MAX and
          fp.stat().st_size==receipt['bytes'])
    raw=fp.read_bytes()
    check(sha256(raw).hexdigest()==receipt['sha256'] and struct.unpack_from('>II',raw,16)==(receipt['width'],receipt['height']))
    return receipt,raw

def staged(store,op,p):
    publishing=op.endswith('/publish');fencing=op.endswith('/reconcile')
    check(op in STAGE_OPS and type(p)is dict and type(p.get('binding'))is dict)
    b=p['binding'];validate(b)
    if op.startswith('raw/') and b['kind'] in DIRECT_KINDS:
        mode=op.split('/')[1]
        if mode=='result':
            try: out=call(store,'result',p)
            except FileNotFoundError as err:
                if str(err)!='NPC_DESIGN_RECEIPT_UNAVAILABLE':raise
                return {'state':'absent'}
            return {'state':'published','resultRef':out['resultRef']}
        return call(store,mode,p)
    keys={'binding'}|({'claimStamp'} if publishing or fencing else set())|({'artifact'} if publishing else set())
    if op=='alpha/publish' and b['kind']=='original':keys.add('profile')
    check(exact(p,keys))
    claim=p.get('claimStamp')
    if publishing or fencing:check(type(claim)is int and 0<claim<2**53)
    if publishing:check(exact(p['artifact'],('image',)))
    with store.lock():
        store.require_no_migration()
        record=raw_record(store,b)
        if op.startswith('raw/'):
            if op=='raw/result':return {'state':'published','resultRef':raw_ref(b)} if record else {'state':'absent'}
            metadata,path,fence=raw_paths(b);fp=store.safe(fence)
            if op=='raw/reconcile':
                if record:return {'state':'published','resultRef':raw_ref(b)}
                previous=json.loads(fp.read_bytes())['claimStamp'] if fp.exists() else 0
                if claim>previous:store.write(fp,encoded({'claimStamp':claim}))
                return {'state':'absent_fenced'}
            image=p['artifact']['image'];raw=pixels(image)
            if b['kind']=='representative':
                check(image['sha256']==b['source']['sha256'])
            if record:
                if image['sha256']!=record[0]['sha256']:raise Conflict('NPC_DESIGN_RAW_ALREADY_PUBLISHED')
            else:
                if fp.exists() and json.loads(fp.read_bytes())['claimStamp']>=claim:raise Conflict('NPC_DESIGN_RAW_FENCED')
                owner=b['npcId'];generation=None
                if b['kind']!='original':
                    docs=store.documents_unlocked(owner);state=store.state(owner)
                    read_source(store,b,docs,state)
                    generation=state['generationId']
                else:
                    if store.safe(owner).exists() or store.safe(store.state_path(owner)).exists():
                        raise Conflict('NPC_DESIGN_OWNER_EXISTS')
                width,height=struct.unpack_from('>II',raw,16)
                receipt={'binding':b,'sha256':image['sha256'],'bytes':len(raw),'width':width,'height':height,'generationId':generation}
                store.commit_owned(None,None,{metadata:encoded(receipt),path:raw})
            return {'ok':True,'resultRef':raw_ref(b)}
        if not record:raise FileNotFoundError('NPC_DESIGN_RAW_MISSING')
        receipt,raw=record
        if b['kind']!='original':
            state=store.state(b['npcId'])
            if state['state']!='active' or state['generationId']!=receipt['generationId']:
                raise Conflict('NPC_DESIGN_RAW_OWNER_CHANGED')
        if op=='alpha/read':return {'sha256':receipt['sha256'],'base64':b64encode(raw).decode('ascii')}
        if op=='alpha/reconcile':return call(store,'reconcile',p)
        image=p['artifact']['image']
        cutout=pixels(image,True)
        source_size=(receipt['width'],receipt['height'])
        output_size=struct.unpack_from('>II',cutout,16)
        if b['kind']=='original':
            _verify_original_frame(raw,cutout,source_size,output_size)
        else:
            check(output_size==source_size)
        artifacts={'image':image}
        if b['kind']=='original':artifacts={'image':{'sha256':receipt['sha256'],'base64':b64encode(raw).decode('ascii')},'cutout':image}
        return call(store,'publish',{**p,'artifact':artifacts})
