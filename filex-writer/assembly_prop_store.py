"""Persist verified assembly-prop stages under their immutable Filex identities."""
import base64
from types import SimpleNamespace
import json

from assembly_prop_png import inspect_assembly_prop_png
from background_layer_store import exact,match,sha,digest,oid,load,wire,dump,save_immutable,decode_png,BASE as BG,CATALOG as BG_CAT
from server import Conflict

BASE='assembly-props'
CATALOG=f'{BASE}/meta/content.json'
SCHEMA='ngs.assembly-prop-folder-catalog.v1'
CAPABILITY='workflowAssemblyPropV1'
ROOT='canonical-files/binari/cinematics/assembly-props'
MASTER='category.add.4505e48c36767b11429c5d98bb118d45'
ROLES=('original','sprite-sheet')
SLOT=('bundleId','parentId','index','id')
PARENT=('name','propKind','requirements','reference','publishedAt','expectedRevision')
PACKET=(*SLOT,'role','originalSha256','masterSha256','metadata')

def need(ok):
    if not ok:raise ValueError('ASSEMBLY_PROP_STORAGE_INVALID')

def valid_id(v):return match(v,r'prop\.assembly\.[0-9a-f]{64}')

def asset_path(asset,sha256):return f'{BASE}/{asset}/{sha256}.png'
def head(asset):return f'{BASE}/{asset}/source.json'
def slot_path(v):return f'{BASE}/{v["bundleId"]}/versions/{v["parentId"]}/{v["index"]:02d}-{v["id"]}.json'
def version_path(v):return f'{BASE}/{v["bundleId"]}/versions/{v["parentId"]}/source.json'
def pin_path(parent):return f'{BASE}/.pins/{parent}.json'
def marker(asset):return f'{BASE}/.deleted/{asset}.json'

def slot_valid(v):
    return (type(v)is dict and valid_id(v.get('bundleId')) and oid(v.get('parentId')) and
        type(v.get('index'))is int and v['index'] in (0,1) and v.get('id')==ROLES[v['index']])

def valid_reference(r):
    return (exact(r,('itemId','revision','artifactKind','sha256')) and
        match(r['itemId'],r'background\.layers\.[0-9a-f]{64}') and
        type(r['revision'])is int and 1<=r['revision']<2**53 and
        match(r['artifactKind'],'[a-z][a-z0-9-]{0,35}') and digest(r['sha256']))

def valid_meta(v):
    return exact(v,PARENT) and type(v['name'])is str and 0<len(v['name'].encode())<=320 and v['propKind'] in ('roof','pillar','wall','house') and type(v['requirements'])is str and 0<len(v['requirements'].encode())<=3200 and valid_reference(v['reference']) and type(v['expectedRevision'])is int and 0<=v['expectedRevision']<2**53-1 and type(v['publishedAt'])is int and v['publishedAt']>0

def load_catalog(store):
    v=load(store,CATALOG) or {'schemaVersion':SCHEMA,'itemIds':[],'entries':{}}
    need(exact(v,('schemaVersion','itemIds','entries')) and v['schemaVersion']==SCHEMA and type(v['itemIds'])is list and type(v['entries'])is dict and len(v['itemIds'])<=512 and len(set(v['itemIds']))==len(v['itemIds']) and set(v['itemIds'])==set(v['entries']))
    return v

def read_head(store,item):
    catalog=load_catalog(store)
    entry=catalog['entries'].get(item)
    if entry is None:raise FileNotFoundError('ASSEMBLY_PROP_HEAD_MISSING')
    raw=store._read(store.layout_path(head(item)),64*1024)
    need(entry['sha256']==sha(raw))
    row=json.loads(raw)
    need(row['id']==item and row['revision']==entry['revision'] and row['officialRequestId']==entry['officialRequestId'])
    return row

def verify_background(store,ref,*,bytes_required=False):
    need(valid_reference(ref))
    c=load(store,BG_CAT);entry=c['entries'].get(ref['itemId']) if c else None
    if not entry or entry.get('revision')!=ref['revision']:raise FileNotFoundError('ASSEMBLY_PROP_REFERENCE_REVISION_NOT_AVAILABLE')
    raw=store._read(store.layout_path(f'{BG}/{ref["itemId"]}/source.json'),64*1024)
    need(sha(raw)==entry['sha256'])
    b=json.loads(raw)
    need(b['id']==ref['itemId'] and b['revision']==ref['revision'])
    found=[a for a in b['assets'] if a['id']==ref['artifactKind'] and a['sha256']==ref['sha256']]
    need(len(found)==1)
    if not bytes_required:return {'ok':True}
    pic=store._read(store.layout_path(f'{BG}/{ref["itemId"]}/{ref["sha256"]}.png'),16*1024*1024)
    need(sha(pic)==ref['sha256'])
    return {'sha256':ref['sha256'],'assetId':ref['sha256']+'.png','base64':base64.b64encode(pic).decode()}

