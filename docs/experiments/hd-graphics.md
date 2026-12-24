# HD Graphics: the World at Twice the Pixel Density on the GPU

**Date:** 2026-12-24
**Branch:** `add/hd-graphics`

## Goal
Draw the world at 2x pixel density without drawing new art, and let the GPU do the work. Follows the local spike `chore/hd-art-spike` (not on GitHub), which did it on the software renderer at about twice the frame time (close camera 4.8-6.1 ms p50).

## How it works
- **Dense targets.** The renderer's world targets hold 2x2 pixels per game pixel (`GPUSurface.density`). Drawing code keeps speaking game pixels: SDL scales the positions (`Renderer.scale`).
- **Twins.** A surface drawn onto a dense target is uploaded once as its Scale2x (EPX) twin, `pygame.transform.scale2x`. Render chunks are composed from twins and cached (`hd.DenseSurface`).
- **Light stays 1x** (glows, light map, vignette) and is filtered smoothly. **Lettering stays as it is** (`hd.plain`): Scale2x bends its strokes.
- **The last step** scales a 2560x1440 frame to the window with linear filtering, so pixels stay even at every camera zoom and in fullscreen.
- Options → HD Graphics, on by default. The software renderer has no HD: the row then says NEEDS GPU.

## Taken from the spike, and not
Taken: 2x buffers with game-pixel coordinates, twins of the art, everything at one pixel size. Not taken: the numpy EPX, the monkeypatched surfaces, and the hue-shifted rims, which added noise (pink lines on pillars, uneven coins).

## Results
Current numbers for the desktop window and Chromium, off and on, are in [BENCHMARKS.md](../../BENCHMARKS.md) (`python -m tools.bench --windows`).

- **Game over in the browser** needed a fix: its grey picture is made by the CPU, and at 2x it cost 24 ms a frame (about 37 FPS) against 11 ms. In the browser it is now made at game size and costs 13 ms (`dense_gray` in `scripts/web_runtime.py`). The desktop keeps the 2x grey, about 2 ms more a frame.
- **WebKit** (a `WKWebView`, the engine of Safari) draws it correctly, 6-7 ms a frame off and on; its clock only counts whole milliseconds.
- **Memory** on the desktop, after the sky, cave and water slices: 290-310 MB off, about 375 MB on (textures hold four times the pixels).

## Limits
- Scale2x rounds staircase edges. It adds no detail.
- Multiplayer and Shadow Duel are drawn by the software renderer, also on the GPU, and stay as they were. The blurred picture behind the pause menu does too.
- Measured on one Apple M1 only. Windows, Linux, Firefox, phones and integrated Intel graphics are open.
