# Backlog

## Next Up
- **Remappable controls & controller detection**: A clean Controls screen under Options, for keyboard and controller. The README and the itch.io page already promise it, but no such screen exists: bindings can only be changed by hand in `data/settings.json` (`key_bindings`, `scripts/settings.py`).
	- Rebind by pressing: select an action, press the new key or button. Warn about double bindings, offer a reset to the defaults, and never let the player lock themselves out of the menus
	- Detect the connected controller (Switch Pro, Joy-Con, PlayStation, Xbox, generic), show its name on the screen, and update when one is plugged in or removed. `scripts/controller_input.py` already tells the families apart, but only internally
	- Remap controller buttons too, saved per controller family. Today their layout is fixed in code and each button presses the first key bound to its action
	- Show the buttons of the device used last (keyboard keys, or Cross / A / B ...) in the tutorial hints and menu hints, which only name keyboard keys today
	- Cover Shadow Duel's block and shuriken, which are hard-coded (`BLOCK_KEYS`, `STAR_KEYS` in `scripts/duel/duel_state.py`), and test the browser build as well as the desktop
- **Continue from the checkpoint after Game Over**: Losing the last life restarts the level from its beginning, even when a checkpoint banner was reached. Offer "Continue" from the last banner with full lives next to a full restart. Decide what a continued run counts for (best time, ghost, no-death bonus).
- **Checkpoint banners in the first 26 levels without one**: Levels 41 and 1-25 (2nd to 27th in the campaign) have none; the tutorial and levels 26-40 do. Start with the long ones (7-10). Goes together with "Continue" above: most deaths in level 9 come from running out of lives, which a banner alone does not help.
- **Update button in the desktop version**: Update the installed Windows or Mac app from inside the game instead of downloading a new zip from GitHub every time. Keep it simple:
	- Check the latest GitHub release once at game start, in the background (no repeated checks); offline or on an error, nothing is shown
	- If it is newer than `scripts/version.py`, show "Update to vX.Y.Z" in the title menu. A click downloads the zip for this system with a progress bar and checks it against the SHA-256 GitHub lists for it
	- A small helper waits for the game to quit, swaps the app and starts the new version; if that fails, it puts the old one back. Saves live outside the app and are not touched (`packaging/desktop_main.py`)
	- If the game may not replace itself (no write access, a permission not yet granted in the system settings, or a Mac app started straight from the download folder), say so in the game during the update, with what to allow and where, and offer the download page as a fallback
	- Only in the packaged desktop build: not in the browser or from source, and preferably not when installed through the itch.io app, which updates games itself
	- Test on real machines: the builds are not signed with a paid certificate, so see what macOS, Windows SmartScreen and virus scanners say to a swapped app. The checksum catches broken downloads, not a hijacked GitHub account; that would need an update signature of our own
- **GPU benchmark mode**: `tools/bench` runs headless (SDL dummy driver) and so only measures the software fallback, never the SDL2 GPU renderer (Metal / Direct3D / OpenGL). Add a mode that plays the sessions in a real window on the GPU in the sandbox, with GPU frame / render / present metrics in `BENCHMARKS.md` and the dashboard next to the software numbers, so GPU wins and regressions become measurable and reproducible. Build it before the 2x pixel-density upgrade so each step of that upgrade can be compared.
- **Dash wall-climb exploit**: Jumping off a wall and dashing at the right moment lets the player climb the wall indefinitely; patch it. The level tools model the trick (`dash_climbs` in `tools/worlds/planner.py`, also used by the RL guide and menu clips), so update them with the fix.
- **Web build on slower hardware**: Measure the browser build with the `?latency` probe (`docs/experiments/web-input-latency.md`) on a mid-range Windows laptop, Firefox, Safari and a 120 Hz display. (Below 60 FPS single-player levels keep their speed: `CatchUp` in `scripts/frame_pacer.py`. Multiplayer and the local Shadow Duel still run one tick per frame.)
- **Web benchmark history & web-vs-desktop comparison in benchmark dashboard**: Add a repeatable browser/WASM benchmark capture feeding into `docs/benchmarks/dashboard.html` (`tools/bench/dashboard_template.html`), with a historical web-performance graph alongside a web-vs-desktop comparison graph across the tracked scenes/levels.
- **Visual & smoothness upgrade (preserving pixel-art style)**: Elevate overall graphics quality while staying faithful to the pixel-art aesthetic - richer, more vibrant/saturated colors and contrast, sharper rendering/scaling without blur, and smoother frame pacing with fewer hitches/stutters.
	- Unify pixel-art style across all remaining legacy sprites and tiles

