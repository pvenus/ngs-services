# Publish a formal Unity playback seal

The NGS authoring/export machine compiles the current **published** assembly
revision from formal playback metadata. The compiler creates a folder with
`preload-manifest.json`, logical JSON files, and content-addressed PNG/WAVs.
Then the authoring service can hand that output to the existing scoped private
Filex writer. Teammates and Unity never receive writer credentials.

```sh
python3 tools/formal-runtime/seal.py /path/to/compiled   --filex "http://127.0.0.1:PORT" --assembly 'assembly.scene.…'   --revision REV --request 'request.official.…'
```

Inject `NGS_FILEX_MEDIA_TOKEN` from the **existing** Filex cinematics/media
credential. The command reads it from the process environment, not command-line
arguments or repository files. The publisher contacts only the configured
loopback endpoint and rejects redirects. Existing scoped paths:

- `POST /v1/scopes/cinematics/workflow/assemblies/runtime/object`: exact revision
  pin plus `sha256`, integer `bytes`, and base64-encoded bytes.
- `POST /v1/scopes/cinematics/workflow/assemblies/runtime/seal`: same pin plus
  the preload `manifest`. The writer requires the pin to be the current
  officially published assembly and checks the physical pinned `playback.json`.
  A changed pin is rejected. A different package cannot overwrite a seal.
- Sync exposes only `assemblies/<id>/data/<rev>/runtime/manifest.json` and
  `runtime/objects/<sha256>`. Under the existing writer lock the manifest is
  written last to the hidden staging directory; atomic directory rename commits
  all previously verified objects together. There is no API to download staged
  objects. No Unity fixture folder is an eligible manifest path.

Retry a missing object or interrupted upload against the same exact revision.
An already-completed identical upload/seal is idempotent. Assets are deduplicated
by hash **within** that sealed revision. Historical sealed revisions are immutable
and remain subject to the existing assembly storage retention policy.
