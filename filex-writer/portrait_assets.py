"""Request-bound aliases for existing NPC originals; no second byte store."""
import base64,hashlib,json,re
from datetime import datetime,timezone
from server import Conflict
from npc_store import encoded,digest

class PortraitAssets:
    def portrait_alias_path(self,aid):
        if not isinstance(aid,str) or not re.fullmatch(r'asset\.[a-f0-9]{48}',aid):raise ValueError('portrait alias id')
        return self.safe('.portrait-assets/'+aid+'.json')
    def portrait_asset(self,aid):
        with self.lock():
            r=json.loads(self.portrait_alias_path(aid).read_bytes())
            data=self.asset_path(r['asset']['canonicalAssetId']).read_bytes()
            if hashlib.sha256(data).hexdigest()!=r['asset']['sha256'] or len(data)!=r['asset']['size']:raise Conflict('portrait alias integrity')
            return r
    def register_portrait_asset(self,meta,data,guard):
        if not isinstance(meta,dict) or set(meta)!={'runId','projectId','sha256','size','provenance'}:raise ValueError('portrait metadata')
        run=meta['runId']
        if meta['projectId']!='ProjectBS' or not isinstance(run,str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,190}',run):raise ValueError('portrait target')
        if not isinstance(meta['provenance'],dict) or len(encoded(meta['provenance']))>8192:raise ValueError('portrait provenance')
        sha=hashlib.sha256(data).hexdigest()
        if type(meta['size']) is not int or not 0<len(data)<=32*1024*1024 or meta['size']!=len(data) or meta['sha256']!=sha:raise ValueError('portrait bytes')
        # Full PNG structure/pixel stream validation, not just the magic bytes.
        from media_validation import png
        png(data)
        aid='asset.'+hashlib.sha256(('binari:'+run).encode()).hexdigest()[:48]
        with self.lock():
            self.checked(guard)
            stage=guard.get('stageRequestId',guard['requestId'])
            if run not in (stage,stage+'.pixel',stage+'.pixel-source'):raise ValueError('portrait stage binding')
            binding={'metadata':meta,'npcId':guard['npcId'],'generationId':guard['generationId'],'parentRequestId':guard['requestId'],'stageRequestId':stage}
            ih=digest(binding);path=self.portrait_alias_path(aid)
            if path.exists():
                old=self.portrait_asset(aid)
                if old['inputHash']!=ih:raise Conflict('portrait run reused')
                return old
            # Bind run before byte write, so a crash cannot reuse it with different bytes.
            intent=self.safe('.portrait-assets/'+aid+'.intent')
            if intent.exists() and intent.read_bytes()!=encoded(binding):raise Conflict('portrait intent reused')
            if not intent.exists():self.write(intent,encoded(binding))
            self.put_asset(sha+'.png',data,guard)
            if self.asset_path(sha+'.png').read_bytes()!=data:raise Conflict('portrait readback')
            asset={'id':aid,'projectId':'ProjectBS','kind':'portrait','mimeType':'image/png','size':len(data),'sha256':sha,'origin':'generated','status':'available','revision':1,'canonicalAssetId':sha+'.png','downloadPath':'/v1/portrait-assets/'+aid+'/content','provenance':meta['provenance']}
            receipt={'schemaVersion':'pds.portrait-asset.v1','inputHash':ih,'asset':asset,'verified':True,'authority':'filex',**{k:v for k,v in binding.items()if k!='metadata'}}
            receipt['receiptHash']=digest(receipt)
            self.write(path,encoded(receipt));return self.portrait_asset(aid)


# Official named portrait uses the same closed NPC writer module set.
NPC=r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}'
KEY=r'[a-z0-9][a-z0-9_-]{0,47}'
DEVICE=r'con|prn|aux|nul|com[1-9]|lpt[1-9]'
OID=r'request\.official\.[a-f0-9]{64}'
HASH=r'[a-f0-9]{64}'
MAX=8*1024*1024
def matches(v,pat):return type(v) is str and re.fullmatch(pat,v)
def validate(b):
    base={'npcId','key','name','officialRequestId'}
    direct=type(b)is dict and set(b)==base|{'requirements'}
    if direct:
        text=b['requirements']
        if (type(text)is not str or not 1<=len(text)<=3500 or text!=text.strip() or
                any((ord(c)<32 and ord(c) not in (9,10,13)) or 127<=ord(c)<=159 or 0xd800<=ord(c)<=0xdfff for c in text)):
            raise ValueError('NPC_NAMED_PORTRAIT_REQUIREMENTS')
    if not (type(b)is dict and (direct or set(b)==base|{'categoryId'} and matches(b['categoryId'],r'category\.add\.[a-f0-9]{32}')) and
        matches(b['npcId'],NPC) and matches(b['key'],KEY) and not matches(b['key'],DEVICE) and
        matches(b['officialRequestId'],OID) and type(b['name']) is str and 1<=len(b['name'])<=100 and
        b['name']==b['name'].strip() and not re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff\u2028\u2029]',b['name'])):
        raise ValueError('NPC_NAMED_PORTRAIT_BINDING')
def source(store,docs,b):
    owner=b['npcId'];prefix=owner+'/';meta=docs[prefix+'metadata.json']
    state=store.state(owner);store.require_no_cleanup(state)
    if state['state']!='active' or meta['id']!=owner:raise Conflict('NPC_NAMED_PORTRAIT_NOT_ACTIVE')
    aid=meta.get('portraitSets',{}).get('representative',{}).get('portraitAssetId')
    ref=store.safe(prefix+'assets/portraits/representative/portrait.png')
    art=[r['content'] for k,r in docs.items() if k.startswith(prefix+'planning/') and r.get('planningRole')=='portrait.art' and type(r.get('content')) is str]
    if not matches(aid,HASH+r'\.png') or not ref.is_file() or ref.stat().st_size>MAX or len(art)!=1 or not art[0].strip() or len(art[0])>16000:
        raise Conflict('NPC_NAMED_PORTRAIT_CURRENT_REFERENCE_REQUIRED')
    identity={k:meta.get(k) for k in ('name','role','slug')}
    identity['npcId']=owner
    chapters=meta.get('chapters') or ['chapter01']
    identity['chapterId']=str(chapters[0])
    if type(meta.get('actId')) is str: identity['actId']=meta['actId']
    else: identity['actId']=''
    if not identity['actId']: identity['actId']='unspecified'
    if any(type(x) is not str or not x for x in identity.values()):
        raise Conflict('NPC_NAMED_PORTRAIT_IDENTITY_INVALID')
    if 'requirements' in b:
        pose=b['requirements']
        basis=digest(['direct-portrait.v3',b['officialRequestId'],b['key'],b['name'],state['generationId'],aid,art[0],identity,pose])
        return ref,aid,art[0],identity,basis,pose
    cid=b['categoryId']; plan_row=docs.get(prefix+'planning/'+cid+'.json',{})
    pose=plan_row.get('content')
    prior='workflow.task.'+digest([b['officialRequestId'],'planning_add'])
    try: receipt=store.receipt(prior)
    except FileNotFoundError: receipt={}
    if (plan_row.get('id')!=cid or type(pose) is not str or not pose.strip() or
            receipt.get('categoryId')!=cid or receipt.get('generationId')!=state['generationId'] or
            receipt.get('sha256')!=hashlib.sha256(pose.encode()).hexdigest()):
        raise Conflict('NPC_NAMED_PORTRAIT_PLAN_REQUIRED')
    basis=digest([state['generationId'],aid,art[0],identity,pose])
    return ref,aid,art[0],identity,basis,pose
