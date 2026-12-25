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
from scripts import boss as bossfight  # noqa: E402
from scripts.boss import Boss  # noqa: E402
from scripts.boss_policy import CHOICES, KINDS, MOVES  # noqa: E402
from scripts.training_env import _SilentAudio, _SilentReplay  # noqa: E402

LEVEL = 42
LIVES = 3
LIMIT = 150 * 60  # frames


class BlockingBoss(Boss):
    """The Gatekeeper before PR 211, whom Tom found too hard: only a dazed boss can be hit."""

    def strike(self) -> bool:
        return self.state == "dazed" and super().strike()


BOSSES = {"script": Boss, "blocking": BlockingBoss, **KINDS}
_game: Optional[Game] = None


def game() -> Game:
    global _game
    if _game is None:
        pygame.init()
        _game = Game(fullscreen=False, audio=_SilentAudio(), replay=_SilentReplay(), level=LEVEL)
        _game.load_level(LEVEL, lives=LIVES)
        _game.player.FEEDBACK = False
    return _game


def play(
    kind: str, ninja: Any, brain: Any = None, on_tick: Optional[Callable] = None, limit: int = LIMIT, seed: int = 0
) -> dict:
    """One fight from the gate to his last hit or the ninja's; what happened in it."""
    g = game()
    g.boss_beaten, g.boss_met = False, True  # (met: the short entrance)
    g.load_level(LEVEL, lives=LIVES, respawn=True)
    g.loads = seed
    spec = g.tilemap.boss
    cls = BOSSES[kind]
    g.boss = b = cls(g, spec, brain) if kind in KINDS else cls(g, spec)
    p = g.player
    p.pos[:] = [b.arena.left + 8.0, b.arena.bottom - 15.0]
    p.dashing = p.invulnerable = 0
    p.velocity[:] = [0.0, 0.0]
    p.flip = False
    taken: Counter = Counter()
    picks: Counter = Counter()
    before = ""
    frame = 0
    lives, hp = p.lives, b.hp
    while frame < limit:
        ninja.act(g)
        g.tick += 1
        g.screenshake = g.hitstop = 0
        g.projectiles.update(g.tilemap, g.players, g.enemies)
        p.update(g.tilemap, (g.movement[1] - g.movement[0], 0))
        b.update(g.players)
        for heart in g.cm.hearts[:]:
            if p.rect().colliderect(heart.rect):
                g.cm.hearts.remove(heart)
                p.lives = min(LIVES, p.lives + 1)
        g.particles.clear()
        g.sparks.clear()
        g.popups.clear() if hasattr(g, "popups") else None
        frame += 1
        if b.state != before:
            before = b.state
            picks[before] += 1
        if on_tick is not None:
            on_tick(lives - p.lives, hp - b.hp)
        if p.lives < lives:
            taken[b.state] += 1
        lives, hp = p.lives, b.hp
        if b.beaten or p.lives <= 0 or g.dead:
            break
    return {"win": b.beaten, "timeout": not b.beaten and p.lives > 0 and not g.dead, "frames": frame,
            "lives": max(0, p.lives), "hp": b.hp, "taken": taken, "picks": picks}  # fmt: skip


__all__ = ["BOSSES", "CHOICES", "LIVES", "MOVES", "bossfight", "game", "play"]
