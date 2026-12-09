# Backlog

## Issues
- Ganz langes wall sliden verursacht respawn (in cave level entdeckt)
- In web build ab und zu input lag (oder nur gefühlt). Untersuchen.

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
- Unify pixel-art style across all remaining legacy sprites and tiles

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
