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
- docs/campaign.md shows the same campaign: its tables are written from the
  file (`docs`, and after every `move` and `add`), never by hand.
- Every level card tells one line of the story, kept by its place in the chapter
  (scripts/story.level_line). When a level comes into a chapter or leaves it, the
  others take their lines along (`carry_lines`).

The level editor changes the campaign through this module, too: a new level, its
name, story and medal times, its place.

Usage:
    python -m tools.campaign                      # the order, numbered
    python -m tools.campaign check
    python -m tools.campaign next-id
    python -m tools.campaign move 41 --after 0
    python -m tools.campaign add 42 --name "Name" --setting "Story" --gameplay "What the player does" --before 9
    python -m tools.campaign docs                 # write the tables of docs/campaign.md
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from typing import List, Optional

LEVELS_FILE = os.path.join("data", "levels.json")
MAPS_DIR = os.path.join("data", "maps")
DOCS_FILE = os.path.join("docs", "campaign.md")
STRINGS_FILE = os.path.join("data", "strings.json")
LANGUAGE = "en-US"
# What a level's entry holds, in the order it is written
FIELDS = ("id", "name", "setting", "gameplay", "targets", "solo")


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


def entry(data: dict, lvl: int) -> Optional[dict]:
    """The entry of level `lvl`, or None if it is not in the campaign."""
    for chapter in data.get("chapters", []):
        for level in chapter.get("levels", []):
            if int(level["id"]) == lvl:
                return level
    return None


def change(data: dict, lvl: int, **fields) -> None:
    """Set fields of level `lvl`'s entry; an empty value takes the field out."""
    level = entry(data, lvl)
    if level is None:
        raise SystemExit(f"level {lvl} is not in the campaign")
    merged = {**level, **fields}
    level.clear()
    keys = [k for k in FIELDS if k in merged] + [k for k in merged if k not in FIELDS]
    level.update({k: merged[k] for k in keys if merged[k] or k in ("id", "name", "setting")})


def add(data: dict, lvl: int, name: str, setting: str, after=None, before=None, gameplay: str = "") -> None:
    if lvl in order(data):
        raise SystemExit(f"level {lvl} is already in the campaign: move it instead")
    if (after is None) == (before is None):
        raise SystemExit("give --after or --before")
    new = {"id": lvl, "name": name, "setting": setting, "gameplay": gameplay}
    _insert(data, {k: v for k, v in new.items() if v or k != "gameplay"}, after, before)


def next_id(data: dict, maps: List[int]) -> int:
    return max(order(data) + maps + [-1]) + 1


# --- the level cards ------------------------------------------------------------

CARD_LINE = "line"  # beside the fields of an entry: the line of the story on the card
MEDALS = (0.96, 1.46, 2.09)  # gold, silver, bronze to the time of the planned run: the campaign's medians


def card(map_id, data: dict | None = None, texts: dict | None = None) -> dict | None:
    """What a level shows of itself: its entry and its line of the story. None: not in the campaign."""
    data = load() if data is None else data
    texts = load_strings()[LANGUAGE] if texts is None else texts
    found = entry(data, map_id) if isinstance(map_id, int) else None
    return None if found is None else {**found, CARD_LINE: texts.get(line_keys(data, texts)[map_id], "")}


def medal_times(seconds: float) -> list:
    """Medal times for a level whose planned run takes so long, to start from."""
    step = 5 if seconds > 15 else 1
    times = [max(1, round(seconds * share / step)) * step for share in MEDALS]
    return [times[0], max(times[1], times[0] + step), max(times[2], times[1] + step, times[0] + 2 * step)]


def load_strings(path: str = STRINGS_FILE) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_strings(strings: dict, path: str = STRINGS_FILE) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(strings, ensure_ascii=False, indent=1) + "\n")


def line_keys(data: dict, texts: dict) -> dict:
    """Which text tells the story on a level's card, by the level's id: the one of its place."""
    keys = {}
    for c, chapter in enumerate(data["chapters"], start=1):
        levels = chapter["levels"]
        for place, level in enumerate(levels, start=1):
            key = f"story.chapter_{c}.{place}"
            if place == len(levels) and (f"story.chapter_{c}.end" in texts or key not in texts):
                key = f"story.chapter_{c}.end"
            keys[int(level["id"])] = key
    return keys


