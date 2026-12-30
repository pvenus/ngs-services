# Mac-only NGS deployment (current)

The Mac candidate runner verifies GitHub main directly, runs pinned local CI and records the genuine local validation digest. Legacy GitHub Actions receipts remain readable only for archived rollback history. Space and Viewer are retired operational targets; their stored records remain intact. NGS reads canonical Filex data and keeps the existing request queue. Explicit one-time helper migration: `tools/release/install-mac-local-ci.py PLATFORM_MAIN_SHA SERVICES_MAIN_SHA` after both reviewed commits are on GitHub main. This migration backs up and updates actual helper pins, never fabricates readiness or deployment receipts.

# Verify a prepared NGS Local release

`prepare_ngs_release.py` is a private OPS-side library, not a deployment job.
`verified_main_candidate(github)` checks current GitHub main, the exact push
workflow/run/attempt, authenticated artifact metadata, outer ZIP checksum, and
the immutable inner Local TAR and source manifest. Its injected transport
supports offline fixtures; the optional `GitHubEvidence` adapter requires an
already-configured absolute gh executable. It does not set up credentials.

Once a separate preparer has created the owner-private release and execution
trees and installed the locked dependencies, `write_prepared` verifies both
before atomically writing the Mac-only ready receipt. It neither applies a
release nor publishes Space. No polling or live integration is installed.

Run offline tests:
```sh
PYTHONPATH=ops-service/deploy python3 -B -m unittest discover -s ops-service/deploy -p test_prepare_ngs_release.py
```

## Fixed Mac target updater

`mac_target_apply.py` is staged source for a private `targets/<id>/run-once`
(install as executable; its only sibling import is the trusted, private
`prepare_ngs_release.py`). It accepts only the cycle's two named inputs from
the environment, no argv. It does not fetch or prepare unverified source.
The upstream preparer must verify and install the exact archive, and supply
an owner-private `candidate.json` containing exactly:

- `schemaVersion`: `ops.mac-target-candidate.v1`
- `target`, `sha`, `archiveSha256`: exact verified dispatch values
- `treeSha256`: digest from `prepare_ngs_release.tree_sha(installed)`
- `expectedPriorPlistSha256`: prior selector hash acquired during preparation

Worker releases are `~/Workspaces/Workers/code/releases/workflows-github-<sha>`
and backend releases are
`~/Workspaces/BackendServices/code/releases/ngs-services-github-<sha>`.
Only fixed checked-in catalog entries are accepted. Local process restart
preserves private runtime configuration, databases, models, and other plist
values; only the known release-root arguments change. Unsupported release
layouts, unexpected prior release references, and unsupported dependency
symlinks fail closed. Fresh OPS heartbeat for the new process (all workers
and RS) or seven existing loopback health endpoints (backend stack) is required
before the runner emits a deployed receipt. On failed startup, it restores the
exact prior selector and verifies service recovery; it never emits a success
receipt for rollback. Planner is deliberately unsupported until it has an
independent readiness probe. This code does not install or run any live updater.

## Mac service and worker apply adapter

The detached OPS self-updater does not deploy any of these. OPS runs the fixed
`mac_target_apply.py` adapter for six workers, RS, and the seven-child backend
stack. It changes only the fixed LaunchAgent source pins; runtime configuration,
DB paths and model paths are preserved. It records success only after the new
process has a fresh heartbeat or, for the stack, all seven health endpoints
are healthy. Failure attempts to restore the old plist and verify it again.

Use the exact target's trusted candidate manifest and installed-tree digest.
The hosted `prepare-service-targets.yml` and `prepare-worker-targets.yml`
workflows report source readiness only. They do not provision private runtime
config, build native dependencies or automatically publish `ready.json`.
An OPS runner has to be prepared and pinned locally before a target is eligible.
Do not enable the timer or provision readiness until that target has a safe
cutover for active work, verified runtime dependencies, and a successful
isolated apply and rollback check. Planner remains listed but unconfigured
until its independent health check is available. Space has its own separate
publisher and is not handled by this Mac adapter.

### Services and worker static target proof

