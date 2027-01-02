"""How much of everything a level needs: enemies, coins, item blocks and a heart.

No level gets a number of enemies. It gets a share of calm, and the rest follows from what
the level is. One question is asked of every moment of the planned run:

    Could the player let go of the keys now, and nothing would happen for three seconds?

Yes: the moment is calm. No: it is tense. Either the level itself does it (a fall, spikes, a
saw, crumbling ground, the last half of the air) or an enemy. Spikes and chasms bring tension
of their own, so a level full of them needs few enemies; an open walk or a labyrinth has none
and needs many. The enemies fill what the level leaves quiet.

What a level gives is measured in the same seconds: coins, item blocks and the heart are
paid for with tension, so a quiet level gives little.

    python -m tools.worlds.craft balance 2 idol       what the level has, what it needs, and where
    python -m tools.worlds.craft balance              the whole campaign as a table

docs/level-design.md, "How Much of Everything", tells it to whoever builds a level.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from scripts.enemy_kinds import BY_VARIANT, KINDS, EnemyKind
from scripts.hazards import CRUMBLE, FLAMEJET, flame_cells
from scripts.level_info import chapters, level_info
from scripts.safe_start import SAFE_HEIGHT, SAFE_RADIUS, beside
from tools.worlds import physics as ph, roster

TS = ph.TS
STEP = 6  # frames between two moments
LET_GO = 180  # frames without a key that nothing may happen in
PACE = 1.5  # a player's time over that of the planned run (tools/worlds/hearts.py)
AIR_LEFT = 1 - 0.5 / PACE  # of the breath on the planned run, when a player has used up half of his

# The share of calm to aim for: a world begins gently and ends tight, the first one a little gentler.
# On the levels the author drew (3 to 9) it is 41 to 64 %, on three with too few enemies 78 and 79 %.
CALM = (0.60, 0.50)
CALM_FIRST = (0.65, 0.55)
CALM_DRAFT = 0.55  # a level without a place in the campaign
NEAR = 0.07  # so far above the aim is still right ...
CALM_LEAST = 0.40  # ... and down to here: a strike needs calm around it
BY_FOES = 0.25  # of the tension at least comes from enemies, however hard the level itself is
TUTORIAL = 0
VARY = 2  # tiles a proposed enemy may stand further off for each one of its kind there is already
LONGEST = 10.0  # seconds of calm in one piece
# What a level gives, for its seconds of tension
COINS = (1.0, 2.0)  # a second. The author's own levels: 0.8 to 2.1; the one he found overdone: 5.6
COINS_MUCH = 1.25  # times the most is too many
BLOCK_EVERY = 10.0  # seconds that pay for an item block, ...
BLOCKS_MOST = 3  # ... and never more than this
HEART_FROM = 20.0  # seconds from which there may be a heart; one is enough for any level


# --- the one question ---------------------------------------------------------------


@dataclass(frozen=True)
class Moment:
    """An instant of the planned run, and what happens to a player who lets go of the keys in it."""

    at: tuple  # px, the middle of the ninja
    rest: tuple  # px, where he comes to rest
    level: str  # what of the level itself hurts him: "fall", "trap", "crumble", "air" or ""
    safe: bool = False  # at the start, a banner or the flag, where no enemy attacks


@dataclass(frozen=True)
class Foe:
    tile: tuple
    kind: EnemyKind


def foes(ml) -> list[Foe]:
    """The enemies of a level, on the grid and between the tiles."""
    found = [(xy, v) for xy, (k, v) in ml.objects.items() if k == "spawners"]
    found += [
        ((int(t["pos"][0] // TS), int(t["pos"][1] // TS)), t.get("variant", 0))
        for t in ml.offgrid
        if t["type"] == "spawners"
    ]
    return [Foe(xy, BY_VARIANT[v]) for xy, v in found if v in BY_VARIANT]


def _flames(ml) -> set:
    return {
        tuple(cell)
        for xy, kind in ml.solid.items()
        if kind == FLAMEJET
        for cell in flame_cells(*xy, ml.fixed[xy].get("variant", 0), ml.is_solid)
    }


def _let_go(s: tuple, solids, kill_y: float) -> tuple[tuple, bool]:
    """(where a player in state `s` is after LET_GO frames without a key, whether he lives)."""
    still = not getattr(solids, "moves", False)
    for _ in range(LET_GO):
        if still and s[ph.AIR] == 0 and not ph.water_at(s[ph.X] + ph.PW / 2, s[ph.Y] + ph.PH / 2, solids)[0]:
            return s, True  # he stands, and nothing in this level moves
        s, _down, dead = ph.step(s, 0, solids)
        if dead or s[ph.Y] > kill_y:
            return s, False
    return s, True


def moments(ml, frames: list) -> list[Moment]:
    """The planned run, a moment every STEP frames."""
    from tools.worlds.craft import states_of

    solids, kill_y, flames = ml.solids(), ml.kill_y(), _flames(ml)
    zones = [_safe_zone(ml, tile) for tile in _safe_tiles(ml)]
    out = []
    for s in states_of(ml, frames)[::STEP]:
        end, lives = _let_go(s, solids, kill_y)
        x, y = end[ph.X] + ph.PW / 2, end[ph.Y] + ph.PH / 2
        tile = int(x // TS), int(y // TS)
        level = ""
        if not lives:
            level = "trap" if end[ph.Y] <= kill_y and end[ph.AIR] < ph.AIR_TIME_FATAL else "fall"
        elif tile in flames:
            level = "trap"
        elif ml.solid.get((tile[0], tile[1] + 1)) == CRUMBLE:
            level = "crumble"
        elif s[ph.BREATH] < ph.BREATH_FRAMES * AIR_LEFT:
            level = "air"
        safe = any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1 in zones)
        out.append(Moment((s[ph.X] + ph.PW / 2, s[ph.Y] + ph.PH / 2), (x, y), level, safe))
    return out


def _safe_tiles(ml) -> list[tuple]:
    flag = ml.flag_tile
    return [t for t in [ml.spawn_tile, *ml.checkpoint_tiles, flag] if t is not None]


def _safe_zone(ml, tile: tuple) -> tuple:
    """scripts/safe_start.py's zone around an air tile, px (x0, y0, x1, y1)."""
    x, y = tile
    left = right = x
    while x - left < SAFE_RADIUS and ml.is_solid(left - 1, y + 1) and not ml.is_solid(left - 1, y):
        left -= 1
    while right - x < SAFE_RADIUS and ml.is_solid(right + 1, y + 1) and not ml.is_solid(right + 1, y):
        right += 1
    return left * TS, (y + 1 - SAFE_HEIGHT) * TS, (right + 1) * TS, (y + 1) * TS


