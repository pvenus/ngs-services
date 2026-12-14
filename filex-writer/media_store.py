"""Immutable request-attempt media originals. No NPC slot or music catalog mutation.
Root is a dedicated deployment binding, never supplied by a worker.
"""
import base64, hashlib, io, json, re, struct, wave, zlib
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime,timezone
import time,shutil
from server import Store, Conflict

from media_validation import SCOPE,wire,sha,require,validate,png

class MediaStore(Store):
 namespace='request-media-artifacts.v1'
 def internal(self,*parts):
  p=self.root
  for part in parts:
   p=p/part;require(not p.is_symlink(),'media symlink')
  return p
 def path(self,key):raise ValueError('generic media access forbidden')
 def snapshot(self):raise ValueError('generic media access forbidden')
 def cas(self,*a,**kw):raise ValueError('generic media access forbidden')
 def rid(self,request,attempt):
  require(all(isinstance(x,str)and re.fullmatch('[A-Za-z0-9][A-Za-z0-9._:-]{0,199}',x)for x in (request,attempt)),'media receipt ids')
  return sha(wire([request,attempt]))
 def media_receipt(self,request,attempt):
  with self.lock():return self.read_receipt(request,attempt)
 def read_receipt(self,request,attempt):
  p=self.internal('receipts',self.rid(request,attempt)+'.json');r=json.loads(p.read_bytes());h=r.pop('receiptHash');require(sha(wire(r))==h,'media receipt integrity');r['receiptHash']=h
  require(r['requestId']==request and r['attemptId']==attempt,'media receipt binding');self.read_asset(r['artifact']['assetId']);return r
 def read_asset(self,asset):
  require(isinstance(asset,str)and re.fullmatch('[a-f0-9]{64}\\.(wav|png)',asset),'media asset id')
  data=self.internal('assets',asset).read_bytes();require(sha(data)==asset.split('.')[0],'media asset integrity')
  return {'assetId':asset,'sha256':sha(data),'bytes':len(data),'base64':base64.b64encode(data).decode()}
 def media_asset(self,asset):
  with self.lock():return self.read_asset(asset)
 def media_publish(self,p):
  data,ext=validate(p);identity=sha(wire(p));rid=self.rid(p['requestId'],p['attemptId'])
  with self.lock():
   rp=self.internal('receipts',rid+'.json')
   if rp.exists():
    r=self.read_receipt(p['requestId'],p['attemptId'])
    if r['publicationHash']!=identity:raise Conflict('media idempotency conflict')
    return r
   # Intent persists before bytes. Interrupted attempts can only replay exact bytes.
   intent=self.internal('intents',rid+'.json')
   if intent.exists():
    if json.loads(intent.read_bytes())!={'publicationHash':identity}:raise Conflict('media intent conflict')
   else:self.write(intent,wire({'publicationHash':identity}))
   asset=p['artifact']['sha256']+'.'+ext;ap=self.internal('assets',asset)
   if ap.exists():require(ap.read_bytes()==data,'media asset collision')
   else:self.write(ap,data)
   require(ap.read_bytes()==data,'media readback')
   r={k:p[k]for k in SCOPE};r.update(schemaVersion='pds.media-artifact-receipt.v1',status='committed',authority='filex',verified=True,publicationHash=identity,artifact={k:v for k,v in p['artifact'].items()if k!='base64'},provenance=p['provenance']);r['artifact']['assetId']=asset;r['receiptHash']=sha(wire(r));self.write(rp,wire(r));return self.read_receipt(p['requestId'],p['attemptId'])

# Cinematics has its own narrow authenticated mount; no generic access to it.
CINEMATIC_ROUTE='/v1/workflow/cinematics'
CINEMATIC_MAX=8*1024*1024
CINEMATIC_BODY=12*1024*1024
BACKGROUND_QHD=(2560,1440)
BACKGROUND_MAX=16*1024*1024
BACKGROUND_BODY=24*1024*1024
CINEMATIC_ID=r'request\.official\.[a-f0-9]{64}'
CINEMATIC_DIGEST=r'[a-f0-9]{64}'
CINEMATIC_KEYS={'schemaVersion','projectId','officialRequestId','sourceSha256','sha256',
                'bytes','mimeType','width','height','fps','frameCount'}

def cinematic_match(value,pattern):
 return type(value)is str and re.fullmatch(pattern,value) is not None

def validate_cinematic_manifest(m):
 require(type(m)is dict and set(m)==CINEMATIC_KEYS and m['schemaVersion']=='ngs.cinematic-result.v1' and
  m['projectId']=='binari' and cinematic_match(m['officialRequestId'],CINEMATIC_ID) and
  all(cinematic_match(m[key],CINEMATIC_DIGEST) for key in ('sourceSha256','sha256')) and
  m['mimeType']=='video/mp4' and type(m['bytes'])is int and 0<m['bytes']<=CINEMATIC_MAX and
  type(m['fps'])is int and m['fps']==24 and type(m['frameCount'])is int and m['frameCount']==45 and
  all(type(m[k])is int and 128<=m[k]<=512 and m[k]%32==0 for k in ('width','height')),'cinematic manifest')

def validate_cinematic_mp4(data,m):
 require(len(data)==m['bytes'] and sha(data)==m['sha256'],'cinematic bytes')
 at=0; kinds=set()
 while at<len(data):
  require(len(data)-at>=8,'cinematic mp4 box')
  size,kind=struct.unpack_from('>I4s',data,at); header=8
  if size==1:
   require(len(data)-at>=16,'cinematic mp4 extended size')
   size=struct.unpack_from('>Q',data,at+8)[0]; header=16
  require(header<=size<=len(data)-at and (at>0 or kind==b'ftyp' and size>=16),'cinematic mp4 layout')
  if kind in (b'ftyp',b'mdat',b'moov'):
   require(kind not in kinds and size>header,'cinematic mp4 mandatory box')
   kinds.add(kind)
  at+=size
 require(kinds=={b'ftyp',b'mdat',b'moov'},'cinematic mp4 incomplete')

CINEMATIC_FOLDER_SCHEMA='ngs.cinematic-folder-catalog.v1'

def validate_folder_catalog(value):
 require(type(value)is dict and set(value)=={'schemaVersion','sequenceLocations','resultLocations','archiveSequenceIds'}
  and value['schemaVersion']==CINEMATIC_FOLDER_SCHEMA
  and type(value['sequenceLocations'])is dict and type(value['resultLocations'])is dict
  and type(value['archiveSequenceIds'])is list,'cinematic folder catalog schema')
 require(all(cinematic_match(k,CINEMATIC_ID) and type(v)is dict and set(v)=={'kind','sourceSha256'}
             and v['kind'] in ('scene','background') and cinematic_match(v['sourceSha256'],CINEMATIC_DIGEST)
             for k,v in value['sequenceLocations'].items()),'cinematic sequence catalog')
 require(all(cinematic_match(k,CINEMATIC_ID) and cinematic_match(v,CINEMATIC_DIGEST)
             for k,v in value['resultLocations'].items()),'cinematic result catalog')
 require((not value['archiveSequenceIds'] or value['archiveSequenceIds']==sorted(archive_ids(value['archiveSequenceIds'],MAX_ARCHIVED))) and
          not set(value['archiveSequenceIds'])&value['sequenceLocations'].keys(),'cinematic archive catalog')
 return value

