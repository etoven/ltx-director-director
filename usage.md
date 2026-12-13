# Your complete guide to Director

## From visual idea to production-ready plan

Start with an image, a video clip or a written beat. Arrange the sequence, describe the motion you want, and turn the plan into a prompt you can shape. Director keeps the timing, media and words together as your idea develops.

![The Aurora workspace with Effects Library and Reference Media](docs/images/panel-overhaul.png)

*The examples use locally authored demonstration projects. Open Help for the searchable offline manual and guided setup.*

## Refine an existing MiniMax prompt

Choose **MiniMax · Prompt Refinement · Annotations Only** for a prompt-only workspace. Paste your text, use `/` to insert editable refinement and constraint notes, and choose **Refine**. The model receives only that text and its annotations. You can save the draft as a project and copy the result without creating timeline segments or importing media.

![A full-size annotated MiniMax prompt editor](docs/images/minimax-prompt-refinement.png)

## Take your MiniMax plan into ComfyUI

Add up to four mixed references through **Reference media**. Video samples offer **Use ref audio only**, and standalone audio files are supported. Choose the branded **Export ComfyUI** action to create the graph from the supplied base workflow and copy its full-resolution media to the configured ComfyUI input folder. Opening media and later conditioning frames are connected using the timeline’s cumulative checkpoint values.

## Your first sequence

1. Open **Help → Setup wizard** to choose Gemini, ChatGPT, OpenAI API or a local writing model. You can edit and organize projects before configuring AI.
2. Choose **LTX Video**, **MiniMax Standard / Keyframes** or **MiniMax Full Reference** from **Project type**.
3. Use **Add media** or drop supported images, MP4 or WebM clips onto the timeline. Use **Add text** for a beat described in words.
4. Arrange the segments and set their durations. Open the **Global Prompt** panel, describe the sequence, and choose a total length or Auto.
5. Use **Generate** in the Global panel to develop all segment prompts. Use the **Segment** panel to work on one beat, or **Unified** to generate or refine the production draft independently.
6. Use **Save to Library** to name and retain the project. Copy the MiniMax brief or use **Export** for LTX timeline JSON.

AI generation is an explicit action. Switching workspaces and adding media let you prepare the plan before submitting a request.

## Queue renders and keep your panels close

Local video, local artwork and cloud image requests share the **Render Queue** on the right icon rail. Render jobs run in order; pause waiting jobs or cancel an individual request. Project thumbnails show a spinner and Waiting or Rendering badge, with distinct local-chip and cloud icons. The project's saved status color stays unchanged.

Enter a **Job name** in the render queue before submitting, or right-click a queued job to rename it. For a video job with saved inputs, choose **Load backup project** to open the project as it was when queued. The live Chromecast strip shows the job name, sequence position, sampling step, percent, sequence countdown (⏱), and elapsed / estimated total job time (Σ). Estimates appear as render timings become available.

The render destination in Video Preview also applies to MiniMax Music, IndexTTS dialogue, Stable Audio Foley and the local writing model. Configure the models on the receiving Director. Choose the voice sample on the submitting computer for dialogue.

In the sequence’s Segment Prompt toolbar, open the arrow beside **Refine** and choose **Refine with intent…** to give one-time instructions for the selected segment.

Click a panel's icon to open it; click again or use its heading arrow to collapse the column. Drag panel headings to rearrange supported docks. [Read the illustrated queue and panel guide](docs/render-queue-and-panels.md).

## Write a story across groups

Open **Panels → Project Narrative** and describe the story from beginning to end. **Generate** writes the group production prompts and the individual segment prompts using each group’s workspace. Linked groups and source-video groups provide continuity for the surrounding scenes.

Leave **Total runtime** on **Auto** to keep the existing timeline length, or enter the finished duration in seconds. Director accounts for blend overlaps and adds text beats and groups when the story needs more time. Use **Refine → Refine with intent…** to revise the story with a specific change. Use the Markdown toolbar for headings, bold, italics and lists. Generate and Refine update an editable outline below your notes in the same box.

Drop an opening picture or click the picture box to browse. A vision-capable writer uses the picture for the story and opening segment. Director also attaches the original as the opening frame if that segment has no media. The picture, notes, outline and runtime travel with the project. Use **Add images…** to attach multiple additional visual references for narrative generation and refinement; select entries and choose **Remove selected** to remove them. These images guide the outline and each group. The writer can also place them into suitable empty timeline beats while preserving existing media. They travel with the project and require a vision-capable writing provider.

