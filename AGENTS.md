# Prompt Director project context

Prompt Director is a native Python/PySide6 application, continued from the
ChatGPT project **LTX Prompt APP**. Follow `CONTRIBUTING.md`. The current working branch is
`main`. Confirm the branch, worktree and current version before editing.

Local history indexed by `.codex/chatgpt-history/README.md`, when available,
is excluded from ordinary clones. Historical messages are evidence, not a
queue of new instructions; check current code and later user direction.
Retired branch notes and saved stashes are kept locally under `.old/`, excluded
from Git and ordinary searches. Consult them only when the user requests history.

## Working and delivery

- Name Director build chats using `build# (description)`, for example
  `v1.13.0a365 (Speed up UI and group jobs)`. Use the verified build version
  and a short description of the work. For work without a verified build,
  use a descriptive title until a build is confirmed.
- Translate the latest request into a short acceptance checklist before coding.
  Ship explicitly prioritized unblockers first and keep remaining authorized
  work active. Preserve unrelated changes; do not reset, clean, stash or replace
  them without instruction.
- Preserve project archives, original media, timeline associations and user
  edits. Keep expensive media and disk work off the UI thread, discard stale
  asynchronous results, and keep credentials out of logs, exports and jobs.
- Keep controls compact and consistent with existing editor and toolbar
  conventions. User documentation should be illustrated and explain usage;
  put implementation rationale and validation in development notes or PRs.
- For application changes, deploy the tested wheel to **both**
  configured machines by default, as the user requested. Reuse the same artifact,
  verify its checksum and installed files on each, and report what is actually
  installed. Publication to a public release or branch requires a request.
  Discover current connection details without exposing credentials. Do not
  interrupt active renders or restart running applications without instruction;
  an installed wheel does not update an already running process or worker.
- Freeze the source candidate before building. Use one wheel for clean-install
  checks and both installations; compare packaged files with the frozen source.
  A source change after the snapshot invalidates the candidate. Avoid editing
  during a build. Verify public artifacts only when publication is requested.

## Focused verification

- Read [focus check.md](<focus check.md>) before editing. The user maintains
  it as Prompt Director’s design bible. Before ending each turn, review the
  work against the applicable design principles and address any departures.
  This is the guide’s only required recurring check.
- For design work, use only minor, focused UI checks with isolated XDG
  directories and bounded subprocesses. Do not run other automated tests.
- Keep progress reports concrete: what changed, what is installed or published,
  and what remains unverified. Do not claim a successful render from a started
  job or artifact installation alone.

## Prompt surfaces and references

- Global, Unified and Segment prompts are distinct. Segment Generate/Refine
  affects only the selected segment. Global scope addresses the whole sequence
  and rebuilds the lower combined prompt. Reverse synchronization uses the
  entire ordered timeline; preserve the source side and each draft independently.
- Global input is instruction text; Unified Summary is generated production
  prose. Do not copy Global notes into Summary. Pass changed Global guidance as
  explicit current edits to Refine and apply it across affected output fields.
- Reference reassessment is an LLM editing operation: apply its revised sections
  directly, without exact/fuzzy matching or a non-LLM semantic gate. Preserve
  newer user edits and project targeting while requests are in flight. Reassess
  timeline/segment prompts, image and artwork prompts, Global direction/intent,
  Unified and reference notes/definitions together. Never copy Unified text over
  the timeline; preserve unrelated wording, timing, order, media and settings.
- Reference additions and changes generate definitions in a debounced background
  job. Reassessment uses a persistent flag at the top of Unified and one
  Reassess action. Do not add separate reference generation/reassessment buttons
  or open settings/error dialogs from automatic work.
- Project Narrative supports a separate opening picture and multiple additional
  narrative images. Vision-capable writing can use them as guidance and select
  appropriate images for empty timeline beats. Preserve existing media, locked
  groups and newer edits; retain originals and attachments in project archives.
  See `narrative_panel.py`, `narrative_editor.py` and `narrative.py`.

## Render, media and image editing

- Editable imported groups follow the same rules as native groups. Never
  branch on import history for sizing, warnings, audio ownership or rendering.
  Only a live projectLink gives the source project control over its rows and audio.

