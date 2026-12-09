"""Immutable NPC I2V previews; one verified MP4 and metadata per request."""
import base64,datetime,hashlib,json,os,re,shutil,struct,tempfile
from server import Conflict
ROUTE='/v1/workflow/npc-i2v'
SCHEMA='ngs.npc-animation-i2v.v1'
RESULT='ngs.npc-animation-i2v-result.v1'
ID=r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}'
OID=r'request\.official\.[a-f0-9]{64}'
HASH=r'[0-9a-f]{64}'
def need(ok):
 if not ok:raise ValueError('NPC_I2V_CONTRACT')
def match(p,v):return type(v) is str and re.fullmatch(p,v) is not None
def sha(b):return hashlib.sha256(b).hexdigest()
def keys(v,k):return type(v) is dict and set(v)==set(k.split())
def canonical(v):return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def ref(npc,oid):return f'binari/npcs/{npc}/i2v-animations/{oid}/metadata.json'
REFERENCE_PATH=r'npcs/([A-Za-z0-9][A-Za-z0-9._-]{0,127})/assets/portraits/(?:expansions/(?:standard-(?:idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})|production/[a-z0-9][a-z0-9_-]{0,47})/(?:n|ne|se|s|sw|nw)/(?:original|quarter|pixel|sprite-quarter|sprite-pixel)\.png'
def valid_pin(r,npc):
 if keys(r,'referencePath sha256'):
  ref=r['referencePath']
  path=re.fullmatch(REFERENCE_PATH,ref) if type(ref)is str else None
  return path is not None and path[1]==npc and match(HASH,r['sha256'])
 return False
def validate(p):
 fields='schemaVersion projectId npcId name portrait motionPrompt'
 need(keys(p,fields+' '+ ' '.join(k for k in ('seed','fps','steps','frameCount') if k in p)) and
      ('seed' not in p or type(p['seed']) is int and 0<=p['seed']<2**48) and
      ('frameCount' not in p or type(p['frameCount']) is int and p['frameCount'] in range(17,82,4)) and
      ('fps' not in p or type(p['fps']) is int and p['fps'] in (16,24)) and
      ('steps' not in p or type(p['steps']) is int and p['steps'] in (4,8,12,16,20)) and p['schemaVersion']==SCHEMA and p['projectId']=='binari' and match(ID,p['npcId']))
 r=p['portrait']; name=p['name']; prompt=p['motionPrompt']
 need(valid_pin(r,p['npcId']))
 need(type(name)is str and 0<len(name.encode('utf-16-le'))<=180 and name.strip()==name and not re.search(r'[\x00-\x1f\x7f-\x9f]',name))
 need(type(prompt)is str and 0<len(prompt.encode('utf-16-le'))<=2000 and len(prompt.encode())<=2000 and prompt.strip()==prompt and
     not re.search(r'\bembedding:|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]',prompt,re.I))
 return p
def source(store,npc,pin):
 need(valid_pin(pin,npc))
 # Filex is already scoped to the NPC collection; strip only that fixed root.
 return checked_png(store.safe(pin['referencePath'].removeprefix('npcs/')),pin['sha256'])
def checked_png(item,expected):
 need(item.is_file() and item.stat().st_size<=8*1024*1024)
 b=item.read_bytes()
 need(b.startswith(b'\x89PNG\r\n\x1a\n') and sha(b)==expected)
 return b
def call(store,op,p):
 need(type(p)is dict and match(ID,p.get('npcId')))
 npc=p['npcId']
 if op=='source':
  need(keys(p,'npcId portrait'))
  pin=p['portrait'];need(valid_pin(pin,npc))
  with store.owner_lock(npc):b=source(store,npc,pin)
  return {'sha256':sha(b),'base64':base64.b64encode(b).decode('ascii')}
 oid=p.get('officialRequestId');need(match(OID,oid))
 root=store.safe(npc+'/i2v-animations'); folder=store.safe(npc+'/i2v-animations/'+oid)
 if op=='result':
  need(keys(p,'npcId officialRequestId'))
  with store.owner_lock(npc):
   m=json.loads(store.safe(f'{npc}/i2v-animations/{oid}/metadata.json').read_bytes())
   v=store.safe(f'{npc}/i2v-animations/{oid}/video.mp4').read_bytes()
   need(m['schemaVersion']==RESULT and m['npcId']==npc and m['officialRequestId']==oid and m['sha256']==sha(v) and m['bytes']==len(v))
  return m
 need(op=='publish' and keys(p,'npcId officialRequestId request artifact'))
 req=validate(p['request']);a=p['artifact']
 fps=req.get('fps',16);steps=req.get('steps',4);frame_count=req.get('frameCount',fps+1)
 need(req['npcId']==npc and type(a)is dict and keys(a,'base64 bytes sha256 mimeType width height fps frameCount '+' '.join(k for k in ('seed','steps') if k in a))
      and ('steps' not in req or 'steps' in a)
      and ('steps' not in a or type(a['steps']) is int and a['steps']==steps)
      and ('seed' not in req or a.get('seed')==req['seed'])
      and ('seed' not in a or (type(a['seed']) is int and a['seed']==req.get('seed',int(sha(('npc-i2v-seed-v1:'+oid).encode())[:12],16))))
      and a['mimeType']=='video/mp4' and match(HASH,a['sha256']) and type(a['bytes'])is int and 24<=a['bytes']<=8*1024*1024
      and all(type(a[k])is int for k in ('width','height','fps','frameCount')) and
      (a['width'],a['height'],a['fps'],a['frameCount'])==(480,480,fps,frame_count))
 raw=base64.b64decode(a['base64'],validate=True)
 need(len(raw)==a['bytes'] and raw[4:8]==b'ftyp' and sha(raw)==a['sha256'])
 record={**req,**{k:v for k,v in a.items() if k!='base64'},'schemaVersion':RESULT,'officialRequestId':oid,'profile':'wan2.2-i2v-a14b-q4-k-m-draft-square'}
 with store.owner_lock(npc):
  if folder.exists():
   m=json.loads(store.safe(f'{npc}/i2v-animations/{oid}/metadata.json').read_bytes())
   if {k:v for k,v in m.items() if k!='publishedAt'}!=record or store.safe(f'{npc}/i2v-animations/{oid}/video.mp4').read_bytes()!=raw:raise Conflict('NPC I2V request conflict')
   return m
  source(store,npc,req['portrait'])
  root.mkdir(exist_ok=True)
  record['publishedAt']=datetime.datetime.now(datetime.timezone.utc).isoformat()
  stage=__import__('pathlib').Path(tempfile.mkdtemp(prefix='.i2v-pending-',dir=root))
  try:
   store.write(stage/'video.mp4',raw)
   store.write(stage/'metadata.json',canonical(record))
   os.rename(stage,folder)
   fd=os.open(root,os.O_RDONLY)
   try:os.fsync(fd)
   finally:os.close(fd)
  finally:
   if stage.exists():shutil.rmtree(stage)
  return record

