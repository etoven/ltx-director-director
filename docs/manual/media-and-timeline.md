# See every beat. Shape every transition.

## Build the sequence in pictures and words

Director’s timeline gives your prompt a visual structure. Each card has a duration, a place in the story and a prompt you can edit. Mix reference images, source clips and text to describe the sequence at the level of detail you have today.

![A visual opening, a written walking beat and a finishing image on the timeline](images/timeline-and-magic-build.png)

Click the timeline ruler or a strip, then press **Left** or **Right** to pause and move one frame. Hold a key to keep stepping. While previews load, the playhead continues across missing frames. At the end of a sequence it holds on the final frame. Use **Stop** to return to the start.

Segment cards keep their place while previews load. Scroll the timeline to load previews for the clips in view. Incoming images gently open from the center when interface animations are enabled.

## Bring in the right material

| Segment | Use it for | Add it with |
| --- | --- | --- |
| Image | Identity, composition, an opening state or a target pose | Add media or timeline drag-and-drop; PNG, JPEG, WebP and GIF |
| Video | Source footage or movement context | Add media or timeline drag-and-drop; MP4 and WebM |
| Text | An action, pause or transition without its own reference image | Add text |

Drag an image onto the timeline to create a new image segment with a blank prompt. Hold **Ctrl** while dropping onto an existing card to replace its media and keep its prompt and timing.

### Insert, move or split

Drag the body of a card to move just that segment, even when the whole group is highlighted. For either a card or an image, aim near an edge to snap to the boundary. At the join between two groups, move slightly onto the side that should receive the card. Check the group number in the dashed placeholder.

![Moving one segment to the start of Group 2](images/timeline-boundary.png)

Move farther inside a card to preview a split. **Split at 48f** means 48 frames from the start of that card. Release to place the new image or moved segment between the two pieces. The second piece resumes from the cut with the same prompt and source. The group's time limit still applies.

![The solid line marks a cut 48 frames into the destination card](images/timeline-split.png)

Use **+ → Add empty group** or **Shift+G** to add a group after the current one. Drag the dotted grip on a group header to move all its cards together. Moving the last card out of a group leaves a blank text segment to retain the group's settings and attachments. Linked groups remain read-only.

### Other media

Project archives and Director JSON dropped into supported project or timeline areas open or import their workspaces.

Videos use a preview frame from the clip’s final second for the timeline and AI image context. The complete source clip remains available for project storage and export. A GIF is handled as image media; use MP4 or WebM for a video segment.

## Make timing tangible

Drag a card to reorder the sequence. Select it and enter a precise value in **Duration** to edit its length. The sequence summary shows the total; each card shows its starting time. Image and video cards also show source resolution.

Drag the dotted divider **between two cards** to transfer time from one to the
other: moving it right lengthens the left segment and shortens the right, and
moving it left does the reverse. Their combined duration and every later start
time stay fixed. The drag snaps to frames and stops at one frame per segment or
the available video source limits. The final card's right grip changes the
overall length; the Duration field still edits a single card.

Recognized timecodes in the **unified prompt** follow manual timeline edits
immediately, using local pattern matching without an AI request. Director
counts through the segments in order and highlights `MM:SS.xx`, `HH:MM:SS`
and 24 fps SMPTE codes. A range uses both segment boundaries; a lone code uses
the segment's **Start** or **End** frame mode. Reordering cards, dragging a
divider, editing Duration or changing that frame mode updates the codes while
preserving your prose. Resizing keeps the text cursor and selection in place.

Click a card to emphasize its matching timecode and scroll the unified prompt
to it. The cursor lands just after the start code, or the end code in End mode.
Typing refreshes the highlights without changing the timeline or rewriting
your text. Broken codes are skipped, later valid codes continue matching in
order, and extra cues stay as written. Repair a code to reconnect it on the
next timing edit.

