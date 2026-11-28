"""The campaign's level order: list it, check it, change it.

The order is kept in one place, data/levels.json: its chapters and, in each,
the levels in the order they are played. The game reads it through
scripts/level_info.campaign_order (the level menu, the next level after a
flag, unlocking, the chapter numbers on the level card) and
scripts/level_cache.list_levels (every map, campaign order first).

The rules that keep it robust:

- A level's id never changes. Map files, saves, best times, replays, plans,
  thumbnails and trailer runs are all keyed by it, so renumbering would
  break them; the place in the campaign is only its position in the file.
- A new level takes the next free id (`next-id`), wherever it goes.
- Every map in data/maps is in the campaign exactly once, and every level
  listed has a map (`check`; tests/test_campaign.py runs it).

Usage:
    python -m tools.campaign                      # the order, numbered
    python -m tools.campaign check
    python -m tools.campaign next-id
    python -m tools.campaign move 41 --after 0
    python -m tools.campaign add 42 --name "Name" --setting "Story" --before 9
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List, Optional

LEVELS_FILE = os.path.join("data", "levels.json")
MAPS_DIR = os.path.join("data", "maps")


def load(path: str = LEVELS_FILE) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def dumps(data: dict) -> str:
    """data/levels.json as it is written by hand: one line per level."""
    out = ["{"]
    for key, value in data.items():
        if key != "chapters":
            out.append(f" {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)},")
    out.append(' "chapters": [')
    chapters = data.get("chapters", [])
    for c, chapter in enumerate(chapters):
        head = {k: v for k, v in chapter.items() if k != "levels"}
        head_text = json.dumps(head, ensure_ascii=False)[:-1]
        out.append(f"  {head_text}, \"levels\": [")
        levels = chapter.get("levels", [])
        for i, level in enumerate(levels):
            out.append("   " + json.dumps(level, ensure_ascii=False) + ("," if i < len(levels) - 1 else ""))
        out.append("  ]}" + ("," if c < len(chapters) - 1 else ""))
    out.append(" ]")
    out.append("}")
    return "\n".join(out) + "\n"


def save(data: dict, path: str = LEVELS_FILE) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(dumps(data))


def order(data: dict) -> List[int]:
    return [int(level["id"]) for chapter in data.get("chapters", []) for level in chapter.get("levels", [])]


def map_ids(maps_dir: str = MAPS_DIR) -> List[int]:
    names = (f[:-5] for f in os.listdir(maps_dir) if f.endswith(".json"))
    return sorted(int(n) for n in names if n.isdigit())


def problems(data: dict, maps: List[int]) -> List[str]:
    """What is wrong with the campaign `data` for the map ids `maps`."""
    out = []
    ids = order(data)
    seen = set()
    for lvl in ids:
        if lvl in seen:
            out.append(f"level {lvl} is listed twice")
        seen.add(lvl)
    for lvl in sorted(set(maps) - seen):
        out.append(f"map {lvl} is not in the campaign: add it with `python -m tools.campaign add {lvl} ...`")
    for lvl in sorted(seen - set(maps)):
        out.append(f"level {lvl} is listed but has no map (data/maps/{lvl}.json)")
    names = [level.get("name", "") for chapter in data.get("chapters", []) for level in chapter.get("levels", [])]
    for name in sorted({n for n in names if names.count(n) > 1}):
        out.append(f"the name {name!r} is used twice")
    for chapter in data.get("chapters", []):
        if not chapter.get("levels"):
            out.append(f"chapter {chapter.get('name')!r} has no levels")
    return out


def _take(data: dict, lvl: int) -> dict:
    for chapter in data["chapters"]:
        for i, level in enumerate(chapter["levels"]):
            if int(level["id"]) == lvl:
                return chapter["levels"].pop(i)
    raise SystemExit(f"level {lvl} is not in the campaign")


def _insert(data: dict, entry: dict, after: Optional[int], before: Optional[int]) -> None:
    anchor = after if after is not None else before
    for chapter in data["chapters"]:
        for i, level in enumerate(chapter["levels"]):
            if int(level["id"]) == anchor:
                chapter["levels"].insert(i + 1 if after is not None else i, entry)
                return
    raise SystemExit(f"level {anchor} is not in the campaign")


def move(data: dict, lvl: int, after: Optional[int] = None, before: Optional[int] = None) -> None:
    """Move level `lvl` right after / before another (into that one's chapter)."""
    if (after is None) == (before is None):
        raise SystemExit("give --after or --before")
    if lvl in (after, before):
        raise SystemExit("a level cannot move next to itself")
    _insert(data, _take(data, lvl), after, before)


def add(data: dict, lvl: int, name: str, setting: str, after=None, before=None) -> None:
    if lvl in order(data):
        raise SystemExit(f"level {lvl} is already in the campaign: move it instead")
    if (after is None) == (before is None):
        raise SystemExit("give --after or --before")
    _insert(data, {"id": lvl, "name": name, "setting": setting}, after, before)


def next_id(data: dict, maps: List[int]) -> int:
    return max(order(data) + maps + [-1]) + 1


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.campaign", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("list")
    sub.add_parser("check")
    sub.add_parser("next-id")
    for cmd in ("move", "add"):
        p = sub.add_parser(cmd)
        p.add_argument("level", type=int)
        where = p.add_mutually_exclusive_group(required=True)
        where.add_argument("--after", type=int)
        where.add_argument("--before", type=int)
        if cmd == "add":
            p.add_argument("--name", required=True)
            p.add_argument("--setting", default="")
    args = parser.parse_args(argv)
    data = load()
    maps = map_ids()

    if args.cmd == "check":
        found = problems(data, maps)
        for line in found:
            print(line)
        print(f"{len(order(data))} levels in {len(data['chapters'])} chapters: " + ("OK" if not found else "PROBLEMS"))
        return 1 if found else 0
    if args.cmd == "next-id":
        print(next_id(data, maps))
        return 0
    if args.cmd in ("move", "add"):
        if args.cmd == "move":
            move(data, args.level, args.after, args.before)
        else:
            add(data, args.level, args.name, args.setting, args.after, args.before)
        save(data)
        print(f"data/levels.json: level {args.level} is now at place {order(data).index(args.level) + 1}")
        print("Also: keep docs/campaign.md in step, and render a new level's preview (python tools/thumbnails.py <id>)")
    n = 0
    for c, chapter in enumerate(data["chapters"], start=1):
        print(f"Chapter {c}: {chapter['name']}")
        for k, level in enumerate(chapter["levels"], start=1):
            n += 1
            mark = "" if int(level["id"]) in maps else "   (no map)"
            print(f"  {n:3d}. {c}-{k:<3d} id {level['id']:>3}  {level['name']}{mark}")
    for line in problems(data, maps):
        print("!", line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
