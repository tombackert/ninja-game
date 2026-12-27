"""The building blocks of levels, made to measure: the editor's Elements.

An element is a function that draws one thing on an empty `Level`
(tools/worlds/builder.py) from a few numbers: an island so wide with a root so
deep, a chimney so high with so many rests, a maze from a seed. The editor shows
it at the mouse while the numbers change, and a click puts it into the level as
plain tiles, to be polished like any others.

    @element("Chimney", "Climb", "Two walls to kick up between", clears=True,
             height=(12, 4, 40), inner=(3, 2, 6))
    def _chimney(lv, height, inner): ...

Each number is `name=(value, lowest, highest)`; `clears` empties the box around
the element where it draws nothing (the inside of a shaft in the rock). The
order here is the order in the editor. Code that draws a level uses the same
functions of builder.py and of the kits (tools/worlds/kits).
"""

from __future__ import annotations

import inspect
import math
import random
from dataclasses import dataclass
from typing import Callable

from scripts.hazards import FLAME_ON, FLAME_PERIOD, FLAME_REACH
from tools.worlds import builder as b
from tools.worlds.builder import Level
from tools.worlds.kits import desert, mars, water

GROUPS = ("Ground", "Climb", "Rooms", "Hazards", "Water", "Pickups")


@dataclass(frozen=True)
class Number:
    name: str
    value: int
    lo: int
    hi: int

    @property
    def label(self) -> str:
        return self.name.replace("_", " ").capitalize()


@dataclass(frozen=True)
class Element:
    name: str
    group: str
    tip: str
    draw: Callable
    numbers: tuple
    clears: bool

    def defaults(self) -> dict:
        return {n.name: n.value for n in self.numbers}

    def make(self, values: dict | None = None, tile: str = "stone", map_id: int = 0) -> dict:
        """The element by itself, as a map held in memory (scripts/map_format.py)."""
        lv = Level(map_id, tile)
        wanted = {**self.defaults(), **(values or {})}
        self.draw(lv, **{n.name: max(n.lo, min(n.hi, int(wanted[n.name]))) for n in self.numbers})
        lv.route.clear()  # a level's route is drawn through it as a whole
        return lv.data()


ELEMENTS: dict[str, Element] = {}


def element(name: str, group: str, tip: str, clears: bool = False, **numbers):
    assert group in GROUPS

    def add(draw: Callable) -> Callable:
        named = set(inspect.signature(draw).parameters) - {"lv"}
        assert named == set(numbers), (name, named ^ set(numbers))
        rows = tuple(Number(n, *spec) for n, spec in numbers.items())
        ELEMENTS[name] = Element(name, group, tip, draw, rows, clears)
        return draw

    return add


# --- ground ----------------------------------------------------------------------


@element(
    "Island",
    "Ground",
    "Flat on top, with a root under it",
    width=(12, 3, 60),
    depth=(2, 1, 20),
    root=(4, 0, 14),
    shape=(1, 1, 40),
)
def _island(lv, width, depth, root, shape):
    b.rooted_island(lv, 0, width - 1, 0, depth - 1, taper=root, seed=shape)


@element(
    "Hills",
    "Ground",
    "Rolling ground on a flat foot",
    width=(30, 6, 120),
    height=(3, 1, 10),
    wave=(6, 2, 20),
    depth=(5, 1, 30),
    shape=(1, 1, 60),
)
def _hills(lv, width, height, wave, depth, shape):
    b.dunes(lv, 0, width - 1, 0, height / 1.5, wave, depth + height, phase=shape * 7)


@element(
    "Stairs",
    "Ground",
    "Steps of rock, up to the right",
    steps=(4, 2, 16),
    width=(3, 1, 10),
    rise=(1, 1, 4),
    depth=(3, 1, 20),
)
def _stairs(lv, steps, width, rise, depth):
    for i in range(steps):
        lv.rect(i * width, -i * rise, (i + 1) * width - 1, depth - 1)


@element(
    "Floating steps",
    "Ground",
    "Steps in the air, up to the right",
    steps=(4, 2, 16),
    width=(3, 1, 10),
    gap=(3, 1, 7),
    rise=(2, 0, 4),
    thick=(1, 1, 4),
)
def _floating_steps(lv, steps, width, gap, rise, thick):
    for i in range(steps):
        x = i * (width + gap)
        lv.rect(x, -i * rise, x + width - 1, -i * rise + thick - 1)