class CinematicStore(Store):
 namespace='canonical-files/binari/cinematics/'
 FOLDER_INDEX='meta/content.json'
 SCENE_JOURNAL='.scene-tx.json'
 SCENE_ROOT_MARKER='.scene-root-v1'
 @contextmanager
 def lock(self):
  with super().lock():
   self.recover_scene_transaction()
   self.recover_background_transaction()
   for group in _CINE_ITEM_GROUPS:cinematic_item_recover(self,group)
   yield
 def layout_path(self,relative):
  parts=relative.split('/')
  if hasattr(self,'maps_root') and parts[0]=='map-start' and len(parts)>1 and parts[1] in ('placement.json','portals.json','map-presentation.json','images'):
   parts=['maps','start-map-workspace',*parts]
  # Keep immutable legacy receipts and journals valid after the physical move.
  if parts[0]=='backgrounds' and (self.root/'background-archive').exists():
   require(not (self.root/'backgrounds').exists(),'ambiguous standalone background archive')
   parts[0]='background-archive'
  root=self.root
  if parts[0]=='scenes':
   root=self.scene_root()
   parts=parts[1:]
  elif parts[0]=='background-layers':
   root=getattr(self,'background_layer_root',self.root.parent/'background-layers')
   require(not root.is_symlink(),'cinematic layout path link')
   parts=parts[1:]
  elif parts[0]=='maps' and hasattr(self,'maps_root'):
   root=self.maps_root
   parts=parts[1:]
  elif parts[0] in getattr(self,'production_roots',{}):
   root=self.production_roots[parts[0]]
   parts=parts[1:]
  for part in parts:
   require(part not in ('','.','..'),'cinematic layout relative path')
   root=root/part
   require(not root.is_symlink(),'cinematic layout path link')
  return root
 def ensure_no_live_title_pins(self,sequence_ids):
  ids=set(sequence_ids)
  if not ids:return
  titles=getattr(self,'production_roots',{}).get('titles',self.root.parent/'ui'/'titles')
  require(not titles.is_symlink() and not titles.parent.is_symlink(),'cinematic title scope link')
  if not titles.exists():return
  for title in titles.iterdir():
   if not cinematic_match(title.name,CINEMATIC_ID):continue
   require(title.is_dir() and not title.is_symlink(),'cinematic title scope')
   manifest=title/'metadata.json'
   if not manifest.exists():continue
   raw=self._read(manifest,1024*1024)
   value=json.loads(raw)
   if value.get('content',{}).get('background',{}).get('sequence',{}).get('id') in ids:
    raise PinnedDeleteRejected('cinematic sequence referenced by current title')
 def folder_catalog(self):
  p=self.layout_path(self.FOLDER_INDEX)
  try:raw=self._read(p,1024*1024)
  except FileNotFoundError:return None
  value=validate_folder_catalog(json.loads(raw))
  require(raw==wire(value),'cinematic folder catalog bytes')
  return value
 def publish_catalog(self,catalog):
  self.write(self.layout_path(self.FOLDER_INDEX),wire(validate_folder_catalog(catalog)))
 def scene_root_active(self):
  primary=self.root.parent/'scenes'
  marker=primary/self.SCENE_ROOT_MARKER
  require(not primary.is_symlink() and not marker.is_symlink(),'cinematic scene root link')
  if not marker.exists():return False
  require(self._read(marker,64)==b'v1\n','cinematic scene root marker')
  return True
 def scene_root(self):
  primary=self.root.parent/'scenes'
  legacy=self.root/'scenes'
  require(not legacy.is_symlink(),'cinematic scene root link')
  return primary if self.scene_root_active() else legacy
 def scene_local(self,relative):
  return 'scenes/'+relative if self.scene_root_active() else relative
 def archive_relative(self,slot):
  old='.versions/'+slot
  # Existing receipts retain their original archive on the cinematic mount.
  if self.layout_path(old).exists():return old
  return self.scene_local(old)
 def layout_relative(self,path):
  scenes=self.scene_root()
  if path.is_relative_to(scenes):
   return (Path('scenes')/path.relative_to(scenes)).as_posix()
  return path.relative_to(self.root).as_posix()
 def layout_move(self,source,target):
  before=self.layout_path(source);after=self.layout_path(target)
  if not before.exists():
   require(after.exists(),'cinematic staged move lost both ends')
   return
  require(not after.exists(),'cinematic staged move destination already present')
  after.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
  os.rename(before,after)
  changed_dirs={before.parent}
  parent=after.parent
  while parent not in (self.root,self.root.parent):
   changed_dirs.add(parent);parent=parent.parent
  changed_dirs.add(self.root)
  for folder in sorted(changed_dirs,key=lambda p:len(p.parts),reverse=True):seq_sync_dir(folder)
 def recover_scene_transaction(self):
  p=self.layout_path(self.SCENE_JOURNAL)
  try:raw=self._read(p,1024*1024)
  except FileNotFoundError:return
  tx=json.loads(raw);require(raw==wire(tx),'cinematic folder transaction bytes')
  for before,after in tx['moves']:self.layout_move(before,after)
  for relative,record in tx.get('records',{}).items():
   self.write(self.layout_path(relative),wire(record))
  self.publish_catalog(tx['catalog'])
  p.unlink()
  seq_sync_dir(self.root)
 def commit_scene_transaction(self,catalog,moves=(),records=None):
  self.write(self.layout_path(self.SCENE_JOURNAL),wire({'catalog':validate_folder_catalog(catalog),
   'moves':list(moves),'records':records or {}}))
  self.recover_scene_transaction()
 def sequence_location(self,manifest):
  return {'kind':'background' if manifest.get('group') else 'scene','sourceSha256':manifest['sourceSha256']}
 def located_sequence(self,oid,entry):
  return (self.layout_path('backgrounds/sequences/'+oid) if entry['kind']=='background'
          else self._scene_child(self._scene_dir(entry['sourceSha256']),'sequences',oid))
 def archive_slot(self,used=()):
  ms=time.time_ns()//1_000_000
  for tick in range(ms,ms+10000):
   name=datetime.fromtimestamp(tick//1000,timezone.utc).strftime('%Y%m%dT%H%M%S')+f'.{tick%1000:03d}Z'
   if name not in used and not self.layout_path(self.archive_relative(name)).exists():return name
  raise Conflict('cinematic archive slot exhausted')
 BACKGROUND_INDEX='backgrounds/meta/content.json'
 BACKGROUND_JOURNAL='.background-tx.json'
 BACKGROUND_ORDER='backgrounds/meta/order.json'
 def background_catalog(self):
  try:raw=self._read(self.layout_path(self.BACKGROUND_INDEX),1024*1024)
  except FileNotFoundError:return None
  value=json.loads(raw)
  require(raw==wire(value) and type(value)is dict and set(value)=={'schemaVersion','itemIds','entries'}
          and value['schemaVersion']=='ngs.background-folder-catalog.v1'
          and type(value['itemIds'])is list and type(value['entries'])is dict
          and value['itemIds']==sorted(value['entries'])
          and all(cinematic_match(h,CINEMATIC_DIGEST) and type(row)is dict and set(row)=={'sha256'}
                  and cinematic_match(row['sha256'],CINEMATIC_DIGEST) for h,row in value['entries'].items()),
          'background catalog integrity')
  return value
 def refresh_background_creation_order(self):
  with self.lock():
   catalog=self.background_catalog()
   if catalog:self._write_background_creation_order(catalog)
 def _write_background_creation_order(self,catalog):
  # Immutable source.json time, not replica copy time or a later animation.
  path=self.layout_path(self.BACKGROUND_ORDER)
  try: old_raw=self._read(path,1024*1024)
  except FileNotFoundError: old_raw=None
  old=json.loads(old_raw) if old_raw is not None else {}
  prior=old.get('entries',{}) if type(old)is dict and old.get('schemaVersion')=='ngs.background-creation-order.v1' else {}
  entries={}
  for h,entry in catalog['entries'].items():
   p=prior.get(h)
   if type(p)is dict and set(p)=={'sha256','publishedAtMs'} and p['sha256']==entry['sha256'] and type(p['publishedAtMs']) is int and 0<p['publishedAtMs']<2**53:
    entries[h]=p;continue
   source=self.layout_path('backgrounds/'+h+'/source.json')
   body=self._read(source,8192)
   require(sha(body)==entry['sha256'],'background publication timestamp binding')
   tick=source.stat().st_mtime_ns//1_000_000
   require(0<tick<2**53,'background publication timestamp')
   entries[h]={'sha256':entry['sha256'],'publishedAtMs':tick}
  data=wire({'schemaVersion':'ngs.background-creation-order.v1','entries':entries})
  if data!=old_raw:self.write(path,data)
 def background_item_lock(self,h):
  base=self.layout_path('backgrounds/.locks')
  base.mkdir(mode=0o700,parents=True,exist_ok=True)
  return self.lock_at(self.layout_path('backgrounds/.locks/'+h+'.lock'))
 def recover_background_transaction(self):
  path=self.layout_path(self.BACKGROUND_JOURNAL)
  try:raw=self._read(path,1024*1024)
  except FileNotFoundError:return
  tx=json.loads(raw);require(wire(tx)==raw,'background folder transaction bytes')
  for src,dst in tx['moves']:self.layout_move(src,dst)
  for rel,row in tx['records'].items():self.write(self.layout_path(rel),wire(row))
  self.write(self.layout_path(self.BACKGROUND_INDEX),wire(tx['catalog']))
  self._write_background_creation_order(self.background_catalog())
  path.unlink();seq_sync_dir(self.root)
 def background_transaction(self,catalog,moves,records=()):
  self.write(self.layout_path(self.BACKGROUND_JOURNAL),
             wire({'moves':moves,'records':dict(records),'catalog':catalog}))
  self.recover_background_transaction()
 def _ensure_unretired_source(self,sha256):
  CinematicTargetDelete(self).ensure_source_active(sha256)
 def _path(self,folder,name):
  require(folder in ('sources','results','backgrounds') and not self.layout_path(folder).is_symlink(),'cinematic folder')
  if folder=='backgrounds' and re.fullmatch(r'[a-f0-9]{64}\.(?:json|png)',name) and self.background_catalog() is not None:
   h,ext=name.rsplit('.',1)
   return self.layout_path('backgrounds/'+h+'/source.'+ext)
  p=self.layout_path(folder+'/'+name)
  require(not p.is_symlink(),'cinematic symlink')
  return p
 def _scene_dir(self,source):
  require(cinematic_match(source,CINEMATIC_DIGEST),'cinematic scene key')
  base=self.scene_root();scene=base/source
  require(not base.is_symlink() and not scene.is_symlink(),'cinematic scene links')
  return scene
 def _scene_child(self,scene,folder,name):
  require(folder in ('sequences','results'),'cinematic scene child type')
  base=scene/folder;child=base/name
  require(not base.is_symlink() and not child.is_symlink(),'cinematic scene child links')
  return child
 def _source_path(self,source,ext,*,write=False):
  require(ext in ('png','json'),'cinematic source extension')
  scene=self._scene_dir(source)
  leaf=scene/('source.'+ext)
  require(not leaf.is_symlink(),'cinematic source link')
  old=self._path('sources',source+'.'+ext)
  if scene.exists() or self.folder_catalog() is not None:return leaf
  if write and not any(self._path('sources',source+'.'+kind).exists() for kind in ('png','json')):return leaf
  return old
 def _location(self,folder,oid):
  require(cinematic_match(oid,CINEMATIC_ID) and folder in ('sequences','results'),'cinematic location key')
  root=self.root/'scene-index'
  base=root/folder; p=base/(oid+'.json')
  require(not root.is_symlink() and not base.is_symlink() and not p.is_symlink(),'cinematic location links')
  return p
 def _located_scene(self,folder,oid):
  catalog=self.folder_catalog()
  if catalog is not None:
   if folder=='results':
    source=catalog['resultLocations'].get(oid)
   else:
    entry=catalog['sequenceLocations'].get(oid)
    source=entry['sourceSha256'] if entry and entry['kind']=='scene' else None
   return self._scene_dir(source) if source else None
  try:raw=self._read(self._location(folder,oid),256)
  except FileNotFoundError:return None
  value=json.loads(raw)
  require(type(value)is dict and set(value)=={'sourceSha256'} and raw==wire(value),'cinematic location integrity')
  return self._scene_dir(value['sourceSha256'])
 def _bind_scene(self,folder,oid,source):
  previous=self._located_scene(folder,oid)
  scene=self._scene_dir(source)
  if previous is not None and previous!=scene:raise Conflict('cinematic location already assigned')
  if previous is None:
   catalog=self.folder_catalog()
   if catalog is None:self.write(self._location(folder,oid),wire({'sourceSha256':source}))
   else:
    require(folder=='results','scene sequence catalog commits with directory publish')
    catalog['resultLocations'][oid]=source
    self.publish_catalog(catalog)
  return scene
 def _result_path(self,oid,ext):
  require(ext in ('json','mp4'),'cinematic result extension')
  scene=self._located_scene('results',oid)
  if scene is not None:return self._scene_child(scene,'results',oid+'.'+ext)
  if self.folder_catalog() is not None:return self.layout_path('.unpublished/results/'+oid+'.'+ext)
  return self._path('results',oid+'.'+ext)
 def _read(self,path,maximum):
  # Directories and final entry are opened without following symlinks.
  import os,stat
  directory=os.open(path.parent,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
  try:
   with os.fdopen(os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory),'rb') as f:
    prior=os.fstat(f.fileno())
    require(stat.S_ISREG(prior.st_mode) and prior.st_nlink==1 and 0<prior.st_size<=maximum,'cinematic file')
    raw=f.read(maximum+1); after=os.fstat(f.fileno())
    require(len(raw)==prior.st_size==after.st_size and prior.st_mtime_ns==after.st_mtime_ns and prior.st_ctime_ns==after.st_ctime_ns,'cinematic source stable')
    return raw
  finally:os.close(directory)
 def cinematic_source(self,p,*,status=False):
  require(type(p)is dict and set(p)=={'sourceSha256'} and cinematic_match(p['sourceSha256'],CINEMATIC_DIGEST),'cinematic source')
  h=p['sourceSha256']
  with self.lock():
   self._ensure_unretired_source(h)
   raw=self._read(self._source_path(h,'png'),CINEMATIC_MAX)
   require(raw[:16]==b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR' and len(raw)>=33 and sha(raw)==h,'cinematic source integrity')
   w,y=struct.unpack_from('>II',raw,16)
   require(0<w<=4096 and 0<y<=4096 and w*y<=8388608,'cinematic source dimensions')
   png(raw)
   i=8
   while i<len(raw):
    size,kind=struct.unpack_from('>I4s',raw,i)
    require(kind not in (b'acTL',b'fcTL',b'fdAT'),'cinematic source must be a still PNG')
    i+=12+size
  return {'sourceSha256':h} if status else {'sourceSha256':h,'base64':base64.b64encode(raw).decode()}
 def _result(self,oid):
  require(cinematic_match(oid,CINEMATIC_ID),'cinematic result id')
  manifest_raw=self._read(self._result_path(oid,'json'),8192)
  m=json.loads(manifest_raw)
  validate_cinematic_manifest(m)
  require(m['officialRequestId']==oid and wire(m)==manifest_raw,'cinematic manifest integrity')
  scene=self._located_scene('results',oid)
  require(scene is None or scene.name==m['sourceSha256'],'cinematic result location integrity')
  data=self._read(self._result_path(oid,'mp4'),CINEMATIC_MAX)
  validate_cinematic_mp4(data,m)
  return m
 def cinematic_result(self,p):
  require(type(p)is dict and set(p)=={'officialRequestId'},'cinematic result input')
  with self.lock():return self._result(p['officialRequestId'])
 def cinematic_publish(self,p):
  require(type(p)is dict and set(p)=={'manifest','base64'} and type(p['base64'])is str and
          len(p['base64'])<=4*((CINEMATIC_MAX+2)//3),'cinematic publish')
  m=p['manifest'];validate_cinematic_manifest(m)
  raw=base64.b64decode(p['base64'],validate=True);validate_cinematic_mp4(raw,m)
  oid=m['officialRequestId']
  with self.lock():
   self._ensure_unretired_source(m['sourceSha256'])
   source=m['sourceSha256']
   catalog=self.folder_catalog()
   if catalog is not None:
    scene=self._scene_dir(source)
    require(scene.is_dir(),'cinematic result source folder unavailable')
    previous=catalog['resultLocations'].get(oid)
    if previous is not None:
     if previous!=source or self._result(oid)!=m:raise Conflict('cinematic immutable receipt conflict')
     return m
    stage=self.layout_path(self.scene_local('.result-stage/'+oid))
    files=(('mp4',raw),('json',wire(m)))
    moves=[]
    for ext,data in files:
     pth=stage/('result.'+ext)
     if pth.exists() and self._read(pth,CINEMATIC_MAX)!=data:raise Conflict('cinematic staged result changed')
     if not pth.exists():self.write(pth,data)
     dest=self._scene_child(scene,'results',oid+'.'+ext)
     moves.append((self.layout_relative(pth),self.layout_relative(dest)))
    catalog['resultLocations'][oid]=source
    self.commit_scene_transaction(catalog,moves)
    if stage.is_dir():stage.rmdir()
    return self._result(oid)
   if self._scene_dir(source).exists() and not any(self._path('results',oid+'.'+x).exists() for x in ('json','mp4')):
    self._bind_scene('results',oid,source)
   video=self._result_path(oid,'mp4'); metadata=self._result_path(oid,'json')
   if metadata.exists():
    if self._result(oid)!=m:raise Conflict('cinematic immutable receipt conflict')
    return m
   # MP4 is persisted and checked before the catalog sidecar becomes visible.
   # An interrupted write is resumable only with the identical result bytes.
   if video.exists():
    if self._read(video,CINEMATIC_MAX)!=raw:raise Conflict('cinematic immutable video conflict')
   else:self.write(video,raw)
   require(self._read(video,CINEMATIC_MAX)==raw,'cinematic video readback')
   self.write(metadata,wire(m))
   return self._result(oid)

# Native PNG sequences share the cinematic authentication scope. Frames are
# never written to a visible result path until the whole manifest verifies.
import math,os,stat

SEQUENCE_ROUTE='/v1/workflow/cinematics-sequence'
SEQUENCE_MAX_FRAME=4*1024*1024
SEQUENCE_QHD_FRAME=16*1024*1024
QHD_PROOF={'method':'uniform-resize-v1','width':2560,'height':1440}
SEQUENCE_MAX_TOTAL=64*1024*1024
SEQUENCE_FRAME_COUNT=45
CINEMATIC_FRAME_COUNT=81
SEQUENCE_KEYS={'schemaVersion','projectId','officialRequestId','sourceSha256','width','height',
               'masterFps','frameCount','frames','playback'}

def sequence_playback(p):
 require(type(p)is dict and set(p)=={'durationFrames','speedCurve','cameraCurve'},'sequence playback fields')
 length=p['durationFrames']
 require(type(length)is int and 1<=length<=1440,'sequence duration')
 def bounded(n,low,high):
  return type(n) in (int,float) and low<=n<=high and math.isfinite(n)
 for name,limits in (('speedCurve',{'rate':(0,4)}),('cameraCurve',{'zoom':(1,3),'x':(0,1),'y':(0,1)})):
  points=p[name]
  require(type(points)is list and 1<=len(points)<=128,'sequence playback points')
  prior=-1
  for i,pt in enumerate(points):
   require(type(pt)is dict and set(pt)=={'frame',*limits} and type(pt['frame'])is int and
    prior<pt['frame']<length and (i>0 or pt['frame']==0) and
    all(bounded(pt[k],*limits[k]) for k in limits),'sequence playback curve')
   prior=pt['frame']
 return p

def seq_frame_meta(value,index=None,*,qhd=False):
 require(type(value)is dict and set(value)=={'index','sha256','bytes'} and
  type(value['index'])is int and 0<=value['index']<CINEMATIC_FRAME_COUNT and
  (index is None or value['index']==index) and cinematic_match(value['sha256'],CINEMATIC_DIGEST) and
  type(value['bytes'])is int and 0<value['bytes']<=(SEQUENCE_QHD_FRAME if qhd else SEQUENCE_MAX_FRAME),'sequence frame metadata')
 return value

def seq_manifest(m):
 require(type(m)is dict and set(m)-{'title','generation'} in (SEQUENCE_KEYS,SEQUENCE_KEYS|{'group'},SEQUENCE_KEYS|{'group','upscale'},SEQUENCE_KEYS|{'upscale'}) and m['schemaVersion']=='ngs.cinematic-sequence-result.v1' and
  m['projectId']=='binari' and cinematic_match(m['officialRequestId'],CINEMATIC_ID) and
  cinematic_match(m['sourceSha256'],CINEMATIC_DIGEST) and type(m['masterFps'])is int and m['masterFps'] in (16,24) and
  type(m['frameCount'])is int and
  all(type(m[k])is int for k in ('width','height')) and
  type(m['frames'])is list,'sequence manifest')
 if 'title' in m:
  title=m['title']
  require('group' not in m and type(title)is str and 1<=len(title)<=120 and len(title.encode('utf-8'))<=480 and
    title.strip()==title and not any(ord(c)<32 or ord(c)==127 for c in title),'sequence title')
 if 'generation' in m:
  v=m['generation'];prompt=v.get('motionPrompt') if type(v)is dict else None
  require('group' not in m and 'upscale' not in m and 'title' in m and type(v)is dict and set(v)=={'seed','steps','motionPrompt'} and
   type(v['seed'])is int and 0<=v['seed']<2**48 and type(v['steps'])is int and v['steps'] in (4,8,12,16,20) and
   type(prompt)is str and 1<=len(prompt)<=1000 and len(prompt.encode('utf-8'))<=2000 and prompt.strip()==prompt and
   not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]|\bembedding:',prompt,re.I),'sequence generation settings')
 playback=sequence_playback(m['playback'])
 compact='group' in m and playback['durationFrames']==84 and len(playback['speedCurve'])==1 and playback['speedCurve'][0]['rate']==1/6
 grouped='group' in m
 short=grouped and playback['durationFrames']==17 and len(playback['speedCurve'])==1 and playback['speedCurve'][0]['rate']==1
 require(not grouped or m['masterFps']==(16 if short else 24),'sequence rate')
 require(not short or playback['cameraCurve']==[{'frame':0,'zoom':1,'x':.5,'y':.5}],'sequence native background camera')
 count=(17 if short else 8 if compact else SEQUENCE_FRAME_COUNT) if grouped else m['frameCount']
 compact=compact or short
 require(grouped or count in range(17,CINEMATIC_FRAME_COUNT+1,4),'cinematic frame grid')
 require(m['frameCount']==count and len(m['frames'])==count and (not compact or 'upscale' in m),'sequence frame count')
 qhd=False
 bg_derived='group' in m and type(m.get('upscale'))is dict and 'sourceSequenceId' in m['upscale']
 if bg_derived:
  u=m['upscale']
  require(set(u)=={'model','scale','sourceWidth','sourceHeight','sourceSequenceId'} and
   u['model']=='seedvr2-7b-fp16' and type(u['scale'])is int and u['scale']==2 and cinematic_match(u['sourceSequenceId'],CINEMATIC_ID) and
   u['sourceSequenceId']!=m['officialRequestId'] and all(type(u[k])is int and 128<=u[k]<=2560 for k in ('sourceWidth','sourceHeight')) and
   u['sourceWidth']*9==u['sourceHeight']*16 and (m['width'],m['height'])==(2*u['sourceWidth'],2*u['sourceHeight']),'background derivative geometry')
  qhd=True
 elif 'upscale' in m:
  u=m['upscale']
  if type(u)is dict and 'finalGeometry' in u:
   require(compact and u['finalGeometry']==QHD_PROOF and (u.get('sourceWidth'),u.get('sourceHeight'))==(512,288),'sequence QHD proof')
   qhd=True
   u={k:v for k,v in u.items() if k!='finalGeometry'}
  base={'model','scale','sourceWidth','sourceHeight'}
  derived='group' not in m
  require(not derived or type(u)is dict and set(u)==base|{'sourceSequenceId'} and
   cinematic_match(u['sourceSequenceId'],CINEMATIC_ID) and u['sourceSequenceId']!=m['officialRequestId'],'sequence derivative lineage')
  require(type(u)is dict and (derived or set(u) in (base,base|{'pixelCorrection'})) and u['model']=='seedvr2-7b-fp16' and
   type(u['scale'])is int and u['scale']==2 and
   all(type(u[k])is int and 128<=u[k]<=512 and u[k]%32==0 for k in ('sourceWidth','sourceHeight')),'sequence upscale geometry')
  pixel=type(m.get('group'))is dict and m['group'].get('variant')=='pixel'
  reduced=compact and pixel
  if 'pixelCorrection' in u:
   c=u['pixelCorrection'];keys={'method','upscaledFramesSha256'}|({'downscale'} if reduced else set())
   require(pixel and type(c)is dict and set(c)==keys and c['method']=='reference-palette-v1' and
    cinematic_match(c['upscaledFramesSha256'],CINEMATIC_DIGEST) and
    (not reduced or type(c['downscale'])is int and c['downscale']==2),'sequence pixel correction proof')
  else:require(not reduced,'sequence pixel correction proof')
  scale=1 if reduced else 2
  require((m['width'],m['height'])==(BACKGROUND_QHD if qhd else (u['sourceWidth']*scale,u['sourceHeight']*scale)),'sequence final geometry')
 else:require(all(128<=m[k]<=512 and m[k]%32==0 for k in ('width','height')),'sequence legacy geometry')
 require(sum(seq_frame_meta(row,i,qhd=qhd)['bytes'] for i,row in enumerate(m['frames']))<=SEQUENCE_MAX_TOTAL*(2 if 'upscale' in m else 1),'sequence byte budget')
 if 'group' in m:
  group=m['group']
  require(type(group)is dict and set(group)=={'requestId','variant','backgroundSha256'} and
   cinematic_match(group['requestId'],CINEMATIC_ID) and cinematic_match(group['backgroundSha256'],CINEMATIC_DIGEST) and
   group['variant'] in ('normal','cinematic','spiritual','pixel') and m['officialRequestId']==(group['requestId'] if bg_derived else 'request.official.'+
   sha(json.dumps([group['requestId'],'background_animation_'+group['variant']],separators=(',',':')).encode())),'sequence group integrity')
 return m

def seq_large(w,h):
 return (w,h)==BACKGROUND_QHD or 512<w<=5120 and w*9==h*16

def seq_png(raw,line):
 require(len(raw)==line['bytes'] and sha(raw)==line['sha256'] and len(raw)>=57 and
  raw[:16]==b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR' and raw[24:29]==b'\x08\x02\0\0\0','sequence RGB integrity')
 w,h=struct.unpack_from('>II',raw,16)
 require(seq_large(w,h) or all(128<=v<=512 and v%32==0 for v in (w,h)) or
  all(256<=v<=1024 and v%64==0 for v in (w,h)),'sequence geometry')
 require(len(raw)<=(SEQUENCE_QHD_FRAME if seq_large(w,h) else SEQUENCE_MAX_FRAME),'sequence frame geometry/byte binding')
 png(raw)
 at=8
 while at<len(raw):
  n,kind=struct.unpack_from('>I4s',raw,at)
  require(kind not in (b'acTL',b'fcTL',b'fdAT',b'tRNS'),'sequence frame must be still RGB')
  at+=12+n
 return w,h

def seq_sync_dir(p):
 fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:os.fsync(fd)
 finally:os.close(fd)

class CinematicSequenceStore(CinematicStore):
 def _seq_dir(self,name):
  catalog=self.folder_catalog()
  if catalog is not None:
   if name.startswith('.staged-'):
    require(re.fullmatch(r'\.staged-request\.official\.[a-f0-9]{64}(?:-[0-9]+)?',name),'cinematic staged sequence id')
    return self.layout_path('.sequence-stage/'+name)
   require(cinematic_match(name,CINEMATIC_ID),'cinematic sequence id')
   entry=catalog['sequenceLocations'].get(name)
   return self.located_sequence(name,entry) if entry else self.layout_path('.unpublished/sequences/'+name)
  base=self.root/'sequences'
  require(not base.is_symlink(),'sequence scope folder')
  if not name.startswith('.'):
   scene=self._located_scene('sequences',name)
   if scene is not None:return self._scene_child(scene,'sequences',name)
  child=base/name
  require(not child.is_symlink(),'sequence result folder')
  return child
 def _seq_frames(self,root):
  p=root/'frames'
  require(not p.is_symlink(),'sequence frames folder')
  return p
 def _seq_verify_frames(self,root,m):
  folder=self._seq_frames(root)
  expected={f'{row["index"]:04}.png' for row in m['frames']}
  require({p.name for p in folder.iterdir()}==expected,'sequence files incomplete')
  for row in m['frames']:
   raw=self._read(folder/f'{row["index"]:04}.png',SEQUENCE_QHD_FRAME if seq_large(m['width'],m['height']) else SEQUENCE_MAX_FRAME)
   require(seq_png(raw,row)==(m['width'],m['height']),'sequence frame geometry mismatch')
 def _seq_result(self,oid):
  require(cinematic_match(oid,CINEMATIC_ID),'sequence result id')
  folder=self._seq_dir(oid)
  raw=self._read(folder/'manifest.json',64*1024)
  m=seq_manifest(json.loads(raw))
  require(m['officialRequestId']==oid and wire(m)==raw,'sequence receipt integrity')
  settings=folder/'generation.json'
  if settings.exists() or settings.is_symlink():
   payload=self._read(settings,8192);data=json.loads(payload)
   require(type(data)is dict and set(data)=={'manifestSha256','generation'} and
    data['manifestSha256']==hashlib.sha256(raw).hexdigest() and wire(data)==payload,'sequence settings integrity')
   m=seq_manifest({**m,'generation':data['generation']})
  scene=self._located_scene('sequences',oid)
  require(scene is None or scene.name==m['sourceSha256'] and not m.get('group'),'sequence scene integrity')
  self._seq_verify_frames(folder,m)
  return m
 def cinematic_sequence_result(self,p):
  require(type(p)is dict and set(p)=={'officialRequestId'},'sequence result request')
  with self.lock():return self._seq_result(p['officialRequestId'])
 def cinematic_sequence_frame(self,p):
  require(type(p)is dict and set(p) in ({'officialRequestId','frame'},{'officialRequestId','frame','claimStamp'}) and cinematic_match(p['officialRequestId'],CINEMATIC_ID),'sequence frame request')
  oid=p['officialRequestId']; frame=p['frame']; attempt=self._upscale_stage_suffix(p)
  require(type(frame)is dict and set(frame)=={'index','sha256','bytes','base64'} and type(frame['base64'])is str and
   len(frame['base64'])<=4*((SEQUENCE_QHD_FRAME+2)//3),'sequence frame packet')
  meta=seq_frame_meta({k:v for k,v in frame.items() if k!='base64'},qhd=True)
  data=base64.b64decode(frame['base64'],validate=True)
  geometry=seq_png(data,meta)
  qhd=seq_large(*geometry)
  require(not qhd or (attempt or geometry==BACKGROUND_QHD and meta['index']<17),'sequence large stage binding')
  frame_limit=SEQUENCE_QHD_FRAME if qhd else SEQUENCE_MAX_FRAME
  index=meta['index']; name=f'{index:04}.png'
  with self.lock():
   catalog=self.folder_catalog()
   if catalog is not None and oid in catalog['archiveSequenceIds']:raise Conflict('cinematic sequence archived')
   final=self._seq_dir(oid)
   if final.exists():
    # Replayed frame acknowledgements validate just that immutable frame.
    raw=self._read(final/'manifest.json',64*1024)
    m=seq_manifest(json.loads(raw))
    require(wire(m)==raw and m['officialRequestId']==oid,'sequence receipt integrity')
    if index>=len(m['frames']) or m['frames'][index]!=meta or self._read(self._seq_frames(final)/name,frame_limit)!=data:
     raise Conflict('immutable sequence frame')
   else:
    stage=self._seq_dir('.staged-'+oid+attempt)
    folder=self._seq_frames(stage); dest=folder/name
    if dest.exists() or dest.is_symlink():
     if self._read(dest,frame_limit)!=data:raise Conflict('sequence staged frame changed')
    else:
     saved=0
     if folder.exists():
      for f in folder.iterdir():
       n=f.lstat()
       require(re.fullmatch(r'00(?:[0-7][0-9]|80)\.png',f.name) and stat.S_ISREG(n.st_mode) and n.st_nlink==1 and
        0<n.st_size<=frame_limit,'sequence stage integrity')
       saved+=n.st_size
     require(saved+len(data)<=SEQUENCE_MAX_TOTAL*(2 if max(geometry)>512 else 1),'sequence stage byte budget')
     self.write(dest,data)
     require(self._read(dest,frame_limit)==data,'sequence stage readback')
   return {'ok':True,'index':index,'sha256':meta['sha256']}
 def _upscale_stage_suffix(self,p):
  if 'claimStamp' not in p:return ''
  stamp=p['claimStamp'];require(type(stamp)is int and 0<stamp<2**53,'sequence attempt stamp')
  return '-'+str(stamp)
 def cinematic_sequence_publish(self,p):
  require(type(p)is dict and set(p) in ({'manifest'},{'manifest','claimStamp','expectedRevision'}),'sequence publish request')
  manifest=seq_manifest(p['manifest']);oid=manifest['officialRequestId'];attempt=self._upscale_stage_suffix(p)
  require(bool(attempt)==('sourceSequenceId' in manifest.get('upscale',{})),'sequence upscale attempt binding')
  with self.lock():
   self._ensure_unretired_source(manifest['sourceSha256'])
   catalog=self.folder_catalog()
   if catalog is not None and oid in catalog['archiveSequenceIds']:
    raise Conflict('cinematic sequence archived')
   if attempt:
    revision=p['expectedRevision']; original=manifest['upscale']['sourceSequenceId']
    require(type(revision)is int and 0<=revision<MAX_SAFE_INTEGER and original!=oid,'sequence upscale source pin')
    pin_folder,pin=self._playback_base(original)
    group=manifest.get('group')
    if group is None:require('group' not in pin and 'upscale' not in pin,'sequence upscale source kind')
    else:
     require(type(pin.get('group'))is dict and group=={**pin['group'],'requestId':oid} and
      'sourceSequenceId' not in pin.get('upscale',{}),'background upscale source kind')
     self._ensure_unretired_source(group['backgroundSha256'])
    require(pin['sourceSha256']==manifest['sourceSha256'] and
     (pin['masterFps'],pin['frameCount'])==(manifest['masterFps'],manifest['frameCount']) and
     (pin['width'],pin['height'])==(manifest['upscale']['sourceWidth'],manifest['upscale']['sourceHeight']) and
     (not hasattr(self,'_archived') or original not in self._archived()),'sequence upscale source pin')
    timeline=self._playback_current(pin_folder,pin)
    if timeline['revision']!=revision or timeline['playback']!=manifest['playback']:
     raise Conflict('upscale playback revision changed')
   final=self._seq_dir(oid)
   if final.exists():
    if self._seq_result(oid)!=manifest:raise Conflict('immutable sequence manifest')
    return manifest
   stage=self._seq_dir('.staged-'+oid+attempt)
   self._seq_verify_frames(stage,manifest)
   # Keep the playback manifest byte-compatible with already installed readers.
   raw=wire({k:v for k,v in manifest.items() if k!='generation'})
   self.write(stage/'manifest.json',raw)
   require(self._read(stage/'manifest.json',64*1024)==raw,'sequence pre-publication manifest readback')
   if 'generation' in manifest:
    settings=wire({'manifestSha256':hashlib.sha256(raw).hexdigest(),'generation':manifest['generation']})
    self.write(stage/'generation.json',settings)
    require(self._read(stage/'generation.json',8192)==settings,'sequence pre-publication settings readback')
   elif (stage/'generation.json').exists() or (stage/'generation.json').is_symlink():
    raise Conflict('sequence staged settings changed')
   if catalog is not None:
    entry=self.sequence_location(manifest)
    final=self.located_sequence(oid,entry)
    landing=stage
    if entry['kind']=='scene':
     require(self._scene_dir(manifest['sourceSha256']).is_dir(),'cinematic sequence source folder')
     if self.scene_root_active():
      # Frame intake has no scene/background destination yet. Build a verified
      # hidden landing directory on the target bind mount before journaling an
      # atomic same-mount rename. Partial copies are retryable and invisible.
      landing=self.layout_path(self.scene_local('.sequence-stage/'+stage.name))
      for frame in manifest['frames']:
       name=f'{frame["index"]:04}.png'
       content=self._read(self._seq_frames(stage)/name,SEQUENCE_QHD_FRAME)
       target=self._seq_frames(landing)/name
       if target.exists() or target.is_symlink():
        if self._read(target,SEQUENCE_QHD_FRAME)!=content:raise Conflict('cinematic landing frame changed')
       else:self.write(target,content)
      self._seq_verify_frames(landing,manifest)
      self.write(landing/'manifest.json',raw)
      if 'generation' in manifest:self.write(landing/'generation.json',self._read(stage/'generation.json',8192))
      else:require(not (landing/'generation.json').exists() and not (landing/'generation.json').is_symlink(),'cinematic landing settings changed')
    catalog['sequenceLocations'][oid]=entry
    self.commit_scene_transaction(catalog,[(self.layout_relative(landing),self.layout_relative(final))])
    if landing!=stage:
     from shutil import rmtree
     # Publication is committed. Any abandoned pre-publish stage is hidden.
     rmtree(stage,ignore_errors=True)
    return self._seq_result(oid)
   # The rename is the single visibility boundary. Its source and destination
   # are siblings in the same controlled mount. Folders are committed once.
   if not manifest.get('group') and self._scene_dir(manifest['sourceSha256']).exists():
    scene=self._bind_scene('sequences',oid,manifest['sourceSha256'])
    final=self._scene_child(scene,'sequences',oid)
    final.parent.mkdir(mode=0o700,exist_ok=True)
   os.rename(stage,final)
   seq_sync_dir(final.parent)
   return self._seq_result(oid)

PLAYBACK_ROUTE='/v1/workflow/cinematics-playback'
PLAYBACK_SCHEMA='ngs.cinematic-playback-state.v1'
PLAYBACK_LIMIT=64*1024
MAX_SAFE_INTEGER=2**53-1

def playback_state(value,oid):
 require(type(value)is dict and set(value)=={'schemaVersion','projectId','sequenceId','revision','playback'} and
  value['schemaVersion']==PLAYBACK_SCHEMA and value['projectId']=='binari' and value['sequenceId']==oid and
  type(value['revision'])is int and 1<=value['revision']<=MAX_SAFE_INTEGER,'playback state')
 sequence_playback(value['playback'])
 return value

def playback_edit(value):
 require(type(value)is dict and set(value)=={'officialRequestId','sequenceId','expectedRevision','playback'} and
  all(cinematic_match(value[k],CINEMATIC_ID) for k in ('officialRequestId','sequenceId')) and
  type(value['expectedRevision'])is int and 0<=value['expectedRevision']<MAX_SAFE_INTEGER,'playback edit fields')
 sequence_playback(value['playback'])
 return value

class CinematicPlaybackStore(CinematicSequenceStore):
 def _playback_base(self,oid):
  require(cinematic_match(oid,CINEMATIC_ID),'playback sequence id')
  folder=self._seq_dir(oid)
  raw=self._read(folder/'manifest.json',64*1024)
  m=seq_manifest(json.loads(raw))
  require(m['officialRequestId']==oid and wire(m)==raw,'playback original manifest integrity')
  scene=self._located_scene('sequences',oid)
  require(scene is None or scene.name==m['sourceSha256'] and not m.get('group'),'playback scene integrity')
  return folder,m
 def _playback_current(self,folder,manifest):
  oid=manifest['officialRequestId'];path=folder/'timeline.json'
  try:raw=self._read(path,PLAYBACK_LIMIT)
  except FileNotFoundError:return {'revision':0,'playback':manifest['playback']}
  state=playback_state(json.loads(raw),oid)
  require(wire(state)==raw,'playback state integrity')
  return state
 def _playback_plan(self,edit,folder):
  rev=edit['expectedRevision']+1
  state={'schemaVersion':PLAYBACK_SCHEMA,'projectId':'binari','sequenceId':edit['sequenceId'],
         'revision':rev,'playback':edit['playback']}
  receipts=folder/'.playback-receipts'; require(not receipts.is_symlink(),'playback receipt directory')
  entry=receipts/(str(rev)+'.json')
  receipt={'officialRequestId':edit['officialRequestId'],'state':state}
  return state,entry,receipt
 def cinematic_upscale_input(self,p):
  require(type(p)is dict and set(p)-{'background'} in ({'sequenceId','expectedRevision'},{'sequenceId','expectedRevision','index'}) and ('background' not in p or p['background'] is True) and
   type(p['expectedRevision'])is int and 0<=p['expectedRevision']<MAX_SAFE_INTEGER,'upscale input scope')
  with self.lock():
   folder,m=self._playback_base(p['sequenceId'])
   self._ensure_unretired_source(m['sourceSha256'])
   require(not hasattr(self,'_archived') or p['sequenceId'] not in self._archived(),'upscale source archived')
   if p.get('background'):
    require('group' in m and m['width']*9==m['height']*16 and
      'sourceSequenceId' not in m.get('upscale',{}),'upscale requires native 16:9 background')
    self._ensure_unretired_source(m['group']['backgroundSha256'])
   else:require('group' not in m and 'upscale' not in m,'upscale requires original cinematic')
   current=self._playback_current(folder,m)
   if current['revision']!=p['expectedRevision']:raise Conflict('upscale playback revision changed')
   if 'index' not in p:return {'manifest':m,'playback':current['playback']}
   i=p['index']
   require(type(i)is int and 0<=i<len(m['frames']),'upscale frame index')
   f=m['frames'][i];raw=self._read(self._seq_frames(folder)/f'{i:04}.png',SEQUENCE_QHD_FRAME if seq_large(m['width'],m['height']) else SEQUENCE_MAX_FRAME)
   require(seq_png(raw,f)==(m['width'],m['height']),'upscale input frame integrity')
   return {**f,'base64':base64.b64encode(raw).decode('ascii')}
 def cinematic_playback_target(self,packet):
  require(type(packet)is dict and set(packet)=={'sequenceId','expectedRevision'} and
   type(packet['expectedRevision'])is int and 0<=packet['expectedRevision']<MAX_SAFE_INTEGER,'playback target')
  with self.lock():
   folder,m=self._playback_base(packet['sequenceId'])
   if 'title' in m:raise Conflict('named sequence playback is fixed')
   current=self._playback_current(folder,m)
   if current['revision']!=packet['expectedRevision']:raise Conflict('playback target moved')
   return {'ok':True,'sequenceId':packet['sequenceId'],'revision':current['revision']}
 def cinematic_playback_update(self,packet):
  edit=playback_edit(packet)
  with self.lock():
   folder,m=self._playback_base(edit['sequenceId'])
   if 'title' in m:raise Conflict('named sequence playback is fixed')
   current=self._playback_current(folder,m)
   state,entry,receipt=self._playback_plan(edit,folder);frozen=wire(receipt)
   # Freeze the winning update before advancing the public state. A competing
   # request cannot take this revision after an interrupted write. Retry of
   # the owning request either continues or returns its immutable receipt.
   if entry.exists() or entry.is_symlink():
    if self._read(entry,PLAYBACK_LIMIT)!=frozen:raise Conflict('playback revision owned by another request')
   elif current['revision']!=edit['expectedRevision']:
    raise Conflict('playback update stale')
   else:self.write(entry,frozen)
   if current['revision']==edit['expectedRevision']:
    self.write(folder/'timeline.json',wire(state))
    require(self._playback_current(folder,m)==state,'playback durable write')
   else:
    require(current['revision']>=state['revision'] and
            (current['revision']>state['revision'] or current==state),'playback receipt not committed')
   require(self._read(entry,PLAYBACK_LIMIT)==frozen,'playback receipt readback')
   return state
 def cinematic_playback_result(self,packet):
  edit=playback_edit(packet)
  with self.lock():
   folder,m=self._playback_base(edit['sequenceId'])
   state,entry,receipt=self._playback_plan(edit,folder)
   current=self._playback_current(folder,m)
   require(current['revision']>=state['revision'] and
    (current['revision']>state['revision'] or current==state) and
    self._read(entry,PLAYBACK_LIMIT)==wire(receipt),'playback result evidence')
   return state

SOURCE_ROUTE='/v1/workflow/cinematics-source'
ARCHIVE_ROUTE='/v1/workflow/cinematics-sequence-remove'
SOURCE_SCHEMA='ngs.cinematic-source-result.v1'
BACKGROUND_ROUTE='/v1/workflow/cinematics-background'
BACKGROUND_SCHEMA='ngs.background-source-result.v1'
BACKGROUND_VARIANT_SCHEMA='ngs.background-source-result.v2'
ARCHIVE_SCHEMA='ngs.cinematic-sequence-archive.v1'
ARCHIVE_LIMIT=1024*1024
MAX_ARCHIVED=4096

def source_entry(m,background=False):
 fields={'schemaVersion','projectId','officialRequestId','title','sha256','bytes','width','height'}
 variant=background and type(m)is dict and m.get('schemaVersion')==BACKGROUND_VARIANT_SCHEMA
 if variant:
  fields|={'variant','parentRequestId','sourceSha256'}
  require(set(m)==fields and m['variant'] in ('original','spiritual','pixel-draft','pixel') and
     cinematic_match(m['parentRequestId'],CINEMATIC_ID) and
     (m['sourceSha256'] is None and m['variant']=='original' or cinematic_match(m['sourceSha256'],CINEMATIC_DIGEST)) and
     m['sourceSha256']!=m['sha256'],'background variant binding')
  keys={'original':'background_original','spiritual':'background_spiritual','pixel-draft':'background_pixel_generate'}
  expected=('request.official.'+sha(wire([m['parentRequestId'],keys[m['variant']]]))
           if m['variant'] in keys else m['parentRequestId'])
  require(m['officialRequestId']==expected,'background variant result identity')
 if not background and type(m)is dict and 'storyDirection' in m:
  from story_contract import SLUG,revision as story_revision
  pin=m['storyDirection']
  fields.update(('storyDirection','storyOwnerId'))
  require(cinematic_match(m.get('storyOwnerId'),CINEMATIC_ID) and m['storyOwnerId']!=pin.get('storyId') if type(pin)is dict else False,
          'story direction owner id')
  require(type(pin)is dict and set(pin)=={'storyId','revision','beatIds'} and cinematic_match(pin['storyId'],CINEMATIC_ID) and
      story_revision(pin['revision']) and type(pin['beatIds'])is list and len(pin['beatIds'])==1 and cinematic_match(pin['beatIds'][0],SLUG),
      'story direction source binding')
 draft=variant and m['variant']=='pixel-draft'
 require(type(m)is dict and set(m)==fields and
  m['schemaVersion']==(BACKGROUND_VARIANT_SCHEMA if variant else BACKGROUND_SCHEMA if background else SOURCE_SCHEMA) and m['projectId']=='binari' and cinematic_match(m['officialRequestId'],CINEMATIC_ID) and
  cinematic_match(m['sha256'],CINEMATIC_DIGEST) and type(m['bytes'])is int and 0<m['bytes']<=(BACKGROUND_MAX if background and (draft or (m['width'],m['height'])==BACKGROUND_QHD) else CINEMATIC_MAX) and
  type(m['title'])is str and 1<=len(m['title'])<=120 and m['title']==m['title'].strip() and
  type(m['width'])is int and type(m['height'])is int and ((m['width'],m['height']) in ((1536,1024),BACKGROUND_QHD) if background and not draft else
   1<=m['width']<=4096 and 1<=m['height']<=4096 and m['width']*m['height']<=8388608 and
   (not draft or abs(m['width']*9-m['height']*16)<=8 or (m['width'],m['height'])==(1536,1024))),'source metadata')
 return m

def source_image(raw,m):
 require(len(raw)==m['bytes'] and sha(raw)==m['sha256'] and len(raw)>=57 and
  raw[:16]==b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR' and
  struct.unpack_from('>II',raw,16)==(m['width'],m['height']),'source image digest/size')
 png(raw)
 at=8
 while at<len(raw):
  n,k=struct.unpack_from('>I4s',raw,at)
  require(k not in (b'acTL',b'fcTL',b'fdAT'),'source image still')
  at+=12+n

def archive_ids(ids,limit=30):
 require(type(ids)is list and 1<=len(ids)<=limit and all(cinematic_match(p,CINEMATIC_ID) for p in ids) and
  len(set(ids))==len(ids),'archive selection')
 return ids

BACKGROUND_DELETE_ROOT='canonical-files/binari/cinematics/backgrounds'

class CinematicProjectStore(CinematicPlaybackStore):
 def plan_folder_migration(self,*,verify_frames=True):
  """Compute exact operator migration without touching files."""
  require(self.folder_catalog() is None,'cinematic folder layout already active')
  archive=self._archived();catalog={'schemaVersion':CINEMATIC_FOLDER_SCHEMA,
      'sequenceLocations':{},'resultLocations':{},'archiveSequenceIds':sorted(archive)}
  sources=set();used=[];out={'scenes':0,'movedSources':0,'movedSequences':0,'nestedSequences':0,
                           'backgroundSequences':0,'archivedFolders':0,'retirementMarkers':0,'results':0}
  moves=[];records={}
  def rel(path):return self.layout_relative(path)
  def move(before,after):
   src=rel(before);dst=rel(after) if isinstance(after,Path) else after
   require(not self.layout_path(dst).exists() and all(d!=dst and b!=src for b,d in moves),'cinematic migration collision')
   moves.append((src,dst))
  def picture(f,h,image):
   raw=self._read(f,8192);manifest=source_entry(json.loads(raw))
   require(raw==wire(manifest) and manifest['sha256']==h,'cinematic migration source pin')
   source_image(self._read(image,CINEMATIC_MAX),manifest)
  scene_root=self.layout_path('scenes')
  if scene_root.exists():
   for scene in sorted(scene_root.iterdir()):
    h=scene.name;require(scene.is_dir() and not scene.is_symlink() and cinematic_match(h,CINEMATIC_DIGEST),'cinematic scene structure')
    picture(scene/'source.json',h,scene/'source.png');sources.add(h)
  legacy_sources=self.layout_path('sources')
  if legacy_sources.exists():
   visible=list(legacy_sources.iterdir())
   for leaf in sorted(visible):
    if leaf.name.startswith('.removed-'):
     h=leaf.name.removeprefix('.removed-').removesuffix('.json')
     require(cinematic_match(h,CINEMATIC_DIGEST) and leaf.name=='.removed-'+h+'.json','unknown source marker')
     raw=self._read(leaf,8192);manifest=source_entry(json.loads(raw))
     require(raw==wire(manifest) and h==manifest['sha256'],'cinematic retired source binding')
     move(leaf,'.retired-sources/'+h+'.json');out['retirementMarkers']+=1
     continue
    require(leaf.suffix in ('.png','.json') and cinematic_match(leaf.stem,CINEMATIC_DIGEST),'unknown legacy source')
    if leaf.suffix=='.png':
     h=leaf.stem;require(h not in sources and leaf.with_suffix('.json').is_file(),'overlapping or unbound cinematic source')
     picture(leaf.with_suffix('.json'),h,leaf)
     scene=self._scene_dir(h)
     move(leaf,scene/'source.png');move(leaf.with_suffix('.json'),scene/'source.json')
     sources.add(h);out['movedSources']+=1
    else:require(leaf.with_suffix('.png').is_file(),'cinematic standalone source metadata')
  out['scenes']=len(sources)
  def sequence(folder,nested_source=None):
   oid=folder.name
   require(folder.is_dir() and not folder.is_symlink() and cinematic_match(oid,CINEMATIC_ID),'unknown cinematic sequence folder')
   raw=self._read(folder/'manifest.json',64*1024)
   manifest=seq_manifest(json.loads(raw))
   require(manifest['officialRequestId']==oid and wire(manifest)==raw,'cinematic migration sequence pin')
   if verify_frames:self._seq_verify_frames(folder,manifest)
   entry=self.sequence_location(manifest);h=entry['sourceSha256']
   if oid in archive:
    require(entry['kind']=='scene','background sequence archive conflict')
    stamp=self.archive_slot(used);used.append(stamp)
    move(folder,'.versions/'+stamp+'/target')
    records['.versions/'+stamp+'/archive.json']={'sequenceId':oid,'sourceSha256':h,'manifestSha256':sha(raw),
                                                 'origin':'legacy-sequence-archive'}
    out['archivedFolders']+=1
    return
   require(oid not in catalog['sequenceLocations'],'cinematic duplicate sequence')
   if nested_source is not None:
    require(entry['kind']=='scene' and h==nested_source,'cinematic nested sequence binding')
    out['nestedSequences']+=1
   elif entry['kind']=='background':
    move(folder,self.located_sequence(oid,entry));out['backgroundSequences']+=1
   else:
    require(h in sources,'active sequence source unavailable')
    move(folder,self.located_sequence(oid,entry));out['movedSequences']+=1
   catalog['sequenceLocations'][oid]=entry
  for h in sorted(sources):
   parent=self._scene_dir(h)/'sequences'
   if parent.exists():
    for folder in sorted(parent.iterdir()):sequence(folder,h)
  flat_sequences=self.layout_path('sequences')
  if flat_sequences.exists():
   for folder in sorted(flat_sequences.iterdir()):
    if folder.name.startswith('.staged-'):
     require(folder.is_dir() and re.fullmatch(r'\.staged-request\.official\.[a-f0-9]{64}(?:-[0-9]+)?',folder.name),'unknown staged sequence')
     move(folder,'.sequence-stage/'+folder.name)
    else:sequence(folder)
  def result_pair(folder,scene=None):
   if not folder.exists():return
   for leaf in sorted(folder.iterdir()):
    require(leaf.suffix in ('.json','.mp4') and cinematic_match(leaf.stem,CINEMATIC_ID)
            and leaf.with_suffix('.mp4' if leaf.suffix=='.json' else '.json').is_file(),'unbound cinematic result')
    if leaf.suffix!='.json':continue
    raw=self._read(leaf,8192);manifest=json.loads(raw);validate_cinematic_manifest(manifest)
    h=manifest['sourceSha256'];oid=leaf.stem
    require(h in sources and (scene is None or h==scene) and manifest['officialRequestId']==oid
            and wire(manifest)==raw and oid not in catalog['resultLocations'],'cinematic result migration binding')
    validate_cinematic_mp4(self._read(leaf.with_suffix('.mp4'),CINEMATIC_MAX),manifest)
    catalog['resultLocations'][oid]=h;out['results']+=1
    if scene is None:
     base=self._scene_dir(h)/'results'
     move(leaf,base/leaf.name);move(leaf.with_suffix('.mp4'),base/(oid+'.mp4'))
  for h in sorted(sources):result_pair(self._scene_dir(h)/'results',h)
  result_pair(self.layout_path('results'))
  old='.layout-before-cinematic-v1/'
  for name in ('sources','sequences','results','scene-index','sequence-archive.json'):
   obj=self.layout_path(name)
   if obj.exists():move(obj,old+name)
  return validate_folder_catalog(catalog),moves,records,out
 def migrate_layout(self,*,dry_run=False):
  """Operator-only and recoverable across process loss; not an RPC."""
  with self.lock():
   active=self.folder_catalog()
   if active is not None:return {'alreadyActive':True,'activeSequences':len(active['sequenceLocations'])}
   catalog,moves,records,summary=self.plan_folder_migration()
   if not dry_run:self.commit_scene_transaction(catalog,moves,records)
   return summary
 def migrate_background_layout(self,*,dry_run=False):
  """Operator-only normalization of complete image/metadata pairs."""
  with self.lock():
   if existing:=self.background_catalog():
    return {'alreadyActive':True,'backgrounds':len(existing['itemIds'])}
   root=self.layout_path('backgrounds')
   markers={'sequences'}
   entries={};moves=[]
   for leaf in sorted(root.iterdir()):
    if leaf.name.startswith('.') or leaf.name in markers:continue
    require(leaf.suffix in ('.json','.png') and cinematic_match(leaf.stem,CINEMATIC_DIGEST)
            and leaf.with_suffix('.png' if leaf.suffix=='.json' else '.json').is_file(),
            'unbound background source')
    if leaf.suffix!='.json':continue
    h=leaf.stem;raw=self._read(leaf,8192);m=source_entry(json.loads(raw),True)
    require(raw==wire(m) and m['sha256']==h and not self.layout_path('backgrounds/'+h).exists(),'background migration binding')
    source_image(self._read(leaf.with_suffix('.png'),BACKGROUND_MAX),m)
    entries[h]={'sha256':sha(raw)}
    moves.extend([('backgrounds/'+h+'.png','backgrounds/'+h+'/source.png'),
                  ('backgrounds/'+h+'.json','backgrounds/'+h+'/source.json')])
   catalog={'schemaVersion':'ngs.background-folder-catalog.v1','itemIds':sorted(entries),'entries':entries}
   if not dry_run:self.background_transaction(catalog,moves)
   return {'backgrounds':len(entries)}
 def _verify_background_variant_source(self,m):
  if m['schemaVersion']!=BACKGROUND_VARIANT_SCHEMA or m['sourceSha256'] is None:return
  raw=self._read(self._path('backgrounds',m['sourceSha256']+'.json'),8192)
  parent=source_entry(json.loads(raw),True)
  require(wire(parent)==raw and parent['sha256']==m['sourceSha256'],'background parent pin')
  if m['variant']=='original':
   if parent['schemaVersion']==BACKGROUND_VARIANT_SCHEMA and parent['variant']=='original':
    # A hidden unedited original is a valid scene reference only after the
    # complete source family exists. It is still not an animation input.
    pid=parent['parentRequestId']
    if parent['title'].endswith(' · 비영안'):
     spirit=self._result_source('request.official.'+sha(wire([pid,'background_spiritual'])),True)
     require(spirit.get('variant')=='spiritual' and spirit.get('parentRequestId')==pid and
      spirit['sourceSha256']==parent['sha256'],'background vision pair incomplete')
     return
    roles={'original':'background_original','spiritual':'background_spiritual','pixel-draft':'background_pixel_generate'}
    family={v:self._result_source('request.official.'+sha(wire([pid,k])),True) for v,k in roles.items()}
    family['pixel']=self._result_source(pid,True)
    require(all(x.get('variant')==v and x.get('parentRequestId')==pid for v,x in family.items())
         and family['original']==parent and family['spiritual']['sourceSha256']==parent['sha256']
         and family['pixel-draft']['sourceSha256']==parent['sha256']
         and family['pixel']['sourceSha256']==family['pixel-draft']['sha256'],'background original reference family incomplete')
   else:
    require((parent.get('variant') in ('spiritual','pixel') if parent['schemaVersion']==BACKGROUND_VARIANT_SCHEMA
             else not parent['title'].endswith(' · 픽셀 생성본')),'background scene reference not visible')
  else:
   require(parent.get('variant')==('pixel-draft' if m['variant']=='pixel' else 'original')
      and parent.get('parentRequestId')==m['parentRequestId'],'background variant parent mismatch')
 def _publish_background_item(self,m,raw,stamp):
  h=m['sha256'];oid=m['officialRequestId'];encoded=wire(m)
  stage='backgrounds/.locks/stage.'+sha(wire([oid,h]))
  target='backgrounds/'+h
  with self.background_item_lock(h):
   with self.lock():
    if self._background_delete_marker(h).exists():raise Conflict('background source retired')
    _,fence=self._source_fence(oid,True)
    if stamp<=fence:raise Conflict('source claim fenced')
    receipt=self._private_result('.background-receipts',oid)
    if receipt.exists():
     if self._read(receipt,8192)!=encoded:raise Conflict('source image request reused')
     return self._result_source(oid,True)
    catalog=self.background_catalog()
    if h in catalog['entries']:
     canonical=source_entry(json.loads(self._read(self._path('backgrounds',h+'.json'),8192)),True)
     require(all(canonical[k]==m[k] for k in ('sha256','bytes','width','height'))
             and self._read(self._path('backgrounds',h+'.png'),BACKGROUND_MAX)==raw,'background source collision')
     require(canonical==m or BACKGROUND_VARIANT_SCHEMA not in (canonical['schemaVersion'],m['schemaVersion']),'background variant collision')
     self.write(receipt,encoded)
     return self._result_source(oid,True)
   staged=self.layout_path(stage)
   if staged.exists():shutil.rmtree(staged)
   self.write(staged/'source.png',raw);self.write(staged/'source.json',encoded)
   with self.lock():
    if self._background_delete_marker(h).exists():raise Conflict('background source retired')
    _,fence=self._source_fence(oid,True)
    if stamp<=fence:raise Conflict('source claim fenced')
    catalog=self.background_catalog()
    if h in catalog['entries'] or self.layout_path(target).exists():raise Conflict('background owner changed')
    self._verify_background_variant_source(m)
    catalog['entries'][h]={'sha256':sha(encoded)};catalog['itemIds']=sorted(catalog['entries'])
    self.background_transaction(catalog,[(stage,target)],[(receipt.relative_to(self.root).as_posix(),m)])
    return self._result_source(oid,True)
 def _background_delete_marker(self,digest):
  require(cinematic_match(digest,CINEMATIC_DIGEST),'background removal digest')
  folder=self.root/'.background-deleted'
  require(not folder.is_symlink(),'background removal marker folder')
  return folder/(digest+'.json')
 def remove_background_file(self,command):
  from types import SimpleNamespace
  from single_target_delete import PinnedDeleteRejected,SingleTargetDelete,validate_target
  try:
   require(type(command)is dict and set(command)=={'operationId','target','expected'},'background deletion envelope')
   target=validate_target(command['target']); expected=command['expected']; operation=command['operationId']
   require(target['root']==BACKGROUND_DELETE_ROOT and
           (target['kind']=='directory' and cinematic_match(target['path'],CINEMATIC_DIGEST) or
            target['kind']=='file' and cinematic_match(target['path'],r'[a-f0-9]{64}\.(?:png|json)')) and
           type(expected)is dict and set(expected)=={'sourceRequestId'} and
           cinematic_match(expected['sourceRequestId'],CINEMATIC_ID) and
           cinematic_match(operation,r'workflow\.task\.[a-f0-9]{64}'),'background deletion binding')
  except (ValueError,KeyError) as exc:raise PinnedDeleteRejected('background deletion rejected before moving') from exc
  if (self.root/'background-archive').exists():raise PinnedDeleteRejected('standalone background archive is read-only')
  digest=target['path'].split('.')[0];oid=expected['sourceRequestId']
  if target['kind']=='directory':return self.remove_background_folder(command,digest,oid)
  if self.background_catalog() is not None:
   with self.background_item_lock(digest),self.lock():
    return self._remove_background_item(command,digest,oid)
  with self.lock():
   if self.background_catalog() is not None:raise PinnedDeleteRejected('background layout changed; retry')
   try:
    marker=self._background_delete_marker(digest)
    try: frozen=self._read(marker,8192)
    except FileNotFoundError: frozen=None
    if frozen is None:
     current=self._result_source(oid,background=True)
     require(current['sha256']==digest,'background digest pin')
     frozen=wire(current)
     require(self._read(self._path('backgrounds',digest+'.json'),8192)==frozen,'background generation pin')
    else:
     current=source_entry(json.loads(frozen),True)
     require(wire(current)==frozen and current['sha256']==digest and current['officialRequestId']==oid,
             'background removal pin')
    leaf=self._path('backgrounds',target['path'])
    try: raw=self._read(leaf,BACKGROUND_MAX if target['path'].endswith('.png') else 8192)
    except FileNotFoundError:
     if not marker.exists():raise
    else:
     if target['path'].endswith('.png'):source_image(raw,current)
     else:require(raw==frozen,'background metadata pin')
   except (Conflict,ValueError,FileNotFoundError) as exc:
    raise PinnedDeleteRejected('background file changed before moving') from exc
   # The marker authorizes only the published pair, and prevents a delayed worker
   # from recreating either leaf between deletes or after the pair has been retired.
   if not marker.exists():self.write(marker,frozen)
   root=self._path('backgrounds',target['path']).parent
   return SingleTargetDelete(SimpleNamespace(root=root),BACKGROUND_DELETE_ROOT).remove_locked(
    {'operationId':operation,'target':target})

 def remove_background_folder(self,command,digest,oid):
  from single_target_delete import PinnedDeleteRejected
  operation=command['operationId']
  proof=sha(wire([BACKGROUND_DELETE_ROOT,operation]))
  result={'ok':True,'operationId':operation,'targetAbsent':True,'recoveryId':proof}
  receipt='.background-folder-operations/'+proof+'.json'
  try:
   with self.lock():
    catalog=self.background_catalog()
    require(catalog is not None,'background folder migration required')
    if self.layout_path(receipt).is_file():
     record=json.loads(self._read(self.layout_path(receipt),8192))
     require(record['command']==command and record['members'],'background folder command changed')
     epoch=record['version']
     require(re.fullmatch(r'\d{8}T\d{6}\.\d{3}Z',epoch),'background archive binding')
     for h,manifest_hash in record['members'].items():
      require(cinematic_match(h,CINEMATIC_DIGEST) and not self.layout_path('backgrounds/'+h).exists(),
              'background item reappeared')
      archived=self.layout_path('backgrounds/.versions/'+epoch+'/target/'+h)
      raw=self._read(archived/'source.json',8192)
      m=source_entry(json.loads(raw),True)
      require(sha(raw)==manifest_hash and m['sha256']==h,'background archive metadata changed')
      source_image(self._read(archived/'source.png',BACKGROUND_MAX),m)
     return result

    owner=self._result_source(oid,True)
    require(owner['sha256']==digest,'background folder ownership changed')
    members=[owner]
    if owner['schemaVersion']==BACKGROUND_VARIANT_SCHEMA and owner['variant']=='original' and owner['title'].endswith(' · 비영안'):
     parent=owner['parentRequestId']
     spirit=self._result_source('request.official.'+sha(wire([parent,'background_spiritual'])),True)
     require(spirit.get('variant')=='spiritual' and spirit.get('parentRequestId')==parent and
      spirit['sourceSha256']==owner['sha256'],'background vision pair binding changed')
     members.append(spirit)
    elif owner['schemaVersion']==BACKGROUND_VARIANT_SCHEMA:
     require(owner['variant']=='pixel' and owner['parentRequestId']==oid,'background folder target not canonical')
     peers={}
     for variant,key in {'original':'background_original','spiritual':'background_spiritual',
                         'pixel-draft':'background_pixel_generate'}.items():
      item=self._result_source('request.official.'+sha(wire([oid,key])),True)
      require(item.get('parentRequestId')==oid and item.get('variant')==variant,'background family binding changed')
      peers[variant]=item
     require(owner['sourceSha256']==peers['pixel-draft']['sha256'] and
             peers['pixel-draft']['sourceSha256']==peers['original']['sha256'] and
             peers['spiritual']['sourceSha256']==peers['original']['sha256'],'background family references changed')
     members.extend(peers.values())
    elif owner['title'].endswith(' · 픽셀 보정'):
     title=owner['title'].removesuffix(' · 픽셀 보정')
     for key,suffix in (('background_cinematic_source',' · 시네마틱 원본'),
                        ('background_pixel_generate',' · 픽셀 생성본')):
      derived_oid='request.official.'+sha(wire([oid,key]))
      if not self._private_result('.background-receipts',derived_oid).exists():continue
      publication=source_entry(json.loads(self._read(self._private_result('.background-receipts',derived_oid),8192)),True)
      if publication['sha256'] not in catalog['entries'] and self._background_delete_marker(publication['sha256']).exists():
       continue # A leaf from the previous contract already retired this member.
      item=self._result_source(derived_oid,True)
      require(item['schemaVersion']==BACKGROUND_SCHEMA and item['title']==title+suffix,'legacy background family binding changed')
      members.append(item)

    version=self.archive_slot()
    used=set()
    while self.layout_path('backgrounds/.versions/'+version).exists():
     used.add(version)
     version=self.archive_slot(used)
    backup='backgrounds/.versions/'+version
    moves=[];records=[];manifest_hashes={}
    for m in members:
     h=m['sha256'];folder='backgrounds/'+h
     raw=self._read(self.layout_path(folder+'/source.json'),8192)
     require(wire(m)==raw and h not in manifest_hashes and
             catalog['entries'].get(h)=={'sha256':sha(raw)} and
             {path.name for path in self.layout_path(folder).iterdir()}=={'source.json','source.png'},
             'background folder ownership or contents changed')
     manifest_hashes[h]=sha(raw)
     target=backup+'/target/'+h
     moves.append((folder,target))
     records.extend(((self._background_delete_marker(h).relative_to(self.root).as_posix(),m),
         ('.background-folder-removals/'+h+'.json',{'sourceRequestId':m['officialRequestId'],'sourceSha256':h,
          'manifestSha256':sha(raw),'version':version,'grouped':True})))
     catalog['entries'].pop(h)
    catalog['itemIds']=sorted(catalog['entries'])
    archive={'command':command,'version':version,'members':manifest_hashes}
    self.background_transaction(catalog,moves,[*records,(receipt,archive),(backup+'/archive.json',archive)])
    return result
  except (Conflict,FileNotFoundError,KeyError,ValueError) as exc:
   raise PinnedDeleteRejected('background folder changed before moving') from exc

 def _remove_background_item(self,command,h,oid):
  # The existing official workflow sends the two pinned file requests.
  # The first archives the complete owner; the second verifies the same
  # immutable archive, rather than leaving a half-visible background.
  target=command['target'];rid=command['operationId']
  canonical='backgrounds/'+h
  receipt='.background-folder-removals/'+h+'.json'
  catalog=self.background_catalog()
  current=catalog['entries'].get(h)
  if current is None:
   try:raw=self._read(self.layout_path(receipt),8192)
   except FileNotFoundError:raise PinnedDeleteRejected('background item missing') from None
   prior=json.loads(raw)
   if (prior.get('sourceRequestId')!=oid or self.layout_path(canonical).exists() or
       not isinstance(prior.get('version'),str) or not re.fullmatch(r'\d{8}T\d{6}\.\d{3}Z',prior['version'])):
    raise PinnedDeleteRejected('background deleted item changed')
   backup='backgrounds/.versions/'+prior['version']+'/target'+('/'+h if prior.get('grouped') is True else '')
   manifest=self._read(self.layout_path(backup+'/source.json'),8192)
   m=source_entry(json.loads(manifest),True)
   require(sha(manifest)==prior['manifestSha256'] and m['sha256']==h,'background archive binding')
   source_image(self._read(self.layout_path(backup+'/source.png'),BACKGROUND_MAX),m)
  else:
   m=self._result_source(oid,True)
   raw=self._read(self.layout_path(canonical+'/source.json'),8192)
   if m['sha256']!=h or sha(raw)!=current['sha256']:
    raise PinnedDeleteRejected('background item pin changed')
   folder=self.layout_path(canonical)
   if {child.name for child in folder.iterdir()}!={'source.json','source.png'}:
    raise PinnedDeleteRejected('background folder has unexpected data')
   version=self.archive_slot();used=set()
   while self.layout_path('backgrounds/.versions/'+version).exists():
    used.add(version)
    version=self.archive_slot(used)
   backup='backgrounds/.versions/'+version
   record={'sourceRequestId':oid,'sourceSha256':h,'manifestSha256':sha(raw),'version':version}
   catalog['entries'].pop(h);catalog['itemIds']=sorted(catalog['entries'])
   marker=self._background_delete_marker(h).relative_to(self.root).as_posix()
   self.background_transaction(catalog,[(canonical,backup+'/target')],
        [(marker,m),(receipt,record),(backup+'/archive.json',record)])
  proof=sha(json.dumps([target['root'],rid],separators=(',',':')).encode())
  return {'ok':True,'operationId':rid,'targetAbsent':True,'recoveryId':proof}
 def _private_result(self,folder,oid):
  require(cinematic_match(oid,CINEMATIC_ID) and folder in ('.source-receipts','.source-abandoned','.archive-receipts','.background-receipts','.background-abandoned'),'cinematic receipt')
  directory=self.layout_path(folder);require(not directory.is_symlink(),'cinematic receipt folder')
  return directory/(oid+'.json')
 def _direction_path(self,m,leaf,*,historical=False):
  from story_store import story_path
  path=story_path(self,m['storyOwnerId'],'directions',m['officialRequestId'],leaf)
  return story_path(self,'directions',m['officialRequestId'],leaf) if historical and not path.exists() else path
 def _source_receipt(self,oid,background=False,*,direction=False):
  old=self._private_result('.background-receipts' if background else '.source-receipts',oid)
  if background:return old
  from story_store import story_path
  new=story_path(self,'.direction-receipts',oid+'.json')
  if old.exists() and (new.exists() or direction):raise Conflict('source request already published outside Story')
  return new if direction or new.exists() else old
 def _result_source(self,oid,background=False):
  receipt=self._source_receipt(oid,background)
  raw=self._read(receipt,8192);m=source_entry(json.loads(raw),background)
  require(wire(m)==raw and m['officialRequestId']==oid,'source receipt integrity')
  direction='storyDirection' in m
  p=self._direction_path(m,'source.png',historical=True) if direction else self._path('backgrounds',m['sha256']+'.png') if background else self._source_path(m['sha256'],'png')
  source_image(self._read(p,BACKGROUND_MAX if background else CINEMATIC_MAX),m)
  public=self._read(self._direction_path(m,'metadata.json',historical=True) if direction else self._path('backgrounds',m['sha256']+'.json') if background else self._source_path(m['sha256'],'json'),8192)
  alias=source_entry(json.loads(public),background)
  require(wire(alias)==public and all(alias[k]==m[k] for k in ('sha256','bytes','width','height')) and
          (alias==m or not direction and BACKGROUND_VARIANT_SCHEMA not in (alias['schemaVersion'],m['schemaVersion'])),'source alias integrity')
  return m
 def _source_fence(self,oid,background=False):
  path=self._private_result('.background-abandoned' if background else '.source-abandoned',oid)
  try:raw=self._read(path,256)
  except FileNotFoundError:return path,0
  record=json.loads(raw)
  require(type(record)is dict and set(record)=={'claimStamp'} and wire(record)==raw and
          self._source_stamp(record['claimStamp']),'source fence integrity')
  return path,record['claimStamp']
 @staticmethod
 def _source_stamp(stamp):
  return type(stamp)is int and 0<stamp<=2**53-1
 def cinematic_source_reconcile(self,p,*,background=False):
  require(type(p)is dict and set(p)=={'officialRequestId','claimStamp'} and
          self._source_stamp(p['claimStamp']),'source reconcile packet')
  oid=p['officialRequestId'];stamp=p['claimStamp']
  with self.lock():
   receipt=self._source_receipt(oid,background)
   # Receipt is written before media. A partial publish is not an absent publish.
   try:self._read(receipt,8192)
   except FileNotFoundError:pass
   else:return {'state':'published','manifest':self._result_source(oid,background)}
   path,fence=self._source_fence(oid,background)
   # Under the writer lock, fence all delayed sends for this exact or older claim.
   if stamp>fence:self.write(path,wire({'claimStamp':stamp}))
   return {'state':'absent_fenced'}
 def cinematic_source_generate(self,p,*,background=False):
  edit=type(p)is dict and 'directionBasis' in p
  require(type(p)is dict and set(p)==({'manifest','base64','claimStamp','directionBasis'} if edit else {'manifest','base64','claimStamp'}) and
   (not edit or not background) and self._source_stamp(p['claimStamp']) and type(p['base64'])is str and
   len(p['base64'])<=4*(((BACKGROUND_MAX if background else CINEMATIC_MAX)+2)//3),'source generation packet')
  m=source_entry(p['manifest'],background); raw=base64.b64decode(p['base64'],validate=True);source_image(raw,m)
  oid=m['officialRequestId'];s=m['sha256'];frozen=wire(m)
  if edit:
   basis=p['directionBasis']
   require('storyDirection' in m and type(basis)is dict and set(basis)=={'kind','storyOwnerId','officialRequestId','sha256'} and
           basis['kind']=='story-direction' and basis['storyOwnerId']==m['storyOwnerId'] and
           cinematic_match(basis['officialRequestId'],CINEMATIC_ID) and basis['officialRequestId']!=oid and
           cinematic_match(basis['sha256'],r'[a-f0-9]{64}') and basis['sha256']!=s,'story direction edit binding')
  if background and self.background_catalog() is not None:
   return self._publish_background_item(m,raw,p['claimStamp'])
  with self.lock():
   if background:
    if self.background_catalog() is not None:raise Conflict('background layout changed; retry')
    try:self._read(self._background_delete_marker(s),8192)
    except FileNotFoundError:pass
    else:raise Conflict('background source retired')
   direction='storyDirection' in m
   if not background and not direction:self._ensure_unretired_source(s)
   if direction:
    from story_store import read_story,direction_retirement
    if direction_retirement(self,oid).exists():raise Conflict('story direction retired')
    pin=m['storyDirection']
    if edit:
     source_id=basis['officialRequestId']
     if direction_retirement(self,source_id).exists():raise Conflict('story direction edit source retired')
     source=self._result_source(source_id)
     require(source.get('storyDirection')==pin and source.get('storyOwnerId')==m['storyOwnerId'] and
             source['sha256']==basis['sha256'],'story direction edit source changed')
    else:
     chapter=read_story(self,pin['storyId'])
     require(chapter is not None and chapter['revision']==pin['revision'] and chapter.get('design',{}).get('kind')=='chapter' and
             chapter['design']['story']['id']==m['storyOwnerId'] and
             pin['beatIds'][0] in ({'chapter-source'} if 'markdown' in chapter else {b['id'] for b in chapter['script']['beats']}),'story direction chapter changed')
    owner=read_story(self,m['storyOwnerId'])
    require(owner is not None and 'design' not in owner,'story direction owner missing')
   _,fence=self._source_fence(oid,background)
   if p['claimStamp']<=fence:raise Conflict('source claim fenced')
   receipt=self._source_receipt(oid,background,direction=direction)
   if receipt.exists() or receipt.is_symlink():
    if self._read(receipt,8192)!=frozen:raise Conflict('source image request reused')
   image=self._direction_path(m,'source.png') if direction else self._path('backgrounds',s+'.png') if background else self._source_path(s,'png',write=True)
   meta=self._direction_path(m,'metadata.json') if direction else self._path('backgrounds',s+'.json') if background else self._source_path(s,'json',write=True)
   if direction and meta.exists():
    require(source_entry(json.loads(self._read(meta,8192)))==m,'story direction image already assigned')
   if background and meta.exists():
    alias=source_entry(json.loads(self._read(meta,8192)),True)
    require(alias==m or BACKGROUND_VARIANT_SCHEMA not in (alias['schemaVersion'],m['schemaVersion']),'background variant collision')
   if not receipt.exists():
    if background:self._verify_background_variant_source(m)
    self.write(receipt,frozen)
   if image.exists():
    require(self._read(image,BACKGROUND_MAX if background else CINEMATIC_MAX)==raw,'source bytes collision')
   else:self.write(image,raw)
   require(self._read(image,BACKGROUND_MAX if background else CINEMATIC_MAX)==raw,'source bytes readback')
   if not meta.exists():self.write(meta,frozen)
   return self._result_source(oid,background)
 def background_pixel_source(self,p,*,status=False,identity=False):
  require(type(p)is dict and set(p)=={'sourceSha256'} and cinematic_match(p['sourceSha256'],r'[a-f0-9]{64}'),'background pixel source')
  sha=p['sourceSha256']
  with self.lock():
   raw=self._read(self._path('backgrounds',sha+'.json'),8192)
   m=source_entry(json.loads(raw),True)
   require(wire(m)==raw and m['sha256']==sha,'background pixel source proof')
   result={'sourceSha256':sha,'title':m['title']}
   if identity:
    image=self._read(self._path('backgrounds',sha+'.png'),BACKGROUND_MAX)
    source_image(image,m)
    return m
   if not status:
    image=self._read(self._path('backgrounds',sha+'.png'),BACKGROUND_MAX)
    source_image(image,m)
    result['base64']=base64.b64encode(image).decode('ascii')
   return result
 def cinematic_source_result(self,p,*,background=False):
  require(type(p)is dict and set(p)=={'officialRequestId'},'source result packet')
  with self.lock():return self._result_source(p['officialRequestId'],background)
 def _archived(self):
  catalog=self.folder_catalog()
  if catalog is not None:return set(catalog['archiveSequenceIds'])
  path=self.root/'sequence-archive.json'
  try:raw=self._read(path,ARCHIVE_LIMIT)
  except FileNotFoundError:return set()
  m=json.loads(raw)
  require(type(m)is dict and set(m)=={'schemaVersion','projectId','sequenceIds'} and m['schemaVersion']==ARCHIVE_SCHEMA and
   m['projectId']=='binari' and wire(m)==raw and m['sequenceIds']==sorted(archive_ids(m['sequenceIds'],MAX_ARCHIVED)),'archive state')
  return set(m['sequenceIds'])
 def _archive_packet(self,p):
  require(type(p)is dict and set(p)=={'officialRequestId','sequenceIds'} and cinematic_match(p['officialRequestId'],CINEMATIC_ID),'archive packet')
  archive_ids(p['sequenceIds'])
  return self._private_result('.archive-receipts',p['officialRequestId'])
 def _archive_result(self,p):
  receipt=self._archive_packet(p)
  require(self._read(receipt,8192)==wire(p) and set(p['sequenceIds'])<=self._archived(),'archive not committed')
  return p
 def cinematic_sequences_archive_result(self,p):
  with self.lock():return self._archive_result(p)
 def cinematic_sequences_archive(self,p):
  receipt=self._archive_packet(p)
  with self.lock():
   existing=self._archived();selection=set(p['sequenceIds']);new=existing|selection
   require(len(new)<=MAX_ARCHIVED,'archive bound')
   for oid in selection-existing:self._playback_base(oid)
   if self.folder_catalog() is not None:self.ensure_no_live_title_pins(selection-existing)
   if receipt.exists() or receipt.is_symlink():
    if self._read(receipt,8192)!=wire(p):raise Conflict('archive request reused')
   else:self.write(receipt,wire(p))
   if existing!=new:
    catalog=self.folder_catalog()
    if catalog is None:
     self.write(self.root/'sequence-archive.json',wire({'schemaVersion':ARCHIVE_SCHEMA,'projectId':'binari','sequenceIds':sorted(new)}))
    else:
     moves=[];records={};used=[]
     for oid in sorted(selection-existing):
      entry=catalog['sequenceLocations'].pop(oid,None)
      require(entry is not None and entry['kind']=='scene','cinematic archive scene only')
      source=self.layout_relative(self.located_sequence(oid,entry))
      stamp=self.archive_slot(used);used.append(stamp)
      archive=self.archive_relative(stamp)
      moves.append((source,archive+'/target'))
      records[archive+'/archive.json']={'sequenceId':oid,'sourceSha256':entry['sourceSha256'],'officialRequestId':p['officialRequestId']}
     catalog['archiveSequenceIds']=sorted(new)
     self.commit_scene_transaction(catalog,moves,records)
   return self._archive_result(p)


# Cinematic inventory and pinned deletion adapter for the existing writer.
from single_target_delete import PinnedDeleteRejected, SingleTargetDelete, validate_target

ROOT='canonical-files/binari/cinematics'
DIGEST=r'[a-f0-9]{64}'
OID=r'request\.official\.'+DIGEST
SOURCE=re.compile(r'sources/('+DIGEST+r')\.(json|png)')
SEQUENCE=re.compile(r'sequences/('+OID+r')')
RESULT=re.compile(r'results/('+OID+r')\.(json|mp4)')


class CinematicTargetDelete:
    def __init__(self,store):
        self.store=store

    def _marker(self,source):
        if self.store.folder_catalog() is not None:
            return self.store.layout_path('.retired-sources/'+source+'.json')
        return self.store._path('sources', '.removed-'+source+'.json')

    def ensure_source_active(self,source):
        # Invoked while the existing cinematic writer lock is held.
        marker=self._marker(source)
        if marker.exists():raise Conflict('cinematic source retired')

    def _legacy(self,oid):
        raw=self.store._read(self.store._path('results',oid+'.json'),8192)
        manifest=json.loads(raw)
        validate_cinematic_manifest(manifest)
        if manifest['officialRequestId']!=oid or wire(manifest)!=raw:
            raise ValueError('cinematic result ownership')
        return manifest

    def _uncorrelated_sources(self,source,owner):
        from media_store import source_entry,wire
        receipts=self.store.root/'.source-receipts'
        if receipts.is_symlink():raise ValueError('source receipt scope')
        if not receipts.exists():return
        for entry in receipts.iterdir():
            if not re.fullmatch(OID+r'\.json',entry.name):continue
            raw=self.store._read(entry,8192)
            m=source_entry(json.loads(raw))
            if wire(m)!=raw or entry.name!=m['officialRequestId']+'.json':
                raise ValueError('source receipt integrity')
            if m['sha256']==source and m['officialRequestId']!=owner:
                raise PinnedDeleteRejected('shared cinematic source; cannot delete scene')

    def _remaining_children(self,source):
        found=[]
        for folder in ('sequences','results'):
            path=self.store.root/folder
            if path.is_symlink():raise ValueError('cinematic child scope')
            if not path.exists():continue
            for entry in path.iterdir():
                if folder=='sequences' and re.fullmatch(OID,entry.name):
                    _,manifest=self.store._playback_base(entry.name)
                    if manifest.get('group'):continue
                elif folder=='results' and re.fullmatch(OID+r'\.json',entry.name):
                    manifest=self._legacy(entry.stem)
                elif folder=='results' and re.fullmatch(OID+r'\.mp4',entry.name):
                    # An interrupted/legacy write with no sidecar cannot be
                    # safely assigned to a scene. Do not guess from filenames.
                    if not entry.with_suffix('.json').is_file():
                        raise PinnedDeleteRejected('unbound cinematic result file')
                    continue
                else:continue
                if manifest['sourceSha256']==source:
                    if folder=='sequences':
                        found.append({'root':ROOT,'path':'sequences/'+entry.name,'kind':'directory'})
                    else:
                        video=self.store._path('results',entry.stem+'.mp4')
                        if video.exists():
                            found.append({'root':ROOT,'path':'results/'+video.name,'kind':'file'})
                        found.append({'root':ROOT,'path':'results/'+entry.name,'kind':'file'})
        return sorted(found,key=lambda t:(t['path'].split('/')[0]!='sequences',t['path'].rsplit('.',1)[0],not t['path'].endswith('.mp4')))

    def inventory(self,source):
        from media_store import CINEMATIC_MAX,source_entry,source_image,wire
        if type(source)is not str or not re.fullmatch(DIGEST,source):raise ValueError('cinematic delete source')
        with self.store.lock():
            marker=self._marker(source)
            scene=self.store._scene_dir(source)
            if scene.exists():
                self._validate_scene(scene,source)
                return {'sourceSha256':source,'targets':[{'root':ROOT,'path':'scenes/'+source,'kind':'directory'}]}
            metadata=self.store._path('sources',source+'.json')
            image=self.store._path('sources',source+'.png')
            raw=self.store._read(metadata if metadata.exists() else marker,8192)
            m=source_entry(json.loads(raw))
            if wire(m)!=raw or m['sha256']!=source:raise PinnedDeleteRejected('cinematic source alias changed')
            source_image(self.store._read(image,CINEMATIC_MAX),m)
            self._uncorrelated_sources(source,m['officialRequestId'])
            targets=self._remaining_children(source)
            if metadata.exists():targets.append({'root':ROOT,'path':'sources/'+metadata.name,'kind':'file'})
            targets.append({'root':ROOT,'path':'sources/'+image.name,'kind':'file'})
            return {'sourceSha256':source,'targets':targets}

    def _validate_scene(self,scene,source):
        raw=self.store._read(scene/'source.json',8192)
        m=source_entry(json.loads(raw))
        if wire(m)!=raw or m['sha256']!=source:raise PinnedDeleteRejected('cinematic scene source changed')
        source_image(self.store._read(scene/'source.png',CINEMATIC_MAX),m)
        self._uncorrelated_sources(source,m['officialRequestId'])
        if any(self.store._path('sources',source+'.'+ext).exists() for ext in ('png','json')) or self._remaining_children(source):
            raise PinnedDeleteRejected('cinematic scene migration incomplete')
        return raw

    def _catalogue_delete(self,command,source,oid=None):
        target=command['target'];rid=command['operationId'];path=target['path']
        require(cinematic_match(rid,r'workflow\.task\.[a-f0-9]{64}'),'cinematic delete operation')
        store=self.store
        receipt_key=sha(json.dumps([target['root'],rid],separators=(',',':')).encode())
        receipt_rel='.scene-delete-receipts/'+receipt_key+'.json'
        result={'ok':True,'operationId':rid,'targetAbsent':True,'recoveryId':receipt_key}
        p=store.layout_path(receipt_rel)
        folder=store.layout_path(path)
        if p.exists():
            saved=json.loads(store._read(p,8192))
            if saved.get('command')!=command or folder.exists():
                raise PinnedDeleteRejected('cinematic delete receipt superseded')
            backup=store.layout_path(store.archive_relative(saved['version'])+'/target')
            leaf=backup/('manifest.json' if oid is not None else 'source.json')
            if sha(store._read(leaf,65536))!=saved['pinnedSha256']:
                raise Conflict('cinematic delete archive changed')
            return result
        if not folder.exists():
            # Historical operations may still have their original quarantine receipts.
            return SingleTargetDelete(store,ROOT).remove_locked({'operationId':rid,'target':target})
        catalog=store.folder_catalog();records={}
        if oid is not None:
            entry=catalog['sequenceLocations'].get(oid)
            if entry!={'kind':'scene','sourceSha256':source} or path!='scenes/'+source+'/sequences/'+oid:
                raise PinnedDeleteRejected('cinematic sequence location changed')
            raw=store._read(folder/'manifest.json',65536)
            row=seq_manifest(json.loads(raw))
            if row['officialRequestId']!=oid or row['sourceSha256']!=source or row.get('group') or wire(row)!=raw:
                raise PinnedDeleteRejected('cinematic sequence identity changed')
            store._seq_verify_frames(folder,row)
            catalog['sequenceLocations'].pop(oid)
            archive={oid}
        else:
            raw=self._validate_scene(folder,source)
            marker=self._marker(source)
            if marker.exists() and store._read(marker,8192)!=raw:
                raise PinnedDeleteRejected('cinematic retirement marker changed')
            records[marker.relative_to(store.root).as_posix()]=json.loads(raw)
            archive={r for r,v in catalog['sequenceLocations'].items() if v=={'kind':'scene','sourceSha256':source}}
            for seq in archive:catalog['sequenceLocations'].pop(seq)
            catalog['resultLocations']={r:h for r,h in catalog['resultLocations'].items() if h!=source}
        store.ensure_no_live_title_pins(archive)
        catalog['archiveSequenceIds']=sorted(set(catalog['archiveSequenceIds'])|archive)
        slot=store.archive_slot()
        records[receipt_rel]={'command':command,'version':slot,'pinnedSha256':sha(raw)}
        archive_root=store.archive_relative(slot)
        records[archive_root+'/archive.json']={'sourceSha256':source,'sequenceId':oid,'operationId':rid,'target':target}
        store.commit_scene_transaction(catalog,[(path,archive_root+'/target')],records)
        return result

    def _remove_sequence(self,command,target,source,oid):
        if (type(oid)is not str or not re.fullmatch(OID,oid) or target['kind']!='directory' or
                target['path'] not in ('sequences/'+oid,'scenes/'+source+'/sequences/'+oid)):
            raise ValueError('cinematic sequence delete pin')
        mover=SingleTargetDelete(self.store,ROOT)
        move={'operationId':command['operationId'],'target':target}
        with self.store.lock():
            if self.store.folder_catalog() is not None:
                return self._catalogue_delete(command,source,oid)
            resolved=self.store._seq_dir(oid)
            # Never alias a stale flat request to a migrated folder or infer
            # another scene from the same ID. Preserve the location index.
            if resolved!=self.store.root/target['path']:
                raise PinnedDeleteRejected('cinematic sequence location changed')
            try:resolved.lstat()
            except FileNotFoundError:return mover.remove_locked(move)
            _,manifest=self.store._playback_base(oid)
            if manifest['sourceSha256']!=source or manifest.get('group'):
                raise PinnedDeleteRejected('cinematic sequence source changed')
            return mover.remove_locked(move)

    def remove(self,command):
        from media_store import CINEMATIC_MAX,source_entry,source_image,wire
        if type(command)is not dict or set(command)!={'operationId','target','expected'}:raise ValueError('cinematic delete command')
        t=validate_target(command['target']);expected=command['expected']
        if t['root']!=ROOT or type(expected)is not dict or set(expected) not in ({'sourceSha256'},{'sourceSha256','sequenceId'}):
            raise ValueError('cinematic delete pin')
        source=expected['sourceSha256']
        if type(source)is not str or not re.fullmatch(DIGEST,source):raise ValueError('cinematic delete source')
        path=t['path']
        if 'sequenceId' in expected:
            return self._remove_sequence(command, t, source, expected['sequenceId'])
        scene_target=t['kind']=='directory' and path=='scenes/'+source
        alias=SOURCE.fullmatch(path) if t['kind']=='file' else None
        seq=SEQUENCE.fullmatch(path) if t['kind']=='directory' else None
        result=RESULT.fullmatch(path) if t['kind']=='file' else None
        if not (scene_target or alias or seq or result) or alias and alias[1]!=source:raise ValueError('cinematic delete target')
        mover=SingleTargetDelete(self.store,ROOT)
        move={k:command[k] for k in ('operationId','target')}
        with self.store.lock():
            if self.store.folder_catalog() is not None:
                if not scene_target:raise PinnedDeleteRejected('legacy cinematic target is no longer active')
                return self._catalogue_delete(command,source)
            if scene_target:
                scene=self.store._scene_dir(source)
                if not scene.exists():return mover.remove_locked(move)
                raw=self._validate_scene(scene,source)
                marker=self._marker(source)
                if marker.exists() and self.store._read(marker,8192)!=raw:
                    raise PinnedDeleteRejected('cinematic retirement marker changed')
                if not marker.exists():self.store.write(marker,raw)
                return mover.remove_locked(move)
            if seq:
                leaf=self.store._seq_dir(seq[1])
            else:
                folder,name=path.split('/')
                leaf=self.store._path(folder,name)
            # True replay is verified by the common move record; absence alone
            # must never be reported as successfully deleted.
            try:leaf.lstat()
            except FileNotFoundError:return mover.remove_locked(move)
            if seq:
                _,m=self.store._playback_base(seq[1])
                if m['sourceSha256']!=source:raise PinnedDeleteRejected('cinematic sequence source changed')
            elif result:
                m=self._legacy(result[1])
                if m['sourceSha256']!=source:raise PinnedDeleteRejected('cinematic result source changed')
                if result[2]=='mp4':self.store._result(result[1])
                else:
                    video=self.store._path('results',result[1]+'.mp4')
                    if video.exists():raise PinnedDeleteRejected('delete legacy video before its sidecar')
            elif alias[2]=='json':
                raw=self.store._read(leaf,8192)
                m=source_entry(json.loads(raw))
                if wire(m)!=raw or m['sha256']!=source:raise PinnedDeleteRejected('cinematic source alias changed')
                png=self.store._path('sources',source+'.png')
                source_image(self.store._read(png,CINEMATIC_MAX),m)
                self._uncorrelated_sources(source,m['officialRequestId'])
                if self._remaining_children(source):raise PinnedDeleteRejected('scene still has cinematic children')
                marker=self._marker(source)
                if marker.exists():
                    if self.store._read(marker,8192)!=raw:raise PinnedDeleteRejected('cinematic retirement marker changed')
                else:self.store.write(marker,raw)
            else:
                raw=self.store._read(self._marker(source),8192)
                m=source_entry(json.loads(raw))
                if wire(m)!=raw or m['sha256']!=source:raise PinnedDeleteRejected('cinematic retirement marker mismatch')
                if self.store._path('sources',source+'.json').exists():
                    raise PinnedDeleteRejected('delete source sidecar before its image')
                source_image(self.store._read(leaf,CINEMATIC_MAX),m)
                self._uncorrelated_sources(source,m['officialRequestId'])
                if self._remaining_children(source):raise PinnedDeleteRejected('scene still has cinematic children')
            return mover.remove_locked(move)

UI_ROUTE='/v1/workflow/ui/assets'
UI_FIELDS={'schemaVersion','projectId','officialRequestId','kind','title','sha256','bytes','width','height','origin','designSha256'}


class UiAssetStore(MediaStore):
 def internal(self,*parts):
  if parts and parts[0]=='titles' and getattr(self,'titles_root',None) is not None:
   return title_safe(self.titles_root,*parts[1:])
  if parts and parts[0]=='assets' and getattr(self,'assets_root',None) is not None:
   return title_safe(self.assets_root,*parts[1:])
  return super().internal(*parts)

 def _canonical_group_root(self,group):
  self._item_meta(group)
  return 'canonical-files/binari/'+{'assets':'ui-assets','titles':'titles'}[group]

 namespace='canonical-files/binari/ui/'

 CATALOG_SCHEMA='ngs.ui-folder-catalog.v1'
 CATALOG_LIMIT=2*1024*1024
 CATALOG_MAX=4096

 @staticmethod
 def _item_meta(group):
  require(group in ('assets','titles'),'ui catalog group')
  return 'manifest.json' if group=='assets' else 'metadata.json'

 def _group_catalog_path(self,group):
  self._item_meta(group)
  return self.internal(group,'meta','content.json')

 def _group_lock_path(self,group,name):
  self._item_meta(group)
  d=self.internal(group,'.locks')
  d.mkdir(parents=True,exist_ok=True)
  return self.internal(group,'.locks',name)

 def _group_recovery_path(self,group):
  return self.internal(group,'.catalog-txn.json')

 @staticmethod
 def _sync_directories(*paths):
  import os
  for path in dict.fromkeys(paths):
   fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
   try:os.fsync(fd)
   finally:os.close(fd)

 def _catalog_stage(self,group,oid):
  require(cinematic_match(oid,CINEMATIC_ID),'ui catalog item')
  return self.internal(group,'.locks','.stage-'+oid)

 def _catalog_read(self,group):
  raw=CinematicStore._read(self,self._group_catalog_path(group),self.CATALOG_LIMIT)
  m=json.loads(raw);require(type(m)is dict and set(m)=={'schemaVersion','group','itemIds','entries'}
   and m['schemaVersion']==self.CATALOG_SCHEMA and m['group']==group and type(m['itemIds'])is list
   and len(m['itemIds'])<=self.CATALOG_MAX and all(cinematic_match(oid,CINEMATIC_ID) for oid in m['itemIds'])
   and type(m['entries'])is dict and m['itemIds']==sorted(m['entries']) and all(
    type(entry)is dict and set(entry)=={'sha256'} and cinematic_match(entry['sha256'],CINEMATIC_DIGEST)
    for entry in m['entries'].values()) and raw==wire(m),'ui catalog format')
  return m

 def _catalog_write(self,group,entries):
  require(len(entries)<=self.CATALOG_MAX,'ui catalog limit')
  self.write(self._group_catalog_path(group),wire({'schemaVersion':self.CATALOG_SCHEMA,
   'group':group,'itemIds':sorted(entries),'entries':entries}))

 def _metadata_hash(self,group,oid):
  try:return sha(CinematicStore._read(self,self.internal(group,oid,self._item_meta(group)),title_LIMIT))
  except FileNotFoundError:return None

 def folder_delete_ready(self,group):
  try:self._catalog_read(group)
  except (ValueError,TypeError,KeyError,OSError,Conflict):return False
  return True

 def _relationship_lock(self):
  self.internal('.locks').mkdir(mode=0o700,exist_ok=True)
  return self.lock_at(self.internal('.locks','title-ui-pins.lock'))

 def _delete_receipt(self,group,operation):
  return self.internal(group,'.requests',sha(wire(['ui-folder-delete',operation]))+'.json')

 def _deleted_item_marker(self,group,oid):
  return self.internal(group,'.requests','.retired-'+oid+'.json')

 def _archive_version(self,group):
  self.internal(group,'.versions').mkdir(mode=0o700,exist_ok=True)
  now=time.time_ns()//1_000_000
  for ms in range(now,now+1000):
   stamp=datetime.fromtimestamp(ms//1000,timezone.utc).strftime('%Y%m%dT%H%M%S')+f'.{ms%1000:03}Z'
   if not self.internal(group,'.versions',stamp).exists():return stamp
  raise Conflict('ui archive slots exhausted')

 def _archive_item(self,group,oid,before,deletion):
  from single_target_delete import SingleTargetDelete,STAMP,OPERATION
  require(type(deletion)is dict and set(deletion)=={'operationId','archiveVersion'} and
   type(deletion['operationId'])is str and OPERATION.fullmatch(deletion['operationId']) and
   type(deletion['archiveVersion'])is str and STAMP.fullmatch(deletion['archiveVersion']),'ui archive format')
  operation=deletion['operationId'];stamp=deletion['archiveVersion'];root=self._canonical_group_root(group)
  mover=SingleTargetDelete(Store(self.internal(group)),root,archive='.versions',slot=stamp)
  result=mover.remove_locked({'operationId':operation,'target':{'root':root,'kind':'directory','path':oid}})
  saved=self.internal(group,'.versions',stamp,'target',self._item_meta(group))
  require(sha(CinematicStore._read(self,saved,title_LIMIT))==before,'ui archived metadata mismatch')
  record={'id':oid,'sha256':before,**deletion,'result':result}
  self.write(self._deleted_item_marker(group,oid),wire(record))
  self.write(self._delete_receipt(group,operation),wire(record))
  return result

 def _assert_asset_unused(self,oid):
  from single_target_delete import PinnedDeleteRejected
  with self.lock_at(self._group_lock_path('titles','meta.lock')):
   self._catalog_recover('titles')
   title_ids=self._catalog_read('titles')['itemIds']
  for ident in title_ids:
   base=title_dir(self,ident)
   head=title_published(self,base)
   def uses(state):
    c=state['content']
    return any(p is not None and p['id']==oid for p in [c['logo'],*(b['asset'] for b in c['buttons'])])
   if uses(head):raise PinnedDeleteRejected('ui asset used by title')
   for path in self.internal('titles',ident,'.revisions').iterdir():
    if not re.fullmatch(r'[1-9][0-9]{0,15}\.json',path.name):continue
    n=int(path.stem)
    if n<head['revision'] and uses(title_published(self,base,n)):
     raise PinnedDeleteRejected('ui asset used by a retained title revision')

 def remove_ui_folder(self,command):
  from single_target_delete import OPERATION,PinnedDeleteRejected,validate_target
  require(type(command)is dict and set(command)=={'operationId','target','expected'},'ui delete command')
  target=validate_target(command['target']);expected=command['expected'];operation=command['operationId']
  oid=target['path'];group={'canonical-files/binari/ui-assets':'assets','canonical-files/binari/titles':'titles'}.get(target['root'])
  require(group in ('assets','titles') and target['root']==self._canonical_group_root(group) and
   target['kind']=='directory' and cinematic_match(oid,CINEMATIC_ID) and
   type(operation)is str and OPERATION.fullmatch(operation) and type(expected)is dict and
   set(expected)=={'sha256'} and cinematic_match(expected['sha256'],CINEMATIC_DIGEST),'ui delete binding')
  before=expected['sha256']
  if not self.folder_delete_ready(group) or group=='assets' and not self.folder_delete_ready('titles'):
   raise PinnedDeleteRejected('ui deletion catalog not ready')
  with self._relationship_lock():
   with self._catalog_item(group,oid):
    receipt=self._delete_receipt(group,operation)
    try:prior=json.loads(CinematicStore._read(self,receipt,title_LIMIT))
    except FileNotFoundError:prior=None
    if prior is not None:
     if (prior['id'],prior['sha256'])!=(oid,before) or self.internal(group,oid).exists():
      raise PinnedDeleteRejected('ui delete operation reused')
     return self._archive_item(group,oid,before,{k:prior[k] for k in ('operationId','archiveVersion')})
    if self._metadata_hash(group,oid)!=before:raise PinnedDeleteRejected('ui delete pin stale')
    if group=='assets':self._assert_asset_unused(oid)
    with self.lock_at(self._group_lock_path(group,'meta.lock')):
     self._catalog_recover(group)
     rows=self._catalog_read(group)['entries']
     require(rows.get(oid,{}).get('sha256')==before and self._metadata_hash(group,oid)==before,'ui delete drift')
     deletion={'operationId':operation,'archiveVersion':self._archive_version(group)}
     self.write(self._group_recovery_path(group),wire({'id':oid,'before':before,'after':None,'delete':deletion}))
     return self._catalog_recover(group)

 def _catalog_recover(self,group):
  import os
  journal=self._group_recovery_path(group)
  try:raw=CinematicStore._read(self,journal,title_LIMIT)
  except FileNotFoundError:return
  txn=json.loads(raw);require(type(txn)is dict and set(txn) in ({'id','before','after'},{'id','before','after','delete'})
   and cinematic_match(txn['id'],CINEMATIC_ID)
   and (txn['after'] is None and 'delete' in txn and cinematic_match(txn['before'],CINEMATIC_DIGEST)
    or 'delete' not in txn and cinematic_match(txn['after'],CINEMATIC_DIGEST)
    and (txn['before'] is None or cinematic_match(txn['before'],CINEMATIC_DIGEST)))
   and raw==wire(txn),'ui catalog journal')
  catalog=self._catalog_read(group);entries=catalog['entries'];oid=txn['id']
  old=entries.get(oid,{}).get('sha256')
  before=txn['before'];after=txn['after'];live=self._metadata_hash(group,oid)
  require(old in (before,after) and live in (before,after),'ui catalog journal conflict')
  result=None
  if after is None:
   result=self._archive_item(group,oid,before,txn['delete'])
   entries.pop(oid,None)
  elif live!=after:
   stage=self._catalog_stage(group,oid)
   if group=='assets':
    require(before is None and not self.internal(group,oid).exists()
     and sha(CinematicStore._read(self,stage/'manifest.json',title_LIMIT))==after,'ui asset staged publication mismatch')
    os.rename(stage,self.internal(group,oid))
   else:
    require(sha(CinematicStore._read(self,stage,title_LIMIT))==after,'ui title staged publication mismatch')
    target=self.internal(group,oid,'metadata.json')
    os.replace(stage,target)
    self._sync_directories(target.parent)
   self._sync_directories(self.internal(group),self.internal(group,'.locks'))
  if after is not None:entries[oid]={'sha256':after}
  if old!=after:self._catalog_write(group,entries)
  journal.unlink()
  self._sync_directories(journal.parent)
  return result

 def _catalog_item(self,group,oid):
  from contextlib import contextmanager
  require(cinematic_match(oid,CINEMATIC_ID),'ui catalog item')
  @contextmanager
  def selected():
   # Bootstrap and a legacy operation serialize on the original writer lock.
   # Once the additive index exists, only the matching item is held during
   # payload work, and the group lock only protects short index publication.
   if not self._group_catalog_path(group).exists():
    with self.lock():
     if not self._group_catalog_path(group).exists():
      yield False
      return
   with self.lock_at(self._group_lock_path(group,oid+'.lock')):
    with self.lock_at(self._group_lock_path(group,'meta.lock')):
     self._catalog_recover(group)
     recorded=self._catalog_read(group)['entries'].get(oid,{}).get('sha256')
     if recorded!=self._metadata_hash(group,oid):raise Conflict('UI_CATALOG_ITEM_CONFLICT')
    yield True
  return selected()

 def _catalog_commit(self,group,oid,before,after):
  with self.lock_at(self._group_lock_path(group,'meta.lock')):
   self._catalog_recover(group)
   rows=self._catalog_read(group)['entries']
   if rows.get(oid,{}).get('sha256')!=before or self._metadata_hash(group,oid)!=before:
    raise Conflict('UI_CATALOG_ITEM_CONFLICT')
   require(oid in rows or len(rows)<self.CATALOG_MAX,'ui catalog limit')
   self.write(self._group_recovery_path(group),wire({'id':oid,'before':before,'after':after}))
   self._catalog_recover(group)

 def migrate_layout(self):
  """Private operator bootstrap: preserve active files and title pins exactly."""
  built={}
  with self.lock():
   for group in ('assets','titles'):
    with self.lock_at(self._group_lock_path(group,'meta.lock')):
     if self._group_catalog_path(group).is_file():
      self._catalog_recover(group)
     entries={}
     for folder in sorted(self.internal(group).iterdir()):
      if folder.name.startswith('.') or folder.name=='meta':continue
      oid=folder.name
      require(cinematic_match(oid,CINEMATIC_ID) and self.internal(group,oid).is_dir(),'ui catalog item folder')
      if group=='assets':
       m=json.loads(CinematicStore._read(self,self.internal(group,oid,'manifest.json'),title_LIMIT))
       self._validate(m,CinematicStore._read(self,self.internal(group,oid,'asset.png'),CINEMATIC_MAX),oid)
      else:
       current=title_published(self,folder)
       require(title_published(self,folder,current['revision'])==current,'ui catalog title revision')
      entries[oid]={'sha256':self._metadata_hash(group,oid)}
     if self._group_catalog_path(group).is_file():
      require(self._catalog_read(group)['entries']==entries,'ui catalog migration mismatch')
     else:self._catalog_write(group,entries)
     built[group]=len(entries)
  return built

 def ui_asset_result(self,p):
  require(type(p)is dict and set(p)=={'officialRequestId'} and cinematic_match(p['officialRequestId'],CINEMATIC_ID),'ui result id')
  oid=p['officialRequestId']
  with self._catalog_item('assets',oid):
   m=json.loads(self.internal('assets',oid,'manifest.json').read_bytes())
   data=self.internal('assets',oid,'asset.png').read_bytes()
   self._validate(m,data,oid)
   return m

 @staticmethod
 def _validate(m,data,oid):
  require(type(m)is dict and set(m)==UI_FIELDS and m['schemaVersion']=='ngs.ui-asset-result.v1'
   and m['projectId']=='binari' and cinematic_match(oid,CINEMATIC_ID) and m['officialRequestId']==oid
   and m['kind'] in ('logo','button') and type(m['title'])is str and 0<len(m['title'])<=120
   and isinstance(m['bytes'],int) and not isinstance(m['bytes'],bool) and len(data)==m['bytes'] and len(data)<=CINEMATIC_MAX
   and sha(data)==m['sha256'] and m['origin'] in ('manual','imagegen')
   and (m['designSha256'] is None if m['origin']=='manual' else cinematic_match(m['designSha256'],CINEMATIC_DIGEST)),'ui manifest')
  png(data)
  require(data[24:26]==b'\x08\x06' and tuple(struct.unpack_from('>II',data,16))==(m['width'],m['height'])
   and all(type(m[k])is int and 0<m[k]<=4096 for k in ('width','height')),'ui png profile')

 def ui_asset_publish(self,p):
  import os, shutil, tempfile
  require(type(p)is dict and set(p)=={'manifest','base64'} and type(p['manifest'])is dict
   and type(p['base64'])is str and len(p['base64'])<=4*((CINEMATIC_MAX+2)//3),'ui artifact')
  m=p['manifest'];oid=m.get('officialRequestId')
  require(m.get('origin')=='imagegen','manual UI import retired')
  data=base64.b64decode(p['base64'],validate=True)
  self._validate(m,data,oid)
  dest=self.internal('assets',oid);assets=dest.parent
  with self._catalog_item('assets',oid) as indexed:
   if dest.exists():
    if self.internal('assets',oid,'manifest.json').read_bytes()!=wire(m) or self.internal('assets',oid,'asset.png').read_bytes()!=data:
     raise Conflict('ui asset already published with different bytes or metadata')
    return m
   if indexed:
    if self._deleted_item_marker('assets',oid).exists():raise Conflict('UI_ASSET_ALREADY_DELETED')
    stage=self._catalog_stage('assets',oid)
    if stage.exists():shutil.rmtree(stage)
    self.write(stage/'asset.png',data)
    self.write(stage/'manifest.json',wire(m))
    self._catalog_commit('assets',oid,None,sha(wire(m)))
    return m
   assets.mkdir(exist_ok=True)
   # Move a complete directory as one publication; no visible incomplete item.
   with tempfile.TemporaryDirectory(prefix='.ui-stage-',dir=assets) as tmp:
    from pathlib import Path
    stage=Path(tmp)/'publish'
    self.write(stage/'asset.png',data)
    self.write(stage/'manifest.json',wire(m))
    os.rename(stage,dest)
    for folder in (assets,self.root):
     fd=os.open(folder,os.O_RDONLY)
     try:os.fsync(fd)
     finally:os.close(fd)
  return m


# Portable title metadata under the existing UI authority.
title_CONTENT='ngs.title-meta.v1'
title_MAX_REV=2**53-2
title_LIMIT=16384
title_OFFICIAL=r'request\.official\.[a-f0-9]{64}'
title_AUDIO=r'(?:request\.official|audio\.import)\.[a-f0-9]{64}'
title_SHA=r'[a-f0-9]{64}'
title_LAYOUT={
 'leftRatio':1,'topRatio':1,'logoWidthRatio':1,'buttonWidthRatio':1,'maxLogoWidth':4096,
 'fallbackLogoHeight':1024,'minButtonWidth':4096,'maxButtonWidth':4096,'buttonHeightRatio':5,
 'buttonSpacing':512,'logoSpacing':512,'leftSafePadding':512,'topSafePadding':512,'bottomSafePadding':512,
 'revealRisePixels':512,'replayWidth':2048,'replayHeight':1024,'replayBottom':1024}
title_POSITIVE=('logoWidthRatio','buttonWidthRatio','maxLogoWidth','maxButtonWidth','buttonHeightRatio')

def title_keys(v,fields):return type(v) is dict and set(v)==set(fields)
def title_match(v,pattern):return type(v) is str and re.fullmatch(pattern,v) is not None
def title_num(v,a,b):return type(v) in (int,float) and a<=v<=b
def title_integer(v,a,b):return type(v) is int and a<=v<=b
def title_text(v,max_size,min_size=1):
    return (type(v) is str and min_size<=len(v)<=max_size and v==v.strip().strip('\ufeff').strip() and
            not re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]',v))
def title_opt(v,fn):return v is None or fn(v)
def title_pin(v,pat=title_OFFICIAL):return title_keys(v,('id','sha256')) and title_match(v['id'],pat) and title_match(v['sha256'],title_SHA)
def title_typography(v):
    return (title_keys(v,('mode','fontSize','color','letterSpacing','alignment')) and
            v['mode'] in ('image','text','overlay') and title_integer(v['fontSize'],1,200) and
            title_match(v['color'],r'#[a-fA-F0-9]{6}(?:[a-fA-F0-9]{2})?') and title_num(v['letterSpacing'],-20,50) and
            v['alignment'] in ('left','center','right'))
def title_ease(v):return v in ('linear','smooth')
def title_fit(v):return v in ('cover','contain')
def title_layout(v):
    return (title_keys(v,title_LAYOUT) and all(title_num(v[k],0,max_value) for k,max_value in title_LAYOUT.items()) and
            all(v[k]>0 for k in title_POSITIVE) and v['maxButtonWidth']>=v['minButtonWidth'])
def title_background(v):
    return (title_keys(v,('sequence','fit','entryFit','entryFitSeconds','entryFitCurve','loopMode','framePercent','loopSpeed','fadeSeconds')) and
            title_pin(v['sequence']) and title_fit(v['fit']) and title_fit(v['entryFit']) and title_num(v['entryFitSeconds'],0,20) and
            title_ease(v['entryFitCurve']) and v['loopMode'] in ('loop','pingpong') and title_integer(v['framePercent'],0,100) and
            title_num(v['loopSpeed'],.05,8) and title_num(v['fadeSeconds'],0,20))
def title_opening(v):
    return (title_keys(v,('fadeSeconds','hudRevealSeconds','fadeCurve','hudRevealCurve')) and
            title_num(v['fadeSeconds'],0,20) and title_num(v['hudRevealSeconds'],0,10) and title_ease(v['fadeCurve']) and title_ease(v['hudRevealCurve']))
def title_closing(v):
    return (title_keys(v,('hudHideSeconds','hudHideCurve','fadeCurve','replayText')) and title_num(v['hudHideSeconds'],0,10) and
            title_ease(v['hudHideCurve']) and title_ease(v['fadeCurve']) and title_text(v['replayText'],50,0))
def title_bgm(v):
    return (title_keys(v,('asset','volume','loopMode')) and title_pin(v['asset'],title_AUDIO) and
            title_num(v['volume'],0,1) and v['loopMode'] in ('loop','once'))
def title_buttons(v):
    return (type(v) is list and 1<=len(v)<=2 and all(
        (title_keys(b,('action','text','asset','typography')) or title_keys(b,('action','text','asset','typography','sound'))) and
        b['action']==action and title_text(b['text'],50) and title_opt(b['asset'],title_pin) and title_typography(b['typography']) and
        title_opt(b.get('sound'),lambda s:title_keys(s,('asset','volume')) and title_pin(s['asset']) and title_num(s['volume'],0,1))
        for b,action in zip(v,('enter','quit'))))
def title_meta(v):
    return (title_keys(v,('schemaVersion','displayName','logo','background','bgm','buttons','titleTypography','opening','closing','layout')) and
            v['schemaVersion']==title_CONTENT and title_text(v['displayName'],80) and title_opt(v['logo'],title_pin) and title_background(v['background']) and
            title_opt(v['bgm'],title_bgm) and title_buttons(v['buttons']) and title_typography(v['titleTypography']) and title_opening(v['opening']) and
            title_closing(v['closing']) and title_layout(v['layout']))
def title_state(v):
    return (title_keys(v,('id','revision','officialRequestId','content')) and title_match(v['id'],title_OFFICIAL) and
            title_integer(v['revision'],1,title_MAX_REV) and title_match(v['officialRequestId'],title_OFFICIAL) and
            (v['id']==v['officialRequestId'])==(v['revision']==1) and title_meta(v['content']))
def title_wire(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


title_PATH='/v1/workflow/ui/titles'

def title_need(ok):
    if not ok:raise ValueError('TITLE_STORAGE_INVALID')

def title_safe(root,*parts):
    p=Path(root);title_need(not p.is_symlink())
    for part in parts:
        title_need(type(part)is str and part not in ('.','..') and not any(x in part for x in '/\\\x00'))
        p=p/part
        title_need(not p.is_symlink())
    return p

def title_read(store,path,limit=title_LIMIT):
    return json.loads(CinematicStore._read(store,path,limit))

def title_dir(store,identity):
    title_need(title_match(identity,title_OFFICIAL));return store.internal('titles',identity)

def title_published(store,base,revision=None):
    path=title_safe(base,'metadata.json') if revision is None else title_safe(base,'.revisions',str(revision)+'.json')
    v=title_read(store,path)
    title_need(title_state(v) and v['id']==base.name and (revision is None or v['revision']==revision))
    return v

def title_pinned_bytes(store,path,pin,limit):
    raw=CinematicStore._read(store,path,limit)
    if hashlib.sha256(raw).hexdigest()!=pin['sha256']:raise Conflict('TITLE_PIN_UNAVAILABLE')
    return raw

def verify_published_bgm(store,project,p):
    oid=p['id'];base=title_safe(project,'audio','bgm',oid)
    bgm_catalog=title_safe(project,'bgm','meta','content.json')
    if bgm_catalog.is_file():base=title_safe(project,'bgm',oid)
    try:m=title_read(store,title_safe(base,'metadata.json'),32768)
    except FileNotFoundError:
        if bgm_catalog.is_file():raise
        base=title_safe(project,'audio',oid)
        m=title_read(store,title_safe(base,'metadata.json'),32768)
    title_need(type(m)is dict and m.get('projectId')=='binari' and
         (m.get('schemaVersion')=='ngs.audio-import-result.v1' and m.get('id')==oid if oid.startswith('audio.import.')
          else m.get('officialRequestId')==oid) and type(m.get('audio'))is dict and m['audio'].get('sha256')==p['sha256'])
    title_pinned_bytes(store,title_safe(base,'audio.wav'),p,24*1024*1024)

def title_verify_pins(store,content):
    """Validate only fixed project asset shapes; never return bytes across scopes."""
    project=store.root.parent
    cinema=title_safe(project,'cinematics')
    p=content['background']['sequence'];oid=p['id']
    try:
        try:catalog=validate_folder_catalog(title_read(store,title_safe(cinema,'meta','content.json'),1024*1024))
        except FileNotFoundError:catalog=None
        if catalog is not None:
            location=catalog['sequenceLocations'].get(oid)
            title_need(location and location['kind']=='scene')
            entry={'sourceSha256':location['sourceSha256']}
        else:
            loc=title_safe(cinema,'scene-index','sequences',oid+'.json')
            try:entry=title_read(store,loc,256)
            except FileNotFoundError:entry=None
        if entry is None:path=title_safe(cinema,'sequences',oid,'manifest.json')
        else:
            title_need(title_keys(entry,('sourceSha256',)) and title_match(entry['sourceSha256'],title_SHA))
            root=title_safe(project,'scenes')
            if not title_safe(root,CinematicStore.SCENE_ROOT_MARKER).is_file():root=title_safe(cinema,'scenes')
            path=title_safe(root,entry['sourceSha256'],'sequences',oid,'manifest.json')
        manifest=json.loads(title_pinned_bytes(store,path,p,65536))
        title_need(type(manifest)is dict and manifest.get('schemaVersion')=='ngs.cinematic-sequence-result.v1' and
             manifest.get('projectId')=='binari' and manifest.get('officialRequestId')==oid and
             'group' not in manifest and manifest.get('masterFps') in (16,24) and
             title_integer(manifest.get('frameCount'),1,2000) and type(manifest.get('frames'))is list and
             len(manifest['frames'])==manifest['frameCount'] and type(manifest.get('playback'))is dict and
             title_integer(manifest['playback'].get('durationFrames'),1,1440) and
             (content['background']['framePercent']==0 or manifest['frameCount']==1 or manifest['playback']['durationFrames']>=2))
        if entry is not None:title_need(manifest.get('sourceSha256')==entry['sourceSha256'])
        if content['bgm']:verify_published_bgm(store,project,content['bgm']['asset'])
        for button in content['buttons']:
            if not button.get('sound'):continue
            p=button['sound']['asset'];oid=p['id'];base=title_safe(project,'audio','effect',oid)
            if title_safe(project,'effect','meta','content.json').is_file():base=title_safe(project,'effect',oid)
            m=title_read(store,title_safe(base,'metadata.json'),32768)
            title_need(type(m)is dict and m.get('schemaVersion')=='workflow.audio-result.v1' and
                 m.get('projectId')=='binari' and m.get('kind')=='effect' and m.get('officialRequestId')==oid and
                 type(m.get('audio'))is dict and m['audio'].get('path')=='audio.wav' and m['audio'].get('sha256')==p['sha256'])
            title_pinned_bytes(store,title_safe(base,'audio.wav'),p,4*1024*1024)
        for kind,p in [('logo',content['logo']),*(('button',b['asset']) for b in content['buttons'])]:
            if p is None:continue
            m=store.ui_asset_result({'officialRequestId':p['id']})
            title_need(m.get('kind')==kind and m.get('sha256')==p['sha256'])
    except (FileNotFoundError,NotADirectoryError,ValueError,TypeError,AttributeError):
        raise Conflict('TITLE_PIN_UNAVAILABLE') from None

def title_call(store,op,packet):
    if op=='revision':
        title_need(title_keys(packet,('id','revision')) and title_integer(packet['revision'],1,title_MAX_REV))
        base=title_dir(store,packet['id'])
        with store._catalog_item('titles',packet['id']):
            h=title_published(store,base)
            if h['revision']<packet['revision']:raise FileNotFoundError('title revision not published')
            return h if h['revision']==packet['revision'] else title_published(store,base,packet['revision'])
    title_need(op=='publish' and title_keys(packet,('expected','state')) and title_state(packet['state']))
    result=packet['state'];expected=packet['expected'];rev=result['revision'];base=title_dir(store,result['id'])
    if expected is None:title_need(rev==1)
    else:
        title_need(title_keys(expected,('revision','officialRequestId')) and title_integer(expected['revision'],1,title_MAX_REV-1) and
             expected['revision']+1==rev and title_match(expected['officialRequestId'],title_OFFICIAL))
    def checked_head():
        try:h=title_published(store,base)
        except FileNotFoundError:h=None
        if h is not None and h['revision']>=rev:
            old=h if h['revision']==rev else title_published(store,base,rev)
            if old!=result:raise Conflict('TITLE_REVISION_CONFLICT')
            return old
        head_pin={k:h[k] for k in ('revision','officialRequestId')} if h else None
        if head_pin!=expected:raise Conflict('TITLE_REVISION_CONFLICT')
        if h is None and store._deleted_item_marker('titles',result['id']).exists():
            raise Conflict('TITLE_ALREADY_DELETED')
        return None
    with store._catalog_item('titles',result['id']) as indexed:
        if checked_head() is not None:return result
    title_verify_pins(store,result['content'])
    with store._relationship_lock():
        # Recheck only the small UI manifests under the relationship lock:
        # publication already validated their image bytes and preserves them.
        content=result['content']
        for kind,pin in [('logo',content['logo']),*(('button',b['asset']) for b in content['buttons'])]:
            if pin is None:continue
            identity=pin['id']
            with store._catalog_item('assets',identity):
                try:m=title_read(store,store.internal('assets',identity,'manifest.json'))
                except FileNotFoundError:raise Conflict('TITLE_PIN_UNAVAILABLE') from None
                if (m.get('officialRequestId'),m.get('kind'),m.get('sha256'))!=(identity,kind,pin['sha256']):
                    raise Conflict('TITLE_PIN_UNAVAILABLE')
        # Share the relationship lock with effect deletion. Full WAV checking
        # was done above; under this lock prove the manifest still binds the pin.
        project=store.root.parent
        for button in content['buttons']:
            if not button.get('sound'):continue
            pin=button['sound']['asset'];identity=pin['id']
            path=title_safe(project,'effect',identity,'metadata.json') if title_safe(
                project,'effect','meta','content.json').is_file() else title_safe(project,'audio','effect',identity,'metadata.json')
            try:m=title_read(store,path)
            except FileNotFoundError:raise Conflict('TITLE_PIN_UNAVAILABLE') from None
            if (m.get('officialRequestId'),m.get('kind'),m.get('audio',{}).get('sha256'))!=(identity,'effect',pin['sha256']):
                raise Conflict('TITLE_PIN_UNAVAILABLE')
        with store._catalog_item('titles',result['id']) as indexed:
            if checked_head() is not None:return result
            raw=title_wire(result)+b'\n';title_need(len(raw)<=title_LIMIT)
            if indexed:
                previous=store._metadata_hash('titles',result['id'])
                store.write(store._catalog_stage('titles',result['id']),raw)
            # Keep the original immutable revision path and bytes; a private
            # orphan after interruption is not a published revision.
            store.write(title_safe(base,'.revisions',str(rev)+'.json'),raw)
            if indexed:store._catalog_commit('titles',result['id'],previous,sha(raw))
            else:store.write(title_safe(base,'metadata.json'),raw)
            return result


# Per-item discovery and latest-only lifecycle for maps and assemblies.
from hashlib import sha256 as _cinematic_item_sha256

_CINE_ITEM_GROUPS={'maps':'map','assemblies':'assembly'}
_CINE_ITEM_OID=re.compile(r'request\.official\.[a-f0-9]{64}\Z')
_CINE_ITEM_SHA=re.compile(r'[a-f0-9]{64}\Z')
_CINE_ITEM_LIMIT=1024*1024
_CINE_ITEM_MAX_REV=2**53-1
_CINE_ITEM_MAP_REVISION_FILE=re.compile(r'([1-9][0-9]{0,15})(?:\.(?:start|portals|collisions|decorations|layout))?\.json')
_CINE_ITEM_ASSEMBLY_REVISION_FILE=re.compile(r'([1-9][0-9]{0,15})\.json')
_CINE_ITEM_LATEST_POLICY=b'active-original-only.v1\n'


def cinematic_item_encode(value):
    return (json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False)+'\n').encode()


def cinematic_item_need(condition):
    if not condition:raise ValueError('cinematic item folder catalog invalid')


def cinematic_item_matches(pattern,value):
    return isinstance(value,str) and pattern.fullmatch(value) is not None


def cinematic_item_index_path(store,group):
    cinematic_item_need(group in _CINE_ITEM_GROUPS)
    return store.layout_path(group+'/meta/content.json')


def cinematic_item_journal_path(store,group):
    cinematic_item_need(group in _CINE_ITEM_GROUPS)
    return store.layout_path(group+'/.catalog-txn.json')


def cinematic_item_make(group,entries):
    return {'schemaVersion':f'ngs.{_CINE_ITEM_GROUPS[group]}-folder-catalog.v1','itemIds':sorted(entries),'entries':entries}


def cinematic_item_get_catalog(store,group):
    try:raw=store._read(cinematic_item_index_path(store,group),_CINE_ITEM_LIMIT)
    except FileNotFoundError:return None
    value=json.loads(raw)
    cinematic_item_need(type(value)is dict and type(value.get('entries'))is dict and value==cinematic_item_make(group,value['entries']) and raw==cinematic_item_encode(value))
    for oid,row in value['entries'].items():
        cinematic_item_need(cinematic_item_matches(_CINE_ITEM_OID,oid) and type(row)is dict and set(row)=={'revision','sha256'} and
             type(row['revision'])is int and 1<=row['revision']<=_CINE_ITEM_MAX_REV and cinematic_item_matches(_CINE_ITEM_SHA,row['sha256']))
    return value


def cinematic_item_current_entry(store,group,oid):
    cinematic_item_need(cinematic_item_matches(_CINE_ITEM_OID,oid))
    if group=='maps':
        from map_store import map_base,deletion_marker,read_revision,REVISION,MAP_SCHEMA
        item=map_base(store,oid)
        if deletion_marker(store,oid).exists() or not item.exists():return None
        revisions=[int(p.stem) for p in item.iterdir() if REVISION.fullmatch(p.name)]
        if not revisions:return None
        revision=max(revisions)
        state=read_revision(store,item,revision)
        cinematic_item_need(state.get('projectId')=='binari' and state.get('schemaVersion')==MAP_SCHEMA and cinematic_item_matches(_CINE_ITEM_OID,state.get('officialRequestId')))
    else:
        from assembly_store import base,retirement,head,revision as read_revision
        item=base(store,oid)
        if retirement(store,oid).exists():return None
        pin=head(store,item)
        if pin is None:return None
        revision=pin['revision']
        cinematic_item_need(read_revision(store,item,revision)['officialRequestId']==pin['officialRequestId'])
    raw=store._read(store.layout_path(f'{group}/{oid}/{revision}.json'),65536)
    return {'revision':revision,'sha256':_cinematic_item_sha256(raw).hexdigest()}


def cinematic_item_latest_only(store,group):
    path=store.layout_path(group+'/.active-original-only')
    try:raw=store._read(path,128)
    except FileNotFoundError:return False
    cinematic_item_need(raw==_CINE_ITEM_LATEST_POLICY)
    return True


def cinematic_item_older_files(store,group,oid,revision):
    folder=store.layout_path(group+'/'+oid)
    matcher=_CINE_ITEM_MAP_REVISION_FILE if group=='maps' else _CINE_ITEM_ASSEMBLY_REVISION_FILE
    out=[]
    children=list(folder.iterdir())
    parts=folder/'map-start'
    if group=='maps' and parts.exists():
        cinematic_item_need(parts.is_dir() and not parts.is_symlink())
        children.extend(parts.iterdir())
    for leaf in sorted(children):
        match=matcher.fullmatch(leaf.name)
        if match is None or int(match[1])==revision:continue
        cinematic_item_need(leaf.is_file() and not leaf.is_symlink() and leaf.stat().st_nlink==1)
        out.append(leaf)
    return out


def cinematic_item_trim_item(store,group,oid,revision):
    paths=cinematic_item_older_files(store,group,oid,revision)
    for leaf in paths:leaf.unlink()
    for parent in {p.parent for p in paths}:seq_sync_dir(parent)
    return len(paths)


def cinematic_item_preflight_latest(store,group):
    catalog=cinematic_item_get_catalog(store,group);cinematic_item_need(catalog is not None)
    for oid,record in catalog['entries'].items():
        cinematic_item_need(cinematic_item_current_entry(store,group,oid)==record)
    from assembly_store import base,revision
    from assembly_contract import playable,affected_conditions_exist
    from map_store import map_base,read_revision
    assemblies=cinematic_item_get_catalog(store,'assemblies');maps=cinematic_item_get_catalog(store,'maps')
    cinematic_item_need(assemblies is not None and maps is not None)
    unresolved=[];incompatible=[]
    for aid,record in assemblies['entries'].items():
        cinematic_item_need(cinematic_item_current_entry(store,'assemblies',aid)==record)
        assembly=revision(store,base(store,aid),record['revision'])
        mid=assembly['map']['mapId'];active_map=maps['entries'].get(mid)
        if active_map is None:
            unresolved.append(aid)  # explicit current-only missing state; never search older records
            continue
        cinematic_item_need(cinematic_item_current_entry(store,'maps',mid)==active_map)
        m=read_revision(store,map_base(store,mid),active_map['revision'])
        if not (playable(m['graph'],assembly['puzzles']) and affected_conditions_exist([],assembly['puzzles'],m['graph'])):
            incompatible.append(aid)
    return {'items':len(catalog['itemIds']),
            'oldFiles':sum(len(cinematic_item_older_files(store,group,oid,r['revision'])) for oid,r in catalog['entries'].items()),
            'missingCurrentMap':unresolved,'incompatibleCurrentMap':incompatible}


def cinematic_item_activate_latest_only(store,group,*,dry_run=True):
    """Run offline with writes and still-pending formal receipts drained first."""
    with store.lock():
        check=cinematic_item_preflight_latest(store,group)
        if dry_run:return check
        cinematic_item_need(not check['incompatibleCurrentMap'])
        path=cinematic_item_journal_path(store,group)
        cinematic_item_need(not path.exists())
        store.write(path,cinematic_item_encode({'activateLatestOnly':True}))
        cinematic_item_recover(store,group)
        return check


def cinematic_item_recover(store,group):
    path=cinematic_item_journal_path(store,group)
    try:raw=store._read(path,1024)
    except FileNotFoundError:return
    tx=json.loads(raw)
    cinematic_item_need(type(tx)is dict and raw==cinematic_item_encode(tx))
    catalog=cinematic_item_get_catalog(store,group);cinematic_item_need(catalog is not None)
    entries=catalog['entries']
    if tx=={'activateLatestOnly':True}:
        store.write(store.layout_path(group+'/.active-original-only'),_CINE_ITEM_LATEST_POLICY)
        for oid,record in entries.items():
            cinematic_item_need(cinematic_item_current_entry(store,group,oid)==record)
            cinematic_item_trim_item(store,group,oid,record['revision'])
        path.unlink();seq_sync_dir(path.parent)
        return
    cinematic_item_need(set(tx)=={'id'} and cinematic_item_matches(_CINE_ITEM_OID,tx['id']))
    oid=tx['id']
    active=cinematic_item_current_entry(store,group,oid)
    if active is None:
        # If deletion was interrupted after its permanent fence but before the
        # physical move, keep the checkpoint pending until the delete is replayed.
        # Otherwise a scope could re-export that retired folder.
        item=store.layout_path(group+'/'+oid)
        if item.exists() and oid in entries:return
        entries.pop(oid,None)
    else:entries[oid]=active
    next_catalog=cinematic_item_make(group,entries)
    store.write(cinematic_item_index_path(store,group),cinematic_item_encode(next_catalog))
    if active is not None and cinematic_item_latest_only(store,group):cinematic_item_trim_item(store,group,oid,active['revision'])
    path.unlink()
    seq_sync_dir(path.parent)


@contextmanager
def cinematic_item_updating(store,group,oid):
    """Caller holds the existing cinematic lock; no-op before explicit cutover."""
    if cinematic_item_get_catalog(store,group) is None:
        yield
        return
    path=cinematic_item_journal_path(store,group)
    if path.exists():
        check=store._read(path,1024)
        cinematic_item_need(check==cinematic_item_encode({'id':oid}))
    else:store.write(path,cinematic_item_encode({'id':oid}))
    try:yield
    finally:cinematic_item_recover(store,group)


def cinematic_item_migrate(store,group,*,dry_run=False):
    """Operator-only marker bootstrap; does not move/rewrite existing item bytes."""
    cinematic_item_need(group in _CINE_ITEM_GROUPS)
    with store.lock():
        catalog=cinematic_item_get_catalog(store,group)
        if catalog is not None:return {'alreadyActive':True,'items':len(catalog['itemIds'])}
        root=store.layout_path(group)
        entries={}
        if root.exists():
            for item in sorted(root.iterdir()):
                if not cinematic_item_matches(_CINE_ITEM_OID,item.name):continue
                cinematic_item_need(item.is_dir() and not item.is_symlink())
                entry=cinematic_item_current_entry(store,group,item.name)
                if entry is not None:entries[item.name]=entry
                else:
                    # A physical official ID without a public committed head
                    # must not silently become part of the replica catalog.
                    cinematic_item_need(not any(item.iterdir()))
        if not dry_run:store.write(cinematic_item_index_path(store,group),cinematic_item_encode(cinematic_item_make(group,entries)))
        return {'items':len(entries)}
