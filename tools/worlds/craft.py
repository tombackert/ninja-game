"""Building a level without a window: see it, change it, try it, see it again.

The editor (python editor.py) is for a hand and an eye. This is the same for whoever
builds with words and code, above all for agents: every command answers on one screen and
with pictures of the level as the game shows it. docs/level-design.md says what makes a
level good, and how to go about one.

    python -m tools.worlds.craft see wheel               the whole level: tiles numbered, route, tracks
    python -m tools.worlds.craft see wheel --box 10 4 60 30         a part of it, larger
    python -m tools.worlds.craft rows wheel --box 10 4 60 30        the same as letters, to the tile
    python -m tools.worlds.craft try wheel               check it, plan its route, play it, measure it
    python -m tools.worlds.craft film wheel              what a player sees on the way, as one sheet
    python -m tools.worlds.craft review wheel            the level without the planned way, to look for ways past it
    python -m tools.worlds.craft doubt wheel 5 15 --via -9 -5       can you get from stop 5 straight to 15?
    python -m tools.worlds.craft measure wheel           its numbers beside those of the levels drawn by hand

`try` is the loop: after each change it says in a few lines what is wrong and where, how
far the route gets and what the level is like. It proves that the way works, not that it
is the way a player takes. That is what `review` and `doubt` are for: whoever builds looks
at the picture as a player does, names the way past a stop that it shows, and one short
search says whether the eye was right. Pictures go to out/craft/<level>/.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import time
from collections import Counter

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from tools.worlds import lint, physics as ph  # noqa: E402
from tools.worlds.mapfile import MapLevel, level_id  # noqa: E402
from tools.worlds.planner import SegmentSearch, simulate  # noqa: E402

TS = ph.TS
SLOW = 5.0  # seconds of search for one stop that `try` tells of
OUT_DIR = os.path.join("out", "craft")
VIEW = (40, 22)  # tiles the player sees
HAND_MADE = tuple(range(3, 11))  # the full-sized levels the author drew by hand: the measure of every other

ROUTE, STOP, TRAIL, TRACK = (255, 70, 170), (255, 214, 90), (90, 240, 255), (120, 255, 150)
LETTERS = {"spikes": "^v<>", "spring": "nuCD", "moving_platform": "===", "sawblade": "****"}
SIGNS = {"coin": "o", "heart": "h", "flag": "F", "checkpoint": "B", "crumble": "%", "flamejet": "!", "item_block": "?"}


# --- what a level is like ----------------------------------------------------------


def states_of(ml: MapLevel, frames: list) -> list:
    solids = ml.solids()
    return [s for _i, s, _down, _dead in simulate(ph.spawn_state(*ml.spawn_px, solids), frames, solids)]


def _ways(places: list) -> list:
    """Where the way leads, twice a second: R, L, U or D (standing still is left out)."""
    out = []
    for i in range(0, len(places) - 60, 30):
        dx, dy = places[i + 60][0] - places[i][0], places[i + 60][1] - places[i][1]
        if abs(dx) + abs(dy) >= 1.5:
            out.append(("R" if dx > 0 else "L") if abs(dx) >= abs(dy) * 1.3 else ("D" if dy > 0 else "U"))
    return out


def measure(ml: MapLevel, frames: list) -> dict:
    """The numbers in which the levels drawn by hand differ from the long strips a program
    tends to build (docs/level-design.md)."""
    states = states_of(ml, frames)
    solids = ml.solids()
    places = [(s[ph.X] / TS, s[ph.Y] / TS) for s in states]
    xs, ys = [p[0] for p in places], [p[1] for p in places]
    wide, high = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
    path = sum(math.dist(a, b) for a, b in zip(places, places[1:]))
    looks = places[::15]  # four times a second
    half = VIEW[0] / 2, VIEW[1] / 2

    def in_view(a, b) -> bool:
        return abs(a[0] - b[0]) < half[0] and abs(a[1] - b[1]) < half[1]

    again = sum(any(abs(i - j) > 24 and in_view(a, b) for j, b in enumerate(looks)) for i, a in enumerate(looks))
    ways = _ways(places)
    most = Counter(ways).most_common(1)[0][1] / len(ways) if ways else 1.0
    stood, ground = set(), Counter()
    for s in states[::4]:
        x, y = int((s[ph.X] + 4) // TS), int((s[ph.Y] + 8) // TS)
        if s[ph.AIR] == 0 and (x, y) not in stood:
            stood.add((x, y))
            ground[tuple((x + dx, y + dy) in solids for dy in range(-3, 4) for dx in range(-4, 5))] += 1
    rock = [min(x for x, _ in solids), min(y for _, y in solids), max(x for x, _ in solids), max(y for _, y in solids)]
    return {
        "seconds": len(states) / 60,
        "folds": path / max(wide, high),
        "long": max(wide, high) / min(wide, high),
        "again": again / len(looks),
        "one way": most,
        "repeats": 1 - len(ground) / max(1, sum(ground.values())),
        "rock": len(solids) / ((rock[2] - rock[0] + 1) * (rock[3] - rock[1] + 1)),
    }


# name -> (what it says, which side of the hand-made levels' middle is the good one)
MEASURES = {
    "seconds": ("s for the planned run", 0),
    "folds": ("x the level's length is the way: it turns back over itself", 1),
    "long": ("x as long as wide", -1),
    "again": ("of the time a place of another part of the way is in the picture", 1),
    "one way": ("of the way leads in the one direction taken most", -1),
    "repeats": ("of the places to stand look like another one", -1),
    "rock": ("of the level is rock, the rest is air", -1),
}
PERCENT = ("again", "one way", "repeats", "rock")


def hand_made() -> dict:
    """Name of a measure -> its values in the levels drawn by hand, sorted."""
    from tools.worlds.route import load_plan

    rows = [measure(MapLevel.load(n), load_plan(n)["frame_list"]) for n in HAND_MADE]
    return {name: sorted(row[name] for row in rows) for name in MEASURES}


def measure_lines(m: dict, hand: dict | None = None) -> list[str]:
    hand = hand or hand_made()
    lines = []
    for name, (text, side) in MEASURES.items():
        k = len(hand[name]) // 4
        low, high = hand[name][k], hand[name][-1 - k]  # half of the hand-made levels lie between them

        def shown(v):
            return f"{v:.0%}" if name in PERCENT else f"{v:.1f}"

        off = side > 0 and m[name] < low or side < 0 and m[name] > high
        lines.append(
            f"  {'!' if off else ' '} {name:8} {shown(m[name]):>5}   by hand {shown(low)} to {shown(high)}   {text}"
        )
    return lines


# --- pictures -------------------------------------------------------------------------


def _open(level):
    import pygame

    from tools.editor.document import Document
    from tools.editor.look import GameLook

    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((640, 360))
    doc = Document(level)
    return doc, GameLook(doc)


def _path_of(level) -> str:
    folder = os.path.join(OUT_DIR, str(level))
    os.makedirs(folder, exist_ok=True)
    return folder


def _bounds(ml: MapLevel) -> tuple:
    spots = list(ml.solid) + list(ml.objects)
    if not spots:
        raise SystemExit(f"there is nothing in level {ml.map_id} yet")
    xs, ys = [x for x, _ in spots], [y for _, y in spots]
    return min(xs) - 3, min(ys) - 4, max(xs) + 3, max(ys) + 3


def see(level, box: tuple | None = None, plain: bool = False, frames: list | None = None, name: str = "see") -> str:
    """A picture of tiles `box` (default: the level) as the game draws them, with numbered
    tiles, the route's stops, the way of the planned run and the tracks of what moves."""
    import pygame

    from tools.editor.look import PIECE

    doc, look = _open(level)
    ml = MapLevel(doc.map_id, doc.copy())
    x0, y0, x1, y1 = box or _bounds(ml)
    wide, high = (x1 - x0 + 1) * TS, (y1 - y0 + 1) * TS
    zoom = min(1500 / wide, 1000 / high, 3.0)
    look.sync()
    if not look.ready:
        raise SystemExit(f"the game cannot show {level}: {look.error}")
    surf = pygame.Surface((round(wide * zoom), round(high * zoom)))
    look._draw_sky(surf)
    left, top = x0 * TS, y0 * TS
    side = math.ceil(PIECE * zoom)
    for px in range(left // PIECE, (left + wide) // PIECE + 1):
        for py in range(top // PIECE, (top + high) // PIECE + 1):
            img = look.piece((px, py))
            if img is not None:
                scale = pygame.transform.smoothscale if zoom < 1 else pygame.transform.scale
                surf.blit(
                    scale(img, (side, side)), (round((px * PIECE - left) * zoom), round((py * PIECE - top) * zoom))
                )

    def at(x: float, y: float) -> tuple:  # px of the world -> px of the picture
        return round((x - left) * zoom), round((y - top) * zoom)

    font = pygame.font.Font(None, 20)

    def label(text: str, pos: tuple, color=(255, 255, 255)) -> None:
        img = font.render(text, True, color, (16, 18, 26))
        surf.blit(img, img.get_rect(center=pos).clamp(surf.get_rect()))

    if not plain:
        step = next(n for n in (5, 10, 20, 50) if n * TS * zoom >= 38)
        shade = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
        for x in range(math.ceil(x0 / step) * step, x1 + 1, step):
            pygame.draw.line(shade, (255, 255, 255, 60), at(x * TS, top), at(x * TS, top + high))
        for y in range(math.ceil(y0 / step) * step, y1 + 1, step):
            pygame.draw.line(shade, (255, 255, 255, 60), at(left, y * TS), at(left + wide, y * TS))
        surf.blit(shade, (0, 0))
        for deck in ml.solids().things.decks if ml.solids().things else ():
            middle = [at(x + deck.w / 2, y) for x, y in deck.path[::4]]
            if len(set(middle)) > 1:
                pygame.draw.lines(surf, TRACK, False, middle, 1)
        for saw in ml.solids().things.saws if ml.solids().things else ():
            pygame.draw.lines(surf, (255, 120, 80), False, [at(*saw.center_at(t)) for t in range(0, saw.period, 4)], 1)
        if frames:
            way = [at(s[ph.X] + 4, s[ph.Y] + 8) for s in states_of(ml, frames)[::3]]
            if len(way) > 1:
                pygame.draw.lines(surf, TRAIL, False, way, 2)
        for i, w in enumerate(ml.route):
            a, b = at(w.x0 * TS, w.y0 * TS), at((w.x1 + 1) * TS, (w.y1 + 1) * TS)
            pygame.draw.rect(surf, STOP if w.ground else ROUTE, (*a, b[0] - a[0], b[1] - a[1]), 1)
            if -20 < a[0] < surf.get_width() and -20 < a[1] < surf.get_height():
                label(str(i + 1), ((a[0] + b[0]) // 2, a[1] - 8), STOP if w.ground else ROUTE)
        for x in range(math.ceil(x0 / step) * step, x1 + 1, step):
            label(str(x), (at(x * TS, 0)[0], 8))
        for y in range(math.ceil(y0 / step) * step, y1 + 1, step):
            label(str(y), (12, at(0, y * TS)[1]))
        frame = pygame.Rect(0, 0, round(VIEW[0] * TS * zoom), round(VIEW[1] * TS * zoom))
        if frame.w < surf.get_width() * 0.8 and frame.h < surf.get_height() * 0.8:
            frame.bottomright = surf.get_width() - 6, surf.get_height() - 6
            pygame.draw.rect(surf, (255, 255, 255), frame, 1)
            label("what a player sees", (frame.centerx, frame.bottom - 10))
    path = os.path.join(_path_of(level), f"{name}.png")
    pygame.image.save(surf, path)
    return path


def rows(level, box: tuple | None = None) -> str:
    """The tiles as letters: # rock, . air, ~ water, S start, g p t c j r enemies ..."""
    from scripts.enemy_kinds import BY_VARIANT

    ml = MapLevel.load(level)
    x0, y0, x1, y1 = box or _bounds(ml)
    sign = {}
    for xy in ml.water:
        sign[xy] = "~"
    for xy, (kind, variant) in ml.objects.items():
        if kind == "spawners":
            sign[xy] = (
                "S" if variant == 0 else ("r" if BY_VARIANT[variant].name == "thrower" else BY_VARIANT[variant].name[0])
            )
        else:
            sign[xy] = LETTERS[kind][variant % len(LETTERS[kind])] if kind in LETTERS else SIGNS.get(kind, "'")
    for xy, kind in ml.solid.items():
        sign[xy] = SIGNS.get(kind, "#")
    for x, y in ml.checkpoint_tiles:
        sign[(x, y)] = sign[(x, y - 1)] = "B"
    marks = "".join(str(x).ljust(10) for x in range(-(-x0 // 10) * 10, x1 + 1, 10))
    out = [" " * (5 + -x0 % 10) + marks.rstrip()]
    for y in range(y0, y1 + 1):
        out.append(f"{y:4} " + "".join(sign.get((x, y), ".") for x in range(x0, x1 + 1)))
    return "\n".join(out)


def film(level, frames: list, n: int = 12, cols: int = 3) -> str:
    """What a player sees at `n` moments of the planned run, as one sheet."""
    import pygame

    from tools.editor.play import GAME, Playtest
    from tools.editor.document import Document

    _open(level)
    doc = Document(level)
    spawn = MapLevel(doc.map_id, doc.copy()).spawn_px
    test = Playtest(doc, plan={"frame_list": frames, "spawn": spawn})
    at = [round(len(frames) * (k + 0.5) / n) for k in range(n)]
    shot = pygame.Surface(GAME)
    font = pygame.font.Font(None, 26)
    sheet = pygame.Surface((cols * (GAME[0] + 6) - 6, -(-n // cols) * (GAME[1] + 6) - 6))
    for i in range(len(frames)):
        test.update()
        if at and i >= at[0]:
            k = n - len(at)
            at.pop(0)
            test.draw(shot)
            shot.blit(font.render(f"{i / 60:.0f} s", True, (255, 255, 255), (16, 18, 26)), (4, GAME[1] - 22))
            sheet.blit(shot, (k % cols * (GAME[0] + 6), k // cols * (GAME[1] + 6)))
    path = os.path.join(_path_of(level), "film.png")
    pygame.image.save(sheet, path)
    return path


# --- the way a player would take ------------------------------------------------------------

QUESTIONS = """\
Look at the picture as somebody who sees the level for the first time and wants the flag.
  1. From the start, and then from every stop: which stop further on is in reach, or looks it?
     Up is 3 tiles, across 3, with a dash 7, down any depth, and what moves carries you.
  2. What is each platform that moves, each spring and each long fall good for besides its stop?
  3. Which stretch would you leave out? What would have to stand there so that you want it or need it?
Write down your way as stops before you look at the planned one (see.png). Then ask for every stop
you left out:  craft doubt {level} FROM TO [--via X Y ...]   (0 is the start)"""


def _arrivals(plan: dict) -> list:
    """The frame of the arrival at every stop, the start first."""
    return [0] + [start + n for start, n in plan["segments"]]


def too_early(ml: MapLevel, plan: dict) -> list:
    """(stop, later stop, seconds between) where the planned run itself is at a later stop
    while it is still on its way to one before: nobody would go on to the one before."""
    states, at = states_of(ml, plan["frame_list"]), _arrivals(plan)
    out = []
    for j in range(3, len(at)):
        later = ml.route[j - 1]
        box = type(later)(later.x0, later.y0, later.x1, later.y1)  # in the air counts: you see it under you
        for f in range(at[1], at[j - 2]):
            if box.contains(states[f], True):
                out.append((next(i for i, a in enumerate(at) if a > f), j, (at[j] - f) / 60))
                break
    return out


def doubt(ml: MapLevel, plan: dict, start: int, goal: int, via: tuple = (), thorough: bool = False) -> dict:
    """Is there a way from stop `start` (0: the spawn) straight to stop `goal`, over the tiles
    `via`? One search from place to place, not one of the whole level: the eye has found the way,
    this says whether the ninja can do it."""
    from tools.worlds.planner import Waypoint
    from tools.worlds.route import QUICK, RIDES, plan_route, tries_for

    if not 0 <= start < goal <= len(ml.route):
        raise SystemExit(f"stops go from 0, the start, to {len(ml.route)}, and the second one lies further on")
    at, solids = _arrivals(plan), ml.solids()
    stops = [Waypoint(x - 1, y - 1, x + 1, y + 1, label=f"by way of {x}, {y}") for x, y in via]
    before = None if start == 0 else plan["frame_list"][: at[start]]
    res = plan_route(
        solids,
        ml.spawn_px,
        [*stops, ml.route[goal - 1]],
        ml.kill_y(),
        verbose=False,
        tries=tries_for(solids) if thorough else QUICK + (RIDES[::3] if solids.moves else ()),
        tiles=ml.tilemap,
        before=before,
    )
    ways = [(s[ph.X] + 4, s[ph.Y] + 8) for s in states_of(ml, res.frames)[at[start] :]]

    def passed(w) -> bool:  # by it or over it
        x0, y0, x1, y1 = (w.x0 - 2) * TS, (w.y0 - 2) * TS, (w.x1 + 3) * TS, (w.y1 + 3) * TS
        return any(x0 <= x <= x1 and y0 <= y <= y1 for x, y in ways)

    return {
        "ok": res.ok,
        "frames": res.frames,
        "planned": (at[goal] - at[start]) / 60,
        "found": (len(res.frames) - at[start]) / 60,
        "near": None if res.ok else lint._tile_of(res.end),
        "left out": [i for i in range(start + 1, goal) if not passed(ml.route[i - 1])],
    }


def say_doubt(level, start: int, goal: int, via: tuple = (), thorough: bool = False) -> int:
    from tools.worlds.route import load_plan

    ml = MapLevel.load(level)
    answer = doubt(ml, load_plan(level), start, goal, via, thorough)
    way = f"from {start} to {goal} {ml.route[goal - 1].label!r}"
    if not answer["ok"]:
        print(f"no way {way} found, it ends at tile {answer['near']}. That is no proof: name a tile you would")
        print("  land on with --via, or search longer with --hard")
        return 0
    saved = answer["planned"] - answer["found"]
    if saved < 1.5:
        print(f"there is a way {way}, but it saves no time: {answer['found']:.1f} s, planned {answer['planned']:.1f} s")
        return 0
    if not answer["left out"]:
        print(f"the same way, only faster {way}: {answer['found']:.1f} s, planned {answer['planned']:.1f} s")
        return 0
    print(f"SHORTCUT {way}: {answer['found']:.1f} s instead of {answer['planned']:.1f} s")
    print("  it leaves out " + ", ".join(f"{i} {ml.route[i - 1].label!r}" for i in answer["left out"]))
    print(f"  {see(level, frames=answer['frames'], name=f'doubt-{start}-{goal}')}")
    return 1


def review(level) -> int:
    """The level without its planned way, and what to ask of it."""
    from tools.worlds.route import load_plan

    ml = MapLevel.load(level)
    print(see(level, frames=None, name="review"))
    try:
        plan = load_plan(level)
    except (OSError, ValueError):
        plan = None
    for stop, later, seconds in too_early(ml, plan) if plan else ():
        print(
            f"! on its way to {stop} {ml.route[stop - 1].label!r} the planned run is already at "
            f"{later} {ml.route[later - 1].label!r}, {seconds:.0f} s before its turn"
        )
    print(QUESTIONS.format(level=level))
    return 0


# --- the loop ------------------------------------------------------------------------------


class _Nearest:
    """A stop that remembers how near the search came to it."""

    def __init__(self, wp):
        self.wp = wp
        self.best = (math.inf, None)

    def contains(self, s, down) -> bool:
        d = self.wp.distance(s)
        if d < self.best[0]:
            self.best = (d, s)
        return self.wp.contains(s, down)

    def distance(self, s) -> float:
        return self.wp.distance(s)


def nearest(ml: MapLevel, start: tuple, stop) -> tuple | None:
    """The tile next to a stop that a short search still reaches from `start`."""
    goal = _Nearest(stop)
    SegmentSearch(start, goal, ml.solids(), kill_y=ml.kill_y(), max_expand=6000, weight=2.0).next_arrival()
    s = goal.best[1]
    return None if s is None else lint._tile_of(s)


def attempt(level, thorough: bool = False) -> int:
    """Check, plan, play and measure a level; a few lines on what came of it. `thorough`: also
    the searches that take minutes, for a stop that is hard to get to on purpose."""
    from tools.editor.jobs import plan, reaches_the_flag, save

    ml = MapLevel.load(level)
    broken = [f for f in lint.lint(ml) if not f.waived]
    for f in broken[:12]:
        print(f"  {f}")
    if ml.spawn_tile is None or not ml.route:
        print("no route yet: Level.wp(...) in the order of the way, the last one on the flag")
        return 1
    began = [time.time()]

    def told(done: int, _all: int) -> None:
        """Say which stops are hard to get to: they cost the planner time, and often the player, too."""
        now = time.time()
        if done and now - began[0] > SLOW:
            print(f"  stop {done} {ml.route[done - 1].label!r} took {now - began[0]:.0f} s to find", flush=True)
        began[0] = now

    result = plan(level, ml.path, told=told, thorough=thorough)
    trail = [tuple(f) for f in result["frames"]]
    for line in result["problems"]:
        print(f"  {line}")
    if not result["ok"]:
        k = result["failed_at"]
        stop = ml.route[k]
        solids = ml.solids()
        s = ph.spawn_state(*ml.spawn_px, solids)
        for f in trail:
            s = ph.apply_frame(s, *f, solids)[0]
        near, here = nearest(ml, s, stop), lint._tile_of(s)
        x0, y0 = min(here[0], int(stop.x0)) - 14, min(here[1], int(stop.y0)) - 10
        x1, y1 = max(here[0], int(stop.x1)) + 14, max(here[1], int(stop.y1)) + 10
        dx, dy = int(stop.x0) - here[0], int(stop.y0) - here[1]
        print(
            f"the route gets to stop {k} of {len(ml.route)} in {len(trail) / 60:.0f} s, not to {k + 1} {stop.label!r}"
        )
        print(f"  from tile {here} it is {dx:+d}, {dy:+d}; it came as near as {near}")
        print(f"  {see(level, (x0, y0, x1, y1), frames=trail, name='stuck')}")
        return 1
    save(ml, result)
    jumps, dashes = sum(f[1] for f in trail), sum(f[2] for f in trail)
    print(f"planned: {len(ml.route)} stops, {len(trail) / 60:.1f} s, {jumps} jumps, {dashes} dashes")
    won = reaches_the_flag(level)
    print("played in the game: " + ("it reaches the flag" if won else "it does NOT reach the flag"))
    late = [f for f in lint.lint_level(level) if not f.waived and f not in broken]
    for f in late[:12]:
        print(f"  {f}")
    print("\n".join(measure_lines(measure(ml, trail))))
    print(f"  {see(level, frames=trail)}")
    print(f"  {film(level, trail)}")
    planned = {"frame_list": trail, "segments": [s[1:3] for s in result["segments"]]}
    for stop, later, seconds in too_early(ml, planned):
        print(f"  ! on its way to stop {stop} the run is already at {later}, {seconds:.0f} s before its turn")
    print(f"this way works. Is it also the one a player takes? craft review {level}")
    return 0 if won and not lint.errors([*broken, *late]) else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("see", "rows", "try", "film", "measure", "review", "doubt"))
    ap.add_argument("levels", nargs="+", type=level_id, help="levels; after `doubt` one level and two stops")
    ap.add_argument("--box", nargs=4, type=int, metavar=("X0", "Y0", "X1", "Y1"), help="tiles")
    ap.add_argument("--plain", action="store_true", help="the picture without numbers, route and tracks")
    ap.add_argument("--n", type=int, default=12, help="pictures on the sheet of `film`")
    ap.add_argument("--hard", action="store_true", help="try, doubt: search for minutes where it is hard to get to")
    ap.add_argument("--via", nargs="+", type=int, default=[], metavar="X Y", help="doubt: tiles on the way, in order")
    args = ap.parse_args(argv)
    if args.what == "doubt":
        if len(args.levels) != 3 or len(args.via) % 2:
            ap.error("doubt takes a level, two stops and pairs of tiles: doubt wheel 5 15 --via -9 -5")
        level, start, goal = args.levels
        return say_doubt(level, int(start), int(goal), tuple(zip(args.via[::2], args.via[1::2])), args.hard)
    failed = 0
    hand = hand_made() if args.what == "measure" else None
    for level in args.levels:
        if len(args.levels) > 1:
            print(f"{level}:")
        if args.what == "rows":
            print(rows(level, args.box))
            continue
        if args.what == "try":
            failed += attempt(level, args.hard)
            continue
        if args.what == "review":
            failed += review(level)
            continue
        frames = _saved(level)
        if args.what == "see":
            print(see(level, args.box, args.plain, frames, "part" if args.box else "see"))
        elif frames is None:
            print(f"{level} has no planned run yet: try it first")
            failed += 1
        elif args.what == "film":
            print(film(level, frames, args.n))
        else:
            print("\n".join(measure_lines(measure(MapLevel.load(level), frames), hand)))
    return 1 if failed else 0


def _saved(level) -> list | None:
    from tools.worlds.route import load_plan

    try:
        return load_plan(level)["frame_list"]
    except (OSError, ValueError):
        return None


if __name__ == "__main__":
    sys.exit(main())
