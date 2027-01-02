"""The shadow that shows a move in the tutorial.

A hint of a map (scripts/hints.py) can have somebody who does it: "show" names the
stop of the route the move leads to. A player who stays in the hint's box for a
while sees his own shadow make the move, again and again, until he leaves. Whoever
knows the move is through before it comes, so it never stands in the way.

What the shadow does is the ninja's real moves on today's level, found by
tools/gen_gold_ghosts.py and kept beside the companions' runs ("lessons" in
data/gold_ghosts.json).

Looks only: it reads the player's place and changes nothing, as the other ghosts
(scripts/replay.py).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import pygame

from scripts.replay import CompanionGhost

WAIT = 120  # ticks in the box before the shadow comes: time to read, and to try first
PAUSE = 40  # ticks between two shows
FADE = 12  # ticks to come and to go


class Shadow(CompanionGhost):
    """The ninja's own shadow making one move, over and over."""

    AT_FLAG = 20
    LEAVE = FADE

    @property
    def presence(self) -> float:
        return min(super().presence, self.tick / FADE)

    def step(self) -> None:
        super().step()
        if self.tick >= self.gold_frames + self.AT_FLAG + self.LEAVE + PAUSE:
            self.reset()


class Lessons:
    """The moves a level shows, and the shadow that is showing one."""

    def __init__(self, game: Any, tracks: Dict[str, Any], actions: List[str], skin_path: str) -> None:
        self.game = game
        self.boxes: List[Tuple[list, str]] = [
            (hint["box"], hint["show"]) for hint in game.tilemap.hints if hint.get("show") in tracks
        ]
        self.shadows = {name: Shadow(game, tracks[name], actions, skin_path) for _box, name in self.boxes}
        self.now: Optional[str] = None  # the move of the box the player is in
        self.stayed = 0  # ticks since he came

    def _here(self, player: Any) -> Optional[str]:
        ts = self.game.tilemap.tile_size
        x, y = (c // ts for c in player.rect().center)
        return next((name for (x0, y0, x1, y1), name in self.boxes if x0 <= x <= x1 and y0 <= y <= y1), None)

    def step(self, player: Any) -> None:
        """One tick of the game."""
        here = self._here(player)
        if here != self.now:
            self.now, self.stayed = here, 0
        if here is None:
            return
        self.stayed += 1
        if self.stayed == WAIT:
            self.shadows[here].reset()
        elif self.stayed > WAIT:
            self.shadows[here].step()

    def render(self, surface: pygame.Surface, offset: tuple[int, int]) -> None:
        if self.now is not None and self.stayed >= WAIT:
            self.shadows[self.now].render(surface, offset)
