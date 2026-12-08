"""Authenticated HTTP-only bridge to the Filex-side single-current-file service."""
import base64,hashlib,json,urllib.parse,urllib.request,urllib.error
from http.client import HTTPException
from pathlib import Path
from .workflow_db_boundary import require_closed_snapshot
from .workflow_save_reservation import require_filex_publish_handoff
from .workflow_framework import require_registered_artifact_writer
from .filex_read import private_read,canonical,require
from .filex_writer_binding import scoped_path
CONFIG=Path.home()/'Library/Application Support/NPCGen/pds-filex-cas.json'
class AudioPrewriteRejected(ValueError):pass
class SpriteFilexRefusal(ValueError):pass
SPRITE_PUBLISH='/v1/workflow/npc-spritesheet/publish'
SPRITE_REFUSALS={
 (400,'INVALID_REQUEST'):'WORKFLOW_SPRITESHEET_ARTIFACT_INVALID',
 (403,'DENIED'):'WORKFLOW_SPRITESHEET_FILEX_DENIED',
 (404,'NOT_FOUND'):'WORKFLOW_SPRITESHEET_FILEX_NOT_FOUND',
 (409,'CONFLICT'):'WORKFLOW_SPRITESHEET_FILEX_CONFLICT',
 (503,'FILEX_WRITE_BUSY'):'WORKFLOW_SPRITESHEET_FILEX_BUSY',
}
class PresetPrewriteRejected(ValueError):pass
class PinnedDeleteRejected(ValueError):pass
class PortraitPrewriteBusy(ValueError):pass
PORTRAIT_LOCK_ROUTES=frozenset(
    ("/v1/workflow/npc-portrait-add","/v1/workflow/npc-portrait-production",
     "/v1/workflow/npc-portrait-add/read","/v1/workflow/npc-portrait-production/read"))

