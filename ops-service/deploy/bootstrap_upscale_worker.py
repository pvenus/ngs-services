#!/opt/homebrew/bin/python3.12
"""One-time, signed-source OPS bootstrap. No fake baseline or deploy receipt."""
from datetime import datetime, timezone
import os
from pathlib import Path
import plistlib
import re
import shutil
import sys
import tempfile

from github_target_candidate_evidence import acquire_target_candidate, canonical_target_main
from mac_target_apply import LaunchHost, TARGETS, upscale_selector
from prepare_ngs_release import SHA, atomic_write, json_bytes, matches, need, private_directory
from prepare_ops_candidates_once import fetch_git, fixed_git_settings, loaded_image_selector, running_count
from prepare_service_targets import WORKERS, assemble_source, tracked_targets
from prepare_worker_candidates import _exact_source, verify_worker_runtime, _runner, lock

TARGET='worker-upscale'
CAT=TARGETS[TARGET]
PEERS=('worker-animation','worker-postprocess')


def bootstrap(home, control, head, *, acquire=acquire_target_candidate, read_main=canonical_target_main,
              fetch=fetch_git, host=None):
    need(matches(SHA,head),'UPSCALE_BOOTSTRAP_SHA_INVALID')
    host=host if host is not None else LaunchHost(os.getuid())
    home,control=Path(home),Path(control)
    private_directory(control)
    trusted=control/'bin'
    private_directory(trusted)
    worker_dir=control/'targets'/TARGET
    releases=home/'Workspaces/Workers/code/releases'
    database=home/'Workspaces/Workers/data/workflow-planner/workflow.sqlite'
    selector=home/'Library/LaunchAgents'/(CAT.label+'.plist')
    support=('prepare_ngs_release.py','planner_cutover.py')
    private_directory(releases)
    need(read_main(WORKERS)==head,'UPSCALE_BOOTSTRAP_MAIN_ADVANCED')
    proof=acquire(WORKERS)
    need(proof is not None and proof['head']==head and proof['verified']['proof']['headSha']==head,
         'UPSCALE_BOOTSTRAP_PROOF_UNAVAILABLE')
    with tempfile.TemporaryDirectory(prefix='.upscale-objects-',dir=control) as safe, fixed_git_settings():
        repo=fetch(WORKERS,Path(safe)/'workers',head)
        tracked=tracked_targets(proof['verified'],repo)
        with lock(control/'prepare-workers.lock',create=True),lock(control/'cycle.lock',create=True):
            need(not os.path.lexists(control/'active.json') and not os.path.lexists(selector)
                 and host.job(CAT.label)==(False,None),'UPSCALE_BOOTSTRAP_ALREADY_CONFIGURED')
            if not worker_dir.exists():
                worker_dir.mkdir(mode=0o700)
            private_directory(worker_dir)
            for name in ('observed.json','last-result.json','ready.json','candidate.json','worker-source-decision.json'):
                need(not os.path.lexists(worker_dir/name),'UPSCALE_BOOTSTRAP_ALREADY_CONFIGURED')
            release=releases/('workflows-github-'+head)
            # Both peers must already use this signed release. Reuse only that exact,
            # byte-verified tree; never overwrite an active installed package.
            if not os.path.lexists(release):
                need(assemble_source(proof['verified'],repo,releases)==release,'UPSCALE_BOOTSTRAP_RELEASE_PATH')
            _exact_source(release,tracked)
            for name in PEERS:
                cat=TARGETS[name]
                selected=home/'Library/LaunchAgents'/(cat.label+'.plist')
                from prepare_ngs_release import private_file
                private_file(selected)
                raw=selected.read_bytes()
                saved=plistlib.loads(raw)
                argv=saved['ProgramArguments']
                pid,report=host.launch_report(cat.label)
                need(saved['Label']==cat.label and argv[1]==str(release/cat.entry)
                     and pid and loaded_image_selector(report,argv,saved['WorkingDirectory'])
                     and selected.read_bytes()==raw,'UPSCALE_BOOTSTRAP_PEERS_NOT_CURRENT')
            need(not any(running_count(database,role) for role in ('animation','upscale')),
                 'UPSCALE_BOOTSTRAP_WORK_PENDING')
            logs=home/'Library/Logs/NPCGen'
            need(logs.is_dir() and logs.resolve()==logs and logs.stat().st_uid==os.getuid(),
                 'UPSCALE_BOOTSTRAP_LOG_DIR')
            node=argv[0] # Exact current peer from the same signed release.
            entry=release/CAT.entry
            plist=dict(Label=CAT.label,ProgramArguments=[node,str(entry),'--run','--db',str(database)],
                       WorkingDirectory=str(entry.parent),RunAtLoad=True,KeepAlive=True,ThrottleInterval=10,
                       ExitTimeOut=95,StandardOutPath=str(logs/'workflow-upscale-worker.stdout.log'),
                       StandardErrorPath=str(logs/'workflow-upscale-worker.stderr.log'))
            need(upscale_selector(plist,home/'Workspaces'),'UPSCALE_BOOTSTRAP_SELECTOR')
            verify_worker_runtime(TARGET,plist)
            # Do not replace a helper with an unverified earlier copy.
            for name in ('run-once',*support):
                source=trusted/('mac_target_apply.py' if name=='run-once' else name)
                intended=source.read_bytes()
                path=worker_dir/name
                if os.path.lexists(path):
                    from prepare_ngs_release import private_file
                    private_file(path)
                    need(path.read_bytes()==intended,'UPSCALE_BOOTSTRAP_RUNNER_DRIFT')
                else:
                    atomic_write(path,intended)
                    path.chmod(0o500)
            _runner(TARGET,worker_dir,trusted)
            need(read_main(WORKERS)==head,'UPSCALE_BOOTSTRAP_MAIN_ADVANCED')
            selector_bytes=plistlib.dumps(plist)
            atomic_write(selector,selector_bytes)
            try:
                since=datetime.now(timezone.utc)
                host.start(CAT.label,selector)
                host.wait_healthy(CAT,since,None)
                need(selector.read_bytes()==selector_bytes,'UPSCALE_BOOTSTRAP_SELECTOR_CHANGED')
                observed={'sha':head,'deployedAt':datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}
                atomic_write(worker_dir/'observed.json',json_bytes(observed))
            except BaseException:
                # Fail closed, never remove an unrecognized replacement.
                if selector.read_bytes()==selector_bytes:
                    if host.job(CAT.label)[0]:
                        host.remove(CAT.label)
                    need(host.job(CAT.label)==(False,None),'UPSCALE_BOOTSTRAP_ROLLBACK_UNCONFIRMED')
                    selector.unlink()
                raise
            return {'target':TARGET,**observed,'state':'deployed','health':'verified'}


if __name__=='__main__':
    try:
        need(len(sys.argv)==3 and sys.argv[1]=='--commit','UPSCALE_BOOTSTRAP_ARGUMENTS')
        home=Path.home()
        print(json_bytes(bootstrap(home,home/'Workspaces/OPS/runtime/deploy-control',sys.argv[2])).decode().strip())
    except Exception as error:
        code=str(error)
        print(code if re.fullmatch(r'(?:UPSCALE|WORKER|TARGET|GITHUB)_[A-Z_]+',code) else 'UPSCALE_BOOTSTRAP_REFUSED',
              file=sys.stderr)
        raise SystemExit(1)