New MiniMax groups use Keyframes and a source-side perceptual crossfade. The one-second target snaps to 22 frames (0.9167 seconds), normally 11 frames per side. The flag on a MiniMax sequence reminds you to check the initial render and generate references in Full mode if visual context drifts.

## Extend local MiniMax videos

Add continuations with **V＋**, set each block's length with the timeline controls, and drag the shared mix box's edges to adjust its length. Choose the blend mode in that same box. Marked block lengths add together, with the blends included. [Read the illustrated extension and render guide](docs/video-extensions.md).

Drag the existing time ruler to scrub rendered video and audio. Before rendering, the preview follows the text, image or video conditioning segment beneath the scrub position.

## Every creative tool, at a glance

| Tool | What it helps you do | How to use it |
| --- | --- | --- |
| Image segments | Establish visual checkpoints | Add or drop PNG, JPEG, WebP or GIF media |
| Video segments | Bring source motion into the plan | Add or drop MP4 or WebM clips |
| Text segments | Plan action before a reference exists | Click Add text, then write the beat in the editor |
| Audio strips | Arrange conditioning sound with gaps and overlaps | Drop audio below the sequence, move strips between tracks and frame Start, End and Source in |
| Waveforms and audio scrubbing | Audition timing while editing | Drag the audio ruler, step with arrow keys or press Space to play; collapse or resize the panel with its lower grip |
| Drag reordering | Change the sequence’s progression | Drag a timeline card to its new position |
| Segment duration | Give each action the time it needs | Drag the resize edge or edit the Duration control |
| Frame roles | Identify where an image anchors a beat | Select Start frame or End frame where the workspace supports it |
| Timeline scale | Inspect details or the whole sequence | Use Scale or Auto fit; the far-left scale setting fits the sequence |
| Preview height | Make references easier to see | Drag the dotted grip below the timeline |
| Start-time and resolution labels | Check placement and source size | Read the labels on image and video cards |
| Media replacement | Update a reference while retaining its beat | Use Replace media or Ctrl+drop onto a card |
| Image clipboard tools | Reuse or swap original images | Right-click an image: Copy image or Paste image to replace |
| Text-to-image conversion | Turn a written beat into a visual one | Right-click a text card and choose Convert to image segment |
| Director’s Intent | Set the creative throughline | Describe action, camera, continuity and mood in the shared panel |
| Total length | Guide sequence pacing | Enter a target duration or choose Auto |
| SFX | Request environmental and action sounds | Enable SFX before generation or refinement |
| Spoken Dialog | Guide a speaking performance | Enable Spoken Dialog and set language and accent |
| HDR | Add quality direction | Enable HDR; it adds prompt guidance, rather than changing the source media |
| Reduce Music | Favor scene-specific ambience | Enable Reduce Music for ambient-sound direction |
| Magic Build | Develop the entire LTX plan | Generate segment prompts and global direction from the ordered timeline |
| LTX global prompt | Establish shared continuity | Select Unified to edit the shared LTX production prompt; Global edits Director’s Intent |
| Refine Prompt | Improve wording and pacing | Segment changes only the selected beat; Global acts on the sequence and rebuilds the combined prompt |
| Refine Timing | Adjust a beat’s duration | Select the segment and choose Refine Timing; inspect its updated duration |
| Inline notes | Keep edit requests near their subject | Type `/`, choose a note and press Tab |
| Spelling suggestions | Polish prose as you work | Right-click an underlined word when a system dictionary is available |
| Shared segment editor | Edit and retime individual beats | Select a card in LTX or MiniMax; the unified draft stays independent |
| Timed prompt paste | Reshape the timeline from a written plan | Paste contiguous 24 fps SMPTE ranges into the unified editor |
| Two reference slots | Guide untimed visual attributes | Drop, browse or paste images; choose roles and enter notes |
| Independent drafts | Explore different prompting approaches | Switch between LTX and MiniMax; each workspace retains its own prompt draft |
| Prompt copy | Send the visible text into your workflow | Use the editor’s Copy button |
| Project library | Keep an accessible portfolio of plans | Save to Library, then open Projects |
| Collections | Group related creative work | Set a collection in project details or Properties |
| Search and sorting | Find or arrange saved projects | Search names/descriptions; sort A–Z, Z–A or Custom |
| Status, tags and archive | Track progress visually | Set one status, add multiple tags and archive finished work |
| Tasks and dated notes | Keep next steps with the project | Add, edit, complete or delete notes in Properties |
| Custom project covers | Recognize work at a glance | Choose a segment thumbnail or upload a cover in project details |
| Multiple open projects | Move between active ideas | Switch saved projects while retaining in-memory edits |
| Portable project archive | Carry the editable plan and media | Choose Export Project for a .LTXD file |
| Project video preview | Review the rendered result | Open Preview and add or drop a rendered video |
| Playback and fullscreen | Inspect pacing and detail | Play/pause, click the seek bar or choose Fullscreen |
| Frame capture | Reuse a moment from the render | Right-click the video to export or copy the current frame |
| Project Files | Retain the rendering setup | Add or drop workflow JSON, then export or remove attachments as needed |
| LTX timeline JSON | Hand off the planned sequence | Choose Export in the LTX workspace |
| Download folders | Keep each project’s output together | Set a project folder in Properties or an application default in Settings |
| Recent exports | Find and move finished files | Click the download button, open a file or drag it to another app |
| Custom workspaces | Fit the editor to your process | Open Settings → Workspaces and edit or create a definition |
| Generic engine | Use your own prompting instructions | Choose Generic and a unified or segmented layout |
| Workspace import/export | Reuse a preferred setup | Import or export a workspace definition |
| Dockable panels | Arrange your working space | Move, resize, hide or float supported docks |
| Text scaling | Make the interface comfortable | Set toolbar text scale from 75% to 200% |
| Request controls | Manage provider delays | Configure timeout, retries and cooldown in Settings |

