from __future__ import annotations

import multiprocessing as mp
import random
import time
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np

from scripts.training_env import TrainingEnv


def _worker_run(env_kwargs: Dict[str, Any], steps: int, queue: mp.Queue) -> None:
    """Worker function for one-shot throughput benchmarks."""
    env = TrainingEnv(**env_kwargs)
    env.reset()

    total_reward = 0.0
    obs_count = 0
    n_act = env.n_actions - 1

    for _ in range(steps):
        action = random.randint(0, n_act)
        _obs, reward, done, _info = env.step(action)
        total_reward += reward
        obs_count += 1
        if done:
            env.reset()

    queue.put({"reward": total_reward, "steps": obs_count})


def _vec_worker(conn: Any, env_kwargs: Dict[str, Any], seed_base: int) -> None:
    """Persistent worker loop for VecTrainingEnv (zero process-spawn overhead per batch)."""
    env = TrainingEnv(**env_kwargs)
    episode = 0
    while True:
        cmd, payload = conn.recv()
        if cmd == "close":
            break
        elif cmd == "reset":
            seed = payload if payload is not None else seed_base + episode
            obs = env.reset(seed=seed)
            conn.send(obs)
        elif cmd == "step":
            obs, reward, done, info = env.step(int(payload))
            if done:
                episode += 1
                info["terminal_obs"] = obs
                obs = env.reset(seed=seed_base + episode)
            conn.send((obs, reward, done, info))
        elif cmd == "spaces":
            conn.send((env.obs_size, env.n_actions))


class VecTrainingEnv:
    """Persistent multiprocessing vectorized wrapper over ``TrainingEnv``.

    Keeps worker processes alive across episodes and rollouts, automatically
    resetting finished environments and returning stacked NumPy arrays.
    """

    def __init__(
        self,
        num_envs: int = 4,
        env_kwargs: Dict[str, Any] | None = None,
        seed: int = 0,
    ) -> None:
        self.num_envs = max(1, int(num_envs))
        base_kwargs = dict(env_kwargs or {})
        base_kwargs.setdefault("obs_mode", "vector")
        base_kwargs.setdefault("shaped_rewards", True)

        ctx = mp.get_context("spawn")
        self._conns: List[Any] = []
        self._procs: List[Any] = []
        for i in range(self.num_envs):
            parent_c, child_c = ctx.Pipe()
            kw = dict(base_kwargs)
            kw["seed"] = seed * 10_000 + i * 1_000
            proc = ctx.Process(target=_vec_worker, args=(child_c, kw, kw["seed"]), daemon=True)
            proc.start()
            self._conns.append(parent_c)
            self._procs.append(proc)

        self._conns[0].send(("spaces", None))
        self.obs_size, self.n_actions = self._conns[0].recv()

    def reset(self) -> np.ndarray:
        for c in self._conns:
            c.send(("reset", None))
        return np.stack([c.recv() for c in self._conns], axis=0)

    def step(self, actions: Sequence[int]) -> Tuple[np.ndarray, np.ndarray, np.ndarray, List[Dict[str, Any]]]:
        for c, a in zip(self._conns, actions):
            c.send(("step", int(a)))
        results = [c.recv() for c in self._conns]
        obs = np.stack([r[0] for r in results], axis=0)
        rewards = np.array([r[1] for r in results], dtype=np.float32)
        dones = np.array([r[2] for r in results], dtype=np.bool_)
        infos = [r[3] for r in results]
        return obs, rewards, dones, infos

    def close(self) -> None:
        for c in self._conns:
            try:
                c.send(("close", None))
            except Exception:
                pass
        for p in self._procs:
            p.join(timeout=3)


class BatchSimulation:
    """Manages parallel execution of TrainingEnv instances (benchmark utility)."""

    def __init__(self, num_envs: int = 4, level_id: int = 0):
        self.num_envs = num_envs
        self.level_id = level_id

    def run_batch(self, steps_per_env: int = 1000) -> Dict[str, Any]:
        ctx = mp.get_context("spawn")
        queue: Any = ctx.Queue()
        processes = []

        start_time = time.perf_counter()

        for i in range(self.num_envs):
            p = ctx.Process(
                target=_worker_run,
                args=({"seed": 42 + i, "level_id": self.level_id}, steps_per_env, queue),
            )
            processes.append(p)
            p.start()

        results = [queue.get() for _ in range(self.num_envs)]
        for p in processes:
            p.join()

        total_time = time.perf_counter() - start_time
        total_steps = sum(r["steps"] for r in results)

        return {
            "total_steps": total_steps,
            "wall_time": total_time,
            "sps": total_steps / total_time if total_time > 0 else 0.0,
            "results": results,
        }


if __name__ == "__main__":
    batch = BatchSimulation(num_envs=4)
    stats = batch.run_batch(steps_per_env=500)
    print(f"Batch Run: {stats['total_steps']} steps in {stats['wall_time']:.2f}s")
    print(f"Throughput: {stats['sps']:.2f} steps/sec")