@element(
    "Pillars",
    "Ground",
    "Pillars to hop along, at uneven heights",
    count=(5, 2, 20),
    gap=(3, 2, 7),
    width=(1, 1, 4),
    height=(10, 3, 40),
    uneven=(2, 0, 4),
    shape=(1, 1, 60),
)
def _pillars(lv, count, gap, width, height, uneven, shape):
    rng = random.Random(shape)
    top = 0
    for i in range(count):
        x = i * (width + gap)
        lv.rect(x, top, x + width - 1, height)
        top = max(-uneven, min(uneven, top + rng.randint(-min(2, uneven), min(2, uneven)))) if uneven else 0


@element(
    "Mushroom rock",
    "Ground",
    "A wide cap on a narrow stem",
    cap=(7, 3, 20),
    stem=(2, 1, 8),
    height=(12, 3, 40),
    thick=(2, 1, 5),
)
def _hoodoo(lv, cap, stem, height, thick):
    stem = min(stem, cap)
    x = (cap - stem) // 2
    desert.hoodoo(lv, 0, cap - 1, 0, (x, x + stem - 1), height, cap_h=min(thick, height), t=lv.tile)


@element("Arch", "Ground", "A bridge of rock over a round opening", width=(16, 7, 60), rise=(5, 2, 20), thick=(2, 1, 6))
def _arch(lv, width, rise, thick):
    mid, half = (width - 1) / 2, width / 2

    def under(x: int) -> int:
        """The first open row under the bridge at x."""
        return thick + round(rise * (1 - math.sqrt(max(0.0, 1 - ((x - mid) / half) ** 2))))

    for x in range(width):
        lv.rect(x, 0, x, max(thick, under(x)) - 1)


@element(
    "Crags",
    "Ground",
    "Pointed rocks that stand up",
    count=(3, 1, 12),
    height=(6, 3, 16),
    width=(3, 1, 7),
    gap=(4, 1, 10),
)
def _teeth(lv, count, height, width, gap):
    for i in range(count):
        mars.tooth(lv, i * (width + gap), 0, height, w=width)


# --- climb -----------------------------------------------------------------------


@element(
    "Chimney",
    "Climb",
    "Two walls to kick up between, with ledges to rest on",
    clears=True,
    height=(14, 5, 60),
    inner=(3, 2, 6),
    rests=(1, 0, 6),
)
def _chimney(lv, height, inner, rests):
    ledges = [(-1 if i % 2 else 1, -round((i + 1) * height / (rests + 1))) for i in range(rests)]
    b.chimney(lv, 0, inner, 0, height, ledges=ledges)
    lv.carve(0, -3, 0, -1)  # the way in, left


@element(
    "Broken chimney",
    "Climb",
    "A chimney whose walls are full of holes: every kick has to sit",
    clears=True,
    height=(18, 9, 50),
    inner=(3, 2, 6),
    rests=(1, 0, 4),
)
def _holed_chimney(lv, height, inner, rests):
    spots = [(-1 if i % 2 else 1, -round((i + 1) * (height - 4) / (rests + 1)) - 3) for i in range(rests)]
    b.holed_chimney(lv, 0, inner, -height, 0, rests=spots, top=False)
    lv.rect(0, 0, inner + 1, 0)
    for xy in [xy for xy, (kind, _v) in lv.objects.items() if kind == "coin" and xy[1] < -height]:
        del lv.objects[xy]


@element(
    "Zigzag shaft",
    "Climb",
    "A shaft in the rock that steps aside, with a ledge at every step",
    clears=True,
    sections=(3, 1, 8),
    height=(8, 4, 16),
    inner=(3, 2, 5),
    offset=(3, 1, 6),
    wall=(2, 1, 8),
)
def _zigzag(lv, sections, height, inner, offset, wall):
    lv.rect(-wall, -sections * height, inner + offset + wall - 1, 0)
    b.zigzag(lv, 0, -1, sections, height, inner, offset)
    lv.carve(-wall, -3, -1, -1)


@element(
    "Hanging walls",
    "Climb",
    "Walls in the air to go up between",
    count=(5, 2, 16),
    length=(3, 2, 8),
    apart=(4, 3, 8),
    rise=(3, 1, 6),
)
def _hanging_walls(lv, count, length, apart, rise):
    for i in range(count):
        x = 0 if i % 2 == 0 else apart
        lv.rect(x, -i * rise - length + 1, x, -i * rise)


# --- rooms -------------------------------------------------------------------------


@element(
    "Room",
    "Rooms",
    "A box with doors left and right",
    clears=True,
    width=(12, 4, 60),
    height=(6, 3, 30),
    wall=(2, 1, 8),
    door=(3, 0, 6),
)
def _room(lv, width, height, wall, door):
    lv.rect(-wall, -wall, width + wall - 1, height + wall - 1)
    lv.carve(0, 0, width - 1, height - 1)
    if door:
        lv.carve(-wall, max(0, height - door), width + wall - 1, height - 1)


