# Instructions & Effects

![The active instructions and searchable library](images/director-library-402.png)

Drag a library card into **Active System Instructions** or select it and click **••• → Activate**. The active row is shared across projects and survives a restart. Matching writing requests receive the instructions in row order. Drag active cards to change their order, or focus one and press Left or Right. **Remove** stops applying an instruction and keeps its library card.

![Edit Baseline on the persistent card](images/director-baseline-card-403.png)

Choose **Edit Baseline…** on the first card to edit generation and refinement instructions separately. Check the workspace name above the editors. **Save Changes** updates that workspace for all projects. **Cancel** discards the draft. Keep placeholders such as `${current_prompt}` for text Director fills in when you make a request.

![The baseline editor with separate generation and refinement instructions](images/director-baseline-403.png)

Leave **Baseline Instructions** enabled to include your model template. Disabling it keeps the required inputs, editing scope and output format. For a one-time edit, select a tile, open **•••** and choose **Apply and refine**.

![Edit a system instruction, its routing and artwork](images/director-editor-402.png)

Choose **New** or double-click a library tile to edit it. Set **Apply to** to limit the instruction to Segment, Unified, Global or all prompt surfaces. Priority determines where a newly activated card enters the row. Use **Refine with AI** or **Expand detail** to revise the instruction itself with the chosen writing model. Review the draft and choose **Save Changes**.

## Customize AI instruction editing

Open **Settings → Models → Effect refinement** to edit the writing instructions. Director adds your draft automatically. **Preview example request** shows what the model will receive without sending a request. Choose **Restore default template** to return to the built-in wording, then save Settings.

![Effect refinement template](images/effect-refinement-settings.png)

The effect editor uses the selected writing model. The request includes the draft independently of the active scene, video layout and other effects. **Expand detail** asks the model to clarify implicit conditions. Review the result before saving or use Ctrl+Z to recover the previous draft. Thumbnail artwork has its own template.

## Browse the catalog

Open **Instructions & Effects** from the main toolbar or the last item in either **Quick Fix** menu. Search by effect name, anatomy, species, stage or prompt wording, and narrow the results with the category selector. The app includes all 100 Werecreature effects, their original catalog artwork, linked excerpt previews, 17 recorded source soundtrack samples, and 17 video reference tiles. Each bundled tile has a refinement instruction; source sounds refine sound design and video references refine the visual direction.

The row below search uses the **Category** saved on each instruction. Counts follow your search, and empty categories disappear. Choose **More** for categories that do not fit. **All** includes instructions with **Include in quick filters** turned off.

![Instruction Library with Video references selected from More](images/instruction-library-categories.png)

Use **Size**, the grid and list buttons, and **Sort** on the next row to arrange the library. Drag from either view into **Active System Instructions** to add guidance for future requests. Turning off **Draggable to active system instructions** for a tile still lets you drag it onto a compatible prompt or segment.

Select a tile to see its source and preview notes. Linked video excerpts play silently and automatically inside the selected tile. Click a sound tile to play its recording; click it again to stop. There is no separate preview selector. Right-click a tile for alternate previews and original sample exports when several references are available. Generated concept artwork is an appearance aid; excerpt notes describe what the footage actually demonstrates. The separate **Source catalog** opens the complete offline illustrated catalog and its provenance.

## Apply an effect

Drag a tile onto a timeline segment or its prompt editor. A green outline accepts the effect; a red outline means that target cannot accept it. The segment must have prompt text and refinement must be idle. A segment drop selects that segment and refines only its prompt, even if the editor previously used Global scope.

You can also choose **Selected segment** or **Unified prompt**, select a tile, and press **Apply & refine**. Choose a compatible **Apply to** scope in **Edit**. Imported effects begin with Segment scope. Applying an effect uses the existing prompt review flow so you can inspect the rewrite. It preserves the shot structure and existing subject labels. Previewing a clip or sound does not attach it to an AI request.

## Sound

