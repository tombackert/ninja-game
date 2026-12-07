"""Shadow Duel over the network: two players, one arena, no AI.

The host's dedicated server (server.py --mode duel) runs this in place of
the campaign's HeadlessGame. It is the referee: it runs the match
(scripts/duel/match.py) and picks each fighter's action from that
player's inputs by the same rules as the keyboard duel
(scripts/duel/intent.py). The clients only send their keys and draw what
the server sends back every tick (`net_state`, scripts/duel/net_state.py).

GameServer drives it like the campaign: it fills `_pending_steps` with each
player's inputs (one step per client frame: movement and presses) before
`simulate_tick`, sends `net_state()` to everybody after it, and hands host
commands to `start_round` (rematch), `select_level` (the arena) and the
`next_level_id` / `prev_level_id` pair.

A duel takes two players. The first two who join get a fighter, the
host the first; the match starts as soon as both are there and goes back
to waiting when one leaves.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, fields
from typing import Any, Deque, Dict, List, Optional, Tuple

from scripts.duel.actions import ACT_IDLE
from scripts.duel.arena import ARENAS
from scripts.duel.intent import PRESSES, DuelIntent
from scripts.duel.match import DuelMatch
from scripts.duel.sim import DuelProjectile, FighterState

MODE_DUEL = "duel"
# Before the second player is there (and after one left)
PHASE_WAITING = "waiting"
# Inputs a player may have waiting before older ones are merged: bounds the
# delay a burst of late packets adds to their fighter
MAX_QUEUED_STEPS = 3
# Ticks of events each state repeats, so a lost packet does not lose a hit's sound and sparks
EVENT_WINDOW = 8

# What a state carries of each fighter and shuriken, in this order
FIGHTER_FIELDS: Tuple[str, ...] = tuple(f.name for f in fields(FighterState))
PROJECTILE_FIELDS: Tuple[str, ...] = tuple(f.name for f in fields(DuelProjectile))

Step = Tuple[Tuple[float, float], List[str]]


@dataclass
class DuelSeat:
    """A player in the duel and the fighter they steer."""

    id: int
    name: str
    skin: int
    fighter: int
    intent: DuelIntent = field(default_factory=DuelIntent)
    queue: Deque[Step] = field(default_factory=deque)


class DuelNetGame:
    """The server's duel: seats, the match, and the state sent to the clients."""

    mode = MODE_DUEL

    def __init__(self, arena: int = 0, *, best_of: int = 3) -> None:
        self.level = arena % len(ARENAS)  # GameServer tells clients the "level": here the arena
        self.match = DuelMatch(self.level, best_of=best_of)
        self.tick = 0
        self.running = True
        self.host_id: Optional[int] = None
        self.players: List[DuelSeat] = []
        self.enemies: List[Any] = []  # (server.py reports enemies; a duel has none)
        self._pending_steps: Dict[int, List[Step]] = {}
        self._events: List[Tuple[int, str, Dict[str, Any]]] = []
        self.phase = PHASE_WAITING

    @property
    def projectiles(self) -> List[DuelProjectile]:
        return self.match.sim.projectiles

    # --- players ------------------------------------------------------------

    def _reset_inputs(self) -> None:
        for seat in self.players:
            seat.intent.clear()
            seat.queue.clear()

    def add_player(self, player_id: int, armory: Any = None, name: str = "", skin: int = 0) -> DuelSeat:
        """Seat a player at a free fighter (a third player gets none and only watches)."""
        taken = {s.fighter for s in self.players}
        free = [i for i in (0, 1) if i not in taken]
        seat = DuelSeat(player_id, name or f"Player {player_id}", skin, free[0] if free else -1)
        self.players.append(seat)
        if self.phase == PHASE_WAITING and len(self.fighting_seats) == 2:
            self._reset_inputs()
            self.match.restart()
            self.phase = self.match.phase
        return seat

    def remove_player(self, player_id: int) -> None:
        self.players = [s for s in self.players if s.id != player_id]
        self._pending_steps.pop(player_id, None)
        if len(self.fighting_seats) < 2:
            # Nobody to fight: back to the start of a match, waiting
            self._reset_inputs()
            self.match.restart()
            self.phase = PHASE_WAITING
            for seat in self.players:
                if seat.fighter < 0:  # a watcher takes the free fighter
                    seat.fighter = 1 - self.fighting_seats[0].fighter if self.fighting_seats else 0
                    break

    @property
    def fighting_seats(self) -> List[DuelSeat]:
        return [s for s in self.players if s.fighter >= 0]

    # --- host commands --------------------------------------------------------

    def start_round(self) -> bool:
        """Rematch: a new match from 0 : 0 once the last one is over."""
        if self.phase != "match_end":
            return False
        self.match.restart()
        self.phase = self.match.phase
        return True

    def select_level(self, arena: int) -> bool:
        """Fight on another arena: allowed while waiting and after a match."""
        if self.phase not in (PHASE_WAITING, "match_end") or not 0 <= arena < len(ARENAS):
            return False
        self.level = arena
        self.match.restart(arena_id=arena)
        self.phase = PHASE_WAITING if len(self.fighting_seats) < 2 else self.match.phase
        return True

    def next_level_id(self) -> int:
        return (self.level + 1) % len(ARENAS)

    def prev_level_id(self) -> int:
        return (self.level - 1) % len(ARENAS)

    # --- simulation -----------------------------------------------------------

    def simulate_tick(self) -> None:
        self.tick += 1
        by_id = {s.id: s for s in self.players}
        for pid, steps in self._pending_steps.items():
            seat = by_id.get(pid)
            if seat is not None:
                seat.queue.extend(steps)
        self._pending_steps.clear()

        for seat in self.players:
            self._take_step(seat)
        if self.phase == PHASE_WAITING:
            return

        acts = [(ACT_IDLE, False), (ACT_IDLE, False)]
        fighting = self.match.fighting
        for seat in self.fighting_seats:
            seat.intent.decay()
            if fighting:
                acts[seat.fighter] = seat.intent.action(self.match.sim, seat.fighter)
        for name, data in self.match.advance(acts[0], acts[1]):
            self._events.append((self.tick, name, data))
        self._events = [e for e in self._events if e[0] > self.tick - EVENT_WINDOW]
        self.phase = self.match.phase

    def _take_step(self, seat: DuelSeat) -> None:
        """This tick's input of a player: held movement and presses."""
        queue = seat.queue
        while len(queue) > MAX_QUEUED_STEPS:
            # Too many waiting: merge the oldest into the next so no press is lost
            _move, actions = queue.popleft()
            nxt_move, nxt_actions = queue.popleft()
            queue.appendleft((nxt_move, actions + nxt_actions))
        if not queue:
            return  # nothing new: the keys stay as they were
        (dx, _dy), actions = queue.popleft()
        seat.intent.left = dx < 0
        seat.intent.right = dx > 0
        for name in actions:
            if name in PRESSES:
                seat.intent.press(name)

    # --- what the clients see -------------------------------------------------

    def net_state(self) -> Dict[str, Any]:
        """Everything a client draws, sent every tick (scripts/duel/net_state.py reads it)."""
        m = self.match
        sim = m.sim
        return {
            "tick": self.tick,
            "phase": self.phase,
            "timer": m.phase_timer,
            "hitstop": m.hitstop,
            "round": m.round_num,
            "scores": list(m.scores),
            "best_of": m.best_of,
            "arena": self.level,
            "host": self.host_id,
            "stats": m.stats,
            "seats": [[s.id, s.name, s.skin, s.fighter] for s in self.players],
            "sim": [sim.tick, sim.max_ticks, sim.winner, sim.done],
            "f": [[getattr(f, k) for k in FIGHTER_FIELDS] for f in sim.fighters],
            "p": [[getattr(p, k) for k in PROJECTILE_FIELDS] for p in sim.projectiles],
            "ev": [[t, name, data] for t, name, data in self._events],
        }