def named_portrait(store,b,a=None):
    validate(b)
    owner=b['npcId'];prefix=owner+'/';key=b['key'];slot='assets/portraits/'+key+'/image.png'
    if a is None:
        with store.lock():
            store.require_no_migration()
            docs=store.documents_unlocked(owner)
            if key in docs[prefix+'metadata.json'].get('namedPortraits',{}) or store.safe(prefix+slot).exists():
                raise Conflict('NPC_NAMED_PORTRAIT_KEY_EXISTS')
            ref,aid,art,character,basis,pose=source(store,docs,b)
            raw=ref.read_bytes()
        if not 0<len(raw)<=MAX or hashlib.sha256(raw).hexdigest()!=aid[:-4]:
            raise Conflict('NPC_NAMED_PORTRAIT_REFERENCE_HASH')
        return {'basis':basis,'character':character,'artDirection':art,'poseDirection':pose,
                'reference':{'assetId':aid,'sha256':aid[:-4],'base64':base64.b64encode(raw).decode()}}
    if not(type(a)is dict and set(a)=={'basis','base64','sha256'} and matches(a['basis'],HASH) and
           matches(a['sha256'],HASH) and type(a['base64'])is str and 0<len(a['base64'])<=4*((MAX+2)//3)):
        raise ValueError('NPC_NAMED_PORTRAIT_ARTIFACT')
    raw=base64.b64decode(a['base64'],validate=True)
    if not 0<len(raw)<=MAX or hashlib.sha256(raw).hexdigest()!=a['sha256']:
        raise ValueError('NPC_NAMED_PORTRAIT_HASH')
    from media_validation import png
    png(raw)
    aid=a['sha256']+'.png'
    with store.stage_owner_payload(owner,{aid:raw}),store.lock():
        store.require_no_migration()
        docs=store.documents_unlocked();root=docs['metadata.json'];meta=docs[prefix+'metadata.json']
        _,_,_,_,basis,_=source(store,docs,b)
        if basis!=a['basis']:raise Conflict('NPC_NAMED_PORTRAIT_REFERENCE_CHANGED')
        rows=meta.get('namedPortraits',{})
        entry={'name':b['name'],'assetId':aid,'officialRequestId':b['officialRequestId']}
        result={'ok':True,'resultRef':'binari/npcs/'+prefix+slot}
        if key in rows:
            if rows[key]==entry and hashlib.sha256(store.safe(prefix+slot).read_bytes()).hexdigest()==a['sha256']:return result
            raise Conflict('NPC_NAMED_PORTRAIT_KEY_EXISTS')
        if store.safe(prefix+slot).exists():raise Conflict('NPC_NAMED_PORTRAIT_UNBOUND_SLOT')
        owner_docs={p.removeprefix(prefix):v for p,v in docs.items() if p.startswith(prefix)}
        from ownership_plan import plan
        if store.manifests().get(owner)!=plan(owner,owner_docs):raise Conflict('NPC_NAMED_PORTRAIT_OWNER_CHANGED')
        updated={**meta,'namedPortraits':{**rows,key:entry}}
        manifest=plan(owner,{**owner_docs,'metadata.json':updated})
        new_docs={**docs,prefix+'metadata.json':updated}
        from npc_document import decode
        document=decode(new_docs);document.pop('_pdsCurrent',None)
        next_root={**root,'_pdsCurrent':{'revision':root['_pdsCurrent']['revision']+1,
            'savedAt':datetime.now(timezone.utc).isoformat(),'note':'Workflow named portrait add',
            'operationHash':digest([b,a['basis'],a['sha256']]),'documentHash':digest(document)}}
        store.check_document_hash({**new_docs,'metadata.json':next_root})
        from owned_store import OwnedNPCStore
        OwnedNPCStore.commit_owned(store,None,None,{prefix+slot:raw,prefix+'.owned-assets.json':encoded(manifest),
            prefix+'metadata.json':encoded(updated),'metadata.json':encoded(next_root)})
        return result


EIGHT=r'(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})'
DIRECTIONS=('n','ne','e','se','s','sw','w','nw')
def eight_basis(store,docs,b):
    owner=b['npcId'];prefix=owner+'/';meta=docs[prefix+'metadata.json']
    state=store.state(owner);store.require_no_cleanup(state)
    if state['state']!='active' or state['npcId']!=owner or meta['id']!=owner:
        raise Conflict('NPC_EIGHT_NOT_ACTIVE')
    kind,key=b['sourceId'].split('-',1)
    if kind=='named':
        aid=meta.get('namedPortraits',{}).get(key,{}).get('assetId');filename='image.png'
    else:
        aid=meta.get('portraitSets',{}).get(key,{}).get('portraitAssetId');filename='portrait.png'
    ref=store.safe(prefix+'assets/portraits/'+key+'/'+filename)
    if aid!=b['sourceSha256']+'.png' or not ref.is_file() or ref.stat().st_size>MAX:
        raise Conflict('NPC_EIGHT_SOURCE_CHANGED')
    art=[r['content'] for k,r in docs.items() if k.startswith(prefix+'planning/') and r.get('planningRole')=='portrait.art' and type(r.get('content')) is str]
    guide=art[0] if len(art)==1 and art[0].strip() and len(art[0])<=16000 else 'Match the supplied original portrait exactly rather than redesigning it.'
    character={k:str(meta.get(k) or owner) for k in ('name','role','slug')}
    character.update(npcId=owner,actId=str(meta.get('actId') or docs['metadata.json'].get('actId') or 'unspecified'),
                     chapterId=str((meta.get('chapters') or ['unspecified'])[0]))
    return ref,aid,guide,character,digest([state['generationId'],aid,guide,character,b['sourceId'],b['direction']])

def portrait_eight_way(store,b,a=None):
    if not(type(b)is dict and set(b)=={'npcId','sourceId','sourceSha256','direction','registeredAt','officialRequestId'} and
           matches(b['npcId'],NPC) and matches(b['sourceId'],EIGHT) and matches(b['sourceSha256'],HASH) and
           b['direction'] in DIRECTIONS and matches(b['officialRequestId'],OID) and type(b['registeredAt'])is int and 0<=b['registeredAt']<2**53):
        raise ValueError('NPC_EIGHT_BINDING')
    owner=b['npcId'];prefix=owner+'/';key=b['sourceId'];d=b['direction'];slot='assets/portraits/eight-way/'+key+'/'+d+'.png'
    if a is None:
        with store.lock():
            store.require_no_migration()
            ref,aid,art,character,basis=eight_basis(store,store.documents_unlocked(owner),b)
            raw=ref.read_bytes()
        if not 0<len(raw)<=MAX or hashlib.sha256(raw).hexdigest()!=b['sourceSha256']:
            raise Conflict('NPC_EIGHT_SOURCE_HASH')
        return {'basis':basis,'character':character,'artDirection':art,
                'reference':{'assetId':aid,'sha256':b['sourceSha256'],'base64':base64.b64encode(raw).decode()}}
    if not(type(a)is dict and set(a)=={'basis','base64','sha256'} and matches(a['basis'],HASH) and
           matches(a['sha256'],HASH) and type(a['base64'])is str and 0<len(a['base64'])<=4*((MAX+2)//3)):
        raise ValueError('NPC_EIGHT_ARTIFACT')
    raw=base64.b64decode(a['base64'],validate=True)
    if not 0<len(raw)<=MAX or hashlib.sha256(raw).hexdigest()!=a['sha256']:
        raise ValueError('NPC_EIGHT_HASH')
    from media_validation import png
    png(raw)
    aid=a['sha256']+'.png'
    with store.stage_owner_payload(owner,{aid:raw}),store.lock():
        store.require_no_migration()
        docs=store.documents_unlocked();root=docs['metadata.json'];meta=docs[prefix+'metadata.json']
        if eight_basis(store,docs,b)[-1]!=a['basis']:raise Conflict('NPC_EIGHT_SOURCE_CHANGED')
        by_source=meta.get('portraitEightWay',{}); prior=by_source.get(key,{})
        result={'ok':True,'resultRef':'binari/npcs/'+prefix+slot}
        current=prior.get(d)
        if current and current['sourceSha256']==b['sourceSha256'] and (
            current['registeredAt'],current['officialRequestId'])>(b['registeredAt'],b['officialRequestId']):
            # A late older request cannot undo a later intentional overwrite.
            if hashlib.sha256(store.safe(prefix+slot).read_bytes()).hexdigest()!=current['assetId'][:-4]:
                raise Conflict('NPC_EIGHT_LATEST_SLOT_INTEGRITY')
            return result
        entry={k:b[k] for k in ('sourceSha256','registeredAt','officialRequestId')}|{'assetId':aid}
        if current==entry and store.safe(prefix+slot).is_file() and hashlib.sha256(store.safe(prefix+slot).read_bytes()).hexdigest()==a['sha256']:
            return result
        owner_docs={p.removeprefix(prefix):v for p,v in docs.items() if p.startswith(prefix)}
        from ownership_plan import plan
        if store.manifests().get(owner)!=plan(owner,owner_docs):raise Conflict('NPC_EIGHT_OWNER_CHANGED')
        updated={**meta,'portraitEightWay':{**by_source,key:{**prior,d:entry}}}
        new_docs={**docs,prefix+'metadata.json':updated}
        manifest=plan(owner,{**owner_docs,'metadata.json':updated})
        from npc_document import decode
        document=decode(new_docs);document.pop('_pdsCurrent',None)
        next_root={**root,'_pdsCurrent':{'revision':root['_pdsCurrent']['revision']+1,
            'savedAt':datetime.now(timezone.utc).isoformat(),'note':'Workflow original eight way portrait',
            'operationHash':digest([b,a['basis'],a['sha256']]),'documentHash':digest(document)}}
        store.check_document_hash({**new_docs,'metadata.json':next_root})
        from owned_store import OwnedNPCStore
        OwnedNPCStore.commit_owned(store,None,None,{prefix+slot:raw,prefix+'.owned-assets.json':encoded(manifest),
            prefix+'metadata.json':encoded(updated),'metadata.json':encoded(next_root)})
        return result

PROD_STAGES=('original','quarter','pixel-source','pixel')
PROD_DIRECTIONS=('center',*DIRECTIONS)
SPRITE_STAGES=('sprite-quarter','sprite-pixel')

def _portrait_dimensions(raw):
    if len(raw)<57 or raw[:16]!=b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR':
        raise ValueError('NPC_PRODUCTION_PNG')
    return (int.from_bytes(raw[16:20],'big'),int.from_bytes(raw[20:24],'big'))

def _portrait_stage_geometry(stage, actual, canvas):
    w,h=actual
    return (0<w<=4096 and 0<h<=4096 and w*h<=8_388_608) if stage=='pixel-source' else actual==canvas

def _production_basis(store, docs, b):
    owner=b['npcId'];prefix=owner+'/';key=b.get('sourceId',b.get('key'));d=b['direction'];stage=b['stage'];oid=b['officialRequestId']
    state=store.state(owner);store.require_no_cleanup(state)
    meta=docs[prefix+'metadata.json']
    expanding='sourceId' in b
    if state['state']!='active' or state['npcId']!=owner or meta['id']!=owner:
        raise Conflict('NPC_PRODUCTION_NOT_ACTIVE')
    if expanding:
        center,aid,*_=eight_basis(store,docs,b)
        entry={'assetId':aid}
        group={} if b.get('raw') is True else meta.get('portraitExpansions',{}).get(key,{})
        if group and (group['registeredAt'],group['officialRequestId'])>(b['registeredAt'],oid):
            raise Conflict('NPC_EXPANSION_SUPERSEDED')
        if group.get('officialRequestId')==oid and group.get('sourceSha256')!=b['sourceSha256']:
            raise Conflict('NPC_EXPANSION_SOURCE_CHANGED')
        track=group.get('directions',{}).get(d,{}) if group.get('officialRequestId')==oid else {}
        target='assets/portraits/expansions/'+key
    else:
        entry=meta.get('namedPortraits',{}).get(key,{})
        if entry.get('officialRequestId')!=oid:raise Conflict('NPC_PRODUCTION_NOT_FRESH_CENTER')
        center=store.safe(prefix+'assets/portraits/'+key+'/image.png')
        track=meta.get('portraitProduction',{}).get(key,{}).get(d,{})
        target='assets/portraits/production/'+key
    def asset(path,aid):
        if not matches(aid,HASH+r'\.png') or not path.is_file() or path.stat().st_size>MAX:
            raise Conflict('NPC_PRODUCTION_SOURCE_REQUIRED')
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=aid[:-4]:raise Conflict('NPC_PRODUCTION_SOURCE_HASH')
        return raw
    center_raw=asset(center,entry.get('assetId'))
    mw,mh=_portrait_dimensions(center_raw)
    if min(mw,mh)<4 or max(mw,mh)>4096 or mw*mh>8388608:raise Conflict('NPC_PRODUCTION_MASTER_SIZE')
    canvas=(mw,mh) if stage=='original' else ((mw+2)//4,(mh+2)//4)
    idx=(PROD_STAGES+SPRITE_STAGES).index(stage)
    if stage in SPRITE_STAGES:
        pin=track.get('original',{})
        aid=pin.get('assetId')
        if pin.get('officialRequestId')!=oid:
            raise Conflict('NPC_SPRITE_PORTRAIT_PREDECESSOR_CHANGED')
        source_raw=asset(store.safe(prefix+target+'/'+d+'/original.png'),aid)
        if _portrait_dimensions(source_raw)!=(mw,mh):
            raise Conflict('NPC_SPRITE_PORTRAIT_PREDECESSOR_SIZE')
    elif stage=='original' or (stage,d)==('quarter','center'):
        source_raw=center_raw;aid=entry['assetId']
    else:
        predecessor=PROD_STAGES[idx-1]
        pin=track.get(predecessor,{})
        if pin.get('officialRequestId')!=oid:raise Conflict('NPC_PRODUCTION_PREDECESSOR_CHANGED')
        aid=pin.get('assetId')
        source_raw=asset(store.safe(prefix+target+'/'+d+'/'+predecessor+'.png'),aid)
    if stage not in SPRITE_STAGES and not _portrait_stage_geometry('pixel-source' if stage=='pixel' else '',_portrait_dimensions(source_raw),(mw,mh) if idx<2 else canvas):
        raise Conflict('NPC_PRODUCTION_PREDECESSOR_SIZE')
    character={k:str(meta.get(k) or owner) for k in ('name','role','slug')}
    character.update(npcId=owner,actId=str(meta.get('actId') or docs['metadata.json'].get('actId') or 'unspecified'),
                     chapterId=str((meta.get('chapters') or ['unspecified'])[0]))
    identity=[state['generationId'],oid,stage,d,entry['assetId'],aid,list(canvas),character]
    if expanding:identity.extend((b['sourceId'],b['registeredAt']))
    if b.get('raw') is True:identity.append('raw-six-way')
    return source_raw,aid,character,canvas,digest(identity)

def _repair_address(b):
    r=b.get('repair')
    return (type(r)is dict and set(r)=={'portraitRequestId','targetSha256'} and
            matches(r['portraitRequestId'],OID) and matches(r['targetSha256'],HASH) and
            b['direction'] in set(DIRECTIONS)-{'e','w'})

def _repair_stage(store,scratch,stage):
    path=store.safe(scratch+'/'+stage+'.json')
    a=json.loads(path.read_bytes())
    raw=base64.b64decode(a['base64'],validate=True)
    if not 0<len(raw)<=MAX or hashlib.sha256(raw).hexdigest()!=a['sha256']:
        raise Conflict('NPC_REPAIR_STAGED_HASH_CHANGED')
    return a,raw

def _repair_basis(store,docs,b):
    owner,key,d,stage,oid=(b[k] for k in ('npcId','sourceId','direction','stage','officialRequestId'))
    r=b['repair'];prefix=owner+'/'
    target='assets/portraits/expansions/'+key
    scratch='.locks/portrait-direction-'+digest([owner,key,d,oid])
    root,meta=docs['metadata.json'],docs[prefix+'metadata.json']
    state=store.state(owner);store.require_no_cleanup(state)
    if state['state']!='active' or state['npcId']!=owner or meta['id']!=owner:
        raise Conflict('NPC_REPAIR_NOT_ACTIVE')
    center,aid,*_=eight_basis(store,docs,b)
    center_bytes=center.read_bytes()
    if hashlib.sha256(center_bytes).hexdigest()!=b['sourceSha256'] or aid!=b['sourceSha256']+'.png':
        raise Conflict('NPC_REPAIR_CENTER_CHANGED')
    group=meta.get('portraitExpansions',{}).get(key,{})
    directions=group.get('directions',{})
    if (group.get('officialRequestId')!=r['portraitRequestId'] or group.get('sourceSha256')!=b['sourceSha256'] or
        set(directions)!=set(PROD_DIRECTIONS)-{'e','w'} or
        any(set(directions[j])-set(SPRITE_STAGES)!=set(PROD_STAGES[1:] if j=='center' else PROD_STAGES) for j in directions) or d not in directions):
        raise Conflict('NPC_REPAIR_EXPANSION_CHANGED')
    def source(which,sha):
        if directions[which]['original']['assetId']!=sha+'.png':raise Conflict('NPC_REPAIR_PIN_CHANGED')
        path=store.safe(prefix+target+'/'+which+'/original.png')
        if not path.is_file() or path.stat().st_size>MAX:raise Conflict('NPC_REPAIR_ORIGINAL_REQUIRED')
        v=path.read_bytes()
        if hashlib.sha256(v).hexdigest()!=sha:raise Conflict('NPC_REPAIR_ORIGINAL_CHANGED')
        return v
    old=source(d,r['targetSha256'])
    mw,mh=_portrait_dimensions(old)
    if (mw,mh)!=_portrait_dimensions(center_bytes) or min(mw,mh)<4:
        raise Conflict('NPC_REPAIR_ORIGINAL_GEOMETRY')
    original_canvas=(mw,mh)
    quarter=((mw+2)//4,(mh+2)//4)
    canvas=original_canvas if stage=='original' else quarter
    data=center_bytes;source_sha=b['sourceSha256']
    ancestors=('original',) if stage in SPRITE_STAGES else PROD_STAGES[:PROD_STAGES.index(stage)]
    for prior in ancestors:
        a,data=_repair_stage(store,scratch,prior)
        if (a['sourceSha256']!=source_sha or not _portrait_stage_geometry(prior,_portrait_dimensions(data),original_canvas if prior=='original' else quarter)):
            raise Conflict('NPC_REPAIR_STAGED_LINEAGE_CHANGED')
        source_sha=a['sha256']
    character={k:str(meta.get(k) or owner) for k in ('name','role','slug')}
    character.update(npcId=owner,actId=str(meta.get('actId') or root.get('actId') or 'unspecified'),
                     chapterId=str((meta.get('chapters') or ['unspecified'])[0]))
    basis=digest([state['generationId'],b,source_sha,list(canvas),character])
    return target,scratch,group,data,source_sha,character,canvas,basis

def _portrait_direction_repair(store,b,a):
    owner,key,d,stage,oid=(b[k] for k in ('npcId','sourceId','direction','stage','officialRequestId'))
    prefix=owner+'/'
    receipt_id='portrait-direction-repair.'+digest([oid,owner,key,d])
    result={'ok':True,'resultRef':'binari/npcs/'+prefix+'assets/portraits/expansions/'+key+'/'+d+'/'+stage+'.png'}
    if not (a is None or type(a)is dict and set(a)=={'basis','base64','sha256'} and matches(a['basis'],HASH) and
            matches(a['sha256'],HASH) and type(a['base64']) is str and 0<len(a['base64'])<=4*((MAX+2)//3)):
        raise ValueError('NPC_REPAIR_ARTIFACT')
    raw=None
    if a is not None:
        raw=base64.b64decode(a['base64'],validate=True)
        if not 0<len(raw)<=MAX or hashlib.sha256(raw).hexdigest()!=a['sha256']:raise ValueError('NPC_REPAIR_HASH')
        from media_validation import png
        png(raw)
    with store.lock():
        store.require_no_migration()
        receipt_path=store.receipt_path(receipt_id)
        if a is not None and receipt_path.exists():
            receipt=json.loads(receipt_path.read_bytes())
            if receipt.get('stageHashes',{}).get(stage)!=digest([a['basis'],a['sha256']]):
                raise Conflict('NPC_REPAIR_RECEIPT_CHANGED')
            return result
        docs=store.documents_unlocked(owner) if a is None else store.documents_unlocked()
        target,scratch,group,data,sha,char,canvas,basis=_repair_basis(store,docs,b)
        w,h=canvas
        if a is None:
            return {'basis':basis,'character':char,'width':w,'height':h,
                    'reference':{'assetId':sha+'.png','sha256':sha,'base64':base64.b64encode(data).decode()}}
        if a['basis']!=basis or not _portrait_stage_geometry(stage,_portrait_dimensions(raw),canvas):
            raise Conflict('NPC_REPAIR_WRONG_BASIS_OR_GEOMETRY')
        staged={**a,'sourceSha256':sha}
        path=store.safe(scratch+'/'+stage+'.json')
        if path.exists():
            if path.read_bytes()!=encoded(staged):raise Conflict('NPC_REPAIR_STAGE_ALREADY_WRITTEN')
        else:
            store.write(path,encoded(staged))
        stages=PROD_STAGES+SPRITE_STAGES
        if not all(store.safe(scratch+'/'+name+'.json').is_file() for name in stages):
            return result
        tracks=group['directions']
        writes={};replacement={};stage_hashes={}
        expected=b['sourceSha256']
        original_sha=None
        for name in stages:
            body,blob=_repair_stage(store,scratch,name)
            upstream=original_sha if name in SPRITE_STAGES else expected
            width,height=_portrait_dimensions(blob)
            if body['sourceSha256']!=upstream:
                raise Conflict('NPC_REPAIR_STAGED_LINEAGE_CHANGED')
            if name=='original':
                original_sha=body['sha256']
            if name not in SPRITE_STAGES:
                expected=body['sha256']
            writes[prefix+target+'/'+d+'/'+name+'.png']=blob
            stage_hashes[name]=digest([body['basis'],body['sha256']])
            replacement[name]={'assetId':body['sha256']+'.png','officialRequestId':group['officialRequestId'],
                               'sourceSha256':b['sourceSha256'] if name=='original' else body['sourceSha256'],
                               'width':width,'height':height}
        from ownership_plan import plan
        from npc_document import decode
        from owned_store import OwnedNPCStore
        root=docs['metadata.json'];meta=docs[prefix+'metadata.json']
        owner_docs={p.removeprefix(prefix):v for p,v in docs.items() if p.startswith(prefix)}
        if store.manifests().get(owner)!=plan(owner,owner_docs):raise Conflict('NPC_REPAIR_OWNER_CHANGED')
        updated={**meta,'portraitExpansions':{**meta['portraitExpansions'],key:{**group,'directions':{**tracks,d:replacement}}}}
        changes={**docs,prefix+'metadata.json':updated}
        doc=decode(changes);doc.pop('_pdsCurrent',None)
        op=digest([b,a['basis'],a['sha256']])
        next_root={**root,'_pdsCurrent':{'revision':root['_pdsCurrent']['revision']+1,
           'savedAt':datetime.now(timezone.utc).isoformat(),'note':'Workflow portrait direction regeneration',
           'operationHash':op,'documentHash':digest(doc)}}
        store.check_document_hash({**changes,'metadata.json':next_root})
        writes.update({prefix+'metadata.json':encoded(updated),'metadata.json':encoded(next_root),
                       prefix+'.owned-assets.json':encoded(plan(owner,{**owner_docs,'metadata.json':updated}))})
        receipt={'requestId':receipt_id,'officialRequestId':oid,'direction':d,'operationHash':op,'result':result,'stageHashes':stage_hashes}
        OwnedNPCStore.commit_owned(store,receipt_id,receipt,writes)
        for name in stages:
            try:store.safe(scratch+'/'+name+'.json').unlink()
            except OSError:pass
        try:store.safe(scratch).rmdir()
        except OSError:pass
        return result

def portrait_production(store,b,a=None):
    expanding=type(b)is dict and 'sourceId' in b
    binding={'npcId','direction','stage','officialRequestId'}|({'sourceId','sourceSha256','registeredAt'} if expanding else {'key'})
    if expanding and 'repair' in b:binding.add('repair')
    if expanding and 'raw' in b:binding.add('raw')
    if not(type(b)is dict and set(b)==binding and matches(b['npcId'],NPC) and
           (matches(b['sourceId'],EIGHT) and matches(b['sourceSha256'],HASH) and type(b['registeredAt']) is int and
            0<=b['registeredAt']<2**53 if expanding else matches(b['key'],KEY) and not matches(b['key'],DEVICE)) and
           ('repair' not in b or expanding and _repair_address(b)) and
           ('raw' not in b or expanding and b['raw'] is True and 'repair' not in b and
            b['stage']=='original' and b['direction'] in ('n','ne','se','s','sw','nw')) and
           b['direction'] in PROD_DIRECTIONS and b['stage'] in PROD_STAGES+SPRITE_STAGES and
           (b['stage'] not in SPRITE_STAGES or (expanding and b['direction']!='center')) and
           (b['stage'],b['direction'])!=('original','center') and matches(b['officialRequestId'],OID)):
        raise ValueError('NPC_PRODUCTION_BINDING')
    if 'repair' in b:return _portrait_direction_repair(store,b,a)
    owner=b['npcId'];prefix=owner+'/';key=b.get('sourceId',b.get('key'));d=b['direction'];stage=b['stage']
    target='assets/portraits/'+('expansions/' if expanding else 'production/')+key
    raw_only=b.get('raw') is True
    if raw_only:target='assets/portraits/raw-expansions/'+b['officialRequestId']+'/'+key
    slot=target+'/'+d+('.png' if raw_only else '/'+stage+'.png')
    if a is None:
        with store.lock():
            store.require_no_migration()
            source,aid,character,(w,h),basis=_production_basis(store,store.documents_unlocked(owner),b)
        return {'basis':basis,'character':character,'width':w,'height':h,
                'reference':{'assetId':aid,'sha256':aid[:-4],'base64':base64.b64encode(source).decode()}}
    if not(type(a)is dict and set(a)=={'basis','base64','sha256'} and matches(a['basis'],HASH) and
           matches(a['sha256'],HASH) and type(a['base64'])is str and 0<len(a['base64'])<=4*((MAX+2)//3)):
        raise ValueError('NPC_PRODUCTION_ARTIFACT')
    raw=base64.b64decode(a['base64'],validate=True)
    if not 0<len(raw)<=MAX or hashlib.sha256(raw).hexdigest()!=a['sha256']:raise ValueError('NPC_PRODUCTION_HASH')
    from media_validation import png
    png(raw);w,h=_portrait_dimensions(raw);aid=a['sha256']+'.png'
    with store.stage_owner_payload(owner,{aid:raw}),store.lock():
        store.require_no_migration()
        docs=store.documents_unlocked();root=docs['metadata.json'];meta=docs[prefix+'metadata.json']
        _,source_aid,_,canvas,basis=_production_basis(store,docs,b)
        if basis!=a['basis'] or not _portrait_stage_geometry('pixel-source' if raw_only else stage,(w,h),canvas):
            raise Conflict('NPC_PRODUCTION_WRONG_BASIS_OR_GEOMETRY')
        if raw_only:
            from ownership_plan import plan
            from npc_document import decode
            from owned_store import OwnedNPCStore
            oid=b['officialRequestId'];groups=meta.get('portraitRawExpansions',{})
            sources=groups.get(oid,{})
            center_sha=b['sourceSha256'];prior=sources.get(key,{'sourceSha256':center_sha,'directions':{}})
            if prior['sourceSha256']!=center_sha:raise Conflict('NPC_RAW_EXPANSION_SOURCE_CHANGED')
            directions=prior['directions']
            entry={'assetId':aid,'width':w,'height':h}
            result={'ok':True,'resultRef':'binari/npcs/'+prefix+slot}
            if d in directions:
                if directions[d]==entry and hashlib.sha256(store.safe(prefix+slot).read_bytes()).hexdigest()==a['sha256']:return result
                raise Conflict('NPC_RAW_EXPANSION_ALREADY_COMMITTED')
            owner_docs={p.removeprefix(prefix):v for p,v in docs.items() if p.startswith(prefix)}
            if store.manifests().get(owner)!=plan(owner,owner_docs):raise Conflict('NPC_PRODUCTION_OWNER_CHANGED')
            updated={**meta,'portraitRawExpansions':{**groups,oid:{**sources,key:
                     {**prior,'directions':{**directions,d:entry}}}}}
            all_docs={**docs,prefix+'metadata.json':updated}
            doc=decode(all_docs);doc.pop('_pdsCurrent',None)
            next_root={**root,'_pdsCurrent':{'revision':root['_pdsCurrent']['revision']+1,
                'savedAt':datetime.now(timezone.utc).isoformat(),'note':'Six-way portrait original',
                'operationHash':digest([b,a['basis'],a['sha256']]),'documentHash':digest(doc)}}
            store.check_document_hash({**all_docs,'metadata.json':next_root})
            OwnedNPCStore.commit_owned(store,None,None,{prefix+slot:raw,
                prefix+'.owned-assets.json':encoded(plan(owner,{**owner_docs,'metadata.json':updated})),
                prefix+'metadata.json':encoded(updated),'metadata.json':encoded(next_root)})
            return result
        field='portraitExpansions' if expanding else 'portraitProduction'
        groups=meta.get(field,{});prior=groups.get(key,{})
        if expanding:
            group=prior if prior.get('officialRequestId')==b['officialRequestId'] else {}
            directions=group.get('directions',{});track=directions.get(d,{})
            stale=[prefix+target+'/'+direction+'/'+step+'.png' for direction,steps in prior.get('directions',{}).items()
                   for step in steps if not group and target+'/'+direction+'/'+step+'.png'!=slot]
        else:
            directions=prior;track=prior.get(d,{});stale=[]
        entry={'assetId':aid,'officialRequestId':b['officialRequestId'],'sourceSha256':source_aid[:-4],'width':w,'height':h}
        result={'ok':True,'resultRef':'binari/npcs/'+prefix+slot}
        current=track.get(stage)
        if current:
            if current==entry and hashlib.sha256(store.safe(prefix+slot).read_bytes()).hexdigest()==a['sha256']:return result
            if (expanding and current!=entry) or any(current.get(k)!=entry[k] for k in ('officialRequestId','sourceSha256','width','height')):
                raise Conflict('NPC_PRODUCTION_STAGE_ALREADY_COMMITTED')
        owner_docs={p.removeprefix(prefix):v for p,v in docs.items() if p.startswith(prefix)}
        from ownership_plan import plan
        if store.manifests().get(owner)!=plan(owner,owner_docs):raise Conflict('NPC_PRODUCTION_OWNER_CHANGED')
        directions={**directions,d:{**track,stage:entry}}
        updated={**meta,field:{**groups,key:({k:b[k] for k in ('sourceSha256','registeredAt','officialRequestId')}|
                  {'directions':directions}) if expanding else directions}}
        new_docs={**docs,prefix+'metadata.json':updated}
        manifest=plan(owner,{**owner_docs,'metadata.json':updated})
        from npc_document import decode
        document=decode(new_docs);document.pop('_pdsCurrent',None)
        next_root={**root,'_pdsCurrent':{'revision':root['_pdsCurrent']['revision']+1,
            'savedAt':datetime.now(timezone.utc).isoformat(),'note':('Workflow portrait expansion ' if expanding else 'Workflow portrait production ')+stage,
            'operationHash':digest([b,a['basis'],a['sha256']]),'documentHash':digest(document)}}
        store.check_document_hash({**new_docs,'metadata.json':next_root})
        from owned_store import OwnedNPCStore
        # Replacing a generation unlinks only old slots of that source. The
        # standard owned journal requires a receipt to roll deletions forward.
        receipt_id='portrait-expansion.'+digest([owner,key,b['officialRequestId']]) if stale else None
        receipt={'requestId':receipt_id,'result':result,'operationHash':next_root['_pdsCurrent']['operationHash']} if receipt_id else None
        OwnedNPCStore.commit_owned(store,receipt_id,receipt,{prefix+slot:raw,prefix+'.owned-assets.json':encoded(manifest),
            prefix+'metadata.json':encoded(updated),'metadata.json':encoded(next_root)},removes=stale)
        return result


PORTRAIT_GROUP_ROOT='canonical-files/binari/npcs/portrait-groups'
DELETABLE_SOURCE=r'(?:standard-(?:idle|combat)|named-(?!(?:representative|'+DEVICE+r')$)'+KEY+r')'

def paired_portrait_plan(store,prefix,docs,owner_docs,meta,entry,state):
    # Old add v1/v2 wrote a custom plan with an ID derived from the parent
    # request and a receipt on the planning task. Current direct add does not.
    from npc_planning_markdown import markdown_path,planning_projection
    oid=entry.get('officialRequestId');name=entry.get('name')
    if not matches(oid,OID) or type(name) is not str:return None
    cid='category.add.'+digest([oid,'named-portrait-plan'])[:32]
    rel='planning/'+cid+'.json';row=owner_docs.get(rel)
    order=meta.get('planningCategoryOrder',[])
    if (type(row)is not dict or set(row)!={'id','uuid','name','planningRole','content'} or
        row['id']!=cid or row['uuid']!=cid.removeprefix('category.') or row['name']!=name+' 포트레이트 기획' or
        row['planningRole']!='custom' or type(row['content'])is not str or type(order)is not list or order.count(cid)!=1):
        return None
    tid='workflow.task.'+digest([oid,'planning_add'])
    try:receipt=store.receipt(tid)
    except FileNotFoundError:return None
    if (receipt.get('requestId')!=tid or receipt.get('status')!='committed' or receipt.get('categoryId')!=cid or
        receipt.get('generationId')!=state['generationId'] or
        not matches(receipt.get('sha256'),HASH)):
        return None
    # The receipt and generation identify the private category even after
    # a body edit. Archive the current bytes, not the original draft.
    # Never discard a plan shared by another structured document. The only
    # references we remove are its owner-local display indexes.
    def refers(v):
        if type(v)is dict:return cid in v or any(refers(value) for value in v.values())
        if type(v)is list:return any(refers(value) for value in v)
        return v==cid
    preset=meta.get('planningPreset')
    scrubbed={k:v for k,v in meta.items() if k!='planningCategoryOrder'}
    if type(preset)is dict:scrubbed['planningPreset']={k:v for k,v in preset.items() if k!='visibleCategoryIds'}
    if refers(scrubbed) or any(refers(doc) for path,doc in docs.items() if path not in (prefix+'metadata.json',prefix+rel)):
        return None
    physical=store.safe(prefix+rel);md=markdown_path(rel);markdown=store.safe(prefix+md)
    if not physical.is_file() or physical.is_symlink():raise Conflict('NPC_PORTRAIT_DELETE_PLAN_CHANGED')
    body=json.loads(physical.read_bytes())
    reads={}
    def read(path):
        if path!=md or not markdown.is_file() or markdown.is_symlink():raise Conflict('NPC_PORTRAIT_DELETE_PLAN_CHANGED')
        reads[md]=markdown.read_bytes()
        return reads[md]
    if planning_projection(prefix+rel,body,lambda path:read(path.removeprefix(prefix)))!=row:
        raise Conflict('NPC_PORTRAIT_DELETE_PLAN_CHANGED')
    if not reads and (markdown.exists() or markdown.is_symlink()):return None
    return cid,rel,reads

def remove_portrait_group(store,command):
    """Archive one exact portrait group and update its ownership in the same journal."""
    from contextlib import nullcontext
    from ownership_plan import plan
    from owned_store import OwnedNPCStore
    from npc_document import decode
    from single_target_delete import PinnedDeleteRejected
    if type(command)is not dict or set(command)!={'operationId','target','expected'}:
        raise ValueError('NPC_PORTRAIT_GROUP_DELETE_COMMAND')
    target=command['target'];expected=command['expected'];rid=command['operationId']
    if (type(target)is not dict or set(target)!={'root','path','kind'} or
        target['root']!=PORTRAIT_GROUP_ROOT or target['kind']!='directory' or
        not matches(target['path'],NPC+'/'+DELETABLE_SOURCE) or
        type(expected)is not dict or set(expected)!={'sourceSha256'} or
        not matches(expected['sourceSha256'],HASH) or not matches(rid,r'workflow\.task\.[a-f0-9]{64}')):
        raise ValueError('NPC_PORTRAIT_GROUP_DELETE_BINDING')
    owner,source_id=target['path'].split('/');family,key=source_id.split('-',1);prefix=owner+'/'
    binding=digest(command);backup='.versions/portrait-group-'+digest([owner,source_id,rid])
    lock=getattr(store,'owner_lock',None)
    with (lock(owner) if callable(lock) else nullcontext()),store.lock():
        store.require_no_migration()
        docs=store.documents_unlocked();root=docs['metadata.json']
        meta=docs.get(prefix+'metadata.json')
        if type(meta)is not dict or meta.get('id')!=owner:raise PinnedDeleteRejected('NPC_PORTRAIT_OWNER_MISSING')
        state=store.state(owner);store.require_no_cleanup(state)
        if state.get('state')!='active' or state.get('npcId')!=owner:
            raise PinnedDeleteRejected('NPC_PORTRAIT_OWNER_CHANGED')
        field,center_field=('namedPortraits','assetId') if family=='named' else ('portraitSets','portraitAssetId')
        centers=meta.get(field,{})
        prior=store.receipt_path(rid)
        if prior.exists():
            receipt=json.loads(prior.read_bytes())
            # Do not treat a replay as absent if a group is live again.
            if (receipt.get('portraitGroupDeleteBinding')!=binding or receipt.get('generationId')!=state['generationId'] or
                key in centers or source_id in meta.get('portraitEightWay',{}) or source_id in meta.get('portraitExpansions',{}) or
                family=='named' and key in meta.get('portraitProduction',{})):
                raise PinnedDeleteRejected('NPC_PORTRAIT_DELETE_REPLAY_CHANGED')
            cid=receipt.get('pairedPlanningCategoryId')
            if cid:
                from npc_planning_markdown import markdown_path
                path=prefix+'planning/'+cid+'.json'
                preset=meta.get('planningPreset')
                visible=preset.get('visibleCategoryIds',[]) if type(preset)is dict else []
                if (path in docs or store.safe(markdown_path(path)).exists() or
                    cid in meta.get('planningCategoryOrder',[]) or cid in visible):
                    raise PinnedDeleteRejected('NPC_PORTRAIT_DELETE_REPLAY_CHANGED')
            proof=store.safe(backup+'/manifest.json').read_bytes()
            if hashlib.sha256(proof).hexdigest()!=receipt.get('archiveSha256'):
                raise Conflict('NPC_PORTRAIT_DELETE_ARCHIVE_CHANGED')
            return receipt['result']
        center_aid=expected['sourceSha256']+'.png'
        if centers.get(key,{}).get(center_field)!=center_aid:
            raise PinnedDeleteRejected('NPC_PORTRAIT_DELETE_SOURCE_CHANGED')
        owner_docs={path.removeprefix(prefix):body for path,body in docs.items() if path.startswith(prefix)}
        current=plan(owner,owner_docs)
        if store.manifests().get(owner)!=current:raise Conflict('NPC_PORTRAIT_DELETE_OWNER_CHANGED')
        center='assets/portraits/'+key+('/image.png' if family=='named' else '/portrait.png')
        if current['slots'].get(center,{}).get('assetId')!=center_aid:
            raise Conflict('NPC_PORTRAIT_DELETE_CENTER_CHANGED')

        def without(v,k):return {i:row for i,row in v.items() if i!=k}
        updated={**meta,field:without(centers,key)}
        if 'portraitEightWay' in meta:updated['portraitEightWay']=without(meta['portraitEightWay'],source_id)
        if 'portraitExpansions' in meta:updated['portraitExpansions']=without(meta['portraitExpansions'],source_id)
        removed_docs={};paired_markdown={};paired_category=None
        if family=='named':
            if 'portraitProduction' in meta:updated['portraitProduction']=without(meta['portraitProduction'],key)
            paired=paired_portrait_plan(store,prefix,docs,owner_docs,meta,centers[key],state)
            if paired:
                paired_category,rel,paired_markdown=paired
                removed_docs[rel]=owner_docs[rel]
                updated['planningCategoryOrder']=[i for i in meta['planningCategoryOrder'] if i!=paired_category]
                preset=meta.get('planningPreset')
                if type(preset)is dict and type(preset.get('visibleCategoryIds'))is list:
                    updated['planningPreset']={**preset,'visibleCategoryIds':[i for i in preset['visibleCategoryIds'] if i!=paired_category]}
        else:
            for path,body in owner_docs.items():
                if path.startswith('pose-views/'+key+'/'):removed_docs[path]=body
            if 'poseViewKeys' in meta:updated['poseViewKeys']=[k for k in meta['poseViewKeys'] if not k.startswith(key+'/')]
        next_owner={path:body for path,body in owner_docs.items() if path not in removed_docs}
        next_owner['metadata.json']=updated
        remaining=plan(owner,next_owner)
        removed=set(current['slots'])-set(remaining['slots'])
        if center not in removed or any(remaining['slots'][slot]!=current['slots'].get(slot) for slot in remaining['slots']):
            raise Conflict('NPC_PORTRAIT_DELETE_SLOT_SCOPE')
        remaining_aids={row['assetId'] for row in remaining['slots'].values()}
        removed_aids={current['slots'][slot]['assetId'] for slot in removed}-remaining_aids
        if any(removed_aids):
            updated['portraits']=[row for row in meta.get('portraits',[]) if row.get('assetId') not in removed_aids]
            if 'portraits' not in meta:updated.pop('portraits')
            remaining=plan(owner,next_owner)
        if set(remaining['nonSlotReferences'])-set(current['nonSlotReferences']):
            raise PinnedDeleteRejected('NPC_PORTRAIT_CURRENT_REFERENCE_REQUIRES_GROUP')
        # Aliases used by ordinary legacy reads stay resolvable; fail closed if
        # the final current slot would disappear. Cross-owner duplicates also
        # resolve by hash and can safely keep their independent ownership.
        if removed_aids:
            manifests=store.manifests()
            all_other_slots={entry['assetId'] for npc,manifest in manifests.items() if npc!=owner
                             for entry in manifest['slots'].values()}
            unserved=removed_aids-all_other_slots
            if unserved:
                for candidate in store.safe('.portrait-assets').glob('*.json'):
                    rel=candidate.relative_to(store.root).as_posix()
                    alias=json.loads(store.safe(rel).read_bytes())
                    if alias.get('asset',{}).get('canonicalAssetId') in unserved:
                        raise PinnedDeleteRejected('NPC_PORTRAIT_LEGACY_ALIAS_REQUIRES_GROUP')

        removes=removed|set(removed_docs)|set(paired_markdown);archived={}
        for path in sorted(removes):
            src=store.safe(prefix+path)
            if not src.is_file() or src.is_symlink():raise Conflict('NPC_PORTRAIT_DELETE_FILE_MISSING')
            if path in removed and not 0<src.stat().st_size<=MAX:
                raise Conflict('NPC_PORTRAIT_DELETE_FILE_SIZE')
            data=src.read_bytes()
            if path in removed and hashlib.sha256(data).hexdigest()!=current['slots'][path]['sha256']:
                raise Conflict('NPC_PORTRAIT_DELETE_FILE_CHANGED')
            if path in paired_markdown and data!=paired_markdown[path]:
                raise Conflict('NPC_PORTRAIT_DELETE_PLAN_CHANGED')
            if path in removed_docs:
                from npc_planning_markdown import planning_projection
                row=planning_projection(prefix+path,json.loads(data),lambda key:paired_markdown.get(key.removeprefix(prefix)))
                if row!=removed_docs[path]:raise Conflict('NPC_PORTRAIT_DELETE_SIDECAR_CHANGED')
            archived[path]=data
        archived['metadata.json']=encoded(meta)
        archived['.owned-assets.json']=encoded(current)
        proof=encoded({'schemaVersion':'npc-portrait-group-delete-backup.v1','binding':binding,
                       'sourceId':source_id,'npcId':owner,'generationId':state['generationId'],
                       'files':{k:hashlib.sha256(v).hexdigest() for k,v in archived.items()}})
        new_docs={k:v for k,v in docs.items() if k.removeprefix(prefix) not in removed_docs or not k.startswith(prefix)}
        new_docs[prefix+'metadata.json']=updated
        document=decode(new_docs);document.pop('_pdsCurrent',None)
        next_root={**root,'_pdsCurrent':{'revision':root['_pdsCurrent']['revision']+1,
            'savedAt':datetime.now(timezone.utc).isoformat(),'note':'Workflow portrait group delete',
            'operationHash':binding,'documentHash':digest(document)}}
        store.check_document_hash({**new_docs,'metadata.json':next_root})
        result={'ok':True,'operationId':rid,'targetAbsent':True,'recoveryId':digest([owner,source_id,rid])}
        receipt={'requestId':rid,'portraitGroupDeleteBinding':binding,'generationId':state['generationId'],
                 'archiveSha256':hashlib.sha256(proof).hexdigest(),'result':result,
                 **({'pairedPlanningCategoryId':paired_category} if paired_category else {})}
        writes={backup+'/'+path:data for path,data in archived.items()}
        writes[backup+'/manifest.json']=proof
        writes.update({prefix+'metadata.json':encoded(updated),prefix+'.owned-assets.json':encoded(remaining),
                       'metadata.json':encoded(next_root)})
        OwnedNPCStore.commit_owned(store,rid,receipt,writes,{prefix+path for path in removes})
        return result