def read_image(store,slot):
    saved=load(store,slot_path(slot),4096)
    if saved is None:raise FileNotFoundError('ASSEMBLY_PROP_RESULT_MISSING')
    receipt=saved['receipt']
    need(receipt['path']=='binari/cinematics/'+slot_path(slot) and receipt['index']==slot['index'] and receipt['bundleId']==slot['bundleId'] and receipt['parentId']==slot['parentId'])
    raw=store._read(store.layout_path(asset_path(slot['bundleId'],receipt['sha256'])),16*1024*1024)
    # PNGs were independently decoded at publication; immutable bytes are verified on every readback.
    need(len(raw)==saved['bytes'] and sha(raw)==receipt['sha256'])
    return saved,raw

def asset_from(saved,slot):
    r=saved['receipt']
    return {'id':slot['id'],'role':slot['id'],'sha256':r['sha256'],'bytes':saved['bytes'],'width':r['width'],'height':r['height']}

def write_head(store,slot,meta,assets,status):
    item=slot['bundleId'];prior=meta['expectedRevision'];cat=load_catalog(store);entry=cat['entries'].get(item)
    if load(store,marker(item),4096) is not None:raise Conflict('ASSEMBLY_PROP_DELETED')
    row={'id':item,'revision':prior+1,'status':status,'officialRequestId':slot['parentId'],'assets':assets,**{k:v for k,v in meta.items() if k!='expectedRevision'}}
    final={'sha256':sha(wire(row)),'revision':row['revision'],'officialRequestId':row['officialRequestId']}
    if entry==final:
        need(load(store,head(item))==row)
        return row
    is_draft=bool(entry and entry['officialRequestId']==row['officialRequestId'] and entry['revision']==row['revision'])
    if is_draft:
        # Exact retries may finish their own partially published catalog pointer.
        if status!='published':raise Conflict('ASSEMBLY_PROP_DRAFT_CONFLICT')
        draft={**row,'status':'saving','assets':assets[:1]}
        need(sha(wire(draft))==entry['sha256'])
    elif (entry['revision'] if entry else 0)!=prior:
        raise Conflict('ASSEMBLY_PROP_REVISION_CONFLICT')
    if status=='published':save_immutable(store,version_path(slot),row)
    current=load(store,head(item))
    if current is not None and current!=row and (entry is None or sha(wire(current))!=entry['sha256']):
        raise Conflict('ASSEMBLY_PROP_PUBLICATION_IN_FLIGHT')
    indexes={**cat['entries'],item:final}
    dump(store,head(item),row)
    dump(store,CATALOG,{**cat,'itemIds':sorted(indexes),'entries':indexes})
    return row

def publish_image(store,packet):
    s=packet.get('slot')
    need(exact(packet,('slot','base64')) and slot_valid(s) and exact(s,PACKET) and s['role']==s['id'] and valid_meta(s['metadata']) and digest(s['masterSha256']))
    need(load(store,marker(s['bundleId']),4096) is None)
    pin=load(store,pin_path(s['parentId']))
    need(pin is not None and pin['sha256']==s['masterSha256'])
    if s['index']==1:
        original=read_image(store,{**s,'index':0,'id':'original'})[0]['receipt']['sha256']
        need(original==s['originalSha256'])
    else:need(s['originalSha256'] is None)
    raw=decode_png(packet['base64']);png_hash=sha(raw);need(png_hash!=s['originalSha256'])
    info=inspect_assembly_prop_png(raw,s['id'])
    receipt=dict(schemaVersion='ngs.prop-assembly-published.v1',status='published',
        parentId=s['parentId'],bundleId=s['bundleId'],index=s['index'],
        path='binari/cinematics/'+slot_path(s),sha256=png_hash,originalSha256=s['originalSha256'],
        masterSha256=s['masterSha256'],**info)
    saved={'bytes':len(raw),'receipt':receipt}
    existing=load(store,slot_path(s),4096)
    if existing is not None and existing!=saved:raise Conflict('ASSEMBLY_PROP_IMMUTABLE_CONFLICT')
    path=asset_path(s['bundleId'],png_hash)
    try:need(store._read(store.layout_path(path),16*1024*1024)==raw)
    except FileNotFoundError:store.write(store.layout_path(path),raw)
    save_immutable(store,slot_path(s),saved)
    if s['index']==0 and s['metadata']['expectedRevision']==0:
        entry=load_catalog(store)['entries'].get(s['bundleId'])
        if not entry or load(store,head(s['bundleId'])).get('status')!='published':
            write_head(store,s,s['metadata'],[asset_from(saved,s)],'saving')
    return saved