`prepare_service_targets.py` is a staging library, never a launcher or
network transport. The operator must read the exact canonical main ref,
matching workflow, successful main push run and artifact metadata from
GitHub, download the exact artifact ZIP, and confirm main did not advance
before publishing any state. `verify_target_artifact` checks the canonical
repo/run/attempt/ZIP digest and the single data-free `release.json`.
`tracked_targets` binds it to exact reviewed Git object IDs, fixed entrypoints
and source counts. `assemble_source` creates a new private source release from
those Git blobs only. It never starts code, copies a runtime tree or reads
private worker bindings. Existing releases are not overwritten.

For Request Service, `request_candidate` verifies every staged file, pins
the exact existing selector and required storage/startup module bytes, and
generates the existing private `candidate.json` DTO without publishing it.
Folder/data paths, the inbox, and all operators’ configuration stay in place.
The seven-service backend stack is verified as a single source target, not
seven deployment switches. Its actionable readiness still needs runtime and
dependency compatibility proof, particularly the existing private Filex/PDS
bindings and all seven listener/health checks.

`verify_equivalent` compares tracked non-documentation source bytes to the
present selected release and rejects unrelated visible files; it is neither
a health report nor an observed Git revision change. The trusted local
coordinator can record `equivalent_record` in its private target directory
bound to the observed prior source and exact selector. Do not write a ready
record or deployment timestamp for equivalent code. Service/worker target
publication is separate from source verification and stays in the supported
private OPS runtime, not a repository checkout.

## Automatic NGS Local preparation only

`prepare_ngs_local_once.py` is a fixed, no-arguments, noninteractive preparation
entrypoint. It verifies the current canonical `pvenus/ngs-platform` main and
its successful CI artifact, uses only the separately reviewed native Mac
assembler and existing owner-private offline cache, then registers its exact
SHA in the existing **NGS Local** button lane. It cannot invoke the apply
adapter, change a selector, start or stop a service, publish Space, or update
OPS itself. An already selected or already ready exact SHA returns without
downloading or assembling again.

Provision copies of the preparer and `prepare_ngs_release.py` (0600) in
`~/Workspaces/OPS/runtime/deploy-control/bin`. In the same directory install
(0600) the exact `tools/ops-deploy/assemble_mac_release.py` from reviewed
NGS commit `2395719a30c6ea83d2306992409ecd039a70b229`, SHA-256
`959547928ccafe7a27f6d05e0649ba6e24d770feaba3ea8a63b961d777765547`.
The preparer checks those assembler bytes before importing them. Supply the
already approved owner-private (0700) npm cache at
`deploy-control/ngs-local-npm-cache`; do not let the assembler install
online or run dependency lifecycle scripts.

The Mac acquires the artifact directly; no Dot automation, connector handoff,
`gh` session, external mirror, token file or fallback credential is used.
The owner must manually enroll a **fine-grained** GitHub PAT restricted to
`pvenus/ngs-platform` and **Actions: read** (GitHub's mandatory Metadata
permission is implicit). The public main-ref read is unauthenticated.
The fixed login Keychain generic-password identifiers are:

- Service: `com.vinus.ops.ngs-local.github-actions-read`
- Account: `pvenus/ngs-platform`

Put the value directly into the login Keychain using the secure password
prompt or Keychain Access; do not put the value in chat, an argv string,
shell history, or an environment variable. Grant access only to the fixed
`/usr/bin/security` application, not all applications. This code does not
create/modify/unlock a Keychain or provision credentials. Keychain reads and the
fixed Actions REST URLs are bound to this repo only. The verified API's sole
artifact redirect is limited to GitHub Actions' known HTTPS artifact hosts.
The cross-origin GET does **not** send Authorization, cookies, referrer, or
allow any further redirect. The existing exact digest/size and run/main checks
still apply.

Place the reviewed companion `github_actions_keychain.py` and optional
`check_ngs_local_github_auth.py` into the same private bin directory as the
preparer and verifier (0600). Install the separate, no-arguments 300-second
LaunchAgent from the source template only after review, with private working
directory and fixed entry path. It never wakes or changes the OPS self-update
agent or the existing NGS deploy button runner. No source publication or
checkout installs the timer. Do not run the former Dot timer for this lane.

