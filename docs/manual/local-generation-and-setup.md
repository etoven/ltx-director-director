# Make images and video locally

![The Director setup guide](images/setup-wizard.png)

Open **Help → Setup wizard** for a guided start, or **Settings → Local models** to change an existing setup. A new installation opens the guide automatically. Writing, images and video have separate sources: you can use Gemini to refine prompts while Flux makes artwork and H3 renders video on your computer.

Clear a model path to use the default shown in gray. Hover over the field for the full path. Changing the H3 workflow, Flux size or writing model updates the relevant defaults. A path you entered takes priority. Empty H3-Image encoder and processor overrides follow the video settings. Use **Download model set** if the files are missing.

## Find settings

Settings uses one searchable sidebar for **Application**, **Local models**, **ChatGPT plan**, **Models**, and **Storage and backups**. Search by a setting name, such as **seed**, **LoRA**, or **backup**, to open its section. Clearing search restores the full sidebar and keeps your edits.

Local models expands into **Engine**, **Video · H3**, **Images · Flux**, and **Writing · local**. Hover the readiness icon for details: a green file section means its files are configured; a green Engine icon follows an explicit successful **Check engine** or **Prepare local engine** operation. Opening Settings does not start a generation or engine check. Long pages scroll inside the content card, while **Save** and **Cancel** stay below it. Support & Donate will become available when its link is provided.

![Settings sidebar and native engine controls](images/settings-local-engine.png)

## Choose a writing companion

