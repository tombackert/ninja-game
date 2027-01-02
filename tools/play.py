#!/usr/bin/env python3
"""Play some levels one after the other, as a small campaign of their own.

For the test play of new and changed levels: the flag of one leads to the next,
as in the campaign, drafts too. N skips to the next level, V goes back to the
one before, R starts over. The game is the real one, but it runs in
out/play/, next to links to this checkout's assets: nothing touches the save
of the player who tests. Settings (keys, volume, screen) and the equipment are
copied from the main checkout once. What was played stays there, the deaths in
out/play/data/deaths, too.

A level is its id, the name of a draft, or the path of a map in another
checkout, whose plan and level card are read from there.

Usage (from the repo root):
    python -m tools.play tree moon 23
    python -m tools.play tree moon 23 --from moon
    python -m tools.play tree ../other-checkout/data/maps/49.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools import campaign  # noqa: E402

PLAY_DIR = ROOT / "out" / "play"
DRAFT_IDS = range(1000, 1_000_000)  # drafts have names, and the game knows its levels by number
KEYS_LINE = "N: the next level   V: the level before   R: start over   T: how high a wall carries   G: aimed drums"
OWN = ("levels.json", "strings.json", "maps")  # written for the levels played; the rest of data/ is linked
COPIED = ("settings.json", "collectables.json")


@dataclass
class Entry:
    id: int
    path: Path
    name: str
    setting: str = ""
    targets: Optional[List[int]] = None
    solo: bool = False

    def card(self) -> dict:
        card = {"id": self.id, "name": self.name, "setting": self.setting, "targets": self.targets, "solo": self.solo}
        return {k: v for k, v in card.items() if v or k in ("id", "name", "setting")}


def draft_id(name: str) -> int:
    """A number for a draft that stays the same, so its best time does, too."""
    return DRAFT_IDS[zlib.crc32(name.encode("utf-8")) % len(DRAFT_IDS)]


def find(level: str) -> Entry:
    """The level `level` names: its map, and its card or what a draft has for one."""
    path = Path(level).expanduser() if level.endswith(".json") else ROOT / "data" / "maps" / f"{level}.json"
    path = path.resolve()
    if not path.is_file():
        raise SystemExit(f"no level {level}: {path} is missing")
    checkout = path.parents[2]
    lvl = int(path.stem) if path.stem.isdigit() else draft_id(path.stem)
    listed = campaign.entry(campaign.load(str(checkout / "data" / "levels.json")), lvl)
    if listed is not None:
        return Entry(
            lvl, path, listed["name"], listed.get("setting", ""), listed.get("targets"), bool(listed.get("solo"))
        )
    entry = Entry(lvl, path, path.stem.replace("-", " ").replace("_", " ").title())
    plan = checkout / "tools" / "worlds" / "plans" / f"{path.stem}.json"
    if plan.is_file():
        entry.targets = campaign.medal_times(json.loads(plan.read_text(encoding="utf-8"))["frames"] / 60)
    return entry


def main_checkout() -> Path:
    """The checkout whose save is the player's own: the one all worktrees belong to."""
    git = ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"]
    found = subprocess.run(git, cwd=ROOT, capture_output=True, text=True)
    return Path(found.stdout.strip()).parent if found.returncode == 0 else ROOT


