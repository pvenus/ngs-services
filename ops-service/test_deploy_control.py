import http.client
import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import threading
import unittest

import deploy_control as D
import server as S
from test_server import started


SHA='a'*40
OTHER='b'*40
KEY='d'*64
def private(path,data):
    path.write_bytes(data)
    path.chmod(0o600)


class DeployTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        private(self.root/'owner-key',(KEY+'\n').encode())
    def req(self,port,path,value=None,headers=None,*,method=None):
        c=http.client.HTTPConnection('127.0.0.1',port,timeout=2)
        try:
            body=None if value is None else value if isinstance(value,bytes) else json.dumps(value)
            h={'Sec-Fetch-Site':'same-origin'}
            if body is not None:
                h.update({'Content-Type':'application/json','Origin':f'http://127.0.0.1:{port}'})
            c.request(method or ('POST' if body is not None else 'GET'),path,body,headers={**h,**(headers or {})})
            r=c.getresponse();raw=r.read()
            return r.status,r.getheader('Set-Cookie'),raw
        finally:c.close()
    def auth(self,port):
        status,cookie,reply=self.req(port,'/api/deployments/session',{'ownerKey':KEY})
        self.assertEqual((status,json.loads(reply)),(200,{'ok':True}))
        self.assertIn('HttpOnly; SameSite=Strict; Path=/api/deployments',cookie)
        sid={'Cookie':cookie.split(';')[0]}
        status,_,raw=self.req(port,'/api/deployments',headers=sid)
        self.assertEqual(status,200)
        return sid,json.loads(raw)
    def wake(self,p,auth,target='ngs-local'):
        return self.req(p,'/api/deployments',{'action':'wake','target':target},auth)

    def test_local_only_hides_retired_targets_and_denies_direct_requests(self):
        class Cycle:
            def status(self):
                return {'groups':[{'id':'ngs','targets':['ngs-local','ngs-space','ngs-viewer']}],
                        'targets':[{'id':x} for x in ('ngs-local','ngs-space','ngs-viewer')]}
        control=D.DeployControl(self.root,cycle=Cycle(),local_only=True)
        sid=control.begin(KEY)
        state=control.status(sid)
        self.assertEqual([x['id'] for x in state['cycle']['targets']],['ngs-local'])
        for target in ('ngs-space','ngs-viewer'):
            with self.assertRaises(D.Rejected) as e:control.deploy_selected(sid,state['csrf'],target,SHA)
            self.assertEqual(e.exception.status,410)

    def test_launcher_challenge_and_ticket_single_use_expire_and_require_same_origin(self):
        clock=[0.0]
        controller=D.DeployControl(self.root,clock=lambda:clock[0])
        path='/api/deployments/session'
        with started(S.server(0,deploy_control=controller)) as port:
            self.assertEqual(self.req(port,'/api/deployments')[0],401)
            def mint():
                status,cookie,body=self.req(port,path,{'action':'begin-browser-bootstrap'})
                self.assertEqual((status,cookie),(200,None))
                challenge=json.loads(body)['challenge']
                data={'action':'mint-browser-bootstrap','challenge':challenge,
                      'proof':hmac.new(KEY.encode(),b'ops-owner-launcher.v1:'+challenge.encode(),hashlib.sha256).hexdigest()}
                self.assertEqual(self.req(port,path,{**data,'proof':'f'*64})[0],403)
                status,cookie,body=self.req(port,path,data)
                self.assertEqual((status,cookie),(200,None))
                self.assertEqual(self.req(port,path,data)[0],403)
                return json.loads(body)
            data=mint()
            self.assertEqual(self.req(port,path,data,{'Origin':'http://lan.example.invalid'})[0],403)
            status,cookie,body=self.req(port,path,data)
            self.assertEqual((status,json.loads(body)),(200,{'ok':True}))
            self.assertIn('HttpOnly; SameSite=Strict; Path=/api/deployments',cookie)
            sid={'Cookie':cookie.split(';')[0]}
            self.assertEqual(self.req(port,'/api/deployments',headers=sid)[0],200)
            self.assertEqual(self.req(port,path,data)[0],403)
            old=mint()
            clock[0]+=D.BOOTSTRAP_TTL
            self.assertEqual(self.req(port,path,old)[0],403)
            old=mint()
            private(self.root/'owner-key',b'e'*64+b'\n')
            self.assertEqual(self.req(port,path,old)[0],403)
    def test_verified_browser_opens_direct_url_after_restart_without_reentering_owner_code(self):
        wall=[1796707200]
        clock=lambda:wall[0]
        controller=D.DeployControl(self.root,wall_clock=clock)
        path='/api/deployments/session'
        with started(S.server(0,deploy_control=controller)) as port:
            _,_,body=self.req(port,path,{'action':'begin-browser-bootstrap'})
            challenge=json.loads(body)['challenge']
            _,_,body=self.req(port,path,{'action':'mint-browser-bootstrap','challenge':challenge,
                'proof':hmac.new(KEY.encode(),b'ops-owner-launcher.v1:'+challenge.encode(),hashlib.sha256).hexdigest()})
            status,cookie,_=self.req(port,path,json.loads(body))
            self.assertEqual(status,200)
            self.assertIn(f'Max-Age={D.TRUSTED_BROWSER_TTL}',cookie)
            sid={'Cookie':cookie.split(';')[0]}
            status,_,body=self.req(port,'/api/deployments',headers=sid)
            self.assertEqual(status,200)
            csrf=json.loads(body)['csrf']
        wall[0]+=D.TTL+1
        with started(S.server(0,deploy_control=D.DeployControl(self.root,wall_clock=clock))) as port:
            self.assertEqual(self.req(port,'/api/deployments')[0],401)
            self.assertEqual(self.req(port,'/api/deployments',headers={**sid,'Sec-Fetch-Site':'cross-site'})[0],403)
            status,_,body=self.req(port,'/api/deployments',headers=sid)
            self.assertEqual(status,200)
            self.assertEqual(json.loads(body)['csrf'],csrf)
            self.assertEqual(self.wake(port,{**sid,'X-OPS-Deploy-CSRF':'a'*64})[0],403)
            raw=sid['Cookie']
            changed=raw[:-1]+('a' if raw[-1]!='a' else 'b')
            self.assertEqual(self.req(port,'/api/deployments',headers={'Cookie':changed})[0],401)
            wall[0]+=D.TRUSTED_BROWSER_TTL
            self.assertEqual(self.req(port,'/api/deployments',headers=sid)[0],401)
            wall[0]-=D.TRUSTED_BROWSER_TTL
            private(self.root/'owner-key',b'e'*64+b'\n')
            self.assertEqual(self.req(port,'/api/deployments',headers=sid)[0],401)

    def test_default_off_and_not_discoverable_through_heartbeat(self):
        self.assertIsNone(D.from_environment({},root=self.root))
        with started(S.server(0)) as port:
            self.assertEqual(self.req(port,'/api/deployments')[0],503)
            self.assertEqual(self.wake(port,{})[0],503)
            self.assertEqual(self.req(port,'/deployments')[0],200)
            bad={"jsonrpc":"2.0","id":71,"method":"tools/call","params":{"name":"deploy","arguments":{"target":"all"}}}
            self.assertEqual(self.req(port,'/mcp',bad)[0],403)

    def test_owner_origin_csrf_only_fixed_cycle_and_no_legacy_bypass(self):
        hits=[]
        class Cycle:
            def status(self): return {'allReady':False,'targets':[]}
            def trigger(self, target):
                if target not in ('ngs-local','worker-file'):
                    D.reject(503,'NOT_READY')
                hits.append(target)
                return {'active':{'selection':target}}
        c=D.DeployControl(self.root,cycle=Cycle())
        with started(S.server(0,deploy_control=c)) as port:
            self.assertEqual(self.req(port,'/api/deployments')[0],401)
            self.assertEqual(self.req(port,'/api/deployments/session',{'ownerKey':KEY},{'Origin':'http://wrong.invalid'})[0],403)
            self.assertEqual(self.req(port,'/api/deployments/session',{'ownerKey':KEY},{'Sec-Fetch-Site':'cross-site'})[0],403)
            self.assertEqual(self.req(port,'/api/deployments/session',{'ownerKey':'e'*64})[0],403)
            sid,data=self.auth(port)
            self.assertEqual(data['cycle'],{'allReady':False,'targets':[],'sourceComparison':'unknown'})
            self.assertEqual(self.wake(port,sid)[0],403)
            self.assertEqual(self.wake(port,{**sid,'X-OPS-Deploy-CSRF':'e'*64})[0],403)
            verified={**sid,'X-OPS-Deploy-CSRF':data['csrf']}
            for value in [
                {'action':'deploy','sha':SHA,'target':'local'},
                {'action':'wake','target':'worker-file','argv':['bad']},
                {'action':'wake','target':[]},
                {'action':'wake','target':'../../ops'},
                b'{"action":"wake","action":"wake","target":"all"}',
            ]:
                self.assertEqual(self.req(port,'/api/deployments',value,verified)[0],400)
            self.assertEqual(self.wake(port,verified,'all')[0],503)
            self.assertEqual(self.wake(port,verified,'ops')[0],503)
            code,_,body=self.wake(port,verified,'worker-file')
            self.assertEqual((code,json.loads(body)),(202,{'active':{'selection':'worker-file'}}))
            self.assertEqual(hits,['worker-file'])

    def test_one_deploy_endpoint_routes_by_latest_exact_target(self):
        hits=[]
        class Cycle:
            rows=[
                {'id':'ngs-local','state':'failed','candidateSha':SHA,
                 'retry':{'sha':SHA,'previousAttemptId':'a'*32}},
                {'id':'workflow-planner','state':'failed','candidateSha':SHA,
                 'targetRetry':{'sha':SHA,'failureSha256':'f'*64}},
                {'id':'worker-image','state':'failed','candidateSha':SHA,
                 'workerRetry':{'sha':SHA,'offerSha256':'e'*64}},
                {'id':'worker-file','state':'ready','candidateSha':SHA},
                {'id':'worker-document','state':'failed','candidateSha':SHA},
                {'id':'worker-audio','state':'running','candidateSha':SHA},
            ]
            def status(self):return {'groups':[],'targets':self.rows}
            def record(self,*value):hits.append(value);return {}
            def retry_local(self,*args):return self.record('local-retry',*args)
            def retry_worker(self,*args):return self.record('worker-retry',*args)
            def retry_target(self,*args):return self.record('target-retry',*args)
            def trigger(self,target,*,expected_sha=None):return self.record('ordinary',target,expected_sha)
        class Viewer:
            def status(self):return {'id':'ngs-viewer','state':'failed','candidateSha':SHA}
            def trigger(self,value):hits.append(('viewer',value));return {}
        control=D.DeployControl(self.root,cycle=Cycle(),viewer=Viewer())
        with started(S.server(0,deploy_control=control)) as port:
            sid,data=self.auth(port)
            verified={**sid,'X-OPS-Deploy-CSRF':data['csrf']}
            def send(target,sha=SHA,headers=verified):
                code,_,body=self.req(port,'/api/deployments',{'action':'deploy','target':target,'sha':sha},headers)
                return code,json.loads(body)
            self.assertEqual(send('workflow-planner',headers=sid)[0],403)
            self.assertEqual(send('workflow-planner',OTHER),(409,{'error':'OPS_DEPLOY_CANDIDATE_CHANGED'}))
            self.assertEqual(send('worker-document'),(409,{'error':'OPS_DEPLOY_RETRY_NOT_READY'}))
            self.assertEqual(send('ops')[0],400)
            self.assertEqual(send('worker-audio')[0],202)
            self.assertEqual(hits,[])
            for name in ('ngs-local','workflow-planner','worker-image','worker-file','ngs-viewer'):
                self.assertEqual(send(name)[0],202,name)
            self.assertEqual(send('all',None)[0],202)
            self.assertEqual(hits,[('local-retry',SHA,'a'*32),('target-retry','workflow-planner',SHA,'f'*64),
                ('worker-retry','worker-image',SHA,'e'*64),('ordinary','worker-file',SHA),('viewer',SHA),('ordinary','all',None)])

    def test_private_permissions_stale_session(self):
        clock=[1]
        class Cycle:
            def status(self): return {}
            def trigger(self, target): raise AssertionError('no execution')
        c=D.DeployControl(self.root,cycle=Cycle(),clock=lambda:clock[0])
        with started(S.server(0,deploy_control=c)) as port:
            sid,data=self.auth(port)
            clock[0]+=D.TTL
            self.assertEqual(self.wake(port,{**sid,'X-OPS-Deploy-CSRF':data['csrf']})[0],401)
            (self.root/'owner-key').chmod(0o644)
            self.assertEqual(self.req(port,'/api/deployments/session',{'ownerKey':KEY})[0],503)

    def test_prior_verified_receipts_are_read_only(self):
        class Cycle:
            def status(self): return {}
        when='2026-11-22T04:05:00Z'
        obj={'sha':SHA,'deployedAt':when}
        native={**obj,'providerSha':OTHER,'deploymentId':'release.real-42'}
        def observed(local,space):
            private(self.root/'observed.json',json.dumps({
                'schemaVersion':'ops.ngs-observed-deployments.v1','local':local,'space':space}).encode())
        observed(obj,native)
        with started(S.server(0,deploy_control=D.DeployControl(self.root,cycle=Cycle()))) as port:
            sid,data=self.auth(port)
            self.assertEqual(data['observed'],{'local':obj,'space':native})
            observed(obj,{**native,'deploymentId':'../../fake'})
            self.assertEqual(self.req(port,'/api/deployments',headers=sid)[0],503)
            self.assertNotEqual(self.req(port,'/api/deployments/native-receipt',native,headers=sid)[0],200)

    def test_owner_private_manual_opt_in_requires_exact_file(self):
        toggle=self.root/'manual-enabled'
        private(toggle,b'1\n')
        self.assertIsNotNone(D.from_environment({},root=self.root))
        self.assertIsNone(D.from_environment({'NGS_OPS_DEPLOY_ENABLED':'0'},root=self.root))
        toggle.chmod(0o644)
        self.assertIsNone(D.from_environment({},root=self.root))
        private(toggle,b'0\n')
        self.assertIsNone(D.from_environment({},root=self.root))

    def test_periodic_path_calls_the_same_cycle_sweep(self):
        stop=threading.Event()
        class Cycle:
            count=0
            def sweep(self):
                self.count+=1
                stop.set()
        cycle=Cycle()
        S.run_deploy_schedule(cycle,stop,interval=0)
        self.assertEqual(cycle.count,1)

