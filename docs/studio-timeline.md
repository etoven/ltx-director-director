# Studio timeline

Visual media and text prompts share one track. Double-click a dialogue cue to edit the quoted words while preserving the surrounding production prompt. The native prompt panels remain available through Panels.

![Experimental studio timeline with timed dialogue and three real audio lanes](images/studio-v3-experimental.png)

Play and pause use the existing sequence audio/video transport. The previous and next controls seek to clip boundaries. Snap toggles an eight-pixel magnet for ruler seeks, visual trim handles and audio moves/trims; editing remains frame-aligned. Audio lane M and S controls mute or solo monitoring. All, Dialog, SFX and Music filter the displayed lanes. Properties opens the existing start, end, source-in and track fields.

The right rail adds media or text, rewrites from the combined prompt, re-times the complete sequence and adds a MiniMax continuation. These use the existing experimental controllers and provider/model settings.

![Three native 15-second groups with one-second blends](images/studio-v3-groups.png)

Groups retain their own settings, source prompts and render caches. The brackets show each block's duration. The blend panel shows the crossing curves, duration, blend mode and overlap side.

![Blend controls between adjacent groups](images/group-blend-controls.png)

Each continuation receives the preceding video's trailing clip as a video conditioning segment at time zero, with its length set by the blend duration. This render input is prepared automatically. FL2VA uses its video conditioning lane. Hard cuts start without the inherited clip.

In Render Queue, drag waiting jobs or waiting generation groups to change their order. Dependent blocks stay after their source. Use the × on a job to cancel and remove it with dependent work. Sweep clears completed, cancelled and failed entries. Output files remain available on disk. Queue updates retain your scroll position and selection.

The local video preview keeps the last valid frame visible while the next preview loads and between render stages.

### Dragging and matching existing joins

Drag the blend strip itself, or either blend edge, to set the overlap. The timeline’s snap settings apply. Drag a group’s bracket header to move that complete group; the right edge continues to resize its duration.

The NLA toolbar’s **Align matching clip frames** button compares neighboring attached videos in the background, allowing small compression differences. It checks every frame within the current clip In/Out bounds and finds the longest complete shared source-tail/incoming-head window. It never changes either clip’s In or Out point to force a match. Unmatched joins retain their timing.

In **Shot Sequence / segments mode**, drag the body of a video or its linked audio strip horizontally to move it against the previous clip. The resulting overlap is the blend duration, snapped using the timeline settings. Drag the title header to reorder; edge handles still trim source media.

**Align matching clip frames** requires at least two selected neighboring clips. Only joins whose two clips are selected are scanned. Matching changes their overlap, preserves all existing source trims, and persists when the project reopens. Reset an unwanted existing trim manually before aligning if you want that footage included.

Alignment also works in **Keyframes** and **Reference** mode: Ctrl-click neighboring group headers to add them to the selection, or Shift-click to select a range, then use **Align matching clip frames**. Only selected neighboring groups are compared. Prompts, authored timing, and start/end images remain intact.

Recovered joins use the same number of matched frames on both sides. The blend control displays that actual playback window at its aligned location, with the source and destination frame ranges in its tooltip. Changing between blend types preserves the matched bounds. The same ranges are used by preview and export and survive save/reopen and switching between authoring and Shot Sequence views.

Ctrl-click toggles whole groups in the selection, from a group header or strip body. Every selected group is highlighted; a normal click selects only its group. Alignment retains the selected groups after updating the timeline.

The blend editor shows the two-sided span: **6 trailing source frames + 6 leading destination frames = 12 frames total**, straddling the join. Playback blends the corresponding shared frame pairs. Resizing a group keeps the timeline viewport fixed throughout the handle drag.

The shaded overlap window in Shot Sequence shows its frame count directly over the filmstrip. This count updates live while dragging the strip, including before releasing the mouse. Switching between Keyframes, Reference, and Shot Sequence preserves the current zoom and the timeline time at the left edge of the viewport. Auto fit remains available when you want to fit the new representation to the panel.

While sliding an NLA strip, the player updates the frame under the current playhead first. The remaining preview rebuilds after the edit; newer drag positions replace stale requests without moving the playhead.

Selecting **Cut** keeps the blend editor at its previous width, including after the controls rebuild. Playback still uses a hard cut with no overlap.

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
