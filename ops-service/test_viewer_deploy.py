from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import viewer_deploy as v


class ViewerUpdaterAdapterTests(unittest.TestCase):
    def test_official_script_call_rejects_a_ref_that_moves_after_the_clone(self):
        expected='a'*40
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            called=root/'past-probe'
            git=root/'git'
            plist=root/'fixture-plist';plist.write_bytes(b'fixture')
            node=root/'node'
            node.write_text(f"""#!/bin/sh
[ "$2" = --port ] && [ "$3" = 5281 ] || exit 12
git -C "$PWD/" ls-remote --exit-code {v.UPSTREAM} {v.REF} || exit 43
: > {called}
""")
            node.chmod(0o500)
            class Host(v.ViewerHost):
                @property
                def plist(self):return plist
                def node(self):return node
                def candidate(self):return expected
                def current(self):return expected
                def git(self,args,env,timeout=25):
                    if args[0]=='clone':
                        checkout=Path(args[-1]); (checkout/'ngs-viewer').mkdir(parents=True)
                        (checkout/'ngs-viewer/update-macos.mjs').touch()
                        assert args[-2]==v.UPSTREAM and args[args.index('--branch')+1]==v.BRANCH
                        return ''
                    if args[-2:]==['rev-parse','HEAD']:return expected+'\n'
                    raise AssertionError(args)
            with (root/'lock').open('wb') as lock,patch.object(v,'GIT',str(git)):
                for actual in ('b'*40,expected):
                    git.unlink(missing_ok=True)
                    git.write_text(f"#!/bin/sh\nprintf '%s\\t%s\\n' '{actual}' '{v.REF}'\n")
                    git.chmod(0o500)
                    if actual!=expected:
                        with self.assertRaisesRegex(v.ViewerError,'VIEWER_UPDATE_FAILED'):
                            Host().update(expected,lock.fileno())
                        self.assertFalse(called.exists())
                    else:
                        Host().update(expected,lock.fileno())
                        self.assertTrue(called.exists())

    def test_no_configuration_is_reported_without_fetch(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            host=v.ViewerHost(home=root)
            self.assertFalse(host.configured())
            self.assertEqual(v.ViewerDeploy(root,host).status()['state'],'not_configured')

    def test_transient_restore_retries_only_the_unchanged_prior_service(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory).resolve(); plist=root/'service'; plist.write_bytes(b'saved')
            prior='a'*40; clone='b'*40; invocations=[]; probe=iter([None,None,prior])
            class Host(v.ViewerHost):
                @property
                def plist(self):return plist
                def current(self):return next(probe)
            def ctl(argv,**options):
                invocations.append(tuple(argv))
                class Return:
                    returncode=5
                return Return()
            with patch.object(v.time,'sleep'),patch.object(v.subprocess,'run',side_effect=ctl):
                self.assertTrue(Host()._restore(b'saved',prior,{}))
                self.assertEqual([args[1] for args in invocations],['print','bootstrap','print','bootstrap'])
                self.assertTrue(all(args[2].startswith('gui/') for args in invocations))
                invocations.clear()
                plist.write_bytes(b'changed')
                self.assertFalse(Host()._restore(b'saved',clone,{}))
                self.assertEqual(invocations,[])
