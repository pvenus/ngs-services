"""Owner-local, manual-only macOS Viewer update using the official updater."""
import datetime
import fcntl
import http.client
import json
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time

from deploy_control import bounded_private, is_sha, reject, secure_directory, stamp

TARGET = 'ngs-viewer'
UPSTREAM = 'https://github.com/pvenus/ngs-platform.git'
BRANCH = 'team-viewer-stable'
REF = 'refs/heads/' + BRANCH
SPACE = 'https://vinus-npcgen.park-venus0518.chatgpt.site'
PORT = 5281
GIT = '/usr/bin/git'
ERRORS = {'VIEWER_STABLE_CHANGED', 'VIEWER_STABLE_UNAVAILABLE', 'VIEWER_VERSION_UNVERIFIED',
          'VIEWER_UPDATE_BUSY', 'VIEWER_UPDATE_FAILED', 'VIEWER_RESTORE_REQUIRED', 'VIEWER_PRIOR_RESTORED'}


class ViewerError(Exception):
    pass


def utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')


def private_path(path, directory=False):
    a=path.lstat()
    if (path.resolve()!=path or a.st_uid!=os.getuid() or a.st_mode&0o022 or
        not (stat.S_ISDIR(a.st_mode) if directory else stat.S_ISREG(a.st_mode) and a.st_nlink==1)):
        raise ViewerError('VIEWER_VERSION_UNVERIFIED')


