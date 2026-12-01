# NPC I2V draft request
`npc.animation.i2v` (`ngs.npc-animation-i2v.v1`) takes one NPC, display name,
directional portrait identity and lowercase SHA-256, and direct motion prompt.
The registered workflow selects exactly one animation task. Worker obtains
only the pinned PNG through PDS; Filex rechecks the selected direction and hash.
An immutable `npcs/<npcId>/i2v-animations/<officialRequestId>/` holds
`metadata.json` and `video.mp4` and does not retain a copy of the portrait or
intermediate frames. PDS and Planner verify publication separately from enqueue.
