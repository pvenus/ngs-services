# Local NPC SpriteSheet workflow

Local `npc.animation.spritesheet` uses the structured `ngs.npc-animation-spritesheet.v1` request with a stable portrait ID and one or both editions. The family is local-only. Laya registers ImageGen and postprocess as separate stages. For each requested direction × edition, Planner creates one image task with no dependency and one postprocess task that depends only on that image task. One motion with both editions is 16 image jobs and 16 postprocess jobs; a single edition uses eight of each. Worker slot availability, not dependency ordering, controls concurrent execution.

The image worker makes one Codex CLI ImageGen call for its own edition, with fixed 3×3 and sizing directions from worker code. The input portrait is pinned by SHA-256 and reverified by Filex at final publish; E/W can use the nearest diagonal source when needed, while rendering the requested target direction. The raw output goes to a private hash-bound transient checkpoint, never the published NPC tree.

The existing postprocess worker validates and packs the RGBA sheet into exactly 1344×1056, 9 frames in 448×352 cells. Quarter requires no pixel correction; pixel uses the same V2V final palette implementation and preserves the alpha mask. Each result publishes independently and atomically with its own metadata at `npcs/<npcId>/spritesheets/<requestId>/<direction>/<edition>/`. Consuming the raw checkpoint does not depend on any other direction or edition. The finished checkpoint is removed after the publish receipt is committed. Local NGS reads both previously published flat direction manifests and new split edition manifests. Parent completion requires every pair and exact Filex readback; partial published results stay visible.

Deploy the active local Filex/PDS and Planner contract, image and postprocess workers, and Local NGS reader together. Do not deploy Space/Viewer for this local-only workflow.

### Batch frame editing

Local NGS submits a single official `file.update` request for one
`<npc>/spritesheets/<generation>/<direction>/<edition>/frames` target, with
`kind: spritesheet`, `expected: {revision, officialRequestId}`, and
`content: {basis, frames}`. The ordered `basis` pins the SHA-256 of **every**
existing frame. Retained frame indices are unique and are listed in the desired
final order with their X/Y offsets. Omitted frames are deleted; at least one
frame must remain.

The three postprocess tasks are `sprite_frames_position`, `sprite_frames_reorder`,
and `sprite_frames_delete_renumber`, each dependent on its exact predecessor.
The position task fetches only moved source frames and persists the translated
PNGs privately. The reorder task verifies the private position proof and records
the final order without changing public files. The final task verifies both
checkpoints and revalidates the complete source basis before one Filex journaled
commit writes the renamed/reordered frames and metadata and removes trailing
files. Replays are exact-receipt based. Actor identity, edition paths and original
grid geometry are unchanged. `artifacts[edition].sequenceEdit` identifies the
latest batch revision and `sourceFrameCount` preserves the original 9/12/16 grid
count when shorter than the live `frameCount`.

## Official single-frame redraw (local)

`npc.animation.spritesheet.frame.redraw` uses the separate `ngs.npc-spritesheet-frame-redraw.v1` contract. The request pins the exact relative PNG path, current per-frame revision/writer and hash, adjacent previous hash (null only on frame zero), and the motion prompt. Laya registers one image-worker render stage with no dependencies. This is not part of the position/reorder/delete edit workflow.

PDS exposes its separate capability and claim-bound read/PNG asset/publish endpoints at `/v1/npcs/ownership/workflow-spritesheet-frame-redraw`. Filex reverifies the current and previous published bytes at publication under the NPC lock, validates the replacement against the original RGBA canvas, then updates only that PNG and its entry in the unchanged frame order. A durable receipt ties the commit to the submitted request. `/result` accepts the active claim for retry reconciliation (404 if nothing was written); the planner verifies the receipt by official request ID only after task completion.