class ViewerDeployTests(unittest.TestCase):
    def test_owner_viewer_uses_pinned_candidate_and_verifies_result_without_bulk(self):
        import fcntl
        from viewer_deploy import ViewerDeploy
        entered=threading.Event(); finish=threading.Event()
        events=[]
        class Host:
            release=OTHER
            def configured(self):return True
            def current(self):return self.release
            def candidate(self):return SHA
            def update(self,sha,_fd):
                events.append(sha);entered.set()
                if not finish.wait(2):raise OSError('simulated timeout')
                self.release=sha
        class Cycle:
            def status(self):
                return {'targets':[],'groups':[{'id':'ngs','targets':['ngs-local','ngs-space']}],
                        'allReady':False,'canDeployAll':False}
            def trigger(self,target):D.reject(503,'NOT_READY')
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve(); private(root/'owner-key',(KEY+'\n').encode())
            control=D.DeployControl(root,cycle=Cycle(),viewer=ViewerDeploy(root,Host()))
            request=DeployTests().req
            with started(S.server(0,deploy_control=control)) as port:
                headers,result=DeployTests().auth(port)
                self.assertIn('ngs-viewer',result['cycle']['groups'][0]['targets'])
                def status():
                    return json.loads(request(port,'/api/deployments',headers=headers)[2])['cycle']['targets'][0]
                def wait(s):
                    for _ in range(60):
                        row=status()
                        if row['state']==s:return row
                        threading.Event().wait(.01)
                    self.fail(f'Viewer did not reach {s}: {row}')
                before=wait('ready')
                self.assertEqual((before['currentSha'],before['candidateSha'],before['manualOnly']),(OTHER,SHA,True))
                command={'action':'deploy-viewer','target':'ngs-viewer','sha':SHA}
                mod={**headers,'X-OPS-Deploy-CSRF':result['csrf']}
                self.assertEqual(request(port,'/api/deployments',command,headers)[0],403)
                self.assertEqual(request(port,'/api/deployments',{**command,'sha':OTHER},mod)[0],409)
                self.assertEqual(request(port,'/api/deployments',{**command,'argv':['bad']},mod)[0],400)
                self.assertEqual(request(port,'/api/deployments',{'action':'wake','target':'all'},mod)[0],503)
                self.assertEqual(events,[])
                lock=root/'cycle.lock';private(lock,b'')
                with lock.open('rb') as held:
                    fcntl.flock(held,fcntl.LOCK_EX)
                    self.assertEqual(request(port,'/api/deployments',command,mod)[0],409)
                self.assertEqual(request(port,'/api/deployments',command,mod)[0],202)
                try:
                    self.assertTrue(entered.wait(2))
                    self.assertEqual(wait('running')['currentSha'],OTHER)
                    self.assertEqual(request(port,'/api/deployments',command,mod)[0],409)
                finally:finish.set()
                after=wait('current')
                self.assertEqual(after['currentSha'],SHA)
                self.assertEqual(after['observed']['sha'],SHA)
                self.assertEqual(events,[SHA])
