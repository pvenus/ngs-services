"""PDS-owned read-only Filex transport. Workers never receive its credentials or paths."""
import hashlib, http.cookiejar, json, os, re, stat, urllib.parse, urllib.request
from pathlib import Path
from .workflow_db_boundary import require_closed_snapshot

CONFIG=Path.home()/'Library/Application Support/NPCGen/pds-filex-source.json'
ORIGIN='http://127.0.0.1:5212'
PREFIX='published-files/binari/'
TTS_GUIDE_ID='category.add.0adcca8b3609488a9bb0c7caeb03a7d6'
TTS_GUIDE_ROOT='canonical-files/binari/concept/'
TTS_GUIDE_INDEX=TTS_GUIDE_ROOT+'meta/content.json'
TTS_GUIDE_BODY=TTS_GUIDE_ROOT+TTS_GUIDE_ID+'/content.md'
STORY_GUIDE_ID='category.add.1d5ca97eb9ef44f4a442631af787469b'
STORY_GUIDE_BODY=TTS_GUIDE_ROOT+STORY_GUIDE_ID+'/content.md'
CONCEPT_GUIDES_META={cid:TTS_GUIDE_ROOT+cid+'/metadata.json' for cid in (TTS_GUIDE_ID,STORY_GUIDE_ID)}

def concept_guide_marker(reader,index,cid):
 if '_sectionStorage' not in index:return index['_markdownSections'][cid]
 require(index['_sectionStorage']=='item-metadata' and '_markdownSections' not in index,'FILEX_CONCEPT_AUTHORITIES')
 row=json.loads(reader.get(TTS_GUIDE_ROOT+cid+'/metadata.json',64*1024))
 require(type(row)is dict and set(row)=={'id','title','mode','sha256','revision','savedAt','lastRequestId'} and row['id']==cid,
         'FILEX_CONCEPT_GUIDE_METADATA')
 return row
def reference_mapping(env=None):
    raw=(os.environ if env is None else env).get('NGS_CONCEPT_REFERENCE_TARGETS')
    if not raw:return {}
    mapping=json.loads(raw)
    roles=MASTER_CONCEPT_COPY_IDS
    require(type(mapping) is dict and set(mapping)==roles and
            all(type(v)is str and re.fullmatch(r'request[.]official[.][a-f0-9]{64}',v) for v in mapping.values()) and
            len(set(mapping.values()))==len(mapping),'FILEX_CONCEPT_REFERENCE_MAP')
    return mapping

def read_flat_concept_item(reader,cid,body_path=None,limit=24000):
    """Resolve a known guide by stable ID without a shared Concept catalog."""
    row=json.loads(reader.get(TTS_GUIDE_ROOT+cid+'/metadata.json',64*1024))
    require(type(row) is dict and set(row)=={'id','title','updatedAt','intent','officialRequestId','revision','markdownSha256'} and
            row['id']==cid and isinstance(row['title'],str) and bool(row['title'].strip()) and
            isinstance(row['intent'],str) and bool(row['intent'].strip()) and
            type(row['updatedAt']) is int and 0<=row['updatedAt']<2**53 and
            type(row['revision']) is int and 1<=row['revision']<2**53 and
            isinstance(row['officialRequestId'],str) and re.fullmatch(r'request[.]official[.][a-f0-9]{64}',row['officialRequestId']) and
            isinstance(row['markdownSha256'],str) and re.fullmatch(r'[a-f0-9]{64}',row['markdownSha256']),
            'FILEX_CONCEPT_ITEM_METADATA')
    raw=reader.get(body_path or TTS_GUIDE_ROOT+cid+'/content.md',limit)
    actual=hashlib.sha256(raw).hexdigest()
    text=raw.decode('utf-8')
    require(bool(text.strip()) and actual==row['markdownSha256'],'FILEX_CONCEPT_GUIDE_HASH_OR_BODY')
    return {'title':row['title'],'sha256':actual,'markdown':text,'updatedAt':row['updatedAt'],'revision':row['revision']}

def read_flat_concept_guide(reader,cid,body_path):
    data=read_flat_concept_item(reader,cid,body_path,12000)
    return {key:data[key] for key in ('sha256','markdown')}
DESIGN_CONCEPT_IDS=frozenset(('expression',
    'category.add.26710502f5713d99018b77a29384d5da',
    'category.add.4573d0a2e2c659fc0bba561ba5774ac8',
    'category.add.f32e8c81a6de299eb8dca2007545cdfc',
    'category.add.2cf78db06e4c4db6b3dfab058936fd7d',
    'category.add.4ba227a1a35a4d94b410143177e45571',
    'category.add.ab33d46cb2f60e8467b4a3a37db9ca3d',
    'category.add.22ea3e79a6d349534c5b92d939b34c30',
    'category.add.a0e8220bcf67b2be3252ecd122ec299b'))
STRUCTURED_CONCEPT_IDS=frozenset(('expression','world','character','experience','gameplay','governance','story','timeSpace'))
MASTER_CONCEPT_COPY_IDS=STRUCTURED_CONCEPT_IDS|DESIGN_CONCEPT_IDS|set(CONCEPT_GUIDES_META)|{
    'category.add.2f09359d691c17b6298a75e664efd15f',
    'category.add.4505e48c36767b11429c5d98bb118d45',
    'category.add.a8454431cabf4cd697bffcbe188a0564',
    'category.add.c2c86f2b54494a85b3eae8d0254360ee',
}
DESIGN_CONCEPT_FILES=frozenset(TTS_GUIDE_ROOT+cid+'/'+name for cid in DESIGN_CONCEPT_IDS
                               for name in ('metadata.json','content.md'))
