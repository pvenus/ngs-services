# Named NPC animation: final-only production

* New Local named-animation requests use `ngs.npc-animation.generate.v4`. One
  request selects one name, one motion preset and one verified portrait expansion.
  The workflow keeps separate quarter-portrait and pixel-portrait tracks, each
  with the eight recognized direction keys and its original timing.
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
