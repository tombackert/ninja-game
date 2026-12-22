# Web Build Input Latency

**Date:** 2026-12-13
**Branch:** `fix/web-input-lag`

## Goal
The backlog item: occasional input delay in the browser (pygbag) build, the main way in through itch.io. Is it real or only felt? Measure first, then find the bottleneck and fix it.

## Method
The web build carries an input-latency probe that is off by default. Open the game with `?latency`, or inside the itch.io iframe set `localStorage["ninja_game_v1:latency"] = "1"` in the console and reload. `packaging/web.tmpl` records each keydown, `app.py` reports each frame's event poll and present, and the console returns the numbers:

```js
__ninjaLatency.reset()      // start a measurement
__ninjaLatency.summary()    // p50 / p95 / p99 / max of every series
```

| Series | What it is |
| :--- | :--- |
| `key_to_poll_ms` | keydown in the browser until `pygame.event.get()` returns it |
| `poll_to_flip_ms` | that frame's update + render + present |
| `key_to_flip_ms` | keydown until the frame that reacts to it is presented (it is shown at the next VBlank) |
| `rafs_until_poll` | requestAnimationFrame callbacks between the keydown and the poll (1 = the next frame) |
| `update_ms` / `render_ms` / `present_ms` | the parts of each frame |
| `frame_interval_ms`, `frames_over_20ms` | frame cadence: over 20 ms is a dropped frame at 60 Hz |
| `event_timing_*` | the browser's own Event Timing entries for keydowns (16 ms and up) |

The runs below fed random-phase keys from a script: run, jump and turn for 15 s per level. Measured on an Apple M1 with Chromium at 60 Hz. `main` and the branch were built from the same template and probe and run back to back.

## Findings
1. **The input path itself is sound.** The poll runs within ~1 ms of the start of a requestAnimationFrame callback, a key is always read on the next frame (`rafs_until_poll` = 1), and jump or run takes effect in the same frame's step. So on a frame that fits its budget, keydown to presented is ~16 ms.
2. **The real problem is frames that miss the 16.7 ms budget.** pygbag steps the game once per requestAnimationFrame callback. A frame that takes longer than one VBlank makes the next one wait for the following VBlank. That doubles input latency, and the game runs slower, because it takes one simulation step per frame. Render was nearly all of each frame (update: 0.3–0.7 ms).
3. **Cause: per-pixel blends cost ~9 ns a pixel in WASM** (pygame-ce and SDL have no SIMD blitters there), while copies and scaling are almost free. Measured in the browser:

   | Operation (WASM) | ms |
   | :--- | ---: |
   | per-pixel alpha blit, 640x360 | 2.0 |
   | per-pixel alpha blit, 1280x720 | 8.1 |
   | `fill(..., BLEND_RGB_MULT)`, 640x360 | 1.95 |
   | `blit(..., BLEND_RGB_MULT)` of a flat surface, 640x360 | 0.54 |
   | surface-alpha blit, 640x360 | 0.38 |
   | `transform.scale` 640x360 → 1280x720 | 0.43 |

   The hotspots were the world's silhouette outline (8 full-surface passes, 6.8 ms a frame), the world grade (2 blend fills, 3.9 ms in tinted worlds) and, on the title screen, a 793x720 per-pixel scrim (4.9 ms). On top of that came one hitch: the underwater ambience was decoded on the main thread (the web build has no worker threads) the first time the ninja dove in, which took 17 ms.

## Fixes
- **Outline from a 1-bit mask** in the browser (`UI._mask_outline`, behind the `mask_outline` capability): mask, dilation and one colorkey + surface-alpha blit. The same picture to ±1 rounding, and 6.8 → 1.7 ms. The desktop keeps the blend path, which is faster with SIMD.
- **Grade by blitting a cached flat surface** (`atmosphere._flat`) instead of `fill` with a blend flag. The pixels are identical on every platform, and it costs 3.9 → ~1 ms in the browser.
- **Menu backdrop shaded at game size:** in the browser the menu demo draws, fades and shades (title scrim, menu shade, multiplayer veil, Shadow Duel scrim) a 640x360 picture and upscales it last. The flat veils and scrims are now cached surface-alpha surfaces instead of per-pixel ones.
- **Underwater ambience decoded at level start** in levels with water, instead of on the first dive.

## Results (`main` → branch, p50 / p95 ms)

| Screen | Render | Frame interval | Frames over 20 ms |
| :--- | :--- | :--- | :--- |
| Title menu (3 runs, random world) | 24.8–25.3 → **13.2–14.8** | 26.7–27.3 → **16.5–17.1** | every frame → 1–2 % |
| Level 0 (sky) | 11.5 / 11.9 → **7.0 / 7.4** | 16.7 / 19.2 → 16.6 / 19.1 | 1 → 3 of ~900 |
| Level 12 (cave) | 11.1 / 11.5 → **6.7 / 7.1** | 16.7 / 19.2 → 16.7 / 18.0 | 3 → 0 of ~930 |
| Level 23 (water) | 11.9 / 12.8 → **7.7 / 8.4** | 16.7 / 19.3 → 16.6 / 19.0 | 4 → 4 of ~940 |
| Level 23, worst update | 16.0 → **3.1** | | |

- The title screen, the first thing an itch.io player sees, ran at ~37 FPS on an M1 and now runs at 60.
- Gameplay already fit the budget on an M1, but used ~70 % of it. It now uses ~45 %, so a machine or browser running WASM 2x slower stays at 60 FPS instead of dropping to 30.
- Keydown to presented frame stays ~16 ms p50 and under 20 ms p95. That is the floor set by 60 Hz frame pacing.
- One branch run of level 12 had 103 slow frames (render p95 27 ms). It did not happen again in a 30 s run or a repeat of the same run (0 frames over 20 ms). The `main` build was still open in a background tab at the time.

## Not covered
- Slower hardware, Firefox and Safari, and 120 Hz displays were not measured. The probe works there too (`localStorage` flag on itch.io).
- When a machine still renders slower than 60 FPS, the simulation slows down with it (one step per frame). **Since December 2026** single-player levels make up the missed ticks (`CatchUp` in `scripts/frame_pacer.py`), in the browser and on the desktop.

## The title menu again (December 2026)
The menu is still the heaviest screen, so its parts were measured once more (M1, GPU renderer with the web build's switches, not in a browser). There was nothing left to save without changing the picture:

- The backdrop is a real level, and it plays the heavier ones (8-48 enemies): 0.37 ms update + 1.21 ms render a frame on average, against 0.15 + 0.90 ms in level 0. The same levels cost about as much when they are played.
- The menu's own text and buttons take 0.16-0.20 ms, about 12 % of the frame. The largest part of that which could be cached, counting the progress over all levels, is about 2 % of the frame.
- What would help is visible: lighter levels in the backdrop, or fewer enemies in it.
