"""OPS is the lifecycle authority; launchd supplies on-demand job execution."""
import argparse, contextlib, fcntl, json, os, pathlib, plistlib, re, signal, sqlite3, stat, subprocess, time, urllib.request
import ops_boot_recovery as backend
import ops_filex_boot_recovery as filex

HOME=pathlib.Path.home()
CONTROL=backend.BASE
AGENTS=HOME/'Library/LaunchAgents'
DOMAIN=f'gui/{os.getuid()}'
OPS='com.vinus.npcgen.ops'
FRONTEND={'com.vinus.ngs.local-mcp','com.vinus.ngs.home-lan','com.vinus.ops.home-lan'}
GROUPS=(
    (('com.projectbs.backend-stack','backend-stack'),),
    (('com.vinus.ngs.request-service','request-service'),),
    (('com.vinus.workflow.planner','workflow-planner'),
     ('com.vinus.ngs.design-recommender','design-recommender')),
    (('com.vinus.ngs.rs-mcp','rs-mcp'),),
    (('com.vinus.workflow.animation-worker','worker-animation'),
     ('com.vinus.workflow.audio-worker','worker-audio'),
     ('com.vinus.workflow.document-worker','worker-document'),
     ('com.vinus.workflow.document-worker-2','worker-document-2'),
     ('com.vinus.workflow.file-worker','worker-file'),
     ('com.vinus.workflow.image-worker','worker-image'),
     ('com.vinus.workflow.image-worker-2','worker-image-2'),
     ('com.vinus.workflow.image-worker-3','worker-image-3'),
     ('com.vinus.workflow.image-worker-4','worker-image-4'),
     ('com.vinus.workflow.postprocess-worker','worker-postprocess'),
     ('com.vinus.workflow.upscale-worker','worker-upscale')),
)
JOBS=tuple(job for group in GROUPS for job in group)
DESIRED=CONTROL/'ops-stack-desired.json'
STATUS=CONTROL/'ops-stack-status.json'
LOCK=CONTROL/'ops-stack-lifecycle.lock'
ABSENCE_GRACE=45
LOOP_SECONDS=8
PID=re.compile(r'^\s*pid = ([1-9][0-9]*)\s*$',re.M)
OPENER=urllib.request.build_opener(urllib.request.ProxyHandler({}))

def ctl(*args):
    return subprocess.run(['/bin/launchctl',*args],stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=10)

def http(port,path):
    try:
        with OPENER.open(f'http://127.0.0.1:{port}{path}',timeout=1.5) as response:return response.status==200
    except OSError:return False

def process(label):
    r=ctl('print',f'{DOMAIN}/{label}')
    m=PID.search(r.stdout) if r.returncode==0 else None
    return r.returncode==0,int(m[1]) if m else None

def private_json(path):
    backend.private(path,0o600)
    return json.loads(path.read_bytes())

def write_json(path,value):
    backend.persist(path,(json.dumps(value,separators=(',',':'),sort_keys=True)+'\n').encode())

