# Backlog

Open work, ordered by return on investment: how much an item gives players and how far it lifts the game towards a professional release, against its effort. Finished items are in [backlog-done.md](backlog-done.md).

**Value** and **Effort** are estimates (S: up to a day, M: a few days, L: a week or more). Take the next item from the top; an item that is done moves to `backlog-done.md`.

## Next Up

| # | Item | Value | Effort | Why now |
| --- | --- | --- | --- | --- |
| 1 | Real network test in CI | High | S | A crash for every online player passed all tests |
| 2 | Crash reports | High | S | Players' crashes are invisible today |
| 3 | First ten minutes | High | S-M | Decides whether a new player stays; every later level depends on it |
| 4 | Signed downloads | High | S + yearly cost | The first thing a new player sees is a security warning |
| 5 | Boss fights at the chapter finales | High | L | The biggest missing piece of a complete platformer |
| 6 | One consistent look | High | L | Decides how professional screenshots and the store page look |
| 7 | Touch controls in the browser | Medium-high | M | Phone visitors cannot play at all |
| 8 | Steam page | High | M + fee | The step from a hobby project to a commercial-grade release; after 3-6 |

### 1. Real network test in CI
`tools/mp_e2e.py` plays a server and two clients as real processes, but CI does not run it. The crash of #195 (integer pairs came back as floats, fixed in #198) got through because the test client skipped the wire codec.
- Run a short `mp_e2e.py` session in CI, on a level with crumbling blocks and with a player stepping on one
- **World state that differs between players**: look for more state that each client simulates only for itself, as crumbling blocks and parried bullets were, and add each to that test
- Done when CI fails with the fix of #198 taken out

### 2. Crash reports
Started from Explorer, the Windows app writes to `logs/game.log`, which the next start overwrites (`packaging/desktop_main.py`), so the trace of a crash is gone once the player tries again.
- Keep the last crashes in files of their own, with version, system and level
- After a crash, offer "Report" at the next start: a prefilled GitHub issue that the player sees and sends; nothing is sent by itself
- Done when a forced crash in the packaged Windows and Mac apps leads to a readable report

### 3. First ten minutes
- Watch about five people who do not know the game play levels 0, 41 and 1-3 without help; note where they stop, die or ask. The death log (`data/deaths/`) helps on the desktop, the browser build has none
- Fix the three biggest obstacles found
- Ease the levels where testers get stuck, starting with the early ones. Levels still unlock only by clearing the one before: opening the next level after several game overs was considered and rejected
- Root Caves and Deep Labyrinth (levels 9-10) are re-cast; read the death log again after some play. Deep Labyrinth is still the harder of the two
- Done when most new testers finish level 3 without help

### 4. Signed downloads
Mac players must open System Settings to start the game and Windows shows SmartScreen.
- Mac: Apple Developer Program, sign and notarize in `desktop-build.yml`
- Windows: a certificate builds reputation over time but does not remove the warning at once. Microsoft's Artifact Signing takes individuals only from the USA and Canada, so a private person in the EU needs an OV certificate ([Microsoft's comparison](https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options)). Start with the Mac
- **Desktop updater on real Windows PCs**: the updater (`docs/architecture.md`, section 18) is tested on macOS and on a Windows server in CI. Not yet seen: what SmartScreen, Smart App Control and virus scanners say to a swapped app, and whether the restarted window comes to the front. Check it with the next release
- Done when a downloaded Mac build opens with a double-click

### 5. Boss fights at the chapter finales
The finales are long levels without a boss.
- One scripted boss as a trial, in one finale: clear attack patterns, a health bar, its own music and a reward. The scripted fighters of the Shadow Duel (`scripts/duel/bots.py`) are a starting point
- Then one per chapter, if the trial is fun; RL-trained bosses later
- Done when the trial boss is beaten by testers and asked for again

### 6. One consistent look
- Unify the pixel-art style of the remaining legacy sprites and tiles
- Richer colours and contrast, sharp scaling without blur, fewer hitches
- Moving platforms with a Japanese ninja look
- Go through the campaign level by level with fresh screenshots, first the levels a new player sees
- Done when no legacy sprite is left and the store screenshots are retaken

