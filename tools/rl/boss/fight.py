"""The real game, without picture and sound, for one boss fight after another."""

from __future__ import annotations

import os
from collections import Counter
from typing import Any, Callable, Optional

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

import pygame  # noqa: E402

from game import Game  # noqa: E402
from scripts.guardians import GUARDIANS  # noqa: E402
from scripts.training_env import _SilentAudio, _SilentReplay  # noqa: E402

LEVELS = {"gatekeeper": 42, "deep_warden": 43, "rock_warden": 44, "fire_warden": 45, "tide_warden": 46,
          "king_warden": 47, "lamp_warden": 48, "serpent_warden": "serpent"}  # fmt: skip
LIVES = 3
LIMIT = 150 * 60  # frames
TRIES = 3  # fights in a row in which a guardian keeps what he learned

_game: Optional[Game] = None


def game(kind: str = "gatekeeper") -> Game:
    global _game
    if _game is None:
        pygame.init()
        _game = Game(fullscreen=False, audio=_SilentAudio(), replay=_SilentReplay(), level=LEVELS[kind])
        _game.load_level(LEVELS[kind], lives=LIVES)
    return _game


def play(
    kind: str,
    ninja: Any,
    brain: Any = None,
    on_tick: Optional[Callable] = None,
    limit: int = LIMIT,
    seed: int = 0,
    again: bool = False,
) -> dict:
    """One fight from the gate to his last hit or the ninja's; what happened in it.

    `again`: the ninja lost to him before, and he remembers."""
    g = game(kind)
    g.boss_beaten, g.boss_met = False, True  # (met: the short entrance)
    if not again:
        g.boss_memory = None
    g.load_level(LEVELS[kind], lives=LIVES, respawn=True)
    g.level = LEVELS[kind]
    g.loads = seed
    if kind in GUARDIANS:
        g.boss = GUARDIANS[kind](g, g.tilemap.boss, brain)
    b, p = g.boss, g.player
    p.FEEDBACK = on_tick is not None and getattr(on_tick, "feedback", False)
    p.pos[:] = [b.arena.left + 8.0, b.arena.bottom - 15.0]
    p.dashing = p.invulnerable = 0
    p.velocity[:] = [0.0, 0.0]
    p.flip = False
    taken: Counter = Counter()
    picks: Counter = Counter()
    gave: Counter = Counter()
    before, step = "", -1
    frame = 0
    lives, hp = p.lives, b.hp
    while frame < limit:
        ninja.act(g)
        g.tick += 1
        g.screenshake = g.hitstop = 0
        g.hazards.update(g.players)
        g.projectiles.update(g.tilemap, g.players, g.enemies)
        p.update(g.tilemap, (g.movement[1] - g.movement[0], 0))
        state = b.state
        b.update(g.players)
        for heart in g.cm.hearts[:]:
            if p.rect().colliderect(heart.rect):
                g.cm.hearts.remove(heart)
                p.lives = min(LIVES, p.lives + 1)
        g.particles.clear()
        g.sparks.clear()
        frame += 1
        if kind not in GUARDIANS:
            if b.state != before:
                before = b.state
                picks[before] += 1
        elif b.step != step:
            step = b.step
            picks[b.attack] += 1
        if on_tick is not None:
            on_tick(lives - p.lives, hp - b.hp)
        if p.lives < lives:
            taken[f"{b.attack} {b.state} {b.phase}" if kind in GUARDIANS else state] += 1
        if b.hp < hp:
            gave[state] += 1
        lives, hp = p.lives, b.hp
        if b.beaten or p.lives <= 0 or g.dead:
            break
    return {"win": b.beaten, "timeout": not b.beaten and p.lives > 0 and not g.dead, "frames": frame,
            "lives": max(0, p.lives), "hp": b.hp, "hits": b.HITS - b.hp, "taken": taken, "picks": picks,
            "gave": gave}  # fmt: skip


__all__ = ["LEVELS", "LIMIT", "LIVES", "TRIES", "game", "play"]
