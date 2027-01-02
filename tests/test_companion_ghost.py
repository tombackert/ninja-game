"""Tests for gold-pace companion ghosts (CompanionGhost + ReplayManager + Options + HUD)."""

from __future__ import annotations

import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts import companions  # noqa: E402
from scripts.hud import GameHUD  # noqa: E402
from scripts.level_info import chapters, level_info  # noqa: E402
from scripts.replay import GOLD_GHOSTS_FILE, CompanionGhost, Pace, ReplayGhost, ReplayManager  # noqa: E402
from scripts.rng_service import RNGService  # noqa: E402
from scripts.settings import GHOST_MODES, settings  # noqa: E402
from scripts.states.game import GameState  # noqa: E402
from scripts.states.options import OptionsState  # noqa: E402
from scripts.timer import Timer  # noqa: E402
from tools import gen_gold_ghosts, gold_runs  # noqa: E402


@pytest.fixture(autouse=True)
def _restore_ghost_settings(monkeypatch):
    monkeypatch.setattr(settings, "_ghost_enabled", True)
    monkeypatch.setattr(settings, "_ghost_mode", "best")


def test_gold_ghosts_file_covers_all_non_boss_campaign_levels():
    assert GOLD_GHOSTS_FILE.exists(), "data/gold_ghosts.json must exist"
    bundle = json.loads(GOLD_GHOSTS_FILE.read_text(encoding="utf-8"))
    levels = bundle["levels"]
    expected = []
    for ch in chapters():
        for lid in ch.level_ids:
            info = level_info(lid)
            if not info.solo and info.gold_ms > 0:
                expected.append((lid, info))
    assert len(expected) == 38
    for lid, info in expected:
        assert str(lid) in levels, f"Missing gold ghost track for level {lid}"
        entry = levels[str(lid)]
        assert entry["gold_frames"] == max(1, round(info.gold_ms * 60 / 1000))
        assert sum(entry["d"][::4]) == entry["gold_frames"]  # one tick of the run per tick of the game
        assert len(entry["start"]) == 3
        assert len(entry["d"]) % 4 == 0


@pytest.mark.parametrize("part", range(6))  # (side by side with pytest-xdist)
def test_every_companion_makes_a_real_run_to_gold(part):
    """The ninja's inputs, in the physics of the game, on the map as it is now."""
    runs = gold_runs.load_runs()
    wrong = {i: gold_runs.problems(i, runs.get(str(i))) for i in gold_runs.levels()[part::6]}
    assert not {i: p for i, p in wrong.items() if p}, "run: python -m tools.gold_runs; python -m tools.gen_gold_ghosts"


@pytest.mark.parametrize("level", [1, 0])  # (the first levels; 0 has moving platforms)
def test_who_does_what_the_companion_does_wins_gold(level, monkeypatch, tmp_path):
    """Its inputs, pressed in the game itself: side by side with it to the flag."""
    monkeypatch.setattr(settings, "_ghost_mode", "gold")
    gs = GameState(level=level)
    g = gs.game
    monkeypatch.setattr(g.cm, "save_collectables", lambda: None)
    g.replay = ReplayManager(g, storage_dir=tmp_path)
    g.replay.on_level_load(level, g.player)
    g.level_card, g.transition = None, 0
    ghost = g.replay.ghost
    for move, jump, dash in gold_runs.unpack(gold_runs.load_runs()[str(level)]["inputs"]):
        assert not g.endpoint
        g.enemies.clear()  # (the plans know none)
        g.movement = [move < 0, move > 0]
        if jump:
            g.player.jump()
        if dash:
            g.player.dash()
        gs.update(1 / 60)
        g.replay.step_ghost()
        assert max(abs(a - b) for a, b in zip(g.player.pos, ghost.entity.pos, strict=True)) < 2
    assert g.endpoint and ghost.pace.ms == 0
    assert g.timer.elapsed_time <= level_info(level).gold_ms


def test_the_tracks_are_made_from_the_runs():
    runs, tracks = gold_runs.load_runs(), json.loads(GOLD_GHOSTS_FILE.read_text(encoding="utf-8"))["levels"]
    assert set(runs) == set(tracks)
    for level in (0, 1, 12):  # (python -m tools.gen_gold_ghosts --check looks at all of them)
        assert gen_gold_ghosts.build_level_track(level, runs[str(level)]) == tracks[str(level)]