class ViewerHost:
    def __init__(self, home=Path.home()):
        self.home=home

    @property
    def plist(self):
        return self.home/'Library/LaunchAgents'/f'com.vinus.ngs-viewer.{PORT}.plist'

    def node(self):
        agents=self.home/'Library/LaunchAgents'
        plist=self.plist
        private_path(agents,True);private_path(plist)
        if plist.stat().st_size>65536:raise ViewerError('VIEWER_VERSION_UNVERIFIED')
        with plist.open('rb') as f: config=plistlib.load(f)
        if not isinstance(config,dict):raise ViewerError('VIEWER_VERSION_UNVERIFIED')
        args=config.get('ProgramArguments')
        if (config.get('Label')!=f'com.vinus.ngs-viewer.{PORT}' or not isinstance(args,list) or len(args)<4 or
            not all(type(arg) is str for arg in args[:2])):
            raise ViewerError('VIEWER_VERSION_UNVERIFIED')
        base=self.home/'Library/Application Support/VINUS/NGS Viewer'
        entry=Path(args[1]);node=Path(args[0])
        private_path(base,True)
        if (not entry.is_relative_to(base) or not args[1].endswith('/ngs-viewer/viewer.mjs') or
            not node.is_absolute() or node.name!='node'):
            raise ViewerError('VIEWER_VERSION_UNVERIFIED')
        private_path(entry)
        # Node may come from a standard read-only system installation or the
        # current owner's pinned Node installation.
        n=node.resolve(strict=True);a=n.stat()
        if not n.is_file() or a.st_uid not in (0,os.getuid()) or a.st_mode&0o022 or not os.access(n,os.X_OK):
            raise ViewerError('VIEWER_VERSION_UNVERIFIED')
        return n

    def configured(self):
        try:self.node();return True
        except (OSError,ViewerError,ValueError,plistlib.InvalidFileException):return False

    def current(self):
        conn=http.client.HTTPConnection('127.0.0.1',PORT,timeout=1)
        try:
            conn.request('GET','/__viewer/config')
            response=conn.getresponse()
            if response.status!=200:return None
            value=json.loads(response.read(8193))
            if (not isinstance(value,dict) or value.get('port')!=PORT or value.get('spaceOrigin')!=SPACE or
                value.get('storage')!='miniflare-r2' or value.get('backend') not in ('browser','codex')):
                return None
            sha=value.get('releaseCommit')
            return sha if is_sha(sha) else None
        except (OSError,ValueError,http.client.HTTPException):
            return None
        finally:conn.close()

    def env(self):
        # Do not propagate process Git overrides or service credentials.
        keep=('HOME','USER','LOGNAME','LANG','LC_ALL','TMPDIR','HTTPS_PROXY','HTTP_PROXY','NO_PROXY',
              'https_proxy','http_proxy','no_proxy','SSL_CERT_FILE','SSL_CERT_DIR')
        return {**{x:os.environ[x] for x in keep if x in os.environ},
                'PATH':'/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin',
                'GIT_CONFIG_GLOBAL':'/dev/null','GIT_CONFIG_SYSTEM':'/dev/null','GIT_TERMINAL_PROMPT':'0'}

    @staticmethod
    def git(args,env,timeout=25):
        r=subprocess.run([GIT,*args],env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL,text=True,timeout=timeout,check=False)
        if r.returncode:raise ViewerError('VIEWER_STABLE_UNAVAILABLE')
        return r.stdout

    def candidate(self):
        output=self.git(['ls-remote','--exit-code',UPSTREAM,REF],self.env(),27)
        m=re.fullmatch(r'([0-9a-f]{40})\t'+re.escape(REF)+r'\n?',output)
        if not m:raise ViewerError('VIEWER_STABLE_UNAVAILABLE')
        return m[1]

    def _restore(self, saved, previous, env):
        if not is_sha(previous):return False
        def launchctl(*args):
            try:
                return subprocess.run(['/bin/launchctl',*args],env=env,stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=2,check=False).returncode
            except (OSError,subprocess.SubprocessError):return -1
        domain=f'gui/{os.getuid()}'
        service=f'{domain}/com.vinus.ngs-viewer.{PORT}'
        for delay in (0.5,1,2,3,3):
            time.sleep(delay)
            try:
                private_path(self.plist)
                if self.plist.stat().st_size!=len(saved) or self.plist.read_bytes()!=saved:return False
            except (OSError,ViewerError):return False
            current=self.current()
            if current==previous:return True
            if current:return False
            if launchctl('print',service)>0:
                launchctl('bootstrap',domain,str(self.plist))
        return self.current()==previous

    def update(self, expected, lockfd):
        n=self.node(); env=self.env()
        previous=self.current()
        private_path(self.plist)
        saved=self.plist.read_bytes()
        if not is_sha(previous):raise ViewerError('VIEWER_VERSION_UNVERIFIED')
        with tempfile.TemporaryDirectory(prefix='ngs-ops-viewer-') as directory:
            root=Path(directory).resolve()
            repo=root/'src'
            self.git(['clone','--no-tags','--depth=1','--single-branch','--branch',BRANCH,UPSTREAM,str(repo)],env,100)
            if self.git(['-C',str(repo),'rev-parse','HEAD'],env).strip()!=expected or self.candidate()!=expected:
                raise ViewerError('VIEWER_STABLE_CHANGED')
            adapter=root/'bin';adapter.mkdir(mode=0o700)
            shim=adapter/'git'
            # The official updater always compares fetched HEAD with its own
            # ls-remote probe. Refuse a changed stable tip at that probe, even
            # if it advances after our clone and explicit preflight checks.
            prefix=['ls-remote','--exit-code',UPSTREAM,REF]
            shim.write_text('#!/bin/sh\nexec '+_shell(sys.executable)+' -c '+_shell(
                'import os, subprocess, sys\n'
                'args = sys.argv[1:]\n'
                f'if args[2:] == {prefix!r} and args[:2] in {(["-C",str(repo)], ["-C",str(repo)+"/"])!r}:\n'
                f'    r = subprocess.run([{GIT!r}, *args], stdout=subprocess.PIPE)\n'
                f'    if r.returncode or r.stdout.strip() != {(expected+chr(9)+REF).encode()!r}:\n'
                '        sys.exit(43)\n'
                '    sys.stdout.buffer.write(r.stdout); sys.exit(0)\n'
                f'os.execv({GIT!r}, [{GIT!r}, *args])\n'
            )+' "$@"\n',encoding='utf-8')
            shim.chmod(0o500)
            env['PATH']=str(adapter)+':'+env['PATH']+':'+str(n.parent)
            script=repo/'ngs-viewer/update-macos.mjs'
            # No --allow-legacy-idle: only the updater decides when normal
            # folder-boundary pause is safe. Keep the cross-process lock
            # until it exits; never terminate it mid-cutover.
            result=subprocess.run([str(n),str(script),'--port',str(PORT)],cwd=repo,env=env,
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,pass_fds=(lockfd,))
            if result.returncode:
                log=result.stderr[-16384:]  # used only for known code classification; never emitted
                if b'could not be restarted; its configuration was restored' in log:
                    raise ViewerError('VIEWER_PRIOR_RESTORED' if self._restore(saved,previous,env)
                                      else 'VIEWER_RESTORE_REQUIRED')
                if b'folder boundary' in log or b'Viewer is busy' in log:raise ViewerError('VIEWER_UPDATE_BUSY')
                if b'branch moved' in log:raise ViewerError('VIEWER_STABLE_CHANGED')
                if self.candidate()!=expected:raise ViewerError('VIEWER_STABLE_CHANGED')
                raise ViewerError('VIEWER_UPDATE_FAILED')
            if self.current()!=expected:raise ViewerError('VIEWER_VERSION_UNVERIFIED')


def _shell(value):
    import shlex
    return shlex.quote(value)


