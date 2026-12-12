"""One HTTP admission and claimed artifact runner for PDS workflows."""
from contextvars import ContextVar
from contextlib import contextmanager
from dataclasses import dataclass
import json
import logging
import re
from types import MappingProxyType
from typing import Callable
from urllib.parse import urlsplit

from .workflow_delete_claim import ClaimDenied
from .workflow_legacy_paths import LEGACY_FILEX_WORKFLOW_POSTS, LAYER_FILEX_CONTROL_POSTS
from .workflow_save_reservation import publish_claimed_artifact

_ACTIVE_ARTIFACT_ROUTE = ContextVar('pds_workflow_artifact_route',default=None)
_ACTIVE_SERVICE = ContextVar('pds_workflow_service',default=None)
LOG=logging.getLogger(__name__)
SPRITE_SCALE_FILEX_POSTS=frozenset(('/v1/workflow/npc-spritesheet/upscale-source','/v1/workflow/npc-spritesheet/upscale-asset',
 '/v1/workflow/npc-spritesheet/upscale-publish','/v1/workflow/npc-spritesheet/upscale-result'))
PLACEMENT_WRITER='/v1/workflow/background-placements'
MAP_START_WRITER='/v1/workflow/map-start'
PLACEMENT_FILEX_POSTS=frozenset(base+'/'+op for base in (PLACEMENT_WRITER,MAP_START_WRITER) for op in ('metadata-update','revision'))


PROP_BACKGROUND_REFERENCE_READ='/v1/workflow/background-layers/prop-reference'
DIRECTION_BACKGROUND_REFERENCE_READ='/v1/workflow/background-layers/direction-reference'


@contextmanager
def prop_background_reference_reader():
    token=_ACTIVE_ARTIFACT_ROUTE.set(PROP_BACKGROUND_REFERENCE_READ)
    try:yield
    finally:_ACTIVE_ARTIFACT_ROUTE.reset(token)


@contextmanager
def direction_background_reference_reader():
    token=_ACTIVE_ARTIFACT_ROUTE.set(DIRECTION_BACKGROUND_REFERENCE_READ)
    try:yield
    finally:_ACTIVE_ARTIFACT_ROUTE.reset(token)


@contextmanager
def sprite_scale_writer(path):
    if path not in SPRITE_SCALE_FILEX_POSTS:
        raise ValueError('WORKFLOW_SPRITE_SCALE_ROUTE_INVALID')
    token=_ACTIVE_ARTIFACT_ROUTE.set(path)
    try:yield
    finally:_ACTIVE_ARTIFACT_ROUTE.reset(token)


@contextmanager
def background_placement_writer(path):
    if path not in PLACEMENT_FILEX_POSTS:
        raise ValueError('WORKFLOW_BACKGROUND_PLACEMENT_ROUTE_INVALID')
    token=_ACTIVE_ARTIFACT_ROUTE.set(path)
    try:yield
    finally:_ACTIVE_ARTIFACT_ROUTE.reset(token)


def require_workflow_entry(service):
    if _ACTIVE_SERVICE.get()!=service:
        raise ValueError('WORKFLOW_FRAMEWORK_ENTRY_REQUIRED')


def require_registered_artifact_writer(method,path):
    """A standard writer cannot be used outside its exact registered route.

    The three pre-framework multi-stage publishers keep their existing save
    handoff during migration; the transport still checks that handoff separately.
    """
    legacy=('/v1/workflow/animation-scale/publish',
            '/v1/workflow/npc-spritesheet/publish','/v1/workflow/npc-i2v/publish')
    if method!='POST' or not path.startswith('/v1/workflow/'):return
    if path in LAYER_FILEX_CONTROL_POSTS:
        return require_workflow_entry('workflow_background_layers')
    if path in LEGACY_FILEX_WORKFLOW_POSTS or path in legacy:return
    if _ACTIVE_ARTIFACT_ROUTE.get()!=path:
        raise ValueError('WORKFLOW_FRAMEWORK_PUBLICATION_REQUIRED')


def strict_json(raw):
    def unique(pairs):
        result=dict(pairs)
        if len(result)!=len(pairs):raise ValueError('WORKFLOW_JSON_DUPLICATE_KEY')
        return result
    return json.loads(raw.decode('utf-8'),object_pairs_hook=unique)


@dataclass(frozen=True)
class Artifact:
    writer_path: str
    claim: Callable
    validate: Callable
    write: Callable
    verify: Callable

    def __post_init__(self):
        if not (self.writer_path.startswith('/v1/workflow/') and self.writer_path.endswith('/publish')):
            raise ValueError('WORKFLOW_ARTIFACT_WRITER_PATH')


