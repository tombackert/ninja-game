"""The jungle's animals: butterflies on its flowers, parrots in the crowns of its trees.

They sit still until someone comes near, then take off and come back once it is quiet:
a ninja who dashes through an orchid sends a blue morpho up, one who runs under a giant
sends its parrots out over the valley. They only ever get out of the way.

Strictly a picture, like the plants they sit on (scripts/foliage.py, scripts/living_decor.py):
where they live comes from hashes of the plants' tiles, how they fly from their own frame
counter, never from RNGService or `random`, so nothing a replay, the server or the
simulation sees changes. The sprites come from tools/art_jungle.py (plants/wings.png).
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import pygame

from scripts import plants
from scripts.dressing import dress_hash

WORLDS = ("jungle",)

# Pictures per animal on the sheet: wings from folded to spread; a parrot's first is sitting
POSES = 4
BUTTERFLIES = 3  # kinds: blue morpho, gold, white
PARROTS = 2  # kinds: green, blue and gold
BLOOMING = ("orchid", "paradise", "bromeliad")  # the bushes butterflies sit on

NEAR = 34.0  # px: this close and it takes off
NEAR_FAST = 62.0  # ... for someone who dashes
FAST = 2.6
CALM = 210  # frames before a butterfly looks for its flower again
CALM_PARROT = 540
REST, UP, HOME = 0, 1, 2

Mover = Tuple[float, float, float, float, float, float]


class Animal:
    """One butterfly or parrot, and the spot it comes back to."""

    __slots__ = ("bird", "kind", "home", "x", "y", "vx", "vy", "state", "age", "phase", "right")

    def __init__(self, bird: bool, kind: int, home: Tuple[float, float], phase: float) -> None:
        self.bird = bird
        self.kind = kind
        self.home = home
        self.x, self.y = home
        self.vx = self.vy = 0.0
        self.state = REST
        self.age = 0
        self.phase = phase
        self.right = phase < math.pi

    def start(self, away: float, fast: bool) -> None:
        """Take off, away from what comes from `away` (-1: from the right)."""
        self.state, self.age = UP, 0
        if self.bird:
            self.vx, self.vy = away * (1.5 + 0.5 * math.sin(self.phase)), -0.9
        else:
            self.vx, self.vy = away * (0.9 if fast else 0.5), -1.1

    def update(self, wind: float) -> None:
        self.age += 1
        t = self.age * 0.11 + self.phase
        if self.state == REST:
            return
        if self.state == UP:
            if self.bird:  # a long climbing line out over the valley
                goal = (math.copysign(2.3, self.vx), -0.75 + 0.25 * math.sin(t * 0.5))
            else:  # up and round its flower, never straight
                back = max(-1.0, min(1.0, (self.home[0] - self.x) / 50))
                lift = max(-1.0, min(1.0, (self.home[1] - 46 - self.y) / 30))
                goal = (0.85 * math.sin(t * 0.7) + 0.6 * back + wind, 0.5 * math.sin(t * 1.9) + 0.6 * lift)
            self.vx += (goal[0] - self.vx) * 0.07
            self.vy += (goal[1] - self.vy) * 0.07
            if self.age > (CALM_PARROT if self.bird else CALM):
                self.state = HOME
                self.age = 0
                if self.bird:  # it comes back from where it went
                    side = math.copysign(1.0, self.vx)
                    self.x, self.y = self.home[0] + side * 420, self.home[1] - 170
        else:
            dx, dy = self.home[0] - self.x, self.home[1] - self.y
            d = math.hypot(dx, dy)
            speed = min(2.1 if self.bird else 0.8, 0.12 + d * 0.05)
            if d < 1.2:
                self.x, self.y = self.home
                self.state, self.age, self.vx, self.vy = REST, 0, 0.0, 0.0
                return
            sway = 0.0 if self.bird else min(1.0, d / 26) * 0.6
            self.vx += (dx / d * speed + sway * math.sin(t * 0.8) - self.vx) * 0.12
            self.vy += (dy / d * speed + sway * math.sin(t * 2.0) - self.vy) * 0.12
        self.x += self.vx
        self.y += self.vy
        if abs(self.vx) > 0.15:
            self.right = self.vx > 0

    def pose(self) -> int:
        if self.bird:
            return 0 if self.state == REST else 1 + (0, 1, 2, 1)[(self.age // 4) % 4]
        if self.state == REST:  # wings folded, opened slowly now and then
            beat = (self.age * 0.03 + self.phase) % math.tau
            return max(0, min(3, round(1.5 - 2.2 * math.cos(beat))))
        return (0, 2, 3, 2)[(self.age // 3) % 4]


def sprite(bird: bool, kind: int, pose: int, right: bool) -> pygame.Surface:
    index = ((BUTTERFLIES + kind) if bird else kind) * POSES + pose
    key = (index, right)
    hit = _SPRITES.get(key)
    if hit is None:
        img = plants.art("wings", "wings", index)
        hit = _SPRITES[key] = img if right else plants.mirrored(img)
    return hit


_SPRITES: Dict[Tuple[int, bool], pygame.Surface] = {}


class Wildlife:
    """The animals of one tilemap: they live where its decor plan has flowers and trees."""

    def __init__(self, plan) -> None:
        self.plan = plan
        self.chunks: Dict[Tuple[int, int], List[Animal]] = {}
        self.seen: List[Animal] = []

    def chunk(self, cx: int, cy: int) -> List[Animal]:
        hit = self.chunks.get((cx, cy))
        if hit is None:
            hit = self.chunks[(cx, cy)] = [*self._butterflies(cx, cy), *self._parrots(cx, cy)]
        return hit

    def _butterflies(self, cx: int, cy: int) -> List[Animal]:
        species = plants.bush_species("jungle")
        out = []
        for plant in self.plan.foliage(cx, cy):
            if plant.kind != "bush" or species[plant.variant % len(species)] not in BLOOMING:
                continue
            h = dress_hash(plant.tx, plant.ty, 211)
            if h & 0xFF >= 150:
                continue
            for k in range(1 + (h >> 12 & 3 == 0)):
                at = (plant.wx + ((h >> 5) % 9 - 4) * (1 + k), plant.wy - plant.height + 4 + (h >> 9) % 5)
                kind = 0 if (h + k) % 5 < 3 else 1 + (h + k) % 2  # most of them morphos
                out.append(Animal(False, kind, at, ((h >> 3) + 97 * k) % 628 / 100))
        return out

    def _parrots(self, cx: int, cy: int) -> List[Animal]:
        out = []
        for tree in self.plan.chunk(cx, cy):
            if tree.kind != "tree" or plants.GIANTS[tree.art[1]].rows < 6:
                continue
            h = dress_hash(tree.tx, tree.ty, 223)
            if h & 0xFF >= 120:
                continue
            _name, variant, flip = tree.art
            for k, (dx, up) in enumerate(plants.PERCHES[variant][: 2 + (h >> 10 & 1)]):
                at = (tree.tx * 16 + 8 + (-dx if flip else dx), float(tree.ty * 16 - up))
                out.append(Animal(True, h >> 8 & 1, at, (h + 211 * k) % 628 / 100))
        return out

    def update(self, box: Tuple[float, float, float, float], movers: Sequence[Mover], wind) -> None:
        """Advance the animals that live in `box` (world px); `wind(x)`: how it blows there."""
        from scripts.decor import CHUNK, TS

        span = CHUNK * TS
        self.seen = seen = []
        for cy in range(int(box[1] // span), int(box[3] // span) + 1):
            for cx in range(int(box[0] // span), int(box[2] // span) + 1):
                seen.extend(self.chunk(cx, cy))
        for a in seen:
            if a.state != UP or a.age > 40:
                for x0, y0, x1, y1, vx, _vy in movers:
                    dx, dy = a.x - (x0 + x1) / 2, a.y - (y0 + y1) / 2
                    fast = abs(vx) >= FAST
                    if dx * dx + dy * dy < (NEAR_FAST if fast else NEAR) ** 2 * (1.7 if a.bird else 1.0):
                        a.start(math.copysign(1.0, vx if fast else dx or 1.0), fast)
                        break
            a.update(wind(a.x) * 0.6)

    def render(self, surf: pygame.Surface, offset: Tuple[int, int]) -> None:
        cell = plants.CELLS["wings"]
        ox, oy = int(offset[0]) + cell.ax, int(offset[1]) + cell.ay
        w, h = surf.get_size()
        draw = []
        for a in self.seen:
            x, y = round(a.x) - ox, round(a.y) - oy
            if -cell.w < x < w and -cell.h < y < h:
                draw.append((sprite(a.bird, a.kind, a.pose(), a.right), (x, y)))
        if draw:
            surf.fblits(draw)


def wildlife_for(plan, world: str) -> Optional[Wildlife]:
    return Wildlife(plan) if world in WORLDS else None


__all__ = ["BLOOMING", "Animal", "Wildlife", "sprite", "wildlife_for"]
