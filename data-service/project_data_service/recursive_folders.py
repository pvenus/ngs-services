"""Read-only active canonical tree comparison. Not a filesystem snapshot."""
import hashlib
import json
from collections import OrderedDict,deque
from contextlib import contextmanager
from datetime import datetime, timezone
import os
import re
import stat
from threading import Condition,Lock
from time import monotonic_ns
from uuid import uuid4
from urllib.parse import parse_qs

from .project_folders import DIR_FLAGS,FILE_FLAGS,FolderError,PROJECT,SHA,HEADER_NAMES,PROJECT_JSON_LIMIT,validate_project_header,validate_project_icon

PREFIX='/v1/folders'
MAX_ENTRIES=32768
MAX_DIRS=8192
MAX_BODY=16*1024*1024
# MCP uses interoperable exact JSON integers, not a product-level size cap.
MAX_TRANSFER_INTEGER=2**53-1
# The legacy HTTP whole-file route materializes its response in memory.
MAX_LEGACY_BUFFERED_FILE=64*1024*1024
MAX_PATH_BYTES=4096
CHUNK=1024*1024
_HASH_CACHE=OrderedDict()
_HASH_LOCK=Lock()
_HASH_MAX=256


def _bad(status=409,code='FOLDER_SOURCE_CHANGED'):
    raise FolderError(status,code)


def _parts(path,*,empty=False):
    if path=='' and empty:return ()
    if type(path) is not str:_bad(400,'FOLDER_PATH_INVALID')
    parts=tuple(path.split('/'))
    try:
        good=(len(path.encode('utf-8'))<=MAX_PATH_BYTES and len(parts)<=64
              and all(p and not p.startswith('.') and len(p.encode('utf-8'))<=255
                      and not re.search(r'[\\\x00-\x1F\x7F]',p) for p in parts))
    except UnicodeError:good=False
    if not good:_bad(400,'FOLDER_PATH_INVALID')
    return parts


def _log_capacity(event,**fields):
    # Only contention events are logged. A broken log stream must not change the read result.
    try:print(json.dumps({'event':event,'at':datetime.now(timezone.utc).isoformat(timespec='milliseconds'),**fields},separators=(',',':')),flush=True)
    except (OSError,ValueError):pass


_READ_WAIT_SECONDS=5.0


