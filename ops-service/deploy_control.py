"""Owner-local authorization for the single OPS deployment cycle."""
import datetime
import hmac
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import threading
import time


SHA = re.compile(r'[0-9a-f]{40}\Z')
KEY = re.compile(r'[0-9a-f]{64}\Z')
DECIMAL = re.compile(r'[1-9][0-9]{0,19}\Z')
STAMP = re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z')
COOKIE = 'ngs_ops_deploy'
TTL = 900
TRUSTED_BROWSER_TTL = 30 * 24 * 60 * 60
BOOTSTRAP_TTL = 30


class Rejected(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


def reject(status, code):
    raise Rejected(status, code)


def is_sha(value):
    return type(value) is str and bool(SHA.fullmatch(value))


def stamp(value):
    if type(value) is not str or not STAMP.fullmatch(value):
        raise ValueError('INVALID_DEPLOY_TIMESTAMP')
    return datetime.datetime.fromisoformat(value)


def secure_directory(path):
    attrs = path.lstat()
    if path.resolve() != path or attrs.st_uid != os.getuid() or not stat.S_ISDIR(attrs.st_mode) or stat.S_IMODE(attrs.st_mode) != 0o700:
        raise OSError('UNTRUSTED_DEPLOY_DIRECTORY')


def bounded_private(path, limit):
    flag = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flag), 'rb') as f:
        attrs = os.fstat(f.fileno())
        if (not stat.S_ISREG(attrs.st_mode) or attrs.st_uid != os.getuid() or attrs.st_nlink != 1
            or stat.S_IMODE(attrs.st_mode) != 0o600 or not 0 < attrs.st_size <= limit):
            raise OSError('UNTRUSTED_DEPLOY_FILE')
        data = f.read(limit+1)
        post = os.fstat(f.fileno())
        if (len(data) != attrs.st_size or attrs.st_mtime_ns != post.st_mtime_ns or
            post.st_size != attrs.st_size or path.lstat().st_ino != attrs.st_ino):
            raise OSError('DEPLOY_FILE_CHANGED')
        return data


