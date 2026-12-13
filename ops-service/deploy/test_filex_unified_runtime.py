import copy
import json
from pathlib import Path
import plistlib
from tempfile import TemporaryDirectory
import unittest

from filex_unified_runtime import (NAME, PROJECT, VOLUMES, CutoverFailure, ManagedHost, compose,
                                   cutover, guard_mounts, registry, render_pds, loaded_backend_selector,
                                   prove_backend_predecessor)
from prepare_ngs_release import Refused, digest, json_bytes

IMAGE = 'sha256:' + 'f'*64
REGISTRY = json.dumps({'schemaVersion':'ngs.filex-writer-scopes.v1','scopes':[
    {'id':i, 'folder':folder, 'credential':key, 'profile':i}
    for i,folder,key in [('npc','npcs','npc'),('concept','concept','concept'),
                       ('motion','motion-presets','motion'),('media','media-artifacts','media'),
                       ('audio','audio','concept'),('props','props','concept')]]})


def container():
    o = compose(IMAGE, REGISTRY)
    service = o['services'][NAME]
    return {'Name':'/'+PROJECT+'-'+NAME+'-1','Image':IMAGE,
            'Config':{'Labels':{'com.docker.compose.project':PROJECT,'com.docker.compose.service':NAME},
                      'User':'501:20','Cmd':['python','-B','/app/server.py'],'WorkingDir':'/app','Env':[]},
            'HostConfig':{'ReadonlyRootfs':True,'Privileged':False,'CapDrop':['ALL'],
                          'SecurityOpt':['no-new-privileges:true'],'RestartPolicy':{'Name':'unless-stopped'},
                          'PortBindings':{'8093/tcp':[{'HostIp':'127.0.0.1','HostPort':'8095'}]}},
            'NetworkSettings':{'Networks':{PROJECT+'_writer_loopback':{}}},
            'Mounts':[{'Type':x['type'],'Destination':x['target'],'Source':x['source'],
                       'Name':o['volumes'][x['source']]['name'] if x['type']=='volume' else '',
                       'RW':not x['read_only']} for x in service['volumes']]}


class Fake:
    def __init__(self, fail=None):
        self.calls=[]
        self.pds='legacy'
        self.writers='legacy'
        self.failed=False
        self.fail=fail
        self.journal=False

    def __getattr__(self, method):
        def action(*args):
            self.calls.append(method)
            if method=='arm': self.journal=True
            if method=='pause_backend': self.pds=None
            if method in ('stop_legacy','stop_writer'):
                assert self.pds is None
                if method=='stop_legacy' or self.writers=='new': self.writers=None
            if method=='start_writer':
                assert self.pds is None and self.writers is None
                self.writers='new'
            if method=='restore_legacy':
                assert self.pds is None and self.writers in (None,'legacy')
                self.writers='legacy'
            if method=='start_backend': self.pds=self.writers
            if method=='commit': assert self.pds==self.writers=='new'
            if method in ('commit','clear_rolled_back'): self.journal=False
            if method==self.fail and not self.failed:
                self.failed=True
                raise TimeoutError('ambiguous applied/response lost')
            return object()
        return action


