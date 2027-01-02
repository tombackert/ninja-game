# Backlog

Open work, ordered by return on investment: how much an item gives players and how far it lifts the game towards a professional release, against its effort. Finished items are in [backlog-done.md](backlog-done.md).

**Value** and **Effort** are estimates (S: up to a day, M: a few days, L: a week or more). Take the next item from the top; an item that is done moves to `backlog-done.md`.

## Next Up

| # | Item | Value | Effort | Why now |
| --- | --- | --- | --- | --- |
| 1 | First ten minutes | High | S-M | Decides whether a new player stays; every later level depends on it |
| 2 | Signed downloads | High | S + yearly cost | The first thing a new player sees is a security warning |
| 3 | Boss fights at the chapter finales | High | L | The biggest missing piece of a complete platformer |
| 4 | One consistent look | High | L | Decides how professional screenshots and the store page look |
| 5 | Steam page | High | M + fee | The step from a hobby project to a commercial-grade release; after 1-4 |

### 1. First ten minutes
- Watch about five people who do not know the game play levels 0, 41 and 1-3 without help; note where they stop, die or ask. The death log (`data/deaths/`) helps on the desktop, the browser build has none
- Fix the three biggest obstacles found
- Ease the levels where testers get stuck, starting with the early ones. Levels still unlock only by clearing the one before: opening the next level after several game overs was considered and rejected
- Take the climbing tower above the checkpoint out of 1-8 (Cloud Gardens): too complex that early, use it in a later world
- Root Caves and Deep Labyrinth (levels 9-10) are re-cast; read the death log again after some play. Deep Labyrinth is still the harder of the two
- Done when most new testers finish level 3 without help

### 2. Signed downloads
Mac players must open System Settings to start the game and Windows shows SmartScreen.
- Mac: Apple Developer Program, sign and notarize in `desktop-build.yml`
- Windows: a certificate builds reputation over time but does not remove the warning at once. Microsoft's Artifact Signing takes individuals only from the USA and Canada, so a private person in the EU needs an OV certificate ([Microsoft's comparison](https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options)). Start with the Mac
- **Desktop updater on real Windows PCs**: the updater (`docs/architecture.md`, section 18) is tested on macOS and on a Windows server in CI. Not yet seen: what SmartScreen, Smart App Control and virus scanners say to a swapped app, and whether the restarted window comes to the front. Check it with the next release
- Done when a downloaded Mac build opens with a double-click

### 3. Boss fights at the chapter finales
Seven bosses stand, one at the end of every chapter: the Gatekeeper at the end of chapter 1, level 42 (`scripts/boss.py`), the Stonebound at the end of chapter 2, level 44 (`scripts/guardians/stone.py`), the Ember Keeper at the end of chapter 3, level 45 (`scripts/guardians/ember.py`), the Tidebound at the end of chapter 4, level 46 (`scripts/guardians/tide.py`), the Stone King at the end of chapter 5, level 47 (`scripts/guardians/king.py`), the Lamplighter at the end of chapter 6, level 48 (`scripts/guardians/lamp.py`), and the Red Shadow at the end of chapter 7, level 43 (`scripts/guardians/shadow.py`). An eighth waits for the jungle to get a chapter: the Temple Serpent in the draft `serpent` (`scripts/guardians/serpent.py`). A trained net picks the next attack of all but the first (`docs/experiments/rl-boss.md`).
- Let testers play them: how many tries, what kills them (`boss`, `shockwave`, `deep_warden`, `rock_warden`, `crystal`, `fire_warden`, `hammer`, `flame`, `tide_warden`, `claw`, `bubble`, `anchor`, `breaker`, `fist`, `hand`, `crown`, `lamp_warden`, `light`, `staff`, `lantern`, `serpent_warden`, `tail`, `venom` and `coil` in the death log), whether the hints are enough. Tune their `PHASES`
- No boss ends the story: the road stays open after the last world (`docs/story.md`)
- Online they are left out (`list_online_levels`); the server would have to run them
- Done when the bosses are beaten by testers and asked for again

### 4. One consistent look
- Richer colours and contrast, sharp scaling without blur, fewer hitches
- Moving platforms with a Japanese ninja look
- Go through the campaign level by level with fresh screenshots, first the levels a new player sees
- Done when no legacy sprite is left and the store screenshots are retaken

