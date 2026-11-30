"""No launchctl or network usage: exercise signed bootstrap sequencing and idle guard."""
import json
import plistlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bootstrap_upscale_worker as boot
from mac_target_apply import TARGETS, upscale_running

HEAD='8'*40


class FakeHost:
    def __init__(self, peer, *, failure=False):
        self.peer=peer
        self.live=False
        self.calls=[]
        self.failure=failure

    def launch_report(self,label):
        return self.peer[label]

    def job(self,label):
        return self.live,321 if self.live else None

    def start(self,label,selector):
        assert plistlib.loads(selector.read_bytes())['Label']==label
        self.live=True
        self.calls.append('start')

    def wait_healthy(self,catalog,since,previous):
        self.calls.append('health')
        assert (catalog.heartbeat,previous)==('upscale-worker',None)
        if self.failure:
            raise ValueError('TARGET_HEALTH_TIMEOUT')

    def remove(self,label):
        self.live=False
        self.calls.append('remove')


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name).resolve()
        self.control=self.home/'Workspaces/OPS/runtime/deploy-control'
        self.release=self.home/'Workspaces/Workers/code/releases'/('workflows-github-'+HEAD)
        self.target=self.control/'targets/worker-upscale'
        self.selector=self.home/'Library/LaunchAgents'/(boot.CAT.label+'.plist')
        for p in (self.control/'bin',self.control/'targets',self.release,self.selector.parent,self.home/'Library/Logs/NPCGen'):
            p.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.control.chmod(0o700)
        self.release.parent.chmod(0o700)


        self.peers={}
        for name in boot.PEERS:
            cat=TARGETS[name]
            entry=self.release/cat.entry
            argv=['/node',str(entry),'--run','--db','/fixture-only']
            row=dict(Label=cat.label,ProgramArguments=argv,WorkingDirectory=str(entry.parent))
            fn=self.selector.parent/(cat.label+'.plist')
            fn.write_bytes(plistlib.dumps(row));fn.chmod(0o600)
            report='\targuments = {\n'+''.join('\t\t'+a+'\n' for a in argv)+'\t}\n\tworking directory = '+row['WorkingDirectory']+'\n'
            self.peers[cat.label]=(123,report)
        for name in ('mac_target_apply.py','prepare_ngs_release.py','planner_cutover.py'):
            path=self.control/'bin'/name
            path.write_bytes(b'private signed fixture');path.chmod(0o600)

    def run_boot(self, host, count=0):
        with patch.multiple(boot,tracked_targets=lambda *a: {},assemble_source=lambda *a:self.release,
                            _exact_source=lambda *a:'a'*64,verify_worker_runtime=lambda *a:None,
                            running_count=lambda *a:count):
            return boot.bootstrap(self.home,self.control,HEAD,host=host,
                                  acquire=lambda _:dict(head=HEAD,verified={'proof':{'headSha':HEAD}}),
                                  read_main=lambda _:HEAD,fetch=lambda *a:self.home)

    def test_first_install_records_exact_release_only_after_fresh_health(self):
        host=FakeHost(self.peers)
        result=self.run_boot(host)
        self.assertEqual(result['sha'],HEAD)
        self.assertEqual(host.calls,['start','health'])
        self.assertEqual(plistlib.loads(self.selector.read_bytes())['ProgramArguments'][1],str(self.release/boot.CAT.entry))
        self.assertEqual(json.loads((self.target/'observed.json').read_bytes())['sha'],HEAD)
        self.assertFalse((self.target/'last-result.json').exists())
        with self.assertRaisesRegex(ValueError,'ALREADY_CONFIGURED'):
            self.run_boot(host)

    def test_health_failure_rolls_back_no_selector_or_observation(self):
        host=FakeHost(self.peers,failure=True)
        with self.assertRaisesRegex(ValueError,'HEALTH_TIMEOUT'):
            self.run_boot(host)
        self.assertEqual(host.calls,['start','health','remove'])
        self.assertFalse(self.selector.exists())
        self.assertFalse((self.target/'observed.json').exists())

    def test_running_jobs_prevent_first_bootstrap(self):
        host=FakeHost(self.peers)
        with self.assertRaisesRegex(ValueError,'WORK_PENDING'):
            self.run_boot(host,count=1)
        self.assertEqual(host.calls,[])
        self.assertFalse(self.selector.exists())

    def test_upscale_drain_only_matches_upscale_regardless_of_planner_worker_label(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE workflow_tasks(task_type,status)')
            db.execute("INSERT INTO workflow_tasks VALUES('media.sequence.publish','running')")
            db.execute("INSERT INTO workflow_tasks VALUES('npc.animation-render-upscale','pending')")
            self.assertFalse(upscale_running(db))
            db.execute("UPDATE workflow_tasks SET status='running' WHERE task_type='npc.animation-render-upscale'")
            self.assertTrue(upscale_running(db))
