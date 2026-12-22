# Python Per-Object Overhead

**Date:** 2026-12-17
**Branch:** `perf/python-overhead`
**Probe:** `experiments/python_overhead/probe.py` (round 2: `variants.py`, `gc_campaign.py`)

## Goal
The backlog hypothesis: on slower machines the game is CPU-bound by Python overhead, not GPU-bound. Every sprite, tile and particle goes through its own Python call before it reaches SDL, and particles, foliage, water, lighting, AI and hazards each run Python code for every object, every frame. If that holds, moving work out of Python (fewer draw calls, numpy, culling) could speed frames up by a large factor. The claim to test was 10x.

## Method
`probe.py` plays the slices of `python -m tools.bench --profile play` (sky level 6, cave level 9 with 48 enemies, deep water level 25), 300 frames each, frames back to back, in the bench's sandbox. It runs on either renderer:

```bash
python experiments/python_overhead/probe.py --mode sw                          # headless software fallback (what tools.bench measures)
python experiments/python_overhead/probe.py --mode gpu                         # SDL2 GPU renderer (Metal), real window, VSync off
python experiments/python_overhead/probe.py --mode gpu --no-present            # the same without the compositor's frame cap
python experiments/python_overhead/probe.py --mode gpu --no-present --gpu-sync # + wait for the GPU to finish each frame
python experiments/python_overhead/probe.py --trace                            # + exclusive ms/frame per game system
taskpolicy -b python experiments/python_overhead/probe.py ...                  # efficiency cores only: a weaker CPU
```

Per frame it records wall time (update, render, present), the main thread's CPU time and the real render-target switches. `--trace` wraps 40 update and render methods with exclusive timers (a system's own time, its traced callees excluded); a traced run is within noise of an untraced one. `--cprofile` gives call counts.

`py-spy` needs root on macOS, so it was not used; the probe's timers and cProfile call counts stand in for it.

**The weaker machine.** `taskpolicy -b` runs the process at background priority, which macOS keeps on the M1's four efficiency cores at low clocks. Python runs about 6-7x slower there while the GPU stays the same, so it shows how the game behaves on a slow CPU with a decent GPU. It does not stand in for a slow GPU.

All numbers: Apple M1, macOS 27.2, Python 3.12.8, pygame-ce 2.5.6 (SDL 2.32.10), 60 Hz display, p50 ms unless noted.

## Results

### 1. Frame time by renderer and CPU

| Run | sky | cave | water | update | render | waiting |
| :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| Software, P-cores | 3.10 | 2.15 | 2.21 | 0.14-0.39 | 1.74-2.78 | none |
| Software, E-cores | 17.59 | 12.95 | 12.96 | 0.89-3.40 | 9.41-15.49 | none |
| GPU presented, P-cores | 8.38 | 8.28 | 8.40 | 0.29-1.00 | 1.84-2.65 | present 5.2 |
| GPU not presented, P-cores | 1.17 | 1.05 | 1.35 | 0.12-0.37 | 0.66-1.21 | none |
| GPU not presented, E-cores | 8.55 | 7.54 | 9.22 | 0.85-2.82 | 4.52-8.22 | none |
| GPU + sync, not presented, P-cores | 1.95 | 1.53 | 1.95 | | | GPU 0.49-0.55 |
| GPU + sync, not presented, E-cores | 9.41 | 8.13 | 9.95 | | | GPU 0.58-0.70 |

- **The desktop game is capped by presentation on this machine.** With the GPU renderer and a real window, every slice runs at 8.33 ms (120 presents a second on a 60 Hz display, whatever the work), and `present()` waits about 5.2 ms of that for the compositor's next drawable. The CPU does about 3 ms of work per frame.
- **The GPU is never the limit.** After the CPU has submitted a frame, the GPU finishes it within about 0.5 ms (the sync column, 1-pixel read-back included), on fast and slow cores alike.
- **On a slow CPU the game is CPU-bound.** On the efficiency cores, wall time equals CPU time and the GPU still waits only about 0.6 ms. The GPU path stays at 7.5-9.2 ms, inside 60 FPS (16.7 ms) but not 120 FPS. The software fallback reaches 13-18 ms there and misses 60 FPS on sky.
- **Frame pacing slows the CPU work.** Presented frames do their update and render about 2.3x slower than back-to-back frames (sky update 0.56 ms vs 0.24 ms, render 1.94 vs 0.92). Update has nothing to do with `present()`, so the M1's power management is lowering the clocks while the CPU idles most of each frame. The F1 HUD's numbers in a real window are therefore about twice the benchmark's.

