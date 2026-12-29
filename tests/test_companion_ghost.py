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
from scripts.replay import GOLD_GHOSTS_FILE, CompanionGhost, ReplayGhost, ReplayManager  # noqa: E402
from scripts.rng_service import RNGService  # noqa: E402
from scripts.settings import GHOST_MODES, settings  # noqa: E402
from scripts.states.options import OptionsState  # noqa: E402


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
    assert len(expected) == 42
    for lid, info in expected:
        assert str(lid) in levels, f"Missing gold ghost track for level {lid}"
        entry = levels[str(lid)]
        assert entry["gold_frames"] == max(1, round(info.gold_ms * 60 / 1000))
        assert entry["src_frames"] >= 1
        assert len(entry["start"]) == 3
        assert len(entry["d"]) % 4 == 0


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

    # Stepping past gold_frames idles calmly at the flag
    ghost.step()
    assert ghost.entity.action == "idle"
    assert list(ghost.entity.pos) == end_pos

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
