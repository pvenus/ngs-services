"""Scoped filex storage for verified background layer PNGs and atomic catalog heads."""
import base64
import hashlib
import json
import os
import re
import time

import struct
from media_validation import _png
from background_layer_png import inspect_background_layer_png, MAX_BYTES, RATIO_WIDTH, verify_adaptive_pixels, split_background_prop_sheet
from server import Conflict

ROUTE = '/v1/workflow/background-layers'
BASE = 'background-layer-sets'
CATALOG = BASE + '/meta/content.json'
LAYER_DELETE_ROOT='canonical-files/binari/cinematics/background-layer-sets'
CATALOG_SCHEMA = 'ngs.background-layer-folder-catalog.v1'
MASTER = 'category.add.f32e8c81a6de299eb8dca2007545cdfc'
VISION_MASTER = 'category.add.2cf78db06e4c4db6b3dfab058936fd7d'
MASTER_TITLES = {MASTER: '배경(레이어) 디자인 설계', VISION_MASTER: '영안 배경 레이어 디자인 설계'}
RECEIPT = 'ngs.background-layer-published.v1'
SKIP_ROLES={'whole-props':'no_props','middle-props':'no_architecture','near-props':'no_architecture',
            'middle-background':'no_nature','near-background':'no_nature'}
ROLES = ('original', 'far', 'middle', 'near', 'occluder')


def need(ok):
    if not ok:
        raise ValueError('BACKGROUND_LAYER_STORAGE_INVALID')


def exact(v, fields):
    return type(v) is dict and set(v) == set(fields)


def match(v, pattern):
    return type(v) is str and re.fullmatch(pattern, v) is not None


def sha(v):
    return hashlib.sha256(v).hexdigest()


def digest(v):
    return match(v, '[a-f0-9]{64}')


def oid(v):
    return match(v, r'request\.official\.[a-f0-9]{64}')


def bundle(v):
    return match(v, r'background\.layers\.[a-f0-9]{64}')


def layer_id(v):
    return match(v, '[a-z][a-z0-9-]{0,35}')


def slot_path(v):
    return f'{BASE}/{v["bundleId"]}/versions/{v["parentId"]}/{v["index"]:02d}-{v["id"]}.json'


def asset_path(bundle_id, digest_value):
    return f'{BASE}/{bundle_id}/{digest_value}.png'


def hash_parts(values):
    return sha(json.dumps(values, ensure_ascii=False, separators=(',', ':')).encode())


def child_key(parent, index):
    return 'background.layer.' + hash_parts(['background.layer.workflow', parent, index])


def load(store, rel, maximum=1024*1024):
    try:
        return json.loads(store._read(store.layout_path(rel), maximum))
    except FileNotFoundError:
        return None


def wire(v):
    return (json.dumps(v, ensure_ascii=False, separators=(',', ':'), sort_keys=True)+'\n').encode()


def dump(store, rel, value):
    store.write(store.layout_path(rel),wire(value))


def save_immutable(store, rel, value):
    prior = load(store, rel)
    if prior is None:
        dump(store, rel, value)
    elif prior != value:
        raise Conflict('BACKGROUND_LAYER_IMMUTABLE_CONFLICT')


def read_asset(store, bundle_id, digest_value):
    raw = store._read(store.layout_path(asset_path(bundle_id, digest_value)), MAX_BYTES)
    need(sha(raw) == digest_value)
    return raw


def valid_pin(row):
    return (exact(row, ('categoryId', 'sha256', 'markdown')) and row['categoryId'] in MASTER_TITLES and
            digest(row['sha256']) and type(row['markdown']) is str and
            row['markdown'].startswith('# '+MASTER_TITLES[row['categoryId']]+'\n') and
            0 < len(row['markdown'].encode()) <= 24000 and sha(row['markdown'].encode()) == row['sha256'])