class DeployControl:
    def __init__(self, root, *, cycle=None, clock=time.monotonic, wall_clock=time.time, viewer=None, local_only=False):
        if cycle is None:
            from deploy_cycle import DeploymentCycle
            cycle = DeploymentCycle(root)
        self.root = Path(root)
        self.cycle, self.clock, self.wall_clock = cycle, clock, wall_clock
        self.lock = threading.Lock()
        self.sessions = {}
        self.bootstraps = {}
        self.bootstrap_challenges = {}
        self.viewer = viewer
        self.local_only=local_only

    def _proof(self):
        secure_directory(self.root)
        key = bounded_private(self.root/'owner-key', 65).decode('ascii').removesuffix('\n')
        if not KEY.fullmatch(key):
            raise ValueError('INVALID_OWNER_KEY')
        return key

    def _owner_proof(self, proof):
        try:
            key=self._proof()
        except (OSError,ValueError):
            reject(503,'OPS_DEPLOY_NOT_CONFIGURED')
        if type(proof) is not str or not KEY.fullmatch(proof) or not hmac.compare_digest(key,proof):
            reject(403,'OPS_DEPLOY_OWNER_REQUIRED')
        return key

    def _new_session(self, key, now):
        self.sessions={k:v for k,v in self.sessions.items() if v[1]>now}
        if len(self.sessions)>=16:
            self.sessions.pop(next(iter(self.sessions)))
        sid,csrf=secrets.token_hex(32),secrets.token_hex(32)
        self.sessions[sid]=(csrf,now+TTL,key)
        return sid

    def begin(self, proof):
        with self.lock:
            return self._new_session(self._owner_proof(proof),self.clock())

    def begin_browser_bootstrap(self):
        with self.lock:
            self._proof()
            now=self.clock()
            self.bootstrap_challenges={k:v for k,v in self.bootstrap_challenges.items() if v>now}
            if len(self.bootstrap_challenges)>=64:
                self.bootstrap_challenges.pop(next(iter(self.bootstrap_challenges)))
            challenge=secrets.token_hex(32)
            self.bootstrap_challenges[challenge]=now+BOOTSTRAP_TTL
            return challenge

    def mint_browser_bootstrap(self, challenge, proof):
        if any(type(x) is not str or not KEY.fullmatch(x) for x in (challenge,proof)):
            reject(403,'OPS_DEPLOY_BOOTSTRAP_INVALID')
        with self.lock:
            key=self._proof()
            expected=hmac.new(key.encode('ascii'),b'ops-owner-launcher.v1:'+challenge.encode('ascii'),hashlib.sha256).hexdigest()
            now=self.clock()
            if self.bootstrap_challenges.get(challenge,0)<=now or not hmac.compare_digest(expected,proof):
                reject(403,'OPS_DEPLOY_BOOTSTRAP_INVALID')
            del self.bootstrap_challenges[challenge]
            self.bootstraps={k:v for k,v in self.bootstraps.items() if v>now}
            if len(self.bootstraps)>=16:
                self.bootstraps.pop(next(iter(self.bootstraps)))
            ticket=secrets.token_hex(32)
            # Keep only a key-bound digest so rotation invalidates issuances.
            pin=hmac.new(key.encode('ascii'),ticket.encode('ascii'),hashlib.sha256).digest()
            self.bootstraps[pin]=now+BOOTSTRAP_TTL
            return ticket

    def redeem_browser_bootstrap(self, ticket):
        if type(ticket) is not str or not KEY.fullmatch(ticket):
            reject(403,'OPS_DEPLOY_BOOTSTRAP_INVALID')
        with self.lock:
            key=self._proof()
            pin=hmac.new(key.encode('ascii'),ticket.encode('ascii'),hashlib.sha256).digest()
            now=self.clock()
            expiry=self.bootstraps.pop(pin,None)
            if expiry is None or expiry<=now:
                reject(403,'OPS_DEPLOY_BOOTSTRAP_INVALID')
            # Only the launcher-proven browser gets the durable cookie. The
            # cookie contains no owner key and is invalidated by key rotation.
            expiry=int(self.wall_clock())+TRUSTED_BROWSER_TTL
            payload=f'{expiry:08x}'+secrets.token_hex(12)
            return payload+self._browser_mac(key,b'ops-trusted-browser.v1:',payload)[:32]

    @staticmethod
    def _browser_mac(key, domain, value):
        return hmac.new(key.encode('ascii'),domain+value.encode('ascii'),hashlib.sha256).hexdigest()

    def _trusted_csrf(self, key, sid):
        if not isinstance(sid,str) or not KEY.fullmatch(sid):
            return None
        payload,mac=sid[:32],sid[32:]
        expected=self._browser_mac(key,b'ops-trusted-browser.v1:',payload)[:32]
        if not hmac.compare_digest(mac,expected) or int(payload[:8],16)<=int(self.wall_clock()):
            return None
        return self._browser_mac(key,b'ops-trusted-browser.csrf.v1:',sid)

    def _session(self, sid, csrf=None):
        key=self._proof()
        row=self.sessions.get(sid)
        token=row[0] if row and row[1]>self.clock() and hmac.compare_digest(row[2],key) else self._trusted_csrf(key,sid)
        if token is None:
            reject(401,'OPS_DEPLOY_OWNER_REQUIRED')
        if csrf is not None and (not KEY.fullmatch(csrf) or not hmac.compare_digest(token,csrf)):
            reject(403,'OPS_DEPLOY_CSRF_DENIED')
        return token

    def authorize_owner(self, sid, csrf):
        with self.lock:
            self._session(sid, csrf)

    def _baseline(self):
        try:
            value=json.loads(bounded_private(self.root/'observed.json',2048))
        except FileNotFoundError:
            return {'local':None,'space':None}
        if (not isinstance(value,dict) or set(value)!={'schemaVersion','local','space'} or
            value['schemaVersion']!='ops.ngs-observed-deployments.v1'):
            raise ValueError('INVALID_OBSERVED_RELEASES')
        for target in ('local','space'):
            item=value[target]
            if item is None:continue
            expected={'sha','deployedAt'} | ({'providerSha','deploymentId'} if target=='space' else set())
            if not isinstance(item,dict) or set(item)!=expected or not is_sha(item['sha']):
                raise ValueError('INVALID_OBSERVED_RELEASE')
            stamp(item['deployedAt'])
            if target=='space' and (not is_sha(item['providerSha']) or type(item['deploymentId']) is not str or not
                    re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}',item['deploymentId'])):
                raise ValueError('INVALID_SPACE_RECEIPT')
        return {'local':value['local'],'space':value['space']}

    def status(self, sid):
        with self.lock:
            try:
                csrf=self._session(sid)
                cycle=self.cycle.status()
                if self.local_only:
                    cycle={**cycle,'groups':[{**group,'targets':[t for t in group['targets'] if t not in ('ngs-space','ngs-viewer')]} for group in cycle['groups']],
                           'targets':[row for row in cycle['targets'] if row['id'] not in ('ngs-space','ngs-viewer')]}
                if self.viewer and not self.local_only:
                    row=self.viewer.status()
                    groups=[{**group,'targets':[*group['targets'],row['id']]} if group['id']=='ngs' else group
                            for group in cycle['groups']]
                    cycle={**cycle,'groups':groups,'targets':[*cycle['targets'],row]}
                return {'csrf':csrf,'cycle':cycle,'observed':self._baseline()}
            except (OSError,ValueError):
                reject(503,'OPS_DEPLOY_NOT_CONFIGURED')

    def deploy_selected(self, sid, csrf, target, sha, *, space_publisher=None):
        """Authorize the one operator action and route its current exact target."""
        if (type(target) is not str or not re.fullmatch(r'[a-z][a-z0-9-]{0,40}',target)
                or sha is not None and not is_sha(sha) or target=='all' and sha is not None):
            reject(400,'OPS_DEPLOY_SELECTION_INVALID')
        if self.local_only and target in ('ngs-space','ngs-viewer'):reject(410,'NGS_TARGET_RETIRED')
        if target=='ngs-space':
            self.authorize_owner(sid,csrf)
            if not is_sha(sha) or space_publisher is None:
                reject(409,'SPACE_PUBLICATION_CANDIDATE_CHANGED')
            return {'request':space_publisher().submit(sid,csrf,sha,retry_failed=True)}
        try:
            with self.lock:
                self._session(sid,csrf)
                snapshot=self.cycle.status()
                if target=='all':
                    return self.cycle.trigger('all')
                if target=='ngs-viewer':
                    if self.viewer is None:reject(503,'VIEWER_NOT_CONFIGURED')
                    row=self.viewer.status()
                    if not is_sha(sha) or row.get('candidateSha')!=sha:
                        reject(409,'OPS_DEPLOY_CANDIDATE_CHANGED')
                    if row['state'] in ('current','running'):return {'state':row['state']}
                    return self.viewer.trigger(sha)
                row=next((r for r in snapshot['targets'] if r['id']==target),None)
                if row is None:reject(400,'OPS_DEPLOY_SELECTION_INVALID')
                if not is_sha(sha) or row.get('candidateSha')!=sha:
                    reject(409,'OPS_DEPLOY_CANDIDATE_CHANGED')
                if row['state'] in ('current','running'):return snapshot
                if row['state']=='failed':
                    if retry:=row.get('retry'):
                        return self.cycle.retry_local(sha,retry['previousAttemptId'])
                    if retry:=row.get('workerRetry'):
                        return self.cycle.retry_worker(target,sha,retry['offerSha256'])
                    if retry:=row.get('targetRetry'):
                        return self.cycle.retry_target(target,sha,retry['failureSha256'])
                    reject(409,'OPS_DEPLOY_RETRY_NOT_READY')
                return self.cycle.trigger(target,expected_sha=sha)
        except (OSError,ValueError):
            reject(503,'OPS_DEPLOY_NOT_CONFIGURED')

    def wake(self, sid, csrf, selection):
        with self.lock:
            try:
                self._session(sid,csrf)
                return self.cycle.trigger(selection)
            except (OSError,ValueError):
                reject(503,'OPS_DEPLOY_NOT_CONFIGURED')

    def deploy_viewer(self, sid, csrf, sha):
        with self.lock:
            try:
                self._session(sid,csrf)
                if self.viewer is None:reject(503,'VIEWER_NOT_CONFIGURED')
                return self.viewer.trigger(sha)
            except (OSError,ValueError):
                reject(503,'OPS_DEPLOY_NOT_CONFIGURED')

    def retry_local(self, sid, csrf, sha, previous):
        with self.lock:
            try:
                self._session(sid,csrf)
                return self.cycle.retry_local(sha,previous)
            except (OSError,ValueError):
                reject(503,'OPS_DEPLOY_NOT_CONFIGURED')

    def retry_target(self,sid,csrf,target,sha,failure):
        with self.lock:
            try:
                self._session(sid,csrf)
                return self.cycle.retry_target(target,sha,failure)
            except (OSError,ValueError):
                reject(503,'OPS_DEPLOY_NOT_CONFIGURED')

    def retry_worker(self,sid,csrf,target,sha,offer):
        with self.lock:
            try:
                self._session(sid,csrf)
                return self.cycle.retry_worker(target,sha,offer)
            except (OSError,ValueError):
                reject(503,'OPS_DEPLOY_NOT_CONFIGURED')


def from_environment(env=os.environ, *, root=None):
    root = Path(root) if root is not None else Path.home()/'Workspaces/OPS/runtime/deploy-control'
    if env.get('NGS_OPS_DEPLOY_ENABLED')!='1':
        if 'NGS_OPS_DEPLOY_ENABLED' in env:
            return None
        try:
            secure_directory(root)
            if bounded_private(root/'manual-enabled',2)!=b'1\n':
                return None
        except (OSError,ValueError):
            return None
    return DeployControl(root,local_only=True)
