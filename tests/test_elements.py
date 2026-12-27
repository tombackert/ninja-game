"""The ready parts of the editor (tools/worlds/elements.py), at every size they offer, and
the jumps it shows (tools/worlds/reach.py)."""

import pytest

from scripts import map_format
from tools.editor.document import Document, new_map
from tools.editor.selection import drop, element_clip, flip
from tools.worlds import lint, reach
from tools.worlds.elements import ELEMENTS
from tools.worlds.mapfile import MapLevel


IN_THE_SEA = ("Air pocket", "Current")  # their openings lead into the water around them


def _pool(doc: Document, w: int, h: int) -> None:
    """Water in a basin, with two tiles around the box from (0, 0) on."""
    for x in range(-3, w + 3):
        for y in range(-3, h + 3):
            rim = x in (-3, w + 2) or y == h + 2
            doc.put((x, y), {"type": "stone", "variant": 0}) if rim else doc.pour((x, y), 0)


@pytest.mark.parametrize("name", sorted(ELEMENTS))
@pytest.mark.parametrize("size", ["value", "lo", "hi"])
def test_an_element_is_sound_at_every_size(name, size):
    el = ELEMENTS[name]
    clip = element_clip(el, {n.name: getattr(n, size) for n in el.numbers}, "stone")
    assert clip.tiles and min(x for x, _y in clip.tiles) >= 0 and min(y for _x, y in clip.tiles) >= 0
    for axis in "xy":
        assert flip(clip, axis).size == clip.size
    doc = Document("sheet", map_format.empty_map("sheet"), path="sheet.json")
    with doc.step("Put it down"):
        if name in IN_THE_SEA:
            _pool(doc, *clip.size)
        drop(doc, clip, (0, 0))
    ml = MapLevel("sheet", doc.copy())
    assert [str(f) for f in lint.errors(lint.lint(ml, rules=("mounted", "water", "mover-path")))] == []


def test_a_level_made_of_elements_is_as_its_numbers_say():
    clip = element_clip(ELEMENTS["Island"], {"width": 9, "depth": 2, "root": 0}, "sand")
    assert clip.size == (9, 2) and {t["type"] for t in clip.tiles.values()} == {"sand"}


def test_the_jumps_from_a_ledge():
    doc = Document("jump", new_map("jump"))  # ground over 0-11 and 16-31, a gap of four
    solids = doc.level().solids()
    assert reach.standing(solids, (11, 4)) == (11, 9)
    assert reach.standing(solids, (11, 11)) is None and reach.standing(solids, (14, 4)) is None
    found = reach.reach_from((11, 9), solids)
    assert any(x >= 16 for x, _y in found.stands)  # he gets over
    wide = Document("wide", new_map("wide"))
    with wide.step("A gap of forty"):
        for x in range(16, 32):
            for y in range(10, 13):
                wide.put((x, y), None)
                wide.put((x + 36, y), {"type": "grass", "variant": 0})
    assert not any(x >= 16 for x, _y in reach.reach_from((11, 9), wide.level().solids()).stands)
