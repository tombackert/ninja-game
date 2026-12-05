"""A Shadow Duel match: rounds, countdowns, hitstop and the score.

`DuelSim` (scripts/duel/sim.py) is one round of physics and combat. A
match runs it round after round: a countdown, the fight, a pause after a
KO, until one fighter has won `wins_needed` rounds. Big moments freeze the
fight for a few frames (hitstop), which belongs to the rules, not only to
the picture: both fighters wait through it.

The live duel against the AI (scripts/duel/duel_state.py) and the
multiplayer duel server (scripts/duel/net_game.py) both run a `DuelMatch`,
so a match plays by the same rules on the keyboard and over the network.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from scripts.duel.actions import (
    ACT_IDLE,
    ACT_LEFT,
    ACT_LEFT_JUMP,
    ACT_RIGHT,
    ACT_RIGHT_JUMP,
    ACT_ROLL_LEFT,
    ACT_ROLL_RIGHT,
)
from scripts.duel.sim import DUEL_MAX_HP, DuelSim

COUNTDOWN_FRAMES = 75  # before each round
ROUND_END_FRAMES = 110  # after a KO, before the next round
# Frames the fight freezes on an event of the sim
HITSTOP_FRAMES = {"hit": 5, "parry": 6, "clash": 7, "ko": 12}

FxEvent = Tuple[str, Dict[str, Any]]


def held_only(act: int) -> int:
    """The movement part of `act`: what a fighter does on a tick it pressed nothing."""
    if act in (ACT_LEFT, ACT_LEFT_JUMP, ACT_ROLL_LEFT):
        return ACT_LEFT
    if act in (ACT_RIGHT, ACT_RIGHT_JUMP, ACT_ROLL_RIGHT):
        return ACT_RIGHT
    return ACT_IDLE


def new_stats() -> Dict[str, Any]:
    return {"parries": [0, 0], "clashes": 0, "stomps": [0, 0], "counters": [0, 0], "wall_jumps": [0, 0]}


class DuelMatch:
    """Best-of-`best_of` rounds of `DuelSim` on one arena.

    Call `advance` once per frame with each fighter's (action, tap). Phases:
    countdown -> playing -> round_end -> countdown ... -> match_end.
    `on_round_start` is called whenever a round is set up (the first one too).
    """

    def __init__(
        self,
        arena_id: int = 0,
        *,
        best_of: int = 3,
        max_ticks: int = 3600,
        on_round_start: Optional[Callable[[], None]] = None,
    ) -> None:
        self.sim = DuelSim(arena_id=arena_id, record_fx=True, max_ticks=max_ticks)
        self.arena_id = arena_id
        self.best_of = best_of
        self.wins_needed = best_of // 2 + 1
        self.on_round_start = on_round_start
        self.scores = [0, 0]
        self.round_num = 1
        self.stats: Dict[str, Any] = new_stats()
        self.phase = "countdown"
        self.phase_timer = COUNTDOWN_FRAMES
        self.hitstop = 0
        self.start_round()

    def start_round(self) -> None:
        self.sim.reset(arena_id=self.arena_id, swap_spawns=False, hp=DUEL_MAX_HP)
        self.phase = "countdown"
        self.phase_timer = COUNTDOWN_FRAMES
        self.hitstop = 0
        if self.on_round_start is not None:
            self.on_round_start()

    def restart(self, arena_id: Optional[int] = None) -> None:
        """A new match from 0 : 0 (on another arena if given)."""
        if arena_id is not None:
            self.arena_id = arena_id
        self.scores = [0, 0]
        self.round_num = 1
        self.stats = new_stats()
        self.start_round()

    @property
    def fighting(self) -> bool:
        """Whether this frame's `advance` steps the fight (actions count)."""
        return self.phase == "playing" and self.hitstop == 0

    @property
    def winner(self) -> Optional[int]:
        """The fighter who won the match, once it is over."""
        if self.phase != "match_end":
            return None
        return 0 if self.scores[0] > self.scores[1] else 1

    def advance(
        self, act0: Tuple[int, bool] = (ACT_IDLE, False), act1: Tuple[int, bool] = (ACT_IDLE, False)
    ) -> List[FxEvent]:
        """One frame of the match; the sim's events of this frame."""
        if self.hitstop > 0:
            self.hitstop -= 1
            return []
        if self.phase == "countdown":
            self.phase_timer -= 1
            if self.phase_timer <= 0:
                self.phase = "playing"
            return []
        if self.phase == "round_end":
            self.phase_timer -= 1
            if self.phase_timer <= 0:
                self.round_num += 1
                self.start_round()
            return []
        if self.phase != "playing":
            return []

        # A fighter that pressed nothing this frame only holds its movement
        eff0 = act0[0] if act0[1] else held_only(act0[0])
        eff1 = act1[0] if act1[1] else held_only(act1[0])
        summary = self.sim.step_tick(eff0, eff1, is_tap=True)
        st = self.stats
        for i in (0, 1):
            st["parries"][i] += summary.parries[i]
            st["stomps"][i] += summary.stomps[i]
            st["counters"][i] += summary.counters[i]
            st["wall_jumps"][i] += summary.wall_jumps[i]
        st["clashes"] += summary.clashes

        events = list(self.sim.fx_events)
        self.sim.fx_events.clear()
        for ev, _d in events:
            self.hitstop = max(self.hitstop, HITSTOP_FRAMES.get(ev, 0))

        if self.sim.done:
            if self.sim.winner in (0, 1):
                self.scores[self.sim.winner] += 1
            if max(self.scores) >= self.wins_needed:
                self.phase = "match_end"
            else:
                self.phase = "round_end"
                self.phase_timer = ROUND_END_FRAMES
        return events
