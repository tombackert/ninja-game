<div align="center">

<img src="docs/media/logo.png" width="230" alt="Ninja Game">

<p><strong>Fast pixel-art platformer in pure Python.</strong></p>

<p><a href="https://tombackert.itch.io/ninja-game"><img src="https://img.shields.io/badge/%E2%96%B6%20Play%20in%20Browser-d96b41?style=for-the-badge" alt="Play in Browser on itch.io"></a>&nbsp;&nbsp;<a href="https://github.com/tombackert/ninja-game/releases/latest/download/NinjaGame-windows.zip"><img src="https://img.shields.io/badge/%E2%86%93%20Windows-2d3345?style=for-the-badge" alt="Download Windows"></a>&nbsp;&nbsp;<a href="https://github.com/tombackert/ninja-game/releases/latest/download/NinjaGame-mac-arm64.zip"><img src="https://img.shields.io/badge/%E2%86%93%20macOS%20Apple%20Silicon-2d3345?style=for-the-badge" alt="Download macOS Apple Silicon"></a>&nbsp;&nbsp;<a href="https://github.com/tombackert/ninja-game/releases/latest/download/NinjaGame-mac-intel.zip"><img src="https://img.shields.io/badge/%E2%86%93%20macOS%20Intel-2d3345?style=for-the-badge" alt="Download macOS Intel"></a></p>

<img src="docs/media/teaser.webp" width="100%" alt="Ninja Game gameplay teaser">

<p><a href="https://tombackert.github.io/ninja-game/"><img src="https://img.shields.io/github/v/release/tombackert/ninja-game?style=flat-square&color=d96b41&labelColor=2d3345" alt="Release"></a>&nbsp;<img src="https://img.shields.io/badge/python-3.10+-2d3345?style=flat-square&labelColor=1b182b" alt="Python 3.10+">&nbsp;<a href="https://github.com/tombackert/ninja-game/actions"><img src="https://img.shields.io/github/actions/workflow/status/tombackert/ninja-game/ci.yml?style=flat-square&label=CI&labelColor=1b182b" alt="CI"></a>&nbsp;<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2d3345?style=flat-square&labelColor=1b182b" alt="MIT License"></a></p>

<p><sub><a href="#play">Play</a> · <a href="#features">Features</a> · <a href="#performance--tech">Performance</a> · <a href="#controls">Controls</a> · <a href="#more">More</a> · <a href="docs/media/trailer.mp4">Full Trailer</a> · <a href="https://tombackert.github.io/ninja-game/">Changelog</a></sub></p>

</div>

## Play

**Windows & macOS:** Download above, unzip, and launch. No Python required.

<details>
<summary>First-launch OS warning (unsigned indie build) &amp; save paths</summary>

- **macOS:** Open app → **Done** → **System Settings → Privacy & Security → Open Anyway**.
- **Windows:** SmartScreen → **More info → Run anyway**. Keep the extracted folder together.
- **Saves:** `~/Library/Application Support/Ninja Game/data` (Mac) · `%APPDATA%\Ninja Game\data` (Windows).

</details>

**Linux / Source (Python 3.10+):**

```bash
git clone https://github.com/tombackert/ninja-game.git && cd ninja-game
pip install -e .
ninja-game
```

## Features

<p><img src="https://img.shields.io/badge/levels-43-d96b41?style=flat-square&labelColor=2d3345" alt="43 Levels">&nbsp;<img src="https://img.shields.io/badge/worlds-7-2d3345?style=flat-square&labelColor=1b182b" alt="7 Worlds">&nbsp;<img src="https://img.shields.io/badge/modes-Campaign%20%7C%20Duel%20%7C%20Online-2d3345?style=flat-square&labelColor=1b182b" alt="Modes"></p>

<table>
  <tr>
    <td width="50%" valign="top"><strong>Campaign</strong><br>A stolen scroll, a first boss, and a road through sky islands, caves, desert, Mars and deep sea (<a href="docs/campaign.md">overview</a>).</td>
    <td width="50%" valign="top"><strong>Shadow Duel (1v1)</strong><br>Katana, shuriken &amp; parries against trained neural policies or friends online.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><strong>Online &amp; LAN Multiplayer</strong><br>Race, Co-op and Shadow Duel straight from the menu.</td>
    <td width="50%" valign="top"><strong>Armory, Skins &amp; Ghosts</strong><br>Unlockable weapons, gear, skins and best-run ghost races.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><strong>Tight Movement</strong><br>Wall-jump, air-dash, grapple, swimming &amp; full controller support.</td>
    <td width="50%" valign="top"><strong>Level Editor &amp; Headless RL</strong><br>The editor every level is made in (<code>ninja-editor</code>), and a gym-style <code>TrainingEnv</code>.</td>
  </tr>
</table>

<p align="center"><img src="docs/media/levels.png" width="100%" alt="Level gallery across all worlds"></p>

## Performance & Tech

