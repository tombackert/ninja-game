"""The editor's level (tools/editor/document.py) and what is done with a piece of it
(selection.py), on every map: whatever is changed and taken back leaves the same file."""

import glob
import os

import pytest

from scripts import map_format
from tools.editor import diff, document
from tools.editor.document import Document, cell_of, copy_tile, new_map
from tools.editor.selection import Clip, Selection, drop, everything, flip, footprint, in_box, move, remove, take

MAPS = sorted(os.path.basename(p)[:-5] for p in glob.glob("data/maps/*.json"))


def _file(name: str) -> str:
    with open(f"data/maps/{name}.json", encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize("name", MAPS)
def test_every_level_can_be_opened_changed_and_brought_back_to_the_letter(name):
    text = _file(name)
    doc = Document(name)
    assert doc.text() == text  # opening and saving changes nothing
    with doc.step("Change a lot"):
        for x in range(5):
            doc.put((x, 3), {"type": "stone", "variant": 0})
            doc.put((x, -30), {"type": "coin", "variant": 0})
        for key in list(doc.tiles)[:200]:
            doc.put(cell_of(key), None)
        for cell in [c for c, _t in doc.objects()][:10]:
            doc.put(cell, None)
    changed = doc.text()
    assert doc.unsaved and changed != text
    doc.undo()
    assert doc.text() == text and not doc.unsaved
    doc.redo()
    assert doc.text() == changed
    doc.undo()

    with doc.step("Move everything"):
        there = move(doc, everything(doc), 3, -2)
    with doc.step("And back"):
        move(doc, there, -3, 2)
    assert doc.text() == text  # the objects keep their order, so a recorded plan still holds

    doc.replace(new_map(name), "Start over")
    doc.undo()
    assert doc.text() == text


@pytest.mark.parametrize("name", MAPS)
def test_every_level_can_be_mirrored_twice_and_kept_as_a_stamp(name):
    doc = Document(name)
    clip = take(doc, everything(doc))
    assert len(clip.tiles) == len(doc.tiles) and len(clip.water) == len(doc.water)
    sizes = [(cell, footprint(tile)) for cell, tile in clip.tiles.items()]
    wide = {cell for cell, size in sizes if size != (1, 1)}
    under = {(x + i, y + j) for (x, y), (w, h) in sizes for i in range(w) for j in range(h) if (x, y) in wide} - wide
    for axis in "xy":
        again = flip(flip(clip, axis), axis)
        assert again.water == clip.water and again.marks == clip.marks and again.offgrid == clip.offgrid
        assert len(again.tiles) == len(clip.tiles)
        moved = set(clip.tiles) - set(again.tiles)
        assert moved <= under  # a coin on the far end of a platform makes room for it
        for cell, tile in clip.tiles.items():
            if cell in moved:
                continue
            new = again.tiles[cell]
            assert new == tile or tile["type"] in ("moving_platform", "sawblade")  # (their path is written out)
    stamp = Clip.of_data(clip.data(), "stamp")
    assert (stamp.size, len(stamp.tiles), len(stamp.marks)) == (clip.size, len(clip.tiles), len(clip.marks))


def test_a_coin_on_the_far_end_of_a_platform_is_not_lost_in_the_mirror():
    clip = Clip(size=(5, 4))
    clip.tiles = {(1, 2): {"type": "moving_platform", "variant": 1, "pos": [1, 2]}}
    clip.tiles[(3, 2)] = {"type": "coin", "variant": 0, "pos": [3, 2]}
    new = flip(clip, "x").tiles
    assert {cell: tile["type"] for cell, tile in new.items()} == {(1, 2): "moving_platform", (1, 1): "coin"}


def _small() -> Document:
    return Document("small", new_map("small"))


def test_ground_gets_its_edges_when_a_step_ends():
    doc = _small()
    whole = {k: t["variant"] for k, t in doc.tiles.items() if t["type"] == "grass"}
    with doc.step("Cut a notch"):
        doc.put((5, 10), None)
    assert doc.at((4, 10))["variant"] != whole["4;10"] and doc.at((5, 11))["variant"] != whole["5;11"]
    doc.undo()
    assert {k: t["variant"] for k, t in doc.tiles.items() if t["type"] == "grass"} == whole


def test_a_cancelled_step_and_an_error_in_one_leave_nothing_behind():
    doc = _small()
    text = doc.text()
    doc.begin("Paint")
    doc.put((0, 0), {"type": "coin", "variant": 0})
    doc.cancel()
    assert doc.text() == text and not doc.done
    with pytest.raises(ZeroDivisionError), doc.step("Break"):
        doc.put((0, 0), {"type": "coin", "variant": 0})
        raise ZeroDivisionError
    assert doc.text() == text and not doc.in_step


def test_small_changes_of_the_same_thing_are_one_step():
    doc = _small()
    with doc.step("Place"):
        doc.put((14, 5), {"type": "moving_platform", "variant": 0})
    for width in (4, 5, 6):
        with doc.step("Wider", merge="width"):
            doc.change((14, 5), width=width)
    assert [s.label for s in doc.done] == ["Place", "Wider"]
    doc.undo()
    assert "width" not in doc.at((14, 5))


def test_a_step_that_changes_nothing_leaves_the_order_of_the_objects():
    """The order of the objects is that of their random numbers, and of the file."""
    doc = Document("3")
    before = doc.text()
    cell, tile = next(iter(doc.objects("coin")))
    with doc.step("Take it and put it back"):
        doc.put(cell, None)
        doc.put(cell, copy_tile(tile))
    assert not doc.done and doc.text() == before


def test_a_value_that_is_the_default_leaves_the_line():
    doc = _small()
    with doc.step("Place"):
        doc.put((14, 9), {"type": "spring", "variant": 0, "power": 3.0})
        doc.change((14, 9), {"power": 5.0}, power=5.0)
    assert "power" not in doc.at((14, 9))


def test_a_piece_moves_with_its_marks_and_a_removed_one_takes_them_along():
    doc = _small()
    with doc.step("Mark"):
        doc.set("notes", [{"at": [0, 8, 5, 9], "text": "here it starts"}])
        doc.set("parts", [{"at": [0, 5, 40, 14], "name": "all of it"}])
        doc.set("offgrid", [{"type": "coin", "variant": 0, "pos": [20, 130]}])
    piece = in_box(doc, (0, 7, 12, 13))
    assert len(piece.marks) == 1 and len(piece.offgrid) == 1  # the part is larger than the frame
    with doc.step("Move"):
        piece = move(doc, piece, 2, 1)
    assert doc.get("notes")[0]["at"] == [2, 9, 7, 10] and doc.offgrid[0]["pos"] == [52, 146]
    assert doc.start == (5, 10)
    with doc.step("Remove"):
        remove(doc, piece)
    assert not doc.get("notes") and not doc.offgrid and doc.start is None and doc.get("parts")


def test_a_mirrored_platform_spikes_and_current_look_the_other_way():
    doc = _small()
    with doc.step("Place"):
        doc.put((14, 2), {"type": "moving_platform", "variant": 0, "width": 2, "dx": 4})
        doc.put((14, 4), {"type": "spikes", "variant": 2})
        doc.pour((15, 4), 1)
    clip = flip(take(doc, in_box(doc, (14, 2, 19, 4))), "x")
    w = clip.size[0]
    with doc.step("Put down"):
        drop(doc, clip, (30, 2))
    assert doc.at((30 + w - 2, 2))["dx"] == -4  # its first tile is the left one again
    assert doc.at((30 + w - 1, 4))["variant"] == 3
    assert doc.water[(30 + w - 2, 4)] == 2


def test_the_difference_to_another_version_and_putting_it_back():
    old = Document("6").copy()
    doc = Document("6")
    assert not diff.compare(old, doc)
    ground = next(cell_of(k) for k, t in doc.tiles.items() if t["type"] == "grass")
    coin = next(c for c, _t in doc.objects("coin"))
    with doc.step("Change"):
        doc.put(ground, None)
        doc.put(coin, {"type": "heart", "variant": 0})
        doc.put((0, -200), {"type": "coin", "variant": 0})
        doc.set("about", ["New"])
    found = diff.compare(old, doc)
    assert set(found.gone) == {ground} and found.changed == {coin} and found.added == {(0, -200)}
    assert found.other == ["about"] and found.text() == "1 new, 1 changed, 1 gone, about"
    diff.put_back(doc, old, [ground, coin, (0, -200)])
    assert diff.compare(old, doc).text() == "about"


def test_the_last_commit_is_read_from_git():
    data = diff.committed("data/maps/0.json")
    assert data is None or data["map_data"]["tilemap"]  # (no git in a packed copy of the project)
    assert diff.committed("data/maps/no-such-level.json") is None
    assert diff.compare(None, _small()).text() == "not in the last commit yet"


def test_saving_writes_the_file_and_a_new_level_needs_it(tmp_path):
    doc = Document("fresh", new_map("fresh"), maps_dir=str(tmp_path))
    assert doc.unsaved
    doc.save()
    assert not doc.unsaved and map_format.load(doc.path)["map_data"]["tilemap"]
    assert Document("fresh", maps_dir=str(tmp_path)).text() == doc.text()


def test_a_level_is_not_saved_when_undo_does_not_reach_its_file(monkeypatch):
    """Only so many steps are kept: with all of them taken back the level counted as saved."""
    monkeypatch.setattr(document, "STEPS", 5)
    doc = Document("3")
    for x in range(8):
        with doc.step("Paint"):
            doc.put((x, -400), {"type": "stone", "variant": 0})
    while doc.undo():
        pass
    assert doc.at((0, -400)) is not None and doc.unsaved


def test_a_stroke_that_was_given_up_can_end_without_harm():
    doc = Document("3")
    doc.begin("Paint")
    doc.put((0, -400), {"type": "stone", "variant": 0})
    with pytest.raises(RuntimeError), doc.step("Something in it"):
        raise RuntimeError
    assert doc.at((0, -400)) is None
    assert not doc.commit()  # the mouse button comes up later
    with doc.step("The next one"):
        doc.put((0, -400), {"type": "stone", "variant": 0})
    assert len(doc.done) == 1


@pytest.mark.parametrize("text", ["[]", "{}", '{"map_data": {"tilemap": {}}}', "", '{"format": 99}'])
def test_a_file_that_is_no_map_is_not_taken_for_an_empty_level(text, tmp_path):
    """It opened as one, and the next save wrote nothing over it."""
    path = tmp_path / "broken.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        Document("broken", path=str(path))


def test_a_boss_that_was_cut_can_be_put_down_more_than_once():
    doc = Document("42")
    clip = take(doc, Selection(marks={("boss", 0)}))
    for x in (0, 10):
        with doc.step("Paste"):
            sel = drop(doc, clip, (x, 0))
        assert sel.marks == {("boss", 0)} and doc.get("boss")["arena"][0] == x
        assert sel.bounds(doc)[0] == x
