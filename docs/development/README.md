# Development reference

`main` is the working code base. Follow [AGENTS.md](../../AGENTS.md) and the
user's latest instructions. Product behavior and illustrated usage are described
in the [manual](../manual/usage.md). Retired planning and branch notes are
stored locally in `.old/`, outside normal searches.

## Code map

- [Timeline design](timeline-design.md) describes the shared timeline layout.
- `ltx_prompt_director/ui.py` coordinates the desktop workspace; prompt, dock,
  timeline, media and audio widgets live in adjacent modules.
- `narrative_panel.py` and `narrative.py` own project narrative direction,
  images and generated timeline assignments. Existing media and newer edits
  must survive background work.
- `render_queue.py`, `queue_persistence.py`, `video_job_bundle.py` and
  `network_render.py` own job state, saved inputs and local/remote dispatch.
  Image jobs open Image Generation; video jobs open Video Preview.
- `image_edit_dialog.py`, `image_editor_design.py` and `image_upscale_ui.py`
  implement the Flux editor and its queued image operations.
- `local_worker.py`, `local_conditioning.py`, `local_session.py` and
  `local_model_cache.py` implement local inference and compatible worker reuse.
  The [MiniMax conditioning note](minimax-vae-render-path.md) describes the
  image/codec path and the unresolved Ref2VA verification status.
- [Audio dialog artwork](audio-dialog-artwork.md) records the packaged artwork
  and source prompts; the live controls are native widgets.
