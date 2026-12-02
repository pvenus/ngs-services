import io
import json
import os
from pathlib import Path
import plistlib
import subprocess
import tarfile
import tempfile
import unittest
import urllib.error
from email.message import Message
from unittest.mock import patch

import run_once as R


P='a'*40
N='b'*40
TREE='c'*40
NEW='d'*40
def result(**overrides):
    row={'head_sha':N,'event':'push','head_branch':'main','path':R.WORKFLOW,'repository':{'full_name':R.REPO},
         'head_repository':{'full_name':R.REPO},'id':12,'run_attempt':1,'status':'completed','conclusion':'success'}
    return {**row,**overrides}


def tar(members=None):
    data=io.BytesIO()
    with tarfile.open(fileobj=data,mode='w:') as handle:
        for name,raw in members or [('ops-service/server.py',b'example')]:
            meta=tarfile.TarInfo(name)
            if raw is None:
                meta.type=tarfile.SYMTYPE;meta.linkname='/etc/passwd';handle.addfile(meta)
            else:
                meta.size=len(raw);handle.addfile(meta,io.BytesIO(raw))
    return data.getvalue()


class FixedRuntime(unittest.TestCase):
    def test_one_ops_runtime_for_updater_and_deployment_fence(self):
        runtime=Path.home()/'Workspaces/OPS/runtime'
        self.assertEqual(R.OPS_RUNTIME,runtime)
        self.assertEqual(R.SUPPORT,runtime/'ops-self-update')
        self.assertEqual(R.DEPLOY_CONTROL,runtime/'deploy-control')
        template=plistlib.loads(Path(__file__).with_name('launchagent.template.plist').read_bytes())
        self.assertFalse(template['RunAtLoad'])
        self.assertFalse(template['KeepAlive'])
        self.assertEqual(template['WorkingDirectory'],'REPLACE_WITH_PINNED_PRIVATE_OPS_UPDATER_DIRECTORY')
        self.assertEqual(template['ProgramArguments'][-1],'REPLACE_WITH_PINNED_PRIVATE_OPS_RUNTIME_RUN_ONCE_PATH')


