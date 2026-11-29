"""Canonical physical files for an independently named NPC animation."""
import hashlib
import re
import unicodedata
from json import dumps

ITEM_ID=r'animation\.[0-9a-f]{64}'
ITEM_ROOT='animation-items/'
ITEM_SCHEMA='ngs.npc-animation-item.v1'
LAYERS=('raw',)
DIRECTIONS=r'n|ne|e|se|s|sw|w|nw'
PATH=re.compile(ITEM_ROOT+r'('+ITEM_ID+r')/(?:metadata\.json|(raw)/('+DIRECTIONS+r')\.json)')
SOURCE=r'(?:standard-(?:representative|idle|combat)|named-[a-z0-9][a-z0-9_-]{0,47})'
HASH=re.compile(r'[0-9a-f]{64}')
PNG=re.compile(r'[0-9a-f]{64}\.png')
OID=re.compile(r'request\.official\.[0-9a-f]{64}')
JS_SPACE='\u0009\u000a\u000b\u000c\u000d\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff'

def valid_identity(v):
 if type(v) is not dict or set(v)!={'id','name'} or type(v['name']) is not str:return False
 n=v['name']
 if not n or n!=unicodedata.normalize('NFC',n.strip(JS_SPACE)) or re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]',n):return False
 return len(n.encode('utf-16-le'))<=200 and v['id']=='animation.'+hashlib.sha256(n.lower().encode('utf-8')).hexdigest()

def root(identity):return ITEM_ROOT+identity['id']+'/'
def manifests(identity,d):return tuple(root(identity)+layer+'/'+d+'.json' for layer in LAYERS)
def asset_root(identity,layer,d):return root(identity)+'assets/'+layer+'/'+d+'/'

def sha(body):
 return hashlib.sha256(dumps(body,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def group_key(b,generation):
 return {**b['animation'],'schemaVersion':ITEM_SCHEMA,'generationId':generation,
         **{k:b[k] for k in ('npcId','officialRequestId','motion','posePreset','assetSetSha256','portraitExpansion')}}

def proofs(*values):
 return {layer+'Sha256':sha(value) for layer,value in zip(LAYERS,values)}

def owned_slots(owner,meta,documents):
 index=meta.get('animationItems',{})
 if type(index) is not dict:raise ValueError('animation item index')
 slots={};seen=set()
 def valid(ok):
  if not ok:raise ValueError('animation item integrity')
 for ident,group in index.items():
  valid(type(group)is dict and set(group)=={'id','name','schemaVersion','generationId','npcId','officialRequestId','motion',
    'posePreset','assetSetSha256','portraitExpansion','directions'} and group['id']==ident and
    valid_identity({k:group[k] for k in ('id','name')}) and group['schemaVersion']==ITEM_SCHEMA and group['npcId']==owner and
    OID.fullmatch(group['officialRequestId']) and re.fullmatch(r'[0-9a-f]{48}',group['generationId']) and
    re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',group['motion']) and group['posePreset'] in ('idle','combat') and
    HASH.fullmatch(group['assetSetSha256']))
  pin=group['portraitExpansion']
  valid(type(pin)is dict and set(pin)=={'sourceId','sourceSha256','officialRequestId'} and
        re.fullmatch(SOURCE,pin['sourceId']) and HASH.fullmatch(pin['sourceSha256']) and OID.fullmatch(pin['officialRequestId']))
  meta_path=root(group)+'metadata.json';seen.add(meta_path)
  valid(documents.get(meta_path)==group and type(group['directions']) is dict and group['directions'])
  for d,p in group['directions'].items():
   valid(bool(re.fullmatch(DIRECTIONS,d)))
   path,=manifests(group,d);seen.add(path)
   raw=documents.get(path)
   valid(type(raw)is dict and p==proofs(raw) and raw.get('schemaVersion')=='ngs.animation-native-png-sequence.v1' and
         (raw.get('npcId'),raw.get('generationId'),raw.get('posePreset'),raw.get('presetId'),raw.get('direction'))==
         (owner,group['generationId'],group['posePreset'],group['motion'],d) and
         HASH.fullmatch(raw.get('sourceBindingHash','')) and type(raw.get('frameCount'))is int and
         2<=raw['frameCount']<=1000 and type(raw.get('frames'))is list and raw['frameCount']==len(raw['frames']))
   for i,frame in enumerate(raw['frames']):
    valid(type(frame)is dict and set(frame)=={'index','assetId','sha256','bytes','mimeType'} and
          type(frame['index'])is int and frame['index']==i and frame['mimeType']=='image/png' and
          type(frame['bytes'])is int and 0<frame['bytes']<=8*1024*1024 and
          type(frame['assetId'])is str and PNG.fullmatch(frame['assetId']) and frame['sha256']==frame['assetId'][:-4])
    slots[asset_root(group,'raw',d)+'raw-'+str(i)+'.png']={'assetId':frame['assetId'],'sha256':frame['sha256']}
 valid(seen=={p for p in documents if p.startswith(ITEM_ROOT)})
 return slots
