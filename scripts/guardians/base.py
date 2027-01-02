"""The base of every guardian after the Gatekeeper.

A `Guardian` is a `Boss` (scripts/boss.py): the same entrance, hits, retreat,
slow motion and last blow. He differs in two ways: his attacks are his own, and
a trained net picks the next one (scripts/guardians/brain.py) from
`Phase.moves`. `allowed` keeps him a good opponent whatever the net would like:

- an attack after which he stands open for long (`OPENERS`) comes at least every
  OPEN_EVERY attacks (a guardian may name his own number)
- no attack comes again before two others did
- he shows all he can: none stays away for more than LONGEST attacks
"""

from __future__ import annotations

from collections import deque
from typing import Any, Iterator

import numpy as np

from scripts.boss import Boss
from scripts.guardians.brain import HISTORY, Brain, Memory, observe

OPEN_EVERY = 3
LONGEST = 6


class Guardian(Boss):
    KIND = ""
    MOVES: tuple = ()  # every attack, in the order the net knows them
    OPENERS: frozenset = frozenset()
    OPEN_EVERY = OPEN_EVERY
    LOOKS: tuple = ()  # data/images/entities/boss/<look>/<pose>
    POSES: tuple = ()
    EFFECTS: tuple = ()  # data/images/entities/boss/<effect>
    SOUNDS: tuple = ()
    step_sfx = "step_stone"  # the ninja's feet on the hall's floor

    def __init__(self, game, spec: dict, brain: Any = None):
        super().__init__(game, spec)
        memory = getattr(game, "boss_memory", None)
        if not isinstance(memory, Memory) or len(memory.tries) != len(self.MOVES):
            memory = game.boss_memory = Memory(len(self.MOVES))
        self.memory = memory
        self.brain = brain or Brain(self.kind, getattr(game, "loads", 0))
        self.history: deque = deque([-1] * HISTORY, maxlen=HISTORY)
        self.since_opener = 0
        self.since: np.ndarray = np.zeros(len(self.MOVES), dtype=int)  # attacks since each of MOVES came
        self.move = -1  # the attack that runs, an index of MOVES
        self._blink = 0  # the ninja's `invulnerable` a frame ago

    # --- the next attack -----------------------------------------------------
    def allowed(self, phase) -> np.ndarray:
        """Which of MOVES he may take now."""
        last = list(self.history)[-2:]
        mask = np.array([name in phase.moves and k not in last for k, name in enumerate(self.MOVES)])
        if self.since_opener >= self.OPEN_EVERY - 1:
            openers = mask & np.array([name in self.OPENERS for name in self.MOVES])
            if openers.any():
                return openers
        long_gone = mask & (self.since >= LONGEST)
        return long_gone if long_gone.any() else mask

    def sights(self, side: int) -> list:
        """What else the net sees of his own fight, as numbers; `side`: where the ninja is."""
        return []

    def _rest(self, player, phase) -> None:
        self._face(player)
        if self.t < phase.rest:
            return
        self.move = self.brain.choose(observe(self), self.allowed(phase))
        name = self.MOVES[self.move]
        self.history.append(self.move)
        self.memory.tries[self.move] += 1
        self.since += 1
        self.since[self.move] = 0
        self.since_opener = 0 if name in self.OPENERS else self.since_opener + 1
        self._attack(name, player)

    def _attack(self, attack: str, player) -> None:
        self.step += 1
        self.attack = attack
        getattr(self, "_start_" + attack)(player, self.PHASES[self.phase - 1])

    def update(self, players) -> None:
        player = self.game.player
        if self.fighting and self.state not in ("intro", "wait"):
            self.memory.watch(self, player)
        super().update(players)
        if player.invulnerable > self._blink and self.move >= 0:  # he was hit, by a star or by him
            self.memory.hits[self.move] += 1
        self._blink = player.invulnerable

    # --- pictures and sounds -------------------------------------------------
    @classmethod
    def frames(cls) -> Iterator[str]:
        """Every folder of pictures he uses, below data/images/entities/boss."""
        for look in cls.LOOKS:
            for pose in cls.POSES:
                yield f"{look}/{pose}"
        yield from cls.EFFECTS
        yield from (cls.GATE, cls.HALL.LAMP)

    @classmethod
    def make(cls, game, spec: dict) -> "Guardian":
        """Read his pictures and sounds now, not in the middle of the fight."""
        for name in cls.frames():
            game.assets[f"boss/{name}"]
        for name in ("back", "front"):
            game.assets[f"boss/{cls.HALL.PICTURE}/{name}"]
        preload = getattr(game.audio, "preload_sfx", None)
        if preload is not None:
            for name in cls.SOUNDS:
                preload(name)
        return cls(game, spec)


__all__ = ["Guardian", "LONGEST", "OPEN_EVERY"]