@dataclass(frozen=True)
class Route:
    service: str
    method: str
    errors: str
    limit: int = 0
    action: Callable | None = None
    artifact: Artifact | None = None
    ready_response: Callable | None = None

    def __post_init__(self):
        if self.method=='POST':
            if self.limit<=0 or (self.action is None)==(self.artifact is None) or self.ready_response is not None:
                raise ValueError('WORKFLOW_HTTP_POST_DEFINITION')
        elif self.method=='GET':
            if self.action is not None or self.artifact is not None or self.ready_response is None or self.limit!=0:
                raise ValueError('WORKFLOW_HTTP_GET_DEFINITION')
        else:raise ValueError('WORKFLOW_HTTP_METHOD_DEFINITION')

    def run(self,handler):
        obj=getattr(handler.server,self.service,None)
        def error(status,suffix):
            return handler.respond(status,{'error':f'{self.errors}_{suffix}'})
        if obj is None:return error(404,'WORKFLOW_UNAVAILABLE')
        parsed=urlsplit(handler.path)
        if (handler.client_address[0]!='127.0.0.1'
            or handler.headers.get_all('Host')!=['127.0.0.1:'+str(handler.server.server_port)]
            or handler.headers.get('Origin') is not None or parsed.query
            or handler.headers.get('Transfer-Encoding') is not None):
            return error(403,'INTERNAL_ONLY')
        if handler.command!=self.method:return error(404,'ROUTE_INVALID')
        token=_ACTIVE_SERVICE.set(self.service)
        try:
            ready=obj.ready()
            if self.method=='GET':return handler.respond(200,self.ready_response(ready))
            if not ready:return error(503,'WORKFLOW_UNAVAILABLE')
            n=handler.headers.get('Content-Length','')
            if (handler.headers.get_all('Content-Length')!=[n]
                or handler.headers.get('Content-Type')!='application/json'
                or not n.isascii() or not n.isdecimal() or len(n)>9 or not 0<int(n)<=self.limit):
                return error(400,'BODY_INVALID')
            handler.connection.settimeout(20)
            raw=handler.rfile.read(int(n))
            if len(raw)!=int(n):return error(400,'BODY_INVALID')
            payload=strict_json(raw)
            if self.artifact is None:
                result=self.action(obj,payload)
            else:
                a=self.artifact
                with a.claim(obj,payload) as (claim,binding):
                    def publish():
                        prepared=a.validate(obj,payload,binding)
                        writer=_ACTIVE_ARTIFACT_ROUTE.set(a.writer_path)
                        try:
                            receipt=a.write(obj,prepared)
                        finally:
                            _ACTIVE_ARTIFACT_ROUTE.reset(writer)
                        return a.verify(obj,prepared,receipt)
                    try:
                        result=publish_claimed_artifact(obj.planner,claim,publish)
                    except (ValueError,OSError,ClaimDenied) as exc:
                        reason=str(exc)
                        code=reason if re.fullmatch(r'(?:BACKGROUND_LAYER|ASSEMBLY_PROP|WORKFLOW|FILEX)_[A-Z0-9_]{1,100}',reason) else type(exc).__name__
                        LOG.warning('workflow save failed service=%s task=%s code=%s',self.service,claim['taskId'],code)
                        raise
            return handler.respond(200,result)
        except ClaimDenied:return error(409,'CLAIM_NOT_AVAILABLE')
        except FileNotFoundError:return error(404,'NOT_FOUND')
        except (OSError,ValueError,KeyError,IndexError,TypeError):return error(503,'UNCONFIRMED')
        finally:_ACTIVE_SERVICE.reset(token)


class Registry:
    """Fixed path dispatch; new registrations are data, not HTTP handlers."""
    def __init__(self,managed,legacy=(),*,legacy_allowed=frozenset()):
        defs={}
        writers=set()
        for paths,route in managed:
            if not isinstance(route,Route):raise TypeError('WORKFLOW_FRAMEWORK_ROUTE_REQUIRED')
            if route.artifact is not None:
                if route.artifact.writer_path in writers:raise ValueError('WORKFLOW_WRITER_ROUTE_DUPLICATE')
                writers.add(route.artifact.writer_path)
            self._add(defs,paths,route.run)
        for paths,callback in legacy:
            if not set(paths)<=legacy_allowed:raise ValueError('WORKFLOW_LEGACY_PATH_FROZEN')
            self._add(defs,paths,callback)
        self._routes=MappingProxyType(defs)

    @staticmethod
    def _add(defs,paths,callback):
        for path in paths:
            if path in defs or not path.startswith('/') or '?' in path:
                raise ValueError(f'WORKFLOW_HTTP_ROUTE_DUPLICATE_OR_INVALID: {path}')
            defs[path]=callback

    def dispatch(self,handler):
        callback=self._routes.get(handler.path.split('?',1)[0])
        if callback is None:return False
        callback(handler)
        return True