### 2. Systems ranked (exclusive ms/frame)

GPU renderer, efficiency cores, not presented: the slow-CPU case from the backlog.

| System | sky | cave | water | Kind of cost |
| :--- | ---: | ---: | ---: | :--- |
| Window compose (`_present_gpu`: lighting post, frame and window passes, HUD upload) | 1.67 | 1.54 | 2.62 | SDL draw calls, target switches |
| Enemies update (AI + physics) | 1.77 | 2.58 (48 enemies) | 0.42 | per-object Python |
| Water (back, rock, front, currents) | - | - | 1.64 | per-streak Python + one `fblits` |
| Foliage update + render | 1.81 | 0.76 | 1.09 | per-object Python |
| Renderer body (other) | 0.72 | 0.43 | 0.53 | orchestration |
| HUD | 0.59 | 0.54 | 0.49 | text and icons |
| Entities loop + silhouette outline | 0.54 | 0.47 | 0.47 | 2 GPU passes |
| Player render (gear FX, trail) | 0.38 | 0.12 | 0.19 | per-object Python |
| Enemies render | 0.27 | 0.21 | 0.07 | per-object Python (off-screen already culled) |
| Tiles | 0.14 | 0.14 | 0.43 | cached chunks |
| Particles and sparks (update + render) | 0.16 | 0.00 | 0.07 | per-object Python, 0-6 alive |
| Everything else, untraced code included (each traced system under 0.3) | ~1.5 | ~1.5 | ~2.0 | |

On the P-cores, the software fallback has the same order, except that its window compose (upscaling 640x360 to 1280x720 and blending in C) takes 0.9-1.6 ms. That is half of the software frame (9 ms of 18 on E-cores), and it is pixel work, not Python.

Per-object Python (enemy, player, foliage and particle update and render) comes to about 40-45 % of the CPU frame on the GPU path. The rest is fixed per-frame orchestration and SDL calls.

### 3. What a frame does
- **About 6,400-7,300 Python function calls a frame** (cProfile), spread thinly: no single function reaches 5 % of the frame.
- **110-345 sprite draws a frame** (texture lookups): 110 in cave, 130 in sky, 345 in deep water (current streaks). At 0.2 µs of SDL time each on a P-core (0.9 µs on an E-core), all draws together cost 0.03-0.3 ms. The 324 `.blit(` call sites do not turn into many blits per frame: most draws already go through one `fblits` per system (foliage, water, tiles).
- **6-10 render-target switches a frame** (backdrop, display, outline, backdrop, lightmap, backdrop, frame, window in a lit world). On its own, a switch costs about 60 µs of CPU in SDL's Metal backend, 300 times a sprite draw. In the game they cost 0.15-0.25 ms a frame on a P-core (13-19 % of the unpaced CPU frame). Each switch is a render pass the compositing needs; at most 1-2 could go by reordering passes (build the lightmap before the backdrop pass), about 0.05 ms.

### 4. The cheap wins, tried
- **Skip work for off-screen objects: already done.** Enemies return early from `render` when off-screen, foliage updates and draws only the chunks in view (plus a margin), tiles draw from cached render chunks, water draws only the visible lanes. Enemy update cannot be skipped off-screen without changing gameplay (they walk, shoot and fall off-screen too) and would break replay and benchmark determinism.
- **Fewer draw calls: already done where it counts.** Foliage, water currents and tiles each reach SDL in one `fblits`. All the remaining draws together cost at most 0.3 ms on an E-core.
- **numpy-vectorized particles: nothing to gain.** 0-6 particles and sparks are alive in normal play (0.0-0.16 ms on an E-core).
- **numpy-vectorized foliage (the largest per-object loop left).** A prototype of the spring step for the 89 items in view at the end of the sky slice:

| | P-cores | E-cores |
| :--- | ---: | ---: |
| Python update today | 0.067 ms | 0.415 ms |
| numpy spring step | 0.011 ms | 0.067 ms |
| + writing bend/velocity back to the item objects | 0.021 ms | 0.131 ms |

  About 0.04 ms (P) or 0.2-0.35 ms (E) saved, about 2-4 % of a frame. Getting all of it means keeping foliage in arrays instead of objects (render, chunk build, entity brushes) and vectorizing the entity brushes too. **Not done:** too much rework for 2-4 %.

No game code changed in this experiment: none of the remaining wins justified the risk.

