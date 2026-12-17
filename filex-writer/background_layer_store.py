"""Scoped filex storage for verified background layer PNGs and atomic catalog heads."""
import base64
import hashlib,math
import json
import os
import re
import time

import struct
from media_validation import _png
from background_layer_png import inspect_background_layer_png, MAX_BYTES, PROP_ATLAS_MAX_BYTES, RATIO_WIDTH, verify_adaptive_pixels, split_background_prop_sheet, verify_prop_atlas_alpha, compose_direction_background
from server import Conflict

ROUTE = '/v1/workflow/background-layers'
BASE = 'background-layers'
CATALOG = BASE + '/meta/content.json'
LAYER_DELETE_ROOT='canonical-files/binari/background-layers'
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
    suffix='-rendered' if v.get('atlasStage')=='render' else ''
    return f'{BASE}/{v["bundleId"]}/versions/{v["parentId"]}/{v["index"]:02d}-{v["id"]}{suffix}.json'

def rendered_archive_path(slot):
    return f'{BASE}/{slot["bundleId"]}/.prop-atlas-sources/{slot["parentId"]}/03-prop-sheet-rendered'

def rendered_legacy_path(slot):
    return slot_path({**slot,'atlasStage':'render'}).removesuffix('.json')

def store_rendered_source(store,slot,saved,raw):
    prefix=rendered_archive_path(slot)
    path=store.layout_path(prefix+'.png')
    try:
        need(store._read(path,MAX_BYTES)==raw)
    except FileNotFoundError:
        store.write(path,raw)
    save_immutable(store,prefix+'.json',saved)

def detail_prop_pieces(store,bundle,parent,digest_value):
    slot={'bundleId':bundle,'parentId':parent,'index':3,'id':'prop-sheet'}
    saved,atlas=read_image(store,slot)
    need(saved['receipt']['sha256']==digest_value)
    upscale=saved.get('atlasStage')=='upscale'
    native=read_image(store,{**slot,'atlasStage':'render'})[1] if upscale else None
    return list(split_background_prop_sheet(atlas,native=native))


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
    raw = store._read(store.layout_path(asset_path(bundle_id, digest_value)), PROP_ATLAS_MAX_BYTES)
    need(sha(raw) == digest_value)
    return raw


def valid_pin(row):
    return (exact(row, ('categoryId', 'sha256', 'markdown')) and row['categoryId'] in MASTER_TITLES and
            digest(row['sha256']) and type(row['markdown']) is str and
            row['markdown'].startswith('# '+MASTER_TITLES[row['categoryId']]+'\n') and
            0 < len(row['markdown'].encode()) <= 24000 and sha(row['markdown'].encode()) == row['sha256'])


