"""PPO for SegmentEnv, optionally after imitation: decoupled Actor-Critic MLP
with LayerNorm + SiLU, pure-NumPy worker rollouts (zero PyTorch IPC overhead).

By default the agent has the route action (SegmentEnv): it already follows
the planner's way and keeps clear of what it sees coming, and PPO teaches the
policy when to leave it. Without the route action, `bc_rounds` of imitation
come first (DAgger: SegmentEnv.teacher gives the planner's move from wherever
the agent is), so the policy climbs and finds its way like the planner, and
PPO keeps a small imitation loss so it does not forget the way.

Each worker plays its rollout with its own pure-NumPy copy of the policy, so
workers never wait for each other within a rollout, never import torch, and
never use torch shared-memory IPC. Episode seeds for training are drawn per
worker; evaluation (tools/rl/evaluate.py) uses seeds from EVAL_SEED_BASE on,
which training never sees.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import time
from collections import deque
from dataclasses import dataclass

import numpy as np
import torch
from torch import nn

EVAL_SEED_BASE = 10**9


class Policy(nn.Module):
    def __init__(
        self,
        obs_size: int,
        n_actions: int,
        hidden: int = 256,
        route_bias: float | None = None,
        arch: str = "decoupled",
    ):
        super().__init__()
        self.arch = arch
        self.hidden = hidden
        if arch == "legacy":
            self.body = nn.Sequential(
                nn.Linear(obs_size, hidden),
                nn.Tanh(),
                nn.Linear(hidden, hidden),
                nn.Tanh(),
            )
            self.pi = nn.Linear(hidden, n_actions)
            self.v = nn.Linear(hidden, 1)
            nn.init.orthogonal_(self.pi.weight, 0.01)
            nn.init.zeros_(self.pi.bias)
        else:
            # Decoupled Actor-Critic with LayerNorm + SiLU: prevents critic MSE
            # gradients from interfering with the policy trunk.
            self.fc1 = nn.Linear(obs_size, hidden)
            self.ln1 = nn.LayerNorm(hidden)
            self.fc2 = nn.Linear(hidden, hidden)
            self.ln2 = nn.LayerNorm(hidden)
            self.pi = nn.Linear(hidden, n_actions)

            self.v_fc1 = nn.Linear(obs_size, hidden)
            self.v_ln1 = nn.LayerNorm(hidden)
            self.v_fc2 = nn.Linear(hidden, hidden)
            self.v_ln2 = nn.LayerNorm(hidden)
            self.v = nn.Linear(hidden, 1)

            for layer in (self.fc1, self.fc2, self.v_fc1, self.v_fc2):
                nn.init.orthogonal_(layer.weight, np.sqrt(2.0))
                nn.init.zeros_(layer.bias)
            nn.init.orthogonal_(self.pi.weight, 0.01)
            nn.init.zeros_(self.pi.bias)
            nn.init.orthogonal_(self.v.weight, 1.0)
            nn.init.zeros_(self.v.bias)

        if route_bias is not None:
            # With the route action (the last), start as a player who follows
            # the planned route most of the time; PPO learns where to leave it
            with torch.no_grad():
                self.pi.bias[-1] = route_bias

    def forward(self, obs: torch.Tensor):
        if self.arch == "legacy":
            h = self.body(obs)
            return self.pi(h), self.v(h).squeeze(-1)
        hp = nn.functional.silu(self.ln1(self.fc1(obs)))
        hp = nn.functional.silu(self.ln2(self.fc2(hp)))
        hv = nn.functional.silu(self.v_ln1(self.v_fc1(obs)))
        hv = nn.functional.silu(self.v_ln2(self.v_fc2(hv)))
        return self.pi(hp), self.v(hv).squeeze(-1)

    @torch.no_grad()
    def act(self, obs: np.ndarray, greedy: bool = False) -> int:
        logits, _ = self(torch.as_tensor(obs).unsqueeze(0))
        if greedy:
            return int(logits.argmax(-1))
        return int(torch.distributions.Categorical(logits=logits).sample())

    def export_numpy(self) -> dict[str, np.ndarray]:
        """Plain float32 NumPy weight dict (fast worker inference, no Torch SHM)."""
        if self.arch == "legacy":
            return {
                "arch": np.array(0, dtype=np.int8),
                "w0": self.body[0].weight.detach().cpu().numpy().T.copy(),
                "b0": self.body[0].bias.detach().cpu().numpy().copy(),
                "w1": self.body[2].weight.detach().cpu().numpy().T.copy(),
                "b1": self.body[2].bias.detach().cpu().numpy().copy(),
                "pi_w": self.pi.weight.detach().cpu().numpy().T.copy(),
                "pi_b": self.pi.bias.detach().cpu().numpy().copy(),
                "v_w": self.v.weight.detach().cpu().numpy().T.copy(),
                "v_b": self.v.bias.detach().cpu().numpy().copy(),
            }
        return {
            "arch": np.array(1, dtype=np.int8),
            "fc1_w": self.fc1.weight.detach().cpu().numpy().T.copy(),
            "fc1_b": self.fc1.bias.detach().cpu().numpy().copy(),
            "ln1_w": self.ln1.weight.detach().cpu().numpy().copy(),
            "ln1_b": self.ln1.bias.detach().cpu().numpy().copy(),
            "fc2_w": self.fc2.weight.detach().cpu().numpy().T.copy(),
            "fc2_b": self.fc2.bias.detach().cpu().numpy().copy(),
            "ln2_w": self.ln2.weight.detach().cpu().numpy().copy(),
            "ln2_b": self.ln2.bias.detach().cpu().numpy().copy(),
            "pi_w": self.pi.weight.detach().cpu().numpy().T.copy(),
            "pi_b": self.pi.bias.detach().cpu().numpy().copy(),
            "v_fc1_w": self.v_fc1.weight.detach().cpu().numpy().T.copy(),
            "v_fc1_b": self.v_fc1.bias.detach().cpu().numpy().copy(),
            "v_ln1_w": self.v_ln1.weight.detach().cpu().numpy().copy(),
            "v_ln1_b": self.v_ln1.bias.detach().cpu().numpy().copy(),
            "v_fc2_w": self.v_fc2.weight.detach().cpu().numpy().T.copy(),
            "v_fc2_b": self.v_fc2.bias.detach().cpu().numpy().copy(),
            "v_ln2_w": self.v_ln2.weight.detach().cpu().numpy().copy(),
            "v_ln2_b": self.v_ln2.bias.detach().cpu().numpy().copy(),
            "v_w": self.v.weight.detach().cpu().numpy().T.copy(),
            "v_b": self.v.bias.detach().cpu().numpy().copy(),
        }

    @classmethod
    def from_checkpoint(cls, data: dict, obs_size: int, n_actions: int) -> "Policy":
        state = data["state"]
        arch = data.get("arch") or ("legacy" if "body.0.weight" in state else "decoupled")
        policy = cls(obs_size, n_actions, hidden=data.get("hidden", 256), arch=arch)
        policy.load_state_dict(state)
        policy.eval()
        return policy


def _np_ln_silu(x: np.ndarray, gamma: np.ndarray, beta: np.ndarray) -> np.ndarray:
    mean = x.mean()
    diff = x - mean
    inv_std = 1.0 / np.sqrt(float((diff * diff).mean()) + 1e-5)
    h = diff * inv_std * gamma + beta
    return h / (1.0 + np.exp(-np.clip(h, -20.0, 20.0)))


def _np_forward(w: dict, obs: np.ndarray) -> tuple[np.ndarray, float]:
    if int(w["arch"]) == 0:
        h = np.tanh(obs @ w["w0"] + w["b0"])
        h = np.tanh(h @ w["w1"] + w["b1"])
        logits = h @ w["pi_w"] + w["pi_b"]
        val = float((h @ w["v_w"] + w["v_b"])[0])
        return logits, val
    hp = _np_ln_silu(obs @ w["fc1_w"] + w["fc1_b"], w["ln1_w"], w["ln1_b"])
    hp = _np_ln_silu(hp @ w["fc2_w"] + w["fc2_b"], w["ln2_w"], w["ln2_b"])
    logits = hp @ w["pi_w"] + w["pi_b"]
    hv = _np_ln_silu(obs @ w["v_fc1_w"] + w["v_fc1_b"], w["v_ln1_w"], w["v_ln1_b"])
    hv = _np_ln_silu(hv @ w["v_fc2_w"] + w["v_fc2_b"], w["v_ln2_w"], w["v_ln2_b"])
    val = float((hv @ w["v_w"] + w["v_b"])[0])
    return logits, val


def _worker(conn, env_specs: list[dict], seed_base: int, n_steps: int):
    """Plays rollouts of `n_steps` decisions with a pure-NumPy copy of the
    policy: no torch import, no lockstep IPC, and teacher() is only computed
    when imitation is active (`need_teacher`). Supports one or many stretches
    sharing a single headless Game instance to keep memory low."""
    from tools.rl.segment_env import SegmentEnv

    envs: list[SegmentEnv] = []
    shared_game = None
    for spec in env_specs:
        kw = dict(spec)
        if shared_game is not None:
            kw["game"] = shared_game
        e = SegmentEnv(**kw)
        if shared_game is None:
            shared_game = e.game
        envs.append(e)
    n_stretches = len(envs)
    rng = np.random.default_rng(seed_base)
    n_actions = envs[0].n_actions
    obs_size = envs[0].obs_size
    cur_idx = (seed_base // 10**5) % n_stretches
    env = envs[cur_idx]
    episode = 0
    obs = env.reset(seed=seed_base)
    while True:
        cmd, payload = conn.recv()
        if cmd == "close":
            break
        weights, beta, need_teacher, stretch_weights = payload
        probs_s = None
        if n_stretches > 1 and stretch_weights is not None:
            w_arr = np.asarray(stretch_weights, dtype=np.float64)
            s_w = float(w_arr.sum())
            if s_w > 0.0:
                probs_s = w_arr / s_w
        obs_b = np.zeros((n_steps, obs_size), np.float32)
        act_b = np.zeros(n_steps, np.int64)
        teach_b = np.full(n_steps, -1, np.int64)
        logp_b = np.zeros(n_steps, np.float32)
        val_b = np.zeros(n_steps, np.float32)
        rew_b = np.zeros(n_steps, np.float32)
        done_b = np.zeros(n_steps, np.float32)
        outcomes = []
        for t in range(n_steps):
            logits, value = _np_forward(weights, obs)
            ls = logits - float(logits.max())
            exps = np.exp(ls)
            s_exp = float(exps.sum())
            probs = exps / s_exp
            cdf = np.cumsum(probs)
            action = int(np.searchsorted(cdf, rng.random()))
            if action >= n_actions:
                action = n_actions - 1
            if need_teacher:
                teach = env.teacher()
                if teach >= 0 and beta > 0.0 and rng.random() < beta:
                    action = teach
                teach_b[t] = teach
            obs_b[t] = obs
            act_b[t] = action
            logp_b[t] = float(ls[action] - np.log(s_exp))
            val_b[t] = value
            obs, reward, done, info = env.step(action)
            rew_b[t] = reward
            done_b[t] = float(done)
            if done:
                outcomes.append((cur_idx, info["outcome"]))
                episode += 1
                if n_stretches > 1:
                    if probs_s is not None:
                        cur_idx = int(rng.choice(n_stretches, p=probs_s))
                    else:
                        cur_idx = int(rng.integers(n_stretches))
                    env = envs[cur_idx]
                obs = env.reset(seed=seed_base + episode)
        _, last_v = _np_forward(weights, obs)
        conn.send((obs_b, act_b, logp_b, val_b, rew_b, done_b, teach_b, last_v, outcomes))


class Workers:
    def __init__(self, env_kwargs: dict | list[dict], n: int, seed: int, n_steps: int):
        env_specs = [env_kwargs] if isinstance(env_kwargs, dict) else list(env_kwargs)
        # Prevent BLAS thread oversubscription (8 workers x 8 BLAS threads) in spawned workers
        prev_env = {}
        for var in ("VECLIB_MAXIMUM_THREADS", "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
            prev_env[var] = os.environ.get(var)
            os.environ[var] = "1"
        ctx = mp.get_context("spawn")
        self.conns, self.procs = [], []
        try:
            for i in range(n):
                a, b = ctx.Pipe()
                args = (b, env_specs, seed * 10**6 + i * 10**5, n_steps)
                proc = ctx.Process(target=_worker, args=args, daemon=True)
                proc.start()
                self.conns.append(a)
                self.procs.append(proc)
        finally:
            for var, val in prev_env.items():
                if val is None:
                    os.environ.pop(var, None)
                else:
                    os.environ[var] = val

    def rollout(
        self,
        weights: dict,
        beta: float = 0.0,
        need_teacher: bool = False,
        stretch_weights: list[float] | None = None,
    ) -> list:
        payload = (weights, beta, need_teacher, stretch_weights)
        for c in self.conns:
            c.send(("rollout", payload))
        return [c.recv() for c in self.conns]

    def close(self):
        for c in self.conns:
            c.send(("close", None))
        for p in self.procs:
            p.join(timeout=5)


@dataclass
class Config:
    total_steps: int = 600_000  # PPO's agent decisions over all workers
    n_envs: int = 8
    n_steps: int = 256  # per worker and update
    epochs: int = 4
    minibatch: int = 512
    lr: float = 3e-4
    lr_end_frac: float = 0.1  # anneal lr linearly to lr * lr_end_frac
    gamma: float = 0.99
    lam: float = 0.95
    clip: float = 0.2
    ent_coef: float = 0.012
    ent_coef_end: float = 0.002  # sharper policy at end of training for stochastic eval
    vf_coef: float = 0.5
    target_kl: float = 0.03
    seed: int = 0
    hidden: int = 256  # units per hidden layer
    arch: str = "decoupled"
    route_bias: float = 3.0  # initial logit of the route action, if the env has one (see Policy)
    route_anchor: float = 0.0  # gentle NLL anchor toward ROUTE action to prevent OOD spurious overrides
    critic_warmup: int = 0  # initial updates training only the critic (stabilizes multi-stretch PPO)
    weight_decay: float = 0.0  # L2 regularization on weights (helps generalization across stretches)
    init_model: str | None = None  # optional checkpoint path to warm-start policy weights
    # Imitation first (DAgger): rounds of play, the teacher's share of the moves
    # falling from 1 to 0, each followed by fitting the policy to all the
    # teacher's moves so far; then PPO keeps an imitation loss, falling too
    bc_rounds: int = 4
    bc_steps: int = 40_000  # decisions per round
    bc_epochs: int = 3
    bc_rows: int = 200_000  # the newest labelled observations kept
    bc_coef: float = 0.5  # weight of the imitation loss in PPO, at its start ...
    bc_coef_end: float = 0.05  # ... and at its end


def _log_outcomes(log, label: str, outcomes: list, t0: float) -> tuple[float, float]:
    recent = outcomes[-200:]
    if recent:
        share = {k: recent.count(k) / len(recent) for k in ("goal", "death", "timeout")}
        log(
            f"[{label}] {time.time() - t0:6.1f}s  last {len(recent)} episodes: "
            f"goal {share['goal']:.0%}  death {share['death']:.0%}  timeout {share['timeout']:.0%}"
        )
        return share["goal"], share["death"]
    return 0.0, 1.0


def _imitate(policy: Policy, workers: Workers, cfg: Config, log, t0: float) -> None:
    """DAgger: play with the teacher's moves mixed in, fit the policy to the
    teacher's move at every observation that has one, repeat."""
    opt = torch.optim.Adam(policy.parameters(), lr=1e-3)
    data_obs: list = []
    data_act: list = []
    per_round = max(1, cfg.bc_steps // (cfg.n_envs * cfg.n_steps))
    for r in range(cfg.bc_rounds):
        beta = 1.0 - r / max(1, cfg.bc_rounds - 1) if cfg.bc_rounds > 1 else 0.0
        outcomes: list = []
        for _ in range(per_round):
            weights = policy.export_numpy()
            for p in workers.rollout(weights, beta, need_teacher=True):
                obs_b, teach_b = p[0], p[6]
                keep = teach_b >= 0
                data_obs.append(obs_b[keep].astype(np.float16))
                data_act.append(teach_b[keep])
                outcomes.extend(o for _, o in p[8])
        obs_all = np.concatenate(data_obs)[-cfg.bc_rows :]
        act_all = np.concatenate(data_act)[-cfg.bc_rows :]
        data_obs, data_act = [obs_all], [act_all]
        x, y = torch.as_tensor(obs_all), torch.as_tensor(act_all)
        idx = np.arange(len(y))
        hits = 0
        for _epoch in range(cfg.bc_epochs):
            np.random.shuffle(idx)
            hits = 0
            for s in range(0, len(idx), cfg.minibatch):
                mb = torch.as_tensor(idx[s : s + cfg.minibatch])
                logits, _ = policy(x[mb].float())
                loss = nn.functional.cross_entropy(logits, y[mb])
                opt.zero_grad()
                loss.backward()
                opt.step()
                hits += int((logits.argmax(-1) == y[mb]).sum())
        log(
            f"[imitate] round {r + 1}/{cfg.bc_rounds}: teacher plays {beta:.0%}, {len(y):,} moves, "
            f"policy agrees on {hits / max(1, len(y)):.0%}"
        )
        _log_outcomes(log, "imitate", outcomes, t0)


def train(env_kwargs: dict | list[dict], cfg: Config, log=print) -> Policy:
    from tools.rl.segment_env import SegmentEnv

    torch.manual_seed(cfg.seed)
    torch.set_num_threads(min(4, os.cpu_count() or 1))  # workers wait during updates and never use torch
    env_specs = [env_kwargs] if isinstance(env_kwargs, dict) else list(env_kwargs)
    if not env_specs:
        raise ValueError("train() requires at least one env spec")
    # Plan/cache every stretch's route and guide once before workers read them, sharing one Game instance
    shared_game = None
    first_env = None
    for spec in env_specs:
        kw = dict(spec)
        if shared_game is not None:
            kw["game"] = shared_game
        e = SegmentEnv(**kw)
        if shared_game is None:
            shared_game = e.game
            first_env = e
    assert first_env is not None
    route = first_env.actions[-1] is None
    if cfg.init_model:
        ckpt = torch.load(cfg.init_model, weights_only=True)
        policy = Policy.from_checkpoint(ckpt, first_env.obs_size, first_env.n_actions)
        policy.train()
    else:
        policy = Policy(
            first_env.obs_size,
            first_env.n_actions,
            hidden=cfg.hidden,
            route_bias=cfg.route_bias if route else None,
            arch=cfg.arch,
        )
    workers = Workers(env_specs, cfg.n_envs, cfg.seed, cfg.n_steps)
    n, t_len = cfg.n_envs, cfg.n_steps
    n_stretches = len(env_specs)
    need_teacher = cfg.bc_rounds > 0
    t0 = time.time()
    best_score = (-1.0, -1.0)  # (goal_rate, -death_rate)
    best_state: dict | None = None
    per_stretch: list[deque] = [deque(maxlen=60) for _ in range(n_stretches)]
    try:
        if cfg.bc_rounds > 0:
            _imitate(policy, workers, cfg, log, t0)
        opt = torch.optim.AdamW(policy.parameters(), lr=cfg.lr, eps=1e-5, weight_decay=cfg.weight_decay)
        updates = max(1, cfg.total_steps // (n * t_len))
        outcomes: list = []
        route_act_idx = first_env.n_actions - 1 if route else -1
        for update in range(1, updates + 1):
            frac = (update - 1) / max(1, updates - 1)
            lr_now = cfg.lr * (1.0 - (1.0 - cfg.lr_end_frac) * frac)
            for pg in opt.param_groups:
                pg["lr"] = lr_now
            ent_coef = cfg.ent_coef + (cfg.ent_coef_end - cfg.ent_coef) * frac
            bc_coef = cfg.bc_coef + (cfg.bc_coef_end - cfg.bc_coef) * frac if need_teacher else 0.0
            critic_only = update <= cfg.critic_warmup

            stretch_weights = None
            if n_stretches > 1:
                stretch_weights = []
                for buf in per_stretch:
                    if len(buf) < 8:
                        stretch_weights.append(1.0)
                    else:
                        gr = sum(o == "goal" for o in buf) / len(buf)
                        stretch_weights.append(max(0.6, 1.2 - 0.6 * gr))

            weights = policy.export_numpy()
            parts = workers.rollout(weights, 0.0, need_teacher=need_teacher, stretch_weights=stretch_weights)
            # (time, worker) arrays, as one batched environment would give them
            obs_b, act_b, logp_b, val_b, rew_b, done_b, teach_b = (np.stack([p[k] for p in parts], 1) for k in range(7))
            last_v = np.array([p[7] for p in parts], np.float32)
            for p in parts:
                for s_idx, out_k in p[8]:
                    outcomes.append(out_k)
                    per_stretch[s_idx].append(out_k)
            adv = np.zeros_like(rew_b)
            gae = np.zeros(n, np.float32)
            next_v = last_v
            for t in reversed(range(t_len)):
                nonterminal = 1.0 - done_b[t]
                delta = rew_b[t] + cfg.gamma * next_v * nonterminal - val_b[t]
                gae = delta + cfg.gamma * cfg.lam * nonterminal * gae
                adv[t] = gae
                next_v = val_b[t]
            ret = adv + val_b

            b_obs = torch.as_tensor(obs_b.reshape(-1, obs_b.shape[-1]))
            b_act = torch.as_tensor(act_b.ravel())
            b_teach = torch.as_tensor(teach_b.ravel())
            b_logp = torch.as_tensor(logp_b.ravel())
            b_val = torch.as_tensor(val_b.ravel())
            b_adv = torch.as_tensor(adv.ravel())
            b_ret = torch.as_tensor(ret.ravel())
            idx = np.arange(len(b_act))
            stop_kl = False
            for _ in range(cfg.epochs):
                if stop_kl:
                    break
                np.random.shuffle(idx)
                for s in range(0, len(idx), cfg.minibatch):
                    mb = torch.as_tensor(idx[s : s + cfg.minibatch])
                    logits, value = policy(b_obs[mb])
                    dist = torch.distributions.Categorical(logits=logits)
                    logp = dist.log_prob(b_act[mb])
                    log_ratio = logp - b_logp[mb]
                    ratio = log_ratio.exp()
                    with torch.no_grad():
                        approx_kl = float(((ratio - 1.0) - log_ratio).mean())
                    if cfg.target_kl > 0 and approx_kl > cfg.target_kl:
                        stop_kl = True
                        break
                    v_clipped = b_val[mb] + (value - b_val[mb]).clamp(-cfg.clip, cfg.clip)
                    vf = 0.5 * torch.max((value - b_ret[mb]) ** 2, (v_clipped - b_ret[mb]) ** 2).mean()
                    if critic_only:
                        loss = cfg.vf_coef * vf
                    else:
                        a = b_adv[mb]
                        a = (a - a.mean()) / (a.std() + 1e-8)
                        pg_loss = -torch.min(ratio * a, ratio.clamp(1 - cfg.clip, 1 + cfg.clip) * a).mean()
                        loss = pg_loss + cfg.vf_coef * vf - ent_coef * dist.entropy().mean()
                        if cfg.route_anchor > 0 and route_act_idx >= 0:
                            logp_route = torch.log_softmax(logits, dim=-1)[:, route_act_idx]
                            loss = loss - cfg.route_anchor * logp_route.mean()
                        if bc_coef > 0:
                            taught = b_teach[mb] >= 0
                            if bool(taught.any()):
                                loss = loss + bc_coef * nn.functional.cross_entropy(logits[taught], b_teach[mb][taught])
                    opt.zero_grad()
                    loss.backward()
                    nn.utils.clip_grad_norm_(policy.parameters(), 0.5)
                    opt.step()

            if update % 10 == 0 or update == updates:
                g_rate, d_rate = _log_outcomes(log, f"ppo {update * n * t_len:>8,}", outcomes, t0)
                if n_stretches > 1 and all(len(buf) > 0 for buf in per_stretch):
                    rates = [sum(o == "goal" for o in buf) / len(buf) for buf in per_stretch]
                    deaths = [sum(o == "death" for o in buf) / len(buf) for buf in per_stretch]
                    g_rate = sum(rates) / len(rates)
                    d_rate = sum(deaths) / len(deaths)
                    log(
                        f"  [stretches {n_stretches}] mean goal {g_rate:.0%}  "
                        f"min {min(rates):.0%}  max {max(rates):.0%}"
                    )
                if update >= updates // 3 and len(outcomes) >= 100:
                    sc = (g_rate, -d_rate)
                    if sc >= best_score:
                        best_score = sc
                        best_state = {k: v.detach().cpu().clone() for k, v in policy.state_dict().items()}
        # Keep the best rolling checkpoint if final update dipped meaningfully
        if best_state is not None and len(outcomes) >= 100:
            if n_stretches > 1 and all(len(buf) > 0 for buf in per_stretch):
                final_g = sum(sum(o == "goal" for o in buf) / len(buf) for buf in per_stretch) / n_stretches
            else:
                recent = outcomes[-200:]
                final_g = recent.count("goal") / len(recent)
            if best_score[0] > final_g + 0.02:
                policy.load_state_dict(best_state)
    finally:
        workers.close()
    return policy