def prepare(entries: List[Entry], start: int, play_dir: Path = PLAY_DIR, saves: Optional[Path] = None) -> None:
    """Make `play_dir`/data: the assets as links, a campaign of `entries`, and the save of an earlier test play."""
    data = play_dir / "data"
    (data / "maps").mkdir(parents=True, exist_ok=True)
    for old in [*data.iterdir(), *(data / "maps").iterdir()]:
        if old.is_symlink():
            old.unlink()
    tracked = subprocess.run(["git", "ls-files", "data"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    for name in sorted({line.split("/")[1] for line in tracked.splitlines()} - set(OWN)):
        (data / name).symlink_to(ROOT / "data" / name)
    for entry in entries:
        (data / "maps" / f"{entry.id}.json").symlink_to(entry.path)

    chapter = {"name": "Test play", "world": "", "arc": "", "levels": [entry.card() for entry in entries]}
    _write(data / "levels.json", {"chapters": [chapter]})
    strings = json.loads((ROOT / "data" / "strings.json").read_text(encoding="utf-8"))
    for texts in strings.values():
        for key in [k for k in texts if k.startswith("story.chapter_")]:
            del texts[key]
        texts.update({f"story.chapter_1.{n}": KEYS_LINE for n in range(1, len(entries) + 1)})
    _write(data / "strings.json", strings)

    saves = main_checkout() / "data" if saves is None else saves
    for name in COPIED:
        if not (data / name).exists() and (saves / name).is_file():
            shutil.copy2(saves / name, data / name)
    settings = data / "settings.json"
    kept = json.loads(settings.read_text(encoding="utf-8")) if settings.is_file() else {}
    kept.update(selected_level=entries[start].id, playable_levels={str(entry.id): True for entry in entries})
    _write(settings, kept)


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


class Jumps:
    """N and V, in a level and on the screens after it."""

    def __init__(self) -> None:
        import pygame

        self.steps = {pygame.K_n: 1, pygame.K_v: -1}
        self.held: set = set()

    def step(self) -> int:
        import pygame

        pressed = pygame.key.get_pressed()
        down = {key for key in self.steps if pressed[key]}
        new, self.held = down - self.held, down
        return sum(self.steps[key] for key in new)


class Climb:
    """T: how many blocks above the first kick a wall still gives a full one (scripts/wall_kick.py)."""

    NAMES = ("wie heute", "+1 Block", "+2 Blöcke", "+3 Blöcke")

    def __init__(self, blocks: int) -> None:
        from scripts import hints, wall_kick

        self.held: set = set()
        self.until = 0.0
        self.said = ""
        self.at = blocks
        self.rule = wall_kick
        self.rule.more = 16 * blocks
        of_level = hints.active_hint

        def shown(tilemap, player):
            there = of_level(tilemap, player)
            if there is None and time.monotonic() > self.until:
                return None
            return "\n".join(line for line in (there, self.said or self.climbs()) if line)

        hints.active_hint = shown

    def climbs(self) -> str:
        return f"Klettern: {self.NAMES[self.at]}   [T] wechselt"

    def step(self) -> None:
        import pygame

        from scripts import hazards

        pressed = pygame.key.get_pressed()
        down = {key for key in (pygame.K_t, pygame.K_g) if pressed[key]}
        new, self.held = down - self.held, down
        if pygame.K_t in new:
            self.at = (self.at + 1) % len(self.NAMES)
            self.rule.more = 16 * self.at
            self.said = self.climbs()
        if pygame.K_g in new:
            hazards.throws = not hazards.throws
            self.said = f"Trommel: {'Wurfbogen' if hazards.throws else 'wie heute'}   [G] wechselt"
        if new:
            self.until = time.monotonic() + 3
            print(self.said)


def run(climb: int = 0) -> None:
    """The game in the folder `prepare` made, from the selected level."""
    import app
    from scripts.states import story
    from scripts.states.game import fresh_game_state

    climbs: List[Climb] = []
    jumps: List[Jumps] = []  # from the first frame on: pygame has to be up
    transitions = app._dispatch_state_transitions

    def dispatch(sm, caps, start_hosting) -> bool:
        from scripts.level_info import campaign_order
        from scripts.settings import settings

        if not jumps:
            jumps.append(Jumps())
            climbs.append(Climb(climb))
            sm.set(fresh_game_state(settings.selected_level))  # not the menu the game opens with
        climbs[0].step()
        step = jumps[0].step()
        if step and getattr(sm.current, "name", "") in ("GameState", "LevelCompleteState", "GameOverState"):
            order = campaign_order()
            at = order.index(settings.selected_level) + step
            if 0 <= at < len(order):
                sm.set(fresh_game_state(order[at]))
        return transitions(sm, caps, start_hosting)

    app._dispatch_state_transitions = dispatch
    story.next_level_state = lambda cleared, then: then()  # no scenes of the story between the levels
    asyncio.run(app.run_async([]))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("levels", nargs="+", help="ids, names of drafts or paths of maps, in the order to play")
    parser.add_argument("--from", dest="start", default=None, metavar="LEVEL", help="start with this one of them")
    parser.add_argument("--climb", type=int, default=0, choices=range(4), help="blocks more to climb (T changes it)")
    args = parser.parse_args(argv)
    entries = [find(level) for level in args.levels]
    stems = [entry.path.stem for entry in entries]
    start = Path(args.start).stem if args.start else stems[0]
    if start not in stems:
        parser.error(f"{args.start} is not one of the levels to play")
    prepare(entries, stems.index(start))
    for n, entry in enumerate(entries, start=1):
        print(f"{n:3}  {entry.name}")
    print(KEYS_LINE)
    os.chdir(PLAY_DIR)
    run(args.climb)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
