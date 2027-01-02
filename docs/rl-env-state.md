# State of the RL Environments

Snapshot of Ninja Game's reinforcement learning stack as of `ebd8847` (measured on Apple M1 · macOS · Python 3.12.8 · pygame-ce 2.5.6).

## Summary

Headless simulation throughput jumped roughly **10×** compared to earlier builds (`~9,000` steps/s on `3a3fdb9` → `~91,800` steps/s in the suite benchmark on `a9aaf9e`), while in-memory level resets dropped to **0.09–1.08 ms** (down from ~17 ms on large maps). Simulation is no longer the primary bottleneck for RL training on this machine: for most workloads, throughput is now bounded by policy network forward/backward passes or inter-process communication rather than game physics.

---

## Available RL Environments

The codebase currently provides **three** specialized RL environments, all headless and deterministic:

| Environment | Module | Target Use Case | Observation Space | Action Space | Reward Modes |
|---|---|---|---|---|---|
| **`TrainingEnv`** (+ `VecTrainingEnv`) | `scripts/training_env.py`, `scripts/batch_sim.py` | General single-player campaign RL across all 43 levels | `dict` (legacy compact) or `vector` (**382-dim** `float32`: 14 self + 6 goal + 3×99 local 11×9 solid/hazard/water grids + 5×7 enemies + 5×6 projectiles) | `basic` (**8** actions) or `extended` (**12** actions incl. directional dash & roll), configurable `action_repeat` | `DEFAULT_CONFIG` (sparse/legacy) or `SHAPED_CONFIG` (dense monotonic goal-distance potential + checkpoints + time penalty) |
| **`SegmentEnv`** | `tools/rl/segment_env.py`, `tools/rl/ppo.py`, `tools/rl/guide.py` | Route-guided difficulty modeling & combat navigation under human limits | Flat float vector with `STACK=4` decision history (player, waypoint, route preview, flame-jet phase, local grid, enemies, projectiles, last moves) | **12** movement/jump/dash combos + optional `route_action` (planner/guide follower with lookahead dodge/attack) | Route progress, waypoint/goal bonus, life-loss & timeout penalties; failure-weighted `spread` start curriculum |
| **`DuelEnv`** | `scripts/duel/env.py`, `scripts/duel/sim.py`, `tools/rl/train_duel.py` | 1v1 Shadow Duel combat arena (playable in-game via pure-NumPy `.npz` policies) | **92-dim** `float32` (`OBS_DIM`), optional canonical left-right mirroring + Welford running normalization | **15** discrete actions (`N_ACTIONS`), configurable `action_repeat` (default 4) & `reaction_delay` | `REWARD_V1` / `REWARD_V2` (damage, KO, parry, clash, stomp, counter-hit, anti-jitter shaping) |

---

## Measured Throughput (Apple M1)

### 1. `TrainingEnv` (Single Process)

| Configuration | Env Steps / s | Sim Ticks / s | In-Memory Reset |
|---|---:|---:|---:|
| Suite benchmark sandbox (`L0`, `dict`, `fast_sim=True`, fresh `data/`, 0 enemies) | **84,000 – 92,000** | 84,000 – 92,000 | ~0.09 ms |
| Local `L0`, `dict`, `fast_sim=True` (with local equipped weapon/gear) | **37,720** | 37,720 | 0.09 ms |
| Local `L0`, `dict`, `fast_sim=False` (full `Game.step()` incl. cosmetics) | **29,977** | 29,977 | 0.09 ms |
| Full RL `L0`, `vector` (382-dim) + `shaped_rewards=True`, `action_repeat=1` | **24,023** | 24,023 | 0.10 ms |
| Full RL `L0`, `vector` (382-dim) + `shaped_rewards=True`, `action_repeat=4` | **13,747** | **54,987** | 0.10 ms |
| Heavy `L9` Cave (48 enemies), `vector` + `shaped`, `enemy_active_radius=480`, `repeat=1` | **8,666** | 8,666 | 1.08 ms |
| Heavy `L9` Cave (48 enemies), `vector` + `shaped`, `enemy_active_radius=480`, `repeat=4` | **3,422** | **13,690** | 1.05 ms |
| Heavy `L9` Cave (48 enemies), `vector` + `shaped`, `enemy_active_radius=None` (no culling) | **2,705** | 2,705 | 0.99 ms |

> **Why the benchmark reads ~90k while real RL reads 8.5k–24k single-core:**
> `tools/bench/session.py::training()` runs `TrainingEnv(seed=42, level_id=0)` in a clean sandbox (no player save/gear/ammo, 0 enemies on Level 0 (measured before its six enemies came in), `obs_mode="dict"`, `shaped_rewards=False`). Adding the 382-dim egocentric terrain/enemy vector, monotonic goal-distance shaping, and active enemies naturally adds work — yet even heavy 48-enemy levels run 3.2× faster with `enemy_active_radius=480` and reset in ~1 ms.

### 2. `VecTrainingEnv` (Multiprocessing Pipe Wrapper, `vector` + `shaped`, `repeat=1`)

