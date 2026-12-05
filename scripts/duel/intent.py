"""What a human fighter wants, turned into Shadow Duel actions.

A person presses keys on any frame, the duel runs one discrete action per
tick (scripts/duel/actions.py). `DuelIntent` holds the held movement and
buffers each press for a few ticks until the fighter can act on it (a
slash while the katana cools down fires when it is ready). The live duel
(scripts/duel/duel_state.py) keeps one for the player at the keyboard; the
multiplayer duel server (scripts/duel/net_game.py) one per player, fed by
their inputs, so both pick actions by the same rules.
"""

from __future__ import annotations

from typing import Tuple

from scripts.duel.actions import (
    ACT_DASH_LEFT,
    ACT_DASH_RIGHT,
    ACT_IDLE,
    ACT_JUMP,
    ACT_JUMP_SLASH,
    ACT_LEFT,
    ACT_LEFT_JUMP,
    ACT_RIGHT,
    ACT_RIGHT_JUMP,
    ACT_ROLL_LEFT,
    ACT_ROLL_RIGHT,
    ACT_SLASH_LEFT,
    ACT_SLASH_RIGHT,
    ACT_STAR_LEFT,
    ACT_STAR_RIGHT,
)
from scripts.duel.sim import PW, DuelSim

# Ticks a press waits for the fighter to be able to act on it
PRESS_BUFFER = 6
# The presses a player can make (also their names on the wire)
PRESSES = ("jump", "dash", "slash", "star", "block", "roll")


class DuelIntent:
    """Held movement and buffered presses of one human fighter."""

    def __init__(self) -> None:
        self.left = False
        self.right = False
        self.buffers = {name: 0 for name in PRESSES}

    def press(self, name: str) -> None:
        if name in self.buffers:
            self.buffers[name] = PRESS_BUFFER

    def clear(self) -> None:
        for name in self.buffers:
            self.buffers[name] = 0

    def decay(self) -> None:
        """One tick passed: older presses expire."""
        for name, left in self.buffers.items():
            if left:
                self.buffers[name] = left - 1

    @property
    def move(self) -> int:
        return (1 if self.right else 0) - (1 if self.left else 0)

    def action(self, sim: DuelSim, fid: int) -> Tuple[int, bool]:
        """(action, tap) for fighter `fid` this tick; a press it acts on is used up."""
        f = sim.fighters[fid]
        b = self.buffers
        move = self.move
        face_dir = move if move != 0 else (-1 if f.flip else 1)

        if b["dash"] and f.dashing == 0:
            b["dash"] = 0
            return (ACT_DASH_RIGHT if face_dir > 0 else ACT_DASH_LEFT), True
        if b["block"] and f.slash_cooldown == 0:
            # a block is the katana's parry swing, turned to the threat
            b["block"] = b["slash"] = 0
            return (ACT_SLASH_RIGHT if threat_dir(sim, fid) > 0 else ACT_SLASH_LEFT), True
        if b["slash"] and f.slash_cooldown == 0:
            b["slash"] = 0
            if b["jump"]:
                b["jump"] = 0
                return ACT_JUMP_SLASH, True
            return (ACT_SLASH_RIGHT if face_dir > 0 else ACT_SLASH_LEFT), True
        if b["star"] and f.star_cooldown == 0:
            b["star"] = 0
            return (ACT_STAR_RIGHT if face_dir > 0 else ACT_STAR_LEFT), True
        if b["jump"] and (f.jumps > 0 or f.wall_slide):
            b["jump"] = 0
            if move < 0:
                return ACT_LEFT_JUMP, True
            if move > 0:
                return ACT_RIGHT_JUMP, True
            return ACT_JUMP, True
        if b["roll"] and not f.rolling:
            b["roll"] = 0
            return (ACT_ROLL_RIGHT if face_dir > 0 else ACT_ROLL_LEFT), True

        if move < 0:
            return ACT_LEFT, False
        if move > 0:
            return ACT_RIGHT, False
        return ACT_IDLE, False


def threat_dir(sim: DuelSim, fid: int) -> int:
    """Where a block faces: the nearest rival shuriken flying at fighter `fid`, else the rival."""
    f = sim.fighters[fid]
    cx = f.x + PW / 2
    best = None
    for proj in sim.projectiles:
        if proj.owner == fid or proj.vx == 0 or (proj.x < cx) != (proj.vx > 0):
            continue  # one of ours, or flying away
        d = abs(proj.x - cx)
        if best is None or d < best[0]:
            best = (d, proj.x)
    if best is not None:
        return 1 if best[1] > cx else -1
    rival = sim.fighters[1 - fid]
    return 1 if rival.x > f.x else -1
