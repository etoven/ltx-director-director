# Studio timeline

Visual media and text prompts share one track. Double-click a dialogue cue to edit the quoted words while preserving the surrounding production prompt. The native prompt panels remain available through Panels.

![Studio timeline with timed dialogue and three real audio lanes](images/studio-v3.png)

Play and pause use the existing sequence audio/video transport. The previous and next controls seek to clip boundaries. Snap toggles an eight-pixel magnet for ruler seeks, visual trim handles and audio moves/trims; editing remains frame-aligned. Audio lane M and S controls mute or solo monitoring. All, Dialog, SFX and Music filter the displayed lanes. Properties opens the existing start, end, source-in and track fields.

The right rail adds media or text, rewrites from the combined prompt, re-times the complete sequence and adds a MiniMax continuation. These use the existing controllers and provider/model settings.

![Three native 15-second groups with one-second blends](images/studio-v3-groups.png)

Groups retain their own settings, source prompts and render caches. Each group bar shows its duration. Overlapping groups sit on separate rows. The brighter part of both bars marks the same frames, with the fade curves directly below.

![Overlapping timeline groups with an editable frame count and blend menu](images/shared-overlap.png)

Each continuation receives the preceding video's trailing clip as a video conditioning segment at time zero, with its length set by the blend duration. This render input is prepared automatically. FL2VA uses its video conditioning lane. Hard cuts start without the inherited clip.

In Render Queue, drag waiting jobs or waiting generation groups to change their order. Dependent blocks stay after their source. Use the × on a job to cancel and remove it with dependent work. Sweep clears completed, cancelled and failed entries. Output files remain available on disk. Queue updates retain your scroll position and selection.

The local video preview keeps the last valid frame visible while the next preview loads and between render stages.

### Dragging and matching existing joins

In Keyframes and Reference, drag the frame count left to increase the overlap or right to shorten it. Click the count to enter an exact number of frames. Open the adjacent menu to change blend mode or side. The timeline’s snap settings apply. Drag the body of an upper group bar horizontally over its neighbour to create a blend. Slide the bars apart to shorten it or return to a hard cut. The left grip adjusts the incoming overlap. The right grip resizes the group. Drag the six dots to reorder groups.

**Source side** places the divider below the outgoing group’s end. **Destination side** places it below the incoming group’s start. Both settings show the same shared frames in the upper bars.

The NLA toolbar’s **Align matching clip frames** button compares neighboring attached videos in the background, allowing small compression differences. It compares complete tail and head windows using both image detail and motion. If several offsets look alike, it keeps your existing timing. It never changes either clip’s In or Out point to force a match. Unmatched joins retain their timing.

In **Shot Sequence / segments mode**, drag the body of a video or its linked audio strip horizontally to move it against the previous clip. The resulting overlap is the blend duration, snapped using the timeline settings. Drag the title header to reorder; edge handles still trim source media.

**Align matching clip frames** requires at least two selected neighboring clips. Only joins whose two clips are selected are scanned. Matching changes their overlap, preserves all existing source trims, and persists when the project reopens. Reset an unwanted existing trim manually before aligning if you want that footage included.

Alignment also works in **Keyframes** and **Reference** mode: Ctrl-click neighboring group headers to add them to the selection, or Shift-click to select a range, then use **Align matching clip frames**. Only selected neighboring groups are compared. Prompts, authored timing, and start/end images remain intact.

Recovered joins use the same number of matched frames on both sides. The blend control displays that actual playback window at its aligned location, with the source and destination frame ranges in its tooltip. Changing between blend types preserves the matched bounds. The same ranges are used by preview and export and survive save/reopen and switching between authoring and Shot Sequence views.

Ctrl-click toggles whole groups in the selection, from a group header or strip body. Every selected group is highlighted; a normal click selects only its group. Alignment retains the selected groups after updating the timeline.

All three views show the full shared interval. For example, **11f** beginning at frame 1312 runs through frame 1322 inclusive. Both clips contribute to those 11 frames. The assembled timeline counts the interval once. In Keyframes and Reference, click either bar in the highlighted area to select that group. Keyframes retains its own conditioning limits. Model padding stays outside the timeline. Resizing a group keeps the timeline viewport fixed throughout the handle drag.

The shaded overlap window in Shot Sequence shows its frame count directly over the filmstrip. This count updates live while dragging the strip, including before releasing the mouse. Switching between Keyframes, Reference, and Shot Sequence preserves the current zoom and the timeline time at the left edge of the viewport. Auto fit remains available when you want to fit the new representation to the panel.

While sliding an NLA strip, the player updates the frame under the current playhead first. The remaining preview rebuilds after the edit; newer drag positions replace stale requests without moving the playhead.