class UnifiedFilex(unittest.TestCase):
    def test_backend_health_proves_current_npc_writer_and_pinned_delete(self):
        pin='1'*64
        design='/v1/npcs/ownership/workflow-design/readiness'
        delete='/v1/storage/delete-target/npc-design-variant'
        prop='/v1/props/ownership/workflow-package'
        body={'/health':{'filexWriterScopesSha256':pin},
              design:{'enabled':True,'schemaVersion':'workflow.npc-design-write'},
              delete:{'enabled':True,'schemaVersion':'workflow.single-target-delete.v1',
                      'roots':['canonical-files/binari/npcs/design-variants']},
              prop:{'enabled':True}}
        class Launch:
            def wait_healthy(self,target,started,pid):self.waited=pid
            def get(self,port,path):
                assert port==8030
                return json_bytes(body[path])
        host=object.__new__(ManagedHost)
        host.launch=Launch()
        host.prove_backend({'pdsSha256':pin},{'pid':123})
        self.assertEqual(host.launch.waited,123)
        for key,value in [
            ('/health',{'filexWriterScopesSha256':'2'*64}),
            (design,{'enabled':True,'schemaVersion':'wrong'}),
            (delete,{**body[delete],'roots':['canonical-files/binari/npcs']}),
            (prop,{'enabled':False}),
        ]:
            old=body[key];body[key]=value
            with self.subTest(key=key),self.assertRaisesRegex((Refused,ValueError),'FILEX_PDS_WRITER_PROOF'):
                host.prove_backend({'pdsSha256':pin},{'pid':123})
            body[key]=old

    def test_generated_scopes_and_four_readonly_existing_tokens(self):
        o=compose(IMAGE,REGISTRY)
        self.assertEqual(set(o['services']),{NAME})
        self.assertEqual({x['name'] for x in o['volumes'].values()},set(VOLUMES.values()))
        self.assertEqual(sum(x['type']=='bind' for x in o['services'][NAME]['volumes']),6)
        guard_mounts(container(), REGISTRY)

    def test_one_array_extends_compose_and_pds_binding(self):
        rows=json.loads(REGISTRY)
        rows['scopes'].append({'id':'new-motion','folder':'new-motion','credential':'motion','profile':'motion'})
        raw=json.dumps(rows)
        policy=json.dumps({'schemaVersion':'ops.filex-writer-credentials.v1',
                           'credentials': {k:'/tmp/private/'+k for k in VOLUMES}})
        config=json.loads(render_pds(raw,policy))
        self.assertEqual(config['scopes'][-1],{'id':'new-motion','tokenFile':'/tmp/private/motion'})
        targets=[x['target'] for x in compose(IMAGE,raw)['services'][NAME]['volumes']]
        self.assertIn('/canonical/new-motion',targets)

    def test_backend_selector_matches_configured_workdir_or_exact_absence(self):
        path='/private/registered.plist'
        original={'ProgramArguments':['/usr/python','/project/runtime/stack.py','--storage-root','/project/data']}
        args='\n'.join('\t\t'+a for a in original['ProgramArguments'])
        raw='\tpath = '+path+'\n\targuments = {\n'+args+'\n\t}\n'
        cwd='\tworking directory = /project/runtime\n'
        self.assertTrue(loaded_backend_selector(raw,original,path))
        self.assertFalse(loaded_backend_selector(raw+cwd,original,path))
        self.assertFalse(loaded_backend_selector(raw,original,'/not-registered.plist'))
        original['WorkingDirectory']='/project/runtime'
        self.assertTrue(loaded_backend_selector(raw+cwd,original,path))
        self.assertFalse(loaded_backend_selector(raw,original,path))
        self.assertFalse(loaded_backend_selector(raw+cwd+cwd,original,path))

    def test_only_exact_independently_deployed_backend_release_can_advance_filex_predecessor(self):
        with TemporaryDirectory() as directory:
            home=Path(directory).resolve()
            control=home/'control'
            witness=control/'targets'/'backend-stack'/'last-result.json'
            witness.parent.mkdir(parents=True,mode=0o700)
            def private(path,value):
                path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
                path.write_bytes(value);path.chmod(0o600)
            old,new='1'*40,'2'*40
            root=home/'Workspaces/BackendServices/code/releases'
            def entry(sha):
                release=root/('ngs-services-github-'+sha)
                release.mkdir(parents=True,mode=0o700)
                path=release/'runtime'/'stack.py'
                private(path,b'# fixture')
                return str(path)
            old_entry,new_entry=entry(old),entry(new)
            pds=control/'filex-writer-prepared'/(old+'.pds-scopes.json')
            healthy=b'bound scope fixture';private(pds,healthy)
            def selector(path):
                return {'Label':'com.projectbs.backend-stack','ProgramArguments':['/opt/homebrew/bin/python3.12',path,
                    '--storage-root',str(home/'Workspaces/PDS/data')],
                    'EnvironmentVariables':{'PDS_FILEX_WRITER_CONFIG':str(pds),'UNCHANGED':'value'}}
            paired=plistlib.dumps(selector(old_entry));current=selector(new_entry)
            applied={'sha':old,'backendSelectorSha256':digest(paired),'pdsSha256':digest(healthy),
                     'deployedAt':'2026-11-24T16:45:08.485540+00:00'}
            receipt={'schemaVersion':'ops.deploy-target-result.v1','target':'backend-stack','state':'deployed',
                     'attemptedSha':new,'finishedAt':'2026-11-24T17:29:10Z',
                     'observed':{'sha':new,'deployedAt':'2026-11-24T17:29:10Z'}}
            prove_backend_predecessor(home,control,paired,applied)  # exact old case requires no independent receipt
            private(witness,json_bytes(receipt))
            prove_backend_predecessor(home,control,plistlib.dumps(current),applied)
            for change in (
              lambda v:v['EnvironmentVariables'].update(UNCHANGED='drift'),
              lambda v:v['EnvironmentVariables'].update(PDS_FILEX_WRITER_CONFIG='/not/scoped.json'),
              lambda v:v['ProgramArguments'].__setitem__(0,'/not/pinned/python'),
              lambda v:v['ProgramArguments'].__setitem__(1,'/not/deployed/runtime/stack.py'),
              lambda v:v['ProgramArguments'].__setitem__(3,'/not/storage'),
            ):
                edited=copy.deepcopy(current);change(edited)
                with self.assertRaises(Refused):
                    prove_backend_predecessor(home,control,plistlib.dumps(edited),applied)
            for changed in ({'state':'failed'},{'attemptedSha':'3'*40},{'observed':{
                             'sha':new,'deployedAt':'2026-11-24T15:00:00Z'}}):
                private(witness,json_bytes({**receipt,**changed}))
                with self.assertRaises(Refused):
                    prove_backend_predecessor(home,control,plistlib.dumps(current),applied)
            private(witness,json_bytes(receipt));private(pds,b'independent scope drift')
            with self.assertRaises(Refused):
                prove_backend_predecessor(home,control,plistlib.dumps(current),applied)

    def test_scope_path_ambiguity_rejected(self):
        r=json.loads(REGISTRY)
        for v in ('../anything','npcs','bad folder'):
            a=copy.deepcopy(r)
            a['scopes'][5]['folder']=v
            with self.assertRaises(Refused):
                registry(json.dumps(a))

    def test_live_container_guard_refuses_extra_wrong_or_wider_mounts(self):
        for change in (
          lambda m:m['Mounts'].append({'Destination':'/canonical','Type':'bind','Source':'/','RW':True}),
          lambda m:m['Mounts'][0].update(Source='/other/npcs'),
          lambda m:m['Mounts'][-1].update(RW=True),
          lambda m:m['HostConfig']['PortBindings']['8093/tcp'][0].update(HostIp='0.0.0.0'),
          lambda m:m['Config']['Env'].append('WRITER_SCOPE=concept'),
        ):
            m=container()
            change(m)
            with self.assertRaises(Refused):
                guard_mounts(m,REGISTRY)

    def test_success_proves_all_dependent_health_then_records(self):
        h=Fake()
        cutover(h,{})
        self.assertEqual((h.pds,h.writers,h.journal),('new','new',False))
        self.assertEqual(h.calls, ['capture','arm','pause_backend','prove_backend_held','stop_legacy',
                                   'prove_writers_held','select_writer','start_writer','prove_writer',
                                   'select_backend','start_backend','prove_backend','prove_writer','commit'])

    def test_ambiguous_stops_or_new_health_failure_restore_exact_old_state(self):
        for action in ('pause_backend','stop_legacy','start_writer','start_backend','prove_backend'):
            with self.subTest(action=action):
                h=Fake(action)
                with self.assertRaises(CutoverFailure) as thrown:
                    cutover(h,{})
                self.assertEqual(thrown.exception.rollback,'restored')
                self.assertEqual((h.pds,h.writers,h.journal),('legacy','legacy',False))
                self.assertLess(h.calls.index('prove_successor_held'),h.calls.index('restore_legacy'))

    def test_no_old_writer_started_if_candidate_stop_unproved(self):
        h=Fake('start_backend')
        def denied(*args):
            raise ValueError('still holding the listener')
        h.stop_writer=denied
        with self.assertRaises(CutoverFailure) as thrown:
            cutover(h,{})
        self.assertEqual(thrown.exception.rollback,'failed')
        self.assertEqual((h.pds,h.writers,h.journal),(None,'new',True))
        self.assertNotIn('restore_legacy',h.calls)
