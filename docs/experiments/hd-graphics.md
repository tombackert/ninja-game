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
**Branch:** `add/hd-art`. All of the world is drawn by scripts, each picture at two densities; no art from elsewhere.

- **`data/images_hd/`** mirrors `data/images/` at twice the size. Where a file is there, it is the twin of the plain image (`hd.drawn`), everything else keeps its Scale2x twin. Images made from others at run time (mirrored, bent, cut from a sheet, dash ghosts, white flashes, boots) make their twin from the drawn one (`hd.derive`); pictures drawn in code are drawn again at 2x (`hd.painted`).
- **One style:** ramps of five or six tones that shift in hue, light from above, dark outlines on what matters for play. Detail belongs to figures, edges and surfaces; large inner areas and the backdrops stay calm, so the figures stand out.
- **Figures** (`tools/gen_figures.py`, `gen_skins.py`, `gen_enemy_art.py`): a posed skeleton per frame, drawn as shaded shapes at 40x44, and from the same poses at 20x22 for HD off and the software renderer. A head is a third of the figure, as in the first sprites; a larger one reads as chibi. The hitboxes did not change.
- **Coins** stay the original square ones with their Scale2x twin.
- **Ground** (`scripts/ground.py`, `tools/gen_ground.py`): one seamless picture of 16x12 tiles per kind, looked up by position, and edges laid over it wherever a tile meets the air. It is drawn into the render chunks, so a finished chunk costs what it did before.
- **Plants, crystals, lanterns** (`scripts/plants.py`, `tools/gen_plants.py`): one upright picture each; bending moves its rows sideways.
- **Ruins** (`scripts/ruins.py`, `tools/gen_ruins.py`): a sheet per world with pillars, walls, an arch and a landmark (none on Mars), drawn into chunks behind the level.
- **Backdrops** (`tools/gen_backdrops.py`): a sky, two to four tileable strips and clouds per world. Those of the sky islands come from `tools/gen_sky_art.py`, their pillars and ruins from `tools/gen_shrine_art.py`. Light, haze and clouds are shared (`tools/art_air.py`): far things pale toward the air at their foot, a cloud has a bright crown over a calm body. The banks of the sea of clouds drift by themselves (`drift` in `scripts/atmosphere.py`).
- **Shadow Duel arenas** (`tools/gen_duel_art.py`, `scripts/duel/arena_art.py`, `scripts/duel/duel_state.py`): all three backdrops (*Moonlit Dojo*, *Twin Pillars*, *Sky Pagoda*) are drawn at both 1x and 2x with calm dominant light sources and shrine-level architecture. The tile layer (with ink outline, drop shadows and specular rim light), drifting clouds and moving props (lanterns, brazier flames, banners) render at true 2x via `hd.painted` / `hd.derive` and fall back to 1x on software/HD-off.
- **Bosses and sanctums** (`tools/gen_boss_art.py`, `tools/gen_hall_art.py`, `tools/gen_shadow_art.py`, `tools/gen_shadow_hall.py`, `tools/gen_stone_art.py`, `tools/gen_stone_hall.py`, `tools/gen_ember_art.py`, `tools/gen_ember_hall.py`, `tools/gen_tide_art.py`, `tools/gen_tide_hall.py`, `tools/gen_king_art.py`, `tools/gen_king_hall.py`, `tools/gen_lamp_art.py`, `tools/gen_lamp_hall.py`, `tools/gen_serpent_art.py`, `tools/gen_serpent_hall.py`, `tools/gen_hall_views.py`): drawn at both 1x and 2x with matching portraits (`tools/gen_story_art.py`) and brush title characters.
- **Weapons, gear, traps, small decor, water, particles**: `tools/gen_pixel_art.py`, `gen_hazard_art.py`, `gen_small_decor.py`.

**Against the version before the new art** (M1, medians): frames take as long in the desktop window (p50 within 0.05 ms, p99 with HD up to 0.25 ms more) and in Chromium (p50 within 0.1 ms), a level's first frames too (desktop 28 ms, Chromium 60-100 ms). With HD on, the game needs 35-70 MB more memory (308-344 instead of 272 MB after four worlds); with HD off no more than before. The web build is 11.8 instead of 10.0 MB. The big backdrops are read while the level loads on the desktop, but in the first drawn frame in the browser, where the loading frame is the longer one (`Atmosphere.read_fine_art`).

## Limits
- Scale2x rounds staircase edges. It adds no detail.
- Lettering, menu panels and the logo stay as they were.
- Measured on one Apple M1 only. Windows, Linux, Firefox, phones and integrated Intel graphics are open.
