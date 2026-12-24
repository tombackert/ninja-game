# Route Planning & Combat RL Guide

Practical reference for using the accelerated route planner (`tools/worlds`), the combat RL stack (`tools/rl`), the shipped multi-stretch generalist policy (`data/models/route_combat_generalist.npz`), and `tools.worlds.check --combat`.

---

## How the Pieces Fit Together

1. **Static Route Planner (`tools/worlds/physics.py`, `planner.py`, `route.py`)**
   Plans a frame-exact route through a level's waypoints without enemies (`tools/worlds/plans/<id>.json`). Uses cached terrain neighbor rects/lethal grids and single-pass multi-frame trajectory simulation.
2. **Recovery Guide (`tools/rl/guide.py`, cached in `tools/rl/cache/`)**
   Pre-plans recovery paths around a stretch's route (and flame-jet beats) so the agent can dodge, attack, or wait and rejoin the route without calling the planner mid-episode. Saved as JSON plus an auto-validated `.pkl` sidecar for instant reloads.
3. **Combat Environment (`tools/rl/segment_env.py`)**
   Runs live enemies under human limits (`reaction_delay=12` / 200 ms, `action_repeat=4` / 15 Hz decisions, no gear/weapon, no wall jump during a dash). Exposes 12 raw moves plus `route_action` (which follows the route/guide and runs synced lookahead dodging/attacking for all 6 enemy kinds).
4. **Multi-Stretch Generalist PPO (`tools/rl/ppo.py`)**
   Trains a decoupled `LayerNorm + SiLU` Actor-Critic MLP across many stretches simultaneously using shared-`Game` pure-NumPy rollout workers, critic warmup, adaptive stretch weighting, and route-anchor regularization (`--route-anchor`).
5. **Pure-NumPy `.npz` Runtime (`tools/rl/policy_np.py`)**
   Exports `.pt` checkpoints to actor-only `.npz` files that load in ~12 ms and run in **0.12 ms/step with zero PyTorch import**. Used by `eval`, `eval-multi`, `watch`, and `tools.worlds.check --combat`.

---

## Common Workflows

> **Headless tip:** Prefix CLI commands with `SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy` when running without a window.

### 1. Check a Level's Combat Difficulty (`tools.worlds.check`)
Automatically finds disjoint high-enemy stretches along the planned route and evaluates them with `data/models/route_combat_generalist.npz` (no PyTorch required):

```bash
# Full check + combat pass rate & estimated extra enemy deaths
python3 -m tools.worlds.check 11 --combat

# Fast iteration (skip shortcut probes, 20 episodes per combat stretch)
python3 -m tools.worlds.check 11 --no-shortcuts --combat --combat-episodes 20

# Use a custom policy (.npz or .pt)
python3 -m tools.worlds.check 11 --no-shortcuts --combat --combat-model path/to/model.npz
```

Output adds a `combat` line to the summary and a `"combat"` object to `out/check/<id>/report.json`:

```text
combat     OK   4 stretches (24 enemies): policy 88% pass (blind 14%), est +0.7 deaths, hardest 9-11 (75%) (12 s)
```

> `combat_profile()` automatically uses any cached guide already in `tools/rl/cache/` without triggering slow guide builds on uncached stretches.

### 2. Inspect Enemy Hotspots on a Level

```bash
python3 -m tools.rl threats 11
```

Prints every planned route segment, its frame count, and how many enemies sit near it — useful for choosing `(level, start, span)` stretches manually.

### 3. Evaluate a Policy (Single Stretch or Multi-Stretch)

```bash
# Evaluate the shipped generalist across all 14 benchmark stretches (10 train + 4 unseen) in parallel
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl eval-multi \
  --model data/models/route_combat_generalist.npz --episodes 100 --jobs 8

# Deterministic (argmax) evaluation on specific stretches (format: level/start[/span])
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl eval-multi \
  --model data/models/route_combat_generalist.npz --greedy --jobs 4 12/1/3 20/22/3

# Detailed single-stretch evaluation with per-waypoint breakdown
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl eval 17 10 --span 3 \
  --model data/models/route_combat_generalist.npz --per-start 20
```

### 4. Watch Live or Render a Showcase Video

```bash
# Live game window (shows blind route vs. policy side-by-side)
python3 -m tools.rl.watch 20 22 --span 3 --model data/models/route_combat_generalist.npz

# Headless MP4 clip (requires ffmpeg; keep videos under out/ which is gitignored)
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl.watch 11 9 --span 3 \
  --model data/models/route_combat_generalist.npz --seeds 3 --route-seeds 1 --video out/clip.mp4
```

### 5. Fast Warm-Start Fine-Tuning on a New Hard Stretch
Instead of training from scratch, initialize from `generalist` and optionally build a 1-round `--fast-guide`:

```bash
# ~45-60s warm-start fine-tune on a hard stretch
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl train 11 36 --span 3 \
  --init-model generalist --fast-guide --steps 200000

# Zero-guide experiment (0s guide build, pure RL + raw route following)
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl train 17 10 --span 3 \
  --no-guide --steps 400000
```

### 6. Retrain & Export the Multi-Stretch Generalist
Do this after major enemy AI, physics, or observation changes:

```bash
# 1. Train across the default 10-stretch combat suite (COMBAT_STRETCHES in tools/rl/__main__.py)
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl train-multi \
  --out generalist --steps 900000 --envs 8 --hidden 384 --route-anchor 0.04

# Or warm-start an existing generalist on updated gameplay/lookahead (~3 min)
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl train-multi \
  --out generalist --init-model generalist --steps 400000 --envs 8 --hidden 384 --route-anchor 0.04

# 2. Export to pure-NumPy .npz (updates data/models/route_combat_generalist.npz)
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl export generalist

# 3. Verify across all 14 seen + unseen stretches
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl eval-multi \
  --model data/models/route_combat_generalist.npz --episodes 100 --jobs 8
```