class Evidence(unittest.TestCase):
    def test_verified_fixed_main_and_most_recent_attempt(self):
        self.assertEqual(R.verify_workflow({'workflow_runs':[result()]},N),{'runId':'12','runAttempt':'1'})
        variants=[
            {'head_sha':P},{'event':'pull_request'},{'head_branch':'topic'},{'path':'ops-service/fake'},
            {'head_repository':{'full_name':'fork/ngs-services'}},{'repository':{'full_name':'nope/ngs-services'}},
            {'status':'queued'},{'conclusion':'failure'},{'run_attempt':0},
        ]
        for value in variants:
            self.assertIsNone(R.verify_workflow({'workflow_runs':[result(**value)]},N),value)
        self.assertIsNone(R.verify_workflow({'workflow_runs':[result(),result(run_attempt=2,conclusion=None,status='queued')]},N))
    def test_only_fixed_authenticated_actions_get_and_no_redirect_handler(self):
        dummy='github_pat_'+'Z'*60
        seen=[]
        class Response(io.BytesIO):
            status=200
            def geturl(self):
                return seen[0].full_url
        class Opener:
            def open(self,request,timeout):
                seen.append(request)
                return Response(json.dumps({'workflow_runs':[result()]}).encode())
        with patch.object(R,'keychain_actions_token',return_value=dummy), \
             patch.object(R.urllib.request,'build_opener',return_value=Opener()) as opener:
            self.assertEqual(R.github_receipt(N),{'runId':'12','runAttempt':'1'})
        req=seen[0]
        self.assertEqual(req.full_url,'https://api.github.com/repos/pvenus/ngs-services/actions/workflows/'
                         'prepare-ops-release.yml/runs?event=push&branch=main&head_sha='+N+'&per_page=20')
        self.assertEqual(req.get_method(),'GET')
        self.assertNotIn('Authorization',req.headers)
        self.assertEqual(req.unredirected_hdrs['Authorization'],'Bearer '+dummy)
        proxy,redirect,tls=opener.call_args.args
        self.assertEqual(proxy.proxies,{})
        self.assertIsNone(redirect.redirect_request(req,None,302,None,None,'https://elsewhere.example/'))
        self.assertIsNone(tls._context.keylog_filename)
        with patch.object(R,'keychain_actions_token') as token:
            with self.assertRaisesRegex(RuntimeError,'CANONICAL_HEAD_INVALID'):R.github_receipt('not-a-sha')
            token.assert_not_called()

    def test_empty_index_uses_only_bounded_authenticated_workflow_list(self):
        seen=[]
        class Response(io.BytesIO):
            status=200
            def geturl(self):return seen[-1].full_url
        class Opener:
            def open(self,request,timeout):
                seen.append(request)
                rows=[] if len(seen)==1 else [{**result(),'id':90,'head_sha':P},result()]
                return Response(json.dumps({'total_count':len(rows),'workflow_runs':rows}).encode())
        with patch.object(R,'keychain_actions_token',return_value='fixture'), \
             patch.object(R.urllib.request,'build_opener',return_value=Opener()):
            self.assertEqual(R.github_receipt(N),{'runId':'12','runAttempt':'1'})
        self.assertEqual(len(seen),2)
        self.assertEqual(seen[-1].full_url,seen[0].full_url.split('?')[0]+'?per_page=10')
        self.assertTrue(all(r.unredirected_hdrs['Authorization']=='Bearer fixture' for r in seen))

    def test_safe_http_failure_single_request_no_anonymous_fallback(self):
        dummy='github_pat_'+'Z'*60
        cases=[(401,{},'READ_DENIED'),(403,{'X-RateLimit-Remaining':'0'},'RATE_LIMITED'),
               (403,{'Retry-After':'60'},'RATE_LIMITED'),(403,{},'READ_DENIED'),
               (429,{},'RATE_LIMITED'),(302,{'Location':'https://elsewhere.example/'},'RESPONSE_INVALID')]
        for status,fields,code in cases:
            headers=Message()
            for k,v in fields.items():headers[k]=v
            bad=urllib.error.HTTPError('https://api.github.com/',status,'unsafe message',headers,io.BytesIO(b'raw body'))
            class Opener:
                def __init__(self):self.count=0
                def open(self,request,timeout):
                    self.count+=1
                    raise bad
            opening=Opener()
            with self.subTest(status=status,reason=code),patch.object(R,'keychain_actions_token',return_value=dummy), \
                 patch.object(R.urllib.request,'build_opener',return_value=opening):
                with self.assertRaises(RuntimeError) as exc:R.github_receipt(N)
                self.assertEqual(str(exc.exception),'GITHUB_ACTIONS_'+code)
                self.assertEqual(opening.count,1)

    def test_keychain_fixed_identity_token_never_transits_argv_or_env_and_errors_sanitized(self):
        dummy='github_pat_'+'Y'*60
        with patch.object(R.subprocess,'run',return_value=subprocess.CompletedProcess([],0,(dummy+'\n').encode(),b'')) as run:
            self.assertEqual(R.keychain_actions_token(),dummy)
        argv,=run.call_args.args
        self.assertEqual(argv[:7],['/usr/bin/security','find-generic-password','-a','pvenus/ngs-platform',
                                  '-s','com.vinus.ops.ngs-local.github-actions-read','-w'])
        self.assertEqual(argv[7],str(Path.home()/'Library/Keychains/login.keychain-db'))
        self.assertEqual(set(run.call_args.kwargs['env']),{'HOME','PATH','LANG'})
        self.assertNotIn(dummy,repr(run.call_args))
        for rc,text,reason in ((-25300,b'secret-raw','ITEM_MISSING'),(-25308,b'secret-raw','LOCKED_OR_DENIED'),
                               (1,b'secret-raw','UNAVAILABLE'),(0,b'not fine-grained','ITEM_INVALID')):
            op=subprocess.CompletedProcess([],rc,b'unsafe content',text)
            with patch.object(R.subprocess,'run',return_value=op):
                with self.assertRaises(RuntimeError) as exc:R.keychain_actions_token()
                self.assertEqual(str(exc.exception),'GITHUB_KEYCHAIN_'+reason)

    def test_archive_constraint(self):
        def check(members):
            raw=tar(members)
            with tempfile.TemporaryDirectory() as d:
                R.materialize({'archiveSha256':R.digest(raw)},Path(d),raw)
        check(None)
        for path in ('../bad','ops-service/../../bad','request-service/server.py'):
            with self.assertRaises(RuntimeError):check([('ops-service/server.py',b'a'),(path,b'bad')])
        with self.assertRaises(RuntimeError):check([('ops-service/server.py',b'a'),('ops-service/link.py',None)])


