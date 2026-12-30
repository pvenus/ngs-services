#!/opt/homebrew/bin/python3.12
"""Explicit one-time Mac operator migration; not a deployment or CI bypass."""
import contextlib, datetime, fcntl, hashlib, json, os, pathlib, re, stat, subprocess, sys, tempfile
from pathlib import Path
H=Path.home()
CONTROL=H/'Workspaces/OPS/runtime/deploy-control'
SELF=H/'Workspaces/OPS/runtime/ops-self-update'
SERVICES=Path(__file__).resolve().parents[2]
PLATFORM=SERVICES.parent/'ngs-platform'
LABELS=('com.vinus.ngs.local-candidate-prepare','com.vinus.ops.candidate-prepare','com.vinus.ngs.ops-self-update')
DOMAIN='gui/'+str(os.getuid())
def sha(v):return hashlib.sha256(v).hexdigest()
def verify(v,msg):
    if not v:raise RuntimeError(msg)
def run(*args,check=True):
    return subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=check,timeout=45)
def canonical(repo,name,commit):
    verify(re.fullmatch('[a-f0-9]{40}',commit),'invalid commit')
    url='https://github.com/pvenus/'+name+'.git'
    verify(run('/usr/bin/git','ls-remote','--exit-code',url,'refs/heads/main').stdout.decode().strip()==commit+'\trefs/heads/main','GitHub main changed')
    return lambda rel:run('/usr/bin/git','-C',str(repo),'show',commit+':'+rel).stdout
def file(p):
    info=p.lstat()
    verify(p.resolve()==p and stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and info.st_nlink==1 and not info.st_mode&0o022,'untrusted existing file')
    return (p.read_bytes(),stat.S_IMODE(info.st_mode))
def save(p,raw,mode):
    fd,temp=tempfile.mkstemp(dir=p.parent,prefix='.local-ci-install-')
    try:
        os.fchmod(fd,mode)
        with os.fdopen(fd,'wb') as out:out.write(raw);out.flush();os.fsync(out.fileno())
        os.replace(temp,p)
    finally:
        if os.path.exists(temp):os.unlink(temp)
def j(d):return (json.dumps(d,sort_keys=True,separators=(',',':'))+'\n').encode()
@contextlib.contextmanager
def lock(p):
    fd=os.open(p,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd);verify(s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==0o600 and stat.S_ISREG(s.st_mode),'invalid lock')
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);yield
    finally:os.close(fd)
def install(platform_sha,services_sha):
    platform=canonical(PLATFORM,'ngs-platform',platform_sha)
    services=canonical(SERVICES,'ngs-services',services_sha)
    b=CONTROL/'bin';target=CONTROL/'targets/ngs-local'
    helpers=('prepare_ngs_local_once.py','prepare_ngs_release.py','prepare_rs_relay.py')
    payload={b/n:services('ops-service/deploy/'+n) for n in helpers}
    payload[b/'assemble_mac_release.py']=platform('tools/ops-deploy/assemble_mac_release.py')
    payload[b/'ngs-mac-apply']=platform('tools/ops-deploy/ngs-mac-apply')
    payload[SELF/'run_once.py']=services('tools/ops-self-update/run_once.py')
    verify(sha(payload[b/'assemble_mac_release.py']).encode() in payload[b/'prepare_ngs_local_once.py'],'assembler pin mismatch')
    hp=b/'ops-candidate-preparer-helpers.json';rp=target/'retry-runner.json'
    with contextlib.ExitStack() as stack:
        for p in (SELF/'cycle.lock',CONTROL/'prepare-ops-candidates.lock',CONTROL/'prepare-ngs-local.lock',CONTROL/'cycle.lock'):
            stack.enter_context(lock(p))
        verify(not (CONTROL/'active.json').exists(),'active deployment')
        old={p:file(p) for p in [*payload,hp,rp]}
        pins=json.loads(old[hp][0]);retry=json.loads(old[rp][0])
        for n in helpers:
            verify(pins['files'][n]==sha(old[b/n][0]),'existing helper pin mismatch')
            pins['files'][n]=sha(payload[b/n])
        verify(retry['nativeSha256']==sha(old[b/'ngs-mac-apply'][0]) and retry['adapterSha256']==sha(file(target/'run-once')[0]),'existing runner pin mismatch')
        retry['nativeSha256']=sha(payload[b/'ngs-mac-apply'])
        payload[hp]=j(pins);payload[rp]=j(retry)
        backup=CONTROL/('mac-local-ci-migration-'+datetime.datetime.now().strftime('%Y%m%dT%H%M%S'))
        backup.mkdir(mode=0o700)
        entries=[]
        for index,(p,(raw,mode)) in enumerate(old.items()):
            name=f'{index:02d}-{p.name}';save(backup/name,raw,0o600)
            entries.append({'target':str(p),'backup':name,'priorSha256':sha(raw),'newSha256':sha(payload[p]),'mode':mode})
        save(backup/'manifest.json',j({'platform':platform_sha,'services':services_sha,'entries':entries}),0o600)
        loaded=[]
        try:
            for label in LABELS:
                if run('/bin/launchctl','print',DOMAIN+'/'+label,check=False).returncode==0:
                    run('/bin/launchctl','bootout',DOMAIN+'/'+label);loaded.append(label)
            for p,raw in payload.items():save(p,raw,old[p][1])
            verify(all(sha(file(p)[0])==sha(raw) for p,raw in payload.items()),'installation mismatch')
        except BaseException:
            for p,(raw,mode) in old.items():save(p,raw,mode)
            raise
        finally:
            for label in loaded:
                run('/bin/launchctl','bootstrap',DOMAIN,str(H/'Library/LaunchAgents'/(label+'.plist')))
    print(json.dumps({'state':'installed','platform':platform_sha,'services':services_sha,'backup':str(backup)}))
if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('usage: install-mac-local-ci.py PLATFORM_MAIN_SHA SERVICES_MAIN_SHA')
    install(*sys.argv[1:])