def test_companions_swim_only_in_water():
    """They were drawn swimming all through every level that has water."""
    bundle = json.loads(GOLD_GHOSTS_FILE.read_text(encoding="utf-8"))
    swim = bundle["actions"].index("swim")
    for level in ("21", "37"):
        poses = {flags >> 1 for flags in bundle["levels"][level]["d"][3::4]}
        assert swim in poses and poses != {swim}, level


def test_companion_ghost_spawns_automatically_until_gold_is_won(tmp_path):
    g = Game(fullscreen=False, level=1)
    g.timer.best_times = {}
    g.cm.pilot = 0
    mgr = ReplayManager(g, storage_dir=tmp_path)

    mgr.on_level_load(1, g.player)
    assert isinstance(mgr.ghost, CompanionGhost)
    assert mgr.ghost.skin_path == "pilot"
    assert mgr.ghost.revealed is False
    assert mgr.ghost.gold_ms == level_info(1).gold_ms


def test_companion_ghost_reveals_once_companion_has_joined(tmp_path):
    g = Game(fullscreen=False, level=1)
    g.timer.best_times = {}
    g.cm.pilot = 1
    mgr = ReplayManager(g, storage_dir=tmp_path)

    mgr.on_level_load(1, g.player)
    assert isinstance(mgr.ghost, CompanionGhost)
    assert mgr.ghost.revealed is True


def test_first_time_tutorial_stays_calm_without_companion_ghost(tmp_path):
    g = Game(fullscreen=False, level=0)
    g.timer.best_times = {}
    mgr = ReplayManager(g, storage_dir=tmp_path)

    mgr.on_level_load(0, g.player)
    assert mgr.ghost is None

    # Once level 0 has been cleared (without gold), the companion shows up on replay
    g.timer.best_times = {"0": {"time": 70_000, "timestamp": "2026-12-29T00:00:00"}}
    mgr.on_level_load(0, g.player)
    assert isinstance(mgr.ghost, CompanionGhost)


def test_winning_gold_switches_best_mode_to_personal_best_ghost(tmp_path, monkeypatch):
    g = Game(fullscreen=False, level=1)
    mgr = ReplayManager(g, storage_dir=tmp_path)

    # Record and save a personal best replay
    mgr.on_level_load(1, g.player)
    for _ in range(15):
        mgr.update(g.player, [])
    mgr.commit_run(new_best=True)

    # Before winning gold, default "best" mode still chases the companion silhouette
    g.timer.best_times = {"1": {"time": 18_000, "gold": False}}
    mgr.on_level_load(1, g.player)
    assert isinstance(mgr.ghost, CompanionGhost)

    # After winning gold, "best" mode switches to your own personal best replay
    g.timer.best_times = {"1": {"time": 9_000, "gold": True}}
    mgr.on_level_load(1, g.player)
    assert isinstance(mgr.ghost, ReplayGhost)

    # Explicit "gold" mode always races the companion even after winning gold
    monkeypatch.setattr(settings, "_ghost_mode", "gold")
    mgr.on_level_load(1, g.player)
    assert isinstance(mgr.ghost, CompanionGhost)

    # Explicit "last" mode races the personal last replay
    monkeypatch.setattr(settings, "_ghost_mode", "last")
    mgr.on_level_load(1, g.player)
    assert isinstance(mgr.ghost, ReplayGhost)