### 5. Steam page
A page collects wishlists long before a release. Steam charges a fee per game ([Steamworks](https://partner.steamgames.com/doc/gettingstarted/appfee)). Needs items 1-4 and a decision on price and scope first.

## Later

### Players
- **Item Blocks for every player**: online, a Mystery Item Block opens once per round for everybody and only its opener gets a drop (`PlayerItemBlocks` in `scripts/item_blocks.py`). Let every player open each block once, with a drop from their own Armory
- **Languages**: only English exists; `data/strings.json` and `scripts/localization.py` are ready for more. Add German and a language option
- **Faster and smoother online play**: find and fix what still feels laggy on real links (prediction errors, snaps, view age), measured with `tools/mp_netbench.py`
- **Rework the online Shadow Duel**: settle the scope at the start
- **World map** for level selection (Super Mario Bros style), drawn as the Dragon Road
- **Menu**: group the modes (Solo / Online / Shadow Duel) and show the equipped gear
- Swimming: head-first dive animation, dedicated dive input, gradual breath recharge
- More moves to learn (basic roll and air flip are done)
- Night sky level: vary times of day, not only biomes
- More foliage layers in front of and behind the player
- Expand the campaign to 50+ levels (currently 43)
- Online multiplayer in the browser build (browsers cannot open the UDP connections it uses)
- A small invitation to star the repository or leave a review, only after a success

### Levels and tools
- **Faster, time-aware route planner**: a new route takes `tools/worlds/planner.py` and `route.py` one to several minutes (after a change only its part is planned again) and needs special searches for shafts and flames. Rework them and let them plan for flame phases and crumbling blocks instead of rejecting routes only in `hazard_check`
- Difficulty model (`tools/worlds/assess`): add an exposure term for enemies and bullets alongside `tools.worlds.check --combat`
- Re-cast hand-placed finale enemies by kind (`Level.enemy(x, y, "turret")`, etc.)
- Record human replays for levels 8-10
- Raise the skill ceiling on water levels and improve human-input coverage in level evaluation

### Performance and code
- **The browser build on real devices**: phones can play since the touch controls, and an iPhone runs it smoothly. Measure (`?latency` probe, `docs/experiments/web-input-latency.md`) on an Android phone, a mid-range Windows laptop, Firefox and a 120 Hz display. If it misses 60 FPS: a quality step without foliage, motes and glows (13-32 % of the GPU frame, `docs/experiments/python-overhead.md`, round 2 #9), or HD graphics off by default there
- Software renderer (`NINJA_GPU=0`): composing open worlds at game resolution, as the web build does, would make the sky frame 38 % faster (2.7 -> 1.65 ms on an M1), but clouds, parallax and camera move in whole game pixels (`docs/experiments/python-overhead.md`, "Software renderer")
- Load settings deterministically from memory (remaining singleton and file-IO assumptions)
- Consolidate UI rendering helpers across `scripts/ui.py`, `scripts/menu_theme.py` and `scripts/hud.py`
- Split `scripts/multiplayer_state.py`; narrow broad `except Exception` handlers in `scripts/audio_service.py`
- Update the development tools `black` and `pytest`, which have known vulnerabilities (`pip-audit -r requirements-ci.txt`); players are not affected
- Shrink the git history (large old WAV and trailer files) if clone size becomes an issue
- Profiling panel in the game

## Open Experiments
- All world art and all three Shadow Duel arenas now ship at true 2x pixel density (`docs/experiments/hd-graphics.md`).

## Profiling Tools
- `py-spy` for gameplay frames (external sampling, zero instrumentation overhead): `sudo py-spy record -o profile.svg --subprocesses -- python -m tools.bench`
- `tools.bench --profile` (`cProfile`): best for call counts (adds per-call overhead on hot loops)
- macOS Instruments Time Profiler for hotspots inside `pygame-ce`/SDL
- `experiments/python_overhead/probe.py`: frame time, CPU time, GPU wait and exclusive ms/frame per system (`--trace`) on the software or GPU renderer (`--mode gpu`); `taskpolicy -b` in front runs it on the efficiency cores, as a weaker CPU
- LIKWID on Linux for `scripts/batch_sim.py` scaling (`likwid-topology`/`likwid-pin`, `likwid-perfctr`)
