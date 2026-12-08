# FBX motion preset generation

The same authenticated NGS request contract is used in Local, Space and Viewer:
`motion-preset.generate`, schema `ngs.motion-preset-generate`. Submit exactly one
binary FBX (768 KiB maximum), a preset ID, label and pose. Prefer exporting only
the desired animation take with its armature, without textures. Multiple
animation takes are not inferred. The client and Request Service validate byte
bounds and the claimed SHA-256; the File worker checks the original again.

The Planner registers one `motion_preset_generate` job for the File worker.
The worker runs a deterministic Blender headless renderer independently of
its metadata and delete queue. It does not use a generative model or Codex.
The eight output directions are n/ne/e/se/s/sw/w/nw following the existing
motion camera convention. The render contains one clip and preserves its
start/end poses. The canonical result is a new preset; existing slots cannot be
overwritten by naming a matching preset. The FBX remains in private request
storage and is not included in the published catalog.

PDS reads the FBX from its exact claimed Planner run and receives eight
bounded H.264 MP4 files. It verifies hashes, equal timing and geometry,
and uses the existing locked Filex motion scope to publish a single folder.
Completion requires the Filex catalog readback. Lost acknowledgements can
reconcile by the original official request and receipt without re-rendering.
The source attachment, private scratch render, and published directions
are different lifecycle stages.