class _FolderCapacity:
    def __init__(self,name,limit,*,wait_seconds=_READ_WAIT_SECONDS):
        self.name=name
        self.limit=limit
        self.wait_seconds=wait_seconds
        self.condition=Condition()
        self.active={}
        self.waiting=deque()

    def _holders(self,now,*,mark=False):
        out=[]
        for holder in self.active.values():
            if mark:holder['contended']=True
            out.append({**holder['request'],'heldMs':(now-holder['started'])//1_000_000})
        return out

    @contextmanager
    def hold(self,operation,scope):
        # JSON-RPC IDs are client-local; never log paths below the scope,
        # hashes, file contents, or arbitrary caller metadata.
        try:
            _parts(scope,empty=True)
        except FolderError:
            scope='<invalid>'
        if len(scope)>256:scope=scope[:253]+'...'
        request_id=uuid4().hex
        request={'requestId':request_id,'operation':operation,'scope':scope}
        headers={'pool':self.name,'limit':self.limit,'request':request}
        began=monotonic_ns()
        with self.condition:
            waiting=bool(self.waiting) or len(self.active)>=self.limit
            if waiting:
                self.waiting.append(request_id)
                initial=self._holders(monotonic_ns(),mark=True)
            else:self.active[request_id]={'request':request,'started':began,'contended':False}
        if waiting:
            _log_capacity('pds_folder_wait',**headers,holders=initial,waitBudgetMs=round(self.wait_seconds*1000))
            deadline=began+round(self.wait_seconds*1_000_000_000)
            acquired=False
            with self.condition:
                try:
                    while True:
                        now=monotonic_ns()
                        if now>=deadline:
                            final=self._holders(now,mark=True)
                            break
                        if self.waiting[0]==request_id and len(self.active)<self.limit:
                            self.active[request_id]={'request':request,'started':now,'contended':False}
                            acquired=True
                            break
                        self.condition.wait((deadline-now)/1_000_000_000)
                finally:
                    self.waiting.remove(request_id)
                    self.condition.notify_all()
            waited=(now-began)//1_000_000
            if not acquired:
                _log_capacity('pds_folder_busy',**headers,holders=final,waitedMs=waited)
                _bad(503,'FOLDER_WAIT_TIMEOUT')
            _log_capacity('pds_folder_wait_acquired',**headers,waitedMs=waited)
        try:yield
        finally:
            with self.condition:
                holder=self.active.pop(request_id)
                held_ms=(monotonic_ns()-holder['started'])//1_000_000
                self.condition.notify_all()
            if holder['contended']:
                _log_capacity('pds_folder_busy_holder_released',pool=self.name,request=request,heldMs=held_ms)


# Classify by the requested root, not by the caller or project identity.
# Replica calls cover the project root; narrow operations have bounded capacity
# that cannot be occupied by a root traversal or its file transfers.
_ROOT_COMPARE=_FolderCapacity('compare-root',1)
_SCOPED_COMPARE=_FolderCapacity('compare-scoped',4)
_ROOT_FETCH=_FolderCapacity('fetch-root',2)
_SCOPED_FETCH=_FolderCapacity('fetch-scoped',6)


def _root_scope(parts):
    return len(parts)<=1


def fetch_capacity(scope):
    return _ROOT_FETCH if _root_scope(_parts(scope,empty=True)) else _SCOPED_FETCH


@contextmanager
def _under(root,parts):
    fd=os.dup(root)
    try:
        device=os.fstat(root).st_dev
        for p in parts:
            child=os.open(p,DIR_FLAGS,dir_fd=fd)
            os.close(fd);fd=child
            if os.fstat(fd).st_dev!=device:_bad(409,'FOLDER_SOURCE_UNSAFE')
        yield fd
    finally:os.close(fd)


def _stat(s):
    return (s.st_dev,s.st_ino,s.st_mode,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_nlink)


def _cached(pin,sha=None):
    with _HASH_LOCK:
        if sha is None:
            found=_HASH_CACHE.get(pin)
            if found is not None:_HASH_CACHE.move_to_end(pin)
            return found
        _HASH_CACHE[pin]=sha
        _HASH_CACHE.move_to_end(pin)
        if len(_HASH_CACHE)>_HASH_MAX:_HASH_CACHE.popitem(last=False)


def _read(fd,name,initial,*,keep=False,window=None,png=False,allow_cache=True):
    with os.fdopen(os.open(name,FILE_FLAGS,dir_fd=fd),'rb')as stream:
        before=os.fstat(stream.fileno())
        if _stat(before)!=_stat(initial):_bad()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or before.st_dev!=os.fstat(fd).st_dev:
            _bad(409,'FOLDER_SOURCE_UNSAFE')
        pin=_stat(before)
        if not 0<=before.st_size<=MAX_TRANSFER_INTEGER:_bad(409,'FOLDER_FILE_LIMIT')
        if keep and window is None and before.st_size>MAX_LEGACY_BUFFERED_FILE:
            _bad(409,'FOLDER_FILE_LIMIT')
        # Reuse only a fully read SHA for the exact inode, device, size,
        # timestamps and link count, with the same pre/post FD and path checks.
        # Large-file chunking does not re-read all previous bytes one MiB at a time.
        use_cache=allow_cache and (png or before.st_size>MAX_LEGACY_BUFFERED_FILE) and (not keep or window is not None)
        # A generic file SHA is never evidence that those bytes passed PNG validation.
        cache_key=('png',pin) if png else pin
        digest=_cached(cache_key) if use_cache else None
        raw=bytearray() if keep else None
        if digest is None:
            sha=hashlib.sha256();total=0
            def load(size):
                nonlocal total
                data=stream.read(size)
                start=total
                total+=len(data)
                if total>before.st_size:_bad()
                sha.update(data)
                if raw is not None:
                    if window is None:raw.extend(data)
                    else:
                        lo,hi=max(window[0],start),min(window[1],total)
                        if lo<hi:raw.extend(memoryview(data)[lo-start:hi-start])
                return data
            if png:validate_project_icon(load,before.st_size)
            else:
                while load(CHUNK):pass
            if total!=before.st_size:_bad()
            digest=sha.hexdigest()
        elif raw is not None:
            stream.seek(window[0])
            length=min(window[1],before.st_size)-window[0]
            raw.extend(stream.read(length))
            if len(raw)!=length:_bad()
        if (_stat(os.fstat(stream.fileno()))!=pin
                or _stat(os.stat(name,dir_fd=fd,follow_symlinks=False))!=pin):_bad()
        if use_cache:_cached(cache_key,digest)
    return digest,raw


def _header(parts):
    if (len(parts)==3 and parts[1] in ('projectMeta','info') and PROJECT.fullmatch(parts[0])
            and parts[2] in HEADER_NAMES):
        return parts[2]
    return None


def _read_header(fd,name,item,*,keep=False,window=None):
    if name=='icon.png':
        if not item.st_size:_bad(409,'PROJECT_FILE_UNSAFE')
        return _read(fd,name,item,keep=keep,window=window,png=True)
    if not 0<item.st_size<=PROJECT_JSON_LIMIT:_bad(409,'PROJECT_FILE_UNSAFE')
    sha,raw=_read(fd,name,item,keep=True)
    validate_project_header(name,raw)
    return sha,(raw if window is None else raw[window[0]:window[1]]) if keep else None


def _inventory(fd,*,hash_files,scope_parts,root_only=False,allow_cache=True,allowed_root=None,select=None):
    meta={};hashes={};path_bytes=files=dirs=0
    def walk(folder,base=()):
        nonlocal path_bytes,files,dirs
        dirs+=1
        if dirs>MAX_DIRS:_bad(409,'FOLDER_TREE_LIMIT')
        parent=os.fstat(folder);meta[base]=_stat(parent)
        for name in sorted(os.listdir(folder)):
            if name.startswith('.') or not base and allowed_root is not None and not allowed_root(name):continue
            path=base+(name,);key='/'.join(path)
            try:_parts(key)
            except FolderError:_bad(409,'FOLDER_SOURCE_UNSAFE')
            path_bytes+=len(key.encode('utf-8'))
            if path_bytes>8*1024*1024 or len(path)+len(scope_parts)>64:
                _bad(409,'FOLDER_TREE_LIMIT')
            item=os.stat(name,dir_fd=folder,follow_symlinks=False)
            if select is not None and not select(path, stat.S_ISDIR(item.st_mode)):continue
            if root_only and stat.S_ISDIR(item.st_mode):continue
            if item.st_dev!=parent.st_dev:_bad(409,'FOLDER_SOURCE_UNSAFE')
            if stat.S_ISDIR(item.st_mode):
                with _under(folder,(name,))as child:
                    if _stat(os.fstat(child))!=_stat(item):_bad()
                    walk(child,path)
                if _stat(os.stat(name,dir_fd=folder,follow_symlinks=False))!=_stat(item):_bad()
            elif stat.S_ISREG(item.st_mode) and item.st_nlink==1 and 0<=item.st_size<=MAX_TRANSFER_INTEGER:
                files+=1
                if files>MAX_ENTRIES:_bad(409,'FOLDER_TREE_LIMIT')
                meta[path]=_stat(item)
                if hash_files:
                    digest=_read_header(folder,name,item)[0] if _header(scope_parts+path) else _read(folder,name,item,allow_cache=allow_cache)[0]
                    hashes[path]=(digest,item.st_size)
            else:_bad(409,'FOLDER_SOURCE_UNSAFE')
        if _stat(os.fstat(folder))!=_stat(parent):_bad()
    walk(fd)
    return meta,hashes


_PRODUCTION_ROOTS=('titles','actors','assemblies')
_DIRECT_CATALOGS=('concept','npcs','ui-assets',*_PRODUCTION_ROOTS)
_MOTION='motion-presets'
_SCOPED_CATALOGS=(*_DIRECT_CATALOGS,_MOTION)
_CINEMATIC='cinematics'
_CINEMATIC_DIRECT=(_CINEMATIC,'@root')
_BACKGROUND=(_CINEMATIC,'background-archive')
_BACKGROUND_DIRECT=(*_BACKGROUND,'@root')
_DIRECT_ALIASES=(_CINEMATIC_DIRECT,_BACKGROUND_DIRECT)
_CINEMATIC_GROUPS=('map-start','character-designs','assembly-props','background-archive','maps','meta','scene-index','sources','results','sequences','stories')
_UI_GROUPS=()
_LAYERS='background-layers'
_ASSEMBLY_PROPS='assembly-props'
_CINEMATIC_ITEMS={'maps':'map',_LAYERS:'background-layer',_ASSEMBLY_PROPS:'assembly-prop'}
_PROP_ITEM=re.compile(r'prop\.assembly\.[a-f0-9]{64}')
_LAYER_ITEM=re.compile(r'background\.layers\.[a-f0-9]{64}')
_OFFICIAL_ITEM=re.compile(r'request\.official\.[a-f0-9]{64}')
_ITEM=re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}')
_OPTIONAL_CATALOGS={('maps',),('scenes',),('stories',),('character-plans',),('prop-documents',),('motion-presets',),('cinematics',),('ui-assets',),*((group,) for group in _PRODUCTION_ROOTS),('props',),('bgm',),('effect',),('tts',),_BACKGROUND,(_LAYERS,),*((_CINEMATIC,group) for group in _CINEMATIC_ITEMS)}

def _valid_folder(scope):
    if len(scope)<=1:return True
    if scope in _DIRECT_ALIASES:return True
    if scope[:2]==_BACKGROUND and len(scope)==3:return scope[2] in ('meta','sequences') or SHA.fullmatch(scope[2]) is not None
    if len(scope)==3 and scope[0]==_CINEMATIC and scope[1] in _CINEMATIC_ITEMS:
        return scope[2]=='meta' or ({_ASSEMBLY_PROPS:_PROP_ITEM}.get(scope[1],_OFFICIAL_ITEM)).fullmatch(scope[2]) is not None
    if scope[0]=='scenes':return len(scope)==2 and SHA.fullmatch(scope[1]) is not None
    if scope[0]==_LAYERS:return len(scope)==2 and (scope[1]=='meta' or _LAYER_ITEM.fullmatch(scope[1]) is not None)
    if scope[0]=='maps':
        return len(scope)==2 and (scope[1] in ('meta','start-map-workspace') or _OFFICIAL_ITEM.fullmatch(scope[1]) is not None)
    if len(scope)==2:
        return (scope[0]=='stories' or scope[0] in ('character-plans','prop-documents') and _OFFICIAL_ITEM.fullmatch(scope[1]) is not None or scope[0] in (*_SCOPED_CATALOGS,'props','bgm','tts','effect') and _ITEM.fullmatch(scope[1]) is not None or
                scope[0]==_CINEMATIC and scope[1] in _CINEMATIC_GROUPS or
                scope[0]=='ui' and scope[1] in _UI_GROUPS)
    return (len(scope)==3 and (scope[:2]==(_CINEMATIC,'scenes') or
            scope[0]=='ui' and scope[1] in _UI_GROUPS) and _ITEM.fullmatch(scope[2]) is not None)


def _catalog_marker(domain):
    # Legacy whole-folder deployments have no published index yet. Do not
    # silently treat an unsafe meta entry as absence.
    try:
        with _under(domain,('meta',)) as meta:
            at=os.stat('content.json',dir_fd=meta,follow_symlinks=False)
    except FileNotFoundError:return None
    if not stat.S_ISREG(at.st_mode) or at.st_nlink!=1:_bad(409,'FOLDER_SOURCE_UNSAFE')
    return _stat(at)


def _checkpoint(folders,root,paths):
    # Raw mounted-tree readers do not hold a Filex writer lock. Refuse an
    # in-doubt domain move, and detect a catalog incarnation change between
    # the raw operation's two checkpoints. Unrelated scopes are unaffected.
    out=[]
    for scope,journal in getattr(folders,'read_checkpoints',()):
        common=min(len(scope),len(paths))
        scene_sibling=scope[-1]==_CINEMATIC and paths[:len(scope)]==scope[:-1]+('scenes',)
        if not scene_sibling and scope[:common]!=paths[:common]:continue
        try:
            with _under(root,scope) as domain:
                if scope[-1]==_MOTION:
                    journals=(journal,'.batch.json') # fence before and after cutover
                elif scope[-1]==_CINEMATIC:journals=(journal,'.background-tx.json')
                else:journals=(journal,) if journal is not None else ()
                for item in journals:
                    try:os.stat(item,dir_fd=domain,follow_symlinks=False)
                    except FileNotFoundError:pass
                    else:_bad(409,'FOLDER_DOMAIN_COMMIT_IN_PROGRESS')
                if scope[1:] in _OPTIONAL_CATALOGS or scope[1:]==('concept',):
                    out.append((_stat(os.fstat(domain)),_catalog_marker(domain)))
                    continue
                if scope[-1] in _DIRECT_CATALOGS:
                    with _under(domain,('meta',)) as catalog:
                        current=os.stat('content.json',dir_fd=catalog,follow_symlinks=False)
                else:
                    current=os.stat('metadata.json',dir_fd=domain,follow_symlinks=False)
                if not stat.S_ISREG(current.st_mode) or current.st_nlink!=1:_bad(409,'FOLDER_SOURCE_UNSAFE')
                out.append((_stat(os.fstat(domain)),_stat(current)))
        except FileNotFoundError:
            if scope[1:] in _OPTIONAL_CATALOGS and len(paths)<=len(scope):out.append(None)
            else:_bad(409,'FOLDER_DOMAIN_CATALOG_UNAVAILABLE')
    return tuple(out)


def _verify_root(folders,root):
    with folders._root() as current:
        a,b=os.fstat(root),os.fstat(current)
        if (a.st_dev,a.st_ino)!=(b.st_dev,b.st_ino):_bad()


def _verify_project_device(root,project):
    if os.fstat(project).st_dev!=os.fstat(root).st_dev:_bad(409,'FOLDER_SOURCE_UNSAFE')


def _child_dirs(parent,device,allowed=None):
    values=[]
    before=_stat(os.fstat(parent))
    for child in sorted(os.listdir(parent)):
        if child.startswith('.') or allowed is not None and child not in allowed:continue
        entry=os.stat(child,dir_fd=parent,follow_symlinks=False)
        if not stat.S_ISDIR(entry.st_mode):continue
        if entry.st_dev!=device or not _ITEM.fullmatch(child):_bad(409,'FOLDER_SOURCE_UNSAFE')
        values.append(child)
    if before!=_stat(os.fstat(parent)):_bad()
    return values


def _cinematic_item_ids(domain,group):
    try:
        with _under(domain,('meta',)) as meta:
            info=os.stat('content.json',dir_fd=meta,follow_symlinks=False)
            if not 0<info.st_size<=1024*1024:_bad(409,'FOLDER_SOURCE_UNSAFE')
            _,raw=_read(meta,'content.json',info,keep=True)
    except FileNotFoundError:return None
    try:value=json.loads(raw)
    except (ValueError,UnicodeError):_bad(409,'FOLDER_SOURCE_UNSAFE')
    if group in (_LAYERS,_ASSEMBLY_PROPS):
        # Filex owns the layer catalog format and ordering. Discovery only
        # derives bounded, safe, unique folder IDs from its published index.
        if type(value) is not dict or type(value.get('itemIds')) is not list:
            _bad(409,'FOLDER_SOURCE_UNSAFE')
        ids=value['itemIds']
        if (len(ids)>MAX_DIRS or
            any(type(item_id) is not str or not (_LAYER_ITEM if group==_LAYERS else _PROP_ITEM).fullmatch(item_id) for item_id in ids) or
            len(set(ids))!=len(ids)):
            _bad(409,'FOLDER_SOURCE_UNSAFE')
        # Confirm membership, not the shape or semantics of domain metadata.
        entries=value.get('entries')
        if type(entries) is not dict or len(entries)!=len(ids) or any(item_id not in entries for item_id in ids):
            _bad(409,'FOLDER_SOURCE_UNSAFE')
        return ids
    label='assembly' if group=='assemblies' else _CINEMATIC_ITEMS[group]
    if (type(value)is not dict or set(value)!={'schemaVersion','itemIds','entries'} or
        value['schemaVersion']!=f'ngs.{label}-folder-catalog.v1' or
        type(value['itemIds'])is not list or type(value['entries'])is not dict or
        value['itemIds']!=sorted(value['entries']) or len(value['itemIds'])>MAX_DIRS or
        not all(_OFFICIAL_ITEM.fullmatch(oid) and type(entry)is dict and set(entry)=={'revision','sha256'} and
                type(entry['revision'])is int and 1<=entry['revision']<=MAX_TRANSFER_INTEGER and
                type(entry['sha256'])is str and SHA.fullmatch(entry['sha256']) for oid,entry in value['entries'].items())):
        _bad(409,'FOLDER_SOURCE_UNSAFE')
    return value['itemIds']


def _discover_new_catalogs(folders,root,project,project_path,name,device,*,asset_scopes=False,cinematic_item_scopes=False,actor_scopes=False,background_layer_scopes=False,prop_assembly_scopes=False,map_start_scopes=False):
    if name=='props':
        paths=project_path+(name,)
        check=_checkpoint(folders,root,paths)
        with _under(project,(name,)) as prop:
            marker=_catalog_marker(prop)
            if marker is None:return []
            children=[name+'/'+child for child in _child_dirs(prop,device)]
            if marker!=_catalog_marker(prop) or check!=_checkpoint(folders,root,paths):_bad()
            return children
    if name==_CINEMATIC:
        check=_checkpoint(folders,root,project_path+(name,))
        with _under(project,(name,)) as cinema:
            marker=_catalog_marker(cinema)
            if marker is None:return []
            groups=_CINEMATIC_GROUPS if actor_scopes else tuple(g for g in _CINEMATIC_GROUPS if g not in ('actors','character-designs'))
            children=[name+'/'+child for child in _child_dirs(cinema,device,groups)
                      if (child!=_ASSEMBLY_PROPS or cinematic_item_scopes and prop_assembly_scopes)
                      and (child!='map-start' or cinematic_item_scopes and map_start_scopes)]
            try:
                with _under(cinema,('scenes',)) as scenes:
                    children.extend(name+'/scenes/'+child for child in _child_dirs(scenes,device))
            except FileNotFoundError:pass
            if asset_scopes and name+'/background-archive' in children:
                with _under(cinema,('background-archive',)) as backgrounds:
                    marker_bg=_catalog_marker(backgrounds)
                    if marker_bg is not None:
                        children.extend('/'.join((*_BACKGROUND,child)) for child in _child_dirs(backgrounds,device)
                                        if child in ('meta','sequences') or SHA.fullmatch(child))
                        children.append('/'.join(_BACKGROUND_DIRECT))
                    if marker_bg!=_catalog_marker(backgrounds):_bad()
            if cinematic_item_scopes:
                for group in _CINEMATIC_ITEMS:
                    if name+'/'+group not in children:continue
                    paths=project_path+(name,group)
                    group_check=_checkpoint(folders,root,paths)
                    with _under(cinema,(group,)) as items:
                        group_marker=_catalog_marker(items)
                        if group_marker is not None:
                            ids=_cinematic_item_ids(items,group)
                            if ids is None:_bad()
                            children.extend('/'.join((name,group,item)) for item in (*ids,'meta'))
                        if group_marker!=_catalog_marker(items) or group_check!=_checkpoint(folders,root,paths):_bad()
            if marker!=_catalog_marker(cinema) or check!=_checkpoint(folders,root,project_path+(name,)):_bad()
        return children+['/'.join(_CINEMATIC_DIRECT)]
    children=[]
    with _under(project,('ui',)) as ui:
        groups=_child_dirs(ui,device,_UI_GROUPS)
        for group in groups:
            paths=project_path+('ui',group)
            state=_checkpoint(folders,root,paths)
            with _under(ui,(group,)) as cur:
                marker=_catalog_marker(cur)
                if marker is None:continue
                children.extend('ui/'+group+'/'+item for item in _child_dirs(cur,device))
                if marker!=_catalog_marker(cur) or state!=_checkpoint(folders,root,paths):_bad()
    return ['ui/'+g for g in groups]+children if children else []


def sync_folders(folders,scope,*,motion_preset_scopes=False,catalog_scopes=False,actor_scopes=False,background_layer_scopes=False,prop_assembly_scopes=False,map_start_scopes=False):
    paths=_parts(scope)
    if len(paths)!=1 or not PROJECT.fullmatch(paths[0]):_bad(400,'FOLDER_PATH_INVALID')
    with folders._root() as root,folders._project(root,scope) as project:
        _verify_project_device(root,project)
        before=os.fstat(project);names=[]
        for name in sorted(os.listdir(project)):
            if name.startswith('.'):continue
            item=os.stat(name,dir_fd=project,follow_symlinks=False)
            # Do not advertise symlinks, regular files, or nested folders.
            if not stat.S_ISDIR(item.st_mode):continue
            if item.st_dev!=before.st_dev:_bad(409,'FOLDER_SOURCE_UNSAFE')
            try:_parts(name)
            except FolderError:_bad(409,'FOLDER_SOURCE_UNSAFE')
            names.append(name)
            if catalog_scopes and (name in (_CINEMATIC,'ui') or catalog_scopes in (2,3) and name=='props'):
                names.extend(_discover_new_catalogs(folders,root,project,paths,name,before.st_dev,
                                                    asset_scopes=catalog_scopes in (2,3),cinematic_item_scopes=catalog_scopes==3,actor_scopes=actor_scopes,background_layer_scopes=background_layer_scopes,prop_assembly_scopes=prop_assembly_scopes,map_start_scopes=map_start_scopes))
            if name=='maps' and catalog_scopes==3:
                path=paths+('maps',)
                check=_checkpoint(folders,root,path)
                with _under(project,('maps',)) as domain:
                    ids=_cinematic_item_ids(domain,'maps')
                    if ids is not None:names.extend('maps/'+item for item in (*ids,'meta'))
                    if _child_dirs(domain,before.st_dev,('start-map-workspace',)):
                        names.append('maps/start-map-workspace')
                if check!=_checkpoint(folders,root,path):_bad()
            if name=='scenes' and catalog_scopes:
                cinema_path=paths+('cinematics',)
                check=_checkpoint(folders,root,cinema_path)
                with _under(project,('scenes',)) as scenes:
                    observed=_stat(os.fstat(scenes))
                    children=_child_dirs(scenes,before.st_dev)
                    if any(not SHA.fullmatch(child) for child in children):_bad(409,'FOLDER_SOURCE_UNSAFE')
                    names.extend('scenes/'+child for child in children)
                    if observed!=_stat(os.fstat(scenes)):_bad()
                if check!=_checkpoint(folders,root,cinema_path):_bad()
            if name==_LAYERS:
                if catalog_scopes!=3 or not background_layer_scopes:names.pop()
                else:
                    path=paths+(_LAYERS,)
                    check=_checkpoint(folders,root,path)
                    with _under(project,(_LAYERS,)) as domain:
                        marker=_catalog_marker(domain)
                        if marker is not None:
                            ids=_cinematic_item_ids(domain,_LAYERS)
                            if ids is None or marker!=_catalog_marker(domain):_bad()
                            names.extend(_LAYERS+'/'+item for item in (*ids,'meta'))
                    if check!=_checkpoint(folders,root,path):_bad()
            if name in _DIRECT_CATALOGS and (name!='ui-assets' or catalog_scopes==3) or name==_MOTION and (motion_preset_scopes or catalog_scopes):
                with _under(project,(name,)) as domain:
                    checkpoint=_stat(os.fstat(domain))
                    motion_catalog=_checkpoint(folders,root,paths+(name,)) if name==_MOTION else ()
                    published=_catalog_marker(domain) if name==_MOTION else None
                    if name==_MOTION and published is None:
                        continue
                    for child in sorted(os.listdir(domain)):
                        if child.startswith('.'):continue
                        entry=os.stat(child,dir_fd=domain,follow_symlinks=False)
                        if not stat.S_ISDIR(entry.st_mode):continue
                        if entry.st_dev!=before.st_dev or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',child):
                            _bad(409,'FOLDER_SOURCE_UNSAFE')
                        names.append(name+'/'+child)
                    if checkpoint!=_stat(os.fstat(domain)) or name==_MOTION and (published!=_catalog_marker(domain) or motion_catalog!=_checkpoint(folders,root,paths+(name,))):_bad()
            if len(names)>MAX_DIRS:_bad(409,'FOLDER_TREE_LIMIT')
        if _stat(os.fstat(project))!=_stat(before):_bad()
        _verify_root(folders,root)
    return {'scope':scope,'folders':names}


def _compare_folder(folders,root,paths,folder,*,include_deleted,direct_only=False,select=None):
    target=paths+folder
    # Open and verify the project separately even when the selected folder was
    # removed. An unavailable project/mount is not evidence of deletion.
    with folders._project(root,paths[0]) as project:
        _verify_project_device(root,project)
        # Root-only reads must never probe descendant domain checkpoints.
        opened=False
        parent=os.fstat(project)
        try:
            with _under(project,folder) as directory:
                opened=True
                checkpoint=_checkpoint(folders,root,target) if folder else ()
                options={'scope_parts':target,'select':select,'root_only':direct_only or not folder or len(folder)==1 and folder[0] in _DIRECT_CATALOGS}
                before,actual=_inventory(directory,hash_files=True,**options)
                with _under(project,folder) as check:
                    after,_=_inventory(check,hash_files=False,**options)
                if before!=after:_bad()
                if folder and checkpoint!=_checkpoint(folders,root,target):_bad()
        except FileNotFoundError:
            # Missing after a successful open is a race; require two negative
            # checks under the same canonical parent before reporting absence.
            if opened or not folder:_bad()
            try:
                with _under(project,folder[:-1]) as base:
                    os.stat(folder[-1],dir_fd=base,follow_symlinks=False)
            except FileNotFoundError:
                if len(folder)>=2:
                    # A rename/delete must not bypass the domain commit checkpoint.
                    first=_checkpoint(folders,root,target)
                    try:
                        with _under(project,folder[:-1]) as base:
                            os.stat(folder[-1],dir_fd=base,follow_symlinks=False)
                    except FileNotFoundError:pass
                    else:_bad()
                    if first!=_checkpoint(folders,root,target):_bad()
                if not include_deleted:_bad(404,'FOLDER_SCOPE_NOT_FOUND')
                if _stat(os.fstat(project))!=_stat(parent):_bad()
                actual={}
            else:_bad()
        _verify_root(folders,root)
    return {folder+key:value for key,value in actual.items()}


def compare(folders,value,*,operation='internal_compare'):
    fields={'scope','files'}
    if (type(value) is not dict or not fields<=set(value)
        or set(value)-fields-{'includeDeleted','folder','excludeStoryDocuments'}
        or 'includeDeleted' in value and value['includeDeleted'] is not True
        or type(value['files']) is not list or len(value['files'])>MAX_ENTRIES):
        _bad(400,'FOLDER_COMPARE_INVALID')
    include_deleted=value.get('includeDeleted',False)
    paths=_parts(value['scope'],empty=True);seen={}
    scope_folder=_parts(value['folder'],empty=True) if 'folder' in value else None
    if scope_folder is not None and (not _valid_folder(scope_folder) or len(paths)!=1 or not PROJECT.fullmatch(paths[0])):
        _bad(400,'FOLDER_COMPARE_INVALID')
    exclude=value.get('excludeStoryDocuments')
    if 'excludeStoryDocuments' in value and (exclude is not True or scope_folder!=('stories',)):
        _bad(400,'FOLDER_COMPARE_INVALID')
    selector=None
    if exclude:
        from .story_sync_snapshot import document_path
        selector=lambda path, directory: directory or not document_path('stories', path)
    alias=scope_folder in _DIRECT_ALIASES
    direct_only=alias or (scope_folder is not None and (len(scope_folder)==2 and scope_folder[0]==_LAYERS or len(scope_folder)==3 and scope_folder[:2]==(_CINEMATIC,_ASSEMBLY_PROPS)))
    folder=scope_folder[:-1] if alias else scope_folder
    for item in value['files']:
        if (type(item) is not dict or set(item)!={'path','sha256'} or not isinstance(item['sha256'],str)
                or not SHA.fullmatch(item['sha256'])):_bad(400,'FOLDER_COMPARE_INVALID')
        key=_parts(item['path'])
        if (key in seen or (include_deleted or folder is not None) and len(paths)+len(key)>64
                or folder==() and len(key)!=1
                or folder and (key[:len(folder)]!=folder or len(key)<=len(folder))
                or folder and (direct_only or len(folder)==1 and folder[0] in _DIRECT_CATALOGS) and len(key)!=len(folder)+1):
            _bad(400,'FOLDER_COMPARE_INVALID')
        if selector is not None and not selector(key[1:],False):_bad(400,'FOLDER_COMPARE_INVALID')
        seen[key]=item['sha256']
    if folder is not None:
        with _SCOPED_COMPARE.hold(operation,'/'.join(paths+scope_folder)),folders._root() as root:
            actual=_compare_folder(folders,root,paths,folder,include_deleted=include_deleted,direct_only=direct_only,select=selector)
    else:
        capacity=_ROOT_COMPARE if _root_scope(paths) else _SCOPED_COMPARE
        with capacity.hold(operation,value['scope']),folders._root() as root:
            checkpoint=_checkpoint(folders,root,paths)
            opened=False
            try:
                with _under(root,paths)as directory:
                    opened=True
                    before,actual=_inventory(directory,hash_files=True,scope_parts=paths)
                    with _under(root,paths)as check:
                        after,_=_inventory(check,hash_files=False,scope_parts=paths)
                    if before!=after:_bad()
            except FileNotFoundError:
                # A scope lost after we successfully opened it is a race, not proof of absence.
                if paths and (not include_deleted or not opened):
                    try:
                        with _under(root,paths):pass
                    except FileNotFoundError:
                        if not include_deleted:_bad(404,'FOLDER_SCOPE_NOT_FOUND')
                        actual={}
                    else:_bad()
                else:_bad()
            if include_deleted:
                # Refuse deletion evidence from a detached/replaced canonical root.
                _verify_root(folders,root)
            if checkpoint!=_checkpoint(folders,root,paths):_bad()
    groups={}
    for key,(sha,size) in actual.items():
        if seen.get(key)!=sha:
            groups.setdefault('/'.join(scope_folder) if scope_folder is not None else key[0] if len(key)>1 else '',[]).append({'path':'/'.join(key),'sha256':sha,'size':size})
    result={'scope':value['scope'],'groups':[{'folder':folder,'files':groups[folder]} for folder in sorted(groups)]}
    if include_deleted:
        removed=sorted(('/'.join(key),sha) for key,sha in seen.items() if key not in actual)
        result['deleted']=[{'path':path,'sha256':sha} for path,sha in removed]
    return result


def _fetch(folders,scope,path,hash_,offset=None):
    paths=_parts(scope,empty=True);file=_parts(path)
    if not isinstance(hash_,str) or not SHA.fullmatch(hash_):_bad(400,'FOLDER_HASH_REQUIRED')
    if len(paths)+len(file)>64:_bad(400,'FOLDER_PATH_INVALID')
    parents=paths+file[:-1];name=file[-1]
    with folders._root() as root:
        checkpoint=_checkpoint(folders,root,parents+(name,))
        try:
            with _under(root,parents)as directory:
                initial=os.stat(name,dir_fd=directory,follow_symlinks=False)
                if not stat.S_ISREG(initial.st_mode) or initial.st_nlink!=1:
                    _bad(409,'FOLDER_SOURCE_UNSAFE')
                # If a pinned source shrank between chunks, classify the
                # verified SHA change before the now out-of-range offset.
                start=min(offset,initial.st_size) if offset is not None else None
                window=None if start is None else (start,start+CHUNK)
                if _header(parents+(name,)):
                    sha,raw=_read_header(directory,name,initial,keep=True,window=window)
                elif window is not None:sha,raw=_read(directory,name,initial,keep=True,window=window)
                else:sha,raw=_read(directory,name,initial,keep=True)
                with _under(root,parents)as check:
                    if _stat(os.fstat(check))!=_stat(os.fstat(directory)):_bad()
                if sha!=hash_ or checkpoint!=_checkpoint(folders,root,parents+(name,)):_bad()
                if offset is not None and offset>initial.st_size:_bad(416,'FOLDER_OFFSET_INVALID')
                return raw,initial.st_size
        except FileNotFoundError:_bad()


def fetch(folders,scope,path,hash_):
    return _fetch(folders,scope,path,hash_)[0]


def fetch_chunk(folders,scope,path,hash_,offset):
    """Read one bounded window against the SHA of the exact checked file identity."""
    if type(offset) is not int or not 0<=offset<=MAX_TRANSFER_INTEGER:_bad(400,'FOLDER_OFFSET_INVALID')
    return _fetch(folders,scope,path,hash_,offset)


def route(handler,parsed,folders):
    if (handler.server.server_address[0]!='127.0.0.1' or handler.client_address[0]!='127.0.0.1'
            or handler.headers.get('Host')!='127.0.0.1:'+str(handler.server.server_port)
            or handler.headers.get('Origin') is not None or handler.headers.get('Transfer-Encoding') is not None):
        return handler.respond(403,{'error':'FOLDER_LOOPBACK_REQUIRED'})
    if folders is None:return handler.respond(404,{'error':'not_found'})
    try:
        if parsed.path==PREFIX+'/compare' and handler.command=='POST' and not parsed.query:
            handler.connection.settimeout(15)
            try:payload=handler.read_json(max_body=MAX_BODY)
            except (ValueError,RecursionError):_bad(400,'FOLDER_COMPARE_INVALID')
            return handler.respond(200,compare(folders,payload,operation='http_compare'))
        if parsed.path==PREFIX+'/file' and handler.command=='GET':
            try:q=parse_qs(parsed.query,keep_blank_values=True,strict_parsing=True,encoding='utf-8',errors='strict',max_num_fields=3)
            except (ValueError,UnicodeError):_bad(400,'FOLDER_QUERY_INVALID')
            if set(q)!={'scope','path','sha256'} or any(len(v)!=1 for v in q.values()):
                _bad(400,'FOLDER_QUERY_INVALID')
            handler.connection.settimeout(15)
            with fetch_capacity(q['scope'][0]).hold('http_whole_file',q['scope'][0]):
                raw=fetch(folders,*(q[k][0] for k in ('scope','path','sha256')))
                try:
                    handler.send_response(200)
                    handler.send_header('Content-Type','application/octet-stream')
                    handler.send_header('Content-Length',str(len(raw)))
                    handler.send_header('X-Content-Type-Options','nosniff')
                    handler.send_header('Cache-Control','no-store')
                    handler.end_headers()
                    view=memoryview(raw)
                    for start in range(0,len(view),CHUNK):handler.wfile.write(view[start:start+CHUNK])
                except OSError:handler.close_connection=True
            return
        return handler.respond(404,{'error':'not_found'})
    except FolderError as exc:return handler.respond(exc.status,{'error':str(exc)})
    except OSError:return handler.respond(503,{'error':'FOLDER_SOURCE_UNAVAILABLE'})
