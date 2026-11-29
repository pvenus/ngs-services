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
    if not (type(b) is dict and set(b)=={'npcId','key','name','officialRequestId','categoryId'} and matches(b['categoryId'],r'category\.add\.[a-f0-9]{32}') and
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
