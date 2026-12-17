# Python Per-Object Overhead

**Date:** 2026-12-17
**Branch:** `perf/python-overhead`
**Probe:** `experiments/python_overhead/probe.py`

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

## Follow-ups
- **Measure the web build on weaker hardware** (backlog: "Web build on slower hardware"). WASM Python is the real slow CPU of this game: per-pixel work there was 9 ns a pixel (`docs/experiments/web-input-latency.md`), and the same system ranking applies.
- **Enemy count is the scaling risk.** Enemy update costs about 7 µs per enemy on a P-core and 54 µs on an E-core. A level with 150 enemies would spend 8 ms on them on a slow CPU. If levels grow that large, put enemies to sleep far off-screen (a gameplay change: replays, routes and RL need to agree).
- **GPU benchmark mode** (backlog) can build on `probe.py --mode gpu`: the window, the present cap and the sync read-back are already worked out here.
- Reorder the lit world's passes to save 1-2 render-target switches (about 0.05 ms a frame).