## Learn each workflow

Follow the illustrated guides for practical examples:

- **[Timeline and media](docs/media-and-timeline.md):** build, rearrange, resize and update every beat.
- **[Prompt workflows](docs/unified-workflows.md):** choose MiniMax, LTX or a custom editor and develop the sequence.
- **[Refinement and audio direction](docs/refinement-and-audio.md):** edit with intent, preserve key details and guide sound or dialogue.
- **[MiniMax references](docs/minimax-references.md):** assign visual roles and combine text, frames and source video.
- **[Projects and organization](docs/performance-and-properties.md):** manage your gallery, collections, labels, notes and portable projects.
- **[Video review and project files](docs/video-review-and-files.md):** inspect renders, capture frames and retain workflows.
- **[Exports and custom workspaces](docs/workspace-definitions-and-exports.md):** hand off your plan and personalize the editor.
- **[Installation and setup](install.md):** install the current build, configure providers and create a desktop launcher.

## A working rhythm you can make your own

Build the visual order first, then describe what changes between the checkpoints. Generate a draft, read it alongside the timeline and refine the moments that need attention. Bring the rendered video back to the project, capture a useful frame and use it to plan the next pass. Save the project before finishing the session; use a portable export when you want to carry the work elsewhere.

## Global media catalog

![Global media catalog](docs/images/media-catalog.png)

Open **Media Catalog** from the top toolbar. Dock it beside the timeline or float it on another display. Your image and video collection is available across every project.

Import files or drop files and folders from your file manager. Browse large preview tiles, select several with Ctrl/Shift, and search names, tags, or descriptions. Right-click a selection to edit its tags and short description, move it into a catalog folder, or add it to the timeline. Create folders with **New folder**; select a folder first to create a subfolder. Drag tiles onto a folder to organize them, onto the timeline to insert them, or into a file manager using native file URLs.

Imports copy full-resolution images and videos into Prompt Director’s working folder. Catalog tiles and timeline drags use these managed copies, so moving or deleting the original source does not break your imported media. Same-named files remain separate. Removing a catalog entry or folder keeps the media on disk.

The app ships with **LTX Video**, **MiniMax · Standard**, **MiniMax · Full** and **Generic Prompt Refine**. The two MiniMax workspaces use the official prompt-writing skills. LTX has separate Global and Segment panels; MiniMax additionally provides a Unified panel. Open supported panels through **Panels** in the header. Each keeps its own compact actions. [Arrange visual templates and generate audio](docs/prompt-panels-templates-and-audio.md). The timing overview retains its own resize and hide/reopen handle. Prompt text scrolls within its editor.

Media tags appear as pills on each thumbnail, matching the project cards. Press **F2** to rename a selected tile directly below its image; Enter saves and Escape cancels. Press **Delete** to remove selected catalog entries after confirmation. The managed media files remain available on disk.

The reference-image panel remembers whether you opened or closed it across workspaces and restarts. Reopen it with **Reference images**. The project library retains its chosen dock size when changing workspaces or dock tabs. Media Catalog and video preview use the same blue border as the timeline while accepting a drop.

