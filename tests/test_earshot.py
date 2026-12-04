"""Sounds the world makes on its own are heard only around the player (audio_service.earshot_volume)."""

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from types import SimpleNamespace  # noqa: E402

from scripts.audio_service import EARSHOT_EDGE_VOLUME, EARSHOT_X, EARSHOT_Y, earshot_volume  # noqa: E402
from scripts.hazards import SpringPad  # noqa: E402


class _Audio:
    def __init__(self):
        self.played = []

    def play(self, name, loops=0, volume=1.0):
        self.played.append((name, volume))


def _game(*player_positions):
    players = [SimpleNamespace(pos=[x, y]) for x, y in player_positions]
    return SimpleNamespace(
        players=players, player=players[0] if players else None, audio=_Audio(), sparks=[], replaying=False
    )


def test_volume_is_full_nearby_fades_to_the_edge_and_is_silent_beyond():
    g = _game((1000, 500))
    assert earshot_volume(g, (1000, 500)) == 1.0
    assert earshot_volume(g, (1000 + EARSHOT_X * 0.5, 500)) == 1.0
    assert earshot_volume(g, (1000 + EARSHOT_X, 500)) == EARSHOT_EDGE_VOLUME
    assert EARSHOT_EDGE_VOLUME < earshot_volume(g, (1000, 500 - EARSHOT_Y * 0.75)) < 1.0
    assert earshot_volume(g, (1000 + EARSHOT_X + 1, 500)) == 0.0
    assert earshot_volume(g, (1000, 500 + EARSHOT_Y + 1)) == 0.0


def test_the_nearest_player_counts_and_no_player_means_full_volume():
    g = _game((0, 0), (5000, 0))
    assert earshot_volume(g, (5010, 0)) == 1.0
    assert earshot_volume(SimpleNamespace(players=[], player=None), (0, 0)) == 1.0


def _bounce(game, x, y):
    pad = SpringPad({"pos": [x // 16, y // 16], "variant": 0})
    frog = SimpleNamespace(
        pos=[float(x), float(y)],
        velocity=[0.0, 1.0],
        collisions={"down": True, "up": False, "left": False, "right": False},
    )
    assert pad.trigger(frog, 100, game)
    return game.audio.played


def test_a_frog_on_a_far_spring_is_not_heard():
    g = _game((0, 0))
    assert _bounce(g, 3000, 0) == []  # bounces all level long, silently
    near = _bounce(_game((0, 0)), 64, 0)
    assert near == [("spring", 1.0)]