Run prep with `/opt/homebrew/bin/python3.12 -B -u <fixed-bin>/prepare_ngs_local_once.py`.
The private status at `deploy-control/ngs-local-preparation-status.json` has a
bounded fixed schema: `ready` (with exact candidate SHA/outcome), `pending`,
`auth_missing`, `auth_locked_or_denied`, `auth_rejected`, or `blocked`.
It contains only safe error codes, never GitHub responses or signed URLs.
An already-selected, already-ready or already-attempted SHA does not acquire
the credential or download again. Past failures are not rearmed.
Use the fixed no-arguments `check_ngs_local_github_auth.py` to deliberately
test the exact authorized artifact read even for an unchanged main; the probe
does not assemble, register or write status. Only
`artifact_read_verified` proves full CI ZIP access.

Public main movement, changed plist/runner, active or uncertain deploy,
partial packages and npm-cache misses do not produce new readiness. Review
incomplete private staging manually; do not remove an apply attempt marker or
overwrite a staged tree. Polling never clears prior deployed observations.

Tests: `python3 -B -m unittest discover -s ops-service/deploy -p 'test_prepare_ngs_local_once.py'`.

## Local NGS deployment failure diagnostics

The fixed Local target adapter sends only whitelisted native stage/reason codes
and separately recorded recovery status; it does not expose or retain raw
stderr, service output, absolute paths or user data. OPS shows exact prior
legacy recovery separately as `원인 미기록` when a durable old `rolled-back`
record had no diagnostic. A missing or unconfirmed recovery is not shown as
verified. Automatic and ordinary deployment paths still refuse replay of a failed SHA.

The diagnostic source change alone installs nothing. A native runner update
and fixed adapter update require the reviewed package and existing runtime
provisioning. Do not edit or remove an old failed result to retry it.

## Explicit Local NGS same-candidate retry

Only the owner-authenticated Local row can submit a retry after a durable,
verified rollback or a proven preflight failure that never armed cutover. For
a preflight failure, the staged archive and current selector must still match
and no native result, saved selector, or attempts ledger may exist. The next
explicit retry runs the normal first native attempt. Its command pins the current registered SHA and the latest
failed native attempt (`initial` for the old first attempt). The OPS cycle
creates a new unique attempt ID and keeps a private copy of the preceding OPS
result before launching. The native runner re-verifies the unchanged prepared
release, previous attempt, archived selector, and live health under its
deployment lock. Rollback retry results stay under their own native attempt directories.

The Local OPS adapter pauses only the recognized, running NGS Home LAN proxy
before invoking the native deployer. It restores that same LaunchAgent after
the native process returns, including on native failure or rollback. If the
job was not loaded, it stays unloaded. Failed proxy stop/restore is displayed
separately. The Viewer and OPS LAN proxy are not targets of this operation.
Ordinary deploy, Deploy All, and scheduled preparation cannot retry. An
unconfirmed result, failed rollback, stale click, or newer candidate does not
authorize another launch. Do not remove or rename any attempt files.

For a reviewed rollout, install the retry-aware fixed Local `run-once`
adapter and `bin/ngs-mac-apply` (from the paired native runner change), then
publish the owner-private (0600) `targets/ngs-local/retry-runner.json`
with exactly `schemaVersion: "ops.ngs-local-retry-runner.v1"`,
`adapterSha256`, and `nativeSha256` (the reviewed executable SHA-256s).
Both executable pins must match at admission; the adapter also rechecks the
native pin at launch. Absent/incorrect marker means the retry button is
disabled. This marker does not alter `ready.json`, the failed result,
NGS selectors, or other targets. Normal preparation later publishes the
ordinary adapter pin for a different candidate as usual. Installation does
not attempt a retry.

### Filex concept/BGM writer image preparation (not deployable)

`prepare-filex-writer.yml` attests the existing `filex-writer` image source
closure separately. It leaves the existing service-target artifact format and
`backend-stack` scope unchanged. The source-phase artifact is not an image or
a deploy request. With separately provisioned read-only GitHub evidence,
the canonical Git objects, and an approved locally available Python image
digest, `prepare_filex_writer.prepare(github, repo, control, base)` can verify
the exact successful main workflow/attempt and immutable artifact before
constructing the minimal Git blob context. The build substitute is limited
to replacing the existing base tag with that reviewed digest.

