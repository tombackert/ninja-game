"""The checkpoint's banner and the flag at the end (scripts/banners.py)."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

from types import SimpleNamespace  # noqa: E402

import pygame  # noqa: E402

from scripts import banners  # noqa: E402
from scripts.checkpoints import Checkpoint  # noqa: E402
from scripts.rng_service import RNGService  # noqa: E402
from scripts.ui import UI  # noqa: E402

SIZE = (120, 120)


def _game(solid=lambda pos: False, tick=100):
    pygame.init()
    return SimpleNamespace(
        flags=[pygame.Rect(40, 84, 16, 16)],
        checkpoints=[],
        tick=tick,
        outro=None,
        endpoint=False,
        player=None,
        tilemap=SimpleNamespace(solid_check=solid),
    )


def _checkpoint(hoisted: bool) -> Checkpoint:
    return Checkpoint({"variant": int(hoisted)}, pygame.Rect(40, 68, 16, 32), (40, 84))


def _draw(game) -> pygame.Surface:
    surf = pygame.Surface(SIZE, pygame.SRCALPHA)
    banners.render(surf, game, (0, 0))
    return surf


def test_the_flag_climbs_the_pole_and_turns_to_gold():
    game = _game()
    flag = banners.finish_flags(game)[0]
    assert flag.age(game) is None and flag.pole_h == banners.POLE_H
    waiting = flag.height(None)
    heights = [flag.height(age) for age in range(banners.SNAP + 1)]
    assert max(heights) > waiting  # it dips first
    assert heights[-1] == banners.FLAG_HIGH < waiting
    dark = flag.light(game)
    game.outro = SimpleNamespace(age=0, flag_center=game.flags[0].center)
    seen = set()
    for age in range(0, 112, 4):
        game.outro.age = age
        seen.add(pygame.image.tobytes(_draw(game), "RGBA"))
    assert len(seen) > 20  # it moves all the way through
    lit = flag.light(game)
    assert lit[2] > dark[2] and (dark[3], lit[3]) == (0, 1)


def test_the_gate_lies_whole_on_the_flag_at_both_densities():
    pygame.init()
    for k, rows in banners.GATE.items():
        for gold, sign in ((False, (252, 240, 220)), (True, (176, 34, 46))):
            cloth = banners._flag_cloth(gold, k)
            assert cloth.get_size() == (banners.FLAG_W * k, banners.FLAG_H * k)
            shown = sum(cloth.get_at((x, y))[:3] == sign for x in range(cloth.width) for y in range(cloth.height))
            assert shown == "".join(rows).count("W")


def test_a_flag_raised_by_a_team_mate_needs_no_level_end():
    game = _game()
    flag = banners.finish_flags(game)[0]
    game.flag_raised = True
    assert flag.age(game) == 0
    game.tick += 30
    assert flag.age(game) == 30
    game.flag_raised = False
    assert flag.age(game) is None


def test_the_flag_fits_under_a_low_ceiling_and_beside_a_wall():
    low = banners.finish_flags(_game(solid=lambda pos: pos[1] < 50))[0]
    assert low.pole_h == banners.POLE_LOW and low.top >= 50
    beside = banners.finish_flags(_game(solid=lambda pos: pos[0] > 56))[0]
    assert beside.side == -1
    assert banners.finish_flags(_game())[0].side == 1


def test_the_checkpoint_unrolls_once_and_hangs_down_after_a_respawn():
    game = _game()
    game.flags = []
    game.checkpoints = [_checkpoint(False)]
    banner = banners.checkpoint_banners(game)[0]
    furled = _draw(game)
    assert banner.age(game) is None and banner.light(game)[2] == 0
    game.checkpoints[0].tile["variant"] = 1
    assert banner.age(game) == 0
    game.tick += 60
    assert banner.age(game) == 60 and banner.light(game)[2] == 1
    unrolled = _draw(game)
    cloth = pygame.Rect(46, 66, 16, 20)  # below the crossbar
    assert not pygame.mask.from_surface(furled.subsurface(cloth)).count() > 40
    assert pygame.mask.from_surface(unrolled.subsurface(cloth)).count() > 120
    # Loaded with the banner already up: no second show
    again = _game()
    again.checkpoints = [_checkpoint(True)]
    assert banners.checkpoint_banners(again)[0].age(again) == 9999


def test_banners_leave_the_games_random_numbers_alone():
    rng = RNGService.get()
    before = rng.get_state()
    game = _game()
    game.checkpoints = [_checkpoint(True)]
    for _ in range(20):
        game.tick += 1
        _draw(game)
    assert rng.get_state() == before


def test_a_faint_glow_does_not_colour_the_worlds_outline():
    """The software path's outline took its colour from pixels too faint to be outlined."""
    pygame.init()
    display = pygame.Surface((40, 40), pygame.SRCALPHA)
    pygame.draw.rect(display, (90, 60, 40, 255), (20, 0, 20, 40))
    glow = pygame.Surface((20, 40), pygame.SRCALPHA)
    glow.fill((140, 255, 226, 40))
    display.blit(glow, (0, 0))
    game = SimpleNamespace(
        display=display,
        tilemap=SimpleNamespace(render=lambda *a, **k: None),
        enemies=[],
        players=[],
        dead=0,
        projectiles=SimpleNamespace(get_draw_commands=list),
        sparks=[],
        cm=SimpleNamespace(render=lambda *a, **k: None),
    )
    out = pygame.Surface((40, 40), pygame.SRCALPHA)
    UI.render_game_elements(game, (0, 0), backdrop=out, skip_backdrop=True)
    assert out.get_at((19, 20)) == (0, 0, 0, 180)
    assert out.get_at((10, 20)).a == 0