def decode_png(b64):
    need(type(b64) is str and 0 < len(b64) <= 4*((MAX_BYTES+2)//3))
    raw = base64.b64decode(b64, validate=True)
    need(len(raw) <= MAX_BYTES)
    return raw


def slot_valid(p):
    return (type(p) is dict and bundle(p.get('bundleId')) and oid(p.get('parentId')) and
            type(p.get('index')) is int and 0 <= p['index'] <= 11 and layer_id(p.get('id')))


def receipt_for(slot, png, proof):
    return dict(schemaVersion=RECEIPT, status='published', childKey=child_key(slot['parentId'], slot['index']),
                parentId=slot['parentId'], bundleId=slot['bundleId'], index=slot['index'],
                path='binari/cinematics/' + slot_path(slot), sha256=sha(png),
                originalSha256=slot['originalSha256'], masterSha256=slot['masterSha256'],
                width=proof['width'], height=proof['height'], alpha=proof['alpha'])


def read_image(store, slot):
    saved = load(store, slot_path(slot), 4096)
    if saved is None:
        raise FileNotFoundError('BACKGROUND_LAYER_RESULT_MISSING')
    receipt = saved['receipt']
    if receipt.get('status')=='skipped':
        need(slot['id'] in SKIP_ROLES and
             saved=={'receipt':receipt,'role':'near' if slot['id']=='whole-props' else slot['id'].split('-')[0]} and
             exact(receipt,('schemaVersion','status','reason','childKey','parentId','bundleId','index','path','originalSha256','masterSha256')) and
             receipt['schemaVersion']==RECEIPT and receipt['reason']==SKIP_ROLES[slot['id']] and
             all(receipt[k]==slot[k] for k in ('parentId','bundleId','index')) and
             receipt['path']=='binari/cinematics/'+slot_path(slot) and
             receipt['childKey']==child_key(slot['parentId'],slot['index']) and
             digest(receipt['originalSha256']) and digest(receipt['masterSha256']))
        return saved, None
    need(receipt['path'] == 'binari/cinematics/' + slot_path(slot) and
         receipt['index'] == slot['index'] and receipt['bundleId'] == slot['bundleId'] and
         receipt['parentId'] == slot['parentId'] and digest(receipt['sha256']) and
         receipt['childKey'] == child_key(slot['parentId'], slot['index']))
    raw = read_asset(store, slot['bundleId'], receipt['sha256'])
    info = inspect_background_layer_png(raw,saved.get('aspectRatio'),native_far=saved.get('nativeFar') is True)
    need(slot.get('aspectRatio',saved.get('aspectRatio'))==saved.get('aspectRatio'))
    need(saved['bytes'] == len(raw) and exact(info, ('width', 'height', 'alpha', 'hasVisiblePixels')) and
         all(info[k] == receipt[k] for k in ('width', 'height', 'alpha')))
    return saved, raw


SPLIT_SIX_SLOTS=(('sky','far'),('distant-scenery','middle'),('middle-path','middle'),
                 ('middle-props','middle'),('near-path','near'),('near-props','near'))


SPLIT_SEVEN_SLOTS=(*SPLIT_SIX_SLOTS[:2],('near-backdrop','middle'),*SPLIT_SIX_SLOTS[2:])
SPLIT_SLOTS={'regenerate-three':tuple((k,k) for k in ('far','middle','near')),'split-six':SPLIT_SIX_SLOTS,'detail-three':SPLIT_SIX_SLOTS,'detail-middle-three':(*SPLIT_SIX_SLOTS[:3],('middle-background','middle'),*SPLIT_SIX_SLOTS[3:]),'split-seven':SPLIT_SEVEN_SLOTS,'split-seven-far':SPLIT_SEVEN_SLOTS,'vision-six':SPLIT_SIX_SLOTS,'vision-seven':SPLIT_SEVEN_SLOTS}
SPLIT_SLOTS['detail-prop-sheet']=(*SPLIT_SIX_SLOTS[:2],('prop-sheet','near'))
SPLIT_SLOTS['detail-eight']=(*SPLIT_SLOTS['detail-middle-three'][:5],('near-background','near'),*SPLIT_SLOTS['detail-middle-three'][5:])
VISION_GROUPS=('vision-six','vision-seven')
FRESH_SLOTS=(('far','far'),('middle','middle'),('near','near'),*SPLIT_SEVEN_SLOTS)
FRESH_PROPS_FIRST=(*FRESH_SLOTS[:6],FRESH_SLOTS[7],FRESH_SLOTS[6],*FRESH_SLOTS[8:])
FRESH_WITH_BACKDROP=(*FRESH_PROPS_FIRST[:6],('middle-background','middle'),*FRESH_PROPS_FIRST[6:])
FRESH_DRAW=(*SPLIT_SEVEN_SLOTS[:3],('middle-background','middle'),*SPLIT_SEVEN_SLOTS[3:])
FRESH_SEQUENCE=(FRESH_SLOTS,FRESH_PROPS_FIRST,FRESH_WITH_BACKDROP)
STAGED_DEPTHS=(('far','far'),('near','near'),('middle','middle'))
def fresh_input(layer_id):
    if layer_id in ('far','middle','near'):return 0
    if layer_id in ('sky','distant-scenery','near-backdrop'):return 1
    return 2 if layer_id.startswith('middle-') else 3
# QHD composition coordinates, not source image dimensions. Historical padded files omit this.
FRESH_FAR_PLACEMENT={
    'sky':(0,'top'),
    'distant-scenery':(270,'center'),
    'near-backdrop':(480,'bottom'),
}


def split_source_index(group,index):
    if group=='detail-prop-sheet':return (0,1,1,3)[index]
    if group=='detail-eight':return (0,1,1,2,2,2,3,3,3)[index]
    if group in (*VISION_GROUPS,'regenerate-three'):return index
    if group=='detail-middle-three':return (0,1,1,2,2,2,3,3)[index]
    if group=='split-seven-far':return (0,1,1,1,2,2,3,3)[index]
    return (index+1)//2 if group in ('split-six','detail-three') else (0,1,1,2,2,2,3,3)[index]


WHOLE_SPLIT_SLOTS=(('far','far'),('whole-ground','middle'),('whole-props','near'))

def split_source_digests(store,reference,destination,group,*,slot=None,sequence=None):
    vision=group in VISION_GROUPS
    slots=(('original','original'),*SPLIT_SLOTS[group]) if vision else tuple((k,k) for k in ('original','far','middle','near'))
    whole_slots=(('original','original'),*WHOLE_SPLIT_SLOTS)
    if group=='detail-prop-sheet':slots=whole_slots
    need(exact(reference,('bundleId','officialRequestId','sha256')) and bundle(reference['bundleId']) and
         oid(reference['officialRequestId']) and digest(reference['sha256']) and reference['bundleId']!=destination)
    assert_bundle_live(store,reference['bundleId'])
    source=load(store,f'{BASE}/{reference["bundleId"]}/source.json')
    catalog=load(store,CATALOG)
    head=(catalog or {}).get('entries',{}).get(reference['bundleId'])
    assets=source.get('assets',[]) if isinstance(source,dict) else []
    if assets and not vision and source.get('previewAssets'):
        assets=[assets[0],*source['previewAssets']]
    if group=='regenerate-three':
        if tuple((a['id'],a['role']) for a in assets)==whole_slots:
            slots=whole_slots
        if slot is not None:
            need((slot['id'],slot['role'])==slots[slot['index']])
        if sequence is not None:
            need(sequence==slots[1:])
    need(type(source) is dict and type(head) is dict and sha(wire(source))==head.get('sha256') and
         source.get('officialRequestId')==reference['officialRequestId']==head.get('officialRequestId') and
         (source.get('depthGroup') in (('split-seven','split-seven-far') if group=='vision-seven' else ('split-six',) if vision else (None,'regenerate-three'))) and
         tuple((a['id'],a['role']) for a in assets)==slots and
         assets[0]['sha256']==reference['sha256'] and all(digest(a.get('sha256')) for a in assets))
    return [a['sha256'] for a in assets]


def publish_image(store, packet):
    slot = packet.get('slot')
    ratio=slot.get('aspectRatio') if type(slot) is dict else None
    split=type(slot) is dict and 'splitReference' in slot
    group=slot.get('splitGroup','split-six') if split else None
    source_slot=slot.get('sourceSlot') if type(slot) is dict else None
    keys=('bundleId','parentId','index','id','role','originalSha256','masterSha256',*(('splitReference',) if split else ()),*(('splitGroup',) if group!='split-six' and split else ()))
    if source_slot is not None:keys=(*keys,'sourceSlot')
    native_far=type(slot) is dict and 'nativeFar' in slot
    if native_far:keys=(*keys,'nativeFar')
    skipped=exact(packet,('slot','skipped')) and packet['skipped'] in ('no_architecture','no_nature','no_props')
    need((skipped or exact(packet, ('slot','base64'))) and slot_valid(slot) and
         exact(slot,(*keys,'aspectRatio') if ratio is not None else keys) and
         (ratio is None or slot['index']>0 and ratio in RATIO_WIDTH) and
         slot['role'] in ROLES and digest(slot['masterSha256']) and
         (slot['id']=='original' and slot['role']=='original' and slot['originalSha256'] is None if slot['index']==0
          else slot['id']!='original' and slot['role']!='original' and digest(slot['originalSha256'])))
    need(not native_far or (slot['nativeFar'] is True and type(source_slot) is int and source_slot==1 and
         not split and ratio is None and slot['index'] in (4,5,6) and
         (slot['id'],slot['role'])==FRESH_SLOTS[slot['index']-1]))
    pin = load(store, f'{BASE}/.pins/{slot["parentId"]}.json')
    need(valid_pin(pin) and pin['sha256']==slot['masterSha256'])
    if slot['index']:
        parent, _ = read_image(store, {'bundleId':slot['bundleId'],'parentId':slot['parentId'],'id':'original','index':0})
        if split:
            need(group in SPLIT_SLOTS and pin['categoryId']==(VISION_MASTER if group in VISION_GROUPS else MASTER) and ratio is None and 1<=slot['index']<=len(SPLIT_SLOTS[group]) and (group=='regenerate-three' or (slot['id'],slot['role'])==SPLIT_SLOTS[group][slot['index']-1]))
            pins=split_source_digests(store,slot['splitReference'],slot['bundleId'],group,slot=slot)
            need(parent['receipt']['sha256']==pins[0] and slot['originalSha256']==pins[split_source_index(group,slot['index'])])
        elif source_slot is not None:
            i=slot['index']
            need(not split and ratio is None and 4<=i<=11 and type(source_slot)is int and source_slot==fresh_input(slot['id']) and
                 any(len(seq)>=i and seq[i-1]==(slot['id'],slot['role']) for seq in FRESH_SEQUENCE) and pin['categoryId']==MASTER)
            source, _=read_image(store,{'bundleId':slot['bundleId'],'parentId':slot['parentId'],
                                       'index':source_slot,'id':FRESH_SLOTS[source_slot-1][0]})
            need(source['receipt']['sha256']==slot['originalSha256'])
        else:
            need(slot['index']<=7 and parent['receipt']['sha256']==slot['originalSha256'])
    else:
        need(not split and source_slot is None)
    if skipped:
        need((group=='detail-eight' or not split and slot['id']=='whole-props' and slot['index']==3 and slot['role']=='near') and SKIP_ROLES.get(slot['id'])==packet['skipped'])
        receipt=dict(schemaVersion=RECEIPT,status='skipped',reason=packet['skipped'],
                     childKey=child_key(slot['parentId'],slot['index']),
                     path='binari/cinematics/'+slot_path(slot),
                     **{k:slot[k] for k in ('parentId','bundleId','index','originalSha256','masterSha256')})
        saved={'receipt':receipt,'role':slot['role']}
        save_immutable(store,slot_path(slot),saved)
        return saved
    raw = decode_png(packet['base64'])
    info = inspect_background_layer_png(raw,ratio,native_far=native_far)
    flex_alpha=slot['id']=='middle-props' and slot['role']=='middle' and group not in ('vision-six','vision-seven') and (split or source_slot==2)
    expected_alpha=('opaque','transparency') if flex_alpha else (('opaque',) if slot['role'] in ('original','far') else ('transparency',))
    need(info['alpha'] in expected_alpha)
    receipt = receipt_for(slot, raw, info)
    need(receipt['sha256'] != slot['originalSha256'])
    saved = {'receipt':receipt,'bytes':len(raw),'role':slot['role'],**({'aspectRatio':ratio} if ratio is not None else {}),
             **({'nativeFar':True} if native_far else {})}
    path = asset_path(slot['bundleId'], receipt['sha256'])
    prior = load(store, slot_path(slot), 4096)
    if prior is not None and prior != saved:
        raise Conflict('BACKGROUND_LAYER_IMMUTABLE_CONFLICT')
    try:
        need(read_asset(store,slot['bundleId'],receipt['sha256'])==raw)
    except FileNotFoundError:
        store.write(store.layout_path(path),raw)
    save_immutable(store, slot_path(slot), saved)
    return saved


def publish_set(store,packet):
    base=('parentId','bundleId','expectedRevision','title','scene','layers','publishedAt')
    grouped='depthGroup' in packet or 'reference' in packet
    ratio=packet.get('aspectRatio')
    fields=(*base,'depthGroup','reference') if grouped else base
    need(exact(packet,(*fields,'aspectRatio') if ratio is not None else fields) and (ratio is None or grouped and ratio in RATIO_WIDTH) and
         oid(packet['parentId']) and bundle(packet['bundleId']) and
         type(packet['expectedRevision']) is int and packet['expectedRevision']>=0 and type(packet['publishedAt'])is int and
         packet['publishedAt']>0 and type(packet['title'])is str and 0<len(packet['title'])<=105 and
         type(packet['scene'])is str and 0<len(packet['scene'])<=1400 and type(packet['layers'])is list and
         (1 if grouped else 2)<=len(packet['layers'])<=(8 if packet.get('depthGroup')=='detail-eight' else 7 if packet.get('depthGroup') in ('split-seven','split-seven-far','vision-seven','detail-middle-three') else 6 if grouped else 11))
    layers=packet['layers'];assets=[];skipped_layers={};original=None;master=None;split_pins=None
    need(all(exact(layer,('id','role','direction')) and layer_id(layer['id']) and layer['id']!='original' and
             layer['role'] in ROLES[1:] and type(layer['direction'])is str and 0<len(layer['direction'])<=650 for layer in layers))
    if grouped:
        group,reference=packet['depthGroup'],packet['reference']
        need(exact(reference,('bundleId','officialRequestId','sha256')) and bundle(reference['bundleId']) and
             oid(reference['officialRequestId']) and digest(reference['sha256']))
        if group in SPLIT_SLOTS:
            need(ratio is None and packet['expectedRevision']==0 and
                 (group=='regenerate-three' or tuple((l['id'],l['role']) for l in layers)==SPLIT_SLOTS[group]))
            split_pins=split_source_digests(store,reference,packet['bundleId'],group,sequence=tuple((l['id'],l['role']) for l in layers))
        else:
            need(group in ('far','near') and
                 [l['role'] for l in layers]==(
                  ['far']+['middle']*(len(layers)-1) if group=='far' else ['near']*len(layers)) and
                 [l['id'] for l in layers]==[f'{group}-{i:02d}' for i in range(1,len(layers)+1)])
    sequence=tuple((l['id'],l['role']) for l in layers)
    staged=not grouped and sequence==STAGED_DEPTHS
    fresh=not grouped and sequence in FRESH_SEQUENCE
    need(len(layers)<=6 or grouped or fresh)
    names=[v['id'] for v in layers]
    indices=[ROLES.index(v['role']) for v in layers]
    need(len(set(names))==len(names) and (fresh or staged or indices==sorted(indices)))
    for index,layer in enumerate([{'id':'original','role':'original'},*layers]):
        slot={**{k:packet[k] for k in ('parentId','bundleId')},'index':index,'id':layer['id']}
        saved, raw = read_image(store,slot);receipt=saved['receipt']
        want=assets[fresh_input(layer['id'])]['sha256'] if fresh and index else split_pins[split_source_index(group,index)] if split_pins and index else original
        need(saved['role']==layer['role'] and receipt['originalSha256']==want and saved.get('aspectRatio')==(ratio if index else None) and
             (index==0 or receipt['masterSha256']==master))
        if receipt['status']=='skipped':
            need(grouped and group=='detail-eight' and index>0 or not grouped and sequence==(('far','far'),('whole-ground','middle'),('whole-props','near')) and index==3)
            skipped_layers[layer['id']]=receipt['reason']
            continue
        if index==0:original,master=receipt['sha256'],receipt['masterSha256']
        placement={}
        if saved.get('nativeFar') is True:
            need(fresh and index in (4,5,6) and layer['id'] in FRESH_FAR_PLACEMENT)
            top,align=FRESH_FAR_PLACEMENT[layer['id']]
            placement={'placement':{'x':0,'y':top,'width':2560,'height':960,'fit':'contain','alignY':align}}
        assets.append({'id':layer['id'],'role':layer['role'],'sha256':receipt['sha256'],'bytes':len(raw),**placement,
                       **({'width':receipt['width'],'height':receipt['height']} if grouped or fresh else {})})
    row={'id':packet['bundleId'],'title':packet['title'],'scene':packet['scene'],'layers':layers,
         'revision':packet['expectedRevision']+1,'publishedAt':packet['publishedAt'],'assets':assets,
         'officialRequestId':packet['parentId']}
    if skipped_layers:
        row['skippedLayers']=skipped_layers
        row['layers']=[layer for layer in layers if layer['id'] not in skipped_layers]
    if staged:
        row['layers']=[layers[i] for i in (0,2,1)]
        row['assets']=[assets[i] for i in (0,1,3,2)]
    if fresh:
        row['previewAssets']=assets[1:4]
        by_layer={l['id']:l for l in layers[3:]}
        by_asset={a['id']:a for a in assets[4:]}
        row['layers']=[by_layer[layer_id_] for layer_id_,_ in FRESH_DRAW if layer_id_ in by_layer]
        row['assets']=[assets[0],*(by_asset[layer_id_] for layer_id_,_ in FRESH_DRAW if layer_id_ in by_asset)]
    if grouped:
        need(original==reference['sha256'])
        row.update(depthGroup=group,reference=reference)
        if group in VISION_GROUPS:
            row['sourceLayerSha256']=dict(zip(names,split_pins[1:]))
        elif split_pins and group!='detail-prop-sheet':row['sourceDepthSha256']=dict(zip(('far','middle','near'),split_pins[1:]))
        if group=='detail-prop-sheet':
            ground = read_asset(store, reference['bundleId'], split_pins[2])
            atlas = read_asset(store, row['id'], assets[-1]['sha256'])
            gw, gh = struct.unpack_from('>II', ground, 16)
            pieces = [('whole-ground', ground, gw, gh), *split_background_prop_sheet(atlas)]
            row['placementAssets'] = []
            for name, image, width, height in pieces:
                md = sha(image)
                try:
                    need(read_asset(store, row['id'], md) == image)
                except FileNotFoundError:
                    store.write(store.layout_path(asset_path(row['id'], md)), image)
                row['placementAssets'].append({'id':name,'sha256':md,'bytes':len(image),'width':width,'height':height})
        if group=='split-seven-far':
            # Archive the common far source in this bundle but never make it a renderable slot.
            # This stays available even if the upstream set is subsequently archived.
            far_sha=split_pins[1]
            far_raw=read_asset(store,reference['bundleId'],far_sha)
            info=inspect_background_layer_png(far_raw)
            far_path=asset_path(packet['bundleId'],far_sha)
            try:
                need(read_asset(store,packet['bundleId'],far_sha)==far_raw)
            except FileNotFoundError:
                store.write(store.layout_path(far_path),far_raw)
            row['farSourceAsset']={'sha256':far_sha,'bytes':len(far_raw),'width':info['width'],'height':info['height']}
        if ratio is not None:row['aspectRatio']=ratio
    cat=load(store,CATALOG) or {'schemaVersion':CATALOG_SCHEMA,'itemIds':[],'entries':{}}
    need(exact(cat,('schemaVersion','itemIds','entries')) and cat['schemaVersion']==CATALOG_SCHEMA and
         type(cat['itemIds'])is list and type(cat['entries'])is dict and len(cat['itemIds'])<=512 and
         len(set(cat['itemIds']))==len(cat['itemIds']) and set(cat['itemIds'])==set(cat['entries']))
    bid=row['id'];prior=cat['entries'].get(bid)
    entry={'sha256':sha(wire(row)),'revision':row['revision'],'officialRequestId':row['officialRequestId']}
    current_path=f'{BASE}/{bid}/source.json'
    if prior==entry:
        need(load(store,current_path)==row)
        return row
    if (prior['revision'] if prior else 0)!=packet['expectedRevision']:
        raise Conflict('BACKGROUND_LAYER_REVISION_CONFLICT')
    catalog={**cat,'itemIds':[*cat['itemIds'],bid] if prior is None else cat['itemIds'],
         'entries':{**cat['entries'],bid:entry}}
    need(len(catalog['itemIds'])<=512 and len(wire(catalog))<=1024*1024)
    version=f'{BASE}/{bid}/versions/{row["officialRequestId"]}/source.json'
    save_immutable(store,version,row)
    # If interrupted before the final index update, exact retry adopts the same
    # immutable version and completes the head. Other revisions cannot pass CAS.
    active=load(store,current_path)
    if active is not None and active!=row and (prior is None or sha(wire(active))!=prior['sha256']):
        raise Conflict('BACKGROUND_LAYER_PUBLICATION_IN_FLIGHT')
    dump(store,current_path,row)
    dump(store,CATALOG,catalog)
    return row


def archive_path(parent):
    return f'{BASE}/.storage-quarantine/{parent}'


def assert_not_archived(store,parent):
    if load(store,archive_path(parent)+'/operation.json') is not None:
        raise Conflict('BACKGROUND_LAYER_CANCELLED')


def archive(store,packet):
    need(exact(packet,('parentId','bundleId')) and oid(packet['parentId']))
    parent, bundle_id=packet['parentId'],packet['bundleId']
    need(bundle_id=='background.layers.'+hash_parts(['background.layer.workflow',parent]))
    catalog=load(store,CATALOG)
    if catalog is not None:
        need(catalog.get('schemaVersion')==CATALOG_SCHEMA and type(catalog.get('entries')) is dict and type(catalog.get('itemIds')) is list)
        if bundle_id in catalog['entries'] or bundle_id in catalog['itemIds']:
            raise Conflict('BACKGROUND_LAYER_ALREADY_PUBLISHED')
    target=f'{BASE}/{bundle_id}'
    if store.layout_path(target+'/source.json').exists():
        raise Conflict('BACKGROUND_LAYER_PUBLICATION_IN_FLIGHT')
    root=archive_path(parent)
    proof={'ok':True,'parentId':parent,'bundleId':bundle_id,'archived':True}
    save_immutable(store,root+'/operation.json',proof)
    for source,destination in ((target,root+'/target'),(f'{BASE}/.pins/{parent}.json',root+'/pin.json')):
        src,dst=store.layout_path(source),store.layout_path(destination)
        if not src.exists():continue
        need(not dst.exists())
        os.rename(src,dst)
        for directory in {src.parent,dst.parent}:
            fd=os.open(directory,os.O_RDONLY)
            try:os.fsync(fd)
            finally:os.close(fd)
    return proof


def remove_background_layer_folder(store,command):
    """Delete exactly the selected published folder through the common recoverable move."""
    from types import SimpleNamespace
    from single_target_delete import PinnedDeleteRejected,SingleTargetDelete,validate_target
    try:
        need(exact(command,('operationId','target','expected')))
        target=validate_target(command['target']);expected=command['expected'];operation=command['operationId']
        need(target['root']==LAYER_DELETE_ROOT and target['kind']=='directory' and bundle(target['path'])
             and match(operation,r'workflow[.]task[.][a-f0-9]{64}') and exact(expected,('revision','officialRequestId'))
             and type(expected['revision']) is int and 1<=expected['revision']<2**53 and oid(expected['officialRequestId']))
    except (ValueError,KeyError) as exc:raise PinnedDeleteRejected('layer delete binding') from exc
    bid=target['path'];marker=f'{BASE}/.deleted/{bid}.json'
    with store.lock():
        try:
            frozen=load(store,marker,4096)
            need(frozen is None or frozen==command)
            catalog=load(store,CATALOG)
            need(exact(catalog,('schemaVersion','entries','itemIds')) and catalog['schemaVersion']==CATALOG_SCHEMA
                 and type(catalog['entries']) is dict and type(catalog['itemIds']) is list
                 and len(set(catalog['itemIds']))==len(catalog['itemIds']) and set(catalog['itemIds'])==set(catalog['entries']))
            entry=catalog['entries'].get(bid)
            if entry is not None:
                raw=store._read(store.layout_path(f'{BASE}/{bid}/source.json'),64*1024)
                current=json.loads(raw)
                need(entry.get('sha256')==sha(raw) and current.get('id')==bid and
                     all(current.get(k)==v and entry.get(k)==v for k,v in expected.items()))
                # Publication pins are lineage, not delete locks. Keep the ordinary comparison
                # pixels inside any surviving vision result before archiving its source.
                for other in catalog['itemIds']:
                    if other==bid:continue
                    need(bundle(other))
                    data=store._read(store.layout_path(f'{BASE}/{other}/source.json'),64*1024)
                    need(sha(data)==catalog['entries'][other].get('sha256'))
                    downstream=json.loads(data)
                    ref=downstream.get('reference')
                    if not ref or ref.get('bundleId')!=bid or downstream.get('depthGroup') not in VISION_GROUPS:
                        continue
                    paired=downstream.get('sourceLayerSha256')
                    need(type(paired) is dict and 1<=len(paired)<=8 and all(digest(v) for v in paired.values()))
                    own_digests={a['sha256'] for a in current.get('assets',[])}
                    need(ref.get('officialRequestId')==current['officialRequestId'] and
                         ref.get('sha256')==current['assets'][0]['sha256'] and set(paired.values())<=own_digests)
                    for value in set(paired.values()):
                        try:read_asset(store,other,value)
                        except FileNotFoundError:
                            store.write(store.layout_path(asset_path(other,value)),read_asset(store,bid,value))
            else:
                need(frozen is not None)
        except (FileNotFoundError,NotADirectoryError,ValueError,TypeError,KeyError,Conflict) as exc:
            raise PinnedDeleteRejected('stale layer set or unverified comparison assets before moving') from exc
        if frozen is None:dump(store,marker,command)
        # Publish the catalog change first: no canonical index points at the move.
        # The durable fence makes a retry after either step deterministic.
        if entry is not None:
            entries={key:value for key,value in catalog['entries'].items() if key!=bid}
            dump(store,CATALOG,{**catalog,'entries':entries,'itemIds':sorted(entries)})
        return SingleTargetDelete(SimpleNamespace(root=store.layout_path(BASE)),LAYER_DELETE_ROOT).remove_locked(
            {'operationId':operation,'target':target})


def assert_bundle_live(store,bid):
    if bundle(bid) and load(store,f'{BASE}/.deleted/{bid}.json',4096) is not None:
        raise Conflict('BACKGROUND_LAYER_DELETED')


def call(store, operation, packet):
    with store.lock():
        if operation=='archive':return archive(store,packet)
        if operation=='pin':
            need(exact(packet,('officialRequestId','design')) and oid(packet['officialRequestId']) and valid_pin(packet['design']))
            assert_not_archived(store,packet['officialRequestId'])
            path=f'{BASE}/.pins/{packet["officialRequestId"]}.json'
            pinned=load(store,path)
            if pinned is None:
                dump(store,path,packet['design']);pinned=packet['design']
            need(valid_pin(pinned))
            return pinned
        if operation=='pinned':
            need(exact(packet,('officialRequestId',)) and oid(packet['officialRequestId']))
            pin=load(store,f'{BASE}/.pins/{packet["officialRequestId"]}.json')
            if pin is None:raise FileNotFoundError('BACKGROUND_LAYER_PIN_MISSING')
            need(valid_pin(pin))
            return pin
        if operation=='publish':
            slot=packet.get('slot')
            if type(slot) is dict and oid(slot.get('parentId')):
                assert_not_archived(store,slot['parentId'])
                assert_bundle_live(store,slot.get('bundleId'))
            return publish_image(store,packet)
        if operation in ('result','source'):
            need(exact(packet,('bundleId','parentId','index','id')) and slot_valid(packet))
            row,raw=read_image(store,packet)
            if operation=='result':return row
            if raw is None:raise FileNotFoundError('BACKGROUND_LAYER_RESULT_MISSING')
            return {**row,'base64':base64.b64encode(raw).decode('ascii')}
        if operation=='set':
            if oid(packet.get('parentId')):
                assert_not_archived(store,packet['parentId'])
                assert_bundle_live(store,packet.get('bundleId'))
            return publish_set(store,packet)
        raise ValueError('BACKGROUND_LAYER_STORAGE_INVALID')


# Adaptive source-pixel bundle publication in the same canonical catalog.
RANGE=('far','middle','near')
DECOMP='ngs.background-layer-decomposition.v1'

def publish_adaptive_set(store, packet, asset_reader, verify_pixels=verify_adaptive_pixels):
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
    need(exact(body,('packet','master','files')) and type(body['packet']) is dict and type(body['files']) is dict)
    p=body['packet'];master=body['master']
    need(oid(p.get('parentId')) and valid_pin(master) and p.get('masterSha256')==master['sha256'] and len(body['files'])<=27)
    imgs={k:decode_png(v) for k,v in body['files'].items()}
    need(sum(map(len,imgs.values()))<=MAX_PACKAGE and all(digest(k) and sha(v)==k for k,v in imgs.items()))
    need(type(p.get('assets')) is list and set(imgs)=={a['sha256'] for a in p['assets']})
    proof=call(store,'pin',{'officialRequestId':p['parentId'],'design':master})
    need(proof==master)
    return publish_adaptive_set(store,p,lambda sha256,size:imgs[sha256])


# Revisioned placement metadata for published individual PNGs.
PLACEMENT_ROUTE = '/v1/workflow/background-placements'
PLACEMENT_SCHEMA = 'ngs.background-layer-placement.v1'
PLACEMENT_IDS = frozenset(('sky', 'distant-scenery', 'whole-ground', 'scene-props',
                 'left-foreground-props', 'right-foreground-props'))
PLACEMENT_MAX_REV = 2**53 - 1


def _placement_need(ok):
    if not ok:
        raise ValueError('BACKGROUND_PLACEMENT_INVALID')


def _placement_coord(v, low=-16384, high=16384):
    return type(v) is int and low <= v <= high


def _placement_pin(value):
    return exact(value, ('revision', 'officialRequestId')) and _placement_coord(value['revision'], 1, PLACEMENT_MAX_REV) and oid(value['officialRequestId'])


def _placement_valid_content(content, bid):
    _placement_need(exact(content, ('assets', 'canvas')) and exact(content['canvas'], ('width', 'height')) and
         all(type(n) is int for n in content['canvas'].values()) and content['canvas'] == {'width': 2560, 'height': 1440})
    assets = content['assets']
    _placement_need(type(assets) is list and len(assets) == len(PLACEMENT_IDS))
    seen = set()
    for asset in assets:
        fields = ('id', 'sourceBundleId', 'sha256', 'x', 'y', 'scale', 'visible')
        _placement_need(exact(asset, fields) or exact(asset, (*fields, 'heightBand')))
        key = asset['id']
        _placement_need(type(key) is str and key in PLACEMENT_IDS and key not in seen and bundle(asset['sourceBundleId']) and
             asset['sourceBundleId'] == bid and
             digest(asset['sha256']) and _placement_coord(asset['x']) and _placement_coord(asset['y']) and
             _placement_coord(asset['scale'], 1, 400) and type(asset['visible']) is bool)
        if 'heightBand' in asset:
            b=asset['heightBand']
            _placement_need(key.endswith('-props') and type(b) is dict and all(type(n) is int for n in b.values()) and (exact(b,('start','end')) or exact(b,('start','end','left','right')) and 0<=b['left']<b['right']<=4096) and
                            0<=b['start']<b['end']<=4096)
        seen.add(key)
    return content


def placement_receipt_path(bid, revision=None):
    return f'{BASE}/{bid}/' + ('placement.json' if revision is None else f'placements/{revision}.json')


def _placement_published(store, bid):
    assert_bundle_live(store, bid)
    catalog = load(store, CATALOG)
    row = load(store, f'{BASE}/{bid}/source.json')
    entry = (catalog or {}).get('entries', {}).get(bid)
    if not row or not entry:
        raise FileNotFoundError('BACKGROUND_PLACEMENT_SOURCE_NOT_FOUND')
    _placement_need(catalog.get('schemaVersion') == CATALOG_SCHEMA and bid in catalog.get('itemIds', ()) and row.get('id') == bid and
         entry == {'revision': row.get('revision'), 'officialRequestId': row.get('officialRequestId'), 'sha256': sha(wire(row))} and
         _placement_pin({k: entry[k] for k in ('revision', 'officialRequestId')}))
    return row, {'bundleId': bid, **entry}


def _placement_verify_assets(store, row, assets):
    _placement_need(row.get('depthGroup') == 'detail-prop-sheet')
    available = {a['id']: a for a in [*row['assets'], *row.get('placementAssets', ())]}
    for asset in assets:
        member = available.get(asset['id'])
        _placement_need(member is not None and member['sha256'] == asset['sha256'])
        try:
            raw = read_asset(store, row['id'], member['sha256'])
        except FileNotFoundError:
            raise Conflict('BACKGROUND_PLACEMENT_ASSET_MISSING') from None
        _placement_need(len(raw) == member['bytes'])
        if 'heightBand' in asset:
            b=asset['heightBand']
            width,height=struct.unpack_from('>II',raw,16)
            _placement_need(b['end']<=height and b.get('right',width)<=width)



def placement_call(store, op, packet):
    fields = ('bundleId', 'revision') if op == 'revision' else ('bundleId', 'expected', 'officialRequestId', 'content')
    _placement_need(op in ('revision', 'metadata-update') and exact(packet, fields) and bundle(packet['bundleId']))
    bid = packet['bundleId']
    with store.lock():
        head = load(store, placement_receipt_path(bid))
        if op == 'revision':
            rev = packet['revision']
            _placement_need(_placement_coord(rev, 1, PLACEMENT_MAX_REV))
            current = load(store, placement_receipt_path(bid, rev)) if head and head['revision'] >= rev else None
            if current is None:
                raise FileNotFoundError('BACKGROUND_PLACEMENT_REVISION_NOT_FOUND')
            return current
        expected, official = packet['expected'], packet['officialRequestId']
        _placement_need(_placement_pin(expected) and expected['revision'] < PLACEMENT_MAX_REV and oid(official) and official != expected['officialRequestId'])
        content = _placement_valid_content(packet['content'], bid)
        row, source = _placement_published(store, bid)
        rev = expected['revision'] + 1
        current_pin = head or source
        next_path = placement_receipt_path(bid, rev)
        prior_candidate = load(store, next_path)
        if head and head['source'] != source:
            raise Conflict('BACKGROUND_PLACEMENT_SOURCE_CHANGED')
        replay = prior_candidate is not None and all(prior_candidate.get(k) == v for k, v in
                   {'officialRequestId': official, 'content': content, 'source': source, 'revision': rev}.items())
        if replay and head and head['revision'] >= rev:
            return prior_candidate
        if any(current_pin[k] != expected[k] for k in ('revision', 'officialRequestId')) or prior_candidate and not replay:
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        _placement_verify_assets(store, row, content['assets'])
        state = prior_candidate or {'schemaVersion': PLACEMENT_SCHEMA, 'projectId': 'binari', 'bundleId': bid,
                                    'revision': rev, 'officialRequestId': official, 'updatedAt': time.time_ns() // 1_000_000,
                                    'source': source, 'content': content}
        if not prior_candidate:
            dump(store, next_path, state)
        dump(store, placement_receipt_path(bid), state)
        return state