The fixed Mac backend uses the `colima-ngs-s3` image store, builds an
untagged image, and runs only an isolated authenticated capability fixture
under the registered UID/GID with temporary volumes and no network or
production mounts. It saves an owner-private
`filex-writer-prepared/<sha>.json` candidate receipt bound to the immutable
image ID. An existing receipt is historical preparation evidence, not proof
that the image still exists or a signal to replace anything.

No ready target, Compose changes, production service start or restart, live
token read, image tag switch, or deploy action occurs here. The active
`concept-writer` and its live runtime registration retain their current
pins. A dedicated fixed Compose executor must be reviewed separately to
verify those pins and safely support owner-click-only switch and rollback
without touching other Filex roles. The native launchctl target executor
cannot be used for this container.


The writer's authenticated capability report is versioned by exact committed
source, not by relaxed key matching. Legacy builds must answer the exact legacy
map. A writer declaring `workflowAudioSeparateV1` must answer the exact
legacy-plus-separation map; its private candidate and applied evidence pins the
map digest. Live health must match that same evidence, and apply rollback
checks the precise old capability report. Historical evidence without new
fields continues to mean the legacy contract. This does not change the
GitHub source artifact schema, check the live service in CI, or add launch flags.

For a reviewed local upgrade, provision the exact `filex_writer_apply.py`
as both the supervisor's private helper and the executable
`targets/filex-writer/run-once`. Install reviewed
`prepare_filex_writer.py`, `prepare_filex_supervised.py`,
`filex_writer_active.py`, and the supervisor in the existing checksum-pinned
bundle. Re-pin the preparer's existing runner and Compose digests only after
confirming the owner-registered runtime bytes, unchanged concept service
configuration, and the authenticated live prior. Do not rewrite historical
candidate/applied receipts or widen the Filex role surface.


### Automatic candidate registration for Mac services

The owner-local coordinator supplies exact authenticated service workflow
evidence and a canonical checkout to `prepare_service_candidates`. The
preparer stages source only, verifies the currently loaded selector and
runtime, checks comparable startup/storage ABI bytes, and writes sealed
candidate/readiness records under the existing cycle lock. Planner retains
the live database inode without opening it; Backend Stack is checked as one
target. Changes to the paired PDS/Filex publication ABI remain blocked until
the compatible writer is verified active. A source archive or a staged image
is not an active writer.

`prepare_rs_mcp_candidate` uses the already-prepared exact NGS Local artifact,
not the service archive, and keeps the relay's private launch configuration.
An authenticated exact match to a prior observed runtime is recorded as
equivalent, not reported as a new deployment. All readiness produced by
automatic service preparation is manual-only: an existing explicit OPS
button can apply it, but the preparation path cannot start or stop services,
change selectors, or modify an owner binding.

### Private Mac candidate-only supervisor

`prepare_ops_candidates_once.py` is a separate detector/preparer for the six
worker targets, Request Service, Workflow Planner, Backend Stack, and RS-MCP.
It does not replace Local NGS preparation or the existing manual publish/apply
entrypoints. It does not run a candidate, call an apply runner, use `launchctl`
to change state, rebuild an image, deploy OPS itself, or publish to Space.
Every target registration through its reviewed helpers must be `manualOnly`.

To provision after review, install the exact independently reviewed supervisor
and its fixed `HELPERS` Python files under `OPS/runtime/deploy-control/bin`.
The control and bin directories must be owned by the running user with mode
0700, and all module files and the SHA manifest must be regular, non-linked,
owner-mode 0600 files. The reviewed installer writes
`bin/ops-candidate-preparer-helpers.json` with exact keys
`{"schemaVersion":"ops.candidate-preparer-helpers.v1","files":{"filename.py":"<sha256>",...}}`
using the complete fixed filename set in the supervisor. Record checksums from
the **reviewed installed release**, never from remote candidate code. The
supervisor refuses missing, mismatched, extra or preloaded modules, and accepts
no CLI arguments or environment-controlled working paths. The LaunchAgent
template has only two placeholders (absolute private preparer path and its
directory), starts every 300 seconds, and does not provision itself. Do not
install or load it until the services, worker, evidence and UI/manual-only
guard changes are integrated and the designated owner approves rollout.

