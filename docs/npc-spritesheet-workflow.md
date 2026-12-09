# NPC SpriteSheet workflow

The same official request is used by Local, Space and Viewer. A V2V
request chooses 16 (4×4), 12 (4×3) or 9 (3×3) sampled frames and uses the
original representative portrait for design only. Portrait-plus-motion
requests use their own existing render/pixel/split route.

For each V2V direction the planner creates four linear tasks:
1. Postprocess pins the portrait and builds a 1024×1024 transparent guide
   using corresponding source poses, including the first and last.
2. Image renders one 1024×1024 atlas. The matching V2V cell, not the
   portrait or another cell, controls dimensions, pose and foot placement.
3. The upscale worker applies its standard 2× pipeline once to the
   entire atlas, producing 2048×2048. Retrying upscale reuses the pinned
   rendered atlas.
4. Postprocess cuts the 2048 atlas and publishes the generated 1024 atlas
   plus the upscaled frame files under one direction manifest, together.
   No resampling occurs during slicing.

NGS displays the original and upscaled products as separate list entries.
The original entry reads its own hash-bound atlas. The upscaled entry
uses the published frame files and can be edited or selected for Actors.
It cannot be upscaled again from this workflow. A direction replacement
preserves its pinned frame grid and updates both products atomically.
Previously published split sheets and separately upscaled artifacts
remain readable; the two-half render workflow is not offered to new requests.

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