Double-click a catalog tile, or choose **View media** from its context menu, to open the lightbox. Browse the current folder and search results with **Previous**, **Next**, or the arrow keys; press **Esc** to close. Images fit the viewer while retaining their original resolution for clipboard copy and export. Right-click an image for those actions. Videos use the project preview controls: play/pause, click-to-seek, fullscreen, video export, and right-click frame export or copy. Closing the viewer stops playback.

Reference images have **Export Image** and **Clear** in their context menu. Drag an image out to the filesystem or timeline, and drop a still image into a slot to replace it. Reference images, project tiles, and catalog tiles highlight on hover.

Recent exports show small image and video previews. Use the broom button to clear the history while keeping your exported files. The panel stays open when you switch to another application, making file drags easier; clicking elsewhere in Prompt Director closes it.

![Full-resolution image lightbox](docs/images/catalog-image-viewer.png)

![Catalog video viewer with playback and frame tools](docs/images/catalog-video-viewer.png)

Global timing instructions such as `/refine-global Resize the segments proportionally to 15 seconds` work through **Global → Refine** in LTX and MiniMax. Segment refinement can resize the selected card. Segment refinement stays on that beat. Global refinement acts on the full sequence and rebuilds the unified production prompt. Manual segment edits update the matching template section immediately. The compact MiniMax conditioning strip shows frame times, source trims and setup fixes; editing a section timecode moves or resizes its corresponding timeline entry.

## Workspace sequence limits

In **Settings → Workspaces**, set **Maximum sequence length** or select **No limit**. The limit covers the whole timeline: LTX defaults to 20 seconds and MiniMax to 15 seconds. Dragging or editing a duration stops at the remaining sequence budget. After refinement or Magic Build, Director shortens the final segment first; if that cannot fit the plan, all durations scale proportionally. Media and segment order remain intact. Imported plans and workspace changes use the same budget.

The ComfyUI export puts the production prompt in a tall group along the left edge, with the remaining groups packed beside it.

## Completed shot sequences

Ctrl-click projects inside a collection and use **Group selected projects** to combine their editable prompt timelines in the displayed order. Each bracketed group retains its segment prompts, Unified Prompt, workflow type, images and reference images. Selecting a group loads the existing bottom controls and editor. Rendered videos are optional.

Each collection includes a **Shot Sequence** tile. Drop finished movies onto its thumbnail NLA timeline at the blue insertion marker and reorder them. Select a shot to set its blend, overlap and overlap side using the existing top controls. New shots copy a neighbor’s settings; each shot then keeps its own settings independently. Drag either edge of a video or audio strip to trim both together. **Split at playhead** creates two adjoining pieces; their source media stays intact. Its context menu also offers shot status, export and Delete. Segment export uses the trimmed interval and copies the original video/audio codecs; stream-copy cuts can follow source keyframes. Use **Left/Right** on the timeline or player to step back/forward one frame. The assembled preview updates automatically in background workers, with source audio and a scrubhead linked to the player. Green regions are cached; red regions are rebuilding. Workfiles persist in the per-user cache so unchanged clips and joins can be reused. The default join is a 1-second source-side perceptual crossfade. **Bake WebM** writes the full-resolution sequence with audio and configurable CRF (default 15). [Read the illustrated guide](docs/shot-sequences.md).

## Storage, backups and reset

Open **Settings → Storage and backups** to see cache disk usage and remaining free disk space. **Clear unused cache** removes disposable workfiles while retaining media used by open projects. Preview workfiles rebuild when needed.

**Export complete setup** saves open projects and ZIPs the full configuration and project-data folders, including preferences, stored API keys, custom workspaces, collections, projects, catalog entries and managed media. Cache files are excluded. **Import complete setup** validates the ZIP and prepares it for the next launch. Close and reopen Prompt Director to apply it. Managed paths are updated for the destination computer; files outside the configuration and project-data folders remain external.

**Reset settings** asks for confirmation before preparing a reset for the next launch. It restores application preferences and workspace definitions to defaults, removes stored API keys, and retains projects, collections and managed media.

![Cache disk usage and full setup backup controls](docs/images/storage-settings.png)

## Setup, local generation and interactive help

Use **Help → Setup wizard** to choose writing and image sources, configure local H3 and Flux models, and learn the core workflow. **Help → Interactive illustrated manual** opens the complete offline guide with search, chapter navigation and a guided tour. [Read the illustrated local generation guide](docs/local-generation-and-setup.md).