If the SHA-filtered workflow list returns no runs, the service/worker and
Filex preparers check at most ten unfiltered runs from the same workflow,
keep only exact main/push/SHA matches, and leave direct run, artifact digest,
attempt, and canonical-main rechecks unchanged.

The existing read-only Actions Keychain item is reused. Metadata and CI claims
come only from the fixed canonical repositories. Each run uses a clean temporary
bare Git object database with disabled hooks, credentials, system/user
configuration and non-HTTPS protocols; it binds fetched main to independently
verified evidence and never checks out or executes source. The target helpers
re-check the same canonical main and the exact selector while registering.
The Worker idle proof uses exact loaded launchd arguments/cwd, stable PID,
selector pin and a narrowly scoped read-only workflow-status query. RS-MCP
requires its existing verified Local NGS artifact for the exact canonical NGS
head. A no-op cache is intentionally absent: the previous UI status does not
prove the current GitHub run/attempt or continued admissibility.

The supervisor owns a separate non-blocking owner-only flock for its whole run.
It writes private, atomic `deploy-control/ops-candidate-preparation-status.json`
(`ops.candidate-preparation-status.v1`), with a UTC `checkedAt` and exact fixed
`targets` rows `{state, sha?, code?}`. No paths, raw output, auth headers or
secrets are emitted. Filex Writer preparation is off by default; see
[the separately pinned, manual-only Filex candidate path](FILEX-PREPARATION.md).
A staged Filex receipt must never be interpreted as active compatibility for
a Backend Stack candidate.

### Re-proven Image Worker manual retry

A historical Image Worker failure remains visible and unchanged. For the
exact failed SHA only, the authenticated candidate preparer can rebind the
same artifact, immutable release tree and runner to the current prior
selector. The previous verified installed image worker must be the actual
loaded process, have no running work in the original read-only workflow
ledger, and report a fresh provider-backed heartbeat after the failure and
current selector/host-binding changes. The host binding must still match its
configured hash. Failed rollback history is not treated as recovered without
this independent live proof.

A separate owner-private retry offer binds the exact failure and candidate
bytes. The single Image Worker row is the only entrypoint; neither bulk nor
scheduled deployment may select it. The cycle requires the same offer on
click, requires a recent matching preparation status, re-proves the selected
baseline and locks, archives the exact previous
result before invoking the unchanged fixed adapter, and retains a journal
on uncertain execution outcome. This lane only supports Image Worker. Other
worker/service types, Filex, Local NGS and Space keep their own existing rules.

### Worker readiness is per runtime closure

A Workers main advance does not make all six worker rows deployable. Each
verified CI target supplies its exact scoped source roots; the preparer
compares them with the trustworthy actually loaded LaunchAgent and its
recorded installed revision. A different historical revision is read from
the fixed Workers Git repository in a private object store. The accepted
runtime bytes, modes, declared native/shared directories and actually bound
ACE native sidecar (Audio) must agree with that revision; unknown or
unexpected files and sources do not qualify as deployable changes.

A loaded equivalent worker remains current even when busy. It gets a
durable non-executable equivalence proof without overwriting its deployment
receipt. A real delta still needs idle and trusted readiness. The worker
decision binds the artifact, runner, selected prior, observed revision,
both source closures and candidate bytes. An old ready pointer by itself
doesn't authorize deployment. OPS checks the matching recent preparation
record and checks loaded identity/work again before invoking a changed
worker runner. The separately verified Image Worker retry lane remains
available for applicable failures; proved source equivalence never needs a
restart just to change the recorded repository head.

The exact one-time animation migration proves the already-loaded canonical
Wan predecessor before preparing the prop-append Worker candidate. It binds
the known predecessor selector SHA, all 210 selected source/dependency files,
and the unchanged last managed OPS observation. It never rewrites the
observation or a past receipt. Only normal OPS deployment writes a new
successful result. An altered predecessor, unknown history, different role or
candidate SHA uses the normal guard and is refused on mismatch.

### Unified Filex after an independent Backend Stack deployment

