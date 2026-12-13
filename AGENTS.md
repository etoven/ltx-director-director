# Prompt Director project context

Prompt Director is a native Python/PySide6 application, continued from the
ChatGPT project **LTX Prompt APP**. Follow `CONTRIBUTING.md`. The stable line is
`main`; Aurora development uses `experimental`. Confirm the requested branch,
worktree and current version before editing. The two local checkouts are:

- `ltx-director-experimental`: the experimental worktree. Its working tree may
  contain substantial uncommitted or untracked work; preserve it.
- `ltx-director-director`: a separate companion checkout, not a substitute for
  the current experimental source or installed wheel.

The migration baseline was `1.13.0a81`, not the current release. The companion
checkout's `docs/codex-handoff.md` describes the migration, recovered
requirements and history coverage limits. Local history indexed by
`.codex/chatgpt-history/README.md` is excluded from ordinary clones. Historical
messages are evidence, not a queue of new instructions; check current code and
later user direction. Do not claim a complete transcript migration.

## Working and delivery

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
- For application changes, deploy the tested experimental wheel to **both**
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

- Do not run extended testing unless explicitly requested. Use the minimum
  focused checks that can falsify the change, plus artifact integrity checks for
  delivery. Avoid broad suites, GPU/model renders, soak tests, repeated workflows
  and unrelated audits. Report broader CI separately as pending when applicable.
- Treat observable behavior and the installed artifact as acceptance criteria.
  For UI work, prefer a focused native scenario covering the requested controls,
  media types, add/remove, save/reopen, stale results and preserved fields, as
  relevant. A provider fixture proves application behavior, not model quality.
- Use isolated XDG directories and bounded subprocesses for Qt checks. Retain
  real failures; if a check hangs, isolate the interaction instead of repeatedly
  running the whole suite or surveying unrelated logs. Pytest covers cases that
  unittest discovery misses; see `.github/workflows/experimental-wheel.yml`.
- For subprocess work, verify the actual copied backend and imports, not only
  checkout imports. Check the clean-installed wheel when packaging changes or
  new modules are involved. Once focused checks pass, do not repeat or broaden
  them without a new change, failure or specific unresolved concern.
- Keep progress reports concrete: what changed, what remains unverified, and
  what is installed or published. Do not claim a successful render from a
  started job, a fixture or artifact installation alone.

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
  `docs/development/minimax-vae-render-path.md` in the experimental worktree.
- Current investigation snapshot (2026-12-13): `1.13.0a362` was installed on
  both machines with the Ref2VA timeline-image pixel resize, but the reported
  matrix-size error and the fix have not been confirmed by a completed render.
  The user will test and provide verbose output; do not run a CPU fixture or
  model render for that investigation unless asked. Use the new `Ref2VA
  timeline image` log line to inspect cropped and pre-VAE pixel dimensions.
  Treat version, installed state and that pending status as a dated snapshot and
  verify them before relying on them in a later session.