---

## Key Flags & Python API

| Flag / Option | Where | Effect |
|---|---|---|
| `--model <name\|path>` | `eval`, `eval-multi`, `watch`, `check --combat-model` | Accepts `.npz` (zero PyTorch) or `.pt`; bare names resolve under `tools/rl/models/`. |
| `--greedy` | `eval`, `eval-multi`, `watch` | Argmax action instead of sampling (usually steadier on unseen stretches). |
| `--fast-guide` | `train`, `eval` | Builds uncached guides with 1 refinement + 1 enemy round and `max_expand <= 500`. |
| `--no-guide` | `train`, `train-multi`, `eval`, `eval-multi`, `watch` | Skips guide build/load completely (0 s setup; `route_action` follows route without lookahead dodging). |
| `--init-model <name\|path>` | `train`, `train-multi` | Warm-starts policy weights from an existing `.pt` checkpoint. |
| `--route-anchor <float>` | `train-multi` | Small NLL anchor toward `ROUTE` (default `0.04`); prevents spurious overrides on unseen terrain while letting PPO override whenever survival improves. |
| `--jobs <N>` | `eval-multi` | Parallel stretch evaluation via spawned worker pool with pinned single-thread BLAS. |

Direct Python usage without PyTorch:

```python
from tools.rl.evaluate import combat_profile
from tools.rl.policy_np import DEFAULT_GENERALIST_NPZ, NumpySegmentPolicy

policy = NumpySegmentPolicy.load(DEFAULT_GENERALIST_NPZ)  # ~12 ms, no torch import
action = policy.act(obs, greedy=True)                     # ~0.12 ms

report = combat_profile(level=11, episodes=20, greedy=True)
print(report["pass_rate"], report["est_deaths"], report["stretches"])
```

---

## Files, Models & Caches

| Path | Git Status | Purpose |
|---|---|---|
| `data/models/route_combat_generalist.npz` | **Tracked** | Shipped pure-NumPy multi-stretch combat policy (`~1.9 MB`, `obs=1015`, `act=13`). |
| `tools/rl/models/*.pt` | Ignored | Local PyTorch training checkpoints (`generalist.pt`, `<lv>_<start>_<span>.pt`). |
| `tools/rl/cache/<lv>_<start>_<span>.json` | Ignored | Cached stretch route without wall jumps during a dash (auto-invalidated by level map/plan hash). |
| `tools/rl/cache/*_guide.json` + `.pkl` | Ignored | Cached recovery guide + fast pickle sidecar (keyed by hash, `guide.VERSION`, `mtime_ns`, size). |
| `out/check/<id>/report.json` | Ignored | Full `tools.worlds.check` output including `"combat"` when `--combat` is set. |

---

## Reference Benchmarks (Apple M1, commit `73db1f6`)

### Route Planner & Guide Speed

| Workload | Before | Now | Notes |
|---|---:|---:|---|
| Level 11 `plan_route` | 36.3 s | **11.5 s** | 3.2× faster, bit-for-bit identical (`174,395` nodes, `4,039` frames) |
| Level 27 `plan_route` | 108.0 s | **21.1 s** | 5.1× faster, bit-for-bit identical (`289,693` nodes, `4,533` frames) |
| Guide build `14/31/3` | 286.0 s | **46.4 s** | 6.2× faster (`MISS_EXPAND=700` + spatial index + cached `FieldGoal`) |
| `SegmentEnv` step (`20/0`, 1 core) | 426 /s | **1,454 /s** | 3.4× faster (`2,265 /s` raw actions); headless sim + direct obs buffers |
| `.npz` inference (`hidden=384`) | — | **0.120 ms** | ~11.7 ms load time, 0 PyTorch import |

### Shipped Generalist (`data/models/route_combat_generalist.npz`, 100 unseen eval seeds/stretch)

| Split | Blind Route | `route_action` | Generalist (`.npz`) | Planner Handoff |
|---|---:|---:|---:|---:|
| **10 Train Stretches** (`11/9`, `11/22`, `11/36`, `12/13`, `12/22`, `14/31`, `15/19`, `17/10`, `18/20`, `20/0`) | 10.7% | 85.6% | **80.2%** (6/10 at 98–100%) | **100%** |
| **4 Unseen Held-Out Stretches** (`12/1`, `17/18`, `19/24`, `20/22`) | 13.8% | 93.0% | **90.2%** (`17/18` 94%, `19/24` 100%, `20/22` 96%) | **100%** |

---

## Practical Notes & Maintenance

- **Keep lookahead synced with enemy AI:** If you change enemy shooting, telegraph timers, jump turnarounds, or bullet spawn offsets in `scripts/ai/behaviors.py` or `scripts/entities.py`, update `_expected_shots`, `_Hopper`, `_Chaser`, and `_targets` in `tools/rl/segment_env.py` (covered by `tests/test_rl_segment_env.py`).
- **Don't lower `TRIES[0]` (`plain w5`) below `20000` in `tools/worlds/route.py`:** Lower caps (e.g. `4000`–`12000`) push medium-hard segments into `field w5` / `field w2` fallbacks and increase wall time on levels like Level 11.
- **When to use `--no-guide` vs `--fast-guide`:** Use `--combat` (cached guides where present, unguided otherwise) for instant level checks; use `--fast-guide` when you want full lookahead dodging on a brand-new stretch without waiting for 3 refinement rounds.
- **Test command after any change:**
  ```bash
  pytest tests/test_worlds_planner.py tests/test_worlds_cache.py tests/test_rl_segment_env.py -q
  ```
