# Official sound effects: generation → silence trim

The formal intake remains `audio.effect.generate` / `ngs.audio-effect-generate.v1`.
The requested duration remains the model's input, not a promise about the final
trimmed duration. BGM and stem separation are unchanged.

1. `audio_effect_generate` runs the effect model once in the existing audio
   worker. It transfers the original PCM16 WAV through PDS to a private,
   immutable SHA-256 stage. PDS finalizes the stage only after the bytes are
   durable. No playable effect is listed yet.
2. `audio_effect_trim` runs on the existing **postprocess** worker
   (`workflow-production/postprocess/effect-silence-worker.mjs`). It accepts
   only the same-request, completed generation stage. No model, Codex CLI,
   external binary, or new worker service is used.
3. PDS verifies the output is a contiguous, unmodified slice of that source,
   and that all removed samples are below the silence cutoff. Filex publishes
   the final WAV and metadata under `audio/effect/<official-id>/`; PDS records
   completion. The requested duration stays in metadata and readers expose
   the actual duration. The daily OPS cleanup removes only raw stages at
   least a day after terminal acknowledgment, not published assets.

Profile edge-silence-v1: in both mono and stereo, a frame is audible if any
channel reaches absolute sample value 58 (about −55 dBFS). Remove only qualifying
edge spans of at least 10 ms and retain a 3 ms guard next to audible material.
No edits to interior pauses, levels, interleaving, or sample rate. If there are
no audible samples, the worker terminates the trim task without publishing a
silent file; it does not rerun the model. With no qualifying edge the exact
source is published unchanged.

Historical immutable audio packages and one-stage in-flight requests remain
on their original contract. Do not regenerate or re-pin them. New parsers
recognize both producer IDs, and sub-250 ms output is valid only for the trim
producer. Before enabling the two-stage Planner on shared production, install
compatible readers where trimmed publications need to be visible, then install
Filex/PDS, audio and postprocess workers, and enable Planner last. No public
request change or unconditional data migration is required.