![Moving the first divider updates both ranges; the selected second segment's timecodes are emphasized](images/unified-prompt-timecodes.png)

Use the **Re-time all** clock button beneath Rewrite Timeline in the right rail
to distribute time using dialogue delivery, action, camera movement, frame roles
and shot pacing. Set the sequence-length box below the timeline to the desired
total first; **Auto** (0) keeps the current total. The proposal moves the tiles
and offers approve/revert controls. Approving or rejecting any timing change
resolves the complete timing pass. Segment prompts, visual directions, global
guidance and the unified prompt remain unchanged. Video source limits and the
workspace's duration limit still apply.

![Timeline timing controls and timing-only review](images/timeline-timing.png)

Right-click a card and open **Split segment**. **At clicked position** divides
the card where you clicked. **2-way split** and **3-way split** create equal,
frame-aligned parts with these choices:

| Choice | Result |
| --- | --- |
| Keep prompt | Each part keeps the original prompt |
| Divide prompt with AI | The model distributes the prompt's action beats chronologically across the parts |
| Hard cuts + close-ups with AI | The model divides the action into shots, establishing it first and cutting to close-ups in later parts |

Every split preserves total duration and original media. Video parts use
consecutive source intervals. AI splits use the configured prompt provider and
offer one review for the entire split: approve any part to keep all parts, or
deny any part to restore the original segment. Other segments and the combined
prompt stay as authored. Each part needs at least one frame. Pending timeline
reviews and the workspace's **Maximum shots** setting control availability.

![The segment split menu with two-way and three-way options](images/segment-split-menu.png)

![Prompt-preserving, AI division and hard-cut options](images/segment-split-options.png)

Use **Zoom** beside the timeline ruler to inspect a passage. The
**Fit timeline** icon at the right edge brings the whole sequence into view; moving
Zoom all the way left also fits the sequence. Drag the dotted lower grip to
make the visual previews taller. Smooth horizontal scrolling helps you move
through longer plans.

The conditioning tiles beneath the timeline show larger previews, frame roles
and Start/End timing values. Text segments remain in the overview with their own
prompts and time ranges; adding, resizing or removing a segment updates the strip.
Scroll horizontally to see additional segments and references. Drag the dotted handle beneath the tiles down to enlarge them, or
up to hide the strip completely. Double-click that handle to hide or reopen
the strip. Its size and collapsed state are remembered.

![Timeline navigation and readable conditioning tiles with their own resize handle](images/timeline-navigation.png)

There is no fixed segment-count or total-length cap in the editor. The renderer you use still determines which output lengths it can produce.

## Place conditioning audio beneath the sequence

The **Audio** timeline is available in every workspace, including Shot Sequence.
It starts collapsed and opens when you add sound, leaving space for the editors.
Use **＋ Audio** to import WAV, MP3, FLAC, Ogg, Opus, M4A, AAC or AIFF sound,
or drop several files directly onto a track. Video containers with an audio
stream are also accepted. Each strip displays a waveform of its source sound.

Drag a strip freely along its track or onto another track. Strips can overlap,
start together or leave any amount of silence between them. Moving or trimming
one strip leaves the other strips in place. Drag either edge to frame its source
interval; select it to enter exact **Start**, **End**, **Source in** and **Track**
values. Times snap to 24 fps frames. Changing Start moves the strip; changing End
trims its length; Source in chooses where playback begins in the original file.

![Native audio timeline with independent waveform strips, a gap in the wind track, overlapping cues and exact frame controls](images/audio-timeline-proof.png)

Drag the audio ruler to scrub with an immediate playhead and time readout plus
brief audio audition. The arrow keys step by one frame. **▶** or Space on the
audio timeline plays the strips together, including silence in the gaps. In
Shot Sequence, scrubbing also seeks the movie preview. Select **Mute** to silence
one strip, or clear **Conditioning** to exclude all independent audio from
audition and LTX export.

Drag the dotted grip beneath the audio tracks to resize the panel. Drag up or
double-click the grip to collapse it; double-click again or use the header arrow
to reopen it at its previous size. Tracks scroll vertically when needed.

Native **.LTXD** saves include the original audio files, track positions and source
trims. LTX timeline JSON export copies enabled, unmuted audio into the configured
ComfyUI input folder and includes independent audio segments. Other renderer
handoffs and the completed-shot movie bake do not yet consume these independent
audio tracks.

## Anchor the opening and the destination

**Start frame** tells a compatible workflow to begin a segment from its supplied image. **End frame** describes the image it should reach by that segment’s end. These controls are available in LTX and MiniMax.

Clicking a card keeps your chosen prompt box open, including when you click the
selected card again. Choose **Segment** in the prompt selector to edit the selected
card's wording, or **Global** for whole-sequence direction. MiniMax keeps an
independently editable unified production prompt below it. Refining a segment
can update its duration and the timeline; typing in the unified box preserves
segment timing.

![Shared segment editing with the full production prompt below](images/shared-segment-editors.png)

## Update the image without rebuilding the beat

Use **Replace media**, or hold **Ctrl** while dropping media onto a card, to retain its duration, prompt, role and identity while changing the source. This is useful when a revised pose or a cleaner frame is ready.

An image card’s context menu includes **Copy image** and **Paste image to replace**, using the original-resolution source. For a text card, **Convert to image segment** lets you add an image while keeping the written beat. **Export image** and **Export video** place the original media in the project’s download folder.

Choose **Convert to text segment** on an image or video card to keep its prompt,
visual direction and duration as a text beat. Its original file remains intact;
the text segment carries no media or source trims.

When opening older projects, Director checks the stored media type and
normalizes media names and cache extensions. Duplicated attachments and media
exports use safe filenames with the actual file extension, preserving the
original source bytes.

Delete a card with its close control, the toolbar’s **Delete selected** action or the context menu. Revisit the surrounding action after a large sequence change so the written transitions still describe the plan you intend.

## Build the plan from a timed brief

In a unified workspace, paste a brief whose timed-action lines use 24 fps SMPTE ranges:

```text
00:00:00:00 - 00:00:03:00: Establish the traveler beneath the aurora.
00:00:03:00 - 00:00:08:00: Follow the traveler toward the overlook.
00:00:08:00 - 00:00:12:00: Settle into a quiet horizon hold.
```

Director matches the actions to existing segments in order, preserves their media, resizes their durations and creates text segments for extra valid actions at the end. A whole-brief paste replaces the brief; a timed-action-only paste retains the surrounding sections.

Start at zero and keep ranges continuous, ascending and nonempty. The final two digits are frames from 00 to 23. If a range is missing or invalid, unmatched cards turn gray while their media remains intact. Correct the timed block or refine the prompt to reconnect the plan.

**Continue:** [Prompt workflows](unified-workflows.md) · [Exports](workspace-definitions-and-exports.md) · [Complete feature guide](usage.md)

### Move a finished group to another project

Right-click the group header and choose **Export → Project group (.ltxd)**. Save the `.ltxd` file.
The file carries the editable segments, group audio and attached video with its trim.
Drop the file on another timeline to insert the group, or import it into the
library to use the finished video as the project preview. Groups without an
attached render can still be exported for editing.

### Add an empty group between two shots

Right-click the group header and choose **Add empty project group after**. In
Sequence view, right-click the shot. The new group starts with one blank
13-second segment in **MiniMax · Reference**. Its incoming **Perceptual
crossfade** overlaps the preceding group by 11 frames, or less if the preceding
clip is shorter.

Open **Settings → Application → Group Defaults** to change the
workspace, total duration, segment count, blend and overlap. Multiple segments
share the duration evenly to the nearest frame. Changes apply to future
insertions only.

![Application defaults for empty groups](images/empty-group-defaults.png)

### Select and edit audio

Click an audio strip to highlight its track and outline the selected waveform.
Right-click the strip to open properties, mute or solo it, or change the whole
track. **Duplicate strip** places a copy immediately after the original.
Duplicate and remove are available for independent audio. Audio belonging to a
video stays with its source.

### Split a group and customize hotkeys

Place the playhead inside a group, clear of the blends at either end. Right-click
the group header or Sequence shot and choose **Split group at playhead**. The
two groups meet at a cut, so the sequence keeps its duration. A segment that
crosses the playhead keeps its prompt on both sides.

| With the timeline focused | Default key |
| --- | --- |
| Split group at playhead | Ctrl+Shift+S |
| Split the selected strip | S |
| Add empty project group after | Shift+G |
| Crop selected media | C |
| Mute or solo selected audio | M or Shift+S |

**Ctrl+Shift+S** still runs **Save All** outside the video timeline.
Open **Settings → Application → Hotkeys**, click a field and press a new
combination. Clear the field to unbind it, or choose **Restore default hotkeys**
to reset all bindings. Click **Save** to apply.

![Timeline, project and editor hotkeys](images/application-hotkeys.png)

## Assign keyboard shortcuts

Open **Settings → Application → Hotkeys**. Search for a command, select its row, then click the shortcut field below the list and press the new combination. Clear the field to unbind it. Save Settings to apply the changes.

![Filtering the shortcut list for render commands](images/render-hotkeys.png)

| Command | Default | Target |
|---|---|---|
| Queue Group | Ctrl+Enter | Active group |
| Render Next | Ctrl+Shift+Enter | Active group or selected queue job |
| Render Now | Ctrl+Alt+Enter | Active group or selected queue job |
| Render Again | Ctrl+Shift+R | Selected queue job |

Use the main Enter key, shown as Return in Settings. Focus the render queue to target a job. With a group menu open, the shortcuts apply to that group. Each status label you add in **Status Tags** gets its own shortcut row. Use the shortcut with the library, timeline, shot or queue selection you want to change.

Open a menu or dialog once to discover its context-specific commands. Shortcuts work in the open menu, including its submenus. For buttons, show the relevant panel first. If several identical buttons are visible, focus the one you want. New shortcuts stay inactive while you type in a text field.
