"""Browser render paths that avoid per-pixel blends (no SIMD in WASM).

Each one must draw what the desktop path draws: the mask outline, the graded
level and the menu demo drawn at game size and upscaled.
"""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import random  # noqa: E402

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts import menu_demo, web_runtime  # noqa: E402
from scripts.atmosphere import Atmosphere  # noqa: E402
from scripts.ui import UI  # noqa: E402

SIZE = (1280, 720)
GAME = (640, 360)


@pytest.fixture(autouse=True)
def _display():
    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode(SIZE)
    menu_demo.reset()
    yield
    menu_demo.reset()


def _web(monkeypatch, on=True):
    monkeypatch.setattr(web_runtime, "is_web", lambda: on)


def _sprites(seed=1) -> pygame.Surface:
    """A display like the game's: cleared to (0, 0, 0, 0), sprites of mixed alpha."""
    rng = random.Random(seed)
    display = pygame.Surface(GAME, pygame.SRCALPHA)
    display.fill((0, 0, 0, 0))
    for _ in range(300):
        alpha = rng.choice((0, 128, 200, 255, 255))
        color = (rng.randrange(256), rng.randrange(256), rng.randrange(256), alpha) if alpha else (0, 0, 0, 0)
        x, y = rng.randrange(-10, GAME[0]), rng.randrange(-10, GAME[1])
        display.fill(color, (x, y, rng.randrange(1, 30), rng.randrange(1, 30)))
    return display


class _Stub:
    """Just enough of a game for UI.render_game_elements to reach the outline."""

    def __init__(self, display, backdrop):
        self.display = display
        self.display_2 = backdrop
        self.show_clouds = False
        self.tilemap = type("T", (), {"water": None, "render": lambda *a, **k: None})()
        self.enemies, self.players, self.dead = [], [], False
        self.projectiles = type("P", (), {"get_draw_commands": lambda self: []})()
        self.sparks = []
        self.cm = type("C", (), {"render": lambda *a, **k: None})()


def _outline_onto(backdrop, monkeypatch, web):
    _web(monkeypatch, web)
    UI._outline_buf = None
    UI.render_game_elements(_Stub(_sprites(), backdrop), (0, 0), backdrop=backdrop)
    return pygame.image.tobytes(backdrop, "RGBA")


@pytest.mark.parametrize("kind", ["opaque", "srcalpha"])
def test_the_mask_outline_draws_the_blended_outline(monkeypatch, kind):
    screen = pygame.display.get_surface()

    def backdrop():
        surf = pygame.Surface(GAME, 0, screen) if kind == "opaque" else pygame.Surface(GAME, pygame.SRCALPHA)
        surf.fill((30, 60, 90, 255))
        return surf

    desktop = _outline_onto(backdrop(), monkeypatch, web=False)
    browser = _outline_onto(backdrop(), monkeypatch, web=True)
    assert len(desktop) == len(browser)
    # The same picture, up to the 1-step rounding of a surface-alpha blend
    assert max(abs(a - b) for a, b in zip(desktop, browser)) <= 1
    assert desktop != pygame.image.tobytes(backdrop(), "RGBA")  # (there is an outline)


def test_the_grade_blits_what_a_blend_fill_would(monkeypatch):
    atmo = Atmosphere("background-mars.png")
    rng = random.Random(3)
    for flags in (0, pygame.SRCALPHA):
        surf = pygame.Surface((64, 36), flags)
        for x in range(64):
            for y in range(36):
                rgb = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
                surf.set_at((x, y), (*rgb, rng.choice((0, 90, 255))))
        expected = surf.copy()
        expected.fill(atmo._grade_mul, special_flags=pygame.BLEND_RGB_MULT)
        expected.fill(atmo._grade_add, special_flags=pygame.BLEND_RGB_ADD)
        atmo.grade_level(surf)
        assert pygame.image.tobytes(surf, "RGBA") == pygame.image.tobytes(expected, "RGBA")


def test_the_browser_draws_the_menu_demo_at_game_size_then_upscales_it(monkeypatch):
    clips = list(menu_demo.load_clips())[:1]
    pictures = []

    def shade(picture):
        pictures.append(picture.get_size())
        picture.fill((255, 0, 0), (0, 0, 2, 2))

    _web(monkeypatch, True)
    demo = menu_demo.MenuDemo(clips)
    surface = pygame.Surface(SIZE, 0, pygame.display.get_surface())
    demo.render(surface, overlay=shade)
    assert pictures == [GAME]
    # The shade went on before the upscale: one game pixel is 2x2 window pixels
    assert surface.get_at((3, 3))[:3] == (255, 0, 0) and surface.get_at((4, 4))[:3] != (255, 0, 0)

    _web(monkeypatch, False)
    pictures.clear()
    demo.render(surface, overlay=shade)
    assert pictures == [SIZE]  # the desktop shades the window-sized picture