def remove_i2v(store,command):
 from single_target_delete import SingleTargetDelete,PinnedDeleteRejected
 logical='canonical-files/binari/npcs/animation-items'
 need(keys(command,'operationId target expected'))
 task=command['operationId']; t=command['target']; pin=command['expected']
 need(match(r'workflow\.task\.[a-f0-9]{64}',task) and keys(t,'root path kind') and t['root']==logical and
      t['kind']=='directory' and match(ID+'/'+OID,t['path']) and keys(pin,'officialRequestId sha256') and match(HASH,pin['sha256']))
 npc,oid=t['path'].split('/')
 need(pin['officialRequestId']==oid)
 rel=f'{npc}/i2v-animations/{oid}'
 move={'operationId':task,'target':{'root':logical,'path':rel,'kind':'directory'}}
 binding=sha(canonical(command))
 with store.owner_lock(npc),store.lock():
  store.require_no_migration()
  prior=store.receipt_path(task)
  if prior.exists():
   record=json.loads(prior.read_bytes())
   if record.get('npcI2vDeleteBinding')!=binding:raise PinnedDeleteRejected('NPC_I2V_DELETE_REPLAY_CHANGED')
  else:
   try:
    m=json.loads(store.safe(rel+'/metadata.json').read_bytes())
    v=store.safe(rel+'/video.mp4').read_bytes()
   except FileNotFoundError as e:raise PinnedDeleteRejected('NPC_I2V_DELETE_MISSING') from e
   if m.get('schemaVersion')!=RESULT or m.get('npcId')!=npc or m.get('officialRequestId')!=oid or m.get('sha256')!=pin['sha256'] or sha(v)!=pin['sha256']:
    raise PinnedDeleteRejected('NPC_I2V_DELETE_TARGET_CHANGED')
   record={'requestId':task,'npcI2vDeleteBinding':binding,'archiveVersion':store.reserve_archive_version()}
   store.write(prior,canonical(record))
  result=SingleTargetDelete(store,logical,archive='.versions',slot=record['archiveVersion']).remove_locked(move)
  return result


# Read-only verifier for already published automatic V2V scale ladders.
# Neither the planner nor Filex can produce new multi-tier results.
SCALE_TIERS = (1, 2, 4, 8)
SCALE_FILES = ('preview', *(f'frame-{i}' for i in range(16)))
SCALE_HASH = re.compile(r'[0-9a-f]{64}')
SCALE_PNG_LIMIT = 17 * 1024 * 1024
SCALE_PNG_HEADER = b'\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR'
SCALE_PNG_END = b'\x00\x00\x00\x00IEND\xaeB\x60\x82'


def scale_require(ok, code):
    if not ok:
        raise ValueError(code)


def scale_valid_address(scale, name):
    scale_require(type(scale) is int and scale in SCALE_TIERS and name in SCALE_FILES, 'SPRITE_SCALE_ASSET_ADDRESS')


def scale_file_name(scale, name, digest):
    scale_valid_address(scale, name)
    scale_require(isinstance(digest, str) and SCALE_HASH.fullmatch(digest), 'SPRITE_SCALE_ASSET_HASH')
    return f'scales/{scale}/{name}-{digest}.png'


def scale_check_png(content, scale, name, digest):
    expected = 1024 if name == 'preview' else 256 * scale
    limit = 8 * 1024 * 1024 if name == 'preview' else SCALE_PNG_LIMIT
    scale_require(type(content) is bytes and 57 <= len(content) <= limit
            and content.startswith(SCALE_PNG_HEADER) and content.endswith(SCALE_PNG_END)
            and struct.unpack('>IIBB', content[16:26]) == (expected, expected, 8, 6),
            'SPRITE_SCALE_ASSET_GEOMETRY')
    scale_require(hashlib.sha256(content).hexdigest() == digest, 'SPRITE_SCALE_ASSET_HASH')


def scale_verify_levels(folder, artifact):
    scale_require(type(artifact) is dict and set(artifact) ==
            {'columns', 'rows', 'frameCount', 'sourceWidth', 'sourceHeight', 'scaleLevels'}
            and tuple(artifact[k] for k in ('columns', 'rows', 'frameCount', 'sourceWidth', 'sourceHeight')) ==
            (4, 4, 16, 1024, 1024)
            and type(artifact['scaleLevels']) is list and len(artifact['scaleLevels']) == len(SCALE_TIERS),
            'SPRITE_SCALE_MANIFEST')
    for scale, level in zip(SCALE_TIERS, artifact['scaleLevels']):
        scale_require(type(level) is dict and set(level) == {'scale', 'width', 'height', 'preview', 'frames'}
                and type(level['scale']) is int and level['scale'] == scale
                and level['width'] == level['height'] == 256 * scale
                and type(level['frames']) is list and len(level['frames']) == 16, 'SPRITE_SCALE_MANIFEST')
        for name, info in zip(SCALE_FILES, [level['preview'], *level['frames']]):
            scale_require(type(info) is dict and set(info) == {'sha256', 'bytes'} and type(info['bytes']) is int,
                    'SPRITE_SCALE_MANIFEST')
            path = folder / scale_file_name(scale, name, info['sha256'])
            limit = 8 * 1024 * 1024 if name == 'preview' else SCALE_PNG_LIMIT
            scale_require(path.is_file() and path.stat().st_size == info['bytes'] <= limit,
                    'SPRITE_SCALE_ASSET_MISSING')
            scale_check_png(path.read_bytes(), scale, name, info['sha256'])


