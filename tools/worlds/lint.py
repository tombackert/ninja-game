"""What is wrong with a level, in one list: the rules every map keeps.

The editor shows them while you draw (its Checks panel), the tests run them on
every campaign level, and `python -m tools.worlds.lint` prints them. So what is
green in the editor is green in the tests.

A rule looks at a `MapLevel` and yields findings, each with its place on the map:

- an **error** breaks the level or a promise of the game (no way to the flag,
  an enemy at the banner); the tests fail on it;
- a **warning** is worth a look (a coin nobody can reach).

Where a level breaks a rule on purpose, its map says so and why:

    "waivers": [{"rule": "enemy-room", "why": "the gallery shows each kind in a sealed chamber"}]

A new rule is a function with `@rule(...)`; everything else follows.

    python -m tools.worlds.lint            # every level
    python -m tools.worlds.lint 6 12 -v    # these, with what is waived
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator

import pygame

from scripts.enemy_kinds import BY_VARIANT
from scripts.hazards import (
    CRUMBLE,
    DOWN,
    FLAMEJET,
    LEFT,
    MOVING_PLATFORM,
    RIGHT,
    SAWBLADE,
    SPIKES,
    SPRING,
    UP,
    flame_cells,
)
from scripts.safe_start import beside
from scripts.water import water_leaks
from tools import campaign
from tools.worlds import physics as ph
from tools.worlds import roster
from tools.worlds.mapfile import MapLevel
from tools.worlds.planner import simulate

ERROR, WARNING = "error", "warning"
SKIES = os.path.join("data", "images")
SHRINE = os.path.join("data", "images", "shrine")

# Where a mounted object holds on, and where a jet fires: (dx, dy) of its facing
FACE = {UP: (0, -1), DOWN: (0, 1), LEFT: (-1, 0), RIGHT: (1, 0)}
MIDDLE = (0.3, 0.67)  # the share of the route the banner is reached at
CHASER_SHORTEST = 6  # tiles of floor; from roster.CHASER_RUN on it has room for a real chase


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    text: str
    at: tuple | None = None  # (x0, y0, x1, y1) in tiles, None: the level as a whole
    waived: str = ""  # why it is fine here

    def __str__(self) -> str:
        where = "" if self.at is None else f" at {self.at[0]},{self.at[1]}"
        return f"{self.severity} {self.rule}{where}: {self.text}" + (f" (waived: {self.waived})" if self.waived else "")


@dataclass(frozen=True)
class Rule:
    name: str
    severity: str
    promise: str  # what holds when nothing is found
    check: Callable[[MapLevel], Iterable]
    needs_plan: bool = False


RULES: list[Rule] = []
# What holds for a map at any time, also half drawn: code cannot save one that breaks these
STRUCTURE = ("enemy", "mounted", "water", "scenery", "boss")


def rule(name: str, promise: str, severity: str = ERROR, needs_plan: bool = False):
    def add(check):
        RULES.append(Rule(name, severity, promise, check, needs_plan))
        return check

    return add


# A check yields (text, tile or box or None) or (text, place, severity)
def lint(ml: MapLevel, plan: dict | None = None, rules: Iterable[str] | None = None) -> list[Finding]:
    """Everything the rules find in `ml`, errors first. `plan` (route.load_plan) is the
    saved plan of its route; without one the rules about it are left out. `rules`: only
    those of that name."""
    waivers = {row["rule"]: row["why"] for row in ml.data["map_data"].get("waivers", ())}
    ml.plan = plan
    found = []
    ran = [r for r in RULES if (rules is None or r.name in rules) and (plan is not None or not r.needs_plan)]
    for r in ran:
        for text, at, *severity in r.check(ml):
            box = at if at is None or len(at) == 4 else (*at, *at)
            found.append(Finding(r.name, *(severity or [r.severity]), text, box, waivers.get(r.name, "")))
    used = {f.rule for f in found}
    for name in waivers:
        if name not in used and (
            rules is None and name not in {r.name for r in RULES} or name in {r.name for r in ran}
        ):
            found.append(Finding("waiver", WARNING, f"there is nothing to waive for {name!r} (any more)"))
    return sorted(found, key=lambda f: (bool(f.waived), f.severity != ERROR))


def errors(found: Iterable[Finding]) -> list[Finding]:
    return [f for f in found if f.severity == ERROR and not f.waived]


# --- the start, the banner, the flag -----------------------------------------


def _stands(ml: MapLevel, x: int, y: int) -> bool:
    """Solid ground that stays, under air tile (x, y)."""
    return ml.solid.get((x, y + 1)) not in (None, CRUMBLE, FLAMEJET)


def _all(ml: MapLevel, kind: str, variant: int | None = None) -> list[tuple]:
    """The tiles of the objects of a kind, on the grid and between it."""
    found = [xy for xy, (k, v) in ml.objects.items() if k == kind and variant in (None, v)]
    for t in ml.offgrid:
        if t["type"] == kind and variant in (None, t.get("variant", 0)):
            found.append((int(t["pos"][0] // ph.TS), int(t["pos"][1] // ph.TS)))
    return found


@rule("start", "one start, on solid ground")
def _start(ml):
    starts = _all(ml, "spawners", 0)
    if not starts:
        yield "the level has no start: place the ninja", None
    for extra in starts[1:]:
        yield "a second start: the ninja takes the first one", extra
    for x, y in starts[:1]:
        if not _stands(ml, x, y):
            yield "the start hangs in the air", (x, y)


@rule("flag", "a flag to reach, on the ground")
def _flag(ml):
    flags = _all(ml, "flag")
    if not flags:
        yield "the level has no flag", None
    for x, y in flags:
        if not _stands(ml, x, y):
            yield "the flag hangs in the air", (x, y)


@rule("banner", "one checkpoint banner, with ground to come back to")
def _banner(ml):
    banners = ml.checkpoint_tiles
    if not banners:
        yield "the level has no checkpoint banner", None
    for extra in banners[1:]:
        yield "a second checkpoint banner: a level has one, halfway", extra
    for x, y in banners:
        if (x, y) in ml.solid or (x, y - 1) in ml.solid:
            yield "the banner stands in the rock", (x, y - 1, x, y)
        elif not _stands(ml, x, y):
            yield "no solid ground under the banner to come back to", (x, y)


# --- the route ---------------------------------------------------------------


@rule("route", "a route from the start to the flag")
def _route(ml):
    if not ml.route:
        yield "the level has no route: draw one in route mode", None
        return
    for i, wp in enumerate(ml.route):
        box = (int(wp.x0), int(wp.y0), int(wp.x1), int(wp.y1))
        inside = [(x, y) for x in range(box[0], box[2] + 1) for y in range(box[1], box[3] + 1)]
        if all(tile in ml.solid for tile in inside):
            yield f"stop {i + 1} {wp.label!r} lies in the rock", box
    last = ml.route[-1]
    if not any(last.x0 - 1 <= x <= last.x1 + 1 and last.y0 - 1 <= y <= last.y1 + 1 for x, y in _all(ml, "flag")):
        yield "the route does not end at the flag", (int(last.x0), int(last.y0), int(last.x1), int(last.y1))


def play_plan(ml: MapLevel, plan: dict) -> dict:
    """The saved plan played on the map as it is now: {"states", "arrivals" (the frame each
    stop of the plan's route is reached at), "died" and "missed" (the first stop that is
    not), "unsure"}. The physics replica knows no moving platforms: a run on a level with
    some is "unsure", only the game itself can tell (tools/worlds/play.py)."""
    unsure = any(kind == MOVING_PLATFORM for kind, _v in ml.objects.values())
    states, arrivals = [], []
    stops = plan["waypoints"]
    died = None
    for i, s, _down, dead in simulate(ph.spawn_state(*plan["spawn"]), plan["frame_list"], ml.solids()):
        states.append(s)
        # (a dash along the ground takes a stop on the ground, too: `down` does not count)
        while len(arrivals) < len(stops) and stops[len(arrivals)].contains(s, True):
            arrivals.append(i)
        if dead and died is None:
            died = i
            if not unsure:
                break
    missed = len(arrivals) if len(arrivals) < len(stops) else None
    return {"states": states, "arrivals": arrivals, "died": died, "missed": missed, "unsure": unsure}


def _tile_of(s: tuple) -> tuple:
    return int((s[ph.X] + ph.PW / 2) // ph.TS), int((s[ph.Y] + ph.PH / 2) // ph.TS)


@rule("plan", "the planned run still gets to the flag", needs_plan=True)
def _plan(ml):
    ml.played = None
    if ml.spawn_tile is None or not ml.route:
        return
    if tuple(ml.plan["spawn"]) != tuple(ml.spawn_px):
        yield "the start has moved since the route was planned: plan it again", ml.spawn_tile
        return
    if ml.plan["waypoints"] != ml.route:
        yield "the route has changed since it was planned: plan it again", None
        return
    run = ml.played = play_plan(ml, ml.plan)
    if run["missed"] is not None and not run["unsure"]:
        wp = ml.route[run["missed"]]
        end = _tile_of(run["states"][-1])
        how = "dies on the way" if run["died"] is not None else "no longer gets"
        yield f"the planned run {how} to stop {run['missed'] + 1} {wp.label!r}: plan the route again", end


@rule("banner-middle", "the banner stands on the way, about halfway", needs_plan=True)
def _banner_middle(ml):
    run = getattr(ml, "played", None)
    if run is None or not ml.checkpoint_tiles or (run["missed"] is not None and not run["unsure"]):
        return
    x, y = ml.checkpoint_tiles[0]
    left, top, right, bottom = x * ph.TS, (y - 1) * ph.TS, (x + 1) * ph.TS, (y + 1) * ph.TS
    states = run["states"]
    for i, s in enumerate(states):
        if s[ph.X] < right and s[ph.X] + ph.PW > left and s[ph.Y] < bottom and s[ph.Y] + ph.PH > top:
            share = i / len(states)
            if not MIDDLE[0] < share < MIDDLE[1]:
                yield f"the banner comes after {share:.0%} of the route, not about halfway", (x, y - 1, x, y)
            return
    yield "the planned run passes the banner by", (x, y - 1, x, y)


# --- enemies -----------------------------------------------------------------


def _enemies(ml) -> Iterator[tuple]:
    for (x, y), (kind, variant) in ml.objects.items():
        if kind == "spawners" and variant != 0:
            yield x, y, BY_VARIANT[variant].name if variant in BY_VARIANT else "?"


@rule("enemy", "every enemy starts on the ground, away from flames, the banner and the flag")
def _enemy(ml):
    goals = ml.checkpoint_tiles + _all(ml, "flag")
    burning = {}
    for (x, y), t in ml.solid.items():
        if t == FLAMEJET:
            for cell in flame_cells(x, y, ml.fixed[(x, y)].get("variant", UP), ml.is_solid):
                burning[cell] = (x, y)
    for x, y, kind in _enemies(ml):
        if not ml.is_solid(x, y + 1):
            yield f"the {kind} has no floor under it", (x, y)
        if (x, y) in burning:
            yield f"the {kind} starts in the flame of the jet at {burning[(x, y)]}", (x, y)
        if any(beside((x, y), goal) for goal in goals):
            yield f"the {kind} starts beside the banner or the flag, where it is safe", (x, y)
        if (x, y) in ml.water and kind != "turret":
            yield f"only turrets can be under water, not a {kind}", (x, y)


@rule("enemy-room", "every enemy has the room its kind needs")
def _enemy_room(ml):
    for x, y, kind in _enemies(ml):
        if not ml.is_solid(x, y + 1):
            continue
        if kind == "thrower" and roster.headroom(ml.is_solid, x, y) < roster.THROWER_HEADROOM:
            yield f"the thrower's stars hit the ceiling: it needs {roster.THROWER_HEADROOM} tiles of air", (x, y)
        if kind == "chaser":
            run = roster.ground_run(ml.is_solid, x, y)
            if run < CHASER_SHORTEST:
                yield f"the chaser has {run} tiles to run, it needs {roster.CHASER_RUN}", (x, y)
            elif run < roster.CHASER_RUN:
                yield f"the chaser has only {run} tiles to run", (x, y), WARNING


def reachable(ml) -> set:
    """Every air tile that hangs together with the start; crumbling blocks give way."""
    if ml.spawn_tile is None or not ml.solid:
        return set()
    xs, ys = [x for x, _ in ml.solid], [y for _, y in ml.solid]
    left, right, top, bottom = min(xs) - 1, max(xs) + 1, min(ys) - 4, max(ys) + 1
    shut = {xy for xy, t in ml.solid.items() if t != CRUMBLE}
    seen, todo = {ml.spawn_tile}, [ml.spawn_tile]
    while todo:
        x, y = todo.pop()
        for tile in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if tile not in seen and tile not in shut and left <= tile[0] <= right and top <= tile[1] <= bottom:
                seen.add(tile)
                todo.append(tile)
    return seen


@rule("sealed", "nothing is walled in where nobody gets", WARNING)
def _sealed(ml):
    air = reachable(ml)
    if not air:
        return
    top = min(y for _, y in ml.solid) - 4
    for (x, y), (kind, variant) in ml.objects.items():
        if (
            y >= top
            and (x, y) not in air
            and kind in ("coin", "heart", "spawners", "flag")
            and (kind, variant) != ("spawners", 0)
        ):
            yield f"the {_name(kind, variant)} is walled in", (x, y)


def _name(kind: str, variant: int) -> str:
    if kind == "spawners":
        return BY_VARIANT[variant].name if variant in BY_VARIANT else "ninja"
    return kind.replace("_", " ")


@rule("double", "nothing lies on top of something else", WARNING)
def _double(ml):
    spots = Counter((t["type"], int(t["pos"][0]), int(t["pos"][1])) for t in ml.offgrid)
    for (kind, x, y), n in spots.items():
        tile = (x // ph.TS, y // ph.TS)
        if n > 1:
            yield f"{n} {kind}s lie in the same place", tile
        elif kind != "checkpoint" and tile in ml.objects:
            yield f"a {kind} between the tiles lies on the {_name(*ml.objects[tile])} there", tile


# --- hazards, movers, water ----------------------------------------------------


@rule("mounted", "spikes and springs hold on to a block, flames have air in front")
def _mounted(ml):
    for (x, y), (kind, variant) in ml.objects.items():
        if kind in (SPIKES, SPRING):
            dx, dy = FACE.get(variant, FACE[UP])
            if not ml.is_solid(x - dx, y - dy):
                yield f"the {'spikes hang' if kind == SPIKES else 'spring hangs'} in the air", (x, y)
    for (x, y), fields in ml.fixed.items():
        if ml.solid[(x, y)] == FLAMEJET:
            dx, dy = FACE.get(fields.get("variant", UP), FACE[UP])
            if ml.is_solid(x + dx, y + dy):
                yield "the flame jet fires into the rock", (x, y)


@rule("mover-path", "platforms and saws move through air", WARNING)
def _mover_path(ml):
    for t in ml.tilemap.values():
        if t["type"] not in (MOVING_PLATFORM, SAWBLADE):
            continue
        x, y = t["pos"]
        dx, dy = t.get("dx", 0), t.get("dy", 0)
        wide = int(t.get("width", 3)) if t["type"] == MOVING_PLATFORM else 1
        steps = int(max(abs(dx), abs(dy), 1) * 2)
        path = {
            (round(x + dx * i / steps) + k, round(y + dy * i / steps)) for i in range(steps + 1) for k in range(wide)
        }
        hit = sorted(path & ml.solid.keys())
        if hit:
            yield f"the {_name(t['type'], 0)} runs through the rock at {hit[0]}", (x, y)


@rule("water", "water is held by rock beside and under it")
def _water(ml):
    leaks = water_leaks(ml.water, ml.is_solid)
    if leaks:
        xs, ys = [x for x, _ in leaks[:40]], [y for _, y in leaks[:40]]
        more = f" and {len(leaks) - 1} more places" if len(leaks) > 1 else ""
        yield f"water runs out at {leaks[0]}{more}", (
            (*leaks[0], *leaks[0])
            if len(leaks) > 40
            else (
                min(xs),
                min(ys),
                max(xs),
                max(ys),
            )
        )


# --- what the level says and shows -----------------------------------------------


CARD = {
    "setting": "story for the level menu",
    campaign.CARD_LINE: "line of the tale",
    "gameplay": "word on what the player does there",
    "targets": "medal times",
}
LINE_ROOM = 500  # px of the level card's dark band


@rule("card", "its level card tells its story and has medal times")
def _card(ml):
    card = campaign.card(ml.map_id) if ml.card is None else ml.card
    if card is None:
        return  # a draft
    for name, what in CARD.items():
        if not card.get(name):
            yield f"no {what} yet: write it on the Level tab", None
    from scripts.ui import UI

    pygame.font.init()
    if UI.get_font(8).size(card.get(campaign.CARD_LINE, ""))[0] > LINE_ROOM:
        yield "the line of the tale is too long for the level card", None


@rule("hint", "every hint has its text")
def _hint(ml):
    from scripts import hints

    pygame.font.init()
    texts = {**campaign.load_strings()[campaign.LANGUAGE], **ml.words}
    for h in ml.data["map_data"].get("hints", ()):
        text = texts.get(h["text"])
        if text is None:
            yield f"no text {h['text']!r} in data/strings.json", tuple(h["box"])
        elif not text:
            yield "this hint has no words yet", tuple(h["box"])
        elif names := hints.unknown_actions(text):
            yield f"this hint names an unknown action [{names[0]}]", tuple(h["box"])
        elif wrong := hints.too_large(text):
            yield f"this hint is {wrong}", tuple(h["box"])


@rule("look", "the sky and the music exist")
def _look(ml):
    meta = ml.data.get("meta_data", {})
    sky = meta.get("background")
    if sky and not os.path.exists(os.path.join(SKIES, sky)):
        yield f"no picture {sky!r} in data/images", None
    music = meta.get("music")
    if music and not os.path.exists(music) and not re.search(r"music_\d", music):
        yield f"no music {music!r}", None


@rule("scenery", "scenery stands on the ground")
def _scenery(ml):
    for sprite, x, ground in ml.data["map_data"].get("scenery", ()):
        if not os.path.exists(os.path.join(SHRINE, f"{sprite}.png")):
            yield f"no picture {sprite!r} in {SHRINE}", (x, ground)
        elif not ml.is_solid(x, ground):
            yield f"the {sprite} stands on nothing", (x, ground)


@rule("boss", "a boss has a hall with a floor and free gates")
def _boss(ml):
    boss = ml.data["map_data"].get("boss")
    if not boss:
        return
    x0, y0, x1, y1 = boss["arena"]
    holes = [x for x in range(x0, x1 + 1) if not ml.is_solid(x, y1 + 1)]
    if holes:
        yield f"the hall has a hole in its floor at column {holes[0]}", (holes[0], y1 + 1)
    for x, top, bottom in boss["gates"]:
        if any(ml.is_solid(x, y) for y in range(top, bottom + 1)):
            yield "a gate of the hall is walled up", (x, top, x, bottom)


# --- the command ---------------------------------------------------------------


def lint_level(level, maps_dir: str | None = None) -> list[Finding]:
    """The findings of a level's map file, with its saved plan."""
    from tools.worlds.route import load_plan

    ml = MapLevel.load(level, maps_dir) if maps_dir else MapLevel.load(level)
    try:
        plan = load_plan(level)
    except OSError:
        found = lint(ml)
        return [*found, Finding("plan", ERROR, f"no saved plan: python -m tools.worlds.plan {level}")]
    return lint(ml, plan)


def main(argv=None) -> int:
    from scripts.level_cache import list_levels
    from scripts.level_info import level_name

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("levels", nargs="*", type=int, help="ids (default: every level)")
    ap.add_argument("-v", "--verbose", action="store_true", help="also what is waived, and why")
    args = ap.parse_args(argv)
    bad = warned = 0
    levels = args.levels or list_levels()
    for level in levels:
        found = lint_level(level)
        bad += len(errors(found))
        warned += sum(1 for f in found if f.severity == WARNING and not f.waived)
        shown = [f for f in found if args.verbose or not f.waived]
        if shown:
            print(f"level {level} {level_name(level)}")
            for f in shown:
                print(f"  {f}")
    print(f"{len(levels)} levels: {bad} errors, {warned} warnings")
    return 1 if bad else 0


__all__ = [
    "ERROR",
    "WARNING",
    "Finding",
    "RULES",
    "STRUCTURE",
    "errors",
    "lint",
    "lint_level",
    "play_plan",
    "reachable",
]

if __name__ == "__main__":
    sys.exit(main())
