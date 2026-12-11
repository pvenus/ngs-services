# TTS: create a voice, then render dialogue
- Local, Space and Viewer share two independent official requests: `audio.tts.voice.generate` for an independent fictional reference voice and `audio.tts.dialogue.generate` for each line. Neither request automatically submits the other. Both use the existing audio worker and one claim per request. The existing voice ID and exact WAV SHA-256 identify the parent for every dialogue. Existing voice and dialogue results keep their published IDs, links and deletion protections.
- For an independent voice request, the shared form requires an audio name, literal Korean sample text, and baseline timbre. Optional delivery guidance is appended to the baseline timbre as one direction (an empty optional field adds nothing). PDS validates the exact Planner claim. Qwen3-TTS 12Hz 1.7B VoiceDesign (MLX 8-bit) receives the accepted text verbatim and the merged direction, without a composer, Actor, NPC lookup, automatic transcript adaptation or fallback. Filex publishes the same sample transcript with its exact WAV.
- For dialogue, Drama 3 receives the published, hash-verified reference audio and transcript plus the new text and its acting cues. The signed Actor/voice pin, Story binding rules, and exact inline cue option are unchanged. Already published reference voices remain usable.
- Qwen voice readiness and Drama dialogue readiness are independent. The owner-verified Qwen installation belongs under `~/Workspaces/Workers/runtime/qwen3-tts-voice-design`, with `.venv/bin/python`, the model and speech tokenizer, and a private `verified.offline` file containing the approved configuration SHA-256 plus a newline. Supported conversion config: `b91c47798e77e259e6b86987e48d7a5eca8e703205e00afb63fe08ec5251f983`; verify the exact weight snapshot before provisioning. The pinned Drama 3 MLX 4-bit snapshot remains `2b0c8028998533972e77359cce56b8bf1c5d6d4a` under `drama3-tts-voice-design`. The existing audio worker fails closed without the corresponding staged runtime. No network or alternate synthesis fallback.
- PDS mode controls `PDS_WORKFLOW_TTS_VOICE` and `PDS_WORKFLOW_TTS_DIALOGUE` are independently `auto` by default, with `0` disable and `1` explicit operator override. In `auto` each mode checks its own owner-only runtime marker on Mac arm64; worker readiness additionally checks the actual pinned model files. BGM and effects are unchanged.
- PDS validates mono PCM16, the exact accepted transcript for reference voices and the verified actor/story pins for dialogue before handing off to Filex. Filex publishes the assets into the existing `tts/<officialRequestId>` catalog. TTS keeps the common `file.delete` route and referenced assets remain protected. Provider failure diagnostics do not reveal raw model output.

## Official dialogue: exact cue sheet
- Use the existing direct dialogue request and the selected Actor's published voice. Put the untagged words in text. In direction use the prefix `큐시트: ` followed by the same words with inline Drama 3 tags. Example: `큐시트: 그리고, [thoughtful pause] [rising gently] 다시 왔지.` Bracketed cues are not spoken.
- The exact cue sheet is passed without a composer rewrite. There is no count cap. Each cue remains a short English label, request bytes are bounded to 16 KiB for scores, and the clean transcript and voice pin must match. In regular directions the composer puts a qualitative pause after standalone 그리고 or 그러나, not before. One take, not multiple rendered segments.
- PDS, Filex and the catalog validate the actual stored performance, not only the requested score. Existing asset duration, context and transport safety limits still apply; the software does not promise millisecond-exact pauses or calibrated semitone pitch shifts from model tags.

## Physical folder and common deletion
- New dialogue WAV and metadata live inside their reference voice at
  `tts/<voiceId>/dialogues/<dialogueId>/`. The index records the same stable
  logical dialogue ID and its parent, and the workflow receipt IDs do not change.
  Previously published flat results remain readable.
- Selecting a dialogue deletes only that result via `file.delete`. Deleting a
  voice uses one recoverable Filex folder move. It includes matching legacy
  flat children, preserves the whole tree in recovery storage, and atomically
  removes every member from the catalog. It rejects the entire request if
  an actor or story uses the voice or any child. A pending parent-generation
  dependency is denied in PDS; Filex checks all published and staged pins.
