# Local sound effect generation

`audio.effect.generate` accepts one exact `ngs.audio-effect-generate.v1` request:
project `binari`, title (1–120 characters, one line), prompt (1–2,000
characters), and finite numeric duration from 0.25 to 8 seconds. No lyrics,
BGM settings, input audio, output paths or model overrides are admitted.

The workflow registry selects one `audio` adapter with one local generation.
The planner retains the request hash and an immutable duration pin. The
effect adapter submits the generated PCM16 WAV with the existing claim proof
to local PDS. Only PDS reserves and completes the task; the reservation is
committed before any authenticated Filex write. Filex checks scope, identity,
WAV shape and SHA and atomically publishes a single two-file folder at
`audio/effect/<officialRequestId>`. Audio cannot leak into the BGM catalog or
replace an existing BGM. The effect path and authorization are independent
from music and separation; existing BGM publication paths are unchanged.

An optional title button `sound` entry carries `asset: {id, sha256}` and a
volume from 0 to 1. Both title creation and a title metadata revision verify the
effect registration and pinned audio bytes, without changing the BGM revision.