class Cycle(unittest.TestCase):
    def setUp(self):
        s=tempfile.TemporaryDirectory();self.addCleanup(s.cleanup)
        self.path=Path(s.name).resolve()
        self.control=self.path/'private';self.control.mkdir(mode=0o700)
        self.releases=self.path/'releases';self.releases.mkdir()
        self.plist=self.path/'ops.plist'
        self.prior=self.releases/('ngs-services-github-'+P[:7])/'ops-service'
        self.prior.mkdir(parents=True);(self.prior/'server.py').write_text('original')
        self.baseline=plistlib.dumps({'Label':R.LABEL,'ProgramArguments':[R.PYTHON,'-B','-u',str(self.prior/'server.py')],
            'WorkingDirectory':str(self.prior),'EnvironmentVariables':{'KEEP':'VERIFIED'}})
        R.durable(self.plist,self.baseline)
        self.payload={'sha':P,'tree':TREE,'directory':str(self.prior),'plistSha256':R.digest(self.baseline)}
        R.write_json(self.control/'installed.json',self.payload)
        self.directory=self.releases/('ops-only-github-'+N)/'ops-service'
        self.body=tar()
        self.now=None
        self.prepare={'sha':N,'tree':NEW,'archiveSha256':R.digest(self.body),'proof':{'runId':'1','runAttempt':'1'}}
        self.effects=[]
        self.running=self.prior/'server.py'
        self.break_health=False
        def start(path,new_ui):
            self.effects.append(('start',path))
            self.running=path
            if self.break_health and new_ui:raise RuntimeError('FIXTURE_UNHEALTHY')
            return 22
        def stop(pid):
            self.effects.append(('stop',pid));self.running=None
        def fake_launch(*args,**kwargs):
            return subprocess.CompletedProcess(args,0 if self.running is not None else 1,b'',b'')
        for key,value in {'PLIST':self.plist,'PROXY_PLIST':self.path/'missing-proxy.plist','RELEASES':self.releases,
                'prepare':lambda work,installed:(self.prepare,self.body),'launch':fake_launch,
                'command':lambda *args,**kwargs:subprocess.CompletedProcess(args,0,os.fsencode(N+'\trefs/heads/main\n'),b''),
                'start':start,'stop':stop,'port_listening':lambda:b'p22' if self.running else b'',
                'live':lambda p:22 if p==self.running else None,
                'health':lambda p,**_:22 if p==self.running else None}.items():
            hand=patch.object(R,key,value);hand.start();self.addCleanup(hand.stop)
    def test_one_label_new_verified_and_change_preserves_environment(self):
        seen=R.cycle(self.control)
        self.assertEqual((seen['state'],seen['sha']),('deployed',N))
        self.assertEqual(self.effects,[('stop',22),('start',self.directory/'server.py')])
        self.assertEqual(plistlib.loads(self.plist.read_bytes())['EnvironmentVariables'],{'KEEP':'VERIFIED'})
        self.assertEqual(R.read_json(self.control/'installed.json')['sha'],N)
        self.assertEqual(R.read_json(self.control/'transaction.json')['phase'],'deployed')
    def test_unchanged_tree_never_starts_other_or_current(self):
        self.prepare['tree']=TREE
        seen=R.cycle(self.control)
        self.assertEqual(seen['state'],'unchanged');self.assertEqual(self.effects,[])
        self.assertEqual(self.plist.read_bytes(),self.baseline)
    def test_health_failure_rolls_back_exact_and_does_not_retry_same_sha(self):
        self.break_health=True
        seen=R.cycle(self.control)
        self.assertEqual((seen['state'],seen['sha']),('rolled_back',P))
        self.assertEqual(self.effects,[('stop',22),('start',self.directory/'server.py'),
            ('stop',22),('start',self.prior/'server.py')])
        self.assertEqual(self.plist.read_bytes(),self.baseline)
        self.assertEqual(R.cycle(self.control)['state'],'previous_attempt_rolled_back')
        self.assertEqual(len(self.effects),4)
    def test_external_plist_change_blocks_use(self):
        self.plist.write_bytes(b'drift')
        self.assertEqual(R.cycle(self.control)['state'],'failed')
        self.assertEqual(self.effects,[])
    def test_overlapping_cycle_never_restarts(self):
        import fcntl
        with (self.control/'cycle.lock').open('wb') as h:
            os.fchmod(h.fileno(),0o600);fcntl.flock(h,fcntl.LOCK_EX)
            self.assertEqual(R.cycle(self.control)['state'],'busy')
        self.assertEqual(self.effects,[])
    def test_ops_restart_waits_for_non_ops_cycle(self):
        import fcntl
        deploy=self.control/'other-targets'
        deploy.mkdir(mode=0o700)
        with (deploy/'cycle.lock').open('wb') as h, patch.object(R,'DEPLOY_CONTROL',deploy):
            os.fchmod(h.fileno(),0o600);fcntl.flock(h,fcntl.LOCK_EX)
            self.assertEqual(R.cycle(self.control)['state'],'busy')
        self.assertEqual(self.effects,[])
    def test_macos_lsof_descriptor_lines_do_not_hide_the_verified_process(self):
        for records in (b'p7795', b'p7795\nf3', b'p7795\nf3\np7795\nf8'):
            self.assertEqual(R.listener_pid(records),7795)
        for records in (b'', b'f3', b'p7795\nf3\np123\nf7', b'p0', b'p7795\nxprivate'):
            self.assertIsNone(R.listener_pid(records))


