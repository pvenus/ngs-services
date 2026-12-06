"""Verified adaptive package commit into the existing background layer catalog."""
import struct
from background_layer_store import (BASE,CATALOG,CATALOG_SCHEMA,MAX_BYTES,assert_bundle_live,asset_path,
    bundle,digest,dump,exact,hash_parts,layer_id,load,need,oid,read_asset,sha,valid_pin,wire)
from media_validation import _png
from server import Conflict
from adaptive_background_pixels import verify_pixels as verify_exact_pixels

RANGE=('far','middle','near')
DECOMP='ngs.background-layer-decomposition.v1'

def publish_adaptive_set(store, packet, asset_reader, verify_pixels=verify_exact_pixels):
    """Called only by a trusted workflow owner, never directly by a UI client.

    verify_pixels checks ownership against the pinned source. It receives exactly
    the bytes written here, not a caller-provided QA assertion.
    """
    need(exact(packet,('parentId','title','scene','source','layers','assets','decomposition','masterSha256','publishedAt')))
    parent=packet['parentId']
    need(oid(parent) and digest(packet['masterSha256']) and
         type(packet['publishedAt']) is int and packet['publishedAt']>0 and
         type(packet['title']) is str and 1<=len(packet['title'])<=105 and type(packet['scene']) is str and 1<=len(packet['scene'])<=1400)
    bid='background.layers.'+hash_parts(['background.layer.decompose',parent])
    spec=packet['decomposition']
    need(exact(spec,('schemaVersion','width','height','sourceSha256','parts')) and spec['schemaVersion']==DECOMP and
         digest(spec['sourceSha256']) and (spec['width'],spec['height'])==(2560,1440))
    parts=spec['parts'];assets=packet['assets'];layers=packet['layers']
    need(type(parts) is list and 3<=len(parts)<=26 and type(assets) is list and len(assets)==len(parts)+1 and
         type(layers) is list and len(layers)==len(parts) and assets[0].get('sha256')==spec['sourceSha256'] and
         assets[0].get('role')=='original' and assets[0].get('id')=='original')
    seen={'original'}
    for i,(p,l,a) in enumerate(zip(parts,layers,assets[1:])):
        need(exact(p,('id','band','order','x','y','width','height','meaning','depth','softness','shade')) and p['order']==i and
             layer_id(p['id']) and p['id'] not in seen and p['band'] in RANGE and l=={'id':p['id'],'role':p['band'],'direction':p['meaning']} and
             a.get('id')==p['id'] and a.get('role')==p['band'] and type(p['meaning']) is str and 1<=len(p['meaning'])<=120 and
             all(type(p[k]) in (float,int) and 0<=p[k]<=1 for k in ('depth','softness','shade')))
        x,y,w,h=[p[k] for k in ('x','y','width','height')]
        need(all(type(n) is int for n in (x,y,w,h)) and 0<=x<x+w<=2560 and 0<=y<y+h<=1440)
        seen.add(p['id'])
    raw={}
    for i,a in enumerate(assets):
        need(exact(a,('id','role','bytes','sha256')) and digest(a['sha256']) and type(a['bytes']) is int and 57<=a['bytes']<=MAX_BYTES)
        data=raw.get(a['sha256'])
        if data is None:data=asset_reader(a['sha256'],a['bytes'])
        need(type(data) is bytes and len(data)==a['bytes'] and sha(data)==a['sha256'] and data[:8]==b'\x89PNG\r\n\x1a\n')
        expected=(2560,1440) if i==0 else (parts[i-1]['width'],parts[i-1]['height'])
        need(struct.unpack_from('>II',data,16)==expected)
        w,h,depth,color,chunks,_=_png(data,with_scanlines=True)
        need((w,h)==expected and depth==8 and color in (2,6) and not any(k in chunks for k in (b'acTL',b'fcTL',b'fdAT',b'tRNS')))
        raw[a['sha256']]=data
    src=packet['source']
    if src is not None:
        need(exact(src,('bundleId','officialRequestId','sha256')) and bundle(src['bundleId']) and oid(src['officialRequestId']) and src['sha256']==spec['sourceSha256'] and src['bundleId']!=bid)
    qa=verify_pixels({'decomposition':spec,'assets':assets,'reference':{'sha256':spec['sourceSha256']}},raw.__getitem__)
    need(qa=={'parts':len(parts),'comparedPixels':3686400,'mismatchedPixels':0})
    row={k:packet[k] for k in ('title','scene','layers','assets','decomposition','publishedAt','masterSha256')}
    row.update(id=bid,revision=1,officialRequestId=parent)
    if src is not None:row['reference']=src
    with store.lock():
        assert_bundle_live(store,bid)
        pin=load(store,f'{BASE}/.pins/{parent}.json')
        need(valid_pin(pin) and pin['sha256']==packet['masterSha256'])
        index=load(store,CATALOG) or dict(schemaVersion=CATALOG_SCHEMA,itemIds=[],entries={})
        need(exact(index,('schemaVersion','itemIds','entries')) and index['schemaVersion']==CATALOG_SCHEMA and
             type(index['itemIds']) is list and type(index['entries']) is dict and set(index['itemIds'])==set(index['entries']))
        if src is not None:
            old=index['entries'].get(src['bundleId'])
            need(old is not None and old.get('officialRequestId')==src['officialRequestId'])
            referenced_source=store._read(store.layout_path(f'{BASE}/{src["bundleId"]}/source.json'),64*1024)
            need(sha(referenced_source)==old.get('sha256') and read_asset(store,src['bundleId'],src['sha256'])==raw[src['sha256']])
        dest=f'{BASE}/{bid}/source.json'; existing=load(store,dest)
        if existing is not None and existing!=row:
            raise Conflict('BACKGROUND_ADAPTIVE_IMMUTABLE_CONFLICT')
        entry={'sha256':sha(wire(row)),'revision':1,'officialRequestId':parent}
        if bid in index['entries'] and index['entries'][bid]!=entry:
            raise Conflict('BACKGROUND_ADAPTIVE_INDEX_CONFLICT')
        for asset_sha,data in raw.items():
            path=asset_path(bid,asset_sha)
            try:need(read_asset(store,bid,asset_sha)==data)
            except FileNotFoundError:store.write(store.layout_path(path),data)
        if existing is None:dump(store,dest,row)
        if bid not in index['entries']:
            index['entries'][bid]=entry
            index['itemIds']=sorted(index['entries'])
            dump(store,CATALOG,index)
    return dict(schemaVersion='ngs.background-layer-decomposition-publication.v1',officialRequestId=parent,
        bundleId=bid,sourceSha256=spec['sourceSha256'],manifestSha256=entry['sha256'],status='published',
        layerCount=len(parts),mismatchedPixels=0)

ADAPTIVE_ROUTE='/v1/workflow/background-decomposition/publish'
MAX_PACKAGE=48*1024*1024
ADAPTIVE_BODY_MAX=4*((MAX_PACKAGE+2)//3)+256*1024

def adaptive_http_publish(store,body):
    from background_layer_store import decode_png,call
    need(exact(body,('packet','master','files')) and type(body['packet']) is dict and type(body['files']) is dict)
    p=body['packet'];master=body['master']
    need(oid(p.get('parentId')) and valid_pin(master) and p.get('masterSha256')==master['sha256'] and len(body['files'])<=27)
    imgs={k:decode_png(v) for k,v in body['files'].items()}
    need(sum(map(len,imgs.values()))<=MAX_PACKAGE and all(digest(k) and sha(v)==k for k,v in imgs.items()))
    need(type(p.get('assets')) is list and set(imgs)=={a['sha256'] for a in p['assets']})
    proof=call(store,'pin',{'officialRequestId':p['parentId'],'design':master})
    need(proof==master)
    return publish_adaptive_set(store,p,lambda sha256,size:imgs[sha256])