The paired cutover receipt remains immutable. A release-only Backend Stack
selector advance is recognized only when the exact full source release has a
successful independent OPS result, the currently selected scope binding still
matches the paired receipt, and reversing the canonical release path reproduces
the original selector digest byte-for-byte. Capture still checks the loaded
launchd selector, writer image/mount/authentication and live PDS binding. An
arbitrary plist edit or replayed/failed receipt is not adoption evidence. No
repair operation rewrites deployment history.

## Daily cleanup of abandoned download files (macOS)

OPS ships `cleanup_expired_temporary.py` and
`ops-temp-cleanup.launchagent.template.plist` in the authenticated OPS-only
archive. This is an independent user LaunchAgent, with no OPS web route or
background loop inside the web server. Once installed, launchd schedules it
daily at **04:00 in the Mac's timezone**. It does not run at install/load.
This is not an unconditional filesystem retention policy.

The checked-in `RULES` tuple is the extension point. Each row supplies a
relative directory under `~/Workspaces`, an exact filename suffix, and
optionally a producer lock policy and an entry kind. The two initial rows
only inspect direct-child Wan `.part` and ACE-Step `.incomplete` files at
the specified download paths. Completed models, paths outside those two
directories, and unrelated entries are not candidates. Add a narrow new row
for each future producer and cover it with fixture tests. An
`empty-directory` row can remove old empty matched folders; nonempty
folders are intentionally never removed recursively.

Candidates must be at least 10×24 hours old by modification time. A positive
or uncertain `lsof` result skips the candidate. For Hugging Face, an
existing corresponding download lock must also be acquirable before
deletion. The runner does not remove producer locks. Symlink components,
symlink targets, hardlinked files, foreign-owned entries and entries mounted
on a different device than the selected directory are not followed or
removed. The runner compares identity, type, ownership, size and timestamps
again before each removal. These checks make normal producer races unlikely;
for future producers with a different locking scheme, add a producer-specific
guard before enrolling their active cache. Outputs contain aggregate counts
per rule and allocated bytes observed before deletion, not a claim about
bytes physically reclaimed on APFS.

**Provisioning (operator-controlled, once per policy revision):**

1. Take both files from one verified OPS release whose archive and commit
   agree. Install the Python file as an owner-only regular file in the
   operator-managed `~/Workspaces/OPS/runtime/deploy-control/bin` directory
   with an independently checked SHA-256. Do not point the LaunchAgent at a
   mutable checkout. Provision private owner-only log destinations for the
   two log placeholders.
2. Run `/opt/homebrew/bin/python3.12 -I -B <verified-script-path> --dry-run`.
   Check the reported rule scope, eligible counts and errors. This only
   reads metadata and checks lsof/producer locks; it never removes entries.
3. Render the template with the absolute private script and log paths, lint
   it using `plutil -lint`, and install it with owner-only permissions as
   `~/Library/LaunchAgents/com.vinus.ops.temp-cleanup.plist`. Bootstrap via
   `launchctl bootstrap "gui/$(id -u)" <installed-plist>` and verify the
   exact daily calendar and program via
   `launchctl print "gui/$(id -u)/com.vinus.ops.temp-cleanup"`. Do not use
   `kickstart` as an installation check: that would delete immediately.
4. To replace or suspend the schedule, first boot out the uniquely named
   LaunchAgent, without touching the OPS web process. Then re-install from
   a new verified OPS archive if needed. Code publication alone does not
   install the macOS job.

### Expanded deployment releases

