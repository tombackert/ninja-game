"""Pure-NumPy runtime for SegmentEnv RL policies (zero PyTorch dependency).

Exports trained PyTorch `.pt` checkpoints into compact `.npz` files that load
in milliseconds and run inference in < 0.15 ms per decision without importing
PyTorch. Used by evaluation, watch, and `tools.worlds.check --combat`.
"""

from __future__ import annotations

import json
import os
from typing import Any

import numpy as np

DEFAULT_GENERALIST_NPZ = os.path.join("data", "models", "route_combat_generalist.npz")
EVAL_SEED_BASE = 10**9


def _np_ln_silu(x: np.ndarray, gamma: np.ndarray, beta: np.ndarray) -> np.ndarray:
    mean = x.mean()
    diff = x - mean
    inv_std = 1.0 / np.sqrt(float((diff * diff).mean()) + 1e-5)
    h = diff * inv_std * gamma + beta
    return h / (1.0 + np.exp(-np.clip(h, -20.0, 20.0)))


def np_forward(w: dict[str, np.ndarray], obs: np.ndarray) -> tuple[np.ndarray, float]:
    """Pure-NumPy forward pass matching `tools.rl.ppo.Policy.forward`."""
    if int(w["arch"]) == 0:
        h = np.tanh(obs @ w["w0"] + w["b0"])
        h = np.tanh(h @ w["w1"] + w["b1"])
        logits = h @ w["pi_w"] + w["pi_b"]
        val = float((h @ w["v_w"] + w["v_b"])[0]) if "v_w" in w else 0.0
        return logits, val
    hp = _np_ln_silu(obs @ w["fc1_w"] + w["fc1_b"], w["ln1_w"], w["ln1_b"])
    hp = _np_ln_silu(hp @ w["fc2_w"] + w["fc2_b"], w["ln2_w"], w["ln2_b"])
    logits = hp @ w["pi_w"] + w["pi_b"]
    if "v_fc1_w" in w:
        hv = _np_ln_silu(obs @ w["v_fc1_w"] + w["v_fc1_b"], w["v_ln1_w"], w["v_ln1_b"])
        hv = _np_ln_silu(hv @ w["v_fc2_w"] + w["v_fc2_b"], w["v_ln2_w"], w["v_ln2_b"])
        val = float((hv @ w["v_w"] + w["v_b"])[0])
    else:
        val = 0.0
    return logits, val


class NumpySegmentPolicy:
    """Pure-NumPy SegmentEnv policy loaded from `.npz` (or lazily from `.pt`)."""

    def __init__(self, weights: dict[str, np.ndarray], meta: dict[str, Any] | None = None):
        self.weights = weights
        self.meta = dict(meta or {})
        self.n_actions = int(weights["pi_b"].shape[0])
        in_key = "w0" if int(weights["arch"]) == 0 else "fc1_w"
        self.obs_size = int(weights[in_key].shape[0])

    def forward(self, obs: np.ndarray) -> tuple[np.ndarray, float]:
        return np_forward(self.weights, obs)

    def act(self, obs: np.ndarray, greedy: bool = False, rng: np.random.Generator | None = None) -> int:
        logits, _ = np_forward(self.weights, obs)
        if greedy:
            return int(np.argmax(logits))
        ls = logits - float(logits.max())
        exps = np.exp(ls)
        cdf = np.cumsum(exps / float(exps.sum()))
        u = rng.random() if rng is not None else float(np.random.random())
        a = int(np.searchsorted(cdf, u))
        return self.n_actions - 1 if a >= self.n_actions else a

    def save(self, path: str, actor_only: bool = True) -> str:
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        arrays: dict[str, Any] = {}
        for k, v in self.weights.items():
            if actor_only and k.startswith("v_"):
                continue
            arrays[k] = v
        arrays["meta_json"] = np.array(json.dumps(self.meta))
        np.savez_compressed(path, **arrays)
        return path

    @classmethod
    def load(cls, path: str, obs_size: int | None = None, n_actions: int | None = None) -> "NumpySegmentPolicy":
        if path.endswith(".npz"):
            with np.load(path, allow_pickle=False) as data:
                meta = json.loads(str(data["meta_json"].item())) if "meta_json" in data.files else {}
                weights = {k: data[k].copy() for k in data.files if k != "meta_json"}
            return cls(weights, meta)
        # Fallback: load a PyTorch .pt checkpoint lazily
        import torch

        from tools.rl.ppo import Policy

        torch.set_num_threads(1)
        ckpt = torch.load(path, weights_only=True)
        state = ckpt["state"]
        arch = ckpt.get("arch") or ("legacy" if "body.0.weight" in state else "decoupled")
        in_dim = obs_size or int(state["body.0.weight" if arch == "legacy" else "fc1.weight"].shape[1])
        out_dim = n_actions or int(state["pi.bias"].shape[0])
        policy = Policy.from_checkpoint(ckpt, in_dim, out_dim)
        meta = {
            "env": ckpt.get("env", {}),
            "stretches": ckpt.get("stretches"),
            "hidden": ckpt.get("hidden", policy.hidden),
            "arch": arch,
            "obs_size": in_dim,
            "n_actions": out_dim,
        }
        return cls(policy.export_numpy(), meta)


def export_checkpoint(pt_path: str, npz_path: str | None = None, actor_only: bool = True) -> str:
    """Convert a `.pt` checkpoint into a compact `.npz` pure-NumPy policy."""
    if npz_path is None:
        base = pt_path[:-3] if pt_path.endswith(".pt") else pt_path
        npz_path = f"{base}.npz"
    pol = NumpySegmentPolicy.load(pt_path)
    return pol.save(npz_path, actor_only=actor_only)