class ProxyCycle(Cycle):
    def setUp(self):
        super().setUp()
        self.proxy_live=True
        self.proxy_plist=self.path/'phone.plist'
        R.durable(self.proxy_plist,plistlib.dumps({'Label':R.PROXY_LABEL,
          'ProgramArguments':['/mock/node',str(R.PROXY_SCRIPT),str(R.PORT)]}))
        launch=R.launch
        def proxied_launch(action, *args, **kw):
            if not any(R.PROXY_LABEL in a or a==str(self.proxy_plist) for a in args):
                return launch(action,*args,**kw)
            if action=='print':
                return subprocess.CompletedProcess([],0,os.fsencode(f'path = {self.proxy_plist}\npid = 91\n'),b'') if self.proxy_live else subprocess.CompletedProcess([],113,b'',b'')
            if action=='bootout':
                self.proxy_live=False;self.effects.append(('proxy stop',91))
            if action=='bootstrap':
                self.proxy_live=True;self.effects.append(('proxy start',91))
            return subprocess.CompletedProcess([],0,b'',b'')
        def listening(*,loopback=False):
            listeners=(b'p22\nf3' if self.running else b'')
            if self.proxy_live and not loopback:listeners+=b'\np91\nf4'
            return listeners
        for key,value in {'PROXY_PLIST':self.proxy_plist,'launch':proxied_launch,
                          'port_listening':listening,'alive':lambda pid: self.proxy_live if pid==91 else bool(self.running)}.items():
            h=patch.object(R,key,value);h.start();self.addCleanup(h.stop)
    # Override the scenarios whose expected chronological effects include the proxy.
    def test_one_label_new_verified_and_change_preserves_environment(self):
        result=R.cycle(self.control)
        self.assertEqual((result['state'],result['sha']),('deployed',N))
        self.assertEqual(self.effects,[('proxy stop',91),('stop',22),('start',self.directory/'server.py'),('proxy start',91)])
        self.assertTrue(self.proxy_live)
        self.assertFalse((self.control/'lan-proxy-paused.json').exists())
    def test_health_failure_rolls_back_exact_and_does_not_retry_same_sha(self):
        self.break_health=True
        self.assertEqual(R.cycle(self.control)['state'],'rolled_back')
        self.assertEqual(self.effects,[('proxy stop',91),('stop',22),('start',self.directory/'server.py'),
            ('stop',22),('start',self.prior/'server.py'),('proxy start',91)])
        self.assertTrue(self.proxy_live)
        self.assertEqual(R.cycle(self.control)['state'],'previous_attempt_rolled_back')
        self.assertEqual(len(self.effects),6)
    def test_restores_interrupted_proxy_pause_even_when_tree_unchanged(self):
        self.proxy_live=False
        self.prepare['tree']=TREE
        R.write_json(self.control/'lan-proxy-paused.json',{'plistSha256':R.proxy_config()})
        self.assertEqual(R.cycle(self.control)['state'],'unchanged')
        self.assertEqual(self.effects,[('proxy start',91)])
    def test_does_not_start_proxy_that_was_initially_unloaded(self):
        self.proxy_live=False
        self.assertEqual(R.cycle(self.control)['state'],'deployed')
        self.assertFalse(self.proxy_live)
        self.assertEqual(self.effects,[('stop',22),('start',self.directory/'server.py')])
