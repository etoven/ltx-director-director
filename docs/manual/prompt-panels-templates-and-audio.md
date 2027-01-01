# Arrange your prompt documents and build audio alongside them

Open **Panels** in the application header to show **Global Prompt**, **Segment Prompt**, **Unified Prompt**, **Timeline**, or an audio generator. LTX Video offers Global and Segment panels. MiniMax also offers Unified Prompt. Each supported prompt is its own dockable panel. Drag its heading to rearrange it, float it into a separate window, or close it and reopen it through Panels.

![Independent prompt documents and a compact timeline ruler](images/workspace/prompt-panels.png)

The Timeline is also a native dock: float, resize, close or restore it through **Panels**. It keeps the ruler, audio strips, conditioning overview and sequence options together. The options row scrolls horizontally when the panel is narrow.

Global describes the whole sequence. Segment edits the selected timeline entry. Each has its own Generate and Refine controls. The Unified Prompt presents the output in your workspace's template, with shaded editable areas and fixed surrounding text.

Use the small **Generate** button beside a Unified section to fill it or regenerate its wording. **Refine** revises that section. Open its arrow for **Refine with intent…** or **Regenerate with intent…**. The other sections and timeline provide context. Approving the change updates only that Unified section and keeps the separate Segment draft, timing and media intact. The controls at the top still work on the whole Unified prompt.

![Section writing buttons beside the Unified prompt](images/workspace/unified-section-actions.png)

Choose **Refine ▾ → Refine text only…** in Unified Prompt or Segment Prompt to revise the current draft with active instructions. Enter your instructions or leave them blank for general refinement, then click **Refine**. This skips media attachments and surrounding timeline context. Use the main Refine button for the usual media-aware request.

![Refine text only in the Refine menu](images/workspace/refine-text-only.png)

Typing in Segment updates its matching Unified section immediately, without an AI request. Moving a timeline entry moves its section; changing its duration updates its timecodes. Click a timeline entry to scroll Unified to that section. Clicking the same entry again brings it back into view after you scroll elsewhere.

Use **+** at the left of Unified to add a timeline section or subject definition. A new timeline section also creates a text entry on the timeline. Edit a section's start or end time to move its boundary or resize it, within the workspace's duration limits. Editing section text updates the segment prompt and its text preview.

## Define the complete output in one canvas

Open **Settings → Workspaces → Workspace templates** and select a MiniMax workspace. Arrange the complete output in a single visual canvas. The default install contains **MiniMax · Standard**, **MiniMax · Full**, **Generic Prompt Refine** and **LTX Video**. Unified templates apply to the MiniMax workspaces; LTX retains its separate global and segment formats, while Generic Prompt Refine works directly on the text you supply.

![Pill fields and interlocking, nested section containers](images/workspace/workspace-templates.png)

- Add a **Section** block and type the heading you want in the output.
- Drop a **Global direction**, **Sound**, **Music**, or **Named field** pill into a section. Named fields can be renamed through their context menu.
- Place **Each subject** or **Each segment** inside a section. Their contents repeat for the corresponding references or ordered timeline entries.
- Put **Subject details** and **Segment prompt** into their matching repeat groups. Timing pills belong inside **Each segment**. Matching sockets highlight while you drag; incompatible placements are rejected.
- Type literal wording around pills in a text slot. Use **Text** or **Blank line** for additional instructions and spacing. Drag an existing pill to reposition it, or drag a container's grip to move the whole nested group.

Choose **Preview output** to see how the layout reads with prompt content. **Save workspace** applies the template. The reset arrow restores the selected model's starting layout. Exporting a workspace includes its layout; saved projects retain their section edits and subject definitions. AI generation receives an explicit schema for the fields in the template, and the application places its response into that layout.

In **MiniMax · Reference**, the **Generate** and **Refine** instructions contain the full official MiniMax writing skill and the shared conventions used by Reference. The default Unified layout places visual style before the opening shot and fills in shot labels and later timecodes from the timeline. Vocal descriptions can include the source’s established sex, gender and age alongside its delivery. In MiniMax Unified and Segment, typing the closing parenthesis in `(Subject 1)` changes it to `<Subject 1>` and leaves the caret after `>`. Pasted and saved text stays unchanged. Hover a color-coded reference in Unified or Segment to see its definition and any available linked image. Subject cards show age and gender chips when the definition gives those details. Hover a picture reference to see its preview, file details, and source. Click the preview for full size, use **Copy name** to copy the filename, or use the arrow button to open it in your system image viewer. Video cards provide playback and scrubbing. When a vocal source resolves to linked audio, its card plays the sample and shows its waveform. **Copy tag** copies the prompt’s native spelling, such as `<Video 1>` or `(S1)`.

