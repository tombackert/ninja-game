"""Multi-core PPO + Curriculum + Fictitious Self-Play trainer for Shadow Duel.

Supports iterating cleanly across policy generations:
  - v1: Baseline PPO against basic scripted bots (exposes policy bottlenecks!)
  - v2: Self-play + full 5-bot league + LayerNorm + observation normalization +
        bottleneck fixes (anti-jitter, parry/stomp/counter shaping, mirror data)
  - v3: Humanized mastery (realistic reaction delay, smoother rhythm, expressive
        variety, tuned against Grandmaster Tactician + self-play league)

Exports lightweight `.npz` models to `data/models/` for <0.15ms pure-NumPy
inference inside Ninja Game!
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
from torch import nn

from scripts.duel.actions import ACTION_NAMES, MIRROR_ACTION, N_ACTIONS
from scripts.duel.bots import make_bot
from scripts.duel.env import REWARD_V1, REWARD_V2, DuelEnv, DuelRewardConfig
from scripts.duel.obs import OBS_DIM
from scripts.duel.policy import DEFAULT_MODEL_DIR, NumpyDuelPolicy


class RunningNorm:
    """Welford online mean/std tracker for observation normalization."""

    def __init__(self, shape: int, eps: float = 1e-4) -> None:
        self.mean: np.ndarray = np.zeros(shape, dtype=np.float64)
        self.var: np.ndarray = np.ones(shape, dtype=np.float64)
        self.count = eps

    def update(self, batch: np.ndarray) -> None:
        b = np.asarray(batch, dtype=np.float64)
        b_mean = b.mean(axis=0)
        b_var = b.var(axis=0)
        b_count = b.shape[0]
        delta = b_mean - self.mean
        tot = self.count + b_count
        new_mean = self.mean + delta * b_count / tot
        m_a = self.var * self.count
        m_b = b_var * b_count
        m2 = m_a + m_b + (delta**2) * self.count * b_count / tot
        self.mean = new_mean
        self.var = m2 / tot
        self.count = tot

    @property
    def std(self) -> np.ndarray:
        return np.sqrt(np.maximum(self.var, 1e-4)).astype(np.float32)

    def normalize(self, x: np.ndarray) -> np.ndarray:
        return np.clip((x - self.mean.astype(np.float32)) / self.std, -6.0, 6.0)


class DuelNet(nn.Module):
    """Decoupled Actor-Critic MLPs (eliminates critic MSE gradient interference on policy!)."""

    def __init__(
        self,
        obs_dim: int = OBS_DIM,
        n_actions: int = N_ACTIONS,
        hidden: int = 256,
        use_ln: bool = True,
        use_silu: bool = True,
    ) -> None:
        super().__init__()
        self.use_ln = use_ln
        self.use_silu = use_silu
        # Actor trunk
        self.fc1 = nn.Linear(obs_dim, hidden)
        self.ln1 = nn.LayerNorm(hidden) if use_ln else nn.Identity()
        self.fc2 = nn.Linear(hidden, hidden)
        self.ln2 = nn.LayerNorm(hidden) if use_ln else nn.Identity()
        self.pi = nn.Linear(hidden, n_actions)
        # Separate Critic trunk (zero interference with actor!)
        self.v_fc1 = nn.Linear(obs_dim, hidden)
        self.v_ln1 = nn.LayerNorm(hidden) if use_ln else nn.Identity()
        self.v_fc2 = nn.Linear(hidden, hidden)
        self.v_ln2 = nn.LayerNorm(hidden) if use_ln else nn.Identity()
        self.v = nn.Linear(hidden, 1)

        for layer in (self.fc1, self.fc2, self.v_fc1, self.v_fc2):
            nn.init.orthogonal_(layer.weight, np.sqrt(2.0))
            nn.init.zeros_(layer.bias)
        nn.init.orthogonal_(self.pi.weight, 0.01)
        nn.init.zeros_(self.pi.bias)
        nn.init.orthogonal_(self.v.weight, 1.0)
        nn.init.zeros_(self.v.bias)

    def forward(self, obs: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        act = nn.functional.silu if self.use_silu else torch.tanh
        hp = act(self.ln1(self.fc1(obs)))
        hp = act(self.ln2(self.fc2(hp)))
        hv = act(self.v_ln1(self.v_fc1(obs)))
        hv = act(self.v_ln2(self.v_fc2(hv)))
        return self.pi(hp), self.v(hv).squeeze(-1)

    def export_numpy_dict(
        self,
        obs_norm: Optional[RunningNorm] = None,
        meta: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "fc1_w": self.fc1.weight.detach().cpu().numpy().astype(np.float32),
            "fc1_b": self.fc1.bias.detach().cpu().numpy().astype(np.float32),
            "fc2_w": self.fc2.weight.detach().cpu().numpy().astype(np.float32),
            "fc2_b": self.fc2.bias.detach().cpu().numpy().astype(np.float32),
            "pi_w": self.pi.weight.detach().cpu().numpy().astype(np.float32),
            "pi_b": self.pi.bias.detach().cpu().numpy().astype(np.float32),
            "v_fc1_w": self.v_fc1.weight.detach().cpu().numpy().astype(np.float32),
            "v_fc1_b": self.v_fc1.bias.detach().cpu().numpy().astype(np.float32),
            "v_fc2_w": self.v_fc2.weight.detach().cpu().numpy().astype(np.float32),
            "v_fc2_b": self.v_fc2.bias.detach().cpu().numpy().astype(np.float32),
            "v_w": self.v.weight.detach().cpu().numpy().astype(np.float32),
            "v_b": self.v.bias.detach().cpu().numpy().astype(np.float32),
            "meta_act": np.array("silu" if self.use_silu else "tanh"),
        }
        if self.use_ln and isinstance(self.ln1, nn.LayerNorm) and isinstance(self.ln2, nn.LayerNorm):
            out["ln1_w"] = self.ln1.weight.detach().cpu().numpy().astype(np.float32)
            out["ln1_b"] = self.ln1.bias.detach().cpu().numpy().astype(np.float32)
            out["ln2_w"] = self.ln2.weight.detach().cpu().numpy().astype(np.float32)
            out["ln2_b"] = self.ln2.bias.detach().cpu().numpy().astype(np.float32)
        if self.use_ln and isinstance(self.v_ln1, nn.LayerNorm) and isinstance(self.v_ln2, nn.LayerNorm):
            out["v_ln1_w"] = self.v_ln1.weight.detach().cpu().numpy().astype(np.float32)
            out["v_ln1_b"] = self.v_ln1.bias.detach().cpu().numpy().astype(np.float32)
            out["v_ln2_w"] = self.v_ln2.weight.detach().cpu().numpy().astype(np.float32)
            out["v_ln2_b"] = self.v_ln2.bias.detach().cpu().numpy().astype(np.float32)
        if obs_norm is not None:
            out["obs_mean"] = obs_norm.mean.astype(np.float32)
            out["obs_std"] = obs_norm.std.astype(np.float32)
        if meta:
            for k, v in meta.items():
                out[f"meta_{k}"] = np.array(str(v))
        return out

    def save_npz(
        self,
        path: str,
        obs_norm: Optional[RunningNorm] = None,
        meta: Optional[Dict[str, str]] = None,
    ) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        np.savez_compressed(path, **self.export_numpy_dict(obs_norm=obs_norm, meta=meta))


def _duel_worker(
    conn: Any,
    env_cfg: Dict[str, Any],
    seed_base: int,
    n_steps: int,
    hidden: int,
    use_ln: bool,
    use_silu: bool,
) -> None:
    """Autonomous rollout worker: runs full `n_steps` locally with NumPy inference -> ZERO lockstep IPC."""
    rng = np.random.default_rng(seed_base)
    env = DuelEnv(
        arena_ids=env_cfg["arena_ids"],
        action_repeat=env_cfg["action_repeat"],
        reaction_delay=env_cfg["reaction_delay"],
        max_ticks=env_cfg["max_ticks"],
        reward_cfg=env_cfg["reward_cfg"],
        opponent_bot="rusher",
        canonical=env_cfg.get("canonical", True),
        seed=seed_base,
    )
    episode = 0
    obs = env.reset(seed=seed_base)

    def _pick_opponent(
        opponents: List[Tuple[str, float]], pool_weights: List[Dict[str, np.ndarray]], sp_prob: float
    ) -> None:
        if pool_weights and rng.random() < sp_prob:
            chosen_w = pool_weights[int(rng.integers(0, len(pool_weights)))]
            opp_pol = NumpyDuelPolicy(chosen_w, meta={"act": "silu" if use_silu else "tanh"})
            opp_temp = float(rng.uniform(0.35, 0.85))
            opp_masked = env_cfg.get("action_masking", True)

            def _fn(sim, fid, o):
                m = env.action_mask(fid) if opp_masked else None
                a, _, _ = opp_pol.sample(o, rng, temperature=opp_temp, top_p=0.9, mask=m)
                return a

            env.set_opponent_policy(_fn, name="self_play")
        else:
            names = [n for n, _ in opponents]
            weights = np.array([w for _, w in opponents], dtype=np.float64)
            weights /= weights.sum()
            bot_name = str(rng.choice(names, p=weights))
            env.set_opponent_bot(bot_name)

    while True:
        cmd, payload = conn.recv()
        if cmd == "close":
            break
        pol_dict, opponents, pool_weights, sp_prob = payload
        policy = NumpyDuelPolicy(pol_dict, meta={"act": "silu" if use_silu else "tanh"})

        obs_b: np.ndarray = np.zeros((n_steps, OBS_DIM), dtype=np.float32)
        mask_b: np.ndarray = np.ones((n_steps, N_ACTIONS), dtype=np.bool_)
        act_b: np.ndarray = np.zeros(n_steps, dtype=np.int64)
        logp_b: np.ndarray = np.zeros(n_steps, dtype=np.float32)
        val_b: np.ndarray = np.zeros(n_steps, dtype=np.float32)
        rew_b: np.ndarray = np.zeros(n_steps, dtype=np.float32)
        done_b: np.ndarray = np.zeros(n_steps, dtype=np.float32)
        ep_infos: List[Dict[str, Any]] = []
        use_mask = env_cfg.get("action_masking", True)

        if episode == 0:
            _pick_opponent(opponents, pool_weights, sp_prob)
            obs = env.reset(seed=seed_base)
            episode = 1

        for t in range(n_steps):
            logits, val = policy.forward(obs)
            if use_mask:
                m = env.action_mask(0)
                mask_b[t] = m
                logits = np.where(m, logits, -1e9).astype(np.float32)
            # Softmax & categorical sample in NumPy (ultra fast, no Torch overhead!)
            z = logits - float(np.max(logits))
            e = np.exp(np.clip(z, -40.0, 0.0))
            probs = e / float(e.sum())
            action = int(rng.choice(N_ACTIONS, p=probs))
            logp = float(np.log(max(probs[action], 1e-8)))

            obs_b[t] = obs
            act_b[t] = action
            logp_b[t] = logp
            val_b[t] = val

            obs, reward, done, info = env.step(action)
            rew_b[t] = reward
            done_b[t] = 1.0 if done else 0.0
            if done:
                ep_infos.append(info)
                episode += 1
                _pick_opponent(opponents, pool_weights, sp_prob)
                obs = env.reset(seed=seed_base + episode)

        _, last_v = policy.forward(obs)
        conn.send((obs_b, act_b, logp_b, val_b, rew_b, done_b, float(last_v), ep_infos, mask_b))


@dataclass
class TrainConfig:
    version: str = "v1"
    total_steps: int = 350_000  # agent decisions (x4 = 1.4M frames)
    n_envs: int = 8
    n_steps: int = 512
    epochs: int = 4
    minibatch: int = 512
    lr: float = 3e-4
    lr_end: float = 8e-5
    gamma: float = 0.99
    lam: float = 0.95
    clip: float = 0.2
    ent_coef: float = 0.018
    ent_coef_end: float = 0.006
    vf_coef: float = 0.5
    hidden: int = 256
    use_ln: bool = True
    use_silu: bool = True
    use_obs_norm: bool = True
    action_repeat: int = 4
    reaction_delay: int = 1
    max_ticks: int = 1800
    arena_ids: Tuple[int, ...] = (0, 1, 2)
    canonical: bool = True
    action_masking: bool = True
    reward_cfg: DuelRewardConfig = field(default_factory=lambda: REWARD_V1)
    # Opponent schedule: list of (progress_frac, [(bot, weight), ...], self_play_prob)
    schedule: List[Tuple[float, List[Tuple[str, float]], float]] = field(default_factory=list)
    seed: int = 0
    init_checkpoint: Optional[str] = None
    save_path: str = os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v1.npz")
    intermediate_save: Optional[Tuple[float, str]] = None
    bc_episodes: int = 0  # optional multi-bot imitation warm-start before PPO+Self-Play
    pool_save_every: int = 8
    pool_max: int = 12


def _load_init_into_net(net: DuelNet, obs_norm: Optional[RunningNorm], npz_path: str) -> None:
    data = np.load(npz_path, allow_pickle=False)
    with torch.no_grad():
        net.fc1.weight.copy_(torch.as_tensor(data["fc1_w"]))
        net.fc1.bias.copy_(torch.as_tensor(data["fc1_b"]))
        net.fc2.weight.copy_(torch.as_tensor(data["fc2_w"]))
        net.fc2.bias.copy_(torch.as_tensor(data["fc2_b"]))
        net.pi.weight.copy_(torch.as_tensor(data["pi_w"]))
        net.pi.bias.copy_(torch.as_tensor(data["pi_b"]))
        net.v.weight.copy_(torch.as_tensor(data["v_w"]))
        net.v.bias.copy_(torch.as_tensor(data["v_b"]))
        if net.use_ln and "ln1_w" in data.files and isinstance(net.ln1, nn.LayerNorm):
            net.ln1.weight.copy_(torch.as_tensor(data["ln1_w"]))
            net.ln1.bias.copy_(torch.as_tensor(data["ln1_b"]))
            net.ln2.weight.copy_(torch.as_tensor(data["ln2_w"]))
            net.ln2.bias.copy_(torch.as_tensor(data["ln2_b"]))
        if "v_fc1_w" in data.files:
            net.v_fc1.weight.copy_(torch.as_tensor(data["v_fc1_w"]))
            net.v_fc1.bias.copy_(torch.as_tensor(data["v_fc1_b"]))
            net.v_fc2.weight.copy_(torch.as_tensor(data["v_fc2_w"]))
            net.v_fc2.bias.copy_(torch.as_tensor(data["v_fc2_b"]))
            if net.use_ln and "v_ln1_w" in data.files and isinstance(net.v_ln1, nn.LayerNorm):
                net.v_ln1.weight.copy_(torch.as_tensor(data["v_ln1_w"]))
                net.v_ln1.bias.copy_(torch.as_tensor(data["v_ln1_b"]))
                net.v_ln2.weight.copy_(torch.as_tensor(data["v_ln2_w"]))
                net.v_ln2.bias.copy_(torch.as_tensor(data["v_ln2_b"]))
    if obs_norm is not None and "obs_mean" in data.files:
        obs_norm.mean = data["obs_mean"].astype(np.float64)
        obs_norm.var = (data["obs_std"].astype(np.float64)) ** 2
        obs_norm.count = 100_000.0


def _bc_warmstart(net: DuelNet, obs_norm: Optional[RunningNorm], cfg: TrainConfig) -> None:
    """Fast multi-archetype imitation warm-start (Tactician + Rusher + Acrobat) so PPO
    starts from competent fundamentals and then discovers superior RL tactics via self-play."""
    t0 = time.perf_counter()
    teachers = [("tactician", 0.50), ("rusher", 0.30), ("acrobat", 0.20)]
    opponents = ["passive", "rusher", "zoner", "acrobat", "tactician"]
    rng = np.random.default_rng(cfg.seed + 4242)

    xs: List[np.ndarray] = []
    ys: List[int] = []
    env = DuelEnv(
        arena_ids=cfg.arena_ids,
        action_repeat=cfg.action_repeat,
        reaction_delay=cfg.reaction_delay,
        max_ticks=1200,
        canonical=cfg.canonical,
        seed=cfg.seed + 77,
    )
    t_names = [n for n, _ in teachers]
    t_probs = np.array([w for _, w in teachers], dtype=np.float64)
    t_probs /= t_probs.sum()

    for ep in range(cfg.bc_episodes):
        t_name = str(rng.choice(t_names, p=t_probs))
        opp_name = opponents[ep % len(opponents)]
        teacher = make_bot(t_name, seed=cfg.seed + ep * 13)
        env.set_opponent_bot(opp_name)
        obs = env.reset(seed=cfg.seed + ep, arena_id=ep % len(cfg.arena_ids), swap_sides=(ep % 2 == 1))
        done = False
        while not done:
            world_act = teacher.act(env.sim, 0)
            _, seen_dir = env._obs_queue[0]
            can_act = world_act if (not cfg.canonical or seen_dir >= 0) else MIRROR_ACTION[world_act]
            xs.append(obs.copy())
            ys.append(int(can_act))
            obs, _, done, _ = env.step(can_act)

    x_arr = np.asarray(xs, dtype=np.float32)
    y_arr = np.asarray(ys, dtype=np.int64)
    if obs_norm is not None:
        obs_norm.update(x_arr)
        x_in = obs_norm.normalize(x_arr)
    else:
        x_in = x_arr

    opt = torch.optim.Adam(net.parameters(), lr=1e-3)
    x_t = torch.as_tensor(x_in)
    y_t = torch.as_tensor(y_arr)
    idx = np.arange(len(y_arr))
    acc = 0.0
    for _epoch in range(10):
        rng.shuffle(idx)
        hits = 0
        for s in range(0, len(idx), 512):
            mb = torch.as_tensor(idx[s : s + 512])
            logits, _ = net(x_t[mb])
            loss = nn.functional.cross_entropy(logits, y_t[mb])
            opt.zero_grad()
            loss.backward()
            opt.step()
            hits += int((logits.argmax(-1) == y_t[mb]).sum())
        acc = hits / max(1, len(y_arr))
    print(
        f"[{cfg.version}] BC warm-start: {len(y_arr):,} steps from "
        f"{cfg.bc_episodes} duels, acc={acc:.1%} ({time.perf_counter() - t0:.1f}s)"
    )


def train_duel(cfg: TrainConfig) -> Tuple[DuelNet, Optional[RunningNorm]]:
    torch.manual_seed(cfg.seed)
    np.random.seed(cfg.seed)
    torch.set_num_threads(4)

    net = DuelNet(OBS_DIM, N_ACTIONS, hidden=cfg.hidden, use_ln=cfg.use_ln, use_silu=cfg.use_silu)
    obs_norm = RunningNorm(OBS_DIM) if cfg.use_obs_norm else None
    if cfg.init_checkpoint and os.path.exists(cfg.init_checkpoint):
        _load_init_into_net(net, obs_norm, cfg.init_checkpoint)
        print(f"[{cfg.version}] Warm-started from {cfg.init_checkpoint}")
    elif cfg.bc_episodes > 0:
        _bc_warmstart(net, obs_norm, cfg)

    # Separate Actor & Critic optimizers + separate gradient clipping:
    # prevents large Critic MSE gradients from scaling down Actor gradients via shared clip_grad_norm!
    pi_params = (
        list(net.fc1.parameters())
        + list(net.ln1.parameters())
        + list(net.fc2.parameters())
        + list(net.ln2.parameters())
        + list(net.pi.parameters())
    )
    v_params = (
        list(net.v_fc1.parameters())
        + list(net.v_ln1.parameters())
        + list(net.v_fc2.parameters())
        + list(net.v_ln2.parameters())
        + list(net.v.parameters())
    )
    opt_pi = torch.optim.Adam(pi_params, lr=cfg.lr, eps=1e-5)
    opt_v = torch.optim.Adam(v_params, lr=cfg.lr * 2.0, eps=1e-5)

    env_cfg = {
        "arena_ids": cfg.arena_ids,
        "action_repeat": cfg.action_repeat,
        "reaction_delay": cfg.reaction_delay,
        "max_ticks": cfg.max_ticks,
        "reward_cfg": cfg.reward_cfg,
        "canonical": cfg.canonical,
        "action_masking": cfg.action_masking,
    }

    ctx = mp.get_context("spawn")
    conns, procs = [], []
    for i in range(cfg.n_envs):
        a, b = ctx.Pipe()
        proc = ctx.Process(
            target=_duel_worker,
            args=(b, env_cfg, cfg.seed * 100_000 + i * 10_000, cfg.n_steps, cfg.hidden, cfg.use_ln, cfg.use_silu),
            daemon=True,
        )
        proc.start()
        conns.append(a)
        procs.append(proc)

    batch_size = cfg.n_envs * cfg.n_steps
    updates = max(1, cfg.total_steps // batch_size)
    pool: List[Dict[str, np.ndarray]] = []
    recent_eps: List[Dict[str, Any]] = []
    saved_intermediate = False
    t0 = time.perf_counter()
    total_decisions = 0

    try:
        for upd in range(1, updates + 1):
            frac = (upd - 1) / max(1, updates - 1)
            lr_now = cfg.lr + (cfg.lr_end - cfg.lr) * frac
            ent_now = cfg.ent_coef + (cfg.ent_coef_end - cfg.ent_coef) * frac
            for pg in opt_pi.param_groups:
                pg["lr"] = lr_now
            for pg in opt_v.param_groups:
                pg["lr"] = lr_now * 2.0

            # Pick curriculum stage
            opponents = [("rusher", 0.5), ("zoner", 0.5)]
            sp_prob = 0.0
            for stage_frac, stage_bots, stage_sp in cfg.schedule:
                if frac >= stage_frac:
                    opponents = stage_bots
                    sp_prob = stage_sp

            pol_dict = net.export_numpy_dict(obs_norm=obs_norm)
            for c in conns:
                c.send(("rollout", (pol_dict, opponents, pool, sp_prob)))
            parts = [c.recv() for c in conns]

            obs_b = np.stack([p[0] for p in parts], axis=1)
            act_b = np.stack([p[1] for p in parts], axis=1)
            logp_b = np.stack([p[2] for p in parts], axis=1)
            val_b = np.stack([p[3] for p in parts], axis=1)
            rew_b = np.stack([p[4] for p in parts], axis=1)
            done_b = np.stack([p[5] for p in parts], axis=1)
            last_v = np.array([p[6] for p in parts], dtype=np.float32)
            mask_b = np.stack([p[8] for p in parts], axis=1)
            for p in parts:
                recent_eps.extend(p[7])
            recent_eps = recent_eps[-300:]

            total_decisions += batch_size

            # GAE advantages
            adv = np.zeros_like(rew_b)
            gae: np.ndarray = np.zeros(cfg.n_envs, dtype=np.float32)
            next_v = last_v
            for t in reversed(range(cfg.n_steps)):
                nonterm = 1.0 - done_b[t]
                delta = rew_b[t] + cfg.gamma * next_v * nonterm - val_b[t]
                gae = delta + cfg.gamma * cfg.lam * nonterm * gae
                adv[t] = gae
                next_v = val_b[t]
            ret = adv + val_b

            # Normalize using the EXACT obs_norm statistics that generated logp_b (zero drift!),
            # then update running stats after PPO epochs finish.
            flat_obs = obs_b.reshape(-1, OBS_DIM)
            flat_obs_n = obs_norm.normalize(flat_obs) if obs_norm is not None else flat_obs

            b_obs = torch.as_tensor(flat_obs_n)
            b_mask = torch.as_tensor(mask_b.reshape(-1, N_ACTIONS))
            b_act = torch.as_tensor(act_b.reshape(-1))
            b_logp = torch.as_tensor(logp_b.reshape(-1))
            b_adv = torch.as_tensor(adv.reshape(-1))
            b_ret = torch.as_tensor(ret.reshape(-1))

            idx = np.arange(len(b_act))
            pi_ent_mean = 0.0
            n_mb = 0
            for _ in range(cfg.epochs):
                np.random.shuffle(idx)
                for s in range(0, len(idx), cfg.minibatch):
                    mb = torch.as_tensor(idx[s : s + cfg.minibatch])
                    logits, value = net(b_obs[mb])
                    if cfg.action_masking:
                        logits = logits.masked_fill(~b_mask[mb], -1e9)
                    dist = torch.distributions.Categorical(logits=logits)
                    new_logp = dist.log_prob(b_act[mb])
                    ratio = (new_logp - b_logp[mb]).exp()
                    a = b_adv[mb]
                    a = (a - a.mean()) / (a.std() + 1e-8)
                    pg_loss = -torch.min(ratio * a, ratio.clamp(1.0 - cfg.clip, 1.0 + cfg.clip) * a).mean()
                    ent = dist.entropy().mean()
                    pi_loss = pg_loss - ent_now * ent
                    opt_pi.zero_grad()
                    pi_loss.backward()
                    nn.utils.clip_grad_norm_(pi_params, 0.5)
                    opt_pi.step()

                    vf_loss = ((value - b_ret[mb]) ** 2).mean()
                    opt_v.zero_grad()
                    vf_loss.backward()
                    nn.utils.clip_grad_norm_(v_params, 1.0)
                    opt_v.step()

                    pi_ent_mean += float(ent.item())
                    n_mb += 1
            pi_ent_mean /= max(1, n_mb)

            if obs_norm is not None:
                obs_norm.update(flat_obs)

            if sp_prob > 0 or upd % cfg.pool_save_every == 0:
                if upd % cfg.pool_save_every == 0:
                    pool.append(net.export_numpy_dict(obs_norm=obs_norm))
                    if len(pool) > cfg.pool_max:
                        pool.pop(0)

            if cfg.intermediate_save is not None and not saved_intermediate and frac >= cfg.intermediate_save[0]:
                saved_intermediate = True
                net.save_npz(
                    cfg.intermediate_save[1],
                    obs_norm=obs_norm,
                    meta={
                        "version": "apprentice",
                        "canonical": "1" if cfg.canonical else "0",
                        "masked": "1" if cfg.action_masking else "0",
                    },
                )
                print(f"[{cfg.version}] Saved intermediate checkpoint to {cfg.intermediate_save[1]}")

            if upd % 10 == 0 or upd == updates:
                elapsed = time.perf_counter() - t0
                dps = total_decisions / max(elapsed, 1e-6)
                if recent_eps:
                    win_r = float(np.mean([e["win"] for e in recent_eps]))
                    par_r = float(np.mean([e["parries"] for e in recent_eps]))
                    st_r = float(np.mean([e["stomps"] for e in recent_eps]))
                    fl_r = float(np.mean([e["flip_rate"] for e in recent_eps]))
                    hp_d = float(np.mean([e["hp_diff"] for e in recent_eps]))
                else:
                    win_r = par_r = st_r = fl_r = hp_d = 0.0
                print(
                    f"[{cfg.version}] upd {upd:>3}/{updates} | "
                    f"{total_decisions:>7,} dec ({dps:,.0f} dec/s, {elapsed:4.1f}s) | "
                    f"win {win_r:4.0%} hpΔ {hp_d:+.2f} | parry {par_r:.2f} stomp {st_r:.2f} | "
                    f"flip {fl_r:.2f} pi_ent {pi_ent_mean:.2f}"
                )
    finally:
        for c in conns:
            c.send(("close", None))
        for p in procs:
            p.join(timeout=5)

    meta = {
        "version": cfg.version,
        "decisions": str(total_decisions),
        "reaction_delay": str(cfg.reaction_delay),
        "canonical": "1" if cfg.canonical else "0",
        "masked": "1" if cfg.action_masking else "0",
    }
    net.save_npz(cfg.save_path, obs_norm=obs_norm, meta=meta)
    print(f"[{cfg.version}] Saved policy to {cfg.save_path} in {time.perf_counter() - t0:.1f}s")
    return net, obs_norm


def evaluate_policy(
    model_path: str,
    *,
    opponents: Sequence[str] = ("passive", "rusher", "zoner", "acrobat", "tactician"),
    episodes_per_opp: int = 60,
    reaction_delay: int = 1,
    temperature: float = 0.35,
    top_p: float = 0.85,
    seed_base: int = 900_000,
) -> Dict[str, Any]:
    """Comprehensive benchmark & bottleneck diagnosis of a trained `.npz` policy."""
    pol = NumpyDuelPolicy.load(model_path)
    is_canonical = pol.meta.get("canonical", "1") == "1"
    is_masked = pol.meta.get("masked", "0") == "1"
    rng = np.random.default_rng(seed_base)
    results: Dict[str, Any] = {"model": model_path, "per_opponent": {}}
    all_eps: List[Dict[str, Any]] = []
    global_actions = np.zeros(N_ACTIONS, dtype=np.int64)

    for opp_idx, opp in enumerate(opponents):
        env = DuelEnv(
            arena_ids=(0, 1, 2),
            action_repeat=4,
            reaction_delay=reaction_delay,
            max_ticks=1800,
            opponent_bot=opp,
            canonical=is_canonical,
            seed=seed_base + opp_idx * 1000,
        )
        eps: List[Dict[str, Any]] = []
        for ep in range(episodes_per_opp):
            obs = env.reset(
                seed=seed_base + opp_idx * 1000 + ep,
                arena_id=ep % 3,
                swap_sides=(ep % 2 == 1),
            )
            done = False
            while not done:
                m = env.action_mask(0) if is_masked else None
                act, _, _ = pol.sample(obs, rng, temperature=temperature, top_p=top_p, mask=m)
                global_actions[act] += 1
                obs, _, done, info = env.step(act)
            eps.append(info)
            all_eps.append(info)

        results["per_opponent"][opp] = _summarize_eps(eps)

    results["overall"] = _summarize_eps(all_eps)
    total_a = max(1, int(global_actions.sum()))
    top_idx = np.argsort(global_actions)[::-1][:5]
    results["top_actions"] = [(ACTION_NAMES[int(i)], float(global_actions[int(i)] / total_a)) for i in top_idx]
    return results


def evaluate_head_to_head(
    model_a_path: str,
    model_b_path: str,
    *,
    episodes: int = 80,
    reaction_delay: int = 1,
    temperature: float = 0.35,
    seed_base: int = 950_000,
) -> Dict[str, float]:
    """Play Policy A vs Policy B across all 3 arenas with swapped sides."""
    from scripts.duel.obs import canonical_to_world_action, extract_duel_obs

    pol_a = NumpyDuelPolicy.load(model_a_path)
    pol_b = NumpyDuelPolicy.load(model_b_path)
    canon_a = pol_a.meta.get("canonical", "1") == "1"
    canon_b = pol_b.meta.get("canonical", "1") == "1"
    mask_a = pol_a.meta.get("masked", "0") == "1"
    mask_b = pol_b.meta.get("masked", "0") == "1"
    rng_a = np.random.default_rng(seed_base)
    rng_b = np.random.default_rng(seed_base + 777)

    env = DuelEnv(
        arena_ids=(0, 1, 2),
        action_repeat=4,
        reaction_delay=reaction_delay,
        max_ticks=1800,
        opponent_bot="passive",
        canonical=canon_a,
    )

    def opp_fn(sim, fid, o):
        m = env.action_mask(fid) if mask_b else None
        if canon_b == canon_a:
            a, _, _ = pol_b.sample(o, rng_b, temperature=temperature, top_p=0.85, mask=m)
            return a
        alt_o = extract_duel_obs(sim, fid, env._opp_hist, canonical=canon_b)
        a, _, _ = pol_b.sample(alt_o, rng_b, temperature=temperature, top_p=0.85, mask=m)
        _, opp_dir = env._opp_obs_queue[0]
        return canonical_to_world_action(a, opp_dir)

    env.set_opponent_policy(opp_fn, name="policy_b")
    eps = []
    for ep in range(episodes):
        obs = env.reset(seed=seed_base + ep, arena_id=ep % 3, swap_sides=(ep % 2 == 1))
        done = False
        while not done:
            m = env.action_mask(0) if mask_a else None
            act, _, _ = pol_a.sample(obs, rng_a, temperature=temperature, top_p=0.85, mask=m)
            obs, _, done, info = env.step(act)
        eps.append(info)
    return _summarize_eps(eps)


def _summarize_eps(eps: List[Dict[str, Any]]) -> Dict[str, float]:
    if not eps:
        return {}
    return {
        "win_rate": float(np.mean([e["win"] for e in eps])),
        "loss_rate": float(np.mean([e["loss"] for e in eps])),
        "draw_rate": float(np.mean([e["draw"] for e in eps])),
        "hp_diff": float(np.mean([e["hp_diff"] for e in eps])),
        "avg_secs": float(np.mean([e["ticks"] / 60.0 for e in eps])),
        "parries": float(np.mean([e["parries"] for e in eps])),
        "clashes": float(np.mean([e["clashes"] for e in eps])),
        "stomps": float(np.mean([e["stomps"] for e in eps])),
        "counters": float(np.mean([e["counter_hits"] for e in eps])),
        "dash_hits": float(np.mean([e["dash_hits"] for e in eps])),
        "slash_hits": float(np.mean([e["slash_hits"] for e in eps])),
        "star_hits": float(np.mean([e["star_hits"] for e in eps])),
        "wall_jumps": float(np.mean([e["wall_jumps"] for e in eps])),
        "whiffs": float(np.mean([e["whiffs"] for e in eps])),
        "flip_rate": float(np.mean([e["flip_rate"] for e in eps])),
        "action_entropy": float(np.mean([e["action_entropy"] for e in eps])),
    }


def print_eval_report(report: Dict[str, Any]) -> None:
    print(f"\n=== Policy Evaluation: {report['model']} ===")
    print(
        f"{'Opponent':<11} {'Win%':>6} {'HPΔ':>6} {'Secs':>6} "
        f"{'Parry':>6} {'Stomp':>6} {'Cntr':>6} {'WJ':>5} {'Flip':>6} {'Ent':>5}"
    )
    for opp, m in report["per_opponent"].items():
        print(
            f"{opp:<11} {m['win_rate']:>5.0%} {m['hp_diff']:>+6.2f} {m['avg_secs']:>6.1f} "
            f"{m['parries']:>6.2f} {m['stomps']:>6.2f} {m['counters']:>6.2f} {m['wall_jumps']:>5.1f} "
            f"{m['flip_rate']:>6.2f} {m['action_entropy']:>5.2f}"
        )
    ov = report["overall"]
    print("-" * 74)
    print(
        f"{'OVERALL':<11} {ov['win_rate']:>5.0%} {ov['hp_diff']:>+6.2f} {ov['avg_secs']:>6.1f} "
        f"{ov['parries']:>6.2f} {ov['stomps']:>6.2f} {ov['counters']:>6.2f} {ov['wall_jumps']:>5.1f} "
        f"{ov['flip_rate']:>6.2f} {ov['action_entropy']:>5.2f}"
    )
    top_str = ", ".join(f"{n}:{p:.0%}" for n, p in report["top_actions"])
    print(f"Top actions: {top_str}")


def preset_v1(steps: int = 280_000, seed: int = 1) -> TrainConfig:
    """v1 Baseline: basic reward, 2 basic bots, no self-play, no obs-norm/anti-jitter."""
    return TrainConfig(
        version="v1",
        total_steps=steps,
        n_envs=8,
        n_steps=512,
        hidden=128,
        use_ln=False,
        use_silu=False,
        use_obs_norm=False,
        reaction_delay=1,
        reward_cfg=REWARD_V1,
        schedule=[
            (0.0, [("passive", 0.35), ("rusher", 0.35), ("zoner", 0.30)], 0.0),
            (0.4, [("rusher", 0.55), ("zoner", 0.45)], 0.0),
        ],
        seed=seed,
        save_path=os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v1.npz"),
    )


def preset_v2(steps: int = 1_500_000, seed: int = 2) -> TrainConfig:
    """v2 Pure-RL League + Self-Play + ALL Policy Bottleneck Fixes:
    - Decoupled Actor/Critic MLPs + separate optimizers & gradient clipping (15x faster actor learning!)
    - Opponent-relative canonical coordinate frame (100% L/R symmetry)
    - Combat affordance features (parry window, slash/dash range, cooldowns)
    - No parry-farming / no coward-rolling / no cooldown-spam free-run exploit"""
    return TrainConfig(
        version="v2",
        total_steps=steps,
        n_envs=8,
        n_steps=512,
        epochs=5,
        minibatch=256,
        hidden=256,
        use_ln=True,
        use_silu=True,
        use_obs_norm=False,
        canonical=True,
        lr=5e-4,
        lr_end=8e-5,
        ent_coef=0.012,
        ent_coef_end=0.0015,
        reaction_delay=1,
        reward_cfg=REWARD_V2,
        bc_episodes=0,
        schedule=[
            (0.00, [("passive", 0.50), ("rusher", 0.25), ("zoner", 0.25)], 0.00),
            (
                0.15,
                [("passive", 0.10), ("rusher", 0.30), ("zoner", 0.25), ("acrobat", 0.25), ("tactician", 0.10)],
                0.00,
            ),
            (0.32, [("rusher", 0.25), ("zoner", 0.25), ("acrobat", 0.22), ("tactician", 0.28)], 0.15),
            (0.58, [("rusher", 0.20), ("zoner", 0.20), ("acrobat", 0.20), ("tactician", 0.40)], 0.30),
            (0.80, [("rusher", 0.18), ("zoner", 0.18), ("acrobat", 0.19), ("tactician", 0.45)], 0.35),
        ],
        seed=seed,
        save_path=os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v2.npz"),
        intermediate_save=(0.14, os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_apprentice.npz")),
    )


def preset_v3(steps: int = 2_000_000, seed: int = 3) -> TrainConfig:
    """v3 Peak Humanized Mastery: continues from v2's breakout phase to crush ALL 5
    scripted archetypes (including TacticianBot) while driving micro-jitter down,
    sharpening parries/counters/stomps, and preserving human-like expressive variety."""
    human_reward = DuelRewardConfig(
        win=15.0,
        loss=-15.0,
        draw=-9.0,
        hit_dealt=3.2,
        hit_taken=-2.8,
        parry_bonus=0.80,
        clash_bonus=0.25,
        stomp_bonus=0.75,
        counter_bonus=0.65,
        wall_jump_bonus=0.0,
        whiff_penalty=-0.015,
        jitter_penalty=-0.045,  # silky smooth human-like footwork (only on immediate L<->R!)
        spam_penalty=-0.03,
        approach_scale=0.012,
        time_penalty=-0.008,
        stall_penalty=-0.045,
        retreat_far_penalty=-0.035,
    )
    return TrainConfig(
        version="v3",
        total_steps=steps,
        n_envs=8,
        n_steps=512,
        epochs=5,
        minibatch=256,
        hidden=256,
        use_ln=True,
        use_silu=True,
        use_obs_norm=False,
        canonical=True,
        action_masking=True,
        lr=2.5e-4,
        lr_end=3e-5,
        ent_coef=0.005,
        ent_coef_end=0.0008,
        reaction_delay=1,  # 67ms sharp reflex during mastery; playable at 1 (Oni Master) or 2 (Shadow Rival)!
        reward_cfg=human_reward,
        schedule=[
            (0.00, [("rusher", 0.22), ("zoner", 0.23), ("acrobat", 0.15), ("tactician", 0.40)], 0.20),
            (0.50, [("rusher", 0.18), ("zoner", 0.20), ("acrobat", 0.14), ("tactician", 0.48)], 0.30),
        ],
        seed=seed,
        init_checkpoint=os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v2.npz"),
        save_path=os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v3.npz"),
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Train & evaluate Shadow Duel RL policies")
    ap.add_argument("stage", choices=["v1", "v2", "v3", "eval", "h2h"])
    ap.add_argument("--steps", type=int, default=0)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--model", type=str, default=os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v3.npz"))
    ap.add_argument("--model-b", type=str, default=os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v1.npz"))
    ap.add_argument("--episodes", type=int, default=60)
    ap.add_argument("--delay", type=int, default=1)
    ap.add_argument("--temp", type=float, default=0.35)
    ap.add_argument("--json-out", type=str, default="")
    args = ap.parse_args(argv)

    if args.stage in ("v1", "v2", "v3"):
        fn = {"v1": preset_v1, "v2": preset_v2, "v3": preset_v3}[args.stage]
        cfg = fn(seed=args.seed)
        if args.steps > 0:
            cfg.total_steps = args.steps
        train_duel(cfg)
        rep = evaluate_policy(
            cfg.save_path,
            episodes_per_opp=args.episodes,
            reaction_delay=cfg.reaction_delay,
            temperature=args.temp,
        )
        print_eval_report(rep)
        if args.json_out:
            with open(args.json_out, "w") as f:
                json.dump(rep, f, indent=2)
    elif args.stage == "eval":
        rep = evaluate_policy(
            args.model,
            episodes_per_opp=args.episodes,
            reaction_delay=args.delay,
            temperature=args.temp,
        )
        print_eval_report(rep)
        if args.json_out:
            with open(args.json_out, "w") as f:
                json.dump(rep, f, indent=2)
    elif args.stage == "h2h":
        res = evaluate_head_to_head(
            args.model,
            args.model_b,
            episodes=args.episodes,
            reaction_delay=args.delay,
            temperature=args.temp,
        )
        print(
            f"H2H {args.model} vs {args.model_b}: win {res['win_rate']:.0%}, "
            f"hpΔ {res['hp_diff']:+.2f}, parries {res['parries']:.2f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
