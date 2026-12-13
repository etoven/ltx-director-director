# Prompt Director

## Shape the moment. Direct the sequence.

**Your images, your story, your timing—brought together in one creative workspace.**

Build a visual plan for AI video, turn it into a detailed production prompt, and refine every beat while the timeline stays in view. Prompt Director gives you a hands-on way to direct **MiniMax H3** and **LTX Video 2.3**, with **Gemini or OpenAI** helping you develop the words behind the motion.

![The Aurora workspace: a visual timeline, creative direction and one continuous MiniMax production brief](docs/manual/images/studio-v3.png)

*Current working version: Aurora 1.13.0a362 on `main`. Screenshots show the native app with an authored demonstration project.*

## See the story before you generate

The studio track view places visual and text clips above timed dialogue and independent audio lanes. Use **Snap** beside transport to snap seeks and trim/move edits to nearby clip boundaries, the playhead, and whole seconds. The action rail retains the group-aware rewrite, re-time, and continuation actions. [See the studio controls and grouped sequences](docs/manual/studio-timeline.md).

Put images, MP4 and WebM clips, and text beats on a timeline that shows how long each moment lasts. Drag to reorder. Pull a segment’s edge to change its duration. Zoom in to shape a transition or fit the whole sequence into view. Start times, frame roles and resolution badges keep the important details close at hand.

Replace a frame without rebuilding the beat. Copy an original image to the clipboard, paste a new image into its place, or turn a text idea into an image segment when your next reference is ready. The workspace grows with the sequence. Configurable duration budgets default to 20 seconds for LTX and 15 seconds for MiniMax; choose No limit for longer plans.

![Image checkpoints and a text action beat arranged on a duration-scaled timeline](docs/manual/images/timeline-and-magic-build.png)

**[Explore the timeline and media tools →](docs/manual/media-and-timeline.md)**

Arrange independent audio strips beneath the sequence in every workspace. Drop
multiple sound files, preview their waveforms, leave gaps or overlap tracks, and
frame their start, end and source-in points. Scrub to audition sound with a live
playhead, or play the tracks together. Collapse the panel or drag its lower grip
to resize it. Portable projects retain original audio, and LTX timeline JSON
includes enabled, unmuted strips. Other renderer handoffs and the completed-shot
movie bake do not yet use these independent tracks.

![Independent waveform tracks with free placement and audio framing controls](docs/manual/images/audio-timeline-proof.png)

## Direct a complete film—or one precise beat

| Your creative approach | Your workspace | Your result |
| --- | --- | --- |
| Combine opening and closing frames, source video and visual references | **MiniMax** | A brief shaped around the roles of your supplied assets |
| Develop the movement of each timeline segment | **LTX Video** | Individual segment prompts and a shared global prompt, ready for Director JSON export |
| Bring your own prompting style | **Generic workspace** | A unified or segmented editor with your own generation and refinement instructions |

**Three independent prompt panels.** Open **Segment** and **Global** from **Panels** in the header; MiniMax also provides **Unified**. Arrange or float each panel independently. Segment edits one beat; Global directs the full sequence. Unified follows one complete workspace template, with live section edits and timeline synchronization. [Templates, audio panels and model switching →](docs/manual/prompt-panels-templates-and-audio.md)

In the Unified panel, Generate and Refine edit production text only. **Rewrite timeline from combined prompt**, beneath the timeline's add buttons, applies a MiniMax brief to the segments. The **up arrow** rebuilds production text from the entire ordered timeline. Both synchronization actions preserve their source. The timing overview, frame roles, inline review and media tools remain available.

**Rewrite timeline** reads the existing image checkpoints and segment JSON alongside your completed combined prompt. It retimes the original frames, updates each segment's action, and creates missing beats when needed—without rewriting the combined prompt. New visual checkpoints can use the existing artwork-generation flow. The familiar timeline resizing and review animations show exactly what changed.

**Generate Artwork** is available on each text or image segment's right-click menu. For a text beat, create its image from the current segment prompt plus nearby written and visual references. For an existing image, refine its original artwork toward the segment prompt while preserving its subject, composition, and visual continuity. Image generation uses your configured image API provider and keeps the current media in place until a successful result.

MiniMax action cues and timeline segments stay connected. Select a beat to focus its action. Change its timing and the cue boundaries follow. Paste a timed production brief, then use **Rewrite timeline** to reshape the sequence around that plan.

In LTX, **Magic Build** develops the whole sequence; **Refine** and **Refine Timing** let you concentrate on the selected beat. You can switch between workflows while keeping their stored drafts with the project.

![LTX’s selected-segment editor, Magic Build and focused refinement controls](docs/manual/images/ltx-workspace.png)

**[Choose your workflow →](docs/manual/unified-workflows.md)**

Timeline workspaces provide independent dockable prompt panels. MiniMax retains its independent production draft and the conditioning/timing overview beneath the timeline. The default list contains **LTX Video**, the official skill workspaces **MiniMax · Standard** and **MiniMax · Full**, and **Generic Prompt Refine**. The skill variants retain the supplied writing conventions and add variables for the detected workflow, asset map, timing, creative direction and audio options.

Refining a prompt you already have? Choose **Generic Prompt Refine** for a full-size editor with no timeline. Paste your text, add inline notes and click **Refine**. It preserves your production format and uses only the text and annotations you supply.

Bring up to **four reference images, videos or audio samples** into your MiniMax workspace. Use a video’s soundtrack alone when its sound matters more than its appearance. **Export ComfyUI** turns the timeline and production prompt into the supplied MiniMax workflow, copies its media into ComfyUI’s input folder and wires the conditioning guides at their timeline times.