**Gemini** is the recommended starting point when its free text tier suits your account and region. Open [Google AI Studio](https://aistudio.google.com/api-keys), sign in, choose or create a project and create an API key. Paste it into the wizard, choose an available text model and review [current model limits and pricing](https://ai.google.dev/gemini-api/docs/pricing).

**ChatGPT account** uses the existing browser sign-in controls. Continue with ChatGPT, grant eligible plan usage and select an available model. An account must be eligible for this integration, and its plan limits apply. See the [official sign-in guide](https://developers.openai.com/siwc/quickstart).

**OpenAI API** uses a key from your [OpenAI project](https://platform.openai.com/api-keys). Configure API billing and choose a model your account can access. API usage is separate from ChatGPT subscription usage. It is a useful option for detailed reasoning and structured edits; compare actual results on your own prompts.

**Local instruction model** uses a complete Transformers model folder with configuration, tokenizer and safetensors weights. Choose a folder you already have or download a Qwen instruction model. The file scan suggests a model size from detected VRAM; you can choose a different size or repository. Local writing has no API token charges, and its speed, memory requirements, context window and license depend on the selected model. The local writer uses authored prompt and timeline text; it does not analyze video or pretend to see images. Image-model Qwen encoders are kept separate from the writing-model chooser.

Use **Remember API keys on this device** only when you want keys stored in the app settings. With this option off, API keys last for the current session. Do not paste keys into prompts or projects. ChatGPT account credentials use the existing account connection controls.

## Choose an image source

The wizard defaults to **Gemini Flash Lite Image**. This is an image-generation model, separate from Gemini's similarly named text model. Gemini image API output requires a paid tier; a free text allowance does not supply free image output. Choose another image model or **Local · Flux 2 Klein** if that fits your workflow.

The default image source is used for segment artwork, image edits and **Add your own effect → Generate thumbnail** unless you choose a thumbnail model in **Settings → Models → Effect thumbnails**. The supplied Effects Library keeps its original catalog illustrations. Selecting a specific source never silently switches to a different billed provider.

## Prepare local models

The wizard’s sidebar expands **Local model setup** into **Engine**, **Video · H3**, **Images · Flux**, and **Writing · local**. Click a substep to open its controls. Amber icons indicate pending configuration or an unverified engine; a green Engine check means its actual dependency, import and execution checks succeeded. The file sections use green checks once their required files are configured. Hover an icon for details.

![Local engine setup with automatic and manual options](images/local-model-setup.png)

Choose **Automatically configure all local engines** to scan standard model folders, preserve files you already selected, prepare or repair Director’s private environment, and get configuration files for the selected or discovered video and image models. Model weights still use the separate **Download model set** action. Expand **Optional Config** for the Hugging Face token and verbose diagnostics. **Cancel preparation** stops the current setup operation. You can instead use every manual control below.

1. Choose **Prepare local engine**. Director creates a private inference environment under its application data folder. The first installation downloads several GB of Python libraries and CUDA PyTorch. Its dependencies and download cache stay in the managed `local-generation/engine` venv; no separate package installation is required. It does not alter your running ComfyUI instance or require a ComfyUI server. Use **Check engine** to verify actual library imports, dependency consistency and CUDA execution. If preparation was interrupted, run **Prepare local engine** again.
2. Use **Find my model files** to scan your chosen model folder. The initial folder suggestion is `~/Programs/ComfyUI/models`, but any folder is allowed. Scanning reads filenames in a background worker and leaves model files in place.
3. For images, choose **Klein Base 4B** or **9B**. The scan suggests 4B on smaller GPUs and 9B when at least 20 GB VRAM is detected. This is a starting recommendation, rather than a guarantee: system RAM, canvas size and other running apps matter too. Pair 4B with its Qwen 4B encoder, or 9B with its Qwen 8B encoder, and select the Flux 2 VAE.
4. For video, select a **pruned H3** checkpoint, a supported H3 text encoder, video VAE and audio VAE. Choose Ref2VA for reference media, or FL2VA for text and first/last frames. The native backend accepts INT8 ConvRot and the 14 GB NVFP4/AWQ encoder. NVFP4 weights remain packed on disk and are expanded per layer for computation; older NVIDIA GPUs do not need NVFP4 tensor cores. LoRAs are optional and selected separately in Settings.
5. Select **Image models** or **Video models**, then **Get configuration files**. This downloads tokenizer, processor and model configuration files needed alongside your weights. It does not download the model weights.
6. If weights are missing, choose **Download model set**. Review the approximate size before downloading. Matching files already selected in the dialog are reused. Gated repositories may require accepting the model's terms on Hugging Face and entering a token in the dialog; that token is kept only for that dialog.
7. Save Settings or finish the wizard. Its final page lists incomplete setup so you can return later. You can also choose **Set up later** and keep using the editor.

FP8 image checkpoints are expanded into a derived BF16 compatibility cache one tensor at a time. Sequential offload limits GPU residency during image inference. Original model files are untouched. This cache needs extra disk space and can make the first run longer. The local video engine uses disk offload to limit host memory pressure. Other apps keep their processes and models; free GPU memory before requesting a local render. Quantized native H3 uses an NVIDIA GPU; CPU mode is available for images and writing.

## Generate a video

![Local controls in Video Preview](images/local-video-controls.png)

Choose **Settings → Local models → Video** to set the canvas, length, sampling steps, sampler and seed. The initial settings are **16:9 at 0.5 MP (960 × 544), 15 seconds, 20 steps**. H3 aligns 15 seconds to **362 frames at 24 fps**, producing about 15.08 seconds. Choose **RES multistep with a simple schedule** or the native Euler sampler. No LoRA is selected automatically. Canvas, duration, adapters and references affect memory use and render time.

In Settings, choose **Random for each render** for a fresh variation each time, or turn it off and enter a static seed, including a full 64-bit seed from a workflow. The generation output lists the actual seed used. Seeds make native runs repeatable with the same inputs and settings; different engines and devices can produce different results.

![Local video Settings page with canvas, duration, sampler and a static seed](images/local-video-settings.png)

Click **Video Preview → Generate locally** to render the current **unified production output** with timeline conditioning media and the **Reference media panel**. Timeline images retain their Start/End checkpoint times, and timeline videos use their source trim and timeline position. They precede Reference panel inputs, matching the media numbering in the prompt. Archived originals are loaded in the background when needed. Ref2VA supports timed guides alongside untimed references. FL2VA uses timed visual conditioning without Reference-panel media or source audio. The verbose output lists every input and its target time. Missing sources and conditioning beyond the configured output length produce an error instead of being silently omitted. Reference videos include their paired audio when available; the audio-only option uses just the extracted sound.

Conditioning-only workspaces exclude saved Reference panel media, even if it was supplied in another workspace. MiniMax Full includes only its enabled slots and supported roles. Switching workspaces preserves saved references for later use. Timeline video guides decode the full trimmed source at H3's 24 fps cadence. Every decoded frame reaches the video encoder; clips are padded with their final frame when required by the encoder, instead of dropping their ending frames. Padding does not extend the guide's timeline placement.

**Verbose output** in the generation panel streams loading messages, sampling details and error tracebacks. Use **Copy output** to share a failure report. Credentials are redacted, and raw job requests and diagnostics are not saved to disk.

The default **Live latent estimate** preview updates every sampling step and animates the full clip with approximate colors. It projects the current clean-latent estimate already available from the sampler, rather than the noise-heavy sampling state. It does not load the VAE or add model passes during sampling. This remains a rough preview, with more detail developing over later steps. In **Settings → Local models → Video**, choose **Denoised estimate** to decode a full-clip clean estimate from the existing model prediction every **5 steps** by default; its interval is adjustable. This optional preview pauses sampling briefly for VAE decoding. The full video and audio are decoded at the final stage. The **H3 sampling network · layer** messages report the required transformer layers within each sampling step; they do not indicate preview decoding. The pill at the bottom right shows sampling percentage and an estimated remaining time once measured steps are available. Loading and preparation show a stage message until an estimate is meaningful. Drafts loop through the full video duration and can be noisy; the finished video contains the final decoded frames and audio. You can pause or resume the draft in the player.

**Cancel generation** stops that Director worker. A completed video appears in the preview and is attached to the current saved project. For an unsaved project, the generated file remains in the local generation folder and can be exported through the player. Switching projects while a job runs prevents its result from replacing the new project's preview; its output remains available in the generation folder.

## Generate artwork and effect thumbnails

For **Generate Artwork** on a timeline segment, MiniMax H3-Image takes the current image first when editing, followed by enabled still references in slot order and the two nearest available timeline pictures. A video segment contributes its preview frame. Numbering starts at 1 even when the first slot is empty. The picture list in the prompt associates each reference with its role and notes.

Open **AI Activity** to inspect an artwork request, including the numbered pictures, prompt, model, destination, output settings and progress. Click a picture for a larger preview. These previews are reduced for display. Image generation and writing share the same panel. When several jobs run at once, select a job by name in the compact tab strip. The strip disappears when only one job remains. The final result stays visible until you clear it or start another job.

![AI Activity showing the submitted H3 prompt and numbered image references](images/segment-image-activity.png)

Choose **Local · Flux 2 Klein** as the default image source. Use a segment's **Generate Artwork** or **Render requested artwork** action. The **Image generation** panel shows draft images, sampling percentage and estimated time. Flux 4B and 9B use the main toolbar’s **Output resolution** for their canvas, rounded to the nearest supported 16-pixel size (ties use the smaller size). For example, **1280 × 704** renders at exactly that size instead of a square. Local effect thumbnails use a 1024 × 608 canvas to match the library tiles. Draft previews decode the clean-image estimate from the current sampler prediction at the interval in Settings (every five steps by default). They can change as sampling advances, but do not decode the noise-heavy sampling state. This applies to both model sizes, artwork refinement and Effects thumbnails. Previewing adds no extra model pass; the finished image is decoded once at the end. Final artwork follows the existing segment review workflow; source media is retained.

In **Effects Library → Add your own**, write the effect instruction and choose **Generate thumbnail**. The dialog shows the selected thumbnail model, local draft previews and progress. Save to keep the custom effect. Cancel leaves the effect entry unchanged.

## Get help as you work

**Help → Interactive illustrated manual** opens the complete offline guide in your browser. Search the manual, jump between chapters or take the short guided tour. The wizard’s **Getting started** page offers three paths: **Interactive Quick Start** highlights the actual workspace controls; **Interactive Tutorial** opens illustrated walkthroughs; **Go to Workspace** saves your choices and returns to editing. **Browse Features** opens the full manual. The guided tour leaves your projects, media and authored text in place and never starts generation.

![Getting started cards and onboarding progress](images/onboarding-getting-started.png)

The thank-you page has a five-slide showcase with arrow buttons and direct slide selectors. **Review source choices and pending setup** shows your configuration summary. **Support & Donate** remains a placeholder until the donation link is available.

![The thank-you showcase](images/onboarding-thanks.png)

## Use LoRAs for local generation

![Multiple LoRAs in native generation Settings](images/local-loras.png)

Open **Settings → Local models → Video · H3** or **Images · Flux**. Each page has its own **LoRAs** list. Click **+** to add an adapter, then use **…** to choose its `.safetensors` file. Repeat **+** to stack more adapters. Choose files trained for the selected model and size: H3 video adapters belong in Video, and Flux Klein adapters belong in Images.

Enter the adapter's **trigger words** and set its **Weight** from **0.00 to 1.00**. A weight of 1 applies full strength; lower weights reduce its effect. Turn off the row's checkbox to retain it without using it, or choose **×** to remove it. Zero weight also disables the adapter and its trigger words. Save Settings to use the list; Cancel leaves the saved configuration intact.

Each local render adds the enabled adapter's trigger words to its generation prompt. Image adapters also apply to locally generated tile artwork. Your authored prompt remains unchanged, and image and video triggers stay separate. Duplicate trigger phrases already present in the prompt are not appended again.

Adapter files remain in their selected locations, and Director applies their contributions without changing the base checkpoint. Standard LoRA matrices are supported; DoRA adapters are not supported. Incompatible targets or dimensions appear in verbose output. The setup wizard keeps these advanced settings intact but does not show LoRA controls.

### Queued renders and saving

Queued MiniMax and Flux jobs reuse compatible loaded checkpoints. Director releases completed-job buffers and inactive components, adjusts video memory headroom for each job, and retries a CUDA out-of-memory failure once in a fresh worker without lowering your output settings. Verbose output shows memory use and recovery. Right-click a render tile or batch and choose **Render Again** to repeat that selection.

New projects are saved immediately with an Untitled placeholder. The first successful prompt Generate or Refine supplies a descriptive project name when you have not named it yourself. **Save All**, the double-disk button beside Save, saves edits in all open projects while keeping your current workspace visible.

Click a render-queue tile to open its project. Drag waiting jobs using the insertion line; invalid dependency moves are marked in red. Queue history and pending jobs survive reopening. The restored queue starts paused so you can review it before resuming; interrupted renders restart from the beginning. Queue export buttons use your configured Downloads location and appear in Recent exports. Use **Shift+S** for Save and **Shift+A** for Save All.

### Reconnecting to a remote render

An accepted network MiniMax or Flux render keeps running on the host if the client disconnects, closes, or crashes. Reopen the client and let it discover the same host: it automatically reconnects to the existing job and receives its latest preview, progress and result. Work that finishes while the client is offline remains available for retrieval. Other jobs that were never submitted stay paused. Use **Cancel** to stop the host job deliberately. Keep the host program running; restarting the host itself still interrupts inference.

MiniMax chooses the nearest supported frame count for the complete requested clip, including its blend. At an outgoing blend, the following clip’s first frame aligns with the beginning of the final blend window, and its final overlap frame aligns with the end. The frame count follows the blend control.


### Frame limits and launch options

The MiniMax maximum group length has linked seconds and frames controls. Both
snap to the nearest supported `17n + 5` frame count at 24 fps. Dragging a group
and queuing a local or network render use that aligned maximum; a nominal
15-second limit therefore permits 362 frames (15.083333 seconds).

Open a project and render its groups directly from a launcher or terminal:

```sh
ltx-prompt-director --project "/path/to/project.LTXD" --render
```

Omit `--render` to open the project for editing. Rendering begins after the
project finishes loading and uses its saved render destination.


Keyframe inputs retain their original files and the project-aspect crop. For
FL2VA and Ref2VA timeline-image conditioning, Director scales the cropped image pixels once with Lanczos
to the model’s aligned render grid before VAE encoding. The encoded latent is
never rescaled. Reusing a cached render also checks which keyframe-encoding path
produced it.

The video VAE uses FP16 and the audio VAE uses FP32 independently of the
quantized diffusion model. Video conditioning and decoding use the video VAE’s
normal tiled paths. The final video uses the
requested output canvas after model-grid alignment.

The main toolbar **Quality** slider immediately after the aspect ratio picker changes video sampling steps for new or
refreshed jobs: **8 · Turbo LoRA**, **20 · Good**, **25 · High**, and
**30 · Cinematic**. The current steps and megapixel values appear directly on their slider bars. Settings accepts up to 100 steps. The Turbo
landmark does not enable a LoRA; configure a compatible adapter separately.
Changing quality leaves jobs already queued or running intact.

Under **Local models → Video → Attention**, choose Automatic, PyTorch SDPA,
SageAttention, Flash Attention 2/3/4, or xFormers. Turn off **Allow SageAttention**
to exclude it from automatic selection. Explicit backends must be installed on
the actual render host; unsupported choices report an error before model loading.
These choices travel with network jobs and apply to subsequent renders.

CUDA engine preparation installs the pinned SageAttention dependency when
**Allow SageAttention** is enabled. **Check engine** verifies its import and
version before marking that engine ready. For an existing engine, use
**Prepare local engine** to repair missing dependencies. Installing SageAttention
does not change an already-running worker’s selected backend; restart the
worker after its current render finishes to use the installed dependency.
If enabled SageAttention is missing when Automatic or SageAttention mode is used,
Director reports an actionable engine-repair error instead of silently using
another backend. CPU engines and explicitly disabled SageAttention do not
require this CUDA dependency.

The megapixel bar also shows the current pixel dimensions after the MP value.
Click the dimensions to type `960 × 540` (or `960x540`), press Enter to apply,
or Escape to cancel. Values use the same 256–4096 pixel range and even-pixel
alignment as the project canvas. Drag the remaining bar area to change MP.

### AI image upscaling

Under **Local models → Image upscaler**, choose or download the **Real-ESRGAN general-x4v3** checkpoint, then use **Check upscaler** to verify its SRVGG compact loader. The model uses FP32, the Engine device, and configurable tile sizes to bound memory use. No image diffusion checkpoint or VAE is required.

Right-click an image tile and choose **Upscale image with AI → 2× or 4×**. Work runs in the Render Queue using the selected local or network host. The original remains available through **Export image → Original**; **Upscaled** exports the enhanced image. Both versions travel with `.ltxd` archives. A result never replaces a tile whose source changed while it was queued.

The bundled loader follows the [official Real-ESRGAN SRVGG architecture](https://github.com/xinntao/Real-ESRGAN/blob/master/realesrgan/archs/srvgg_arch.py); its license is bundled with the app.

### Generate and edit with MiniMax H3-Image

Select **Local · MiniMax H3-Image** as the default image generation model for text-to-image and reference-based artwork. The editor’s fixed 12 GiB guide turns yellow at 1.58 MP and red near 1.98 MP. This estimate uses a 1024 × 576 two-picture render with disk offload, a 3.42 GiB peak and a 9.15 GiB device ceiling. Actual memory use varies.

Open **Settings → Local models → Images · H3**. Leave both overrides blank to reuse the **Video · H3** Qwen3-VL encoder and processor. Select the INT8 ConvRot checkpoint and FP16 image VAE or choose **Download H3-Image…** to get both files (22.15 GB). Use **Get processor files** if you need a processor folder. Save settings on the computer that renders. H3-Image runs in Director’s local image worker alongside FLUX and Pony.

![Separate H3 image settings and download controls](images/h3-image-settings.png)

Right-click a timeline image and choose **Artwork → Edit with MiniMax H3-Image**, or use the same action on a catalog image. Start around 1024 × 1024 with one source on a 12 GiB card. Larger inputs and additional pictures consume more memory. Click the output dimensions for exact sizes, up to 4096 per side. The model samples on a 32-pixel grid and Director exports the requested size. Six steps are recommended. CFG is fixed at 1.

The cropped source is `<Picture 1>`. Add up to 15 pictures by dropping files or using the picker. For example, write “Replace the chair in `<Picture 1>` with the chair from `<Picture 2>` and keep the room unchanged.” Role and influence are written into the prompt. Removing a picture renumbers later entries, so check any picture numbers you typed. **Refine** only sees the text. **Mask output** composites the generated edit within the painted area. Choose FLUX for latent inpainting or FLUX LoRAs.

![Image editor showing ordered pictures and output controls](images/h3-image-editor.png)

**Generate** submits an image edit to Render Queue. Reopen it with **Edit Image…** to reuse the saved instruction, crop, mask and picture list. Keep reference files accessible. Catalog edits save a separate image in the original folder.

#### Keep detail through repeated H3 edits

Open **Insert template** and choose **Restore focus after repeated edits** for a single image. If you have a sharp earlier frame, add it under **Reference pictures** and choose **Recover detail from a sharper original**. Keep the latest composition as `<Picture 1>`. Choose the earlier frame as the texture reference. **Fine skin and fur · 4K detail** targets visible texture while asking the model to preserve the color grade.

For a localized change, paint the area and enable **Mask output** to keep the rest of the image from being regenerated in the final composite. Click **Match source crop** under **Output Resolution** to export at the crop’s pixel dimensions. Each side must be 256–4096 pixels. Check the memory guide before generating at a larger size. The 4K wording describes the desired finish. Output dimensions control the actual file size.

![H3 focus repair prompt and Match source crop button](images/h3-match-source.png)

**Clean background plate** removes foreground subjects and rebuilds the scene. **Clean foreground plate** places the subjects on neutral gray. **Swap character body part** uses a donor reference. Change “right hand” to the intended part before generating. **Adjust camera angle** starts with a 30° move to the right. Edit the direction and angle as needed. **Cinematic vanity shot · shallow DOF** adds soft rays and drifting dust while keeping the nearest eye sharp.

Customize these prompts under **Settings → Local models → Images · H3 → Boilerplate**.

### Edit with Flux

Use **Artwork → Edit with Flux** to enter a standalone Flux edit instruction for the selected image. The existing image supplies the visual conditioning; segment prompts, templates, neighboring references and automatic LoRA trigger text are excluded from this edit instruction. The result updates only the unchanged image tile, keeping its prompt, role and timing.

Both **Edit Image** and **Upscale image with AI** open a crop preview first. Drag crop edges, move the rectangle, or enter Left/Top/Width/Height in source pixels. **Maintain aspect ratio** locks the source proportions; Reset crop restores the complete image. Upscaling starts only after **Upscale**.

In Edit Image, **Refine** uses the selected writing provider to improve only your proposed edit instruction. Review the standard red/green diff and approve its checkboxes before **Generate**, which queues Flux and closes the dialog. Configure this instruction under **Models → FLUX.2 Klein I2I → Configuration → Refinement instructions**, alongside the other generation/refinement prompts. `${current_prompt}` and `${image_edit_instruction}` insert the text entered in the dialog.

The image edit dialog includes the same MP and steps bars as the main toolbar. Choose the output size and sampling quality before Generate; changing these dialog controls does not change project render settings. The crop selects the source region, including an attached upscaled image.

For a local edit area, choose **Brush** or **Eraser** in Edit Image. Adjust **Size** and GIMP-style **Hardness** for a solid center and feathered edge. Blue marks the area that can change. **Fill image** selects everything; **Clear** removes the painted area. **Use inpaint mask** switches between masked inpainting and an unrestricted image edit. There is no separate mask blur control.

Masked edits use the dedicated Flux Klein Inpaint loader with a selected-resolution latent input and a soft mask. Unpainted pixels are preserved in the final image. The final canvas matches the MP/dimensions selected in the dialog; automatic project-aspect expansion is not applied.

Image-edit **Refine** is text-only: the writing provider receives the entered prompt and its configured refinement instructions, without image, crop or mask attachments. Only Generate sends the selected image and painted mask to Flux.

The default Flux refinement prompt starts with an explicit expert prompt-engineer identity and applies the [official Black Forest Labs FLUX image skill](https://github.com/black-forest-labs/skills/tree/master/skills/flux-image-best-practices), including its Klein prose and controlled-editing guidance. The prompt remains editable in model settings, and image-edit Refine remains text-only.

A single **FLUX.2 Klein I2I** entry in Models stores the official I2I guidance in its standard Generation instructions and Refinement instructions tabs. Model templates edits its output layout, initially one `${edit_prompt}` field. The four video model templates are unchanged; importing/exporting the Flux model retains its instructions and layout.


### Image editing workspace

Drag the header to move **Edit Image** or **Crop Image**. Double-click the header to maximize or restore the window. The top-right buttons minimize, maximize or restore, and close the dialog. Drag the bottom-right grip to resize it.

![Edit Image with the shared window controls and Generate action](images/edit-image-dialog.png)

In **Crop Image**, use **Fit** to see the full source and **Center crop** to reset the framing. Choose **Apply crop** to keep the framing or **Cancel** to leave it unchanged.

![Crop Image with framing guides and footer controls](images/crop-image-dialog.png)

**Edit Image** opens a separate, nonmodal workspace: keep working in Director while it is open. The left rail selects Move, Crop, Inpaint Brush, Eraser, rectangular Mask Selection, Color Picker and Zoom. Move pans the canvas, the wheel zooms, and Fit to Screen restores the fitted view. The color picker copies a sampled hexadecimal color to the clipboard. Undo and Redo restore crop and mask edits.

Use **Controls** in the top rail to hide the right panel and expand the canvas. Select **Controls** again to return to the same settings and scroll position. The × inside the panel hides only that panel.

![Edit Image with the controls hidden](images/edit-image-expanded.png)

The right column contains collapsible Crop Settings, Brush & Mask, Reference Image, Prompt & Instructions, and Generation Parameters. Select a crop preset or enter pixel dimensions and position; Maintain aspect ratio locks the current crop shape. Brush hardness controls the solid center and soft edge. Clear removes the painted area; Invert swaps the masked and unmasked areas.

Drop an optional reference image into Reference Image, choose its purpose and influence, then describe the edit. Reference influence is prompt guidance, not a model tensor weight. Reference pixels accompany generation, including masked edits; refinement remains text only. Review and approve Refine Prompt changes before Generate. The standard steps and MP controls choose this edit's output without changing the project settings. Generate queues the edit and closes this workspace.


In **Generation Parameters**, adjust **Steps** for the sampling budget and **CFG** for prompt guidance. The current values appear in the sliders. CFG changes how strongly the model follows the instruction; it does not guarantee that the original image is preserved. Distilled Flux models use fixed guidance. These settings are retained when reopening an image-edit job.

In the Render Queue, right-click an image job and choose **Edit Image…** to reopen its available output or source. The editor restores the prior instruction and available output settings. It opens the originating project when needed. Generate creates another queued image edit; the original job and its queue position stay intact. The corresponding segment receives the new image when it completes.

After a successful Flux image render, Director keeps the compatible model and VAE loaded for later image jobs. They are released when a different model is needed or Director closes.

Image edits stream sampling previews and verbose engine output into the Image Generation panel for local and network jobs. The final displayed image includes the crop/output sizing and inpaint compositing. Upscaling reports its progress and final image in the same panel.


When you add a reference in **Edit Image**, Director copies it into the project’s **Assets/References** folder or reuses an identical project asset. Wait for the thumbnail before moving or deleting the original. **Generate** stays unavailable while a picture is being imported. If an import fails, remove or replace that picture. The saved edit and the queue both use the project copy.

Reopening an image-edit job restores its original input, pixel crop, saved painted mask, mask toggle, brush size and hardness, active tool, references, output size, sampling steps, and canvas zoom/pan. Painted masks remain saved even when Use Inpaint Mask was switched off. Older jobs restore their saved crop and mask; brush settings that were not recorded use their defaults. Crop handles accept a larger screen-space hit area, including just outside the image boundary, with directional resize cursors.


### Image sampling previews

Under **Settings → Local models → Images**, **Decode image previews with VAE (slower)** is off by default. With it off, sampling uses a lightweight latent-to-RGB projection without intermediate VAE decoding. Enable it to periodically decode preview images through the VAE. **Image preview every N steps** controls the interval; latent mode also shows the first sampling step. The final saved image is decoded normally in either mode. The preview choice applies to local and network image rendering.

Flux and Pony show lightweight JPEG previews up to 768 pixels on the longest side. If previews fall behind, Director skips queued drafts and keeps sampling. The final PNG keeps the requested resolution.

With CPU offload enabled, the render log shows how many Flux transformer blocks fit on the GPU. The prompt encoder releases its GPU weights as it runs. Pony keeps compatible weights on the GPU when space allows. A change of model or active LoRA set reloads the weights. If an image job runs out of GPU memory, Director retries once with more offloading.

## MiniMax H3-Image sampling steps

Set **Default sampling steps** in **Settings → Local models → Images · H3**. Use **Generation Parameters → Steps** in Edit Image to override it for one job. Reopening a queued edit restores that job’s value. Six steps use the checkpoint’s original schedule. Other counts from 1 to 100 resample it and can change image quality. Extra steps increase render time.

## MiniMax H3-Image previews

In **Settings → Local models → Images · H3**, turn on **Use TinyVAE for step previews** for more detailed previews during sampling. The decoder uses the same `taeh3.pth` file as Video · H3. Download it once from either model page. Director uses latent previews by default and falls back to them if TinyVAE fails. The full image VAE decodes the final result.

## Reusing H3-Image inputs

Consecutive edits in the same local worker can reuse the last prompt and picture encodings. If only the instruction changes, Director can reuse the picture portion and encode the new words. Changing a picture or its position in the list invalidates the combined prompt. Individual VAE encodings follow the picture pixels. Sampling still uses the current seed.

Disk offload uses the engine’s normal mapping lifetime. Director keeps reusable conditioning inputs warm in memory. Director limits cached inputs to 1 GiB of system memory and reduces that allowance when memory is tight. Large picture sets may require a full prompt encoding. Switching models or closing the worker releases the cache.