### 7. Touch controls in the browser
On-screen stick and buttons for phones and tablets; today the browser build needs a keyboard or gamepad.
- Measure the browser build on slower hardware first (`?latency` probe, `docs/experiments/web-input-latency.md`): a mid-range Windows laptop, a phone, Firefox, Safari, a 120 Hz display
- If it misses 60 FPS: a quality step without foliage, motes and glows (13-32 % of the GPU frame, `docs/experiments/python-overhead.md`, round 2 #9)
- Done when levels 0-3 can be finished on a phone

### 8. Steam page
A page collects wishlists long before a release. Steam charges a fee per game ([Steamworks](https://partner.steamgames.com/doc/gettingstarted/appfee)). Needs items 3-6 and a decision on price and scope first.

## Later

### Players
- **Item Blocks for every player**: online, a Mystery Item Block opens once per round for everybody and only its opener gets a drop (`PlayerItemBlocks` in `scripts/item_blocks.py`). Let every player open each block once, with a drop from their own Armory
- **Languages**: only English exists; `data/strings.json` and `scripts/localization.py` are ready for more. Add German and a language option
- **Faster and smoother online play**: find and fix what still feels laggy on real links (prediction errors, snaps, view age), measured with `tools/mp_netbench.py`
- **Rework the online Shadow Duel**: settle the scope at the start
- **World map** for level selection (Super Mario Bros style)
- **Menu**: group the modes (Solo / Online / Shadow Duel) and show the equipped gear
- Swimming: head-first dive animation, dedicated dive input, gradual breath recharge
- More moves to learn (basic roll and air flip are done)
- Night sky level: vary times of day, not only biomes
- More foliage layers in front of and behind the player
- Expand the campaign to 50+ levels (currently 42)
- Online multiplayer in the browser build (browsers cannot open the UDP connections it uses)
- A small invitation to star the repository or leave a review, only after a success

### Levels and tools
- **Faster, time-aware route planner**: `tools/worlds/planner.py` and `route.py` take one to several minutes per level and need special searches for shafts and flames. Rework them and let them plan for flame phases and crumbling blocks instead of rejecting routes only in `hazard_check`
- Difficulty model (`tools/worlds/assess`): add an exposure term for enemies and bullets alongside `tools.worlds.check --combat`
- Re-cast hand-placed finale enemies by kind (`Level.enemy(x, y, "turret")`, etc.)
- Record human replays for hand levels 8-10
- Raise the skill ceiling on water levels and improve human-input coverage in level evaluation
- Editor: usage documentation (`editor.py`), route planner from inside the editor, map hot reload

### Performance and code
- **GPU benchmark mode**: `tools/bench` measures only the software fallback, never the SDL2 GPU renderer. Play the sessions in a real window, with GPU metrics in `BENCHMARKS.md` and the dashboard. Build it before the 2x art below
- **Web benchmark history**: a repeatable browser capture in `docs/benchmarks/dashboard.html`, next to the desktop numbers
- Software renderer (`NINJA_GPU=0`): composing open worlds at game resolution, as the web build does, would make the sky frame 38 % faster (2.7 -> 1.65 ms on an M1), but clouds, parallax and camera move in whole game pixels (`docs/experiments/python-overhead.md`, "Software renderer")
- Load settings deterministically from memory (remaining singleton and file-IO assumptions)
- Consolidate UI rendering helpers across `scripts/ui.py`, `scripts/menu_theme.py` and `scripts/hud.py`
- Split `scripts/multiplayer_state.py` and `scripts/background_arch.py`; narrow broad `except Exception` handlers in `scripts/audio_service.py`
- Update the development tools `black` and `pytest`, which have known vulnerabilities (`pip-audit -r requirements-ci.txt`); players are not affected
- Shrink the git history (large old WAV and trailer files) if clone size becomes an issue
- Profiling panel in the game

## Open Experiments
- **2x pixel-density art (to be continued)**: The world drawn at twice the pixel density (e.g. the 14x18 ninja at 28x36, 16x16 tiles at 32x32, same size on screen) with machine-made 2x twins of all art, behind `NINJA_HD=1`. Spike, frame-time measurements and screenshots on branch `chore/hd-art-spike` (`docs/experiments/hd-art-spike.md`; the branch is not on GitHub yet, push it first): about 2x today's frame time (close camera 4.8–6.1 ms p50, under 9 ms p99 on an M1), finer stone, grass, characters and smooth light. Next steps:
	- Measure the web build's frame time at 2x
	- Hand-drawn 2x art file by file via `data/images_hd/`, starting with the player and one world's tiles
	- Make twins at build time instead of in the menu preload
	- Cut the remaining per-pixel cost (silhouette outline pass, render chunk builds when the camera reaches a new row)

## Profiling Tools
- `py-spy` for gameplay frames (external sampling, zero instrumentation overhead): `sudo py-spy record -o profile.svg --subprocesses -- python -m tools.bench`
- `tools.bench --profile` (`cProfile`): best for call counts (adds per-call overhead on hot loops)
- macOS Instruments Time Profiler for hotspots inside `pygame-ce`/SDL
- `experiments/python_overhead/probe.py`: frame time, CPU time, GPU wait and exclusive ms/frame per system (`--trace`) on the software or GPU renderer (`--mode gpu`); `taskpolicy -b` in front runs it on the efficiency cores, as a weaker CPU
- LIKWID on Linux for `scripts/batch_sim.py` scaling (`likwid-topology`/`likwid-pin`, `likwid-perfctr`)