STORY_NPC_ROOT='canonical-files/binari/npcs/'
STORY_NPC_INDEX=STORY_NPC_ROOT+'meta/content.json'
STORY_NPC_READ=re.compile(re.escape(STORY_NPC_ROOT)+r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}/(?:metadata\.json|planning/[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}(?:\.json|/content\.md))')

CINEMATIC_NPC_PORTRAIT=re.compile(re.escape(STORY_NPC_ROOT)+r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}/assets/portraits/(?:(?:representative|idle|combat)/portrait\.png|[a-z0-9][a-z0-9_-]{0,47}/image\.png)')

def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def require(value,error):
 if not value:raise ValueError(error)
def private_read(path):
 p=Path(path);require(p.is_absolute() and p.resolve()==p and not p.is_symlink(),'FILEX_CONFIG_PATH')
 with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW),'rb')as f:
  st=os.fstat(f.fileno());require(stat.S_ISREG(st.st_mode) and st.st_uid==os.getuid() and not st.st_mode&0o077,'FILEX_CONFIG_PRIVATE');return f.read()
class FilexRead:
 def __init__(self,config=None):
  c=config if config is not None else json.loads(private_read(CONFIG))
  require(c.get('schemaVersion')=='pds-filex-source.v1' and c.get('projectId')=='binari','FILEX_SOURCE_CONFIG')
  self.concept_targets=reference_mapping()
  self.origin=c['endpoint'].rstrip('/');self.prefix=c['sourcePrefix'].rstrip('/')+'/'
  # Existing owner-local credential provider only. Remote credentials require a separate binding.
  require(self.origin==ORIGIN and c.get('credentialProvider')=='local-first-run','FILEX_CREDENTIAL_DESTINATION')
  require(self.prefix.startswith('Files://') and '..'not in self.prefix.split('/'),'FILEX_SOURCE_PREFIX')
  class NoRedirect(urllib.request.HTTPRedirectHandler):
   def redirect_request(self,*args,**kwargs):raise ValueError('FILEX_REDIRECT_DENIED')
  self.jar=http.cookiejar.CookieJar();self.token=None
  self.op=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(self.jar),NoRedirect())
 def call(self,method,path,body=None,limit=None):
  require_closed_snapshot()
  headers={'Origin':self.origin}
  if body is not None:headers['Content-Type']='application/json'
  if self.token:headers['Authorization']='Bearer '+self.token
  with self.op.open(urllib.request.Request(self.origin+path,data=body,headers=headers,method=method),timeout=30)as r:
   require(r.status==200,'FILEX_READ_FAILED');raw=r.read() if limit is None else r.read(limit+1)
  if limit is not None:require(len(raw)<=limit,'FILEX_SIZE_MISMATCH')
  return raw
 def __enter__(self):
  raw=private_read(Path.home()/'Workspaces/Filex/data/app/.first-run.txt').decode()
  email=re.search(r'^Email:\s+(.+)$',raw,re.M);password=re.search(r'^Password:\s+(.+)$',raw,re.M)
  require(email is not None and password is not None,'FILEX_EXISTING_CREDENTIALS_REQUIRED')
  result=json.loads(self.call('POST','/api/auth/login',canonical({'email':email.group(1).strip(),'password':password.group(1).strip()})))
  self.token=result.get('token');require(isinstance(self.token,str)and bool(self.token),'FILEX_LOGIN_FAILED');return self
 def __exit__(self,*args):
  try:
   if self.token:self.call('POST','/api/auth/logout',b'{}')
  finally:self.token=None;self.jar.clear()
 def get(self,key,limit=None):
  nested_story=re.fullmatch(r'canonical-files/binari/stories/(?:[.]story-parents/request[.]official[.][a-f0-9]{64}[.]json|request[.]official[.][a-f0-9]{64}/(?:story[.]md|overview/(?:metadata[.]json|story[.]md)|chapters/request[.]official[.][a-f0-9]{64}/(?:metadata[.]json|chapter[.]md)|dialogues/request[.]official[.][a-f0-9]{64}/(?:metadata[.]json|dialogue[.]md)))',key)
  direction_asset=re.fullmatch(r'canonical-files/binari/stories/request[.]official[.][a-f0-9]{64}/directions/request[.]official[.][a-f0-9]{64}/(?:metadata[.]json|source[.]png)',key)
  require(nested_story or direction_asset or (key in (TTS_GUIDE_INDEX,TTS_GUIDE_BODY,STORY_GUIDE_BODY,STORY_NPC_INDEX) or key in DESIGN_CONCEPT_FILES or key in {TTS_GUIDE_ROOT+target+'/'+name for target in getattr(self,'concept_targets',{}).values() for name in ('metadata.json','content.md')} or key in CONCEPT_GUIDES_META.values() or STORY_NPC_READ.fullmatch(key) or CINEMATIC_NPC_PORTRAIT.fullmatch(key) or key.startswith((PREFIX,'canonical-files/binari/knowledge/')) or re.fullmatch(r'canonical-files/binari/(?:(?:cinematics/actors|stories)/request\.official\.[a-f0-9]{64}/metadata\.json|tts/request\.official\.[a-f0-9]{64}/(?:metadata\.json|audio\.wav))',key)) and all(re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]*',p) and p not in ('.','..') for p in key.split('/')),'FILEX_READ_KEY')
  try:return self.call('GET','/api/files/manager?'+urllib.parse.urlencode({'action':'download','path':self.prefix+key}),limit=limit)
  except urllib.error.HTTPError as exc:
   if exc.code==404:raise FileNotFoundError(key) from exc
   raise
