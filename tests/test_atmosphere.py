"""Per-world atmosphere (scripts/atmosphere.py): layers, particles, light."""

import os

import pygame
import pytest

from scripts import map_format, ruins
from scripts.atmosphere import WORLDS, Atmosphere, look_for, vignette, world_for
from scripts.renderer import Renderer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module", autouse=True)
def pygame_init():
    pygame.init()
    yield


def test_every_map_background_has_a_world():
    seen = set()
    for name in os.listdir(os.path.join(ROOT, "data", "maps")):
        if not name.endswith(".json"):
            continue
        meta = map_format.load(os.path.join(ROOT, "data", "maps", name)).get("meta_data", {})
        bg = meta.get("background")
        look = look_for(bg)
        # An unknown background falls back to the sky: only the default may
        if bg is not None:
            assert WORLDS[look]["background"] == bg, name
        assert world_for(bg) in WORLDS
        seen.add(look)
    assert seen | {"jungle"} == set(WORLDS)  # (no level of the campaign plays in the jungle)


def test_every_world_loads_all_its_layers():
    for name, spec in WORLDS.items():
        atmo = Atmosphere(spec["background"])
        atmo._ensure()
        assert len(atmo._layers) == len(spec["layers"]), name
        for layer in atmo._layers:
            assert layer.img.get_width() == 640, name
            if layer.anchor != "free":
                assert layer.fill is not None and tuple(layer.fill)[:3] != (0, 0, 0), name


def test_open_world_layers_follow_the_camera_at_their_depth():
    atmo = Atmosphere("background-desert.png")
    d2 = pygame.Surface((641, 361), pygame.SRCALPHA)
    atmo.render_back(d2, (0.0, 0.0), home_y=0.0)
    far = atmo._layers[0]
    x0, y0 = atmo._place(far, (0.0, 0.0))
    x1, y1 = atmo._place(far, (100.0, 40.0))
    assert (x0 - x1) % 640 == pytest.approx(100 * far.depth)
    assert y0 - y1 == pytest.approx(40 * far.ydepth)
    # Never further than MAX_SHIFT_Y vertically
    _, y2 = atmo._place(far, (0.0, 1e6))
    assert y0 - y2 == pytest.approx(60)


def test_cave_light_is_brightest_at_the_player():
    atmo = Atmosphere("background-cave.png")
    world = pygame.Surface((641, 361), pygame.SRCALPHA)
    world.fill((200, 200, 200, 255))
    out = pygame.Surface((641, 361))
    atmo.compose_lit(out, world, (0.0, 0.0), light_at=(100, 100))
    at_player = sum(out.get_at((100, 100))[:3])
    far_away = sum(out.get_at((600, 340))[:3])
    assert at_player == 600
    assert far_away < at_player * 0.75