Opening an older MiniMax project separates its saved summary, retention analysis, detailed shot descriptions, sound, music and subject definitions into their template fields. This happens locally once and is recorded when you save the project. Timeline prompts and existing template edits are preserved.

## Watch renders while editing

Open **Render Queue** to view live inference frames, progress and verbose output. Drag the divider below the player to resize it. Use the preview button at the top left of Render Queue to hide or restore the player. Select a video tile to preview that job. **Video Preview** plays your sequence independently. Image tiles open **Image Generation**.

## Add and update reference definitions

Unified Prompt includes definitions for timeline images and videos, imported image/video/audio references, and a video's paired soundtrack. Audio-only video references supply only an audio definition. Saved Video and Picture definitions stay associated with their source media.

The **+** above Unified's continuous editor offers **Timeline section**, **Subject definition**, **Image reference**, **Video reference**, and **Audio reference**. Media choices open a file picker and use an available Reference Media slot within the workspace's limits. Select a section or subject in the text, then use **×** in the section toolbar to remove it. Removing a timeline media definition keeps the timeline media; removing a timeline section removes that section. **Remove** in Reference Media removes the source reference and its paired definitions.

Adding, replacing or removing a reference leaves your prompt text intact. Changing a role, notes or audio-only setting also preserves your draft. These changes only set a flag. Director waits until you click **Reassess** before sending reference updates to the writing model.

Look for the flag at the **top of Unified Prompt**. Choose **Reassess** to apply reference changes to the related prompts. You can keep editing or save and reopen the project with the flag still visible. If you edit the draft during reassessment, Director discards the outdated result.

![Reference reassessment flag at the top of Unified Prompt](images/workspace/reference-reassessment-flag.png)

In **Settings → Models → Configuration**, select a Unified model and open **References**. Edit **Describe changed reference media** to control how the model describes the changed assets. Edit **Reassess prompt text** to control how it updates your drafts. Save the model to keep both instructions. Each request uses **Settings → Application → API timeout**.

![Reference instructions in model configuration](images/workspace/reference-instructions.png)

If a request times out, your drafts and the flag stay in place. Click **Reassess** when you want to try again. If a definition request fails or a writing model is not configured, the flag offers **Reassess** to retry definition generation and then continue with reassessment. Providers that cannot listen to audio use explicit notes. Existing projects do not regenerate unchanged definitions just because they were opened.

Reassessment uses the writing model selected in the toolbar. It updates all related prompt text together: timeline/segment prompts, image/artwork prompts, Global direction and intent, Unified sections, and remaining reference notes and definitions. Each draft retains its own unrelated wording; Unified prose is not copied over the timeline. The model returns revised text directly, without literal-snippet matching or a separate content checker. Timing, order, media and settings stay intact. If you edit a draft or switch projects during the request, the newer work is preserved.

## Apply Global direction to the production prompt

Write sequence-wide changes in **Global Prompt**, then choose **Generate** or **Refine** in **Unified Prompt** to apply that guidance to the production document. Changed Global direction is treated as an explicit edit request for the Summary and affected shot, subject, sound and music sections. Summary remains finished narrative prose; typing instructions in Global does not replace it with those notes. Once a request has been applied, later refinement preserves subsequent manual edits instead of repeatedly replaying unchanged Global notes.

The **Global Prompt** panel's own Generate/Refine buttons update the sequence's segment prompts and rebuild Unified afterward. The **Segment Prompt** actions remain limited to the selected segment.

## Generate dialogue, Foley and music

The audio panels are available alongside every video workspace:

| Panel | Inputs |
| --- | --- |
| Dialogue · IndexTTS 2.5 | Spoken script, voice sample, language, emotion, strength and speed |
| Foley · Stable Audio 3 | Sound description, duration and seed |
| Music · MiniMax Music 3 | Music description, optional tagged lyrics, duration and seed |

![The music generator alongside prompt and timeline panels](images/workspace/audio-panels.png)

Open **Settings → Audio models**, or the audio section of the setup wizard, to choose existing engine environments and model files. Leave a location blank to use the profile default shown in its field. A custom engine source folder supplies the default for its Python environment and model files. **Prepare engine** creates a separate local runtime. **Download models** puts the corresponding model files in the displayed or selected locations. These operations run in the background.

Write a prompt and choose **Generate**. **Refine prompt with AI before sampling** optionally improves the sampling input in the background using your writing model, while leaving your visible draft intact. Music refinement uses MiniMax's [Music Caption Rewriter](https://github.com/MiniMax-AI/MiniMax-Music3/tree/main/skills/music-caption-rewriter), choosing style references progressively and keeping lyrics separate from the caption.

