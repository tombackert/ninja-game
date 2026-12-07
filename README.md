<div align="center">

<img src="docs/media/logo.png" width="230" alt="Ninja Game">

<p><strong>Fast pixel-art platformer in pure Python.</strong></p>

<p><a href="https://github.com/tombackert/ninja-game/releases/latest/download/NinjaGame-windows.zip"><img src="https://img.shields.io/badge/%E2%86%93%20Windows-d96b41?style=for-the-badge" alt="Download Windows"></a>&nbsp;&nbsp;<a href="https://github.com/tombackert/ninja-game/releases/latest/download/NinjaGame-mac-arm64.zip"><img src="https://img.shields.io/badge/%E2%86%93%20macOS%20Apple%20Silicon-d96b41?style=for-the-badge" alt="Download macOS Apple Silicon"></a>&nbsp;&nbsp;<a href="https://github.com/tombackert/ninja-game/releases/latest/download/NinjaGame-mac-intel.zip"><img src="https://img.shields.io/badge/%E2%86%93%20macOS%20Intel-d96b41?style=for-the-badge" alt="Download macOS Intel"></a>&nbsp;&nbsp;<a href="#play"><img src="https://img.shields.io/badge/Linux%20%2F%20Source-2d3345?style=for-the-badge" alt="Run from Source"></a></p>

<img src="docs/media/teaser.gif" width="100%" alt="Ninja Game gameplay teaser">

<p><a href="https://github.com/tombackert/ninja-game/releases/latest"><img src="https://img.shields.io/github/v/release/tombackert/ninja-game?style=flat-square&color=d96b41&labelColor=2d3345" alt="Release"></a>&nbsp;<img src="https://img.shields.io/badge/levels-42-2d3345?style=flat-square&labelColor=1b182b" alt="42 Levels">&nbsp;<img src="https://img.shields.io/badge/worlds-6-2d3345?style=flat-square&labelColor=1b182b" alt="6 Worlds">&nbsp;<img src="https://img.shields.io/badge/python-3.10+-2d3345?style=flat-square&labelColor=1b182b" alt="Python 3.10+">&nbsp;<a href="https://github.com/tombackert/ninja-game/actions"><img src="https://img.shields.io/github/actions/workflow/status/tombackert/ninja-game/ci.yml?style=flat-square&label=CI&labelColor=1b182b" alt="CI"></a>&nbsp;<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2d3345?style=flat-square&labelColor=1b182b" alt="MIT License"></a></p>

<p><sub><a href="#play">Install</a> · <a href="#highlights">Features</a> · <a href="#tech">Tech</a> · <a href="#multiplayer">Multiplayer</a> · <a href="#controls">Controls</a> · <a href="#more">Editor &amp; RL</a> · <a href="docs/media/trailer.mp4">Full 90s Trailer</a></sub></p>

</div>

## Play

**Windows & macOS:** Download above, unzip, and launch. No Python required.

<details>
<summary>First-launch OS warning (unsigned indie build) &amp; save paths</summary>

- **macOS:** Open app → click **Done** → **System Settings → Privacy & Security → Open Anyway**.
- **Windows:** SmartScreen → **More info → Run anyway**. Keep the extracted folder together.
- **Saves survive updates:** `~/Library/Application Support/Ninja Game/data` (Mac) or `%APPDATA%\Ninja Game\data` (Windows).

</details>

**Linux / Source (Python 3.10+):**

```bash
git clone https://github.com/tombackert/ninja-game.git && cd ninja-game
pip install -e .
ninja-game
```

## Highlights

<table>
  <tr>
    <td width="50%" valign="top"><strong>42 Levels, 6 Worlds</strong><br>Sky, caves, desert, Mars, coral sea, deep sea. Interactive tutorial (<a href="docs/campaign.md">campaign</a>).</td>
    <td width="50%" valign="top"><strong>Shadow Duel (1v1)</strong><br>Katana, shuriken &amp; parries in 3 arenas against trained RL bots or friends online.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><strong>Online &amp; LAN Multiplayer</strong><br>Host from the menu, join via friend code (<code>K7HM-2XRA</code>) or IP. Race, Co-op, Duel.</td>
    <td width="50%" valign="top"><strong>Tight Movement &amp; Controllers</strong><br>Double jump, wall-jump, dash-kill, roll, air flip, swimming. Switch, Xbox &amp; PS pads.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><strong>Armory, Skins &amp; Ghosts</strong><br>5 weapons, 5 upgradeable gear items, 8 skins, Mystery Blocks, best-run ghost races.</td>
    <td width="50%" valign="top"><strong>Level Editor &amp; Headless RL</strong><br>Map + route editor (<code>ninja-editor</code>) and deterministic gym-style <code>TrainingEnv</code>.</td>
  </tr>
</table>

<p align="center"><img src="docs/media/levels.png" width="100%" alt="Level gallery across all six worlds"></p>

## Tech

<p align="center"><a href="BENCHMARKS.md"><img src="https://img.shields.io/badge/frame_p50-3.4_ms-d96b41?style=flat-square&labelColor=2d3345" alt="3.4 ms frame p50"></a>&nbsp;<a href="BENCHMARKS.md"><img src="https://img.shields.io/badge/RL_env-53k_steps%2Fs-2d3345?style=flat-square&labelColor=1b182b" alt="53k steps/s"></a>&nbsp;<a href="docs/route-combat-rl.md"><img src="https://img.shields.io/badge/NumPy_RL-0.12_ms%2Fstep-2d3345?style=flat-square&labelColor=1b182b" alt="0.12 ms NumPy RL"></a>&nbsp;<a href="BENCHMARKS.md"><img src="https://img.shields.io/badge/startup-226_ms-2d3345?style=flat-square&labelColor=1b182b" alt="226 ms startup"></a></p>

