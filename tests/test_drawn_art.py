"""The art drawn for HD graphics (data/images_hd) and the ground laid out from it."""

import json
import os

import pygame
import pytest

from scripts import ground, hd
from scripts.asset_manager import AssetManager
from scripts.entities import afterimage, flip_x

LOW, HIGH = "data/images", hd.ART_ROOT


def _files(root):
    return sorted(
        os.path.relpath(os.path.join(folder, name), root)
        for folder, _dirs, names in os.walk(root)
        for name in names
        if name.endswith(".png")
    )


def _same(a, b):
    return a.get_size() == b.get_size() and pygame.image.tobytes(a, "RGBA") == pygame.image.tobytes(b, "RGBA")


@pytest.fixture(autouse=True)
def display():
    pygame.display.set_mode((64, 64))


def test_every_hd_picture_has_a_plain_one_of_half_its_size():
    files = _files(HIGH)
    assert files
    for rel in files:
        big, small = pygame.image.load(os.path.join(HIGH, rel)), pygame.image.load(os.path.join(LOW, rel))
        assert big.get_size() == tuple(hd.DENSITY * n for n in small.get_size()), rel


@pytest.mark.parametrize("figure", ["player/default", "enemy/idle", "enemy/run"])
def test_a_redrawn_figure_has_all_its_frames_in_hd(figure):
    """No single frame may fall back to the machine-made look in the middle of a move."""
    rel = [f for f in _files(LOW) if f.startswith(f"entities/{figure}/")]
    assert rel and set(rel) == {f for f in _files(HIGH) if f.startswith(f"entities/{figure}/")}


def test_every_tile_on_a_map_has_a_picture():
    """One without is solid but not to be seen."""
    pictures = {kind: len(_files(f"{LOW}/tiles/{kind}")) for kind in os.listdir(f"{LOW}/tiles")}
    missing = []
    for name in os.listdir("data/maps"):
        with open(f"data/maps/{name}", encoding="utf-8") as f:
            tiles = json.load(f)["map_data"]["tilemap"].values()
        missing += [(name, t) for t in tiles if t["type"] in pictures and t["variant"] >= pictures[t["type"]]]
    assert missing == []


def test_twins_come_from_the_drawn_art_also_after_a_change():
    frame = AssetManager.get().get_image("entities/player/default/idle/00.png")
    drawn = pygame.image.load(os.path.join(HIGH, "entities/player/default/idle/00.png"))
    assert _same(hd.twin(frame), drawn)
    assert not _same(hd.twin(frame), pygame.transform.scale2x(frame))
    assert _same(hd.twin(flip_x(frame)), pygame.transform.flip(drawn, True, False))
    ghost = afterimage(frame, 90)
    assert hd.twin(ghost).get_size() == tuple(hd.DENSITY * n for n in ghost.get_size())
    assert hd.drawn_twin(pygame.Surface((4, 4))) is None


def _lay(tiles, density=1):
    """Draw a set of grass tiles as Tilemap does."""
    grid = {t: {"type": "grass"} for t in tiles}
    s = 16 * density
    out = pygame.Surface((6 * s, 6 * s), pygame.SRCALPHA)
    for x, y in tiles:
        ground.cut(out, (x * s, y * s), ground.draw(out, (x * s, y * s), grid, x, y, "grass", density))
    return out


@pytest.mark.parametrize("density", [1, hd.DENSITY])
def test_ground_fills_its_tiles_and_nothing_else(density):
    tiles = {(x, y) for x in range(1, 5) for y in range(1, 4)} | {(5, 5)}
    out, s = _lay(tiles, density), 16 * density
    for x in range(6):
        for y in range(6):
            part = out.subsurface((x * s, y * s, s, s))
            solid = pygame.mask.from_surface(part).count() / (s * s)
            assert solid > 0.85 if (x, y) in tiles else solid == 0, (x, y)


def test_ground_gets_an_edge_wherever_it_meets_the_air():
    block = {(x, y) for x in range(5) for y in range(5)}
    fill, _ = ground.sheets("grass")
    whole = _lay(block)

    def inside(out, x, y):
        return _same(out.subsurface((x * 16, y * 16, 16, 16)), fill.subsurface((x * 16, y * 16, 16, 16)))

    assert inside(whole, 2, 2)
    assert not any(inside(whole, x, y) for x, y in ((0, 2), (4, 2), (2, 0), (2, 4)))
    # A tile missing diagonally shows an inner corner, which no autotile variant has
    assert not inside(_lay(block - {(1, 1)}), 2, 2)


def test_the_inside_of_the_ground_does_not_show_above_its_edge():
    """The finer top edges dip a pixel between their tufts: brown dashes lay on the grass there."""
    out = _lay({(x, y) for x in range(1, 5) for y in range(1, 4)}, hd.DENSITY)
    fill, _ = ground.sheets("grass", hd.DENSITY)
    s = 16 * hd.DENSITY
    row = [out.get_at((x, s)) for x in range(s, 5 * s)]
    dips = [x for x, color in enumerate(row) if color.a == 0]
    assert dips  # air, not a straight line
    assert not any(color.a and color == fill.get_at((s + x, s)) for x, color in enumerate(row))