The **Sound** category contains written sound recipes. **Source soundtracks** contains the 17 actual recorded WAV samples. Sound tiles with recordings display a play symbol in the thumbnail; click to listen. Written recipes without a supplied recording are identified in their notes. Audio starts only on a click. **Save sample** copies the selected recording to a location you choose. Samples are mixed source soundtracks that may contain dialogue and music, rather than isolated foley. Only one library preview plays at a time; starting it pauses the project video.

Both sound recipes and recorded soundtrack tiles can refine the wording in a segment. Their instructions describe the intended sound; they do not attach or copy the mixed recording. Recordings remain preview assets until you explicitly attach them through a supported media workflow. Visual effects do not automatically enable their optional sound recipes.

![Source sound tiles with click-to-play previews and refinement instructions](images/effects-sounds.png)

## Automatic thumbnail maintenance

At startup, a background job checks the library artwork and preview files. Videos use silent, compressed **320 × 200** thumbnail copies, keeping the full source available for export. Missing or corrupt thumbnails are rebuilt from the associated video or a sound waveform where possible; corrupt cached videos are regenerated. The supplied catalog artwork stays in place whenever it is valid. Repairs use the application cache, preserve your files and edits, and need no image model or GPU generation. Unavailable sources are reported in the library instead of blocking other tiles.

## Your effects and menus

Your existing Quick Fixes migrate automatically with **Show in menu** enabled. Imported catalog entries have this option off. Select a tile, choose **Edit**, and check **Show in menu** to expose it in the appropriate Quick Fix menu. Category headings and the existing button menus remain compact.

Choose **New** to enter a name, category, scope and refinement instruction. Browse for a thumbnail and optional video or recording. **Generate thumbnail** uses your current effect name and refinement instruction. Save to keep the effect. Cancel leaves the entry unchanged. Editing an imported entry saves your own override; the shipped source catalog remains intact. **Delete / hide** removes custom entries or hides an imported entry.

Drag the dock title to move or float the panel. Right-click the title for left, right, bottom and floating options, plus width and height boxes. Adjust **Tile size** to fit more items or inspect the artwork. Panel placement and tile size persist between sessions.

## Give effect thumbnails a consistent look

Open **Settings → Effect thumbnails**. Leave **Use global image model** selected to follow your artwork setting, or choose a model just for these tiles. The **Character** tab keeps your existing thumbnail prompt. **Abstract** uses symbols to show the action. You can edit and restore each template independently. Cloud image models use separately billed API keys.

![Effect thumbnail template and image model settings](images/effect-thumbnail-settings.png)

Keep ${refinement_instruction} where you want the effect description inserted. You can move or remove ${effect_name}. Edit the palette, lighting and framing to suit your library. **Preview example prompt** shows the assembled text for a frost effect without submitting a job. **Restore default template** resets the text and keeps your model choice.

Save Settings and open an effect. Next to **Custom image prompt**, choose the person for **Character** or the shapes for **Abstract**. Choose **Generate thumbnail** to render with the selected template.

![Abstract selected in Edit System Instruction](images/effect-thumbnail-modes.png)

Save the effect to keep the image. Existing thumbnails stay unchanged until you regenerate them.

### Override the prompt for one instruction

In **Edit System Instruction**, turn on **Custom image prompt** under the thumbnail. Start with the selected template or replace it with a standalone description. **Insert** adds the effect name, category or refinement instruction at the cursor. The generator fills these fields from the current editor when you choose **Generate thumbnail**.

In either thumbnail prompt editor, type `<` or `${` to see suggestions. Choose a field with **Tab** or **Enter**, or type its full name in angle brackets. The tag icon marks the effect name, the grid marks the category, and the sheet marks the refinement instruction. Copying a marker preserves its template code.

Turn the checkbox off to follow the main template again. **Save Changes** preserves the custom draft and the checkbox state for this instruction. The thumbnail model still follows **Settings → Effect thumbnails**.

![Custom image prompt in the draggable instruction editor](images/effect-custom-image-prompt.png)