def carry_lines(before: dict, after: dict, texts: dict) -> dict:
    """The texts for the campaign `after` a level came into a chapter or left it: every level
    keeps its line. A move within a chapter changes nothing: its story stays in order."""

    def ids(data: dict, c: int) -> list:
        return [int(level["id"]) for level in data["chapters"][c]["levels"]]

    old, new = line_keys(before, texts), line_keys(after, texts)
    out = dict(texts)
    for c in range(len(after["chapters"])):
        if set(ids(before, c)) == set(ids(after, c)):
            continue
        start = f"story.chapter_{c + 1}."
        rows = {new[lvl]: texts[old[lvl]] for lvl in ids(after, c) if texts.get(old.get(lvl, ""))}
        put, kept = False, {}
        for key, text in out.items():
            if not key.startswith(start):
                kept[key] = text
            elif not put:
                kept.update(rows)
                put = True
        out = kept if put else {**kept, **rows}
    return out


def rearrange(before: dict, after: dict) -> None:
    """Write a campaign with a level at a new place: levels, level cards, docs."""
    strings = load_strings()
    texts = carry_lines(before, after, strings[LANGUAGE])
    if texts != strings[LANGUAGE]:
        save_strings({**strings, LANGUAGE: texts})
    save(after)
    write_docs(after)


# --- docs/campaign.md --------------------------------------------------------


def _ids_text(ids: List[int]) -> str:
    """[0, 41, 1, 2, 3] -> "0, 41, 1-3"."""
    runs: List[List[int]] = []
    for lvl in ids:
        if runs and lvl == runs[-1][1] + 1:
            runs[-1][1] = lvl
        else:
            runs.append([lvl, lvl])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in runs)


def _table(head: List[str], rows: List[List[str]]) -> List[str]:
    lines = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    return lines + ["| " + " | ".join(str(cell).replace("|", "\\|") for cell in row) + " |" for row in rows]


def tables(data: dict) -> dict:
    """The generated parts of docs/campaign.md by the name of their markers."""
    chapters = data.get("chapters", [])
    ids = [[int(level["id"]) for level in chapter["levels"]] for chapter in chapters]
    overview = [
        [str(n), _ids_text(ids[n - 1]), chapter.get("world", ""), chapter.get("arc", "")]
        for n, chapter in enumerate(chapters, start=1)
    ]
    levels: List[str] = []
    for n, chapter in enumerate(chapters, start=1):
        rows = [
            [level["id"], level["name"], level.get("setting", ""), level.get("gameplay", "")]
            for level in chapter["levels"]
        ]
        levels += ["", f"### Chapter {n}: {chapter['name']} ({_ids_text(ids[n - 1])})", ""]
        levels += _table(["#", "Name", "Story setting", "Gameplay"], rows)
    return {"chapters": _table(["Chapter", "Levels", "World", "Arc"], overview), "levels": levels[1:]}


def docs_text(data: dict, page: str) -> str:
    """The page with its tables as `data` has them."""
    for name, lines in tables(data).items():
        first = page.index("\n", page.index(f"<!-- {name}:")) + 1
        last = page.index(f"<!-- /{name} -->")
        page = page[:first] + "\n" + "\n".join(lines) + "\n\n" + page[last:]
    return page


def write_docs(data: dict, path: str = DOCS_FILE) -> bool:
    """Bring docs/campaign.md in step; True if it changed."""
    with open(path, encoding="utf-8") as f:
        old = f.read()
    new = docs_text(data, old)
    if new != old:
        with open(path, "w", encoding="utf-8") as f:
            f.write(new)
    return new != old


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.campaign", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("list")
    sub.add_parser("check")
    sub.add_parser("next-id")
    sub.add_parser("docs")
    for cmd in ("move", "add"):
        p = sub.add_parser(cmd)
        p.add_argument("level", type=int)
        where = p.add_mutually_exclusive_group(required=True)
        where.add_argument("--after", type=int)
        where.add_argument("--before", type=int)
        if cmd == "add":
            p.add_argument("--name", required=True)
            p.add_argument("--setting", default="")
            p.add_argument("--gameplay", default="", help="what the player does there, for docs/campaign.md")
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
    if args.cmd == "docs":
        print(f"{DOCS_FILE}: " + ("written" if write_docs(data) else "is in step"))
        return 0
    if args.cmd in ("move", "add"):
        before = copy.deepcopy(data)
        if args.cmd == "move":
            move(data, args.level, args.after, args.before)
        else:
            add(data, args.level, args.name, args.setting, args.after, args.before, args.gameplay)
        rearrange(before, data)
        print(f"data/levels.json: level {args.level} is now at place {order(data).index(args.level) + 1}")
        if args.cmd == "add":
            print("A new level also needs its line on the level card and its preview: write the one on the Level tab")
            print(f"of the editor (python editor.py {args.level}), Cmd R there makes the rest")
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
