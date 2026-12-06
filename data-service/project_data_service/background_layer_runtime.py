"""Readiness checks that follow the exact deployed processes, with no manual activation."""
import json
import os
from pathlib import Path
import stat
import time
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

SCHEMA='ngs.background-layer-runtime.v1'
FILE='background-layer-runtime.json'
IMAGE_ROOT=Path.home()/'Workspaces/Workers/runtime/image-worker-slots'


def live_marker(path,role,*,clock=None,schema=SCHEMA):
    try:
        if not path.is_absolute() or path.resolve(strict=True)!=path:return False
        p=path.parent.lstat()
        if not stat.S_ISDIR(p.st_mode) or stat.S_IMODE(p.st_mode)!=0o700 or p.st_uid!=os.getuid():return False
        with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
            before=os.fstat(f.fileno())
            if (not stat.S_ISREG(before.st_mode) or stat.S_IMODE(before.st_mode)!=0o600 or
                before.st_uid!=os.getuid() or before.st_nlink!=1 or not 0<before.st_size<=256):return False
            raw=f.read(257)
            if len(raw)!=before.st_size or os.fstat(f.fileno()).st_mtime_ns!=before.st_mtime_ns:return False
        v=json.loads(raw)
        now=time.time_ns()//1_000_000 if clock is None else clock
        if (type(v)is not dict or set(v)!={'schemaVersion','role','pid','checkedAt'} or v['schemaVersion']!=schema or
            v['role']!=role or type(v['pid'])is not int or not 0<v['pid']<=2**31-1 or
            type(v['checkedAt'])is not int or not 0<=now-v['checkedAt']<=90000):return False
        os.kill(v['pid'],0)
        return True
    except (OSError,ValueError,RuntimeError):return False


def request_service_live(*,opener=None,path='background-layer',schema=SCHEMA):
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):raise ValueError('BACKGROUND_LAYER_RUNTIME_REDIRECT')
    try:
        with (opener or build_opener(ProxyHandler({}),NoRedirect())).open(
           'http://127.0.0.1:8770/internal/'+path+'-runtime',timeout=1.5) as response:
            if response.status!=200 or response.getheader('Content-Type')!='application/json; charset=utf-8':return False
            raw=response.read(257)
            return len(raw)<=256 and json.loads(raw)=={'schemaVersion':schema,'role':'request'}
    except (OSError,ValueError):return False


def active_background_layer_runtime(planner_path):
    if os.environ.get('NGS_BACKGROUND_LAYER_WORKFLOW')=='0':return False
    return (live_marker(planner_path.parent/FILE,'planner') and
            any(live_marker(IMAGE_ROOT/str(slot)/FILE,'image') for slot in range(1,5)) and request_service_live())

def active_assembly_prop_runtime(planner_path):
    return (live_marker(planner_path.parent/FILE,'planner') and request_service_live() and
            any(live_marker(IMAGE_ROOT/str(slot)/'prop-assembly-runtime.json','image',schema='ngs.prop-assembly-runtime.v1') for slot in range(1,5)))

def active_adaptive_background_runtime(planner_path):
    schema='ngs.adaptive-background-runtime.v1'
    file='adaptive-background-runtime.json'
    return (os.environ.get('PDS_ADAPTIVE_BACKGROUND_WORKFLOW')!='0' and
            live_marker(planner_path.parent/file,'planner',schema=schema) and
            any(live_marker(IMAGE_ROOT/str(slot)/file,'image',schema=schema) for slot in range(1,5)) and
            request_service_live(path='adaptive-background',schema=schema))