class FilexCASTransport:
 def __init__(self,config=None):
  try:c=config if config is not None else json.loads(private_read(CONFIG))
  except FileNotFoundError:raise ValueError('KNOWLEDGE_ATOMIC_CAS_TRANSPORT_REQUIRED')from None
  require(c.get('schemaVersion')=='pds-filex-cas.v1'and c.get('projectId')=='binari'and c.get('enabled')is True,'FILEX_CAS_CONFIG_INVALID')
  self.writer_scope=c.get('writerScope')
  self.endpoint=c['endpoint'].rstrip('/');u=urllib.parse.urlsplit(self.endpoint)
  require(u.scheme in ('http','https')and bool(u.hostname)and not u.username and not u.password and not u.path and not u.query and not u.fragment,'FILEX_CAS_ENDPOINT_INVALID')
  require(u.hostname in ('127.0.0.1','localhost','::1')or u.scheme=='https','FILEX_CAS_TLS_REQUIRED')
  self.token=private_read(c['tokenFile']).decode().strip();require(bool(self.token),'FILEX_CAS_TOKEN_REQUIRED')
  class NoRedirect(urllib.request.HTTPRedirectHandler):
   def redirect_request(self,*args,**kwargs):raise ValueError('FILEX_CAS_REDIRECT_DENIED')
  self.op=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
 def __enter__(self):return self
 def __exit__(self,*args):self.token=None
 def request_url(self,path):return self.endpoint+(scoped_path(self.writer_scope,path) if self.writer_scope else path)
 def call(self,method,path,body=None,missing=False,*,timeout=60):
  require_closed_snapshot()
  require_filex_publish_handoff(method,path)
  require_registered_artifact_writer(method,path)
  headers={'Authorization':'Bearer '+self.token,'Content-Type':'application/json'}
  try:
   with self.op.open(urllib.request.Request(self.request_url(path),data=canonical(body)if body is not None else None,method=method,headers=headers),timeout=timeout)as r:
    require(r.status==200,'FILEX_CAS_HTTP_ERROR');asset_read=method=='GET'and path.startswith('/v1/asset?')
    limit=24*1024*1024 if method=='POST' and path in ('/v1/workflow/props/asset','/v1/workflow/cinematics-background/asset','/v1/workflow/cinematics-sequence/upscale-input','/v1/workflow/background-layers/source','/v1/workflow/assembly-props/source','/v1/workflow/assembly-props/reference') else 16*1024*1024
    raw=r.read()if asset_read else r.read(limit+1)
  except urllib.error.HTTPError as e:
   if method=='POST' and path in (SPRITE_PUBLISH,'/v1/workflow/npc-spritesheet/upscale-source','/v1/workflow/npc-spritesheet/upscale-asset','/v1/workflow/npc-spritesheet/upscale-publish','/v1/workflow/npc-spritesheet/upscale-result'):
    try:
     problem=json.loads(e.read(513))
     key=problem.get('error') if type(problem) is dict and set(problem)=={'error'} else None
     code=SPRITE_REFUSALS.get((e.code,key)) if isinstance(key,str) else None
    except (ValueError,OSError,HTTPException):code=None
    if code:raise SpriteFilexRefusal(code) from None
   if missing and e.code==404:return None
   if e.code==422 and method=='POST' and path in ('/v1/workflow/audio-effect','/v1/workflow/audio-tts/voice','/v1/workflow/audio','/v1/workflow/audio/read','/v1/workflow/audio-import',
          '/v1/workflow/audio-separate','/v1/workflow/audio-separate/read','/v1/workflow/audio-separate/asset'):
    try:failure=json.loads(e.read(4097))
    except (ValueError,OSError):failure=None
    if failure=={'error':'WORKFLOW_AUDIO_REJECTED_BEFORE_WRITE'}:raise AudioPrewriteRejected()from None
   if e.code==409 and method=='POST' and path=='/v1/workflow/preset':
    try:failure=json.loads(e.read(513))
    except (ValueError,OSError,HTTPException):failure=None
    if failure=={'error':'WORKFLOW_PRESET_REJECTED_BEFORE_WRITE'}:raise PresetPrewriteRejected('FILEX_PRESET_SNAPSHOT_CHANGED')from None
   if e.code==409 and method=='POST' and path=='/v1/storage/delete-target':
    try:failure=json.loads(e.read(513))
    except (ValueError,OSError,HTTPException):failure=None
    if failure=={'error':'PINNED_DELETE_REJECTED_BEFORE_MOVE'}:raise PinnedDeleteRejected()from None
   if e.code==503 and method=='POST' and path in PORTRAIT_LOCK_ROUTES:
    try:failure=json.loads(e.read(512))
    except (ValueError,OSError,HTTPException):failure=None
    if failure=={'error':'FILEX_WRITE_BUSY'}:raise PortraitPrewriteBusy('FILEX_WRITE_BUSY') from None
   if e.code==503 and (path.split('?',1)[0] in ('/v1/workflow/preset','/v1/workflow/plan-current','/v1/workflow/plan-idle',
            '/v1/workflow/plan-representative','/v1/workflow/portrait-representative',
            '/v1/workflow/portrait-idle-reference','/v1/workflow/portrait-direction',
            '/v1/workflow/portrait-combat-reference','/v1/workflow/portrait-combat-direction',
            '/v1/snapshot','/v1/capabilities','/v1/generation','/v1/asset') or path.startswith(('/v1/generation/','/v1/requests/'))):
    try:failure=json.loads(e.read(512))
    except (ValueError,OSError,HTTPException):failure=None
    for code in ('FILEX_WRITE_BUSY','STORAGE_FAILURE'):
     if failure=={'error':code}:raise ValueError(code) from None
   if e.code==409:raise ValueError('KNOWLEDGE_SOURCE_CHANGED')from None
   raise ValueError('FILEX_CAS_HTTP_'+str(e.code))from None
  require(asset_read or len(raw)<=limit,'FILEX_CAS_RESPONSE_LIMIT');return json.loads(raw)
 def audio_separate_asset(self,path,binding,*,maximum):
  require_closed_snapshot()
  require(path=='/v1/workflow/audio-separate/asset','FILEX_AUDIO_ASSET_ROUTE')
  headers={'Authorization':'Bearer '+self.token,'Content-Type':'application/json'}
  req=urllib.request.Request(self.request_url(path),data=canonical({'binding':binding}),method='POST',headers=headers)
  try:
   with self.op.open(req,timeout=15) as r:
    length=r.headers.get_all('Content-Length')
    require(r.status==200 and r.headers.get_all('Content-Type')==['audio/wav']
            and length is not None and len(length)==1 and length[0].isascii() and length[0].isdecimal()
            and len(length[0])<=9 and 44<=int(length[0])<=maximum,'FILEX_AUDIO_ASSET_HEADERS')
    size=int(length[0]); raw=r.read(size+1)
  except urllib.error.HTTPError as exc:
   with exc:
    if exc.code==422:
     try:problem=json.loads(exc.read(4097))
     except (ValueError,OSError):problem=None
     if problem=={'error':'WORKFLOW_AUDIO_REJECTED_BEFORE_WRITE'}:raise AudioPrewriteRejected()from None
    raise ValueError('FILEX_AUDIO_ASSET_HTTP_'+str(exc.code))from None
  except HTTPException as exc:raise OSError('FILEX_AUDIO_ASSET_TRANSFER') from exc
  require(len(raw)==size and hashlib.sha256(raw).hexdigest()==binding['sourceSha256'],'FILEX_AUDIO_ASSET_HASH')
  return raw
 def capabilities(self):return self.call('GET','/v1/capabilities')
 def snapshot(self):return self.call('GET','/v1/snapshot')
 def receipt(self,request_id):return self.call('GET','/v1/requests/'+urllib.parse.quote(request_id,safe=''),missing=True)
 def compare_and_swap(self,key,expected,body,*,request_id,input_hash,expected_source_version):
  return self.call('POST','/v1/cas',{'key':key,'expectedBase64':base64.b64encode(expected).decode()if expected is not None else None,'base64':base64.b64encode(body).decode(),'requestId':request_id,'inputHash':input_hash,'expectedSourceVersion':expected_source_version})