The same daily job also checks the deployed-release policies in
\`DEPLOYED_RETENTION_POLICIES\`. These are separate from the generic temporary
file tuple because each service root needs a proven publisher lock, active
version, candidate set and rollback version before deletion is safe.

The NGS policy is limited to \`~/Workspaces/NGS/code/releases/project-page-github-<full SHA>\`
trees with the matching authenticated OPS NGS release journal. It does
not clean arbitrary legacy/short-SHA folders, preparation archives, runtime
Miniflare directories, workspace data, or other service release roots. The
current launcher and all release references in its environments, including
older brand assets, are protected. Other installed or loaded service
references, including RS and PDS, are also protected. Candidate/ready/observed
metadata and the current deployment's exact prior healthy selector are
protected regardless of age. NGS Local must be running with the deployed
selector and must be the healthy listener on port 5274; the prior healthy
release and its execution directory must still exist. Missing or inconsistent
proof blocks the NGS rule without affecting unrelated temporary-file rules.

The runner takes the same preparation/apply locks as those OPS producers
and never waits for them. If deployment or preparation is in progress the
NGS rule reports \`blocked\` and leaves the tree unchanged. A candidate's root
and all descendants must be at least 10 days old, free of links and open-file
matches, and have unchanged metadata across the probes. The runner moves
an eligible tree to a private random sibling name before a descriptor-based
removal. An interrupted removal can leave a \`.ops-cleanup-*\` sibling; it
is not retried without operator inspection. Before enabling this or a new
deployment-root policy, exercise an independent \`--dry-run\` and verify
all expected current, pending and prior-good references.

The separate legacy NGS rule recognizes only these three exact publisher
layouts below the same NGS/code/releases root:

| Name | Layout |
|:---|:---|
| runtime-space-<7 hex> | git-release.json and runtime/ |
| runtime-git-<7 hex> | git-release.json and runtime/ |
| source-git-<7 hex> | git-release.json and source/ |

A matching full commit, safe manifest file map and actual file digest
witness are required. Space runtime also requires its publisher's
baseCommit field. Missing/nonmatching manifests and unknown layouts
are never deletion candidates. The newest verified expansion from each
family remains available. Runtime startup profiles, installed and loaded
service refs, live open paths, the active NGS release, its recorded
rollback, and recent Space publication commit/provider references are
protected. Pending, claimed or uncertain Space publication or missing
publication proof blocks legacy retention. A readable owner path with an
active terminal working directory is covered by the process-open pins.

Legacy inspection takes the normal OPS locks and the Space publication
queue lock nonblocking, bounds the scan and stages at most eight trees
per batch. Recursive removal happens outside deployment locks. Deferred
entries remain for later runs. For an explicitly authorized first cleanup,
after reviewing the dry-run, the same fixed installed runner supports
**--drain-legacy-backlog**: up to 32 independently revalidated batches,
starting no new batches after an eight-minute deadline and stopping if
blocked, if errors occur, or if no removal progress is possible. Launchd
never supplies the manual drain flag. Use before/after df to report
physical disk reclamation; allocatedBytes logs the sum observed for
the removed entries and may differ on APFS.

The same retention runner also checks exact full-SHA executable release
directories for the managed workflow worker slots (including companion
slots), shared backend/RS/planner, and OPS. Each family is a separate
`DEPLOYED_RETENTION_POLICIES` rule. These policies protect loaded
LaunchAgent and persistent selector paths, pending candidates, deployment
receipts, known rollback releases, and Filex's paired backend release
references. They skip a family if a necessary reference cannot be
verified. They do not touch Filex volumes or Docker images, live data,
or standalone model runtime trees. Generic file cleanup does not enroll
an executable release tree.

### Dedicated upscale worker

Worker target `worker-upscale` starts only the fixed `upscale/upscale-cli.mjs` entrypoint, with the local workflow database, after exact signed Worker Actions proof. OPS verifies a fresh `upscale-worker` heartbeat from the selected launchd service, reports the service under 워커, and blocks subsequent worker cutovers while an upscale task is running. The Worker singleton independently rejects a second local process.

The first installation has no prior worker, so first deploy is not a normal replacement: activate the approved OPS release/helper pins, then use OPS to activate **both** animation and postprocess from the same verified Worker revision. When there are no active animation/upscale jobs, run the installed OPS release helper `deploy/bootstrap_upscale_worker.py --commit <exact-worker-main-sha>` once. It re-fetches and verifies Actions evidence, checks the exact live selection of both peers, creates a single launchd selector, and records an observation only after fresh verified heartbeat. If startup/health fails it removes only the newly installed exact selector. Future updates use the normal OPS deployment tab.

When repinning the installed candidate-preparer bundle, the changed pinned helpers are `mac_target_apply.py`, `prepare_service_targets.py` and `prepare_worker_candidates.py`; its entry script `prepare_ops_candidates_once.py` is also updated. Repin the common runner copies for all existing Mac targets whose exact current bytes equal the previous common runner, preserving specifically provisioned target-specific runners untouched. Do not change local credentials, model bindings, or signed release roots.
