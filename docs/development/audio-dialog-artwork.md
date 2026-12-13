# Audio dialog artwork

The room and top-down panner were rendered with the built-in image generation tool. Source PNGs retain their alpha and are packaged with the app. Position markers, labels, dB scales, live meter fills, peak holds, switches and sliders are native interactive elements.

Assets:

- `ltx_prompt_director/assets/audio-room.png`
- `ltx_prompt_director/assets/audio-panner.png`

## Final prompts

Shared prompt:

> Use case: stylized-concept. Production raster artwork for a native professional dark audio editing dialog. Match subdued blue-gray charcoal technical illustration, muted steel-blue edges, translucent smoked blue room surfaces, small bevelled matte monitor speakers, soft subtle cool studio lighting. No bright saturated colors, no text, no typography, no logos, no controls, no numbers, no glowing sound position marker (it will be drawn dynamically by code). Fully transparent background with real alpha, no checkerboard, no outer shadow, no white ground. Crisp readable at 350 pixels.

Room prompt, appended to shared prompt:

> Create a polished isometric 7.1.4 surround listening room illustration, square 1024x1024 composition with 6 percent transparent padding. Open transparent box with thin blue-gray edges, visible floor and two translucent back walls, centered seated listening silhouette in a small armchair, eight modest rectangular loudspeakers around the listener at ear level and four small suspended ceiling speakers. Perspective: room back top vertex at normalized (0.50,0.10), left wall corner (0.08,0.29), right corner (0.92,0.29), lower front vertex (0.50,0.91); floor back corner approximately (0.50,0.45), left floor corner (0.08,0.65), right floor corner (0.92,0.65). Delicate floor grid. Speakers clearly three dimensional with tiny dark woofers. Sophisticated restrained DAW room diagram, not photoreal environment. Avoid decorative circles or placeholder UI.

Panner prompt, appended to shared prompt:

> Create a top-down surround sound room panner backdrop, square 1024x1024 with 5 percent transparent padding. Rounded square smoked-blue glass panel with fine steel-blue beveled border, subtle central vertical and horizontal grid lines. A small top-down armchair/listener at exact center. Small gray blue loudspeakers along top (front left, center, front right), middle left and right sides, bottom left and right angled toward listener, plus four smaller overhead speakers as subtle corner fixtures. Panel straight on, perfectly squared, no perspective tilt. Keep central placement area empty except listener so live glowing position marker can move on top. Native polished dark audio application control background.
