# Mac OPS browser link

The page never asks a human to paste the owner key. An already verified
browser profile opens the deployment page directly. An unverified profile
can click the local Mac link to open the existing owner launcher, which
proves access to the private key without sending that key to the browser.
Browser and OS policy may show a first-use confirmation to launch an app.

Before deploying the matching OPS UI, build and register the bridge in the
owner's Applications directory on the Mac:

```sh
/bin/sh ops-service/deploy/build-ops-owner-browser-link.sh "$HOME/Applications"
```

If the installed command-line linker is older than the default SDK, set
`SDKROOT` to a compatible installed macOS SDK for this build only.

The app only opens the existing `OPS 배포 열기.app` from that same account.
It does not pass any profile, command, file path or deploy target from the
web page. The established CLI session endpoint, owner checks, cross-origin
checks and CSRF checks are unchanged.

Verify the first-time path from a fresh browser profile and verify that a
new tab in the trusted profile opens `http://127.0.0.1:8090/deployments`
without a separate launch. Do not mark the feature deployed on the basis
of the UI build alone.