![Mixed references and direct ComfyUI export](docs/manual/images/minimax-comfyui-export.png)

## Give the AI a direction worth following

Describe the performance, camera movement, continuity and mood in **Director’s Intent**. Set a target duration, add sound-effect direction or spoken-dialog guidance, and keep these choices as you move between modes. Collapse the panel whenever you want more writing space.

Keep your editing requests beside the passage they affect. Inline **Refinement, Global refinement, Keep, Avoid and Focus** notes make your intentions visible and editable inside the prompt. Refine the draft, review the result, and copy the text when it is ready.

![Editable inline direction notes within the production prompt](docs/manual/images/inline-refinement-notes.png)

**[Explore refinement, sound and dialogue →](docs/manual/refinement-and-audio.md)**

## Keep identity, atmosphere and composition in view

Four untimed reference-media slots in MiniMax Full Reference let you guide **Identity, Wardrobe, Setting, Visual style, Object / prop or Composition**. Add a picture by dropping it, browsing or pasting; explain the attributes you want in its notes. Timeline media sets the chronology. These image slots supply visual guidance.

![Reference images with explicit visual roles alongside the timed production brief](docs/manual/images/minimax-references.png)

**[Make the most of reference images →](docs/manual/minimax-references.md)**

## Keep your media ready for the next project

Open the dockable **Media Catalog** to browse images and videos as large preview tiles. Organize your collection into folders, add searchable tags and short descriptions, and select several assets at once. Drag media onto the timeline, between catalog folders, or into your file manager. Double-click any tile to open a spacious image or video lightbox, with full-resolution image export and the same video playback and frame tools as the project preview.

![Global image and video catalog](docs/manual/images/media-catalog.png)

## Build a library of work you can return to

Keep projects in a searchable visual gallery. Organize them into collections, sort by name or drag them into your preferred order, and use colored status and tag labels to see where each project stands. Add dated tasks and notes in the **Project Properties** dock. Pick a cover that makes each project easy to recognize.

Save to the local project library or export a portable **.LTXD** archive with original-resolution media, prompts and project context. Keep several projects open, switch between them, and return to each working draft.

![A visual project library with status colors, editable properties and a task checklist](docs/manual/images/project-properties.png)

**[Explore projects and organization →](docs/manual/performance-and-properties.md)**

## Review the render. Reuse the moment.

Bring your rendered video back into the project. Play it in a dockable preview, click the playback bar to seek, or open fullscreen for a closer look. Export a frame or copy it to the clipboard to use in your next pass. Attach the ComfyUI workflow JSON alongside the project so the creative plan and rendering setup travel together.

![A rendered demonstration clip playing in the project’s native video preview](docs/manual/images/video-review.png)

**[Explore video review and project files →](docs/manual/video-review-and-files.md)**

## Assemble your finished shots

Every collection includes a **Shot Sequence** project. Drop completed movies into a thumbnail NLA timeline, arrange them in order, and scrub the extended film with its source audio. Background workers update only changed preview regions; a green/red coverage line shows cached and rebuilding footage. Reusable workfiles live in your platform cache, while playback runs from RAM. Choose a cut, linear blend, filmic crossfade or perceptual crossfade; tune overlap and its source or destination side for the selected shot’s next join, using the existing controls. New shots copy a neighbor’s settings and remain independently editable. Drop movies at the highlighted timeline boundary and drag either strip’s edge to trim linked video and audio. Split a shot at the playhead from its context menu, then export the selected source interval with its original codecs and no re-encoding. The menu also provides shot status and Delete. Bake the final VP9/Opus WebM with configurable CRF quality, defaulting to 15.

![Completed shots assembled in the Shot Sequence workspace](docs/manual/images/shot-sequence.png)

[See the illustrated Shot Sequence guide](docs/manual/shot-sequences.md).

## Move from planning to production

Copy a MiniMax brief straight from the editor. Export LTX timeline JSON for your ComfyUI workflow. Save original media, captured video frames and portable projects into a consistent download folder. The export button signals when a file is ready; **Recent exports** lets you open it, reveal its folder or drag it into another application.

![Recent exports with file types, filenames and direct access to the download folder](docs/manual/images/export-history.png)

Customize the workspace itself in **Settings → Workspaces**: choose the editor layout, reference support and AI instructions. Save a setup you like, export it for reuse, or build a Generic workspace around your own style of direction.

**[Explore exports and custom workspaces →](docs/manual/workspace-definitions-and-exports.md)**

## Start directing

Install the current working version from `main`:

```bash
python3 -m pip install --upgrade 'git+https://github.com/etoven/ltx-director-director.git@main'
ltx-director-director
```

**[Installation and desktop setup →](docs/manual/install.md)** · **[Complete feature and usage guide →](docs/manual/usage.md)**

Timeline editing, project storage and media preparation run locally. AI generation and refinement use your configured provider and API key. Director prepares the plan and prompts; your video workflow renders the final video. MIT licensed.

### Effects Library

Browse, preview and apply the bundled Werecreature catalog, migrate Quick Fixes, or add your own effects. [Open the illustrated Effects Library guide](docs/manual/effects-library.md).

### Local generation, guided setup and help

Choose independent writing and image sources, prepare local H3 and Flux model files, and watch draft previews with progress and ETA. Open **Help → Setup wizard** or **Interactive illustrated manual**. [Read the illustrated setup and generation guide](docs/manual/local-generation-and-setup.md).