## Open Experiments
- **2x pixel-density art (to be continued)**: The world drawn at twice the pixel density (e.g. the 14x18 ninja at 28x36, 16x16 tiles at 32x32, same size on screen) with machine-made 2x twins of all art, behind `NINJA_HD=1`. Spike, frame-time measurements and screenshots on branch `chore/hd-art-spike` (`docs/experiments/hd-art-spike.md`): about 2x today's frame time (close camera 4.8–6.1 ms p50, under 9 ms p99 on an M1), finer stone, grass, characters and smooth light. Next steps:
	- Measure the web build's frame time at 2x
	- Hand-drawn 2x art file by file via `data/images_hd/`, starting with the player and one world's tiles
	- Make twins at build time instead of in the menu preload
	- Cut the remaining per-pixel cost (silhouette outline pass, render chunk builds when the camera reaches a new row)

## Features & Polish
- Add subtle in-game banners/prompts inviting players to star the repository or leave a review on GitHub
- Redesign moving platforms with a Japanese ninja aesthetic
- Polish and beautify the campaign levels and presentation
- Boss enemies (start scripted, later RL-trained)
- Expand the campaign to 50+ levels (currently 42)
- Sky level with a night sky: vary times of day, not only biomes
- 2D navigable overworld / world map for level selection (Super Mario Bros style; level names and preview thumbnails are done, see `docs/campaign.md`)
- Swimming polish: head-first dive animation / body rotation, dedicated dive input, and gradual breath recharge instead of instant refill
- Advanced movement / jump combo skills to learn (basic roll and air tuck/flip are done)
- Group main menu modes cleanly (Solo / Online / Shadow Duel)
- Display equipped accessories/gear in the menu HUD
- Touch controls for phones and tablets in the browser build (on-screen stick and buttons); today it needs a keyboard or gamepad
- Online multiplayer in the browser build; today it is desktop only, because browsers cannot open the UDP connections it uses
- More foliage layers: add layers in front/behind the player that also sway/move but are occluded by the player/occlude the player and the level

## Campaign, Enemies & Level Pipeline
- Ease the difficulty jump at Root Caves (level 9: 48 enemies, against 31 in the level before) and Deep Labyrinth (level 10: 34): the local death log has 33 deaths, 43 quits and 6 clears for level 9, across several versions of the map. Later levels only unlock by clearing them. Look again once "Continue" and the banners are in
- Difficulty model (`tools/worlds/assess`): add an analytical exposure term for enemies and bullets alongside `tools.worlds.check --combat`
- Re-cast hand-placed finale enemies intentionally by kind (`Level.enemy(x, y, "turret")`, etc.)
- Record human replays for hand levels 8–10 (currently untested by human replay)
- Make the route planner time-aware for flame-jet phases and crumbling blocks (instead of rejecting routes only in `hazard_check`)
- Raise skill ceiling on water levels and improve human-input coverage in level evaluation
- Editor usage documentation (`editor.py`)
- In-game editor & code-level pipeline parity (route planner support directly from the editor)
- Map hot reload during development