def busy_tasks():
    try:
        backend.private(backend.DB,0o600)
        with contextlib.closing(sqlite3.connect(backend.DB.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            return db.execute("SELECT count(*) FROM workflow_tasks WHERE status='running'").fetchone()[0]
    except (OSError,ValueError,sqlite3.Error):
        return None

@contextlib.contextmanager
def guard(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        s=os.fstat(fd)
        backend.need(stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1,'LOCK_UNSAFE')
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:os.close(fd)

@contextlib.contextmanager
def directory_guard(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:os.close(fd)

def target_lock(target):
    path=CONTROL/'targets'/target/'.apply.lock'
    return guard(path) if path.exists() else contextlib.nullcontext()

def selector(label):
    p=AGENTS/f'{label}.plist'
    backend.private(p,0o600)
    value=plistlib.loads(p.read_bytes())
    backend.need(value.get('Label')==label and value.get('RunAtLoad') is False and value.get('KeepAlive') is False
                 and not any(x in value for x in ('StartInterval','StartCalendarInterval','WatchPaths','QueueDirectories','Sockets','MachServices','LaunchEvents')),
                 'INDEPENDENT_START_ENABLED')
    return p

def start_job(label,target):
    selector(label)
    loaded,pid=process(label)
    if pid:return True
    try:
        with target_lock(target):
            loaded,pid=process(label)
            if pid:return True
            if not loaded and ctl('bootstrap',DOMAIN,str(selector(label))).returncode!=0:return False
            result=ctl('kickstart',f'{DOMAIN}/{label}')
            return result.returncode==0 or process(label)[1] is not None
    except BlockingIOError:return False

def stop_job(label,target):
    try:
        with target_lock(target):
            loaded,pid=process(label)
            if not loaded:return True
            r=ctl('bootout',f'{DOMAIN}/{label}')
            return r.returncode==0 or not process(label)[0]
    except BlockingIOError:return False

def ensure_filex():
    if filex.already_up():return True
    # This only runs the pre-existing pinned Filex launcher; compose cutover locks remain in force.
    try:filex.main()
    except SystemExit as error:
        if error.code not in (None,0):return False
    return filex.already_up()

def stop_filex():
    if not filex.socket.exists():return True
    runtime=filex.runtime
    env={**os.environ,'COLIMA_HOME':str(runtime/'colima'),'DOCKER_CONFIG':str(runtime/'docker-client'),
         'DOCKER_HOST':'unix://'+str(filex.socket),'PATH':'/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin'}
    with directory_guard(filex.control.parent.parent):
        # Stop only named project services, keep their containers and all volumes.
        pending=('in-progress.json','unified-in-progress.json')
        if any((filex.control/n).exists() for n in pending):return False
        command=['/opt/homebrew/bin/docker','--host','unix://'+str(filex.socket),
                 'ps','--filter','label=com.docker.compose.project=ngs-filex-local','--format','{{.ID}} {{.Label "com.docker.compose.service"}}']
        r=subprocess.run(command,env=env,capture_output=True,text=True,timeout=8)
        if r.returncode:
            status=subprocess.run(['/opt/homebrew/bin/colima','status','filex'],env=env,capture_output=True,timeout=8)
            return status.returncode!=0
        allow={'filex','unified-writer'}
        rows=[line.split() for line in r.stdout.splitlines() if line.strip()]
        if any(len(x)!=2 or not re.fullmatch('[a-f0-9]{12,64}',x[0]) or x[1] not in allow for x in rows):return False
        if rows:
            if subprocess.run(['/opt/homebrew/bin/docker','--host','unix://'+str(filex.socket),'stop',*[x[0] for x in rows]],env=env,capture_output=True,timeout=40).returncode:return False
        return subprocess.run(['/opt/homebrew/bin/colima','stop','filex'],env=env,capture_output=True,timeout=60).returncode==0

def desired():
    d=private_json(DESIRED)
    backend.need(d.get('state') in ('running','stopped') and set(d)=={'state'},'INVALID_DESIRED_STATE')
    return d['state']

def ops_ready():
    return process(OPS)[1] is not None and http(8090,'/api/service-status')

def do_start():
    # API/worker release selectors stay in the previous canonical location, so existing deployments still update them.
    if not ensure_filex():return 'waiting-filex'
    if not backend.healthy():
        state=backend.apply()
        if state=='OPS_DEPLOYMENT_BUSY':return 'waiting-backend-deploy'
        if not start_job(*GROUPS[0][0]):return 'waiting-backend'
        if not backend.healthy():return 'waiting-backend-health'
    start_job(*GROUPS[1][0])
    if process(GROUPS[1][0][0])[1] is None:return 'waiting-request'
    for job in GROUPS[2]:start_job(*job)
    missing=[job[0] for job in GROUPS[2] if process(job[0])[1] is None]
    if missing:return 'waiting-core'
    for group in GROUPS[3:]:
        for job in group:start_job(*job)
    return 'running' if all(process(label)[1] for label,_ in JOBS) else 'waiting-workers'

def do_stop():
    if not any(process(label)[1] for label,_ in JOBS) and not filex.socket.exists():return 'stopped'
    count=busy_tasks()
    if count is None or count>0:return 'waiting-active-tasks'
    for label,target in reversed(JOBS):
        if not stop_job(label,target):return 'waiting-stop'
    return 'stopped' if stop_filex() else 'waiting-filex-stop'

def serving():
    stop=False
    def quit_(*_):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGTERM,quit_)
    signal.signal(signal.SIGINT,quit_)
    missing_since=None
    prior=None
    while not stop:
        state='waiting-ops'
        try:
            with guard(LOCK):
                if desired()=='stopped':state=do_stop()
                elif ops_ready():
                    missing_since=None
                    state=do_start()
                else:
                    if missing_since is None:missing_since=time.monotonic()
                    if time.monotonic()-missing_since>=ABSENCE_GRACE:state=do_stop()
                if state!=prior:
                    write_json(STATUS,{'status':state,'checkedAt':int(time.time())})
                    print(json.dumps({'service':'ops-stack-lifecycle','state':state}),flush=True)
                    prior=state
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,SystemExit) as e:
            code=str(e)
            code=code if len(code)<90 and re.fullmatch('[A-Z_]+',code) else type(e).__name__
            if code!=prior:
                write_json(STATUS,{'status':'blocked','code':code,'checkedAt':int(time.time())})
                print(json.dumps({'service':'ops-stack-lifecycle','state':'blocked','code':code}),flush=True)
                prior=code
        if not stop:time.sleep(LOOP_SECONDS)

def main():
    a=argparse.ArgumentParser();a.add_argument('action',choices=('serve','status','start','stop'));args=a.parse_args()
    if args.action=='serve':
        serving();return
    if args.action=='status':
        print(json.dumps({'desired':desired(),'opsReady':ops_ready(),'filexReady':filex.already_up(),
           'pdsReady':backend.healthy(),'jobs':{label:process(label)[1] for label,_ in JOBS},
           'lifecycle':private_json(STATUS) if STATUS.exists() else None},indent=2));return
    with guard(LOCK):
        write_json(DESIRED,{'state':'running' if args.action=='start' else 'stopped'})
        print(json.dumps({'state':'accepted','action':args.action}))
if __name__=='__main__':main()
