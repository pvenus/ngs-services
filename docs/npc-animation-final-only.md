# Named NPC animation: final-only production

* New Local named-animation requests use `ngs.npc-animation.generate.v4`. One
  request selects one name, one motion preset and one verified portrait expansion.
  A request may select `presentations: ["quarter"]`, `["pixel"]`, or both.
  The UI selects both by default, and an omitted field from older clients also
  means both. Each chosen track renders independently from its respective
  portrait variant, with eight motion direction keys and original timing.
  Unselected tracks are never scheduled. The Wan seed is task-derived: retries
  reuse a task's seed, but creating a fresh request changes its task identities.
* In each directional task, animation rendering → 2× SeedVR2 → 1/4 resize is
  mandatory. Only the pixel track adds palette processing. Once storage verifies
  the exact reserved claim, PDS alone marks the directional task complete.
* Only final 384×216 PNGs and their normal metadata are published. No result
  row is created for the render or upscale intermediate, and working files are
  private temporary files. Published older results remain unchanged.
* New standalone NPC upscale and downscale requests are not exposed in NGS or
  accepted by Request Service. Existing request records and workers for already
  registered legacy requests stay readable and can finish without data migration.
  Background and cinematic upscale are separate request families and unchanged.

New Local portrait expansions use `ngs.npc-portrait-six-way.v1`:
N, NE, SE, S, SW, NW plus the center's derived variants. The planner never
schedules E/W image production or postprocessing, and direct new E/W repair is
not admitted. Final-only animation keeps all eight motion/output slots; E uses
the SE portrait and W the SW portrait. Legacy eight-direction groups are still
readable. Only the explicitly approved B09 data migration removes existing E/W
frames; other characters' historical assets are untouched.
