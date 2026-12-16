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
`binari/stories/<storyId>/metadata.json`; title and generation
intent do not change during metadata updates. Generation never assigns actors,
cinematics or TTS; all three binding arrays start empty.

Bindings are user-selected, unique by addressed role/beat and local to the
script. Actor, cinematic animation, and TTS voice IDs are official request IDs.
Filex verifies Actor head against its exact publication receipt. Cinematic
binding requires current non-background/unarchived frame sequence or a
verified MP4 clip; TTS binding requires a canonical TTS voice catalog record
and the exact WAV hash. TTS is checked via its separate authenticated audio
scope before the Story CAS. No path or media bytes come from the request.
`stories` is an independent canonical sync root with the existing cinematics
read grant. `actorScopes: true` still negotiates the older Actor catalog only.

Before coordinated deployment, quiesce Story publication and deletion, then
run `python3 filex-writer/story_root_migration.py <project>/cinematics` for
preflight. Run with `--apply` to stage verified heads and receipts in `stories/`
with no overwrite or removal. The new Story directory must exist before the OPS Filex candidate is prepared so the exact dedicated bind mount can be validated. Verify heads,
references, and all deployed replicas before retiring legacy files. Keep old
quarantine history and immutable task receipts; new outputs never use the old root.

## NPC planning and formal screenplay revision

- `story.generate` accepts incident/situation in `intent` and an optional `cast` of up to 16 named role slots. A slot contains a stable role ID, display label, short scene description, and an optional NPC ID (null for uncast roles).
- `story.revise` is the formal one-Codex-call edit: exact current story ID/revision/producing request, revision instructions, optional exact replacement title (the UI pre-fills the current title), and editable cast. Initial creation requires an explicit title. In both cases the Document Worker submits only Markdown; PDS binds the request's title to the existing story pin and Filex Writer publishes metadata with the Markdown hash. A title change is metadata, not a folder move or a new story. `story.update` remains the zero-model manual script/assembly metadata edit.
- PDS resolves only the chosen NPCs from the current published roster, their character profile, and their overview planning where present. The worker uses that material with the Story master guide, scene request and (for revision) current script. NPC planning and assembly Actor/TTS links are separate. Changed dialogue or delivery clears only the affected linked recording.
- CAS rewrites the same `stories/<story-id>/metadata.json`; revision never creates another story directory. New publication receipts contain only IDs, revision and digest. A temporary pending write is removed on completion. Legacy receipts remain readable for operator history; no new full historical copies are emitted.

## Story design workspace

- Main story generation emits one Markdown outline with role definitions. Its ordered Markdown sections live in the existing typed direction blocks; regeneration changes the same head.
- `story.derive` uses one document task and the same PDS reservation. Chapters use the pinned story. Dialogue uses the pinned story and selected chapter plus current published Character overviews and their detail plans, resolved through the story’s durable Character links. It does not guess links by display name or add a cast field to intake. One dialogue request writes one complete script for the selected chapter in narrative order, skipping moments without spoken lines. Request notes shape delivery rather than narrow the output to a scene. Character documents are prompt-only data; output remains speaker/emotion/utterance Markdown in `stories/<story-id>/dialogues/<dialogue-id>/`. Assembly owns runtime roles and bindings.
- Main story creation and revision accept exact current pins to whole published stories and character documents, not standalone chapter/dialogue pins. During authoring the Filex source verifies and reads the selected main overview and all directly owned published chapters and dialogues under one lock. Linked stories are not traversed recursively. The main record keeps stable Story and Character links; the next request resolves current heads. `story.update` with `storyReferences` updates or clears only the stored Story links without rendering. Historical child references remain readable and are shown under their parent in the UI; a subsequent explicit link edit replaces them with canonical Story IDs.
- The direction tab submits the existing cinematic still-image workflow with a single chapter beat and no background or portrait attachments. The image worker applies the published cinematic Master Concept’s uncast section; Filex validates the originating story, exact chapter revision and beat during publication. It then independently stores the PNG and immutable metadata in `stories/directions/<direction-request-id>/`. Titles and image hashes are not folder identities. Later source edits or removal do not hide or remove the output.
- Story files use the recoverable common file delete workflow with the exact revision. A published assembly or another story variant/reference prevents removal. Explicit assembly detach drops its storyboard-driven triggers, trail and outro links without deleting their underlying resources.

## Character Design documents

`character.design` is the shared document lane for independent character authoring. It accepts a new overview, an exact-revision overview regeneration, or a new version under a user-defined planning category. Optional NPC overview context is a seed for initial authoring, not an ownership requirement or an NPC image mutation. Character records occupy `cinematics/character-designs/`, separate from story registries and NPC media. A character overview is one canonical Markdown head; a plan has its own publication and an exact source overview pin. All publish through the same document-worker, CAS reservation and Filex proof. Story generation may use the selected overview plus multiple planning pins as character context, independent of the ordered plot references.