def test_no_companion_ghost_on_boss_level(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_ghost_mode", "gold")
    g = Game(fullscreen=False, level=42)
    mgr = ReplayManager(g, storage_dir=tmp_path)
    mgr.on_level_load(42, g.player)
    assert mgr.ghost is None


def test_companion_ghost_reaches_finish_at_gold_frames_without_mutating_world(tmp_path):
    g = Game(fullscreen=False, level=1)
    g.timer.best_times = {}
    mgr = ReplayManager(g, storage_dir=tmp_path)
    mgr.on_level_load(1, g.player)
    ghost = mgr.ghost
    assert isinstance(ghost, CompanionGhost)

    rng = RNGService.get()
    rng_before = rng.get_state()
    enemies_before = len(g.enemies)
    dead_before = g.dead
    start_pos = list(ghost.entity.pos)

    surf = pygame.Surface((320, 180), pygame.SRCALPHA)
    for _ in range(ghost.gold_frames):
        ghost.step()
    end_pos = list(ghost.entity.pos)

    assert ghost.tick == ghost.gold_frames
    assert end_pos != start_pos
    assert rng.get_state() == rng_before
    assert len(g.enemies) == enemies_before
    assert g.dead == dead_before

    # It is at the flag then, not before or after
    flag = g.flags[0]
    assert ghost.entity.rect().colliderect(flag)

    # There it turns round to the player, waits a moment and is gone
    facing = ghost.entity.flip
    ghost.step()
    assert ghost.entity.action == "idle" and ghost.entity.flip != facing
    assert list(ghost.entity.pos) == end_pos
    for _ in range(ghost.AT_FLAG - 1):
        ghost.step()
    assert ghost.presence == 1.0
    ghost.step()
    assert 0.0 < ghost.presence < 1.0

    # Both silhouette and revealed styles render cleanly onto a surface
    ghost.render(surf, (0, 0))
    ghost.revealed = True
    ghost.render(surf, (0, 0))

    # Reset puts companion back at start
    ghost.reset()
    assert ghost.tick == 0
    assert list(ghost.entity.pos) == start_pos


def test_hud_shows_gold_target_when_racing_companion(tmp_path):
    g = Game(fullscreen=False, level=1)
    g.timer.best_times = {}
    g.replay = ReplayManager(g, storage_dir=tmp_path)
    g.replay.on_level_load(1, g.player)
    assert isinstance(g.replay.ghost, CompanionGhost)

    hud = GameHUD()
    surf = pygame.Surface((640, 360), pygame.SRCALPHA)
    dirty = hud.render(g, surf)
    assert dirty is not None and dirty.w > 0 and dirty.h > 0


def test_the_split_is_the_time_to_the_ghost_where_the_player_is():
    xs = [float(x) for x in range(300)]  # it runs a pixel per tick
    pace = Pace(xs, [0.0] * 300)
    assert pace.ms is None
    pace.update(0, 0, 0)
    assert pace.ticks == 0
    pace.update(60, 0, 90)  # where the ghost was half a second ago
    assert pace.ms == 500
    pace.update(100, 0, 100)
    assert pace.ms == 0
    pace.update(130, 0, 110)  # ahead of it
    assert pace.ms == -333
    pace.update(130, 80, 140)  # nowhere near its path: the last split stands
    assert pace.ms == -333
    for _ in range(pace.LOST + 15):  # and a shortcut is found in the end
        pace.update(290, 0, 200)
    assert pace.ticks == -90


def test_the_split_reads_where_the_ghost_waits_as_time_won():
    xs = [float(x) for x in range(50)] + [50.0] * 60 + [float(x) for x in range(50, 100)]
    pace = Pace(xs, [0.0] * len(xs))
    for x in range(51):
        pace.update(x, 0, x)
    assert pace.ticks < -50  # it stands there for another second


def test_the_split_shows_tenths_and_no_minus_zero():
    assert [Timer.format_pace(ms) for ms in (-420, 1830, 0, -20, 49)] == ["-0.4", "+1.8", "0.0", "0.0", "0.0"]


def test_an_own_run_on_an_older_map_is_not_raced(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_ghost_mode", "last")
    g = Game(fullscreen=False, level=1)
    mgr = ReplayManager(g, storage_dir=tmp_path)
    mgr.on_level_load(1, g.player)
    for _ in range(30):
        mgr.update(g.player, [])
    mgr.commit_run(new_best=False)
    mgr.on_level_load(1, g.player)
    assert isinstance(mgr.ghost, ReplayGhost) and mgr.ghost.target == ("LAST", 500)

    mgr.last_data.map = "another"
    mgr.on_level_load(1, g.player)
    assert not isinstance(mgr.ghost, ReplayGhost)
    # A file from before replays knew their map: this one never got near the flag
    mgr.last_data.map = ""
    mgr.on_level_load(1, g.player)
    assert not isinstance(mgr.ghost, ReplayGhost)


def test_options_cycles_through_all_ghost_modes(monkeypatch):
    monkeypatch.setattr(settings, "flush", lambda: None)
    opts = OptionsState()
    opts.widget.select(3)  # Ghost Mode row
    seen = [settings.ghost_mode]
    for _ in range(len(GHOST_MODES)):
        opts.handle_actions(["options_right"])
        seen.append(settings.ghost_mode)
    assert tuple(seen[:-1]) == GHOST_MODES
    assert seen[-1] == GHOST_MODES[0]


def test_world_companion_mapping_matches_chapters():
    # Every campaign chapter maps to an ahead companion skin whose idle frames exist
    g = Game(fullscreen=False, level=1)
    for ch in chapters():
        skin = companions.ahead_in(ch.name)
        assert skin is not None
        assert f"player/{skin.path}/idle" in g.assets