**Dialogue controls:** Leave Emotion on **Match voice sample** to retain the reference delivery, or choose an emotion and adjust its strength from 0 to 1. **Speed** ranges from 0.5× to 2×; higher values speak faster. These controls apply directly during local IndexTTS sampling.

![Dialogue emotion and speed controls](images/workspace/indextts-controls.png)

Use the panel's player to listen and seek. **Export audio** saves through the existing download manager and appears in Recent exports. The music ComfyUI button in the header exports an editable Music 3 workflow with the panel's description, lyrics, duration, seed and configured model filenames. Install those models in the receiving ComfyUI instance before running it.

## Choose the writing model quickly

Use the model dropdown in the application header to change the model for your next prompt request. It switches the saved choice directly.

In an effect's details, **Prompt refinement model** can select a particular writing model for that effect. **Use current model (any model)** follows the toolbar choice. Existing and imported effects without a saved model preference use the current model.

## Condition Ref2VA with custom audio

Enable **Conditioning** and add audio to the timeline. Click one of the six buttons beside a track name to set regeneration for all its custom strips. Hover over a number to see its percentage and meaning. You can change the setting independently on each track.

![Custom audio tracks with five regeneration levels and a final mix option](images/workspace/nla-regeneration.png)

| Button | What the model does |
| --- | --- |
| 0% | Preserve existing audio latents |
| 25% | Strong source conditioning |
| 50% | Partial regeneration |
| 75% | Weak source conditioning |
| 100% | Full regeneration |
| Slashed circle | No conditioning |

Use the **slashed circle** for music or dialogue you want to hear in the final export. The original strip goes into the final mix for both video and audio exports. It stays out of model conditioning. Normally, tracks with a percentage selected do not add the original recording again at export. If you turn on **Solo**, the bake includes only soloed, unmuted audio. This includes the original recording on a soloed percentage track. Clear Solo to return to the normal mix. Older projects without a saved mode open with the slashed circle selected.

The percentages control the denoising mask. They do not set playback volume. At 100%, the strip stays available for audition and contributes no audio to Ref2VA. Muted tracks also contribute no audio.

Open **Conditioning** on the queue entry to check which frames receive audio. Each participating track has its own row. Brighter, more opaque waveforms mean stronger source conditioning. The labels show the track and regeneration percentage.

![Conditioning preview with four overlapping waveform rows](images/workspace/conditioning-regeneration.png)

When a strip crosses a group boundary, each group uses its part of the trimmed source. Overlapping custom tracks share the audio latents in proportion to their source strengths. The strongest source sets the regeneration mask. Existing video blend audio takes priority over custom tracks at the same frames.

### Add and remove audio tracks

Drag the middle of an audio strip below the last track to create a new row. Keep the pointer near the bottom edge to scroll through a long timeline. You can also drop an audio file below the last row. Press **Esc** during a strip move to cancel.

![Ambience on its own new A3 track below dialogue and music](images/workspace/dynamic-audio-tracks.png)

Drop a strip on an existing track to use that track’s conditioning setting. Drop it on a new track to keep its current setting. Empty rows close when you release the strip or delete the last strip in a row. The remaining tracks move up together and keep their timing.

## Inspect a writing request

Choose a provider in the writing model picker, then choose a model in its submenu. Open **AI Activity** during generation or refinement.

![Activity with an image, audio, video, instructions and schema](images/director-activity-405.png)

Select a card to inspect the input, play a sample or read the instructions and output schema. The cards follow the content prepared for that provider. A video sent as sampled frames appears as individual images. Input token counts appear when the provider reports them.

**Model Thinking** shows only the reasoning summary shared by the provider. If the model supplies none, the pane says so. The right column compares the original draft and generated wording. **Collapse** gives the thinking pane more space.

For a segment refinement, open **User instructions** to review the context snapshot. It identifies the selected segment and timing, lists matching active instructions in order and includes the draft once. Long neighboring descriptions may be shortened to leave room for the response.

 **Clear panel** clears the view and leaves the editors intact.

## Reuse a prompt

Choose a model in **Settings → Local models** and open its **Boilerplate** tab. Pick an example to edit or choose **New** and give the template a name. Save settings to apply your changes. Use **Templates** in a prompt panel or **Insert template** in an image or audio editor. The text goes at the cursor and replaces any selection. Undo reverses the insertion.

For character replacement, open **Edit with MiniMax H3-Image**, add a portrait under **Reference pictures** and choose **Subject Reference**. Select **Insert template → Character replacement**. The source stays `<Picture 1>`. If you uploaded several portraits, choose one by number and filename. Director substitutes its number for `<Picture 2>`. Templates that explicitly mention several uploaded pictures keep their numbers. Use **Insert picture reference** in the same menu to add a single picture token.