def test_cave_light_fills_the_same_share_of_a_closer_view():
    # The close camera (480x270) must not show just the bright middle of a
    # pool sized for the classic view: the same spot on screen is as dark
    atmo = Atmosphere("background-cave.png")
    shades = []
    for w, h in ((640, 360), (480, 270)):
        world = pygame.Surface((w + 1, h + 1), pygame.SRCALPHA)
        world.fill((200, 200, 200, 255))
        out = pygame.Surface((w + 1, h + 1))
        atmo.compose_lit(out, world, (0.0, 0.0), light_at=(w / 2, h / 2))
        assert sum(out.get_at((w // 2, h // 2))[:3]) == 600
        shades.append(sum(out.get_at((w * 7 // 8, h // 2))[:3]))
    assert shades[1] == pytest.approx(shades[0], abs=12)


def test_particles_hold_still_during_hitstop():
    from game import Game

    g = Game()
    g.load_level(0)
    r = Renderer(show_perf=False)
    surface = pygame.Surface((g.BASE_W, g.BASE_H))
    r.render(g, surface)
    frame = g.atmosphere.frame
    g.hitstop = 3
    r.render(g, surface)
    assert g.atmosphere.frame == frame
    g.hitstop = 0
    r.render(g, surface)
    assert g.atmosphere.frame == frame + 1


def test_the_sea_of_clouds_drifts_by_itself():
    atmo = Atmosphere(WORLDS["sky"]["background"])
    atmo.render_back(pygame.Surface((640, 360), pygame.SRCALPHA), (0.0, 0.0))
    before = [atmo._place(layer, (0.0, 0.0)) for layer in atmo._layers]
    for _ in range(100):
        atmo.update()
    after = [atmo._place(layer, (0.0, 0.0)) for layer in atmo._layers]
    moved = [round((x0 - x1) % 640, 3) for (x0, _), (x1, _) in zip(before, after)]
    assert moved == [0, 2.0, 0, 4.5]  # mountain, far clouds, islands, near clouds
    assert [y for _, y in before] == [y for _, y in after]


def test_no_landmark_stands_on_mars():
    picks = range(64)
    for world in ruins.WORLDS:
        pieces = {ruins.choose(world, tiles, 3, pick)[1] for tiles in (3, 4) for pick in picks}
        assert ("mark" in pieces) == (world != "mars"), world
        assert pieces <= set(ruins.CELLS), world


def test_layers_have_no_single_pixel_lines():
    """The layers are drawn as coarse as the tiles: every pixel belongs to a
    2x2 block of its color (tools/gen_backdrops.py, tools/gen_sky_art.py)."""
    for world in WORLDS:
        for i in range(len(WORLDS[world]["layers"])):
            img = pygame.image.load(os.path.join(ROOT, "data", "images", "parallax", world, f"{i}.png"))
            w, h = img.get_size()
            raw = pygame.image.tobytes(img, "RGB")
            px = [raw[k : k + 3] for k in range(0, len(raw), 3)]
            for y in range(h):
                for x in range(w):
                    c = px[y * w + x]
                    assert any(
                        px[y * w + (x + dx) % w] == c
                        and px[(y + dy) * w + (x + dx) % w] == c
                        and px[(y + dy) * w + x] == c
                        for dy in (-1, 1)
                        if 0 <= y + dy < h
                        for dx in (-1, 1)
                    ), f"{world}/{i}.png: single pixel at {(x, y)}"


def test_grade_tints_opaque_pixels_and_keeps_alpha():
    atmo = Atmosphere("background-mars.png")
    surf = pygame.Surface((8, 8), pygame.SRCALPHA)
    surf.fill((38, 36, 58, 255), (0, 0, 4, 8))  # stone on the left, nothing on the right
    atmo.grade_level(surf)
    graded = surf.get_at((1, 1))
    assert graded.a == 255 and tuple(graded)[:3] != (38, 36, 58)
    # Pulled toward the warm Mars haze: redder relative to blue than before
    assert graded.r - graded.b > 38 - 58
    assert surf.get_at((6, 6)).a == 0


def test_vignette_darkens_edges_most_in_the_corners_and_leaves_the_middle():
    size = (320, 180)
    vig, strips = vignette(size, 0.2)
    corner = vig.get_at((0, 0)).r
    edge = vig.get_at((size[0] // 2, 0)).r
    middle = vig.get_at((size[0] // 2, size[1] // 2)).r
    assert corner < edge < 255 and middle == 255
    assert corner >= round(255 * 0.8) - 2
    # Everything outside the strips is white: skipping it changes nothing
    for x in range(0, size[0], 7):
        for y in range(0, size[1], 7):
            if not any(r.collidepoint((x, y)) for r in strips):
                assert vig.get_at((x, y)).r >= 254, (x, y)


def test_every_world_has_a_grade():
    for name, spec in WORLDS.items():
        grade = spec["grade"]
        assert 0 <= grade["haze_a"] <= 0.2 and 0 <= grade["vignette"] <= 0.3, name


@pytest.mark.parametrize("world", ["desert", "mars", "lagoon", "sky"])
def test_clouds_drift_behind_the_land(world):
    """Desert, Mars and lagoon have land or sea down to the bottom of the picture, no cloud lies on it."""
    drawn = []

    class Sky:
        def render(self, surf, offset):
            drawn.append(surf.copy())

    atmosphere = Atmosphere(WORLDS[world].get("background"))
    out = pygame.Surface((640, 360))
    atmosphere.render_bg_and_layers(out, (0.0, 0.0), clouds=Sky())
    assert len(drawn) == (world != "sky")  # elsewhere they pass in front (UI.render_backdrop_elements)
    if drawn:  # the layers came after them
        assert pygame.image.tobytes(drawn[0], "RGB") != pygame.image.tobytes(out, "RGB")
