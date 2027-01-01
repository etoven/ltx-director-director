# MiniMax H3-Image on the 12 GiB Director host

## Recommendation

Use H3-Image as a second editor for instructions involving several pictures. Keep FLUX.2 Klein Base 9B FP8 for generation, its LoRAs and latent inpainting. A single H3-Image checkpoint supports generation and editing, but this integration intentionally offers only editing. Six denoising steps may help, though Qwen3-VL-32B encoding and streaming weights can dominate latency. Speed, quality and full-render fit remain unmeasured.

## Local baseline

The RTX 3060 has 12 GiB VRAM. Linux reported about 15 GiB usable physical RAM, 15 GiB swap and 7.4 GiB of swap occupied during inspection. Swap occupancy does not measure SSD writes. The active Ref2VA worker held 10,150 MiB of GPU memory, with 11,714 MiB used device-wide at that instant. These numbers describe Video during sampling, not its peak or the new editor. Do not budget either model alongside a resident video renderer.

Director a465 had both pruned INT8 ConvRot video models (20.97 GB each), a 15.69 GB NVFP4/AWQ Qwen3-VL-32B, a 5.21 GB FP16 video VAE, an alternate 2.81 GB INT8 video VAE and a 0.61 GB FP32 audio VAE. The active request selected the FP16 video VAE. FLUX used Klein Base 9B FP8, Qwen 8B mixed FP8 and the Flux 2 VAE.

Video uses DiffSynth disk offload with BF16 compute, per-layer encoder conversion, chunked feed-forward/codec work and windowed Ref2VA projections. The device ceiling follows a workload-dependent activation reserve rather than a fixed count of swapped blocks. For the observed 1024 × 576, 277-frame request, the cold allowance formula gives 7.39 GiB for activations and headroom and a nominal 4.61 GiB weight ceiling. Prior peaks can raise the reserve. This is not an allocation cap. No changes were made to Video sampling or conditioning.

## Checkpoint storage

