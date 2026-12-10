# Backlog

## Next Up
- **Fix unintended respawn on long wall-slides**: Discovered in the cave level -prolonged wall-sliding can push `air_time` past `AIR_TIME_FATAL` (`scripts/entities.py`, `scripts/network/headless_game.py`) and trigger a death/respawn. Add a regression test and ensure wall-sliding caps or resets `air_time` cleanly without breaking real fall-out deaths.
- **Investigate intermittent web-build input lag**: Measure whether occasional input delay in the browser/pygbag build is real or perceived - instrument input-to-render latency, event-queue handling, and async frame pacing in the web runtime, and fix any confirmed bottlenecks.
- **Multiplayer speed, robustness & tougher benchmarks**: Profile and fix latency, CPU, and serialization/reconciliation bottlenecks across client and server (`scripts/network/`, `scripts/multiplayer_state.py`) to make online play faster and more resilient under jitter, packet loss, and desync edge cases. Upgrade `tools/mp_netbench.py` and `tools/mp_netem.py` with harder, more realistic network conditions (e.g., burst loss, correlated jitter, heavier gameplay/combat load) and stricter regression thresholds.
- **Visual & smoothness upgrade (preserving pixel-art style)**: Elevate overall graphics quality while staying faithful to the pixel-art aesthetic - richer, more vibrant/saturated colors and contrast, sharper rendering/scaling without blur, and smoother frame pacing with fewer hitches/stutters.
	- Unify pixel-art style across all remaining legacy sprites and tiles

## Features & Polish
- Add subtle in-game banners/prompts inviting players to star the repository or leave a review on GitHub
- Redesign moving platforms with a Japanese ninja aesthetic
- Polish and beautify the campaign levels and presentation
- Boss enemies (start scripted, later RL-trained)
- Expand the campaign to 50+ levels (currently 42)
- 2D navigable overworld / world map for level selection (Super Mario Bros style; level names and preview thumbnails are done, see `docs/campaign.md`)
- Swimming polish: head-first dive animation / body rotation, dedicated dive input, and gradual breath recharge instead of instant refill
- Advanced movement / jump combo skills to learn (basic roll and air tuck/flip are done)
- Group main menu modes cleanly (Solo / Online / Shadow Duel)
- Display equipped accessories/gear in the menu HUD

## Campaign, Enemies & Level Pipeline
- Difficulty model (`tools/worlds/assess`): add an analytical exposure term for enemies and bullets alongside `tools.worlds.check --combat`
- Re-cast hand-placed finale enemies intentionally by kind (`Level.enemy(x, y, "turret")`, etc.)
- Record human replays for hand levels 8–10 (currently untested by human replay)
- Make the route planner time-aware for flame-jet phases and crumbling blocks (instead of rejecting routes only in `hazard_check`)
- Raise skill ceiling on water levels and improve human-input coverage in level evaluation
- Editor usage documentation (`editor.py`)
- In-game editor & code-level pipeline parity (route planner support directly from the editor)
- Map hot reload during development

## Architecture, Code Quality & Tooling
- Ensure settings load deterministically from memory (decouple remaining singleton/file-IO assumptions)
- Consolidate UI rendering helpers across `scripts/ui.py`, `scripts/menu_theme.py`, and `scripts/hud.py`
- Decompose remaining large modules (`scripts/multiplayer_state.py`, `scripts/background_arch.py`) and narrow broad `except Exception` handlers in `scripts/audio_service.py`
- Git history storage cleanup (large historical WAV/trailer blobs in git history if clone size becomes an issue)
- In-game/dev profiling tool panel

## Completed on `chore/repo-cleanup`
- [x] Remove leftover legacy asset bloat (~35 MB: `music.wav`, `music_0.wav`, `ambience.wav`, `maps-old/`, legacy thumbnails, `shadow_duel_v1/v2.npz`) and apply quality-preserving web-build exclusions to `packaging/ninja-game.spec`
- [x] Consolidate release notes into `docs/release-notes/`, untrack personal `.vscode/settings.json` (added `.vscode/` to `.gitignore`), and remove dead legacy v1 modules (`button.py`, `genericMenu.py`, `inputManager.py`)
- [x] Clean up stale migration comments and outdated docstrings in `app.py` (`_dispatch_state_transitions()` extracted) and core modules (`Issue N` references)
- [x] Split monolithic `scripts/state_manager.py` (4,189 lines) into `scripts/states/`, enable `mypy` `check_untyped_defs = true`, and tighten `ruff` rules

## Profiling Tools
- `py-spy` for gameplay frames (external sampling, zero instrumentation overhead): `sudo py-spy record -o profile.svg --subprocesses -- python -m tools.bench`
- `tools.bench --profile` (`cProfile`): best for call counts (adds per-call overhead on hot loops)
- macOS Instruments Time Profiler for hotspots inside `pygame-ce`/SDL
- LIKWID on Linux for `scripts/batch_sim.py` scaling (`likwid-topology`/`likwid-pin`, `likwid-perfctr`)