## Conclusion
- **Hypothesis, part 1 (CPU-bound, not GPU-bound): confirmed.** The GPU needs about 0.5 ms a frame. On a slow CPU the frame is CPU time from start to end.
- **Hypothesis, part 2 (Python per-object overhead): partly.** Per-object Python is 40-45 % of the GPU path's CPU frame (enemy AI and physics first, then foliage). The rest is per-frame orchestration, SDL passes and, in the software fallback, pixel work in C.
- **10x: no.** Even with every per-object system at zero cost, the CPU frame would only be about 1.7-1.8x faster. On the M1 the displayed frame rate would not change at all, because presentation caps it. The cheap wins named in the backlog (culling, batching, `fblits`) are already in the code, and the one left, numpy foliage, is worth 2-4 %. A 10x would need the frame loop out of Python altogether (a C/Rust core or a different engine), which is a rewrite, not an optimization.

## Round 2: ideas from console engines
A second set of ideas, from how console engines save CPU, measured on top of the above. Each runs as a variant of the probe that patches the running game (`experiments/python_overhead/variants.py`, `--variant`), never its files. Where an idea moves work somewhere else (to a shader, a cache, bake time), the variant removes that work entirely: that is the most the idea can save (a **ceiling**), and the real version pays for its replacement on top.

Measured on the P-cores, frames back to back, median of 3 interleaved runs; the runs of one variant differ by at most 0.04 ms. On the efficiency cores the same runs scattered by about 1 ms, too much to tell variants apart, so the table gives P-core numbers. On the efficiency cores every millisecond is about 6-7 ms.

CPU ms per frame, GPU renderer (change against today):

| Idea | Variant | sky | cave | water |
| :--- | :--- | ---: | ---: | ---: |
| today | | 1.31 | 1.15 | 1.46 |
| 1. Enemy AI every 2nd tick | `ai_lod2` | -0.14 (-10 %) | -0.09 (-8 %) | -0.03 (-2 %) |
| 1. Enemy AI every 4th tick | `ai_lod4` | -0.15 (-11 %) | -0.12 (-11 %) | -0.03 (-2 %) |
| 3. Post-processing in one shader (ceiling) | `no_post` | -0.10 (-8 %) | -0.12 (-11 %) | -0.24 (-17 %) |
| 4. Sway and waves on the GPU (ceiling) | `no_anim_update` | -0.24 (-18 %) | -0.06 (-5 %) | -0.16 (-11 %) |
| 5./6. No per-frame light work at all (ceiling) | `no_lights` | -0.08 (-6 %) | -0.12 (-10 %) | -0.25 (-17 %) |
| 7. HUD cached, only the timer redrawn (ceiling) | `hud_timer_only` | -0.07 (-6 %) | -0.08 (-7 %) | -0.08 (-5 %) |
| 9. One quality step down | `low_quality` | -0.42 (-32 %) | -0.15 (-13 %) | -0.25 (-17 %) |
| 1 + 3 + 4 + 5/6 + 7 together (ceiling) | | 0.72 (1.8x) | 0.71 (1.6x) | 0.94 (1.5x) |

Software fallback: today 3.02 / 2.10 / 2.27 ms. `no_post` -11 to -15 %, `no_lights` -3 to -12 %, `ai_lod4` -1 to -6 %, `hud_timer_only` -2 to -4 %, `low_quality` -5 to -14 %, all together 1.35-1.45x.

All ideas together, each at its ceiling, make the CPU frame 1.5-1.8x faster, the same bound as round 1: no combination of these reaches 10x.

### 1. Enemy AI at a lower rate (time slicing)
`decide()` every 2nd or 4th update of an enemy, staggered by its id; physics and collision still run every tick, and the enemy keeps walking with its last intent in between. The enemy update of cave (48 enemies) falls from 0.324 to 0.227 ms (every 2nd tick) or 0.197 ms (every 4th): `decide()` is only about 40 % of an enemy's update, and physics and collision stay. That is 8-11 % of the frame where enemies are many, about 0.8 ms on the efficiency cores in cave, and nothing in water (7 enemies).

It is not free to do: `decide()` also counts down the aim, cooldown, walk and idle timers and draws random numbers, so at a lower rate every timer runs 2-4x slower and enemies aim, shoot and turn later. Done properly, `decide()` takes the number of ticks since its last call, and the route planner (`tools/worlds/planner.py`), `tools.worlds.check --combat` and the RL env run the same schedule. Replays stay deterministic, but recorded routes and trained policies would need re-recording or retraining.