def _clear(ml, a: tuple, b: tuple) -> bool:
    """No rock on the straight line between two points (px)."""
    n = int(math.dist(a, b) // 8)
    return not any(
        ml.is_solid(int((a[0] + (b[0] - a[0]) * i / n) // TS), int((a[1] + (b[1] - a[1]) * i / n) // TS))
        for i in range(1, n)
    )


def _floor(ml, x: int, y: int, far: int) -> tuple[int, int]:
    """The tiles of floor a walker on (x, y) gets to, `far` to either side at most."""
    ends = []
    for step in (-1, 1):
        tx = x
        while abs(tx + step - x) <= far and not ml.is_solid(tx + step, y) and ml.is_solid(tx + step, y + 1):
            tx += step
        ends.append(tx)
    return ends[0], ends[1]


def threat(ml, foe: Foe):
    """A function of a point (px): does this enemy hit whoever stands there, within LET_GO frames?"""
    (x, y), kind = foe.tile, foe.kind
    middle = x * TS + TS / 2, y * TS + TS / 2
    if kind.armed:

        def shot(p: tuple) -> bool:
            dx, dy = p[0] - middle[0], p[1] - middle[1]
            return kind.sees(dx, dy) and (kind.projectile == "star" or abs(dy) < TS) and _clear(ml, middle, p)

        return shot
    left, right = _floor(ml, x, y, int(kind.speed * LET_GO // TS))

    def touched(p: tuple) -> bool:
        on_floor = left * TS <= p[0] < (right + 1) * TS and y * TS <= p[1] < (y + 1) * TS
        return on_floor and (not kind.sight_x or kind.sees(p[0] - middle[0], p[1] - middle[1]))

    return touched


# --- what a level has, and what it needs ----------------------------------------------


@dataclass(frozen=True)
class Scale:
    """A level on the scale: its moments, what hurts in each, and what there is to take."""

    moments: list
    hurts: list  # per moment the numbers of the enemies that would hit
    foes: int
    coins: int
    blocks: int
    hearts: int

    @property
    def tense(self) -> list[bool]:
        return [bool(m.level or h) for m, h in zip(self.moments, self.hurts)]

    @property
    def calm(self) -> float:
        return 1 - sum(self.tense) / len(self.moments)

    @property
    def by_level(self) -> float:
        """The share of moments that are tense without any enemy."""
        return sum(bool(m.level) for m in self.moments) / len(self.moments)

    @property
    def by_foes(self) -> float:
        """The share of the tension that enemies make or add to."""
        return sum(map(bool, self.hurts)) / max(1, sum(self.tense))

    @property
    def tension(self) -> float:
        """Seconds of the planned run."""
        return sum(self.tense) * STEP / 60

    @property
    def seconds(self) -> float:
        return len(self.moments) * STEP / 60

    def longest(self) -> tuple[int, int]:
        """The longest calm in one piece, as moments (first, behind the last)."""
        return max(_calms(self.tense), key=_length, default=(0, 0))

    def tightest(self) -> tuple[int, int]:
        """The longest piece without any calm."""
        return max(_calms([not t for t in self.tense]), key=_length, default=(0, 0))


def _length(span: tuple) -> int:
    return span[1] - span[0]


def _calms(tense: list) -> list[tuple[int, int]]:
    out, began = [], None
    for i, t in enumerate([*tense, True]):
        if t and began is not None:
            out.append((began, i))
        began = None if t else i if began is None else began
    return out


def weigh(ml, frames: list, seen: list | None = None) -> Scale:
    """Level `ml` on the scale; `seen`: its moments, if they are known."""
    seen = seen or moments(ml, frames)
    there = foes(ml)
    threats = [threat(ml, foe) for foe in there]
    hurts = [[] if m.safe else [k for k, hits in enumerate(threats) if hits(m.rest)] for m in seen]
    things = Counter(kind for kind, _v in ml.objects.values()) + Counter(t["type"] for t in ml.offgrid)
    blocks = sum(kind == "item_block" for kind in ml.solid.values())
    return Scale(seen, hurts, len(there), things["coin"], blocks, things["heart"])


def wanted_calm(level) -> float | None:
    """The share of calm a level should have at its place in the campaign. None: it is not
    measured, as the tutorial teaches and a guardian's level is his fight."""
    info = level_info(level)
    if info.solo or level == TUTORIAL:
        return None
    if not info.chapter:
        return CALM_DRAFT
    ids = [n for n in chapters()[info.chapter - 1].level_ids if not level_info(n).solo and n != TUTORIAL]
    first, last = CALM_FIRST if info.chapter == 1 else CALM
    return first + (last - first) * ids.index(level) / max(1, len(ids) - 1)


def tension_due(scale: Scale, want: float) -> float:
    """The seconds of tension a level has, or should have if it is too quiet."""
    return max(scale.tension, (1 - want) * scale.seconds) if scale.calm > want + NEAR else scale.tension


def gifts(tension: float) -> dict:
    """What a level with so many seconds of tension may give: (least, most) of each."""
    return {
        "coins": (round(COINS[0] * tension), round(COINS[1] * tension)),
        "item blocks": (0, min(BLOCKS_MOST, round(tension / BLOCK_EVERY))),
        "hearts": (0, int(tension >= HEART_FROM)),
    }


# --- where an enemy would do good -------------------------------------------------------


def places(ml, scale: Scale, span: tuple) -> list[Foe]:
    """Every enemy, of the kind the roster casts for its spot, that breaks the calm `span`."""
    goals, flames = _safe_tiles(ml), _flames(ml)
    saws = ml.solids().things.saws if ml.solids().things else ()
    tracks = [saw.center_at(t) for saw in saws for t in range(0, saw.period, 12)]
    tiles = {
        (int(m.rest[0] // TS) + dx, int(m.rest[1] // TS) + dy)
        for m in scale.moments[span[0] : span[1] : 3]
        for dx in range(-9, 10)
        for dy in range(-3, 4)
    }
    out = []
    for x, y in sorted(tiles):
        floor = ml.solid.get((x, y + 1))
        if floor in (None, CRUMBLE, FLAMEJET, "item_block") or ml.is_solid(x, y) or ml.is_solid(x, y - 1):
            continue
        if (x, y) in ml.objects or (x, y) in flames or any(beside((x, y), goal) for goal in goals):
            continue
        if any(math.dist(t, (x * TS + 8, y * TS + 8)) < 3 * TS for t in tracks):
            continue
        kind = roster.cast(ml.map_id, ml.is_solid, x, y, in_water=lambda *xy: xy in ml.water)
        out.append(Foe((x, y), KINDS[kind]))
    return out


def advise(ml, scale: Scale, want: float) -> list[Foe]:
    """Enemies that bring the level down to `want` calm, each in the middle of the longest
    calm there is then. A proposal to look at, not a design."""
    tense, hurt = scale.tense, [bool(h) for h in scale.hurts]
    added: list[Foe] = []
    shut: set = set()  # calms nobody can break
    taken = {foe.tile for foe in foes(ml)}

    def enough() -> bool:
        calm = 1 - sum(tense) / len(tense)
        return calm <= want and (sum(hurt) >= BY_FOES * sum(tense) or calm <= CALM_LEAST)

    while not enough():
        calms = [c for c in _calms(tense) if c not in shut]
        if not calms:
            break
        span = max(calms, key=_length)
        middle = scale.moments[sum(span) // 2].rest
        best = None
        for foe in places(ml, scale, span):
            if any(math.dist(foe.tile, t) < 4 for t in taken):
                continue
            far = math.dist((foe.tile[0] * TS + 8, foe.tile[1] * TS + 8), middle) / TS
            far += VARY * sum(other.kind is foe.kind for other in added)
            if best and far >= best[0]:
                continue
            hits = threat(ml, foe)
            if sum(not m.safe and hits(m.rest) for m in scale.moments[slice(*span)]) >= 3:
                best = far, foe, hits
        if best is None:
            shut.add(span)
            continue
        _far, foe, hits = best
        added.append(foe)
        taken.add(foe.tile)
        for i, m in enumerate(scale.moments):
            if not m.safe and hits(m.rest):
                tense[i] = hurt[i] = True
    return added


# --- in words ------------------------------------------------------------------------------


def verdict(scale: Scale, want: float) -> str:
    """ "too quiet", "too tense", "too few enemies" or "" (right)."""
    if scale.calm > want + NEAR:
        return "too quiet"
    if scale.calm < CALM_LEAST:
        return "too tense"
    return "too few enemies" if scale.by_foes < BY_FOES else ""


def _where(scale: Scale, span: tuple) -> str:
    def tile(i: int) -> str:
        x, y = scale.moments[i].at
        return f"{int(x // TS)}, {int(y // TS)}"

    return f"{_length(span) * STEP / 60:.1f} s from {tile(span[0])} to {tile(span[1] - 1)}"


def report(ml, scale: Scale, want: float | None = None) -> tuple[list[str], list[Foe], bool]:
    """(lines on what the level has and needs, the enemies proposed for it, whether it passes)."""
    want = wanted_calm(ml.map_id) if want is None else want
    if want is None:
        return ["balance: not measured, the tutorial and the guardians have their own"], [], True
    wrong = verdict(scale, want)
    more = advise(ml, scale, want) if wrong in ("too quiet", "too few enemies") else []
    lines = [
        f"  {'!' if wrong else ' '} calm     {scale.calm:5.0%}   aim {want:.0%}, right from {CALM_LEAST:.0%} to "
        f"{want + NEAR:.0%}{': ' + wrong if wrong else ''}",
        f"    tense    {scale.by_level:5.0%}   by the level itself, the rest by {scale.foes} enemies",
    ]
    if _length(scale.longest()) * STEP / 60 > LONGEST:
        lines.append(f"  ! longest calm {_where(scale, scale.longest())}: an enemy there, unless the calm is meant")
    if wrong == "too tense":
        lines.append(f"    longest without a rest {_where(scale, scale.tightest())}: take something away there")
    if more:
        lines.append(
            f"    about {len(more)} more enemies, for example "
            + ", ".join(f"{foe.kind.name} {foe.tile[0]} {foe.tile[1]}" for foe in more)
        )
    has = {"coins": scale.coins, "item blocks": scale.blocks, "hearts": scale.hearts}
    due, right = tension_due(scale, want), not wrong
    for name, (least, most) in gifts(due).items():
        over = has[name] > most * (COINS_MUCH if name == "coins" else 1)
        right = right and not over
        span = f"{least} to {most}" if least else f"up to {most}"
        lines.append(
            f"  {'!' if over else ' '} {name:11}{has[name]:3}   {span} for {due:.0f} s of tension"
            + (": too many" if over else "")
        )
    return lines, more, right
