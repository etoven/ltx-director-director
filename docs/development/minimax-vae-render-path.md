# MiniMax H3 conditioning and decoding path

The FL2VA still-image path was observed by the user on 2026-12-11. Ref2VA received the same pre-encode pixel resize in a362; its reported matrix-size error and the fix have not yet been confirmed by a completed render.

1. Preserve original media and the project-aspect crop.
2. For FL2VA and Ref2VA timeline still-image conditioning, resize the cropped RGB pixels once using
   Pillow Lanczos to the model-aligned render grid, before VAE encoding.
   Derive that grid from the target latent spatial dimensions × 16.
3. Encode still-image pixels with the video VAE in FP16. Keep the normal tiled
   path for video conditioning and decoding. Do not resize encoded conditioning
   latents; keep temporal placement and blend frame counts intact.
4. Run the selected pruned INT8 ConvRot model through its compatible loader;
   keep the video VAE FP16 and audio VAE FP32 independently of DiT precision.
5. Decode with the normal tiled video VAE in FP16 and audio VAE in FP32.
   Preserve the native temporal chunk/overlap policy. Apply final canvas handling
   after decoding rather than changing the conditioning latent geometry.
6. Include the pixel-before-VAE path and codec precision in render-cache identity
   so older distorted outputs cannot satisfy new requests.

## Evidence and limits

The matched diagnostic used the same 3840 × 2160 static text/color/line chart as
both endpoint images, seed 42, 4 steps, 22 frames at 24 fps, and 960 × 540 output.
The internal aligned render grid was 960 × 544 (60 × 34 latent spatial cells).
Full-size native conditioning had doubled text strokes and line shimmer.
Resizing pixels before encoding produced visibly sharper text and stable lines;
the user confirmed no visible flicker. The decoded clip contained all 22 frames,
and the final two frame transitions showed no exceptional brightness jump.
This observation is specific to FL2VA; it does not establish the behavior of
longer clips or other model variants.

The authoritative matching Comfy workflow uses the normal video FP16 VAE and
normal audio FP32 VAE. Never infer a Turbo/NF4 loader from the runtime name;
checkpoint format and structural detection determine the loader.

## Precision boundaries

The H3 pruned INT8 ConvRot checkpoint retains quantized INT8 weights and its
compatible quantized loader, with BF16 floating-point model computation. Official
Comfy H3 supported inference types are BF16/FP32; do not force the DiT to FP16
just because its video VAE uses FP16. The NVFP4/AWQ text encoder retains its
packed checkpoint and BF16 per-layer computation. Codec encode and decode calls
both force their own input/compute dtype: FP16 video, FP32 audio. Attention
backend choice does not override any of these precision boundaries.
