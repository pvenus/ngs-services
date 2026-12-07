# OPS official requests and services

This owner-local view binds only to `127.0.0.1:8090`. It does not start legacy
consumers or submit or cancel requests. The request list reads the Request
Service's MCP `request_list`; request detail reads the dedicated Workflow
ledger. Read-only routes never write. In **요청 진행 상세**, an exhausted
task offers **횟수 초기화**, which zeros only that task and holds it. **재시작**
separately releases it to normal worker claim and dependency handling. It also
reopens a retry-exhausted official parent when required, atomically across
the two owner-private rollback-journal ledgers. It does not rerun completed
steps, submit a new request, or expose a LAN write route. Reload after a
stale-state or ambiguous network response before trying again.

The **알람** tab at `/alarms` shows only Workflow tasks whose status is
`failed` and whose `retry_count` is at least 3, newest first (up to 200).
A third retry that is running and any completed task are excluded. The page
loads on open or manual refresh; it sends no push or other notifications.
Before the retry migration, a valid ledger without `retry_count` returns an
empty list; missing or unreadable ledgers are shown as an error.

Staging verification:

```sh
/opt/homebrew/bin/python3.12 -B -m unittest -q
node --check app.js
node --test test_alarms_ui.mjs
```

## Deployment controls (disabled by default)

`/deployments` is a separate owner-local screen. There are three groups:
NGS (Local and Space), services (Request Service, RS-MCP, Workflow Planner, and
the backend stack containing PDS), and six workers (document, file,
image, animation, postprocess, and music). The PDS runs in a seven-service
stack today and is not a standalone restart target. OPS itself is never
an OPS deployment target: its independent Mac self-update is documented in
`tools/ops-self-update/README.md`.

The HTTP action is `POST /api/deployments` with exactly
`{"action":"wake","target":"worker-audio"}`. Use the
target ID shown by the status API, or `all` for every listed target.
The browser sends no SHA, command, path, flags or credentials for GitHub or
the provider. Only verified candidates for those targets are eligible.
`all` is not a fallback: it starts nothing if a selected target is
unavailable. A failure during execution stops the remaining batch. Results
are recorded per target; it is not a distributed transaction or a rollback
of targets that already finished. The button, checked background sweep,
target-specific rollback and verification all go through fixed code paths.

`NGS_OPS_DEPLOY_ENABLED=1` enables the owner-local controller, and
`NGS_OPS_DEPLOY_AUTOMATIC=1` additionally enables the OPS loop (one minute
between checks by default). Neither switch is enabled by this source.
The alternative private file `manual-enabled` (0600, exact bytes `1\n`) enables
the same owner-local manual controller at OPS startup without rewriting the
LaunchAgent. It does not start automatic deployment for the other services. Provision
`~/Workspaces/OPS/runtime/deploy-control` (0700) and an `owner-key` (0600)
containing a random 64-character lowercase hex key. Enter it only in the
loopback OPS deployment screen. No key is prefilled, passed in a URL, or
logged. The browser receives a short-lived HttpOnly same-origin cookie and
session-bound CSRF token. Heartbeats do not grant deployment access.

For code-free opening on this Mac, run
`python3 /<verified-release>/ops-service/open-owner-deployments.py` as the
installed OPS owner (or bind that command to a private macOS Shortcut).
The launcher answers a single-use loopback HMAC challenge using the owner-only
file, then opens the system browser with a separate 30-second, one-use token.
The browser clears the token fragment before exchanging it for the same
HttpOnly session and CSRF. The long-lived owner key is not sent by the launcher
or exposed in a URL, argument list or logs. On Linux/macOS fixtures the original
typed login remains available. Opening a plain 127.0.0.1 bookmark uses an
existing session or the fallback; the address alone never grants owner access.
The verified OPS-only archive ships the launcher source. Any Shortcut needs to
be set up separately on this Mac; no team or LAN routes are changed.