Selecting **Hard cut** removes the shared area and displays **0f**. The menu stays available so you can switch back to a blend.

Audio waveforms are centered in their strips. Open a strip’s properties from its track controls to edit timing, track, gain, mute/dim, speaker routing and room placement. Drag the source waveform handles to trim; click the waveform to choose where Preview Audio begins. The preview auditions up to ten seconds with the current mix settings. Normalize targets −1 dBFS using the selected waveform peaks; Boost and Trim adjust gain by 3 dB.

The room panner controls left/right, front/back, height and divergence. Height is retained for 7.1.4 PCM exports in WAV or QuickTime MOV; the properties preview is stereo. These are channel-based mixes, without Dolby Atmos object metadata. Save applies the draft; closing the window without saving discards it. Reset restores mix defaults without changing timing.

![Audio strip properties with waveform overview, timing, gain and room panner](images/audio-strip-properties.png)

The properties dialog includes a rendered listening room and top-down panner with live sound-position markers. Level meters use blue, teal, green, yellow and red dB bands with a peak-hold marker. The room assets scale with the dialog while routing and mix controls remain editable.

Rendered-video soundtracks share the numbered NLA audio lanes, defaulting to A4/A5 alongside A1–A3. Their gear-button properties offer gain, mute, routing, room position and track reassignment. Soundtrack timing stays linked to the video; dragging its NLA strip or trim handles edits the same video timing and blend. Incoming/outgoing blend windows remain visible. Soundtracks are mixed once, with their spatial settings applied before the existing audio joins in preview and export.

The audio properties footer contains Preview Audio, Save, and Reset to Default. Gain, mute/dim, routing and spatial changes update the streamed preview as it plays. Timing or waveform-seek edits keep audition active while the new source position is prepared.

Keyframes mode also exposes soundtracks from existing uploaded-video groups, including older projects whose media is stored on the authored sequence. The linked audio lanes repopulate when reopening a project even if its video preview is already cached. Source trims and blend settings are retained.

Live inference previews use the video panel without starting media playback or
changing the timeline playback counter. Click or scrub the timeline ruler to
return to the full project. Click a rendered queue tile, a pending tile with an
attached video, or an NLA video strip to load just that clip. Dialogue lanes also
recognize speech enclosed in `<d>...</d>` and preserve the tags when editing it.

Right-click a group header and choose **Export…** to save that group as a portable `.ltxd` project, including its prompts, media, attached render and overlapping audio. Choose **Replace…** to load a project file into that group as editable contents. Other groups and the existing boundary blend remain in place; the imported contents are independent of the source file.

Right-clicking a group selects it before opening the menu. In grouped Sequence view, choosing or dropping a video in Video Preview attaches it to that group and displays the new clip, preserving the group’s authored prompts and boundary blend.

### Split uploaded footage by shot

In **Shot Sequence**, right-click an uploaded video strip and choose **Split into groups by shot** beside **Split at playhead**.

![Shot Sequence menu with Split into groups by shot highlighted](images/shot-detection.png)

Director scans the trimmed range in the background. Each detected cut starts a new group that uses the same source file. The new groups meet at hard cuts. Existing blends with neighboring clips stay in place, and Director skips cuts inside those overlaps. Linked groups are read-only.

Gradual dissolves can be hard to detect. To add a missed cut, position the playhead on the first frame of the next shot and use **Split at playhead**.

### Crop a sequence video

Use the crop button at the lower right of the track controls to frame **all groups and segments**. This works before any video has been uploaded or rendered. The global editor starts at the beginning of the sequence and shows the first non-black video frame within the trims. It skips black clips and leaves the playhead in place. If no picture is available, it shows the project canvas.

![Global crop on the project canvas with no uploaded video](images/sequence-global-crop.png)

Right-click a video strip and choose **Crop video…** to adjust that strip independently. **Crop sequence track…** opens the same global control as the track button.

![Video strip menu with crop actions](images/sequence-crop-menu.png)

The individual strip editor opens the original video at the playhead, or near the middle of the strip when the playhead is elsewhere. Drag inside the frame to reposition it, or drag a handle to resize it at the project aspect ratio. The frame snaps to center and edges. When Director finds black bars, choose **Fit inside black bars** to leave a small margin inside the picture and exclude the softened border.

![Shared crop editor showing a video framed inside its black bars](images/sequence-crop.png)

**Apply crop** updates the timeline, blends, and baked video without rewriting the original file. The sequence crop applies after the individual strip crops. **Clear track crop** restores each strip’s own framing. **Clear strip crop** removes only the individual adjustment. **Export original segment…** exports the source interval without either effect.