## Architecture, Code Quality & Tooling
- Software renderer (`NINJA_GPU=0`): open worlds composed at game resolution, as the web build's switches `compose_world_at_game_res` + `direct_world_upscale` do, would make the sky frame 38 % faster (2.7 -> 1.65 ms on an M1). Visible: clouds and parallax layers move in whole game pixels, and the camera loses its sub-pixel glide (`docs/experiments/python-overhead.md`, "Software renderer")
- Quality step for slow machines (no foliage, motes, glows: 13-32 % of the GPU frame, gameplay untouched), if the web build misses 60 FPS on slower hardware (`docs/experiments/python-overhead.md`, round 2 #9)
- Ensure settings load deterministically from memory (decouple remaining singleton/file-IO assumptions)
- Consolidate UI rendering helpers across `scripts/ui.py`, `scripts/menu_theme.py`, and `scripts/hud.py`
- Decompose remaining large modules (`scripts/multiplayer_state.py`, `scripts/background_arch.py`) and narrow broad `except Exception` handlers in `scripts/audio_service.py`
- Git history storage cleanup (large historical WAV/trailer blobs in git history if clone size becomes an issue)
- In-game/dev profiling tool panel

## Completed on `perf/python-overhead`
- [x] **Performance experiment: Python per-object overhead**: Profiled the sky, cave and deep-water slices on the software fallback and the SDL2 GPU renderer, on the M1's fast cores and on its efficiency cores as a weaker CPU (`taskpolicy -b`), with `experiments/python_overhead/probe.py` (`docs/experiments/python-overhead.md`). The game is CPU-bound, not GPU-bound: the GPU finishes a frame about 0.5 ms after the CPU submits it, and on the M1 the desktop frame is capped by presentation (8.33 ms, about 3 ms of it work). Per-object Python (enemy AI and physics, foliage) is 40-45 % of the CPU frame, so removing all of it would make the CPU frame only 1.7-1.8x faster, not 10x. The cheap wins (off-screen culling, batched `fblits`) are already in place; numpy foliage would save 2-4 % and was not done. On efficiency cores the GPU path stays at 7.5-9.2 ms (inside 60 FPS); the software fallback reaches 13-18 ms, half of it spent upscaling pixels in C. Round 2 measured ideas from console engines (AI time slicing, mypyc, one post-processing shader, GPU-animated foliage, low-res and baked light, cached HUD, GC control, quality scaling): all together at their ceilings 1.5-1.8x; worth doing are freezing the heap after level loads (no gen-2 collections in gameplay, the slowest frame 15.9 -> 13.5 ms) and a quality step for slow machines (13-32 %).

## Completed on `fix/autotile-thin-runs`
- [x] **Auto-tile every shape**: `AUTOTILE_MAP` in `scripts/tilemap.py` now covers all 16 sets of same-type neighbours: shapes one tile thin (lone blocks, platforms, pillars) take the closest look the builder already gave them (`autotile_variant`, shared by `Tilemap.autotile` and `tools/worlds/builder.py`), so the editor's auto-tile (T) and the Shadow Duel arenas no longer leave them with a stale variant (90-94 tiles per arena showed a top-left corner). Built maps are byte-identical; the hand-built maps (0, 3-10, `data/menu.json`) had 464 tiles off the rule and now follow it (only those `variant` values changed).

## Completed on `fix/torch-placement`
- [x] **Lighting polish: smarter light-source placement**: Torches are picked like trees, crystals and lanterns (the spot that wants one most among its neighbours wins, whichever chunk asks first): `TORCH_GAP` apart across and up or down, never within `TORCH_CLEAR` tiles of a crystal (light shines through rock), never under water; crystals are placed first, so a torch never takes a crystal's place. Crystals keep `CRYSTAL_GAP` tiles apart across and more than `CRYSTAL_ROWS` rows straight up or down, less on a slant (an oval); a glowing reef sprite within `GLOW_CLEAR` tiles of a crystal adds no light of its own. A spot gives way only to a prop that really stands among its neighbours, so no gaps open where spots pushed each other out and all came away empty. Campaign levels: cave torches 82 -> 24, crystals 112 -> 119 (cave), 138 -> 147 (Mars), 69 -> 79 (deep), cave floor lit 57 % -> 54 %; cave lights closer than 4.5 tiles 54 -> 0, deep-sea glows inside a crystal's pool 5 -> 0. `light_fade` can fade lights toward the screen edges (`edge_dim`, off: the distant glow is the caves' magic).

## Completed on `fix/web-input-lag`
- [x] **Investigate intermittent web-build input lag**: Measured with a switchable in-page probe (`?latency`): the input path reads every key on the next frame, but per-pixel blends cost ~9 ns a pixel in WASM, so the title screen ran at ~37 FPS and gameplay used ~70 % of the frame budget on an M1. Mask-based world outline, blit-based grade, menu shades at game size and the underwater ambience decoded at level start bring the menu to 60 FPS (render 25 -> 14 ms) and gameplay render to 7-8 ms (`docs/experiments/web-input-latency.md`).

## Completed on `perf/multiplayer-robustness`
- [x] **Multiplayer speed, robustness & tougher benchmarks**: Upgraded `tools/mp_netem.py` (correlated jitter, packet duplication, bidirectional congestion spikes, asymmetric loss) and `tools/mp_netbench.py` (`burst_wlan`, Level 9 `heavy_combat` workload, `--check` regression guardrails). Fixed reconciliation wall-jump grace & past-enemy replay desync (eliminating 20 px `heavy_combat` snaps), added O(1) zero-replay prediction fast path (reconcile p95 `0.19 -> 0.01 ms`), lossless fixed-point 2D vector codec + enemy-only delta/snapshot fast paths (`-18%` Level 9 delta/bandwidth, `-67%` delta CPU), 60 Hz 2-tick interpolation settle (`-15–20 ms` view age), teleport-safe interpolation, 16-tick input redundancy + adaptive burst catch-up, and malformed/stray UDP packet hardening.
- [x] **Multiplayer UX sync (projectiles, enemies, sounds & remote visuals)**: Added local-player spatial earshot attenuation across shots, enemy deaths, collectables, and Item Blocks; fixed coin combo sound and kill combo/screenshake/directional death FX; added server-authoritative local hit/respawn audio, sparks, shake, and far-respawn camera snap (eliminating false `RESPAWN` popups on non-fatal hits); synced local checkpoint hoisting and celebration; fixed projectile water drag, Ninja Star spin age, solid-wall stops, muzzle/impact sparks, Sword parry popups, and zero-latency cosmetic local shots with smooth server handoff; removed phantom past-enemy contact damage during prediction and stuck `enemy.stomped` flags; time-aligned remote player visuals (`lives`, `breath`, `dashing`, `grapple_point`, `rolling`, `invulnerable`) to the interpolation clock, fixed stuck `powerup_lost_fx`, added remote PvP/movement feedback, and hardened Shadow Duel stale-tick/RTT handling.

## Completed on `chore/repo-cleanup`
- [x] Remove leftover legacy asset bloat (~35 MB: `music.wav`, `music_0.wav`, `ambience.wav`, `maps-old/`, legacy thumbnails, `shadow_duel_v1/v2.npz`) and apply quality-preserving web-build exclusions to `packaging/ninja-game.spec`
- [x] Consolidate release notes into `docs/release-notes/`, untrack personal `.vscode/settings.json` (added `.vscode/` to `.gitignore`), and remove dead legacy v1 modules (`button.py`, `genericMenu.py`, `inputManager.py`)
- [x] Clean up stale migration comments and outdated docstrings in `app.py` (`_dispatch_state_transitions()` extracted) and core modules (`Issue N` references)
- [x] Split monolithic `scripts/state_manager.py` (4,189 lines) into `scripts/states/`, enable `mypy` `check_untyped_defs = true`, and tighten `ruff` rules

## Profiling Tools
- `py-spy` for gameplay frames (external sampling, zero instrumentation overhead): `sudo py-spy record -o profile.svg --subprocesses -- python -m tools.bench`
- `tools.bench --profile` (`cProfile`): best for call counts (adds per-call overhead on hot loops)
- macOS Instruments Time Profiler for hotspots inside `pygame-ce`/SDL
- `experiments/python_overhead/probe.py`: frame time, CPU time, GPU wait and exclusive ms/frame per system (`--trace`) on the software or GPU renderer (`--mode gpu`); `taskpolicy -b` in front runs it on the efficiency cores, as a weaker CPU
- LIKWID on Linux for `scripts/batch_sim.py` scaling (`likwid-topology`/`likwid-pin`, `likwid-perfctr`)