The cycle consumes per-target trusted readiness and a fixed `run-once`
adapter under the private path `targets/<id>/`. No candidate is generated
on button press. CI source proof is not deployment readiness; a trusted
preparation step must verify it and prepare the specific runtime before
publishing `ready.json`. The fixed Local NGS bridge reads the independently
prepared exact SHA/digest and uses the existing Mac executor and its durable
health receipt. Space remains unavailable until an unattended publisher
that preserves the site's audience and proves its deployed SHA is present.
A prepared Space bundle is not a deployed Space version. Its owner-private
`targets/ngs-space/publication.json` pins the exact existing ChatGPT Sites
project ID, hostname, and custom audience mode. That configuration is
publication identity only, not a credential, and it does not make the
deployment button actionable. The Site's application MCP and runtime
variables cannot authorize native hosting operations. Only an authorized
native Sites publisher preserving the configured existing audience may
produce a deploy receipt.

The status API displays independently verified last deployment SHA and time,
not build time, or no observation. For a verified preexisting NGS baseline
only, the owner may supply private `observed.json` (0600), never writable via
HTTP:

    {"schemaVersion":"ops.ngs-observed-deployments.v1",
     "local":{"sha":"<canonical SHA>","deployedAt":"2026-11-22T00:00:00Z"},
     "space":{"sha":"<canonical SHA>","deployedAt":"2026-11-22T00:00:00Z",
              "deploymentId":"<native deployment ID>","providerSha":"<provider SHA>"}}

Use `null` for an environment without verified proof. Only canonical NGS
SHAs may be compared, not the provider SHA.

### NGS contact observations

RS reports successful queue contact via the existing loopback-only
`POST /api/service-heartbeat`: `{"serverName":"ngs-local"}` or
`{"serverName":"ngs-space","commitSha":"<40 lowercase hexadecimal Git SHA>"}`.
Only these two names can carry an optional commit SHA on HTTP; existing
heartbeat clients and the MCP tool retain their existing body format. Omit the
SHA when the same contact did not establish the Git revision.

`GET /api/service-status` includes nullable `commitSha` for these two rows.
OPS timestamps the receipt, clears obsolete SHA evidence when a later report
omits it, and uses the ordinary in-memory heartbeat status rules without making
any additional probes or writing the request database.

For a manual space deployment handoff, `targets/ngs-space/handoff.json`
contains only the verified thread ID and display title. If no provider-issued
deep link is available, copy a fixed request and send it in that thread. A
clipboard action never counts as a submitted/published operation. Live
contact and the serving revision are projected from the existing NGS-MCP
report relayed by RS-MCP, not a release receipt or publish timestamp.

### Space publication queue

The owner-local Space button pins the exact GitHub main commit after the
fixed `prepare-ngs-release.yml` CI run is verified. It only queues a
request; it never starts a local deploy or publishes to Sites directly.
The queue is available only with its private publisher capability file
alongside the existing Site and dedicated thread identity, not with a Sites
credential. The existing loopback `/mcp` supports authenticated
`ops_space_publish_peek`, `ops_space_publish_claim`, and
`ops_space_publish_finish`. Its capability permits the fixed queue only.
The polling worker must claim a request exactly once and hand it to the
designated authenticated Site thread. No uncertain publication may be
re-sent automatically. A native success receipt is paired with the live
NGS-MCP serving commit before the last publish time is shown. A click or
the last observed response time never counts as an actual publication.

### 이 Mac의 Viewer 업데이트

OPS의 **배포 → NGS → Viewer (Mac)** 행에 실행 중인 Viewer 커밋과 GitHub의
검증된 `team-viewer-stable` 커밋이 표시됩니다. **Viewer 업데이트**를 누르면
표시한 안정 버전만 이 Mac에 반영합니다. 공식 Viewer 업데이트 스크립트가 폴더
동기화 경계에서 대기하고, 실행본을 교체한 뒤 R2/D1과 실행 버전을 검증합니다.
다른 팀원의 로컬 Viewer는 바뀌지 않으며, 자동 배포와 전체 배포에는 포함되지 않습니다.
업데이트 실패 시에도 운영 데이터나 인증 설정을 삭제하지 않습니다.

### Retry an exhausted direct named portrait

On localhost OPS, open the failed request, choose `횟수 초기화`, then
`재시작`. The old request ID, display name and accepted request payload remain
unchanged. For an exact exhausted direct portrait created before the current
contract, restart atomically replaces only the Planner execution projection
and task input with the current key-free form. The existing image task then
uses the same worker and PDS path as new requests; the old folder key is
never used for rendering or saving. No output folders are deleted or moved.
The operator retry refuses ambiguous, active, cancelled, published, or
older multi-stage graphs. No new official request is created.
