#!/usr/bin/env python3
"""One benchmark session of the GPU renderer: a real window, HD graphics off and on.

Started by `python -m tools.bench --windows` (and `--save`) in a fresh
process per session, as session.py is for the headless suite:

    python tools/bench/gpu.py --root <game root> --out result.json

Plays the same slice of a level with HD graphics off and on, turn by turn
(off, on, on, off), so drift of the machine hits both alike. A frame's time is
update + render + the wait until the GPU has finished it (a one-pixel
read-back). It is not presented: the compositor would hold the frame until the
next refresh. The first frame of a level is timed with empty texture caches:
that is when the art is scaled and uploaded.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

if __package__:
    from . import session as smod
else:  # started as a script, before main() moves sys.path[0] to the game root
    import session as smod

SLICES = {"sky": (6, "best", 100), "cave": (9, "dev", 100), "water": (25, "best", 1000)}
MODES = {"sd": False, "hd": True}
TURNS = ("sd", "hd", "hd", "sd")
FRAMES = 240  # per turn


class GpuSession(smod.Session):
    def __init__(self) -> None:
        super().__init__(quick=True)

    def boot(self, t0: float) -> None:
        import pygame

        from scripts import gpu_renderer, state_manager
        from scripts.displayManager import WINDOW_SIZE
        from scripts.settings import settings

        self.pg, self.sm_mod, self.settings = pygame, state_manager, settings
        pygame.init()
        self.screen = gpu_renderer.init(WINDOW_SIZE, "Ninja Game (benchmark)", vsync=False)
        if self.screen is None:
            raise RuntimeError("no GPU renderer on this machine")
        self.ctx = gpu_renderer.context()
        self.pixel = pygame.Surface((1, 1), 0, 32)
        self.Run = smod.load_run_class()
        self.sm = state_manager.StateManager()
        self.sm.set(state_manager.MenuState())
        self.step()

    def step(self, actions=(), kind=None, level=None, log=None) -> dict:
        sm = self.sm
        t0 = smod.clock()
        sm.handle_actions(list(actions))
        self.app_transitions()
        sm.update(smod.DT)
        t1 = smod.clock()
        sm.render(self.screen)
        t2 = smod.clock()
        self.ctx.bind_target(None)
        self.ctx.renderer.to_surface(self.pixel, self.pixel.get_rect())
        t3 = smod.clock()
        self.ctx._frame_id += 1  # (present() counts the frames the texture cache goes by)
        self.pg.event.get()  # a real window must be pumped
        return {"ms": (t3 - t0) * 1000, "render": (t2 - t1) * 1000, "gpu_wait": (t3 - t2) * 1000}

    def first_frame(self, level: int) -> float:
        """The longest frame until a level shows for the first time: the first one
        builds it, the second one draws it, with every image new to the GPU."""
        try:
            from scripts import hd

            hd._TWINS.clear()
        except ImportError:  # an older version
            pass
        self.ctx.clear_caches()
        self.settings.selected_level = level
        self.sm.set(self.sm_mod.GameState())
        return max(self.step()["ms"] for _ in range(2))

    def game_over(self) -> list[dict]:
        """The grey picture closing in on the ninja, up to the Game Over screen."""
        gs, *_ = self._prepare_slice(*SLICES["sky"])
        gs.game.player.lives = 0
        rows = []
        while self.sm.current is gs and len(rows) < FRAMES:
            rows.append(self.step())
        return rows[:-1]  # (the last one builds the next screen)

    def duel(self) -> list[dict]:
        """Two computer fighters in the arena with the most moving parts."""
        from scripts.duel.duel_state import DuelGameState

        self.seed(0)
        self.sm.set(DuelGameState(arena_id=2, showcase=True))
        for _ in range(120):  # past the countdown
            self.step()
        return [self.step() for _ in range(FRAMES)]

    def turn(self, name: str) -> list[dict]:
        level, kind, skip = SLICES[name]
        gs, run, recorded, tick = self._prepare_slice(level, kind, skip)
        player, rows = gs.game.player, []
        for _ in range(FRAMES):
            smod.keep_alive(player)
            actions: list = []
            if not gs.game.dead and not getattr(gs.game, "hitstop", 0):
                run.resync(tick, player)
                run.feed(tick, player, gs.game.movement, gs.game.audio)
                actions = recorded.get(tick, [])
                tick += 1
            rows.append(self.step(actions))
            if self.sm.current is not gs:
                break
        return rows

    def compare(self) -> None:
        rows: dict[tuple[str, str], list[dict]] = {}
        first: dict[str, list[float]] = {mode: [] for mode in MODES}
        for name, (level, *_) in SLICES.items():
            self.first_frame(level)  # not counted: reads the world's files
            for mode in TURNS:
                self.settings._hd_graphics = MODES[mode]
                first[mode].append(self.first_frame(level))
                rows.setdefault((name, mode), []).extend(self.turn(name))
        for name, play in (("game_over", self.game_over), ("duel", self.duel)):
            for mode in TURNS:
                self.settings._hd_graphics = MODES[mode]
                play()  # not counted: uploads the images
                rows.setdefault((name, mode), []).extend(play())
        for (name, mode), frames in rows.items():
            ms = [r["ms"] for r in frames]
            self.metrics[f"gpu.{name}.{mode}_p50_ms"] = smod.pct(ms, 0.5)
            self.metrics[f"gpu.{name}.{mode}_p99_ms"] = smod.pct(ms, 0.99)
            self.detail[f"{name}-{mode}"] = {
                "frames": len(ms),
                "render_p50_ms": smod.pct([r["render"] for r in frames], 0.5),
                "gpu_wait_p50_ms": smod.pct([r["gpu_wait"] for r in frames], 0.5),
                "max_ms": max(ms),
            }
        for mode, times in first.items():
            self.metrics[f"gpu.first_frame.{mode}_ms"] = max(times)


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--root", required=True, help="game root to run in (a sandbox or a checkout)")
    ap.add_argument("--out", required=True, help="where to write the JSON result")
    args = ap.parse_args()
    out = os.path.abspath(args.out)
    os.chdir(args.root)  # the game loads data/ relative to its root
    sys.path[0] = os.path.abspath(args.root)  # replaces this script's directory
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    os.environ["NINJA_GAME_TESTING"] = "0"
    os.environ.setdefault("NINJA_LOG_LEVEL", "WARN")
    s = GpuSession()
    s.scenario("gpu_window", s.boot, 0.0)
    if not s.errors:
        s.scenario("gpu", s.compare)
    env = smod.environment(s.pg) if hasattr(s, "pg") else {}
    result = {"metrics": s.metrics, "detail": s.detail, "fingerprint": {}, "errors": s.errors, "env": env}
    with open(out, "w") as f:
        json.dump({**result, "quick": False, "wakes": s.wakes}, f, indent=1)


if __name__ == "__main__":
    main()