### 2. Hot modules compiled with mypyc
mypyc compiles `scripts/foliage.py` and `scripts/ai/behaviors.py` as they are (with a `scripts/__init__.py` in the copy, so the module names stay `scripts.*`). The frame gets 2-3 % faster: the foliage update 10-27 % faster (0.172 -> 0.155 ms in sky, 0.058 -> 0.042 in cave), the enemy update not at all, because `decide()` takes `entity: Any` and every attribute access stays a generic lookup. `scripts/entities.py` (enemy and player physics) compiles only after annotation fixes (`@property` return types, `Optional` locals). It then fails at once at run time: compiled code enforces the annotations (`TypeError: list object expected; got tuple[int, int]`), and the game passes tuples where lists are declared. The 2-5x that mypyc gets on typed loops needs typed hot classes (`Enemy`, `Player`, the foliage items), consistent types across the code that calls them, and a native build per platform, plus the pure-Python modules for the web build. **Not worth it** for 2-3 % today; worth a second look only after the hot classes are typed for their own sake.

### 3. Post-processing in one shader
Without grade, light pool, glows, vignette and the outline pass, the frame is 8-17 % faster on the GPU renderer and 11-15 % on the software fallback: that is all one shader could win, minus the full-window pass it costs itself (about 0.15 µs CPU and 4 µs GPU, see the micro-benchmark above), and the light list still has to be collected and uploaded. The window compose system of round 1 (1.5-2.6 ms on the efficiency cores) is mostly not post-processing: it is drawing the backdrop, the frame and the HUD into the window, which a shader would still do. pygame-ce 2.5.6 exposes no shaders on `pygame._sdl2.video` and SDL2's renderer has none, and on macOS that renderer runs on Metal, so moderngl (OpenGL) cannot share its textures: the whole renderer would have to move to OpenGL (deprecated on macOS) or wait for SDL3's GPU API in pygame-ce, plus a WebGL path. moderngl was not installed for a spike; the ceiling says at most 8-17 % for a rewrite of the renderer. **Not worth it now.**

### 4. Sway and waves animated on the GPU
Without the foliage, living-decor and water-wave updates the frame is 5-18 % faster (sky has the most foliage). A shader from a time uniform gives wind sway, but not today's look: grass and kelp spring back from the ninja, enemies and stars passing through, which a shader could only do with every mover as a uniform. Needs the same shader backend as #3. **Not worth it now.**