@element(
    "Tunnel",
    "Rooms",
    "A low way through the rock: roll or run",
    clears=True,
    length=(14, 3, 80),
    height=(2, 1, 6),
    roof=(3, 1, 12),
    floor=(2, 1, 12),
)
def _tunnel(lv, length, height, roof, floor):
    lv.rect(0, -height - roof, length - 1, floor - 1)
    lv.carve(0, -height, length - 1, -1)


@element(
    "Cave",
    "Rooms",
    "A chamber with round corners",
    clears=True,
    width=(16, 8, 50),
    height=(9, 6, 30),
    vault=(3, 0, 8),
    bowl=(1, 0, 6),
    wall=(2, 1, 8),
)
def _cave(lv, width, height, vault, bowl, wall):
    lv.rect(-wall, -wall, width + wall - 1, height + wall - 1)
    vault, bowl = min(vault, width // 2 - 1), min(bowl, width // 2 - 1)
    for y in range(height):
        inset = max(vault - y, bowl - (height - 1 - y), 0)
        lv.carve(inset, y, width - 1 - inset, y)


@element(
    "Maze",
    "Rooms",
    "A labyrinth from its number, open left and right",
    clears=True,
    columns=(4, 2, 12),
    rows=(3, 2, 10),
    loops=(1, 0, 8),
    number=(1, 1, 99),
)
def _maze(lv, columns, rows, loops, number):
    maze = b.Maze(lv, 0, 0, columns, rows, seed=number, extra_edges=loops)
    maze.open_to(0, 0, "left")
    maze.open_to(columns - 1, rows - 1, "right")


# --- hazards -------------------------------------------------------------------------


@element(
    "Flame corridor",
    "Hazards",
    "Flames from the ceiling, one beat after the other",
    clears=True,
    jets=(4, 1, 12),
    gap=(4, 2, 10),
    beat=(120, 60, 300),
    burns=(FLAME_ON, 10, 150),
    shift=(30, 0, 150),
)
def _flame_corridor(lv, jets, gap, beat, burns, shift):
    length = jets * gap + gap
    lv.rect(0, -FLAME_REACH - 2, length - 1, -FLAME_REACH - 1)
    lv.rect(0, 0, length - 1, 1)
    for i in range(jets):
        lv.flamejet((i + 1) * gap - 1, -FLAME_REACH - 1, "down", beat, min(burns, beat - 10), i * shift % beat)


@element(
    "Flame floor",
    "Hazards",
    "Jets in the ground that fire up",
    jets=(3, 1, 12),
    gap=(4, 2, 10),
    beat=(FLAME_PERIOD, 60, 300),
    burns=(40, 10, 150),
    shift=(40, 0, 150),
)
def _flame_floor(lv, jets, gap, beat, burns, shift):
    length = jets * gap + gap
    lv.rect(0, 0, length - 1, 1)
    for i in range(jets):
        lv.flamejet((i + 1) * gap - 1, 0, "up", beat, min(burns, beat - 10), i * shift % beat)


@element(
    "Crumbling bridge", "Hazards", "Blocks that fall away under the ninja", length=(10, 2, 40), rock_every=(0, 0, 12)
)
def _crumbling_bridge(lv, length, rock_every):
    for x in range(length):
        if rock_every and x % (rock_every + 1) == rock_every:
            lv.rect(x, 0, x, 0)
        else:
            lv.crumble(x, 0)


@element(
    "Spike pit",
    "Hazards",
    "A pit with points at the bottom",
    clears=True,
    width=(5, 1, 20),
    depth=(3, 1, 12),
    wall=(2, 1, 8),
)
def _spike_pit(lv, width, depth, wall):
    lv.rect(-wall, 0, width + wall - 1, depth + 1)
    lv.carve(0, 0, width - 1, depth)
    lv.spikes(0, depth, width - 1)


@element(
    "Saw run",
    "Hazards",
    "Saws that sweep over the ground between rests",
    saws=(2, 1, 8),
    sweep=(5, 1, 14),
    rest=(3, 2, 10),
    seconds=(4, 2, 12),
)
def _saw_run(lv, saws, sweep, rest, seconds):
    length = saws * (sweep + rest) + rest
    lv.rect(0, 0, length - 1, 1)
    for i in range(saws):
        lv.sawblade(rest + i * (sweep + rest), -1, sweep - 1, 0, period=seconds * 60, phase=i * 60)


@element(
    "Lifts",
    "Hazards",
    "Platforms that go up and down, one after the other",
    lifts=(3, 1, 8),
    rise=(6, 1, 20),
    width=(3, 1, 8),
    gap=(3, 1, 8),
    seconds=(6, 2, 20),
)
def _lifts(lv, lifts, rise, width, gap, seconds):
    for i in range(lifts):
        lv.moving_platform(
            i * (width + gap), 0, 0, -rise, width=width, period=seconds * 60, phase=i * seconds * 60 // lifts
        )


@element(
    "Spring ladder",
    "Hazards",
    "Springs that throw the ninja from ledge to ledge",
    ledges=(3, 1, 8),
    rise=(5, 3, 6),
    width=(4, 2, 8),
    apart=(5, 2, 10),
)
def _spring_ladder(lv, ledges, rise, width, apart):
    for i in range(ledges):
        x = 0 if i % 2 == 0 else apart
        lv.rect(x, -i * rise, x + width - 1, -i * rise)
        lv.spring(x + (width - 1 if i % 2 == 0 else 0), -i * rise - 1)


# --- water --------------------------------------------------------------------------


@element(
    "Pool",
    "Water",
    "Water in a basin of rock",
    clears=True,
    width=(10, 2, 60),
    depth=(4, 1, 30),
    wall=(2, 1, 8),
    rim=(0, 0, 6),
)
def _pool(lv, width, depth, wall, rim):
    lv.rect(-wall, -rim, width + wall - 1, depth + wall - 1)
    lv.carve(0, -rim, width - 1, depth - 1)
    lv.water(0, 0, width - 1, depth - 1)


@element(
    "Overhung pool",
    "Water",
    "The far rim hangs over: leap from the middle",
    clears=True,
    width=(9, 4, 30),
    depth=(4, 2, 12),
    rise=(2, 1, 5),
    lip=(2, 1, 6),
    rim=(4, 1, 12),
)
def _overhung_pool(lv, width, depth, rise, lip, rim):
    lip = min(lip, width - 1)
    lv.rect(-2, 0, width + rim - 1, depth + 1)
    lv.rect(width, -rise, width + rim - 1, 0)
    lv.carve(0, 0, width - 1, depth - 1)
    lv.water(0, 0, width - 1, depth - 1)
    lv.rect(width - lip, -rise, width - 1, -rise)


@element(
    "Air pocket",
    "Water",
    "A flooded chamber with air under its roof",
    clears=True,
    width=(9, 3, 40),
    height=(6, 3, 24),
    air=(2, 1, 6),
    wall=(2, 1, 8),
    door=(2, 0, 6),
)
def _air_pocket(lv, width, height, air, wall, door):
    lv.rect(-wall, -wall, width + wall - 1, height + wall - 1)
    lv.carve(0, 0, width - 1, height - 1)
    lv.water(0, 0, width - 1, height - 1)
    if door:
        lv.water(-wall, height - min(door, height - air), width + wall - 1, height - 1)
        lv.carve(-wall, height - min(door, height - air), width + wall - 1, height - 1)
        lv.water(-wall, height - min(door, height - air), width + wall - 1, height - 1)
    water.pocket(lv, 0, 0, width - 1, min(air, height - 1) - 1)


@element(
    "Current",
    "Water",
    "A pipe that carries the ninja: 1 right, 2 left, 3 up, 4 down",
    clears=True,
    length=(14, 3, 60),
    width=(3, 1, 8),
    way=(1, 1, 4),
    wall=(2, 1, 8),
)
def _current(lv, length, width, way, wall):
    across = way in (1, 2)
    w, h = (length, width) if across else (width, length)
    lv.rect(*((0, -wall, w - 1, h + wall - 1) if across else (-wall, 0, w + wall - 1, h - 1)))
    lv.carve(0, 0, w - 1, h - 1)
    lv.water(0, 0, w - 1, h - 1, way)


# --- pickups --------------------------------------------------------------------------


@element("Coin arc", "Pickups", "Coins along a jump", coins=(5, 2, 15), apart=(1, 1, 3), height=(2, 0, 8))
def _coin_arc(lv, coins, apart, height):
    for i in range(coins):
        u = 2 * i / (coins - 1) - 1
        lv.coin(i * apart, -round(height * (1 - u * u)))


@element("Coin block", "Pickups", "A field of coins", columns=(3, 1, 12), rows=(2, 1, 8), apart=(1, 1, 3))
def _coin_block(lv, columns, rows, apart):
    for i in range(columns):
        for j in range(rows):
            lv.coin(i * apart, j * apart)


__all__ = ["ELEMENTS", "Element", "GROUPS", "Number"]