- **Single deterministic `step()`** powers 60 FPS play, ghost replays, UDP prediction, and headless RL ([architecture](docs/architecture.md)).
- **Zero-PyTorch RL at runtime:** PPO Shadow Duel bots & combat playtester run as pure-NumPy `.npz` weights ([RL guide](docs/route-combat-rl.md)).
- **Zero-config online netcode:** Server-authoritative UDP with client-side prediction + Cloudflare Worker friend codes ([netcode](docs/multiplayer.md)).
- **Automated verification:** Physics-proven routes across all 42 levels + per-commit performance tracking ([BENCHMARKS.md](BENCHMARKS.md)).

## Multiplayer

1. Open **Menu → Multiplayer** to see your friend code (e.g. `K7HM-2XRA`).
2. **Host Game** (pick **Race**, **Co-op**, or **Shadow Duel**) or **Join Friend** / **Join by IP**.

<details>
<summary>Dedicated server &amp; CLI flags</summary>

```bash
ninja-server --port 7777 --level 0                  # Race / Co-op server
ninja-server --port 7777 --level 1 --mode duel      # Shadow Duel server
ninja-game --multiplayer --host <ip> --port 7777 --name Tom
```

Rules, Armory drops & `F2` network HUD: [docs/multiplayer.md](docs/multiplayer.md).

</details>

## Controls

Remappable in **Options → Controls**. Custom bindings carry over to controllers automatically.

| Action | Keyboard / Mouse | Controller |
|--------|------------------|------------|
| Move / Roll | `A D` / `S` or Arrow keys | Stick / D-Pad |
| Jump / Wall-Jump / Swim | `W` / `↑` | Right button |
| Dash | `Space` / Right Click | Bottom button, `L` / `ZL` / `SL` |
| Shoot / Katana | `X` / Left Click | Top / Left button, `R` / `ZR` / `SR` |
| Block / Shuriken *(Duel)* | `Shift` / `C` | |
| Checkpoint / Restart | `P` / `R` | `-` (Checkpoint) |
| Pause / Perf HUD / Net HUD | `Esc` / `F1` / `F2` | `+` (Pause) |

## More

<details>
<summary>Level editor (<code>ninja-editor</code>)</summary>

Run `ninja-editor` or `python editor.py 3`. Press `H` in the editor for the live keybind overlay.

| Mode | Key shortcuts |
|------|---------------|
| **Tiles** | Left/right drag paint/erase · Palette click pick · Wheel/`+`/`-` zoom · `0`/`1` fit/reset · `WASD`/middle drag pan · `G` grid · `M`/`[` `]` brush · `T` auto-tile · `Cmd+Z` undo · `Cmd+S` save |
| **Route (`R`)** | Drag new waypoint · `Q`/`E` select · `,`/`.` reorder · `F`/`U` ground/guide · `N` draft · `L` from replay · `P` save & plan |

</details>

<details>
<summary>AI &amp; RL environment (<code>TrainingEnv</code> &amp; <code>tools.rl</code>)</summary>

```python
# SDL_VIDEODRIVER=dummy python train.py
from scripts.training_env import TrainingEnv

env = TrainingEnv(seed=42, level_id=0)
obs = env.reset()
done = False
while not done:
    obs, reward, done, info = env.step(2)  # 0..7 discrete actions
```

- RLlib adapter: [examples/train_integration.py](examples/train_integration.py) · State reference: [docs/rl-env-state.md](docs/rl-env-state.md)
- Combat playtester (`numpy` + `torch` for training): `python -m tools.rl train 11 9 --span 3`, `python -m tools.rl.watch 11 9 --span 3`, `python -m tools.worlds.check 11 --combat` ([docs/route-combat-rl.md](docs/route-combat-rl.md))

</details>

<details>
<summary>Development, tests &amp; benchmarks</summary>

```bash
pip install -e ".[dev]"                       # pytest, ruff, black, mypy, pre-commit
SDL_VIDEODRIVER=dummy pytest -q -n auto       # headless test suite
tools/ci.sh                                   # exact GitHub Actions pipeline locally
python -m tools.bench --quick                 # benchmark working tree (~15 s)
python -m tools.worlds.build 14 --assess      # generate & verify procedural level
python tools/trailer.py                       # render trailer & media assets
```

CLI entry points after `pip install -e .`: `ninja-game`, `ninja-editor`, `ninja-server`. Run without installing: `pip install pygame-ce certifi numpy && python app.py`.

</details>

<details>
<summary>Citation (BibTeX)</summary>

```bibtex
@software{backert2025ninjagame,
  author  = {Backert, Tom},
  title   = {Ninja Game: A Deterministic 2D Platformer with Modular AI},
  year    = {2025},
  url     = {https://github.com/tombackert/ninja-game},
  version = {3.3.0}
}
```

</details>

## Feedback

Played it? [Leave quick feedback or a review](https://github.com/tombackert/ninja-game/issues/new?title=Player%20Feedback%3A%20), browse [open ideas](docs/backlog.md), or leave a ⭐ if you enjoyed the game or the codebase.

<sub>Inspired by <a href="https://www.youtube.com/@DaFluffyPotato">DaFluffyPotato</a> · Built with <a href="https://github.com/pygame-community/pygame-ce">pygame-ce</a> · <a href="LICENSE">MIT License</a></sub>