<p align="center"><a href="BENCHMARKS.md"><img src="https://img.shields.io/badge/frame_p50-3.1_ms-d96b41?style=flat-square&labelColor=2d3345" alt="3.05 ms frame p50"></a>&nbsp;<a href="BENCHMARKS.md"><img src="https://img.shields.io/badge/frame_p99-4.8_ms-d96b41?style=flat-square&labelColor=2d3345" alt="4.83 ms frame p99"></a>&nbsp;<a href="BENCHMARKS.md"><img src="https://img.shields.io/badge/water_p50-2.3_ms-2d3345?style=flat-square&labelColor=1b182b" alt="2.25 ms water frame p50"></a>&nbsp;<a href="BENCHMARKS.md"><img src="https://img.shields.io/badge/RL_env-53k_steps%2Fs-2d3345?style=flat-square&labelColor=1b182b" alt="53k steps/s"></a>&nbsp;<a href="docs/route-combat-rl.md"><img src="https://img.shields.io/badge/NumPy_inference-0.12_ms%2Fstep-2d3345?style=flat-square&labelColor=1b182b" alt="0.12 ms pure NumPy inference"></a>&nbsp;<a href="BENCHMARKS.md"><img src="https://img.shields.io/badge/respawn-0.8_ms-2d3345?style=flat-square&labelColor=1b182b" alt="0.80 ms respawn"></a></p>

- **Fast inference in pure NumPy (`0.12 ms/step`):** Trained PPO Shadow Duel & combat policies run from `.npz` weights with zero PyTorch dependency at runtime ([RL guide](docs/route-combat-rl.md)).
- **Single deterministic `step()`:** Drives 60 FPS play, ghost replays, UDP prediction, and `53k steps/s` headless RL ([architecture](docs/architecture.md)).
- **Zero-config online netcode:** Server-authoritative UDP with client-side prediction ([netcode](docs/multiplayer.md)).
- **Continuous benchmarks:** Per-commit frame-time, loading, and RL tracking in [BENCHMARKS.md](BENCHMARKS.md).

## Controls

Every action can be remapped in **Options → Controls**, for keyboard and mouse and for each kind of controller. The defaults:

| Action | Keyboard / Mouse | Controller (PS5 / Xbox / Switch) |
|--------|------------------|----------------------------------|
| Move / Roll | `A D` / `S` or Arrows | Left Stick / D-Pad |
| Jump / Wall-Jump / Swim | `W` / `↑` | `✕` / `A` *(Switch: right `A`)* |
| Dash | `Space` / Right Click | `○` / `B`, `L1` / `L2` / `R1` *(Xbox: `LB`/`LT`; Switch: `B`, `L`/`ZL`)* |
| Shoot / Katana | `X` / Left Click | `□` / `△`, `R2` *(Xbox: `X`/`Y`, `RB`/`RT`; Switch: `R`/`ZR`)* |
| Block / Shuriken *(Duel)* | `Shift` / `C` | `L1` (Block) / `△` or `R2` (Shuriken) |
| Start over | `R` | `Create` *(Xbox: `View`; Switch: `-`)* |
| Checkpoint | `P` | Touchpad *(PS5; choose a button for the others)* |
| Bubble *(Co-op)* | `B` | `R3` (press the right stick) |
| Pause / Perf HUD / Net HUD | `Esc` / `F1` / `F2` | `Options` / `+` (Pause) |

On phones and tablets the [browser version](https://tombackert.itch.io/ninja-game) shows a stick on the left (down rolls) and a button for every move on the right.

## More

<details>
<summary>Level editor (<code>ninja-editor</code>)</summary>

![The level editor](docs/media/editor/window.jpg)

Run `ninja-editor` (or `python editor.py 3`). Every level of the campaign is one map file, made and changed here: the editor draws it as the game does and plays it in place with `Return`. The guide: [docs/level-editor.md](docs/level-editor.md), and what makes a level good: [docs/level-design.md](docs/level-design.md).

</details>

<details>
<summary>Headless RL (<code>TrainingEnv</code> &amp; <code>tools.rl</code>)</summary>

```python
from scripts.training_env import TrainingEnv

env = TrainingEnv(seed=42, level_id=0)
obs = env.reset()
obs, reward, done, info = env.step(2)  # 0..7 discrete actions
```

- RLlib adapter: [examples/train_integration.py](examples/train_integration.py) · State reference: [docs/rl-env-state.md](docs/rl-env-state.md) · Combat RL: [docs/route-combat-rl.md](docs/route-combat-rl.md)

</details>

<details>
<summary>Dedicated server &amp; CLI</summary>

```bash
ninja-server --port 7777 --level 0                  # Race / Co-op
ninja-server --port 7777 --level 1 --mode duel      # Shadow Duel
ninja-game --multiplayer --host <ip> --port 7777 --name Tom
```

See [docs/multiplayer.md](docs/multiplayer.md) for server options and netcode details.

</details>

<details>
<summary>Development, tests &amp; benchmarks</summary>

```bash
pip install -e ".[dev]"                       # pytest, ruff, black, mypy
SDL_VIDEODRIVER=dummy pytest -q -n auto       # headless test suite
tools/ci.sh                                   # full CI pipeline locally
python -m tools.bench --quick                 # benchmark working tree (~15 s)
python tools/trailer.py --cut trailer         # render trailer / --cut teaser / --itch
```

</details>

<details>
<summary>Citation (BibTeX)</summary>

```bibtex
@software{backert2026ninjagame,
  author  = {Backert, Tom},
  title   = {Ninja Game: A Deterministic 2D Platformer with Modular AI},
  year    = {2026},
  url     = {https://github.com/tombackert/ninja-game},
  version = {3.7.8}
}
```

</details>

---

<p align="center">Enjoyed the game or the codebase? Leave a ⭐</p>

<p align="center"><sub>Inspired by <a href="https://www.youtube.com/@DaFluffyPotato">DaFluffyPotato</a> · Built with <a href="https://github.com/pygame-community/pygame-ce">pygame-ce</a> · <a href="https://tombackert.github.io/ninja-game/">Changelog</a> · <a href="LICENSE">MIT License</a></sub></p>