def decode_png(b64,limit=MAX_BYTES):
    need(type(b64) is str and 0 < len(b64) <= 4*((limit+2)//3))
    raw = base64.b64decode(b64, validate=True)
    need(len(raw) <= limit)
    return raw


def slot_valid(p):
    return (type(p) is dict and bundle(p.get('bundleId')) and oid(p.get('parentId')) and
            type(p.get('index')) is int and 0 <= p['index'] <= 11 and layer_id(p.get('id')))


def receipt_for(slot, png, proof):
    return dict(schemaVersion=RECEIPT, status='published', childKey=child_key(slot['parentId'], slot['index']),
                parentId=slot['parentId'], bundleId=slot['bundleId'], index=slot['index'],
                path='binari/' + slot_path(slot), sha256=sha(png),
                originalSha256=slot['originalSha256'], masterSha256=slot['masterSha256'],
                width=proof['width'], height=proof['height'], alpha=proof['alpha'])


def matches_slot_ref(path,slot):
    current='binari/'+slot_path(slot)
    legacy=current.replace('binari/background-layers/','binari/cinematics/background-layer-sets/',1)
    return path in (current,legacy)


def read_image(store, slot):
    staged=slot.get('atlasStage')=='render'
    if staged:
        prefix=rendered_archive_path(slot)
        saved=load(store,prefix+'.json',4096)
        if saved is None:
            prefix=rendered_legacy_path(slot)
            saved=load(store,prefix+'.json',4096)
    else:
        saved=load(store,slot_path(slot),4096)
    if saved is None:
        raise FileNotFoundError('BACKGROUND_LAYER_RESULT_MISSING')
    receipt = saved['receipt']
    if receipt.get('status')=='skipped':
        need(slot['id'] in SKIP_ROLES and
             saved=={'receipt':receipt,'role':'near' if slot['id']=='whole-props' else slot['id'].split('-')[0]} and
             exact(receipt,('schemaVersion','status','reason','childKey','parentId','bundleId','index','path','originalSha256','masterSha256')) and
             receipt['schemaVersion']==RECEIPT and receipt['reason']==SKIP_ROLES[slot['id']] and
             all(receipt[k]==slot[k] for k in ('parentId','bundleId','index')) and
             matches_slot_ref(receipt['path'],slot) and
             receipt['childKey']==child_key(slot['parentId'],slot['index']) and
             digest(receipt['originalSha256']) and digest(receipt['masterSha256']))
        return saved, None
    need(matches_slot_ref(receipt['path'],slot) and
         receipt['index'] == slot['index'] and receipt['bundleId'] == slot['bundleId'] and
         receipt['parentId'] == slot['parentId'] and digest(receipt['sha256']) and
         receipt['childKey'] == child_key(slot['parentId'], slot['index']))
    stage=saved.get('atlasStage')
    need(slot.get('atlasStage',stage)==stage)
    if stage=='render':
        need(staged)
        raw=store._read(store.layout_path(prefix+'.png'),MAX_BYTES)
        need(sha(raw)==receipt['sha256'])
    else:
        raw = read_asset(store, slot['bundleId'], receipt['sha256'])
    info = inspect_background_layer_png(raw,saved.get('aspectRatio'),native_far=saved.get('nativeFar') is True,prop_atlas=stage=='upscale')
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


REPLACEMENT_SLOTS = {
    'far': ((1,'sky','far'),(2,'distant-scenery','middle')),
    'props': ((3,'prop-sheet','near'),),
}
REPLACEMENT_PROPS = ('scene-props','left-foreground-props','right-foreground-props')


def replacement_pending_path(bid):
    return f'{BASE}/.replacement-pending/{bid}.json'


def replacement_entry(row):
    return {'revision':row['revision'],'officialRequestId':row['officialRequestId'],'sha256':sha(wire(row))}


def published_replacement_target(store,bid,reference):
    row,entry=_placement_published(store,bid)
    need(row.get('depthGroup')=='detail-prop-sheet' and row.get('reference')==reference)
    return row,entry


def publish_image(store, packet):
    slot = packet.get('slot')
    ratio=slot.get('aspectRatio') if type(slot) is dict else None
    split=type(slot) is dict and 'splitReference' in slot
    group=slot.get('splitGroup','split-six') if split else None
    source_slot=slot.get('sourceSlot') if type(slot) is dict else None
    keys=('bundleId','parentId','index','id','role','originalSha256','masterSha256',*(('splitReference',) if split else ()),*(('splitGroup',) if group!='split-six' and split else ()))
    replacement='replaceSection' in slot if type(slot) is dict else False
    section=slot.get('replaceSection') if replacement else None
    if replacement:keys=(*keys,'replaceSection')
    if source_slot is not None:keys=(*keys,'sourceSlot')
    native_far=type(slot) is dict and 'nativeFar' in slot
    if native_far:keys=(*keys,'nativeFar')
    stage=slot.get('atlasStage') if type(slot) is dict else None
    if stage is not None:keys=(*keys,'atlasStage')
    skipped=exact(packet,('slot','skipped')) and packet['skipped'] in ('no_architecture','no_nature','no_props')
    need((skipped or exact(packet, ('slot','base64'))) and slot_valid(slot) and
         exact(slot,(*keys,'aspectRatio') if ratio is not None else keys) and
         (ratio is None or slot['index']>0 and ratio in RATIO_WIDTH) and
         slot['role'] in ROLES and digest(slot['masterSha256']) and
         (slot['id']=='original' and slot['role']=='original' and slot['originalSha256'] is None if slot['index']==0
          else slot['id']!='original' and slot['role']!='original' and digest(slot['originalSha256'])))
    if stage is not None:
        need(stage in ('render','upscale') and group=='detail-prop-sheet' and (slot['index'],slot['id'],slot['role'])==(3,'prop-sheet','near')
             and not skipped and ratio is None and not native_far and source_slot is None)
    need(not native_far or (slot['nativeFar'] is True and type(source_slot) is int and source_slot==1 and
         not split and ratio is None and slot['index'] in (4,5,6) and
         (slot['id'],slot['role'])==FRESH_SLOTS[slot['index']-1]))
    pin = load(store, f'{BASE}/.pins/{slot["parentId"]}.json')
    need(valid_pin(pin) and pin['sha256']==slot['masterSha256'])
    if slot['index']:
        if replacement:
            target,_=published_replacement_target(store,slot['bundleId'],slot.get('splitReference'))
            need(type(section) is str and (slot['index'],slot['id'],slot['role']) in REPLACEMENT_SLOTS.get(section,())
                 and split and group=='detail-prop-sheet' and ratio is None and source_slot is None and not skipped and not native_far
                 and pin['categoryId']==MASTER and target['officialRequestId']!=slot['parentId'])
            pending=load(store,replacement_pending_path(slot['bundleId']))
            if pending is not None and pending.get('parentId')!=slot['parentId']:
                raise Conflict('BACKGROUND_LAYER_PUBLICATION_IN_FLIGHT')
            pins=split_source_digests(store,slot['splitReference'],slot['bundleId'],group,slot=slot)
            need(slot['originalSha256']==pins[split_source_index(group,slot['index'])])
        elif group!='regenerate-three':
            parent, _ = read_image(store, {'bundleId':slot['bundleId'],'parentId':slot['parentId'],'id':'original','index':0})
        if replacement:
            pass
        elif split:
            need(group in SPLIT_SLOTS and pin['categoryId']==(VISION_MASTER if group in VISION_GROUPS else MASTER) and ratio is None and 1<=slot['index']<=len(SPLIT_SLOTS[group]) and (group=='regenerate-three' or (slot['id'],slot['role'])==SPLIT_SLOTS[group][slot['index']-1]))
            pins=split_source_digests(store,slot['splitReference'],slot['bundleId'],group,slot=slot)
            need((group=='regenerate-three' or parent['receipt']['sha256']==pins[0]) and slot['originalSha256']==pins[split_source_index(group,slot['index'])])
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
        need(not replacement and not split and source_slot is None)
    if skipped:
        need((group=='detail-eight' or not split and slot['id']=='whole-props' and slot['index']==3 and slot['role']=='near') and SKIP_ROLES.get(slot['id'])==packet['skipped'])
        receipt=dict(schemaVersion=RECEIPT,status='skipped',reason=packet['skipped'],
                     childKey=child_key(slot['parentId'],slot['index']),
                     path='binari/'+slot_path(slot),
                     **{k:slot[k] for k in ('parentId','bundleId','index','originalSha256','masterSha256')})
        saved={'receipt':receipt,'role':slot['role']}
        save_immutable(store,slot_path(slot),saved)
        return saved
    raw = decode_png(packet['base64'],PROP_ATLAS_MAX_BYTES if stage=='upscale' else MAX_BYTES)
    info = inspect_background_layer_png(raw,ratio,native_far=native_far,prop_atlas=stage=='upscale')
    if stage=='render':
        tuple(split_background_prop_sheet(raw,validate_only=True))
    if stage=='upscale':
        checkpoint,native=read_image(store,{**slot,'atlasStage':'render'})
        need(checkpoint['receipt']['originalSha256']==slot['originalSha256'] and
             checkpoint['receipt']['masterSha256']==slot['masterSha256'])
        verify_prop_atlas_alpha(native,raw)
    flex_alpha=slot['id']=='middle-props' and slot['role']=='middle' and group not in ('vision-six','vision-seven') and (split or source_slot==2)
    expected_alpha=('opaque','transparency') if flex_alpha else (('opaque',) if slot['role'] in ('original','far') else ('transparency',))
    need(info['alpha'] in expected_alpha)
    receipt = receipt_for(slot, raw, info)
    need(receipt['sha256'] != slot['originalSha256'])
    saved = {'receipt':receipt,'bytes':len(raw),'role':slot['role'],**({'aspectRatio':ratio} if ratio is not None else {}),
             **({'nativeFar':True} if native_far else {}), **({'replaceSection':section} if replacement else {}),**({'atlasStage':stage} if stage else {})}
    prior = load(store, slot_path(slot), 4096)
    if prior is not None and prior != saved:
        raise Conflict('BACKGROUND_LAYER_IMMUTABLE_CONFLICT')
    if stage=='render':
        store_rendered_source(store,slot,saved,raw)
        return saved
    path=asset_path(slot['bundleId'], receipt['sha256'])
    try:
        need(store._read(store.layout_path(path),PROP_ATLAS_MAX_BYTES)==raw)
    except FileNotFoundError:
        store.write(store.layout_path(path),raw)
    save_immutable(store, slot_path(slot), saved)
    return saved


def publish_set(store,packet):
    if 'replaceSection' in packet:
        return publish_detail_replacement(store,packet)
    if type(packet) is dict and bundle(packet.get('bundleId')) and load(store,replacement_pending_path(packet['bundleId'])):
        raise Conflict('BACKGROUND_LAYER_PUBLICATION_IN_FLIGHT')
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
    baseline=None
    for index,layer in enumerate([{'id':'original','role':'original'},*layers]):
        slot={**{k:packet[k] for k in ('parentId','bundleId')},'index':index,'id':layer['id']}
        try:
            saved, raw = read_image(store,slot);receipt=saved['receipt']
        except FileNotFoundError:
            if index!=0 or not grouped or group!='regenerate-three':raise
            raw=read_asset(store,reference['bundleId'],split_pins[0])
            info=inspect_background_layer_png(raw)
            pin=load(store,f'{BASE}/.pins/{packet["parentId"]}.json')
            need(valid_pin(pin) and pin['categoryId']==MASTER and info['alpha']=='opaque')
            baseline={**slot,'role':'original','originalSha256':None,'masterSha256':pin['sha256']}
            receipt=receipt_for(baseline,raw,info)
            saved={'receipt':receipt,'role':'original','bytes':len(raw)}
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
            prop_pieces=detail_prop_pieces(store,row['id'],packet['parentId'],assets[-1]['sha256'])
            gw, gh = struct.unpack_from('>II', ground, 16)
            pieces = [('whole-ground', ground, gw, gh), *prop_pieces]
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
    if baseline is not None:
        # Preserve the byte-identical original with the published set. The
        # archival receipt is not a workflow task and is never a render input.
        raw=read_asset(store,reference['bundleId'],baseline_digest:=split_pins[0])
        need(sha(raw)==baseline_digest)
        publish_image(store,{'slot':baseline,'base64':base64.b64encode(raw).decode('ascii')})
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


def protected_three_layer_baseline(row):
    # Only the original split is protected. Ownership comes from verified source.json,
    # not titles, dates, revision numbers, catalog order or surviving descendants.
    if any(row.get(field) for field in ('depthGroup','reference','decomposition','aspectRatio')):
        return False
    assets=row.get('assets') or []
    if not assets or (assets[0].get('id'),assets[0].get('role'))!=('original','original'):
        return False
    legacy=(('far','far'),('middle','middle'),('near','near'))
    layers=row.get('layers') or []
    slots=tuple((x.get('id'),x.get('role')) for x in layers)
    skipped=row.get('skippedLayers')
    spec=WHOLE_SPLIT_SLOTS if slots==WHOLE_SPLIT_SLOTS and not skipped else (
        WHOLE_SPLIT_SLOTS[:2] if slots==WHOLE_SPLIT_SLOTS[:2] and skipped=={'whole-props':'no_props'} else legacy)
    return any(tuple((a.get('id'),a.get('role')) for a in collection)==spec
               for collection in (row.get('previewAssets') or [],assets[1:]))


def _prepare_background_family_locked(store,command,catalog,store_delete):
    """Validate and unpublish one selected background and its bound result folders."""
    from single_target_delete import PinnedDeleteRejected
    bid=command['target']['path'];oid_=command['operationId'];expected=command['expected']
    pins={bid:{k:expected[k] for k in ('revision','officialRequestId')}}
    for member in expected['family']:
        pins[member['id']]={k:member[k] for k in ('revision','officialRequestId')}
    record_path=f'{BASE}/.deleted/family-{oid_}.json'
    record=load(store,record_path)
    need(record is None or record==command)
    entries=catalog['entries']
    if record is None or bid in entries:
        rows={}
        for ident,entry in entries.items():
            need(bundle(ident))
            raw=store._read(store.layout_path(f'{BASE}/{ident}/source.json'),64*1024)
            row=json.loads(raw)
            need(entry.get('sha256')==sha(raw) and row.get('id')==ident)
            rows[ident]=row
        root=rows.get(bid)
        if root is None or root.get('depthGroup') or root.get('reference'):
            raise PinnedDeleteRejected('whole background delete requires a main background')
        children={}
        for ident,row in rows.items():
            parent=(row.get('reference') or {}).get('bundleId')
            if parent is not None:children.setdefault(parent,[]).append(ident)
        family=[bid];seen={bid}
        for parent in family:
            for child in children.get(parent,[]):
                if child in seen:continue
                seen.add(child);family.append(child)
        if seen!=set(pins):
            raise PinnedDeleteRejected('background family changed; refresh and select it again')
        for ident,pin in pins.items():
            if load(store,replacement_pending_path(ident)) or not all(
                rows[ident].get(k)==v and entries[ident].get(k)==v for k,v in pin.items()
            ):
                raise PinnedDeleteRejected('background revision changed or is in publication')
    else:
        need(not any(ident in entries for ident in pins))
    commands={}
    for ident,pin in pins.items():
        step=command if ident==bid else {'operationId':'workflow.task.'+hash_parts([oid_,ident]),
            'target':{**command['target'],'path':ident},'expected':pin}
        frozen=load(store,f'{BASE}/.deleted/{ident}.json')
        need((bid in entries and (frozen is None or frozen==step)) or frozen==step)
        commands[ident]=step
    def commit():
        save_immutable(store,record_path,command)
        if bid in entries:
            for ident,step in commands.items():
                save_immutable(store,f'{BASE}/.deleted/{ident}.json',step)
            remaining={ident:entry for ident,entry in entries.items() if ident not in pins}
            dump(store,CATALOG,{**catalog,'entries':remaining,'itemIds':sorted(remaining)})
        for ident in sorted(set(pins)-{bid}):
            step=commands[ident]
            store_delete.remove_locked({'operationId':step['operationId'],'target':step['target']})
        return store_delete.remove_locked({'operationId':oid_,'target':command['target']})
    return commit


def remove_background_layer_folder(store,command):
    """Keep single-set protection separate from an explicit, pinned whole-background removal."""
    from types import SimpleNamespace
    from single_target_delete import PinnedDeleteRejected,SingleTargetDelete,validate_target
    try:
        need(exact(command,('operationId','target','expected')))
        target=validate_target(command['target']);expected=command['expected'];operation=command['operationId']
        need(target['root']==LAYER_DELETE_ROOT and target['kind']=='directory' and bundle(target['path'])
             and match(operation,r'workflow[.]task[.][a-f0-9]{64}') and
             (exact(expected,('revision','officialRequestId')) or exact(expected,('revision','officialRequestId','family')))
             and type(expected['revision']) is int and 1<=expected['revision']<2**53 and oid(expected['officialRequestId']))
        if 'family' in expected:
            members=expected['family']
            need(type(members) is list and len(members)<=256 and all(
                exact(pin,('id','revision','officialRequestId')) and bundle(pin['id']) and pin['id']!=target['path']
                and type(pin['revision']) is int and 1<=pin['revision']<2**53 and oid(pin['officialRequestId']) for pin in members))
            ids=[pin['id'] for pin in members]
            need(ids==sorted(set(ids)))
    except (ValueError,KeyError) as exc:raise PinnedDeleteRejected('layer delete binding') from exc
    bid=target['path'];marker=f'{BASE}/.deleted/{bid}.json'
    with store.lock():
        try:
            need(not load(store,replacement_pending_path(bid)))
            frozen=load(store,marker)
            need(frozen is None or frozen==command)
            catalog=load(store,CATALOG)
            need(exact(catalog,('schemaVersion','entries','itemIds')) and catalog['schemaVersion']==CATALOG_SCHEMA
                 and type(catalog['entries']) is dict and type(catalog['itemIds']) is list
                 and len(set(catalog['itemIds']))==len(catalog['itemIds']) and set(catalog['itemIds'])==set(catalog['entries']))
            store_delete=SingleTargetDelete(SimpleNamespace(root=store.layout_path(BASE)),LAYER_DELETE_ROOT)
            whole='family' in expected
            if whole:
                finish=_prepare_background_family_locked(store,command,catalog,store_delete)
            else:
                entry=catalog['entries'].get(bid)
                if entry is not None:
                    raw=store._read(store.layout_path(f'{BASE}/{bid}/source.json'),64*1024)
                    current=json.loads(raw)
                    need(entry.get('sha256')==sha(raw) and current.get('id')==bid and
                         all(current.get(k)==v and entry.get(k)==v for k,v in expected.items()))
                    if protected_three_layer_baseline(current):
                        raise PinnedDeleteRejected('initial 3-layer split is protected')
                    # Publication pins alone are lineage, not delete locks. Keep the ordinary comparison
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
        except PinnedDeleteRejected:
            raise
        except (FileNotFoundError,NotADirectoryError,ValueError,TypeError,KeyError,Conflict) as exc:
            raise PinnedDeleteRejected('stale layer set or unverified comparison assets before moving') from exc
        if whole:return finish()
        if frozen is None:dump(store,marker,command)
        # Publish the catalog change first: no canonical index points at the move.
        # The durable fence makes a retry after either step deterministic.
        if entry is not None:
            entries={key:value for key,value in catalog['entries'].items() if key!=bid}
            dump(store,CATALOG,{**catalog,'entries':entries,'itemIds':sorted(entries)})
        return store_delete.remove_locked({'operationId':operation,'target':target})


def assert_bundle_live(store,bid):
    if bundle(bid) and load(store,f'{BASE}/.deleted/{bid}.json') is not None:
        raise Conflict('BACKGROUND_LAYER_DELETED')


def direction_reference(store,packet):
    need(exact(packet,('bundleId','revision','officialRequestId','sha256')) and bundle(packet['bundleId']) and
         _placement_pin({k:packet[k] for k in ('revision','officialRequestId')}) and digest(packet['sha256']))
    bid=packet['bundleId']
    # Only one exact published family, never the original or unrelated plates.
    # Capture verified immutable bytes under the lock; do pixel work outside it.
    with store.lock():
        row,_=_placement_published(store,bid)
        if row['revision']!=packet['revision'] or row['officialRequestId']!=packet['officialRequestId']:
            raise FileNotFoundError('BACKGROUND_DIRECTION_REFERENCE_STALE')
        assets=row['previewAssets'] if 'previewAssets' in row else row['assets'][1:]
        slots=tuple((a.get('id'),a.get('role')) for a in assets)
        legacy=tuple((r,r) for r in ('far','middle','near'))
        valid_slots=slots in (legacy,WHOLE_SPLIT_SLOTS) or (slots==WHOLE_SPLIT_SLOTS[:2] and row.get('skippedLayers')=={'whole-props':'no_props'})
        if not valid_slots or hash_parts([a['sha256'] for a in assets])!=packet['sha256']:
            raise FileNotFoundError('BACKGROUND_DIRECTION_REFERENCE_UNAVAILABLE')
        plates=[]
        for asset in assets:
            need(33<=asset.get('bytes',0)<=MAX_BYTES)
            raw=store._read(store.layout_path(asset_path(bid,asset['sha256'])),MAX_BYTES)
            need(len(raw)==asset['bytes'] and sha(raw)==asset['sha256'])
            plates.append(raw)
    image=compose_direction_background(plates,5*1024*1024)
    return {'sourceSha256':packet['sha256'],'sha256':sha(image),'base64':base64.b64encode(image).decode('ascii'),
            'title':row['title']}


def call(store, operation, packet):
    if operation=='direction-reference':return direction_reference(store,packet)
    with store.lock():
        if operation=='archive':return archive(store,packet)
        if operation=='prop-reference':
            need(exact(packet,('bundleId','revision','officialRequestId','sha256')) and bundle(packet['bundleId']) and
                 _placement_pin({k:packet[k] for k in ('revision','officialRequestId')}) and digest(packet['sha256']))
            row,_=_placement_published(store,packet['bundleId'])
            originals=[a for a in row.get('assets',[]) if a.get('id')=='original' and a.get('role')=='original']
            if row['revision']!=packet['revision'] or row['officialRequestId']!=packet['officialRequestId'] or len(originals)!=1:
                raise FileNotFoundError('BACKGROUND_PROP_REFERENCE_STALE')
            original=originals[0];limit=8*1024*1024
            if original.get('sha256')!=packet['sha256'] or not 0<original.get('bytes',0)<=limit:
                raise FileNotFoundError('BACKGROUND_PROP_REFERENCE_STALE')
            raw=store._read(store.layout_path(asset_path(packet['bundleId'],packet['sha256'])),limit)
            need(len(raw)==original['bytes'] and sha(raw)==packet['sha256'] and raw.startswith(b'\x89PNG\r\n\x1a\n'))
            return {'sha256':packet['sha256'],'base64':base64.b64encode(raw).decode('ascii')}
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
            keys=('bundleId','parentId','index','id')
            stage=packet.get('atlasStage')
            need(exact(packet,(*keys,'atlasStage') if stage else keys) and slot_valid(packet) and
                 (stage is None or stage in ('render','upscale') and (packet['index'],packet['id'])==(3,'prop-sheet')))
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
    _placement_need(type(content) is dict and {'assets','canvas'} <= set(content) <= {'assets','canvas','collisionOverrides','actorPerspective','hillZones'} and
         exact(content['canvas'], ('width', 'height')) and
         all(type(n) is int for n in content['canvas'].values()) and content['canvas'] == {'width': 2560, 'height': 1440})
    if 'actorPerspective' in content:
        profile=content['actorPerspective']
        _placement_need(exact(profile,('start','end')) and all(
            exact(endpoint,('height','scale')) and type(endpoint['height']) is int and 0<=endpoint['height']<=1440 and
            type(endpoint['scale']) is int and 1<=endpoint['scale']<=400 for endpoint in profile.values()) and
            profile['start']['height']!=profile['end']['height'])
    for name,fields in (('collisionOverrides',('clearances','extra')),('hillZones',('left','right'))):
        if name not in content: continue
        regions=content[name]
        _placement_need(exact(regions,fields))
        for group in regions.values():
            _placement_need(type(group) is list and len(group) <= 16)
            for r in group:
                _placement_need((exact(r, ('x', 'y', 'width', 'height')) or exact(r, ('x', 'y', 'width', 'height', 'angle'))) and
                    all(type(v) is int for v in r.values()) and -180 <= r.get('angle', 0) <= 180 and
                    0 <= r['x'] and 0 <= r['y'] and 0 < r['width'] and 0 < r['height'] and
                    r['x'] + r['width'] <= 2560 and r['y'] + r['height'] <= 1440)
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
            angle=('angle',) if type(b) is dict and 'angle' in b else ()
            _placement_need(key.endswith('-props') and type(b) is dict and all(type(n) is int for n in b.values()) and abs(b.get('angle',0))<=180 and (exact(b,('start','end',*angle)) or exact(b,('start','end','left','right',*angle)) and 0<=b['left']<b['right']<=5120) and
                            0<=b['start']<b['end']<=2880)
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
        _placement_need(len(raw)==member['bytes'])
        if asset['id'] in REPLACEMENT_PROPS:
            _placement_need(len(raw)>=24 and raw[:8]==b'\x89PNG\r\n\x1a\n')
            w,h=struct.unpack_from('>II',raw,16)
            _placement_need((w,h)==(member['width'],member['height']) and 0<w<=5120 and 0<h<=2880)
        if 'heightBand' in asset:
            b=asset['heightBand']
            width,height=member['width'],member['height']
            _placement_need(b['end']<=height and b.get('right',width)<=width)



def placement_call(store, op, packet):
    fields = ('bundleId', 'revision') if op == 'revision' else ('bundleId', 'expected', 'officialRequestId', 'content')
    _placement_need(op in ('revision', 'metadata-update') and exact(packet, fields) and bundle(packet['bundleId']))
    bid = packet['bundleId']
    with store.lock():
        if load(store,replacement_pending_path(bid)):
            raise Conflict('BACKGROUND_LAYER_PUBLICATION_IN_FLIGHT')
        head = load(store, placement_receipt_path(bid))
        if op == 'revision':
            rev = packet['revision']
            _placement_need(_placement_coord(rev, 1, PLACEMENT_MAX_REV))
            current = head if head and head['revision'] == rev else None
            if current is None and head and head['revision'] > rev:
                current = load(store, placement_receipt_path(bid, rev))  # Existing published history, never written by new saves.
            if current is None:
                raise FileNotFoundError('BACKGROUND_PLACEMENT_REVISION_NOT_FOUND')
            return current
        expected, official = packet['expected'], packet['officialRequestId']
        _placement_need(_placement_pin(expected) and expected['revision'] < PLACEMENT_MAX_REV and oid(official) and official != expected['officialRequestId'])
        content = _placement_valid_content(packet['content'], bid)
        row, source = _placement_published(store, bid)
        rev = expected['revision'] + 1
        current_pin = head or source
        current_pin = head or source
        if head and head['source'] != source:
            raise Conflict('BACKGROUND_PLACEMENT_SOURCE_CHANGED')
        if head and all(head.get(k) == v for k, v in
                        {'officialRequestId': official, 'content': content, 'source': source, 'revision': rev}.items()):
            return head
        if any(current_pin[k] != expected[k] for k in ('revision', 'officialRequestId')):
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        _placement_verify_assets(store, row, content['assets'])
        state = {'schemaVersion': PLACEMENT_SCHEMA, 'projectId': 'binari', 'bundleId': bid,
                 'revision': rev, 'officialRequestId': official, 'updatedAt': time.time_ns() // 1_000_000,
                 'source': source, 'content': content}
        dump(store, placement_receipt_path(bid), state)
        return state


def _replacement_digests(row):
    return {a['sha256'] for a in [*row.get('assets',()),*row.get('placementAssets',())]}


def _unlink_durable(store, paths):
    parents=set()
    for relative in paths:
        path=store.layout_path(relative)
        try:
            path.unlink()
        except FileNotFoundError:
            continue
        parents.add(path.parent)
    for parent in parents:
        fd=os.open(parent,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)


def _retire_replaced_files(store,bid,parent,section,retired,previous_parent):
    base=f'{BASE}/{bid}'
    selected={f'{i:02d}-{name}.json' for i,name,_ in REPLACEMENT_SLOTS[section]}
    remove=[]
    versions=store.layout_path(base+'/versions')
    if versions.exists():
        for folder in versions.iterdir():
            if not oid(folder.name) or folder.name==parent:
                continue
            prefix=base+'/versions/'+folder.name
            version=prefix+'/source.json'
            row=load(store,version)
            if row is not None and _replacement_digests(row)&retired:
                remove.append(version)
            historical=folder.name==previous_parent or row is not None or load(
                store,f'{BASE}/.replacements/{folder.name}.json') is not None or load(
                store,prefix+'/00-original.json',4096) is not None
            for leaf in selected:
                path=prefix+'/'+leaf
                saved=load(store,path,4096)
                if not saved:
                    continue
                h=saved['receipt'].get('sha256')
                if historical and (folder.name==previous_parent or h in retired):
                    remove.append(path)
                    if leaf=='03-prop-sheet.json' and saved.get('atlasStage')=='upscale':
                        slot={'bundleId':bid,'parentId':folder.name,'index':3,'id':'prop-sheet','atlasStage':'render'}
                        legacy=rendered_legacy_path(slot)
                        if load(store,legacy+'.json',4096) is not None:
                            checkpoint,raw=read_image(store,slot)
                            store_rendered_source(store,slot,checkpoint,raw)
                            remove.extend(legacy+ext for ext in ('.json','.png'))
                elif not historical:
                    # A competing in-flight generation may have identical bytes.
                    retired.discard(h)
            # A prior transaction might have a different slot with identical bytes.
            # Keep its digest if that receipt is outside the replaced section.
            for path in store.layout_path(prefix).glob('*.json'):
                if path.name in selected or not match(path.name,r'[0-9]{2}-[a-z][a-z0-9-]{0,35}\.json'):
                    continue
                saved=load(store,prefix+'/'+path.name,4096)
                if saved:
                    retired.discard(saved.get('receipt',{}).get('sha256'))

    placements=store.layout_path(base+'/placements')
    if placements.exists():
        for path in placements.glob('*.json'):
            if not match(path.name,r'[0-9]{1,16}\.json'):
                continue
            relative=base+'/placements/'+path.name
            old=load(store,relative)
            if old and any(a['sha256'] in retired for a in old.get('content',{}).get('assets',())):
                remove.append(relative)
    remove.extend(asset_path(bid,d) for d in retired)
    _unlink_durable(store,remove)


def _replacement_layout(store,bid,row,entry,head):
    if not head:
        return None
    available={a['id']:a for a in [*row['assets'],*row['placementAssets']]}
    assets=[]
    for a in head['content']['assets']:
        next_asset={**a,'sha256':available[a['id']]['sha256']}
        # Earlier collider settings are defined in the source PNG pixels. Preserve
        # them only if they fit the replacement sprite; never silently clamp them.
        b=next_asset.get('heightBand')
        image=available[a['id']]
        if b and (b['end']>image['height'] or b.get('right',0)>image['width']):
            del next_asset['heightBand']
        assets.append(next_asset)
    content=_placement_valid_content({**head['content'],'assets':assets},bid)
    _placement_verify_assets(store,row,content['assets'])
    rev=max(head['revision'],entry['revision'])+1
    _placement_need(_placement_coord(rev,2,PLACEMENT_MAX_REV))
    return {**head,'source':{'bundleId':bid,**entry},'content':content,'revision':rev,
            'officialRequestId':row['officialRequestId'],'updatedAt':row['publishedAt']}


def publish_detail_replacement(store,packet):
    fields=('parentId','bundleId','expectedRevision','title','scene','layers','publishedAt','depthGroup','reference','replaceSection')
    need(exact(packet,fields) and oid(packet['parentId']) and bundle(packet['bundleId'])
         and type(packet['expectedRevision']) is int and 1<=packet['expectedRevision']<PLACEMENT_MAX_REV
         and packet['depthGroup']=='detail-prop-sheet' and type(packet['replaceSection']) is str
         and packet['replaceSection'] in REPLACEMENT_SLOTS and type(packet['publishedAt']) is int and packet['publishedAt']>0
         and type(packet['title']) is str and 0<len(packet['title'])<=105 and type(packet['scene']) is str and 0<len(packet['scene'])<=1400)
    bid,parent,section=packet['bundleId'],packet['parentId'],packet['replaceSection']
    required=REPLACEMENT_SLOTS[section]
    layers=packet['layers']
    need(type(layers) is list and len(layers)==len(required) and
         all(exact(layer,('id','role','direction')) and (layer['id'],layer['role'])==(name,role)
             and type(layer['direction']) is str and 0<len(layer['direction'])<=650
             for layer,(_,name,role) in zip(layers,required)))
    pin=sha(wire(packet))
    pending=replacement_pending_path(bid)
    done=f'{BASE}/.replacements/{parent}.json'
    completed=load(store,done)
    if completed is not None:
        need(completed=={'packetSha256':pin,'bundleId':bid,'parentId':parent})
        cat=load(store,CATALOG)
        row=load(store,f'{BASE}/{bid}/source.json')
        need(row and cat and row['officialRequestId']==parent and cat['entries'].get(bid)==replacement_entry(row))
        stale=load(store,pending)
        if stale is not None and stale.get('packetSha256')==pin:
            _unlink_durable(store,[pending])
        return row
    tx=load(store,pending)
    if tx is not None and tx['packetSha256']!=pin:
        raise Conflict('BACKGROUND_LAYER_PUBLICATION_IN_FLIGHT')
    if tx is None:
        current,prior=published_replacement_target(store,bid,packet['reference'])
        if prior['revision']!=packet['expectedRevision'] or prior['officialRequestId']==parent:
            raise Conflict('BACKGROUND_LAYER_REVISION_CONFLICT')
        # Validate the same pinned upstream far/prop planes as normal detail generation.
        pins=split_source_digests(store,packet['reference'],bid,'detail-prop-sheet')
        pinned=load(store,f'{BASE}/.pins/{parent}.json')
        need(valid_pin(pinned) and pinned['categoryId']==MASTER)
        need(current['assets'][0]['sha256']==pins[0])
        replacements={}
        previous_assets={a['id']:a for a in current['assets']}
        previous_placement={a['id']:a for a in current['placementAssets']}
        need(set(previous_placement)=={'whole-ground',*REPLACEMENT_PROPS})
        for i,name,role in required:
            saved,raw=read_image(store,{'parentId':parent,'bundleId':bid,'index':i,'id':name})
            receipt=saved['receipt']
            need(saved.get('replaceSection')==section and saved['role']==role and raw is not None and
                 receipt['status']=='published' and receipt['masterSha256']==pinned['sha256']
                 and receipt['originalSha256']==pins[split_source_index('detail-prop-sheet',i)])
            replacements[name]={'id':name,'role':role,'sha256':receipt['sha256'],'bytes':len(raw),
                                'width':receipt['width'],'height':receipt['height']}
        old={previous_assets[a]['sha256'] for a in replacements}
        placement=current['placementAssets']
        if section=='props':
            pieces=detail_prop_pieces(store,bid,parent,replacements['prop-sheet']['sha256'])
            need({k for k,_,_,_ in pieces}==set(REPLACEMENT_PROPS) and len(pieces)==len(REPLACEMENT_PROPS))
            updated={}
            for name,image,width,height in pieces:
                md=sha(image)
                try:
                    need(read_asset(store,bid,md)==image)
                except FileNotFoundError:
                    store.write(store.layout_path(asset_path(bid,md)),image)
                updated[name]={'id':name,'sha256':md,'bytes':len(image),'width':width,'height':height}
            old.update(previous_placement[k]['sha256'] for k in REPLACEMENT_PROPS)
            placement=[updated.get(a['id'],a) for a in current['placementAssets']]
        by_direction={a['id']:a for a in layers}
        row={**current,'assets':[replacements.get(a['id'],a) for a in current['assets']],
             'layers':[by_direction.get(a['id'],a) for a in current['layers']],
             'placementAssets':placement,'publishedAt':packet['publishedAt'],
             'revision':prior['revision']+1,'officialRequestId':parent}
        entry=replacement_entry(row)
        head=load(store,placement_receipt_path(bid))
        need(not head or head.get('source')==prior)
        rebase=_replacement_layout(store,bid,row,entry,head)
        tx={'packetSha256':pin,'parentId':parent,'prior':{k:prior[k] for k in ('revision','officialRequestId','sha256')},
            'row':row,'placement':rebase,'retired':sorted(old-_replacement_digests(row))}
        # Durable intent makes each interruption retryable without a second retirement.
        save_immutable(store,pending,tx)
    row=tx['row']
    cat=load(store,CATALOG)
    entry=replacement_entry(row)
    need(cat['entries'].get(bid) in (tx['prior'],entry))
    current_path=f'{BASE}/{bid}/source.json'
    active=load(store,current_path)
    need(active is not None and replacement_entry(active) in (tx['prior'],entry))
    save_immutable(store,f'{BASE}/{bid}/versions/{parent}/source.json',row)
    # Switch only to a fully verified next snapshot, then retire unreachable bytes
    # before acknowledging success. Other mutations cannot pass the pending fence.
    if active!=row:
        dump(store,current_path,row)
    if cat['entries'][bid]!=entry:
        dump(store,CATALOG,{**cat,'entries':{**cat['entries'],bid:entry}})
    if tx['placement']:
        dump(store,placement_receipt_path(bid),tx['placement'])
    _retire_replaced_files(store,bid,parent,section,set(tx['retired']),tx['prior']['officialRequestId'])
    save_immutable(store,done,{'packetSha256':pin,'bundleId':bid,'parentId':parent})
    _unlink_durable(store,[pending])
    return row


# Start-map membership and the sole global spawn use one Filex CAS head.
MAP_START_ROUTE = '/v1/workflow/map-start'
MAP_START_META = 'map-start/placement.json'
MAP_START_ASSETS = 'map-start/images'
MAP_START_SCHEMA = 'ngs.map-start-placement'
MAP_START_LIMIT = 512 * 1024

def map_start_valid_content(v):
    if not exact(v, ('layers', 'start')) or type(v['layers']) is not list or len(v['layers']) > 24:
        return False
    ids=set()
    for pin in v['layers']:
        if not (exact(pin, ('bundleId', 'placementRevision', 'placementOfficialRequestId')) and
                bundle(pin['bundleId']) and pin['bundleId'] not in ids and
                type(pin['placementRevision']) is int and 0 < pin['placementRevision'] < 2**53-1 and
                oid(pin['placementOfficialRequestId'])):
            return False
        ids.add(pin['bundleId'])
    start = v['start']
    return (start is None if not ids else exact(start,('bundleId','x','y')) and bundle(start['bundleId']) and
            start['bundleId'] in ids and all(type(start[k]) is int and 0 <= start[k] <= 1000 for k in ('x','y')))

def map_start_valid_expected(pin):
    return exact(pin, ('revision','officialRequestId')) and type(pin['revision']) is int and (
        pin['revision'] == 0 and pin['officialRequestId'] is None or
        0 < pin['revision'] < 2**53-1 and oid(pin['officialRequestId']))

MAP_PORTAL_META = 'map-start/portals.json'
MAP_PORTAL_SCHEMA = 'ngs.map-point-portals'

def valid_map_portals(value):
    if not exact(value, ('startMap','portals')) or not map_start_valid_expected(value['startMap']) or value['startMap']['revision']<1:
        return False
    rows=value['portals']
    if type(rows) is not list or len(rows)>96:
        return False
    ids=set()
    def point(p):
        return exact(p,('x','y')) and all(type(p[k]) is int and 0<=p[k]<=1000 for k in ('x','y'))
    for row in rows:
        if not (exact(row,('id','from','to','point','arrival','range')) and type(row['id']) is str and
                re.fullmatch(r'portal-[a-z0-9]{1,32}',row['id']) and row['id'] not in ids and
                bundle(row['from']) and bundle(row['to']) and row['from']!=row['to'] and
                point(row['point']) and point(row['arrival']) and type(row['range']) is int and 8<=row['range']<=360):
            return False
        ids.add(row['id'])
    return True

def map_start_need(ok):
    if not ok:
        raise ValueError('MAP_START_INVALID')

def map_start_capture(store, pin):
    bid=pin['bundleId']
    head=load(store, placement_receipt_path(bid))
    if not head or head.get('revision')!=pin['placementRevision'] or head.get('officialRequestId')!=pin['placementOfficialRequestId']:
        raise Conflict('MAP_START_PLACEMENT_STALE')
    row, source=_placement_published(store,bid)
    if row.get('depthGroup')!='detail-prop-sheet' or head.get('source')!=source:
        raise Conflict('MAP_START_PLACEMENT_STALE')
    placed=_placement_valid_content(head['content'],bid)['assets']
    known={a['id']:a for a in row['assets']+row.get('placementAssets',[])}
    files=[]
    for a in placed:
        f=known.get(a['id'])
        map_start_need(f and a['sha256']==f['sha256'])
        raw=read_asset(store,bid,f['sha256'])
        width=int.from_bytes(raw[16:20],'big');height=int.from_bytes(raw[20:24],'big')
        map_start_need(raw[:8]==b'\x89PNG\r\n\x1a\n' and width==f['width'] and height==f['height'] and len(raw)==f['bytes'])
        dst=store.layout_path(f"{MAP_START_ASSETS}/{f['sha256']}.png")
        try:
            old=store._read(dst,f['bytes'])
        except FileNotFoundError:
            store.write(dst,raw)
        else:
            map_start_need(sha(old)==f['sha256'])
        files.append({k:f[k] for k in ('id','sha256','width','height','bytes')})
    return {'binding':pin,'placement':head,'set':{**{k:row[k] for k in ('id','revision','officialRequestId','depthGroup')},
           'assets':files,'placementAssets':[]},'title':row['title']}

def map_portal_call(store, op, packet):
    with store.lock():
        head=load(store,MAP_PORTAL_META,MAP_START_LIMIT)
        if op=='revision':
            map_start_need(exact(packet,('target','revision')) and type(packet['revision']) is int and packet['revision']>0)
            if not head or head['revision']!=packet['revision']:
                raise FileNotFoundError('MAP_PORTAL_REVISION_NOT_FOUND')
            return head
        map_start_need(op=='metadata-update' and exact(packet,('target','expected','officialRequestId','content'))
                       and map_start_valid_expected(packet['expected']) and oid(packet['officialRequestId'])
                       and valid_map_portals(packet['content']))
        expected,official,content=packet['expected'],packet['officialRequestId'],packet['content']
        revision=expected['revision']+1
        if head and head['officialRequestId']==official:
            if head['revision']==revision and head['content']==content:
                return head
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        current={k:head[k] for k in ('revision','officialRequestId')} if head else {'revision':0,'officialRequestId':None}
        if current!=expected:
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        start=load(store,MAP_START_META,MAP_START_LIMIT)
        if not start or any(start.get(k)!=content['startMap'][k] for k in ('revision','officialRequestId')):
            raise Conflict('MAP_PORTAL_START_CHANGED')
        map_start_need(map_start_valid_content(start.get('content')))
        ids={pin['bundleId'] for pin in start['content']['layers']}
        if any(row['from'] not in ids or row['to'] not in ids for row in content['portals']):
            raise Conflict('MAP_PORTAL_UNKNOWN_MAP')
        state={'schemaVersion':MAP_PORTAL_SCHEMA,'projectId':'binari','revision':revision,'officialRequestId':official,'content':content}
        dump(store,MAP_PORTAL_META,state)
        return state


# Typed puzzle assembly format. Keep in the existing reviewed deploy module closure.

_puzzle_TARGET = 'puzzle-recipes'
_puzzle_SCHEMA = 'ngs.puzzle-production-catalog'
_puzzle_DESIGN = {'id':'binari.resonance-prologue','revision':1}
_puzzle_ROLES = ('bell','candle','relay','blocker','goal')
_puzzle_REQUIRED = ('bell','candle','blocker','goal')


def _puzzle_exact(v,keys):
    return type(v) is dict and set(v)==set(keys)


def _puzzle_id_valid(v):
    return type(v) is str and re.fullmatch(r'[a-z0-9-]{1,64}',v) is not None


def _puzzle_safe_revision(v):
    return type(v) is int and 0<v<2**53


def _puzzle_asset(v):
    return v is None or (_puzzle_exact(v,('propId','revision','sha256')) and _puzzle_id_valid(v['propId']) and
           _puzzle_safe_revision(v['revision']) and type(v['sha256']) is str and re.fullmatch(r'[a-f0-9]{64}',v['sha256']) is not None)


def _puzzle_role(recipe):
    key = recipe['design']['id']
    return next((r for r in _puzzle_ROLES if key == 'binari.resonance-' + r), None)


def _puzzle_recipe(v):
    if not (_puzzle_exact(v,('id','title','design','resources')) and _puzzle_id_valid(v['id']) and type(v['title']) is str and
            1<=len(v['title'].encode('utf-16-le'))//2<=80 and v['title'].strip()==v['title'] and
            not re.search(r'[\x00-\x1f\x7f]',v['title']) and _puzzle_exact(v['design'],('id','revision')) and
            type(v['design']['id']) is str and type(v['design']['revision']) is int and v['design']['revision']==1):
        return False
    role=_puzzle_role(v)
    if not role and v['design']!=_puzzle_DESIGN:
        return False
    return _puzzle_exact(v['resources'],_puzzle_ROLES) and all(
        _puzzle_exact(s,('on','off')) and _puzzle_asset(s['on']) and _puzzle_asset(s['off']) and
        (r not in ((role,) if role else _puzzle_REQUIRED) or s['on'] is not None) and
        (not role or r==role or s['on'] is None and s['off'] is None) for r,s in v['resources'].items())


def _puzzle_catalogue(v):
    return (_puzzle_exact(v,('recipes',)) and type(v['recipes']) is list and all(_puzzle_recipe(x) for x in v['recipes']) and
            len({x['id'] for x in v['recipes']})==len(v['recipes']))


def _puzzle_production(v):
    old=_puzzle_exact(v,('catalog','recipe'))
    if not (old or _puzzle_exact(v,('catalog','recipes','bindings'))):
        return False
    pin=v['catalog']
    if not (_puzzle_exact(pin,('revision','officialRequestId')) and _puzzle_safe_revision(pin['revision']) and
            type(pin['officialRequestId']) is str and re.fullmatch(r'request\.official\.[a-f0-9]{64}',pin['officialRequestId']) is not None):
        return False
    if old:
        return _puzzle_recipe(v['recipe']) and not _puzzle_role(v['recipe'])
    if not (_puzzle_catalogue({'recipes':v['recipes']}) and v['recipes'] and all(_puzzle_role(r) for r in v['recipes']) and
            type(v['bindings']) is list and v['bindings']):
        return False
    ids={r['id'] for r in v['recipes']}
    return (all(_puzzle_exact(b,('node','recipeId')) and _puzzle_id_valid(b['node']) and
                _puzzle_id_valid(b['recipeId']) and b['recipeId'] in ids for b in v['bindings']) and
            len({b['node'] for b in v['bindings']})==len(v['bindings']) and {b['recipeId'] for b in v['bindings']}==ids)


def _puzzle_matches(v,head):
    return (_puzzle_production(v) and type(head) is dict and head.get('schemaVersion')==_puzzle_SCHEMA and _puzzle_catalogue(head.get('content')) and
            all(head.get(k)==v['catalog'][k] for k in ('revision','officialRequestId')) and
            all(r in head['content']['recipes'] for r in (v['recipes'] if 'recipes' in v else [v['recipe']])))


def _puzzle_graphics_match(assembly):
    p=assembly.get('production')
    if not p:
        return True
    recipes={r['id']:r for r in p.get('recipes',())}
    nodes={b['node']:b['recipeId'] for b in p.get('bindings',())}
    seen=set()
    for puzzle in assembly['puzzles']:
        if 'placement' not in puzzle:
            continue
        placement=puzzle['placement']
        expected=[]
        for item in placement['pieces']:
            if nodes:
                recipe=recipes.get(nodes.get(item['id']))
                if not recipe or _puzzle_role(recipe)!=item['kind'] or item['id'] in seen:
                    return False
                seen.add(item['id'])
            else:
                recipe=p['recipe']
            slot=recipe['resources'][item['kind']]
            if slot['on'] or slot['off']:
                expected.append({'node':item['id'],'on':slot['on'],'off':slot['off']})
        if placement['graphics']!=expected:
            return False
    return not nodes or seen==set(nodes)


_ritual_TYPE = 'binari.ritual-assembly'
_ritual_PUZZLE = 'binari.ritual-resonance'
_ritual_EXTERNAL = 'binari.puzzle-result'
_ritual_TARGET = 'ritual-assembly'
_ritual_SCHEMA = 'ngs.ritual-assembly-placement'
_ritual_KINDS = {'bell': ('heading', 'spread', 'strength', 'range'), 'candle': (),
         'relay': ('minInput', 'gain', 'phase'), 'goal': ('required',),
         'blocker': ('radius', 'bottom', 'propId', 'transmission')}
_ritual_FROM = ('bell', 'candle', 'relay', 'in')
_ritual_TO = ('candle', 'relay', 'goal', 'out')


def _ritual_exact(v, keys):
    return type(v) is dict and set(v) == set(keys)


def _ritual_match(v, pattern):
    return type(v) is str and re.fullmatch(pattern, v) is not None


def _ritual_num(v, lo, hi):
    return type(v) in (int, float) and lo <= v <= hi and math.isfinite(v)


def _ritual_oid(v):
    return _ritual_match(v, r'request\.official\.[a-f0-9]{64}')


def _ritual_pin(v):
    return (_ritual_exact(v, ('revision', 'officialRequestId')) and type(v['revision']) is int
            and 0 < v['revision'] < 2**53-1 and _ritual_oid(v['officialRequestId']))


def _ritual_map_pin(v):
    return (_ritual_exact(v, ('bundleId', 'placementRevision', 'placementOfficialRequestId')) and
            _ritual_match(v['bundleId'], r'background\.layers\.[a-f0-9]{64}') and
            type(v['placementRevision']) is int and 0 < v['placementRevision'] < 2**53-1 and
            _ritual_oid(v['placementOfficialRequestId']))


def _ritual_short(v):
    return _ritual_match(v, r'[a-z0-9-]{1,64}')


def _ritual_acyclic(wires):
    degrees = {x: 0 for x in wires}
    for targets in wires.values():
        for t in targets:
            degrees[t] = degrees.get(t, 0) + 1
    queue = [x for x in degrees if degrees[x] == 0]
    for node in queue:
        for t in wires.get(node, ()):
            degrees[t] -= 1
            if degrees[t] == 0:
                queue.append(t)
    return len(queue) == len(degrees)


def _ritual_valid_piece(p, regions, r):
    k = p.get('kind') if type(p) is dict else None
    if (type(k) is not str or k not in _ritual_KINDS or
        not _ritual_exact(p, ('id', 'kind', 'map', 'x', 'y', 'h', 'active', *_ritual_KINDS[k])) or
        not _ritual_short(p['id']) or type(p['map']) is not str or p['map'] not in regions or
        not _ritual_num(p['x'], 0, 1000) or not _ritual_num(p['y'], 0, 1000) or
        not _ritual_num(p['h'], r['minHeight'], r['maxHeight']) or type(p['active']) is not bool):
        return False
    if k == 'bell':
        return (_ritual_num(p['heading'], 0, 360) and type(p['spread']) is int and
                p['spread'] in (60, 120, 180, 240, 300, 360) and
                _ritual_num(p['strength'], 0, 1000) and _ritual_num(p['range'], .25, 100))
    if k == 'relay':
        return _ritual_num(p['minInput'], 0, 10000) and _ritual_num(p['gain'], 0, 8) and _ritual_num(p['phase'], -180, 180)
    if k == 'blocker':
        return _ritual_num(p['transmission'], 0, 1) and _ritual_num(p['radius'], .05, 20) and _ritual_num(p['bottom'], 0, p['h']) and _ritual_match(p['propId'], r'[a-z0-9-]{0,64}')
    return k != 'goal' or _ritual_num(p['required'], 0, 10000)


def _ritual_valid(v, start=None, portals=None):
    try:
        return _ritual__valid(v, start, portals)
    except (TypeError, KeyError, ValueError, OverflowError):
        return False


def _ritual__valid(v, start, portals):
    if (not _ritual_exact(v, ('type', 'mapStart', 'portals', 'puzzles', 'effects', *(('production',) if type(v) is dict and 'production' in v else ()))) or v['type'] != _ritual_TYPE or ('production' in v and not _puzzle_production(v['production'])) or
        not _ritual_pin(v['mapStart']) or not _ritual_pin(v['portals']) or type(v['puzzles']) is not list or
        not v['puzzles'] or type(v['effects']) is not list):
        return False
    if start is not None or portals is not None:
        if (not start or not portals or any(start[k] != v['mapStart'][k] or portals[k] != v['portals'][k]
                for k in ('revision', 'officialRequestId')) or portals['content']['startMap'] != v['mapStart']):
            return False
    puzzles, dependencies, effect_targets = {}, {}, set()
    for puzzle in v['puzzles']:
        if (not _ritual_short(puzzle['id']) or puzzle['id'] in puzzles or type(puzzle['required']) is not bool):
            return False
        if puzzle['type'] == _ritual_EXTERNAL:
            if not _ritual_exact(puzzle, ('id','type','required','runtimeId')) or not _ritual_short(puzzle['runtimeId']):
                return False
            puzzles[puzzle['id']] = {}
            dependencies[puzzle['id']] = set()
            continue
        if not _ritual_exact(puzzle, ('id', 'type', 'required', 'placement')) or puzzle['type'] != _ritual_PUZZLE:
            return False
        p = puzzle['placement']
        if (not _ritual_exact(p, ('type', 'start', 'portals', 'maps', 'rules', 'pieces', 'links', 'modifiers', 'graphics')) or
            p['type'] != _ritual_PUZZLE or p['start'] != v['mapStart'] or p['portals'] != v['portals'] or
            type(p['maps']) is not list or not p['maps'] or not all(_ritual_map_pin(x) for x in p['maps']) or
            type(p['pieces']) is not list or type(p['links']) is not list or type(p['modifiers']) is not list or type(p['graphics']) is not list):
            return False
        regions = {x['bundleId'] for x in p['maps']}
        if len(regions) != len(p['maps']) or start and not regions.issubset({x['bundleId'] for x in start['content']['layers']}):
            return False
        r = p['rules']
        if (not _ritual_exact(r, ('grid', 'loss', 'wavelength', 'minHeight', 'maxHeight')) or
            not _ritual_num(r['grid'], .25, 5) or not _ritual_num(r['loss'], 0, 1) or not _ritual_num(r['wavelength'], .1, 100) or
            not _ritual_num(r['minHeight'], 0, 6) or not _ritual_num(r['maxHeight'], r['minHeight'], 20)):
            return False
        nodes, wires = {}, {}
        for n in p['pieces']:
            if not _ritual_valid_piece(n, regions, r) or n['id'] in nodes:
                return False
            nodes[n['id']] = n
        if not any(n['kind'] == 'goal' and n['active'] for n in nodes.values()):
            return False
        if portals:
            for t in portals['content']['portals']:
                if t['from'] in regions and t['to'] in regions:
                    out, into = 'out:'+t['id'], 'in:'+t['id']
                    nodes[out], nodes[into] = {'kind': 'out', 'map': t['from']}, {'kind': 'in', 'map': t['to']}
                    wires[out] = (into,)
        for link in p['links']:
            if not _ritual_exact(link, ('from', 'to')) or link['from'] == link['to'] or link['from'] in wires:
                return False
            a, b = nodes.get(link['from']), nodes.get(link['to'])
            if not portals:
                a = a or ({'kind':'in'} if _ritual_match(link['from'], r'in:portal-[a-z0-9]{1,32}') else None)
                b = b or ({'kind':'out'} if _ritual_match(link['to'], r'out:portal-[a-z0-9]{1,32}') else None)
            if not a or not b or a['kind'] not in _ritual_FROM or b['kind'] not in _ritual_TO or (a.get('map') and b.get('map') and a['map'] != b['map']):
                return False
            wires[link['from']] = (link['to'],)
        modified = set()
        for wire in p['modifiers']:
            if not _ritual_exact(wire, ('from','to')) or wire['from'] in modified:
                return False
            a, b = nodes.get(wire['from']), nodes.get(wire['to'])
            if not a or not b or a['kind']!='blocker' or b['kind']!='bell' or a['map']!=b['map']:
                return False
            modified.add(wire['from'])
        illustrated = set()
        for row in p['graphics']:
            if (not _ritual_exact(row, ('node','on','off')) or not _ritual_short(row['node']) or row['node'] not in nodes or
                    row['node'] in illustrated or not (row['on'] or row['off'])):
                return False
            for slot in ('on','off'):
                value = row[slot]
                if value is not None and (not _ritual_exact(value, ('propId','revision','sha256')) or not _ritual_short(value['propId']) or
                    type(value['revision']) is not int or not 0 < value['revision'] < 2**53-1 or not _ritual_match(value['sha256'],r'[a-f0-9]{64}')):
                    return False
            illustrated.add(row['node'])
        if not _ritual_acyclic(wires):
            return False
        puzzles[puzzle['id']] = nodes
        dependencies[puzzle['id']] = set()
    if not any(p['required'] and p['type']==_ritual_PUZZLE for p in v['puzzles']):
        return False
    for e in v['effects']:
        if (not _ritual_exact(e, ('sources', 'mode', 'targetPuzzle', 'target', 'active')) or
            e['mode'] not in ('all', 'any') or type(e['active']) is not bool or
            type(e['sources']) is not list or not e['sources'] or not _ritual_short(e['target']) or
            not puzzles.get(e['targetPuzzle'], {}).get(e['target']) or (e['targetPuzzle'],e['target']) in effect_targets):
            return False
        effect_targets.add((e['targetPuzzle'],e['target']))
        seen = set()
        for src in e['sources']:
            if (not _ritual_exact(src, ('puzzle', 'goal')) or src['puzzle'] not in puzzles or
                src['puzzle'] == e['targetPuzzle'] or (src['puzzle'],src['goal']) in seen or
                (src['goal'] is not None and puzzles[src['puzzle']].get(src['goal'], {}).get('kind') != 'goal')):
                return False
            seen.add((src['puzzle'],src['goal']))
            dependencies[src['puzzle']].add(e['targetPuzzle'])
    return _ritual_acyclic(dependencies) and _puzzle_graphics_match(v)

def puzzle_recipe_call(store,op,packet):
    path = 'map-start/'+_puzzle_TARGET+'.json'
    with store.lock():
        head=load(store,path,MAP_START_LIMIT)
        if op=='revision':
            map_start_need(exact(packet,('target','revision')) and type(packet['revision']) is int and packet['revision']>0)
            if not head or head['revision']!=packet['revision']:
                raise FileNotFoundError('PUZZLE_RECIPE_REVISION_NOT_FOUND')
            return head
        raise ValueError('PUZZLE_PRODUCTION_RETIRED')


def ritual_assembly_call(store, op, packet):
    path = 'map-start/'+_ritual_TARGET+'.json'
    with store.lock():
        head = load(store, path, MAP_START_LIMIT)
        if op == 'revision':
            map_start_need(exact(packet, ('target','revision')) and type(packet['revision']) is int and packet['revision']>0)
            if not head or head['revision'] != packet['revision']:
                raise FileNotFoundError('RITUAL_ASSEMBLY_REVISION_NOT_FOUND')
            return head
        map_start_need(op=='metadata-update' and exact(packet,('target','expected','officialRequestId','content'))
                       and map_start_valid_expected(packet['expected']) and oid(packet['officialRequestId'])
                       and _ritual_valid(packet['content']) and 'production' in packet['content'])
        expected, official, content = packet['expected'], packet['officialRequestId'], packet['content']
        revision = expected['revision']+1
        if head and head['officialRequestId']==official:
            if head['revision']==revision and head['content']==content:
                return head
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        current={k:head[k] for k in ('revision','officialRequestId')} if head else {'revision':0,'officialRequestId':None}
        if current!=expected:
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        start, portals = load(store, MAP_START_META, MAP_START_LIMIT), load(store, MAP_PORTAL_META, MAP_START_LIMIT)
        if not start or not portals or not _ritual_valid(content,start,portals):
            raise Conflict('RITUAL_MAP_OR_PORTAL_CHANGED')
        prior=(head or {}).get('content',{}).get('production')
        catalog=load(store,'map-start/puzzle-recipes.json',MAP_START_LIMIT)
        if prior!=content['production'] and not _puzzle_matches(content['production'],catalog):
            raise Conflict('PUZZLE_PRODUCTION_CHANGED')
        snapshots = {}
        for puzzle in content['puzzles']:
            if 'placement' not in puzzle:
                continue
            for pin in puzzle['placement']['maps']:
                bid=pin['bundleId']
                if bid in snapshots and snapshots[bid]['binding']!=pin:
                    raise Conflict('RITUAL_DETAIL_PLACEMENT_CHANGED')
                if bid not in snapshots:
                    snapshots[bid]=map_start_capture(store,pin)
            for piece in puzzle['placement']['pieces']:
                if piece['kind']=='blocker' and piece['propId']:
                    snapshot=snapshots[piece['map']]
                    if not any(a['id']==piece['propId'] and a['visible'] for a in snapshot['placement']['content']['assets']):
                        raise Conflict('RITUAL_BLOCKER_PROP_CHANGED')
        state={'schemaVersion':_ritual_SCHEMA,'projectId':'binari','revision':revision,'officialRequestId':official,
               'content':content,'snapshots':snapshots,
               'route':{'start':{k:start[k] for k in ('revision','officialRequestId','content')},'portals':portals}}
        map_start_need(len(wire(state))<=MAP_START_LIMIT)
        dump(store,path,state)
        return state

MAP_PRESENTATION_TARGET='map-presentation'
MAP_PRESENTATION_SCHEMA='ngs.map-presentation'
def valid_map_presentation(value):
    def bounded(x, lo, hi):
        return type(x) in (int,float) and lo <= x <= hi
    if not exact(value, ('mode','maps')) or value['mode'] not in ('2d','3d') or type(value['maps']) is not list or len(value['maps'])>24:
        return False
    seen=set()
    for row in value['maps']:
        if not exact(row, ('bundleId','strength','depthUnits','obstacles')) or not match(row['bundleId'],r'background[.]layers[.][a-f0-9]{64}') or row['bundleId'] in seen:
            return False
        if not bounded(row['strength'],0,1) or not (bounded(row['depthUnits'],0,0) or bounded(row['depthUnits'],8,72)) or type(row['obstacles']) is not list or len(row['obstacles'])>64:
            return False
        seen.add(row['bundleId'])
        for o in row['obstacles']:
            if not exact(o, ('shape','x','y','width','height','angle')) or o['shape'] not in ('box','ellipse') or not all(bounded(o[k],a,b) for k,a,b in (('x',0,2560),('y',0,1440),('width',1,2560),('height',1,1440),('angle',-180,180))) or o['x']+o['width']>2560 or o['y']+o['height']>1440:
                return False
    return True

def map_presentation_call(store,op,packet):
    path=MAP_START_META.rsplit('/',1)[0]+'/map-presentation.json'
    with store.lock():
        head=load(store,path,512*1024)
        if op=='revision':
            map_start_need(exact(packet,('target','revision')) and type(packet['revision']) is int and packet['revision']>0)
            if head is None or head['revision']!=packet['revision']:
                raise FileNotFoundError('MAP_PRESENTATION_REVISION_NOT_FOUND')
            return head
        map_start_need(op=='metadata-update' and exact(packet,('target','expected','officialRequestId','content')) and
           map_start_valid_expected(packet['expected']) and oid(packet['officialRequestId']) and valid_map_presentation(packet['content']))
        expected=packet['expected']; official=packet['officialRequestId']; content=packet['content']
        revision=expected['revision']+1
        if head and head['officialRequestId']==official:
            if head['revision']==revision and head['content']==content:
                return head
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        current={k:head[k] for k in ('revision','officialRequestId')} if head else {'revision':0,'officialRequestId':None}
        if current!=expected:
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        start=load(store,MAP_START_META,MAP_START_LIMIT)
        if not start or not {m['bundleId'] for m in content['maps']} <= {m['bundleId'] for m in start['content']['layers']}:
            raise Conflict('MAP_PRESENTATION_UNKNOWN_MAP')
        state={'schemaVersion':MAP_PRESENTATION_SCHEMA,'projectId':'binari','revision':revision,'officialRequestId':official,'content':content}
        dump(store,path,state)
        return state


SPATIAL_PUZZLE_SCHEMA='ngs.map-spatial-puzzles'

def _spatial_image_scale(n):
    return type(n)is int and (n==5 or 10<=n<=100 and n%10==0)

def spatial_puzzle_target(path):
    return type(path) is str and re.fullmatch(r'spatial-puzzles[.][a-f0-9]{64}',path) is not None

def valid_spatial_puzzles(v,path):
    def coord(n):
        return type(n) in (int,float) and -(2**53-1)/2 <= n <= (2**53-1)/2 and (n*2)%1==0
    if not (_puzzle_exact(v,('mapId','pieces')) and spatial_puzzle_target(path) and
            type(v['mapId']) is str and v['mapId']=='request.official.'+path[-64:] and type(v['pieces']) is list):
        return False
    seen=set()
    for row in v['pieces']:
        if not (_puzzle_exact(row,('id','bundleId','position','recipeId','design','resources',
                 *(k for k in ('imageScalePercent','inspectPortrait') if type(row)is dict and k in row))) and
                ('imageScalePercent' not in row or _spatial_image_scale(row['imageScalePercent'])) and
                ('inspectPortrait' not in row or row['inspectPortrait'] is True and _spatial_image_scale(row.get('imageScalePercent'))) and
                _puzzle_id_valid(row['id']) and row['id'] not in seen and _puzzle_id_valid(row['recipeId']) and
                type(row['bundleId']) is str and re.fullmatch(r'background[.]layers[.][a-f0-9]{64}',row['bundleId']) and
                _puzzle_exact(row['position'],('x','y','z')) and all(coord(n) for n in row['position'].values()) and
                _puzzle_exact(row['design'],('id','revision')) and type(row['design']['revision']) is int and
                row['design']['revision']==1 and _puzzle_role(row) and
                _puzzle_exact(row['resources'],('on','off')) and row['resources']['on'] is not None and
                all(_puzzle_asset(pin) for pin in row['resources'].values())):
            return False
        seen.add(row['id'])
    return True

def spatial_puzzle_call(store,op,packet):
    from map_store import get_catalog,map_base,deletion_marker,read_revision
    target=packet['target']
    path='map-start/'+target+'.json'
    with store.lock():
        head=load(store,path,64*1024)
        if op=='revision':
            map_start_need(exact(packet,('target','revision')) and type(packet['revision']) is int and packet['revision']>0)
            if not head or head['revision']!=packet['revision']:
                raise FileNotFoundError('SPATIAL_PUZZLE_REVISION_NOT_FOUND')
            return head
        map_start_need(op=='metadata-update' and exact(packet,('target','expected','officialRequestId','content')) and
                       map_start_valid_expected(packet['expected']) and oid(packet['officialRequestId']) and
                       valid_spatial_puzzles(packet['content'],target))
        expected,official,content=packet['expected'],packet['officialRequestId'],packet['content']
        revision=expected['revision']+1
        current={k:head[k] for k in ('revision','officialRequestId')} if head else {'revision':0,'officialRequestId':None}
        if head and head['officialRequestId']==official:
            if head['revision']==revision and head['content']==content:
                return head
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        if current!=expected:
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        map_id=content['mapId']
        catalog=get_catalog(store,'maps')
        entry=(catalog or {}).get('entries',{}).get(map_id)
        if not entry or deletion_marker(store,map_id).exists():
            raise Conflict('SPATIAL_PUZZLE_MAP_CHANGED')
        published=read_revision(store,map_base(store,map_id),entry['revision'])
        graph=published['graph']
        if graph.get('mode')!='3d' or not {r['bundleId'] for r in content['pieces']} <= {p['bundleId'] for p in graph['layers']}:
            raise Conflict('SPATIAL_PUZZLE_MAP_CHANGED')
        recipes=load(store,'map-start/puzzle-recipes.json',MAP_START_LIMIT)
        current_recipes={r['id']:r for r in recipes['content']['recipes']} if recipes else {}
        previous={r['id']:r for r in head['content']['pieces']} if head else {}
        for row in content['pieces']:
            old=previous.get(row['id'])
            if old and all(old[k]==row[k] for k in ('recipeId','design','resources')):
                continue
            recipe=current_recipes.get(row['recipeId'])
            if not recipe or recipe['design']!=row['design'] or recipe['resources'].get(_puzzle_role(recipe))!=row['resources']:
                raise Conflict('SPATIAL_PUZZLE_RECIPE_CHANGED')
        result={'schemaVersion':SPATIAL_PUZZLE_SCHEMA,'projectId':'binari','revision':revision,
                'officialRequestId':official,'content':content}
        map_start_need(len(wire(result))<=64*1024)
        dump(store,path,result)
        return result

def map_start_call(store, op, packet):
    map_start_need(type(packet) is dict)
    if spatial_puzzle_target(packet.get('target')):
        return spatial_puzzle_call(store,op,packet)
    if packet.get('target')==MAP_PRESENTATION_TARGET:
        return map_presentation_call(store,op,packet)
    if packet.get('target')=='puzzle-recipes':
        return puzzle_recipe_call(store,op,packet)
    if packet.get('target')=='ritual-assembly':
        return ritual_assembly_call(store,op,packet)
    if packet.get('target')=='portals':
        return map_portal_call(store,op,packet)
    with store.lock():
        head=load(store,MAP_START_META,MAP_START_LIMIT)
        if op=='revision':
            map_start_need(exact(packet,('revision',)) and type(packet['revision']) is int and packet['revision']>0)
            if head is None or head['revision']!=packet['revision']:
                raise FileNotFoundError('MAP_START_REVISION_NOT_FOUND')
            return head
        map_start_need(op=='metadata-update' and exact(packet,('expected','officialRequestId','content')) and
             map_start_valid_expected(packet['expected']) and oid(packet['officialRequestId']) and map_start_valid_content(packet['content']))
        expected=packet['expected']
        content=packet['content']
        official=packet['officialRequestId']
        revision=expected['revision']+1
        if head and head['officialRequestId']==official:
            if head['revision']==revision and head['content']==content:
                return head
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        current={k:head[k] for k in ('revision','officialRequestId')} if head else {'revision':0,'officialRequestId':None}
        if expected!=current:
            raise Conflict('FILE_UPDATE_REVISION_CONFLICT')
        available=(head or {}).get('snapshots',{})
        snapshots={}
        for pin in content['layers']:
            bid=pin['bundleId']
            existing=available.get(bid)
            snapshots[bid]=existing if existing and existing['binding']==pin else map_start_capture(store,pin)
        state={'schemaVersion':MAP_START_SCHEMA,'projectId':'binari','revision':revision,'officialRequestId':official,
               'content':content,'snapshots':snapshots}
        dump(store,MAP_START_META,state)
        return state
