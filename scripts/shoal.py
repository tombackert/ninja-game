"""The sea's fish: small shoals that hang in open water and scatter before whoever comes.

They drift together, almost still. A swimmer parts them, a dash or a shot blows the whole
shoal apart in one moment, and once it is quiet they gather again. They only ever get out
of the way.

Each shoal has a room: a box of open, still water around its home, looked for once. Its
fish never leave it, so none of them has to look for walls or for the surface on its way.

Strictly a picture, like the animals of the jungle (scripts/wildlife.py): where they live
comes from hashes of tiles, how they swim from their own frame counter, never from
RNGService or `random`, so nothing a replay, the server or the simulation sees changes.
The sprites come from tools/art_sea.py (plants/fish.png).
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

import pygame

from scripts import plants
from scripts.dressing import dress_hash
from scripts.hazards import MovingPlatform, Sawblade

TS = 16
CELL_W, CELL_H = 24, 12  # tiles: at most one shoal lives in each such piece of the sea
RIM_W, RIM_H = 4, 2  # ... and not this close to its edge, where the next one may be
ROAM = 48.0  # px a shoal wanders from its home, at most
NEED_W, NEED_H = 5, 3  # tiles of open water it asks for
FAR = 16  # what a tile between it and the level's way costs, in tiles of room
LOW = 40  # ... and what a place right over the ground does
ROOMY = 120  # tiles of room, more are no better
REACH_W, REACH_H = 10, 5  # tiles its room reaches to each side, at most
SMALL, LARGE = 5, 15  # fish in a shoal

POSES = 3
SILVER, VIOLET, JADE = range(3)
KINDS = {"deep": (JADE, JADE, SILVER), "jungle": (SILVER, JADE)}  # by world; elsewhere:
LIGHT = (SILVER, SILVER, VIOLET)

NEAR = 36.0  # px: this close to a fish and it darts away
NEAR_FAST = 64.0  # ... for a dash or a shot
SPREADS = 9.0  # px per frame the fright of a dash runs through the whole shoal
FAST = 2.6  # px per frame: what counts as one
DART, DART_FAST = 1.9, 4.4  # px per frame a fish darts at
AFRAID, AFRAID_FAST = 50, 110  # frames before it looks for the others again
AGAIN = 12  # frames before it can dart once more
GAP = 5.0  # px a fish keeps from the sides of its room

Box = Tuple[float, float, float, float]
Mover = Tuple[float, float, float, float, float, float]


class Fish:
    __slots__ = ("x", "y", "vx", "vy", "slot", "phase", "afraid", "since", "right")

    def __init__(self, x: float, y: float, slot: Tuple[float, float], phase: float) -> None:
        self.x, self.y = x, y
        self.vx = self.vy = 0.0
        self.slot = slot
        self.phase = phase
        self.afraid = 0  # frames until it swims back
        self.since = AGAIN  # frames since it darted
        self.right = True


class Shoal:
    """Fish of one kind that keep together in `room` (world px)."""

    def __init__(self, kind: int, home: Tuple[float, float], room: Box, count: int, seed: int) -> None:
        self.kind = kind
        self.home = home
        self.room = room
        self.age = 0
        self.fright: Optional[Tuple[float, float, float, int]] = None  # where a dash came by, its vx, when
        self.phase = seed % 628 / 100
        wide, high = 9.0 + count * 2.0, 4.0 + count * 0.95
        # how far its middle wanders: what the room leaves over
        self.roam = (
            max(0.0, min(ROAM, home[0] - room[0] - wide - GAP, room[2] - home[0] - wide - GAP)),
            max(0.0, min(home[1] - room[1], room[3] - home[1]) - high - GAP) * 0.6,
        )
        self.fish: List[Fish] = []
        for i in range(count):  # spread like the seeds of a sunflower: never two in one place
            a, r = i * 2.39996 + self.phase, math.sqrt((i + 0.5) / count)
            a += 0.5 * math.sin(i * 7.3 + self.phase)
            r *= 0.9 + 0.25 * math.sin(i * 4.1 + self.phase * 3)
            slot = (math.cos(a) * r * wide, math.sin(a) * r * high)
            self.fish.append(Fish(home[0] + slot[0], home[1] + slot[1], slot, (seed >> 2) % 97 + i * 1.7))

    def middle(self) -> Tuple[float, float]:
        t = self.age * 0.0052 + self.phase
        return self.home[0] + self.roam[0] * math.sin(t), self.home[1] + self.roam[1] * math.sin(t * 1.7)

    def update(self, movers: Sequence[Mover]) -> None:
        self.age += 1
        x0, y0, x1, y1 = self.room
        near = [
            ((m[0] + m[2]) / 2, (m[1] + m[3]) / 2, m[4], abs(m[4]) >= FAST)
            for m in movers
            if m[2] > x0 - NEAR_FAST and m[0] < x1 + NEAR_FAST and m[3] > y0 - NEAR_FAST and m[1] < y1 + NEAR_FAST
        ]
        if self.fright is not None and self.age - self.fright[3] > 24:
            self.fright = None
        mx, my = self.middle()
        ahead = 1.0 if math.cos(self.age * 0.0052 + self.phase) > 0 else -1.0
        for f in self.fish:
            f.since += 1
            if f.since > AGAIN:
                for px, py, vx, fast in near:
                    dx, dy = f.x - px, f.y - py
                    if dx * dx + dy * dy < (NEAR_FAST if fast else NEAR) ** 2:
                        self._dart(f, dx, dy, vx, fast)
                        if fast and self.fright is None:
                            self.fright = (px, py, vx, self.age)
                        break
                else:
                    if self.fright is not None and not f.afraid:
                        px, py, vx, since = self.fright
                        if math.hypot(f.x - px, f.y - py) < NEAR_FAST + (self.age - since) * SPREADS:
                            self._dart(f, f.x - px, f.y - py, vx, True)
            if f.afraid:
                f.afraid -= 1
                f.vx *= 0.955
                f.vy *= 0.94
            else:
                t = self.age * 0.045 + f.phase
                dx = mx + f.slot[0] + 2.0 * math.sin(t) - f.x
                dy = my + f.slot[1] + 1.2 * math.sin(t * 1.3) - f.y
                d = math.hypot(dx, dy)
                speed = min(1.5, d * 0.035) / (d or 1.0)
                f.vx += (dx * speed - f.vx) * 0.07
                f.vy += (dy * speed - f.vy) * 0.07
            self._keep_in(f)
            if abs(f.vx) > 0.3:
                f.right = f.vx > 0
            elif not f.afraid and (self.age + int(f.phase * 9)) % 40 == 0:  # at ease it looks where the shoal goes
                f.right = ahead > 0

    def _dart(self, f: Fish, dx: float, dy: float, vx: float, fast: bool) -> None:
        """Away from what comes, each fish a little differently, sideways rather than up."""
        turn = 0.5 * math.sin(f.phase * 5.3 + self.age)
        if fast:  # out of the line of the dash
            dx += math.copysign(14.0, vx)
        a = math.atan2(dy * 0.8, dx or 0.1) + turn
        speed = (DART_FAST if fast else DART) * (0.85 + 0.3 * math.sin(f.phase * 3.1) ** 2)
        f.vx, f.vy = math.cos(a) * speed, math.sin(a) * speed * 0.8
        f.since = 0
        f.afraid = (AFRAID_FAST if fast else AFRAID) + int(f.phase * 7) % 24

    def _keep_in(self, f: Fish) -> None:
        """Move `f`; before the side of its room, each fish at a distance of its own, it slows and turns."""
        x0, y0, x1, y1 = self.room
        own = (f.phase * 0.618) % 1.0
        if f.x < x0 + (x1 - x0) * 0.28 * own and f.vx < 0 or f.x > x1 - (x1 - x0) * 0.28 * own and f.vx > 0:
            f.vx *= 0.8
        if f.y < y0 + (y1 - y0) * 0.25 * own and f.vy < 0 or f.y > y1 - (y1 - y0) * 0.25 * own and f.vy > 0:
            f.vy *= 0.8
        f.x += f.vx
        f.y += f.vy
        if not x0 + GAP <= f.x <= x1 - GAP:
            f.x = max(x0 + GAP, min(x1 - GAP, f.x))
            f.vy += math.copysign(abs(f.vx) * 0.5, f.vy)
            f.vx *= -0.35
        if not y0 + GAP <= f.y <= y1 - GAP:
            f.y = max(y0 + GAP, min(y1 - GAP, f.y))
            f.vx += math.copysign(abs(f.vy) * 0.6, f.vx)
            f.vy *= -0.2

    def pose(self, f: Fish) -> int:
        """Its tail beats as fast as it swims."""
        beat = self.age * (0.5 if f.since < 30 else 0.3 if abs(f.vx) > 0.6 else 0.13) + f.phase
        return (0, 1, 2, 1)[int(beat) % 4]


def sprite(kind: int, pose: int, right: bool) -> pygame.Surface:
    key = (kind * POSES + pose, right)
    hit = _SPRITES.get(key)
    if hit is None:
        img = plants.art("fish", "fish", key[0])
        hit = _SPRITES[key] = img if right else plants.mirrored(img)
    return hit


_SPRITES: Dict[Tuple[int, bool], pygame.Surface] = {}


def _size(room: Tuple[int, int, int, int]) -> int:
    return (room[2] - room[0]) * (room[3] - room[1])


def _distance(x: float, y: float, ax: float, ay: float, bx: float, by: float) -> float:
    """From (x, y) to the line between a and b."""
    dx, dy = bx - ax, by - ay
    along = ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1.0)
    along = max(0.0, min(1.0, along))
    return math.hypot(ax + dx * along - x, ay + dy * along - y)


def _swept(tilemap) -> Iterator[Tuple[int, int]]:
    """The tiles a saw or a platform moves through: no fish would stay there."""
    if not hasattr(tilemap, "tiles_of_type"):
        return
    for tile in tilemap.tiles_of_type("sawblade", "moving_platform"):
        x, y = tile["pos"]
        thing: Any = Sawblade(tile) if tile["type"] == "sawblade" else MovingPlatform(tile)
        dx, dy = round(thing.dx_px / TS), round(thing.dy_px / TS)
        wide = getattr(thing, "width_tiles", 1)
        for tx in range(min(x, x + dx) - 1, max(x, x + dx) + wide + 1):
            for ty in range(min(y, y + dy) - 1, max(y, y + dy) + 2):
                yield tx, ty


class Shoals:
    """The shoals of one tilemap, found piece by piece as the view gets there."""

    def __init__(self, plan, world: str) -> None:
        self.plan = plan
        self.kinds = KINDS.get(world, LIGHT)
        self.cells: Dict[Tuple[int, int], Optional[Shoal]] = {}
        self.seen: List[Shoal] = []
        self._open: Dict[Tuple[int, int], bool] = dict.fromkeys(_swept(plan.tilemap), False)
        stops = [s for s in getattr(plan.tilemap, "route", None) or () if not s.get("guide")]
        at = [((s["x0"] + s["x1"]) / 2, (s["y0"] + s["y1"]) / 2) for s in stops]
        self.way = [(*a, *b) for a, b in zip(at, at[1:])]

    def adopt(self, old: "Shoals") -> None:
        """Go on with the fish of `old` after a tile of the map changed, where there is still room."""
        for at, shoal in old.cells.items():
            if shoal is not None and self._is_open(*(int(v // TS) for v in shoal.room)):
                self.cells[at] = shoal

    def _free(self, x: int, y: int) -> bool:
        free = self._open.get((x, y))
        if free is None:
            free = self._open[(x, y)] = self.plan.still(x, y)
        return free

    def _off_the_way(self, x: int, y: int) -> float:
        """Tiles from (x, y) to the level's planned way, 0 if it has none."""
        return min((_distance(x, y, *leg) for leg in self.way), default=0.0)

    def _is_open(self, x0: int, y0: int, x1: int, y1: int) -> bool:
        return all(self._free(x, y) for y in range(y0, y1) for x in range(x0, x1))

    def cell(self, cx: int, cy: int) -> Optional[Shoal]:
        if (cx, cy) not in self.cells:
            self.cells[(cx, cy)] = self._settle(cx, cy)
        return self.cells[(cx, cy)]

    def _settle(self, cx: int, cy: int) -> Optional[Shoal]:
        """The roomiest place in this piece of the sea that the ninja comes by."""
        best, most, home = None, -math.inf, (0, 0)
        for ty in range(cy * CELL_H + RIM_H, (cy + 1) * CELL_H - RIM_H, 2):
            for tx in range(cx * CELL_W + RIM_W, (cx + 1) * CELL_W - RIM_W, 2):
                box = (tx - NEED_W // 2, ty - NEED_H // 2, tx + NEED_W - NEED_W // 2, ty + NEED_H - NEED_H // 2)
                if not self._free(tx, ty) or not self._is_open(*box):
                    continue
                low = not self._is_open(box[0], box[3], box[2], box[3] + 1)  # among the plants on the ground
                room = self._grow(box, tx, ty)
                score = (
                    min(ROOMY, _size(room)) - FAR * self._off_the_way(tx, ty) - LOW * low + dress_hash(tx, ty, 307) % 24
                )
                if score > most:
                    best, most, home = room, score, (tx, ty)
        if best is None:
            return None
        h = dress_hash(*home, 311)
        count = min(LARGE, SMALL + _size(best) // 18 + h % 3)
        x0, y0, x1, y1 = (float(v * TS) for v in best)
        return Shoal(
            self.kinds[(h >> 7) % len(self.kinds)], (home[0] * TS + 8.0, home[1] * TS + 8.0), (x0, y0, x1, y1), count, h
        )

    def _grow(self, box: Tuple[int, int, int, int], tx: int, ty: int) -> Tuple[int, int, int, int]:
        x0, y0, x1, y1 = box
        more = True
        while more:
            more = False
            if x0 > tx - REACH_W and self._is_open(x0 - 1, y0, x0, y1):
                x0, more = x0 - 1, True
            if x1 <= tx + REACH_W and self._is_open(x1, y0, x1 + 1, y1):
                x1, more = x1 + 1, True
            if y0 > ty - REACH_H and self._is_open(x0, y0 - 1, x1, y0):
                y0, more = y0 - 1, True
            if y1 <= ty + REACH_H and self._is_open(x0, y1, x1, y1 + 1):
                y1, more = y1 + 1, True
        return x0, y0, x1, y1

    def update(self, box: Box, movers: Sequence[Mover]) -> None:
        """Advance the shoals of the pieces in `box` (world px)."""
        w, h = CELL_W * TS, CELL_H * TS
        self.seen = []
        start, looked = not self.cells, False
        for cy in range(int(box[1] // h), int(box[3] // h) + 1):
            for cx in range(int(box[0] // w), int(box[2] // w) + 1):
                if (cx, cy) not in self.cells:
                    if looked and not start:  # one new piece a frame, so that none takes long
                        continue
                    looked = True
                shoal = self.cell(cx, cy)
                if shoal is not None:
                    shoal.update(movers)
                    self.seen.append(shoal)

    def render(self, surf: pygame.Surface, offset: Tuple[int, int]) -> None:
        cell = plants.CELLS["fish"]
        ox, oy = int(offset[0]) + cell.ax, int(offset[1]) + cell.ay
        w, h = surf.get_size()
        draw = []
        for shoal in self.seen:
            for f in shoal.fish:
                x, y = round(f.x) - ox, round(f.y) - oy
                if -cell.w < x < w and -cell.h < y < h:
                    draw.append((sprite(shoal.kind, shoal.pose(f), f.right), (x, y)))
        if draw:
            surf.fblits(draw)


def shoals_for(plan, world: str) -> Optional[Shoals]:
    """None where no fish can live: without water, and before a guardian, who stands alone."""
    tilemap = plan.tilemap
    if not getattr(tilemap, "water", None) or getattr(tilemap, "boss", None):
        return None
    return Shoals(plan, world)


__all__ = ["Fish", "Shoal", "Shoals", "shoals_for", "sprite"]