def publish_set(store,packet):
    need(exact(packet,('bundleId','parentId','metadata')) and valid_id(packet['bundleId']) and oid(packet['parentId']) and valid_meta(packet['metadata']))
    pairs=[({**packet,'index':i,'id':role}) for i,role in enumerate(ROLES)]
    receipts=[read_image(store,s)[0] for s in pairs]
    first,second=[r['receipt'] for r in receipts]
    need(first['originalSha256'] is None and second['originalSha256']==first['sha256'] and first['masterSha256']==second['masterSha256'])
    return write_head(store,packet,packet['metadata'],[asset_from(s,p) for s,p in zip(receipts,pairs)],'published')

def remove_assembly_prop_folder(store,command):
    from single_target_delete import PinnedDeleteRejected,SingleTargetDelete,validate_target
    try:
        need(exact(command,('operationId','target','expected')))
        target=validate_target(command['target']);item=target['path'];expected=command['expected'];op=command['operationId']
        need(target['root']==ROOT and target['kind']=='directory' and valid_id(item) and match(op,r'workflow\.task\.[a-f0-9]{64}')
             and exact(expected,('revision','officialRequestId')) and oid(expected['officialRequestId']))
    except (ValueError,KeyError,TypeError) as exc:raise PinnedDeleteRejected('assembly prop delete binding') from exc
    with store.lock():
        try:
            frozen=load(store,marker(item),4096);need(frozen is None or frozen==command)
            cat=load_catalog(store);entry=cat['entries'].get(item)
            if entry is not None:need(all(read_head(store,item).get(k)==v for k,v in expected.items()))
            else:need(frozen is not None)
        except (KeyError,ValueError,FileNotFoundError,TypeError) as exc:raise PinnedDeleteRejected('stale assembly prop before move') from exc
        if frozen is None:dump(store,marker(item),command)
        if entry is not None:
            entries={k:v for k,v in cat['entries'].items() if k!=item}
            dump(store,CATALOG,{**cat,'entries':entries,'itemIds':sorted(entries)})
        return SingleTargetDelete(SimpleNamespace(root=store.layout_path(BASE)),ROOT).remove_locked({'operationId':op,'target':target})

def call(store,operation,packet):
    with store.lock():
        if operation=='pin':
            need(exact(packet,('officialRequestId','design')) and oid(packet['officialRequestId']))
            pin=packet['design']
            need(exact(pin,('categoryId','markdown','sha256')) and pin['categoryId']==MASTER and type(pin['markdown'])is str and pin['markdown'].startswith('# 조립 프랍 디자인 설계\n') and len(pin['markdown'].encode())<=24000 and sha(pin['markdown'].encode())==pin['sha256'])
            save_immutable(store,pin_path(packet['officialRequestId']),pin)
            return pin
        if operation=='pinned':
            need(exact(packet,('officialRequestId',)) and oid(packet['officialRequestId']))
            pin=load(store,pin_path(packet['officialRequestId']))
            if pin is None:raise FileNotFoundError('ASSEMBLY_PROP_PIN_MISSING')
            return pin
        if operation in ('reference','reference-check'):
            return verify_background(store,packet,bytes_required=operation=='reference')
        if operation=='head':
            need(exact(packet,('bundleId',)) and valid_id(packet['bundleId']))
            return read_head(store,packet['bundleId'])
        if operation=='publish':return publish_image(store,packet)
        if operation=='set':return publish_set(store,packet)
        if operation in ('result','source'):
            need(exact(packet,SLOT) and slot_valid(packet))
            row,raw=read_image(store,packet)
            return row if operation=='result' else {**row,'base64':base64.b64encode(raw).decode()}
        raise ValueError('ASSEMBLY_PROP_STORAGE_INVALID')