class ViewerDeploy:
    def __init__(self, root, host=None, clock=time.monotonic):
        self.root=Path(root)
        self.host=host or ViewerHost()
        self.lock=threading.Lock()
        self.clock=clock
        self.candidate=None
        self.checked=float('-inf')
        self.refreshing=False
        self.running=None
        self.lookup_failure=None

    def _read_result(self):
        try:
            value=json.loads(bounded_private(self.root/'viewer-last-result.json',1024))
            if (not isinstance(value,dict) or set(value)!={'sha','at','failure'} or not is_sha(value['sha']) or
                not (value['failure'] is None or value['failure'] in ERRORS)):
                return None
            stamp(value['at'])
            return value
        except (OSError,ValueError,TypeError):return None

    def _record(self, sha, failure):
        with tempfile.NamedTemporaryFile(mode='w',dir=self.root,prefix='.viewer-result-',delete=False) as f:
            try:
                json.dump({'sha':sha,'at':utc(),'failure':failure},f,separators=(',',':'));f.flush();os.fsync(f.fileno())
                os.replace(f.name,self.root/'viewer-last-result.json')
            finally:
                if os.path.exists(f.name):os.unlink(f.name)

    def _refresh(self):
        try: candidate=self.host.candidate();failure=None
        except (OSError,ViewerError,subprocess.SubprocessError):candidate=None;failure='VIEWER_STABLE_UNAVAILABLE'
        with self.lock:
            self.candidate=candidate
            self.lookup_failure=failure
            self.checked=self.clock()
            self.refreshing=False

    def status(self):
        configured=self.host.configured()
        current=self.host.current() if configured else None
        with self.lock:
            last=self._read_result()
            if configured and not self.refreshing and self.clock()-self.checked>=25:
                self.refreshing=True
                threading.Thread(target=self._refresh,daemon=True).start()
            sha=self.running or self.candidate
            failure=None
            if not configured:phase='not_configured'
            elif self.running:phase='running'
            elif not current:
                phase='unknown';failure=(last and last['failure']) or 'VIEWER_VERSION_UNVERIFIED'
            elif not sha:phase='pending';failure=self.lookup_failure
            elif current==sha:phase='current'
            elif last and last['sha']==sha and last['failure']:phase='failed';failure=last['failure']
            else:phase='ready'
            return {'id':TARGET,'group':'ngs','label':'Viewer','state':phase,'manualOnly':True,'candidateSha':sha,
                    'currentSha':current,'ready':phase in ('ready','current'),'canDeploy':phase in ('ready','failed'),
                    'observed':{'sha':current,'deployedAt':last['at']} if last and last['sha']==current and not last['failure'] else None,
                    **({'viewerError':failure} if failure else {})}

    def trigger(self, expected):
        if not is_sha(expected):reject(400,'VIEWER_INVALID_CANDIDATE')
        with self.lock:
            if self.running:reject(409,'VIEWER_UPDATE_BUSY')
            if expected!=self.candidate:reject(409,'VIEWER_STABLE_CHANGED')
            if not self.host.configured():reject(503,'VIEWER_NOT_CONFIGURED')
            secure_directory(self.root)
            # Same lock used by the deploy cycle and the detached OPS self
            # updater: neither may stop OPS or overlap a Viewer cutover.
            fd=os.open(self.root/'cycle.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
            try:
                attrs=os.fstat(fd)
                if not stat.S_ISREG(attrs.st_mode) or attrs.st_uid!=os.getuid() or attrs.st_nlink!=1 or stat.S_IMODE(attrs.st_mode)!=0o600:
                    raise OSError('VIEWER_UNTRUSTED_LOCK')
                try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:reject(409,'VIEWER_UPDATE_BUSY')
                self.running=expected
                try:threading.Thread(target=self._run,args=(expected,fd),daemon=True).start()
                except BaseException:self.running=None;raise
            except BaseException:
                os.close(fd)
                raise
        return {'selection':TARGET,'targets':[TARGET],'state':'queued','sha':expected}

    def _run(self, expected, fd):
        try:
            current=self.host.current()
            if not current:raise ViewerError('VIEWER_VERSION_UNVERIFIED')
            if current!=expected:
                self.host.update(expected,fd)
                self._record(expected,None)
        except (ValueError,OSError,ViewerError,subprocess.SubprocessError) as error:
            code=str(error) if isinstance(error,ViewerError) and str(error) in ERRORS else 'VIEWER_UPDATE_FAILED'
            try:self._record(expected,code)
            except OSError:pass
        finally:
            with self.lock:
                self.running=None
                self.checked=float('-inf')
                os.close(fd)