def _new_sprite_handler():
 """Immutable NPC sprite sheets, published atomically one direction at a time."""
 import base64
 import datetime
 import hashlib
 import json
 import os
 import re
 import shutil
 import struct
 import tempfile

 from server import Conflict
 ROUTE='/v1/workflow/npc-spritesheet'
 SCHEMA='ngs.npc-animation-spritesheet.v1'
 RESULT='ngs.npc-animation-spritesheet-result.v1'
 ID=r'(?:npc|character)\.[A-Za-z0-9][A-Za-z0-9._-]{0,120}'
 OID=r'request\.official\.[a-f0-9]{64}'
 HASH=r'[0-9a-f]{64}'
 POSE=r'(?:standard-(?:idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})'
 DIR=('n','ne','e','se','s','sw','w','nw')
 EDITION=('quarter','pixel')
 PUBLISHED_EDITION=(*EDITION,'source')
 REQUEST='schemaVersion projectId npcId name portraitName variants motionPrompt direction'
 MAX_PNG=5*1024*1024
 PNG=b'\x89PNG\r\n\x1a\n'

 def need(ok):
  if not ok:raise ValueError('NPC_SPRITESHEET_CONTRACT')
 def matches(p,v):return type(v)is str and re.fullmatch(p,v) is not None
 def sha(raw):return hashlib.sha256(raw).hexdigest()
 def keys(obj,names):return type(obj)is dict and set(obj)==set(names.split())
 def canonical(obj):return json.dumps(obj,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode()

 V2V=r'animation\.[a-f0-9]{64}'
 V2V_POSE=r'(?:standard-representative|named-[a-z0-9][a-z0-9_-]{0,47})'
 V2V_SOURCE='npcId portraitName direction variants v2vItemId'

 def validate(r):
  from_v2v=type(r)is dict and 'v2vItemId' in r
  need(keys(r,(REQUEST.replace('motionPrompt','v2vItemId')+(' v2vFrameCount' if 'v2vFrameCount' in r else '')) if from_v2v else REQUEST)
       and r['schemaVersion']==SCHEMA and r['projectId']=='binari' and matches(ID,r['npcId'])
       and matches(V2V_POSE if from_v2v else POSE,r['portraitName']) and r['direction'] in DIR)
  name=r['name']; variants=r['variants']
  need(type(variants)is list and 1<=len(variants)<=2 and all(k in EDITION for k in variants) and len(set(variants))==len(variants)
       and type(name)is str and name and name.strip()==name and len(name.encode('utf-16-le'))<=180
       and not re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]',name))
  if from_v2v:
   need(matches(V2V,r['v2vItemId']) and variants==['quarter'] and type(r.get('v2vFrameCount',16)) is int and r.get('v2vFrameCount',16) in (9,12,16))
  else:
   prompt=r['motionPrompt']
   need(type(prompt)is str and prompt and prompt.strip()==prompt and len(prompt.encode('utf-16-le'))<=2000 and len(prompt.encode())<=2000
        and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]',prompt))
  return r

 def checked_bytes(path,limit):
  size=path.stat().st_size
  need(0<size<=limit)
  raw=path.read_bytes()
  need(len(raw)==size)
  return raw

 def v2v_metadata(store,npc):
  meta=json.loads(checked_bytes(store.safe(npc+'/metadata.json'),8*1024*1024))
  need(meta.get('id')==npc)
  return meta

 def original_portrait(store,npc,meta,pose,captured_sha=None):
  need(matches(V2V_POSE,pose))
  if pose=='standard-representative':
   aid=meta.get('portraitSets',{}).get('representative',{}).get('portraitAssetId')
   relative=f'{npc}/assets/portraits/representative/portrait.png'
  else:
   key=pose[6:]
   aid=meta.get('namedPortraits',{}).get(key,{}).get('assetId')
   relative=f'{npc}/assets/portraits/{key}/image.png'
  need(matches(HASH+r'\.png',aid))
  raw=checked_bytes(store.safe(relative),MAX_PNG)
  digest=sha(raw)
  need(raw.startswith(PNG) and digest==aid[:-4])
  if captured_sha is not None and digest!=captured_sha:raise Conflict('NPC SpriteSheet original portrait changed')
  return {'referencePath':'npcs/'+relative,'sha256':digest,'direction':'center','stage':'original'},raw

 def v2v_source(store,npc,meta,item_id,direction,frame_index=None,requested_count=16):
  need(matches(V2V,item_id) and direction in DIR)
  item_root=f'{npc}/animation-items/{item_id}'
  item=json.loads(checked_bytes(store.safe(item_root+'/metadata.json'),128*1024))
  need(item==meta.get('animationItems',{}).get(item_id) and item.get('id')==item_id and item.get('npcId')==npc
       and item.get('schemaVersion')=='ngs.npc-animation-item.v1' and item.get('sourcePresentation')=='quarter'
       and set(item.get('directions',{}))==set(DIR))
  body=checked_bytes(store.safe(f'{item_root}/raw/{direction}.json'),256*1024)
  need(sha(body)==item['directions'][direction].get('rawSha256'))
  manifest=json.loads(body)
  count,w,h,frames=(manifest[k] for k in ('frameCount','width','height','frames'))
  need(manifest.get('schemaVersion')=='ngs.animation-native-png-sequence.v1' and manifest.get('npcId')==npc
       and manifest.get('generationId')==item.get('generationId') and manifest.get('direction')==direction
       and manifest.get('presetId')==item.get('motion') and type(count)is int and 16<=count<=1000
       and type(frames)is list and len(frames)==count and all(type(v)is int and 0<v<=4096 for v in (w,h)))
  need(type(requested_count)is int and requested_count in (9,12,16))
  step=requested_count-1
  indexes=[(i*(count-1)+step//2)//step for i in range(requested_count)]
  def frame(i):
   spec=frames[i]
   need(type(spec)is dict and spec.get('index')==i and matches(HASH,spec.get('sha256'))
        and spec.get('assetId')==spec['sha256']+'.png' and spec.get('mimeType')=='image/png'
        and type(spec.get('bytes'))is int and 0<spec['bytes']<=MAX_PNG)
   return {'index':i,'sha256':spec['sha256'],'width':w,'height':h}
  if frame_index is None:return [frame(i) for i in indexes]
  need(type(frame_index)is int and frame_index in indexes)
  spec=frame(frame_index)
  raw=checked_bytes(store.safe(f'{item_root}/assets/raw/{direction}/raw-{frame_index}.png'),MAX_PNG)
  need(len(raw)==frames[frame_index]['bytes'] and sha(raw)==spec['sha256']
       and raw.startswith(PNG+b'\x00\x00\x00\x0dIHDR') and struct.unpack('>II',raw[16:24])==(w,h))
  return {'frame':spec,'base64':base64.b64encode(raw).decode('ascii')}

 def origin(store,npc,pose,direction,variants=('quarter',),*,captured_sha=None):
  # Selection priority is only used when acquiring a source. On publication,
  # accept only the bytes recorded in the active job's bound checkpoint,
  # searched inside this NPC's allowed pose/direction sources. Never promote
  # to a newly published derivative and never accept a caller-supplied path.
  need(matches(ID,npc) and matches(POSE,pose) and direction in DIR)
  # Legacy and current six-way packs have no east or west references; use the
  # nearest front diagonal and preserve its actual direction in the receipt.
  used=[direction]+([{'e':'se','w':'sw'}[direction]] if direction in ('e','w') else [])
  paths=[f'expansions/{pose}']+([f'production/{pose[6:]}'] if pose.startswith('named-') else [])
  for actual in used:
   preferred=('sprite-pixel','sprite-quarter') if variants==['pixel'] else ('sprite-quarter','sprite-pixel')
   for stage in (*preferred,'original','quarter','pixel'):
    for family in paths:
     relative=f'{npc}/assets/portraits/{family}/{actual}/{stage}.png'
     path=store.safe(relative)
     if not path.is_file():continue
     need(0<path.stat().st_size<=MAX_PNG)
     raw=path.read_bytes()
     need(raw.startswith(PNG) and len(raw)<=MAX_PNG)
     digest=sha(raw)
     if captured_sha is not None and digest!=captured_sha:continue
     return {'referencePath':'npcs/'+relative,'sha256':digest,'direction':actual,'stage':stage},raw
  if captured_sha is not None:raise Conflict('NPC SpriteSheet portrait reference changed')
  raise FileNotFoundError('NPC direction portrait')

 geometry_fields=('width','height','columns','rows','frameCount')
 current_geometry=(1344,1056,3,3,9)
 legacy_geometry=(1600,1280,5,4,20)

 def checked_png(data,geometry):
  need(type(data)is bytes and 45<len(data)<=MAX_PNG and data[:16]==PNG+b'\x00\x00\x00\x0dIHDR'
       and struct.unpack('>IIBB',data[16:26])==(*geometry[:2],8,6) and data[-12:]==b'\x00\x00\x00\x00IEND\xaeB\x60\x82')
  return data

 def frame_name(variant,i):
  return 'frames/'+('pixel' if variant=='pixel' else 'raw')+'-'+str(i)+'.png'

 frame_layouts=((448,352,3,3,9),(448,448,4,3,12))
 # (columns, rows, square cell edge), used for every new paired publication.
 v2v_grids={9:(3,3,341),12:(4,3,295),16:(4,4,256)}

 def v2v_atlas(count,scale):
  c,r,side=v2v_grids[count]
  return (c*side*scale,r*side*scale)

 def v2v_frame_grid(count,scale):
  c,r,side=v2v_grids[count]
  return (side*scale,side*scale,c,r,count)

 def source_layout(paired):
  c,r=paired['columns'],paired['rows']
  base=paired['sourceSheet']
  sw,sh=base['width'],base['height']
  if (sw,sh)==v2v_atlas(c*r,1):
   return v2v_frame_grid(c*r,1)
  need((sw,sh)==(1024,1024))
  w,h=sw//c,sh//r
  if paired['width']==paired['height']:w=h=max(w,h)
  return (w,h,c,r,c*r)

 def frame_layout(a,*,edited=False):
  g=tuple(a.get(k) for k in geometry_fields)
  need(all(type(n)is int for n in g))
  if 'sourceFrameCount' in a:
   source=a['sourceFrameCount']
   need(edited and type(source)is int and 1<=g[-1]<source)
   g=(*g[:-1],source)
  if g in frame_layouts:
   need('sourceWidth' not in a and 'sourceHeight' not in a and 'upscaleFactor' not in a)
   return g
  w,h,c,r,n=g
  sw,sh=a.get('sourceWidth'),a.get('sourceHeight')
  factor=a.get('upscaleFactor',1)
  need(type(factor)is int and (factor==1 if 'upscaleFactor' not in a else (factor==4 and 0<w<=1024 and 0<h<=1024 or factor==2 and (sw,sh,w,h)==(2048,2048,1024,1024))))
  if factor==1 and n in v2v_grids and any((sw,sh)==v2v_atlas(n,x) and g==v2v_frame_grid(n,x) for x in (1,2)):
   return g
  need(((c,r,n)==(4,4,16) or factor==1 and (sw,sh) in ((1024,1024),(2048,2048)) and (c,r,n) in ((4,3,12),(3,3,9))) and type(sw)is int and type(sh)is int and 4<=sw<=4096 and 4<=sh<=4096 and
       sw*sh<=8_388_608 and ((w,h)==(sw//c*factor,sh//r*factor) or
        factor==1 and (sw,sh,c,r,n) in ((1024,1024,4,3,12),(2048,2048,4,3,12)) and
        w==h==max(sw//c,sh//r)))
  return g

 def verified_frame(a,geometry):
  need(keys(a,'base64 bytes sha256') and matches(HASH,a['sha256']) and type(a['bytes'])is int and
       0<a['bytes']<=MAX_PNG and type(a['base64'])is str and len(a['base64'])<=4*((MAX_PNG+2)//3))
  raw=checked_png(base64.b64decode(a['base64'],validate=True),geometry[:2])
  need(len(raw)==a['bytes'] and sha(raw)==a['sha256'])
  return raw

 def verified_artifacts(artifacts,variants,*,from_v2v=False,explicit_upscale=False,v2v_count=16,require_source=False,allow_source_frames=False):
  need(type(artifacts)is list and len(artifacts)==len(variants))
  content={}; details={}
  for variant,a in zip(variants,artifacts):
   if from_v2v or explicit_upscale:
    need(type(a)is dict and tuple(a.get(k) for k in geometry_fields)==
         ((1024,1024,4,4,16) if explicit_upscale else v2v_frame_grid(v2v_count,2))
         and (a.get('sourceWidth'),a.get('sourceHeight'))==((2048,2048) if explicit_upscale else v2v_atlas(v2v_count,2)) and 'frames' in a
         and (a.get('upscaleFactor')==2 if explicit_upscale else 'upscaleFactor' not in a))
   if type(a)is dict and 'frames' in a:
    extra=' sourceWidth sourceHeight' if from_v2v or a.get('frameCount')==16 else ''
    if explicit_upscale:extra+=' upscaleFactor'
    paired='sourceSheet' in a
    materialized='sourceFrames' in a
    need(not materialized or paired and allow_source_frames)
    need((not require_source or paired) and (not paired or from_v2v and not explicit_upscale)
         and keys(a,'variant frames width height columns rows frameCount'+extra+(' sourceSheet' if paired else '')+(' sourceFrames' if materialized else '')) and a['variant']==variant)
    if paired:
     base=a['sourceSheet']
     atlas=v2v_atlas(v2v_count,1)
     need(keys(base,'width height base64 bytes sha256') and (base['width'],base['height'])==atlas)
     content['source-sheet']=verified_frame({k:base[k] for k in ('bytes','sha256','base64')},atlas)

    if materialized:
     grid=v2v_frame_grid(v2v_count,1)
     need(type(a['sourceFrames']) is list and len(a['sourceFrames'])==v2v_count)
     content['source']=[verified_frame(frame,grid) for frame in a['sourceFrames']]

    g=frame_layout(a)
    need(type(a['frames'])is list and len(a['frames'])==g[-1])
    content[variant]=[verified_frame(frame,g) for frame in a['frames']]
    details[variant]={k:a[k] for k in (*geometry_fields,*extra.split())}
    if paired:details[variant]['sourceSheet']={k:base[k] for k in ('width','height','bytes','sha256')}
    details[variant]['frames']=[{'sha256':f['sha256'],'bytes':f['bytes']} for f in a['frames']]
    continue
   need(keys(a,'variant base64 sha256 bytes width height columns rows frameCount') and a['variant']==variant
        and matches(HASH,a['sha256']) and all(type(a[k])is int for k in ('bytes','width','height','columns','rows','frameCount'))
        and tuple(a[k] for k in geometry_fields)==current_geometry
        and 0<a['bytes']<=MAX_PNG and type(a['base64'])is str and len(a['base64'])<=4*((MAX_PNG+2)//3))
   raw=checked_png(base64.b64decode(a['base64'],validate=True),current_geometry)
   need(len(raw)==a['bytes'] and sha(raw)==a['sha256'])
   content[variant]=raw
   details[variant]={k:v for k,v in a.items() if k not in ('base64','variant')}
  need(all('frames' in m for m in details.values()) or len(set(m.get('sha256') for m in details.values()))==len(variants))
  return content,details

 def media_name(record,variant):
  return (variant+'-'+record['artifacts'][variant]['sha256']+'.png') if record.get('edit') else variant+'.png'

 UPSCALE_REQUEST='schemaVersion projectId npcId name sourceItemId direction sourceVariant sourceFrameSha256'

 def upscale_storage(store,op,p,root,npc,oid):
  extra={'upscale-source':'','upscale-asset':' manifestSha256 index','upscale-publish':' manifestSha256 artifact','upscale-result':''}
  need(op in extra and keys(p,'npcId officialRequestId request'+extra[op]))
  request=p['request']
  need(keys(request,UPSCALE_REQUEST) and request['schemaVersion']=='ngs.npc-animation-spritesheet-upscale'
       and request['projectId']=='binari' and request['npcId']==npc
       and type(request['name']) is str and 0<len(request['name'].encode('utf-16-le'))<=180 and request['name'].strip()==request['name']
       and not re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]',request['name'])
       and request['direction'] in DIR and request['sourceVariant']=='quarter'
       and matches(OID,request['sourceItemId']) and request['sourceItemId']!=oid
       and type(request['sourceFrameSha256']) is list and len(request['sourceFrameSha256'])==16
       and all(matches(HASH,h) for h in request['sourceFrameSha256']))
  src,d,v=(request[k] for k in ('sourceItemId','direction','sourceVariant'))
  folder=store.safe(root+'/'+d+'/'+v)
  source=f'{npc}/spritesheets/{src}/{d}/{v}'
  with store.owner_lock(npc):
   with store.lock():pass
   if op=='upscale-result' or op=='upscale-publish' and folder.exists():
    result=read_one(store,npc,oid,d,v)
    proof=result.get('upscaleSource')
    need(keys(proof,'itemId direction variant manifestSha256') and proof['itemId']==src and proof['direction']==d and proof['variant']==v
         and matches(HASH,proof['manifestSha256']) and result['name']==request['name']
         and result.get('upscaleRequestSha256')==sha(canonical(request)))
    if op=='upscale-publish':
     _,details=verified_artifacts([p['artifact']],[v],explicit_upscale=True)
     if proof['manifestSha256']!=p['manifestSha256'] or result.get('generationArtifactSha256')!=sha(canonical(details)):
      raise Conflict('NPC SpriteSheet upscale already published with different bytes')
    return result
   # Verify the metadata under the exact NPC writer lock. Never silently use the
   # latest edition when a redraw or frame reorder invalidates the supplied pin.
   record=json.loads(store.safe(source+'/metadata.json').read_bytes())
   need(record.get('schemaVersion')==RESULT and record.get('projectId')=='binari'
        and record.get('npcId')==npc and record.get('officialRequestId')==src and record.get('direction')==d
        and record.get('variants')==[v] and matches(V2V,record.get('v2vItemId'))
        and not record.get('upscaleSource') and 'v2vFrameCount' not in record and 'sourceSheet' not in record.get('artifacts',{}).get(v,{}))
   spec=record['artifacts'][v]
   need(frame_layout(spec,edited=True)==(512,512,4,4,16) and spec['frameCount']==16
        and (spec.get('sourceWidth'),spec.get('sourceHeight'))==(2048,2048)
        and spec.get('upscaleFactor',1)==1 and type(spec.get('frames')) is list and len(spec['frames'])==16)
   entries=spec['frames']
   need(all(type(f)is dict and matches(HASH,f.get('sha256')) and type(f.get('bytes'))is int and 0<f['bytes']<=MAX_PNG for f in entries))
   if [f['sha256'] for f in entries]!=request['sourceFrameSha256']:
    raise Conflict('NPC_SPRITESHEET_UPSCALE_SOURCE_CHANGED')
   pin=sha(canonical(record))
   if op!='upscale-source' and p['manifestSha256']!=pin:
    raise Conflict('NPC_SPRITESHEET_UPSCALE_SOURCE_CHANGED')
   def frame_at(i):
    f=entries[i]
    path=store.safe(source+'/'+frame_name(v,i))
    need(path.is_file() and path.stat().st_size==f['bytes'])
    raw=checked_png(path.read_bytes(),(512,512))
    if sha(raw)!=f['sha256']:raise Conflict('NPC_SPRITESHEET_UPSCALE_SOURCE_CHANGED')
    return raw
   if op=='upscale-asset':
    i=p['index']
    need(type(i)is int and 0<=i<16)
    return {'base64':base64.b64encode(frame_at(i)).decode('ascii')}
   for i in range(16):frame_at(i)
   if op=='upscale-source':
    return {'manifestSha256':pin,'frames':[{'index':i,'sha256':f['sha256'],'bytes':f['bytes'],'width':512,'height':512} for i,f in enumerate(entries)]}
   content,details=verified_artifacts([p['artifact']],[v],explicit_upscale=True)
   result={k:record[k] for k in ('schemaVersion','projectId','npcId','direction','variants','fps','reference','v2vItemId','portraitName')}
   result.update(officialRequestId=oid,name=request['name'],artifacts=details,generationArtifactSha256=sha(canonical(details)),
    publishedAt=datetime.datetime.now(datetime.timezone.utc).isoformat(),upscaleRequestSha256=sha(canonical(request)),
    upscaleSource={'itemId':src,'direction':d,'variant':v,'manifestSha256':pin})
   atomic_direction(store,folder,content,result)
   return result

 def atomic_direction(store,folder,content,record):
  parent=folder.parent
  parent.mkdir(parents=True,exist_ok=True)
  stage=__import__('pathlib').Path(tempfile.mkdtemp(prefix='.spritesheet-pending-',dir=parent))
  try:
   for variant,raw in content.items():
    if type(raw)is list:
     (stage/'frames').mkdir()
     for i,frame in enumerate(raw):store.write(stage/frame_name(variant,i),frame)
    else:store.write(stage/(variant+'.png'),raw)
   store.write(stage/'metadata.json',canonical(record))
   os.rename(stage,folder)
   fd=os.open(parent,os.O_RDONLY)
   try:os.fsync(fd)
   finally:os.close(fd)
  finally:
   if stage.exists():shutil.rmtree(stage)

 def read_one(store,npc,oid,direction,variant=None):
  root=f'{npc}/spritesheets/{oid}/{direction}'+(f'/{variant}' if variant else '')
  record=json.loads(store.safe(root+'/metadata.json').read_bytes())
  need(type(record)is dict and record.get('schemaVersion')==RESULT and record.get('npcId')==npc
       and record.get('officialRequestId')==oid and record.get('direction')==direction and record.get('fps')==16)
  variants=record['variants']
  need(type(variants)is list and 1<=len(variants)<=2 and all(v in PUBLISHED_EDITION for v in variants) and (variant is None or variants==[variant])
       and type(record['artifacts'])is dict and set(record['artifacts'])==set(variants))
  for variant in variants:
   meta=record['artifacts'][variant]
   if 'scaleLevels' in meta:
    need(variant=='quarter' and 'v2vItemId' in record)
    scale_verify_levels(store.safe(root),meta)
    continue
   if 'frames' in meta:
    geometry=frame_layout(meta,edited=True)
    need(type(meta['frames'])is list and len(meta['frames'])==meta['frameCount'])
    if 'sourceSheet' in meta:
     source=meta['sourceSheet']
     need(keys(source,'sha256 bytes width height') and geometry[-1] in v2v_grids)
     atlas=(source['width'],source['height'])
     need(atlas in ((1024,1024),v2v_atlas(geometry[-1],1)))
     original=checked_png(checked_bytes(store.safe(root+'/source-sheet.png'),MAX_PNG),atlas)
     need(source['bytes']==len(original) and source['sha256']==sha(original))
    for i,f in enumerate(meta['frames']):
     path=store.safe(root+'/'+frame_name(variant,i))
     need(path.is_file() and 0<path.stat().st_size<=MAX_PNG)
     raw=checked_png(path.read_bytes(),geometry[:2])
     need(f['bytes']==len(raw) and f['sha256']==sha(raw))
    continue
   path=store.safe(root+'/'+media_name(record,variant))
   need(path.is_file() and 0<path.stat().st_size<=MAX_PNG)
   meta=record['artifacts'][variant]
   need(keys(meta,'width height columns rows frameCount bytes sha256') and all(type(meta[k])is int for k in geometry_fields))
   geometry=tuple(meta[k] for k in geometry_fields)
   need(geometry in (current_geometry,legacy_geometry))
   raw=checked_png(path.read_bytes(),geometry)
   need(meta['bytes']==len(raw) and meta['sha256']==sha(raw))
  return record

 def install_source(store,npc,oid,d,published,source_frames):
  # Callers hold the NPC owner lock. This is create-only, even on replay.
  base_folder=store.safe(f'{npc}/spritesheets/{oid}/{d}/source')
  paired=published['artifacts']['quarter']
  base=paired['sourceSheet']
  if base_folder.exists():
   prior=read_one(store,npc,oid,d,'source')
   if prior.get('sourceRenderSha256')!=base['sha256']:
    raise Conflict('SpriteSheet source edition already has a different render pin')
   return prior
  w,h,c,r,count=source_layout(paired)
  spec=dict(width=w,height=h,columns=c,rows=r,frameCount=count,sourceWidth=base['width'],sourceHeight=base['height'],
     frames=[{'sha256':sha(raw),'bytes':len(raw)} for raw in source_frames])
  record={**published,'v2vFrameCount':c*r,'variants':['source'],'artifacts':{'source':spec},'sourceRenderSha256':base['sha256'],
     'generationArtifactSha256':sha(canonical({'source':spec}))}
  atomic_direction(store,base_folder,{'source':source_frames},record)
  return record

 def sequence(store,op,p,root):
  extras={'sequence-context':'','sequence-asset':' index','sequence-position':' artifact','sequence-reorder':'','sequence-delete-renumber':'','sequence-result':''}
  need(op in extras and keys(p,'npcId officialRequestId direction variant editRequestId expected content'+extras[op]))
  npc,oid,d,v,edit_id,expected,c=(p[k] for k in ('npcId','officialRequestId','direction','variant','editRequestId','expected','content'))
  need(d in DIR and v in PUBLISHED_EDITION and matches(OID,edit_id) and edit_id!=oid and keys(expected,'revision officialRequestId') and
       type(expected['revision'])is int and 1<=expected['revision']<2**53-1 and matches(OID,expected['officialRequestId']) and
       keys(c,'basis frames') and type(c['basis'])is list and 1<=len(c['basis'])<=16 and all(matches(HASH,x) for x in c['basis']) and
       type(c['frames'])is list and 1<=len(c['frames'])<=len(c['basis']))
  order=c['frames'];basis=c['basis']
  def transformed(f):
   return f['x'] or f['y'] or f.get('scaleX',100)!=100 or f.get('scaleY',100)!=100
  def transform_fields(f):
   return keys(f,'index x y') or (keys(f,'index x y scaleX scaleY') and
    all(type(f[k]) is int and 25<=f[k]<=400 for k in ('scaleX','scaleY')))
  need(all(transform_fields(f) and type(f['index'])is int and 0<=f['index']<len(basis) and
       all(type(f[k])is int and abs(f[k])<=1024 for k in ('x','y')) for f in order))
  indexes=[f['index'] for f in order]
  need(len(set(indexes))==len(indexes) and (indexes!=list(range(len(basis))) or any(transformed(f) for f in order)))
  moved=sorted(f['index'] for f in order if transformed(f))
  fingerprint=sha(canonical({k:p[k] for k in ('npcId','officialRequestId','direction','variant','editRequestId','expected','content')}))
  folder=root+'/'+d+'/'+v
  request_id='spritesheet-sequence:'+edit_id
  receipt_path=store.receipt_path(request_id)
  scratch='.locks/spritesheet-sequence-'+edit_id
  prepared=store.safe(scratch+'/position.json')
  reordered=store.safe(scratch+'/reorder.json')
  def purged():
   shutil.rmtree(store.safe(scratch),ignore_errors=True)
  def verify_outputs(packet,geometry):
   need(keys(packet,'frames') and type(packet['frames'])is list and len(packet['frames'])==len(moved))
   result={}
   for old,item in zip(moved,packet['frames']):
    need(keys(item,'index sha256 bytes base64') and type(item['index'])is int and item['index']==old)
    result[old]=verified_frame({k:item[k] for k in ('sha256','bytes','base64')},geometry)
   return result
  def checkpoint(path,value):
   raw=canonical(value)
   if path.exists():
    if path.read_bytes()!=raw:raise Conflict('Sprite sequence checkpoint conflict')
   else:store.write(path,raw)
  with store.owner_lock(npc),store.lock():
   if receipt_path.exists():
    receipt=json.loads(receipt_path.read_bytes())
    if receipt.get('inputSha256')!=fingerprint:raise Conflict('Sprite sequence receipt conflict')
    if op in ('sequence-delete-renumber','sequence-result'):
     purged()
     return receipt
    raise Conflict('Sprite sequence already committed')
   if op=='sequence-result':raise FileNotFoundError('Sprite sequence edit')
   record=read_one(store,npc,oid,d,v)
   spec=record['artifacts'][v]
   geometry=frame_layout(spec,edited=True)
   old=spec['frames']
   if spec.get('sequenceEdit',{'revision':1,'officialRequestId':oid})!=expected or [r['sha256'] for r in old]!=basis:
    raise Conflict('Sprite sequence source changed')
   width,height=geometry[:2]
   need(all(abs(f['x'])<=width and abs(f['y'])<=height for f in order))
   if op=='sequence-context':return {'width':width,'height':height}
   if op=='sequence-asset':
    i=p['index'];need(type(i)is int and i in moved)
    data=checked_png(store.safe(folder+'/'+frame_name(v,i)).read_bytes(),geometry[:2])
    need(sha(data)==basis[i])
    return {'base64':base64.b64encode(data).decode('ascii')}
   if op=='sequence-position':
    verify_outputs(p['artifact'],geometry)
    checkpoint(prepared,{'inputSha256':fingerprint,'artifact':p['artifact']})
    return {'status':'staged','stage':'position','inputSha256':fingerprint}
   if not prepared.is_file():raise FileNotFoundError('Sprite sequence position')
   staging=json.loads(prepared.read_bytes())
   need(staging.get('inputSha256')==fingerprint)
   updates=verify_outputs(staging.get('artifact'),geometry)
   if op=='sequence-reorder':
    checkpoint(reordered,{'inputSha256':fingerprint,'order':indexes,'positionSha256':sha(canonical(staging))})
    return {'status':'staged','stage':'reorder','inputSha256':fingerprint}
   if not reordered.is_file():raise FileNotFoundError('Sprite sequence reorder')
   need(json.loads(reordered.read_bytes())=={'inputSha256':fingerprint,'order':indexes,'positionSha256':sha(canonical(staging))})
   # Files are read before any replacement: renumbering cannot overwrite a future source.
   writes={};frames=[]
   for i,j in enumerate(indexes):
    data=updates[j] if j in updates else store.safe(folder+'/'+frame_name(v,j)).read_bytes()
    entry=dict(old[j])
    if j in updates:
     edit=entry.get('edit',{'revision':1,'officialRequestId':oid})
     entry={'sha256':sha(data),'bytes':len(data),'edit':{'revision':edit['revision']+1,'officialRequestId':edit_id}}
    need(sha(data)==entry['sha256'] and len(data)==entry['bytes'])
    frames.append(entry);writes[folder+'/'+frame_name(v,i)]=data
   # Keep original generated cell geometry and immutable actor/edition paths.
   if len(frames)<geometry[-1]:spec['sourceFrameCount']=geometry[-1]
   spec.update(frameCount=len(frames),frames=frames,sequenceEdit={'revision':expected['revision']+1,'officialRequestId':edit_id})
   writes[folder+'/metadata.json']=canonical(record)
   removes=[folder+'/'+frame_name(v,i) for i in range(len(frames),len(old))]
   receipt={'status':'committed','inputSha256':fingerprint,'frameCount':len(frames),'metadataSha256':sha(writes[folder+'/metadata.json'])}
   store.commit_owned(request_id,receipt,writes,removes=removes)
   purged()
   return receipt

 from npc_spritesheet_redraw_store import make_redraw,OPS as redraw_ops
 redraw=make_redraw(OID,HASH,DIR,PUBLISHED_EDITION,need,keys,matches,sha,canonical,Conflict,frame_name,frame_layout,checked_png,verified_frame)

 def call(store,op,p):
  need(type(p)is dict and matches(ID,p.get('npcId')))
  npc=p['npcId']
  if op=='source':
   if 'v2vItemId' in p:
    src_fields=V2V_SOURCE+(' v2vFrameCount' if 'v2vFrameCount' in p else '')
    need((keys(p,src_fields) or keys(p,src_fields+' frameIndex') and type(p['frameIndex'])is int)
         and p['variants']==['quarter'] and matches(V2V_POSE,p['portraitName']))
    with store.owner_lock(npc):
     with store.lock():pass
     meta=v2v_metadata(store,npc)
     if 'frameIndex' in p:return v2v_source(store,npc,meta,p['v2vItemId'],p['direction'],p['frameIndex'],p.get('v2vFrameCount',16))
     reference,raw=original_portrait(store,npc,meta,p['portraitName'])
     frames=v2v_source(store,npc,meta,p['v2vItemId'],p['direction'],requested_count=p.get('v2vFrameCount',16))
    return {'reference':reference,'base64':base64.b64encode(raw).decode('ascii'),'v2vFrames':frames}
   need(keys(p,'npcId portraitName direction') or
        (keys(p,'npcId portraitName direction variants') and type(p['variants'])is list and
         1<=len(p['variants'])<=2 and all(v in EDITION for v in p['variants']) and len(set(p['variants']))==len(p['variants'])))
   with store.owner_lock(npc):reference,raw=origin(store,npc,p['portraitName'],p['direction'],p.get('variants',('quarter',)))
   return {'reference':reference,'base64':base64.b64encode(raw).decode('ascii')}
  oid=p.get('officialRequestId');need(matches(OID,oid))
  root=f'{npc}/spritesheets/{oid}'
  if op in ('upscale-source','upscale-asset','upscale-publish','upscale-result'):return upscale_storage(store,op,p,root,npc,oid)
  if op=='materialize-source':
   need(keys(p,'npcId officialRequestId direction sourceSha256 frames') and p['direction'] in DIR and matches(HASH,p['sourceSha256']))
   d=p['direction']
   with store.owner_lock(npc),store.lock():
    published=read_one(store,npc,oid,d,'quarter')
    paired=published['artifacts']['quarter']
    count=published.get('v2vFrameCount',16)
    need(count in (9,12,16) and paired.get('sourceSheet',{}).get('sha256')==p['sourceSha256'])
    c,r={9:(3,3),12:(4,3),16:(4,4)}[count]
    need((paired['columns'],paired['rows'])==(c,r) and type(p['frames']) is list and len(p['frames'])==count)
    grid=source_layout(paired)
    frames=[verified_frame(entry,grid) for entry in p['frames']]
    result=install_source(store,npc,oid,d,published,frames)
    return {'officialRequestId':oid,'direction':d,'sourceSha256':result['sourceRenderSha256'],'variant':'source'}
  if op.startswith('sequence-'):return sequence(store,op,p,root)
  if op in redraw_ops:return redraw(store,root,op,p)
  if op in ('edit','edit-read','edit-source'):
   need(keys(p,'npcId officialRequestId direction variant frame editRequestId expected content'+(' artifact' if op=='edit' else '')))
   d,v,i,edit_id,expected,c=(p[k] for k in ('direction','variant','frame','editRequestId','expected','content'))
   need(d in DIR and v in PUBLISHED_EDITION and type(i)is int and 0<=i<16 and matches(OID,edit_id) and edit_id!=oid and
        keys(expected,'revision officialRequestId') and type(expected['revision'])is int and 1<=expected['revision']<2**53-1 and
        matches(OID,expected['officialRequestId']) and keys(c,'sha256 x y') and matches(HASH,c['sha256']) and
        type(c['x'])is int and type(c['y'])is int and abs(c['x'])<=1024 and abs(c['y'])<=1024 and (c['x'] or c['y']))
   folder=root+'/'+d+'/'+v
   proof_path=store.receipt_path('spritesheet-frame-edit:'+edit_id)
   meta_path=store.safe(folder+'/metadata.json')
   file_path=store.safe(folder+'/'+frame_name(v,i))
   fingerprint=sha(canonical({k:v for k,v in p.items() if k!='artifact'}))
   with store.owner_lock(npc):
    with store.lock():pass
    prior=json.loads(proof_path.read_bytes()) if proof_path.exists() else None
    if prior is not None:
     if prior.get('inputSha256')!=fingerprint:raise Conflict('Sprite frame edit receipt conflict')
     if prior.get('status')=='committed':return prior
    if op=='edit-read' and prior is None:raise FileNotFoundError('Sprite frame edit')
    record=json.loads(meta_path.read_bytes())
    need(record.get('officialRequestId')==oid and record.get('npcId')==npc and record.get('direction')==d and record.get('variants')==[v])
    spec=record['artifacts'][v]
    geometry=frame_layout(spec,edited=True)
    frames=spec.get('frames')
    need(type(frames)is list and len(frames)==spec['frameCount'] and i<len(frames) and abs(c['x'])<=geometry[0] and abs(c['y'])<=geometry[1])
    before=frames[i]
    pin=before.get('edit',{'revision':1,'officialRequestId':oid})
    new_pin={'revision':expected['revision']+1,'officialRequestId':edit_id}
    raw=checked_png(file_path.read_bytes(),geometry[:2])
    digest=sha(raw)
    if pin==new_pin and prior and digest==before['sha256']==prior['sha256']:
     pass
    elif pin==expected and before['sha256']==c['sha256'] and (prior and digest==prior['sha256'] or digest==c['sha256']):
     if op=='edit-read' and (not prior or digest!=prior['sha256']):raise FileNotFoundError('Sprite frame edit not committed')
     if op=='edit-source':
      if digest==c['sha256']:return {'base64':base64.b64encode(raw).decode('ascii')}
      # A previous attempt wrote the file but did not commit the manifest.
      output=raw
     elif op=='edit-read':output=raw
     else:output=verified_frame(p['artifact'],geometry)
     prepared={'inputSha256':fingerprint,'sha256':sha(output),'status':'prepared'}
     if prior is not None:need(prepared==prior)
     else:store.write(proof_path,canonical(prepared))
     prior=prepared
     if digest!=prior['sha256']:store.write(file_path,output)
     frames[i]={'sha256':prior['sha256'],'bytes':len(output),'edit':new_pin}
     store.write(meta_path,canonical(record))
    else:raise Conflict('Sprite frame edit source changed')
    done={**prior,'status':'committed'}
    store.write(proof_path,canonical(done))
    # Resuming a source fetch after a partial write should reconcile before retrying.
    if op=='edit-source':raise Conflict('Sprite frame edit already committed')
    return done
  if op in ('result','publish') and 'replacement' in p:
   target=p['replacement']
   need(keys(target,'itemId direction variant basis') and matches(OID,target['itemId']) and target['itemId']!=oid
        and target['direction'] in DIR and target['variant'] in EDITION and type(target['basis']) is list
        and 1<=len(target['basis'])<=16 and all(matches(HASH,h) for h in target['basis']))
   item,d,v=target['itemId'],target['direction'],target['variant']
   rec_id='spritesheet-direction-replacement:'+oid
   folder=f'{npc}/spritesheets/{item}/{d}/{v}'
   with store.owner_lock(npc),store.lock():
    proof=store.receipt_path(rec_id)
    prior=json.loads(proof.read_bytes()) if proof.exists() else None
    if prior and prior.get('target')!=target:raise Conflict('SpriteSheet direction replacement target changed')
    if op=='result':
     need(keys(p,'npcId officialRequestId replacement'))
     if prior is None:raise FileNotFoundError('SpriteSheet direction replacement receipt')
     return prior
    need(keys(p,'npcId officialRequestId request referenceSha256 artifacts replacement'))
    req=validate(p['request'])
    need(req['npcId']==npc and req['direction']==d and req['variants']==[v] and matches(HASH,p['referenceSha256']))
    content,details=verified_artifacts(p['artifacts'],[v],from_v2v='v2vItemId' in req,v2v_count=req.get('v2vFrameCount',16),require_source='v2vFrameCount' in req)
    fingerprint=sha(canonical([req,p['referenceSha256'],details]))
    if prior:
     if prior.get('candidateSha256')!=fingerprint:raise Conflict('SpriteSheet direction replacement replay changed')
     return prior
    old=read_one(store,npc,item,d,v)
    if any(old.get(k,16 if k=='v2vFrameCount' else None)!=value for k,value in req.items() if k!='schemaVersion') or old.get('upscaleSource'):
     raise Conflict('SpriteSheet direction source recipe changed')
    spec=old['artifacts'][v]
    before=spec.get('frames')
    if type(before) is not list or [x['sha256'] for x in before]!=target['basis']:
     raise Conflict('SpriteSheet direction frames changed')
    geometry=frame_layout(spec,edited=True)
    need(all(sha(checked_png(store.safe(folder+'/'+frame_name(v,i)).read_bytes(),geometry[:2]))==h
             for i,h in enumerate(target['basis'])))
    if 'v2vItemId' in req:
     reference,_=original_portrait(store,npc,v2v_metadata(store,npc),req['portraitName'],captured_sha=p['referenceSha256'])
    else:reference,_=origin(store,npc,req['portraitName'],d,[v],captured_sha=p['referenceSha256'])
    data=content[v]
    need(type(data) is list)
    entry=details[v]; seq=spec.get('sequenceEdit',{'revision':1})
    # This request selected the 2048 edition. Its provider input is not
    # the prior published 1024 edition and cannot replace that artwork.
    if 'sourceSheet' in spec:entry['sourceSheet']=spec['sourceSheet']
    else:entry.pop('sourceSheet',None)
    entry['sequenceEdit']={'revision':seq['revision']+1,'officialRequestId':oid}
    for i,f in enumerate(entry['frames']):
     basis=before[i].get('edit',{'revision':1}) if i<len(before) else {'revision':1}
     f['edit']={'revision':basis['revision']+1,'officialRequestId':oid}
    old.setdefault('generationArtifactSha256',sha(canonical(old['artifacts'])))
    if 'v2vFrameCount' in req:old['v2vFrameCount']=req['v2vFrameCount']
    old['reference']=reference;old['artifacts']={v:entry}
    writes={folder+'/'+frame_name(v,i):raw for i,raw in enumerate(data)}
    writes[folder+'/metadata.json']=canonical(old)
    removes=[folder+'/'+frame_name(v,i) for i in range(len(data),len(before))]
    receipt={'status':'committed','target':target,'candidateSha256':fingerprint}
    store.commit_owned(rec_id,receipt,writes,removes=removes)
    return receipt
  if op=='result':
   need(keys(p,'npcId officialRequestId variants'+(' direction' if 'direction' in p else '')) and
        ('direction' not in p or p['direction'] in DIR) and type(p['variants'])is list and 1<=len(p['variants'])<=2 and all(v in EDITION for v in p['variants']) and len(set(p['variants']))==len(p['variants']))
   with store.owner_lock(npc):
    with store.lock():pass
    results=[read_one(store,npc,oid,d,v) for d in ((p['direction'],) if 'direction' in p else DIR) for v in p['variants']]
   return {'directions':results}
  need(op=='publish' and keys(p,'npcId officialRequestId request referenceSha256 artifacts'))
  request=validate(p['request'])
  direction=request['direction']
  need(request['npcId']==npc and matches(HASH,p['referenceSha256']))
  from_v2v='v2vItemId' in request
  content,details=verified_artifacts(p['artifacts'],request['variants'],from_v2v=from_v2v,v2v_count=request.get('v2vFrameCount',16),require_source='v2vFrameCount' in request,allow_source_frames=True)
  need(len(request['variants'])==1)
  variant=request['variants'][0]
  folder=store.safe(root+'/'+direction+'/'+variant)
  with store.owner_lock(npc):
   with store.lock():pass
   # Exact replay succeeds without reading a mutable portrait again.
   skeleton={**request,'schemaVersion':RESULT,'officialRequestId':oid,'artifacts':details,'fps':16}
   source_frames=content.pop('source',None)
   if folder.exists():
    prior=read_one(store,npc,oid,direction,variant)
    if any(prior.get(k)!=v for k,v in skeleton.items() if k!='artifacts') or prior.get('generationArtifactSha256',sha(canonical(prior['artifacts'])))!=sha(canonical(details)) or prior['reference']['sha256']!=p['referenceSha256']:
     raise Conflict('NPC SpriteSheet direction already published with different bytes')
    if source_frames is not None:install_source(store,npc,oid,direction,prior,source_frames)
    return prior
   if from_v2v:
    reference,_=original_portrait(store,npc,v2v_metadata(store,npc),request['portraitName'],captured_sha=p['referenceSha256'])
   else:
    reference,_=origin(store,npc,request['portraitName'],direction,request['variants'],captured_sha=p['referenceSha256'])
   now=datetime.datetime.now(datetime.timezone.utc).isoformat()
   record={**skeleton,'reference':reference,'publishedAt':now,'generationArtifactSha256':sha(canonical(details))}
   atomic_direction(store,folder,content,record)
   if source_frames is not None:install_source(store,npc,oid,direction,record,source_frames)
   return record

 return call

sprite_call=_new_sprite_handler()