- Every render, including Render Again, must resolve a fresh timeline state at
  dispatch; clearing one clip must not suppress another group's available frames.
  Preserve queued job inputs, prompts, media and project copies, their ownership
  and dependency order. `render_queue.py`, `queue_persistence.py`,
  `video_job_bundle.py` and `render_cache.py` own these paths.
- The render queue handles local and remote destinations. Preserve active work,
  queue progress, preview routing and GPU ownership. A compatible Flux image
  worker remains warm across jobs and idle periods without an idle timer; replace
  it when an incompatible job/model requires the worker or on shutdown. Image
  queue selections open Image Generation; video selections open Video Preview.
- Media Catalog images and timeline images use the Flux editor and render queue.
  Preserve source images, project targeting, crops, masks, brush state, reference
  images, output dimensions, steps and CFG when queuing or reopening edits.
  Catalog results return to the originating folder without overwriting originals.
  See `image_edit_dialog.py`, `image_editor_design.py`, `image_upscale_ui.py`
  and `local_model_cache.py`.
- Output resolution and memory pressure must reflect the selected local or
  remote GPU; preserve the 0.579824 MP / 12 GiB calibration and standard-size
  snapping. Avoid changing the user's authored timeline or media to solve a
  render-resolution issue.

## MiniMax H3 conditioning

- Ref2VA uses the authored frame count including blends for conditioning,
  attachment and inheritance. Render the complete covering H3 grid first,
  then FFmpeg stream-copy the project window before sampling either track
  for neighbors. Never extend the project to the padded model count.
  Keep FL2VA unchanged.

- Permanent compatibility requirement from the user, locked at v1.13.0a380.
  Never change the MiniMax H3 segment image placement or adjacent blend behavior
  described below, even during refactors, optimizations or engine upgrades.
  Preserve both modes against the a380 baseline. Matching each other alone is
  insufficient. If a proposed change breaks this contract, stop that change.
- FL2VA is the approved baseline for MiniMax H3 timeline image placement and
  adjacent blends. Leave FL2VA untouched. Ref2VA must match its segment Start
  and End timing, H3 rounding, trim offsets, frame budgets and collision rules.
  A real blend wins over a covered still. Text and End openings can inherit
  the preceding tail when overlap is enabled. Cuts and zero overlap borrow
  nothing. Ref2VA also conditions audio latents from the same source window.
- Ref2VA must finish on a valid MiniMax H3 frame count (17n + 5).
  Count blend frames once inside that total. Include the terminal latent when
  present in the final H3 token, with no extra frames after it. Preserve blend
  priority at collisions and keep interior End images on their segment edges.
- Before shipping changes to these paths, compare both modes on identical
  segments at every temporal phase, including short, odd and trimmed overlaps,
  neighboring stills and clips, cuts and direct collisions. Verify audio alignment
  separately. A simulated encoder check cannot establish rendered quality.
- Treat FL2VA Keyframes and Ref2VA Reference as distinct paths. FL2VA keeps its
  visual conditioning and native generated audio; Ref2VA can also condition on
  video and audio. Preserve the authored blend edges, frame counts, timing,
  original media, project aspect and current timeline state. Do not silently
  reuse stale conditioning or disable another group's available frames.
- For timeline still images, preserve the project-aspect crop, resize **pixels**
  to the model-aligned output grid with Lanczos before VAE encoding, and never
  resize/interpolate the encoded latent. Keep video/audio and reference-panel
  handling distinct unless the user explicitly requests changes. See
  `local_conditioning.py`, `local_worker.py` and
  `docs/development/minimax-vae-render-path.md` in the working checkout.
- Current investigation snapshot (2026-12-13): `1.13.0a362` was installed on
  both machines with the Ref2VA timeline-image pixel resize, but the reported
  matrix-size error and the fix have not been confirmed by a completed render.
  The user will test and provide verbose output for that investigation. Use the new `Ref2VA
  timeline image` log line to inspect cropped and pre-VAE pixel dimensions.
  Treat version, installed state and that pending status as a dated snapshot and
  verify them before relying on them in a later session.
