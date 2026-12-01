# Story request and publication contract

Local Request MCP accepts `story.generate` (`ngs.story-generate.v1`) and
`story.update` (`ngs.story-update.v1`) for Binari. Both use a single
`story_script` task on the document worker. Generation runs one Codex call
and accepts a structured script only. Update accepts the exact user-provided
script and bindings and calls no model or multimedia worker.

The loopback PDS endpoint is `/v1/stories/ownership/workflow-story` with
capability `workflow.story.v1`. Publication uses existing authenticated
Cinematics Filex scope and requires an exact running claim and save
reservation. Filex journals an atomic revision update and stores an
independent publication receipt. The canonical head is
`binari/cinematics/stories/<storyId>/metadata.json`; title and generation
intent do not change during metadata updates. Generation never assigns actors,
cinematics or TTS; all three binding arrays start empty.

Bindings are user-selected, unique by addressed role/beat and local to the
script. Actor, cinematic animation, and TTS voice IDs are official request IDs.
Filex verifies Actor head against its exact publication receipt. Cinematic
binding requires current non-background/unarchived frame sequence or a
verified MP4 clip; TTS binding requires a canonical TTS voice catalog record
and the exact WAV hash. TTS is checked via its separate authenticated audio
scope before the Story CAS. No path or media bytes come from the request.
The existing opt-in argument `actorScopes: true` discovers
both `cinematics/actors` and `cinematics/stories`; historical catalog callers
without this opt-in retain their current folder discovery contract.
