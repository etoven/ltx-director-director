# Director timeline and Video Preview

Director uses one NLA editor in every timeline workspace. The workspace decides which lanes are present. Placement, time navigation, and preview controls follow the same rules.

## Workspace layout

| Workspace | Lanes in order | Preview when seeking the timeline |
| --- | --- | --- |
| LTX Video | Prompts, Dialogue, Subtitles, conditioning audio | Conditioning media or the applicable render |
| MiniMax Keyframes | Prompts, Dialogue, Subtitles | Assembled group playback when media is available |
| MiniMax References | Prompts, Dialogue, Subtitles, conditioning audio | Assembled group playback when media is available |
| Shot Sequence | Video A/B, linked source audio A/B, conditioning audio | Continuous Shot Sequence preview |
| Prompt Refinement | Prompt editor | No editing timeline |

MiniMax Keyframes keeps the same group brackets, cue pills, time grid, and playhead as MiniMax References. Its Add menu imports images and videos as timed clips independently of the reference-media setting. Keyframes has no standalone audio clips. Show its audio limitation below the ruler and above the group brackets when groups are present. Subtitle cues follow their owning clip when its timing changes. Dialogue edits update the corresponding dialogue text in the prompt.

Change Total Clip Length in Segment Prompt or drag the right edge of a group bracket to resize the active group at the current zoom. The Segment Prompt header also contains selected clip length, HDR, SFX, dialogue, and voice options. Use Fit to see the whole sequence again.

## Timeline conventions

- Put Add at the left of the toolbar. Group Snap, zoom, Fit, and overflow on the right. Use 28 px square icon buttons with tooltips. On narrow docks, put frame stepping and zoom actions in overflow.
- Use one time ruler, horizontal scroll position, zoom scale, and gold playhead across the lane stack. Ctrl+wheel zooms around the pointer throughout the Timeline dock, including over clip cards and track controls. Middle-drag pans the NLA without moving the playhead. A lane added later uses the same time-to-pixel mapping.
- Put dialogue, subtitle, and conditioning audio strips on the same lane grid. Use rounded pills, elide text at narrow widths, and retain accessible labels or tooltips for icon controls.
- Start with 28 logical pixels for toolbar buttons, 32 for cue and audio lanes, and 56 for completed-shot thumbnail lanes at 100% scale. Prompt cards retain their inline editing controls within a fixed-height lane.
- Top-align lanes, properties, and preview content. Show the conditioning frame guide in Timeline overflow when a group has one. Open shot properties from the Shot Sequence toolbar. Continue the time grid and playhead below the last lane. Resize each track using the grip in its header. Store track and dock sizes by workspace.
- Put conditioning audio controls in the toolbar’s Audio menu. Use one track filter and a monitor-volume menu. Open clip properties in a dialog for the selected strip.
- Keep Segment Prompt timing, generation, and audio controls in one top row with controls of the same height. Use that row’s overflow when the dock is narrow. Keep rail icons centered with the same inset on both edges. Anchor Recent exports directly beneath the downloads button, within the window and screen.
- Drop a Director project on the highlighted top band to open it. Drop it on the timeline insertion line to add all of its clips as one group between existing groups.
- Keep a working action reachable after moving it. This includes import, replace, reorder, trim, split, source project, pending edit approval, mute, solo, track filters, and generation options.

## Playback and preview conventions

| Source | NLA toolbar | Video Preview |
| --- | --- | --- |
| Timeline or Shot Sequence | Play/Pause, Stop, frame step, editable playhead position, and ruler seek | Shared transport when video is playable. Source-specific Export, Fullscreen, and Cast |
| Completed render | Play/Pause, Stop, frame step, and editable position | Shared Play/Pause, Stop, seek bar, timecode, Export, Fullscreen, and Cast |
| Sampling | Ruler and transport remain visible. Play and scrubbing start timeline playback | Latest available frame, render status, and Cast |

Video Preview and NLA controls use the same playback state. Click a Render Queue tile to show that render, including when the tile is already selected. A render with a known timeline span drives the NLA playhead, and seeking inside that span seeks the render. Seeking outside the span or during sampling returns to the editing timeline. Use the source's export action, including Bake WebM for Shot Sequence.

While the Shot Sequence cache builds, show a placeholder when the playhead requests an unavailable frame and keep playback and scrubbing responsive. Keep a ready frame visible while refreshing the cached video. Resume video at the current playhead when the requested frame becomes available.

A playable cast uses receiver playback and time as the transport state. Live sampling uses the existing cast canvas. Keep the local monitoring audio silent during receiver playback.

Overlay Cast at the top right of the video, including during inference. Place Add video and Export to the right of the source title. Use the same 28 px icon buttons as the timeline toolbar. Put Verbose and Copy output at the top of the log pane and let the text fill the space below. Use the vertical divider to resize the preview and expanded log.

Dock playback overlays a seek bar above centered Play/Pause, Stop, Copy Frame, and timecode pills, with Fullscreen after the timecode. Keep a small inset around the overlay and show time remaining on hover over the timecode. Sampling keeps only the Cast overlay.

Fullscreen overlays a seek bar at the bottom of the video above Play/Pause, Stop, timecode, and Exit Fullscreen. Cast sits in the top-right overlay. In both views, reveal controls on pointer movement or keyboard input and fade them after idle. Keep them visible while the pointer is over a control strip, the user is dragging the seek bar, or a menu is open. Fullscreen and the NLA use the same playback state. Space toggles playback, arrow keys seek five seconds, and Esc exits fullscreen.

## Review checklist

Open each stock workspace with representative content. Check lane order, horizontal alignment and scrolling, action placement, hidden controls, and top alignment at normal and narrow sizes. Switch between workspaces while maximized, then reopen with the same settings and verify saved dock sizes. Open a completed render, switch to a sampling preview, and seek the timeline to return. Capture the running app for review.
