# HD Graphics: the World at Twice the Pixel Density on the GPU

**Date:** 2026-12-24
**Branch:** `add/hd-graphics`

## Goal
Draw the world at 2x pixel density without drawing new art, and let the GPU do the work. Follows the local spike `chore/hd-art-spike` (not on GitHub), which did it on the software renderer at about twice the frame time (close camera 4.8-6.1 ms p50).

## How it works
- **Dense targets.** The renderer's world targets hold 2x2 pixels per game pixel (`GPUSurface.density`). Drawing code keeps speaking game pixels: SDL scales the positions (`Renderer.scale`).
- **Twins.** A surface drawn onto a dense target is uploaded once as its Scale2x (EPX) twin, `pygame.transform.scale2x`. Render chunks are composed from twins and cached (`hd.DenseSurface`).
- **Light stays 1x** (glows, light map, vignette) and is filtered smoothly. **Lettering stays as it is** (`hd.plain`): Scale2x bends its strokes.
- **The last step** enlarges the world by a whole number and filters it down to the window (`GPUSurface.draw_even`), so pixels stay even at every camera zoom and in fullscreen.
- **Every screen is `gpu_native`**, multiplayer and Shadow Duel included. The blurred pictures behind pause, game over and level complete are made on the GPU; only a copy of a sixth of the size is read back for the blur.
- Options → HD Graphics, on by default. The software renderer has no HD: the row then says NEEDS GPU.

## Taken from the spike, and not
Taken: 2x buffers with game-pixel coordinates, twins of the art, everything at one pixel size. Not taken: the numpy EPX, the monkeypatched surfaces, and the hue-shifted rims, which added noise (pink lines on pillars, uneven coins).

## Results
Current numbers for the desktop window and Chromium, off and on, are in [BENCHMARKS.md](../../BENCHMARKS.md) (`python -m tools.bench --windows`).

- **Game over** makes its grey picture on the CPU. At 2x that cost 24 ms a frame in the browser (about 37 FPS). Now only the part that still shows is read back: 10 ms with HD, 9 ms without; on the desktop 2.6 ms.
- **Start of a level or a duel**: building it and uploading its art happen in two frames instead of one. In Chromium the longest frame is 61-93 ms with HD (99-151 ms before HD graphics) and 53-80 ms for a duel (85 ms).
- **WebKit** (a `WKWebView`, the engine of Safari) draws it correctly, 6-7 ms a frame off and on; its clock only counts whole milliseconds.
- **Memory** on the desktop, after the sky, cave and water slices: about 245 MB off, 320 MB on; 303-319 MB before HD graphics. Shortly after a level starts, images it has not drawn leave the GPU (`GPUContext.trim`).

## Art drawn at 2x
**Branch:** `add/hd-art`. A trial: the default ninja, the red gunner, the gun, and the ground of the sky islands and caves (`grass`, `stone`).

- **`data/images_hd/`** mirrors `data/images/` at twice the size. Where a file is there, it is the twin of the plain image (`hd.drawn`), everything else keeps its Scale2x twin. Images made from others at run time (mirrored, dash ghosts, white flashes, boots) make their twin from the drawn one (`hd.derive`).
- **Figures** (`tools/gen_figures.py`): a posed skeleton per frame, drawn as shaded shapes at 40x44, and from the same poses at 20x22 for HD off and the software renderer. The frames grew by 3 px on each side and 4 px at the top for the headband; the hitbox did not change. The other skins are still made from the old ninja, now in `tools/art/ninja/`.
- **Ground** (`scripts/ground.py`, `tools/gen_ground.py`): one seamless picture of 16x12 tiles, looked up by position, and edges laid over it wherever a tile meets the air. Detail belongs to the edges: the inside is kept to a few half tones, with clods or open joints only in places, so figures and edges stand out. Where an edge runs into a wall it tapers off. The ground is drawn into the render chunks, so a finished chunk costs what it did before. Boulders, roots, fossils and crystals (`deep/`) are redrawn too.
- All of it is drawn by these scripts; no art from elsewhere.

## Limits
- Scale2x rounds staircase edges. It adds no detail.
- Lettering, menus and the figures in them stay as they were.
- Not redrawn yet: the other skins and enemies, the other worlds' ground, pillars, ruins, plants, spikes and items. Level thumbnails and the trailer show the old art.
- Measured on one Apple M1 only. Windows, Linux, Firefox, phones and integrated Intel graphics are open.
