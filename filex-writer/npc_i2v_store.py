"""Immutable NPC I2V previews; one verified MP4 and metadata per request."""
import base64,datetime,hashlib,json,os,re,shutil,tempfile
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
REFERENCE_PATH=r'npcs/([A-Za-z0-9][A-Za-z0-9._-]{0,127})/assets/portraits/(?:expansions/(?:standard-(?:idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})|production/[a-z0-9][a-z0-9_-]{0,47})/(?:n|ne|se|s|sw|nw)/(?:original|quarter|pixel)\.png'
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