| Setup | Aggregate Env-Steps / s | Scaling Note |
|---|---:|---|
| `L0` × 4 workers | **22,586** | Per-step Pipe IPC (~40 µs/step) masks single-step speedup on light levels |
| `L0` × 8 workers | **25,860** | IPC-bound at `action_repeat=1` |
| `L9` Cave × 4 workers | **14,932** | 1.7× over single process |
| `L9` Cave × 8 workers | **17,065** | 2.0× over single process |

### 3. `DuelEnv` & Runtime Policy Inference

| Benchmark | Throughput / Latency |
|---|---:|
| `DuelEnv` vs `TacticianBot` (1 process, `action_repeat=1`) | **22,732 steps/s** (22,732 ticks/s) |
| `DuelEnv` vs `TacticianBot` (1 process, `action_repeat=4`) | **14,252 steps/s** (**57,010 ticks/s**) |
| `NumpyDuelPolicy.sample()` (pure NumPy `.npz`, no PyTorch) | **0.103 ms / call** (~9,700 inferences/s) |

Shipped trained models in `data/models/`: `shadow_duel_apprentice.npz`, `shadow_duel_v3.npz` (dev-only generalist `route_combat_generalist.npz` is excluded from packaged builds).

---

## Key Optimizations Already in Place

- **Zero-allocation live feature & reward extraction** (`scripts/feature_extractor.py`, `scripts/reward_shaper.py`): Reads live game state into a pre-allocated `float32` buffer instead of building `SimulationSnapshot` + copying the 625-int Mersenne Twister RNG state every tick.
- **Spatial tilemap & per-type indexing** (`scripts/tilemap.py`): Integer-keyed `_tile_grid` / `_solid_tiles`, lazy `pygame.Rect` caching in `physics_rects_around()`, and non-bulk `_by_type` indexing make `extract()` O(K) instead of copying 20k-tile dicts (cutting worst-case respawn/reset from ~17 ms to ~1 ms).
- **Fast headless simulation** (`scripts/training_env.py`): `_SilentAudio` / `_SilentReplay` stubs, `fast_sim=True` skipping clouds/particles/dust, in-memory `reset()` via `restore_extracted()` without disk JSON parsing, and `enemy_active_radius=480` culling for off-screen enemies beyond `SIGHT_X`.
- **Decoupled rollout workers & lightweight deployment** (`tools/rl/ppo.py`, `tools/rl/train_duel.py`, `scripts/duel/policy.py`): Workers run complete rollouts locally with their own policy copy (syncing once per rollout instead of per step), and trained Torch policies export to `.npz` for <0.11 ms NumPy-only runtime inference.

---

## What Is Practical Right Now

- **Rapid iteration on Shadow Duel AI**: Millions of ticks of multi-core PPO + curriculum + fictitious self-play against 5 scripted bots (`passive`, `rusher`, `zoner`, `acrobat`, `tactician`) in minutes on an Apple M1, exporting directly to playable `.npz` bots.
- **Full-level platformer RL experiments**: 382-dim egocentric observations with local terrain/hazard/water grids, non-exploitable monotonic goal-progress shaping, directional dash/roll actions, and sub-millisecond resets across all 43 maps.
- **Human-like difficulty evaluation**: `SegmentEnv` combines frame-exact route planners (`tools/worlds`) with realistic `reaction_delay=12` (200 ms) and `action_repeat=4` (15 Hz decisions) plus multi-stretch PPO and pure-NumPy `.npz` export (`data/models/route_combat_generalist.npz`) to measure combat difficulty directly in `tools.worlds.check --combat` (see [`docs/route-combat-rl.md`](route-combat-rl.md) for workflows and benchmarks).

---

## Current Bottlenecks & Next Levers

1. **Per-step IPC in `VecTrainingEnv`**: Because `TrainingEnv.step()` is now ~40 µs on light levels, `Pipe.send/recv` per step limits `VecTrainingEnv` scaling at `action_repeat=1`. For maximum multi-core throughput, either use `action_repeat=4` or follow the **full-rollout worker pattern** used in `tools/rl/ppo.py` and `tools/rl/train_duel.py` (each worker collects an entire rollout before communicating).
2. **Local `data/settings.json` / `data/collectables.json` coupling**: `TrainingEnv` loads the working directory's player equipment/coins unless isolated (unlike `SegmentEnv`, which explicitly ignores player equipment). For reproducible campaign RL runs, explicitly reset/strip weapon and gear state or run in an isolated data directory.
3. **Training-loop dominance**: With single-core env ticks at 14k–55k ticks/s (and multi-core rollout workers above 100k+ ticks/s), PyTorch MLP updates and minibatch shuffling are now the main wall-clock factor—making larger `action_repeat`, compact networks, and batched rollouts the highest-ROI tuning knobs.

---

## Quick Commands

```bash
# Headless TrainingEnv benchmark (clean sandbox, matches BENCHMARKS.md)
python3 -m tools.bench --only training

# Shadow Duel ROI benchmark (throughput, win rates vs scripted bots, NumPy inference latency)
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl.benchmark_roi

# Train / evaluate Shadow Duel PPO policies
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl.train_duel --help

# SegmentEnv PPO / difficulty modeling CLI
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl --help
```