### 5. Effects at lower resolution
The lightmap is already drawn at game resolution (640x360, a quarter of the window's pixels), and the glows are cached sprites. All per-frame light work together (collect, pool, glows) is 6-17 % of the GPU frame and 3-12 % of the software frame; half resolution would save a part of the pixel blending in the software fallback only (under 5 %), and then needs a filtered upscale, which costs pixels too. The web build draws through the GPU renderer (WebGL) as well, so its per-pixel cost in WASM does not apply to the lightmap. **No.**

### 6. Static light baked into the render chunks
`collect_lights` costs 0.017-0.026 ms a frame; the rest of the light work (the `no_lights` ceiling above, 6-17 %) is drawing the pool and glows. Baked light would light only tiles: the ninja, enemies and coins passing a torch would no longer pick up its light, and the darkness pool around the player stays per frame. Less than the ceiling, a visible change, and more work at chunk build (the cost that already shows when the camera reaches a new row). **Not now.**

### 7. HUD as a cached texture
The HUD costs 0.07-0.08 ms a frame on a P-core (about 0.5 ms on the efficiency cores): it redraws every pill each frame and uploads the dirty areas. Redrawing only the timer saves at most 5-7 % on the GPU renderer, 2-4 % in software. Small but simple: a cache keyed by lives, coins, dash, weapon, gear and level card. **Worth it** when someone works on the HUD next.

### 8. Garbage collection
`experiments/python_overhead/gc_campaign.py` plays the benchmark campaign (levels 0-6, every frame drawn, 19,836 gameplay frames) and records every collection. Two runs each, the same both times:

| | as today | `gc.collect()` + `gc.freeze()` after each level load |
| :--- | ---: | ---: |
| Full (gen 2) collections in gameplay frames | 2: 6.9 ms (level 3), 12.9 ms (level 6) | 0 |
| Full collections at level start | 0 | 8: 5.0-6.7 ms at the first, under 1 ms after |
| Young collections (gen 0/1) | 177 / 16, at most 0.35 / 0.82 ms | 187 / 12, at most 0.33 / 0.69 ms |
| Slowest gameplay frame | 15.9 ms (level 6: the gen 2 collection) | 13.5-13.9 ms |
| Gameplay p50 / p99 | 2.63 / 3.87 ms | 2.63 / 3.87 ms |
| Collect + freeze at level load | | 1.1-1.3 ms mean, 5.0-6.7 ms max |

The full collections are the hitches: 13 ms on an M1 is about 80 ms on a 6x slower CPU, five dropped frames. Freezing the heap after a level load (everything the level built moves out of the collector's way) takes them out of gameplay and costs about 1 ms at each level start. p99 does not move: two frames in 20,000 are below the 1 % it shows. Young collections are not a problem: about 9 per 1,000 frames at well under 1 ms. Allocations such as the dict `decide()` returns per enemy are freed at once by reference counting and hardly reach the collector. In the game, `load_level` would call `gc.unfreeze()` first, so the garbage the last level left in the permanent generation is collected too. **Worth doing:** a few lines in `Game.load_level`, the clearest win of this experiment.

### 9. Dynamic quality scaling
One step down that leaves gameplay alone (no foliage or living decor, no ambient motes, no glows) makes the GPU frame 13-32 % faster (most in foliage-heavy sky), the software frame 5-14 %. It is the biggest single lever measured here, and the only one that needs no new backend. On the efficiency cores the GPU path already fits 60 FPS, so it matters for weaker machines than those, or for 120 Hz: drop a step when the frame time stays over budget for a second or two, as a setting first. **Worth it if** the web build on slower hardware (backlog) misses 60 FPS.

## Software renderer (December 2026)
The window compose of the software fallback was the largest system in every slice. Two changes keep every pixel (3,120 frames of 12 levels compared, with shakes and deaths) and are in the game:

- **Rows copied instead of scaled** (`scripts/upscale.py`): two or three window rows repeat one level row, so the level is stretched sideways only and its rows are copied: 0.39 -> 0.30 ms, and lit worlds go straight into the frame without a second 0.12 ms copy.
- **Drawn into the window** when it has no alpha channel (`pygame.SCALED`), without a frame buffer in between: 0.13 ms. The screen shake moves the finished picture in place.

P-cores, frame p50, median of 3 interleaved runs (`probe.py --mode sw`):

| | sky | cave | water |
| :--- | ---: | ---: | ---: |
| before | 2.98 | 2.08 | 2.25 |
| after | 2.66 (-11 %) | 1.67 (-20 %) | 1.82 (-19 %) |
| + open worlds at game resolution (visible) | 1.65 | 1.7 | 1.84 |
| + one quality step down, #9 (visible) | 2.25 | 1.54 | 1.60 |
| + both (visible) | 1.41 | 1.58 | 1.64 |

Tried and dropped: skipping the empty parts of the sky's level layer (finding and drawing them costs as much as the one full blend, 0.43 ms), a premultiplied blend (0.38 instead of 0.44 ms, but converting to it costs more).

## Follow-ups
- **Freeze the heap after a level load** (round 2, #8): **done** (`scripts/heap.py`, around `Game.load_level`). No gen-2 collections in gameplay (one of 16.9 ms before, in the same campaign). It costs more at a level start than the ~1 ms measured above, which left out `gc.unfreeze()`: 4-13 ms, because the last level's objects are looked at once. Collecting before the new map is read, with the collector off while the level is built, is the cheapest order.
- **A quality step for slow machines** (round 2, #9): 13-32 % of the GPU frame without touching gameplay; build it if the web build misses 60 FPS on slower hardware.
- **Measure the web build on weaker hardware** (backlog: "Web build on slower hardware"). WASM Python is the real slow CPU of this game: per-pixel work there was 9 ns a pixel (`docs/experiments/web-input-latency.md`), and the same system ranking applies.
- **Enemy count is the scaling risk.** Enemy update costs about 7 µs per enemy on a P-core and 54 µs on an E-core. A level with 150 enemies would spend 8 ms on them on a slow CPU. If levels grow that large, put enemies to sleep far off-screen (a gameplay change: replays, routes and RL need to agree).
- **GPU benchmark mode** (backlog) can build on `probe.py --mode gpu`: the window, the present cap and the sync read-back are already worked out here.
- Reorder the lit world's passes to save 1-2 render-target switches (about 0.05 ms a frame).