The [image weights](https://huggingface.co/Comfy-Org/MiniMax-H3-Image/tree/main) and [video files](https://huggingface.co/Comfy-Org/MiniMax-H3/tree/main/text_encoders) publish identical SHA-256 metadata for the 15,687,142,551-byte NVFP4/AWQ encoder, starting with `35a88d51044231fe`. The installed file's name, length and tensor header match. No full local rehash was performed during rendering. The image setup uses the selected video encoder unless explicitly overridden. Director reuses the Video processor and tokenizer by default. The seven processor files also match the [official image processor](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image/tree/main/processor). The only fallback download is those data files if missing.

| Denoiser | Disk GB, decimal | Decision |
| --- | ---: | --- |
| Pruned INT8 ConvRot | 20.98 | Direct match to Video quantization. Default download |
| NVFP4 / W4A8 | 12.54 / 12.55 | Smaller files. No assumption of native FP4 acceleration or fit on this 3060 |
| BF16 | 40.23 | High offload cost |
| [Unsloth FP8](https://huggingface.co/unsloth/MiniMax-H3-Image-FP8) | 20.27 | Similar size. Different runner and layout, not selected |
| [Unsloth GGUF](https://huggingface.co/unsloth/MiniMax-H3-Image-GGUF) Q3_K_S / Q4_K_M / Q5_K_M / Q8_0 | 8.77 / 12.72 / 14.60 / 22.03 | Separate loader and compatibility checks required. No GGUF support in this worker |

The image-specific FP16 VAE adds 1.17 GB. Incremental model files total 22.15 GB (20.63 GiB), or 37.83 GB including the shared encoder. Allow additional space for transfer cache and job files. The model files can be memory-mapped. Their combined length is neither the process RSS nor the GPU requirement.

## Memory planning, not benchmark results

Batch one with one 1024 × 1024 source, efficient attention, short prompt, no other GPU inference, staged unloads and a 2.5 GiB reserve. The rough ranges below are engineering budgets. They are not minimums or measured peaks. Physical RAM is a whole-system planning target including the OS, applications and useful file cache.

| Square output | Target tokens | FP32 target latent | One target QKV buffer | Activation and scratch allowance | Worker VRAM budget with offload | Comfortable host RAM target |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1024 | 1,024 | 0.38 MiB | 42 MiB | 1–2 GiB | 8–10 GiB | 24–32 GiB |
| 2048 | 4,096 | 1.50 MiB | 168 MiB | 2–3 GiB | 9–11 GiB | 32 GiB |
| 4096 | 16,384 | 6 MiB | 672 MiB | 3–6+ GiB | 10–14+ GiB | 32–48 GiB |

The [model implementation](https://github.com/modelscope/DiffSynth-Studio/blob/6bca5727541b64d80af11476bd028b6a172892a4/diffsynth/pipelines/minimax_h3_image.py) packs 2 × 2 patches from a 24-channel latent downsampled 16× per axis. Target tokens equal width × height / 1024. Each BF16 QKV row takes 3 × 56 × 128 × 2 bytes. A second square 1K picture adds another 1,024 visual tokens and 42 MiB to that single projection, plus vision encoder tokens. The image pipeline scales the reference short edge to 1024 for vision and clamps it to 1024–2048 for VAE input. Aspect ratio matters. A 4K square source adds 4,096 VAE tokens. Text, attention outputs, residuals, feed-forward temporaries, dequantization, decoder and allocator overhead are additional. Dense attention work grows roughly quadratically in packed length. The QKV and latent columns are calculated sizes, not peak estimates.

With 8 GiB of a 19.54 GiB denoiser resident on the GPU, roughly 11.54 GiB of weights remain host/file-backed before overhead. The encoder has a separate 14.61 GiB footprint and is released before sampling. Host requirements depend heavily on file-backed page eviction and copying during loading. At 16 GB physical RAM, try 1K first and watch swap and disk throughput. Extra RAM mainly improves caching. It cannot fix an oversized activation tensor. Raise the reserve if more temporary GPU space is needed. Start with one picture before adding references or attempting 2K. Treat 4K and 16-picture edits as experimental.

## Implementation and evidence

H3-Image runs inside Director’s standard image worker, with a separate model cache key, the same queue and the same local and remote dispatch as FLUX and Pony. Only image-specific modules from [DiffSynth-Studio](https://github.com/modelscope/DiffSynth-Studio/tree/6bca5727541b64d80af11476bd028b6a172892a4/examples/minimax_h3_image) were adapted for the existing pinned engine. The loader uses the H3 Video quantization library, disk offload, bounded projections and tiled image VAE. The six distilled steps select the fused prediction heads. Sampling uses the requested 32-pixel grid even below 2K. The supplied weights are data files. Nothing installs or imports ComfyUI, starts a server or needs a custom node.

For the original compatibility survey, [official conditioning](https://github.com/Comfy-Org/ComfyUI/blob/b1236404b5548be324833da7504bf4152eface82/comfy_extras/nodes_minimax_h3.py), [Image Studio](https://github.com/astropuzzo/ComfyUI-MiniMax-H3-Image-Studio) and [one-frame H3 Edit](https://github.com/ethanfel/ComfyUI-MiniMax-H3-Edit) are independent projects. See [MiniMax](https://github.com/MiniMax-AI/MiniMax-H3-Image) for the 16-picture limit and resolution examples.

Checkpoint headers matched all 528 transformer and 415 VAE tensors after conversion. Sparse header-only files exercised the disk loader, including 200 quantized linear layers. A reduced CPU transformer with a substitute encoder and VAE exercised all six heads with two pictures and the installed Video processor. The native UI and queue were checked with inference stubbed. No full inference, timing or quality claims follow from those checks. The worker logs GPU snapshots for conditioning, sampling and decoding. For a real comparison record peak allocated, reserved and free VRAM, process RSS, system available RAM and swap deltas, wall time, mask edges and identity preservation with the same source and instructions in both editors.
