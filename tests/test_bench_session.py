"""The benchmark session keeps measuring when recorded runs no longer fit the maps."""

import os

from tools.bench.runner import merge_sessions, same_machine
from tools.bench.session import (
    CAMPAIGN,
    RUNS,
    WORLD_LEVELS,
    Session,
    _FrameLog,
    _StageClock,
    keep_alive,
    load_run_class,
    render_schedule,
)


def _session():
    s = Session(quick=True)
    s.Run = load_run_class()
    return s


def test_every_campaign_level_has_its_full_run():
    """The campaign plays the benchmark's own runs, whole (not the trailer's clips)."""
    s = _session()
    for level, kind in CAMPAIGN:
        assert os.path.exists(os.path.join(RUNS, f"{level}-{kind}.json"))
        run, used = s.load_run(level, kind)
        assert used == kind
        # every 10 ticks a snapshot to resync on, to the end of the run
        assert max(run.snaps) >= run.data["duration_frames"] - 10


def test_every_world_level_has_a_run():
    s = _session()
    for _, level, kind in WORLD_LEVELS:
        run, used = s.load_run(level, kind)
        assert used == kind and run.data["inputs"]


def test_keep_alive_tops_up_the_last_life_and_blocks_hits():
    class Player:
        lives = 1
        invulnerable = 0

    p = Player()
    keep_alive(p)
    assert p.lives == 3
    assert p.invulnerable == 2 and (p.invulnerable // 4) % 2 == 0  # never blinks out of sight
    p.lives = 2
    keep_alive(p)
    assert p.lives == 2


def test_an_os_update_keeps_the_machine():
    a = {"cpu": "Apple M1", "cores": 8, "os": "macOS-27.0.1"}
    assert same_machine(a, {**a, "os": "macOS-27.2.1"})
    assert not same_machine(a, {**a, "cpu": "Apple M2"})
    assert not same_machine(a, None)


def test_warm_files_reads_every_data_file(tmp_path, monkeypatch):
    (tmp_path / "data" / "images" / "a").mkdir(parents=True)
    (tmp_path / "data" / "images" / "a" / "0.png").write_bytes(b"x" * 10)
    (tmp_path / "data" / "levels.json").write_text("{}")
    monkeypatch.chdir(tmp_path)
    s = Session(quick=True)
    s.warm_files()
    assert s.detail["file_warmup"]["files"] == 2


def test_disagreeing_baseline_sessions_are_not_counted_as_a_change(capsys):
    from tools.bench.__main__ import compare

    key = "level_start.first_ms"
    result = {"metrics": {key: 195.0}, "spread": {key: 0.02}}
    # the other side's sessions landed in two modes (84 and 195 ms)
    baseline = {"commit": "abc", "measured": "2026-11-27", "sessions": 5, "metrics": {key: 100.0}, "spread": {key: 1.1}}
    assert key not in compare(result, baseline)
    assert "sessions disagreed" in capsys.readouterr().out
    assert key in compare(result, {**baseline, "spread": {}})


def test_render_schedule_covers_start_middle_and_end():
    # Short run or unlimited budget renders every frame
    assert render_schedule(400, 480) == (None, set())
    assert render_schedule(4000, None) == (None, set())
    # Long run spreads contiguous bursts from 0 to the end with pre-burst warmup
    measured, warm = render_schedule(3000, 480, burst=60, warmup=3)
    assert measured is not None
    assert len(measured) == 480
    assert 0 in measured
    assert 2999 in measured
    assert measured.isdisjoint(warm)
    assert len(warm) > 0


def test_frame_log_stores_primitives_and_tracks_length():
    log = _FrameLog()
    idx = log.append("play", "L0", 3.5, 0.2, 3.3, 0.0, False)
    assert idx == 0 and len(log) == 1
    assert log.kind[0] == "play" and log.level[0] == "L0"
    assert log.ms[0] == 3.5 and log.wake[0] == 0


def test_stage_clock_ignores_effects_transition_so_present_stays_intact():
    sc = _StageClock()
    sc.begin()
    for name in ("clear", "background", "world", "compose", "hud", "effects_post", "effects_transition", "blit"):
        sc.append(name)
    assert all(len(sc.stages[k]) == 1 for k in ("world", "compose", "hud", "present"))


def test_merge_sessions_trimmed_spread_resists_single_outlier_with_five_sessions():
    def _mk(val):
        return {
            "metrics": {"frame.p50_ms": val},
            "detail": {},
            "fingerprint": {},
            "errors": {},
            "env": {},
            "quick": False,
        }

    merged = merge_sessions([_mk(3.50), _mk(3.52), _mk(3.51), _mk(3.53), _mk(9.99)])
    assert merged["metrics"]["frame.p50_ms"] == 3.52
    # Trimmed spread drops the single extreme min/max (3.50 and 9.99) -> tight spread
    assert merged["spread"]["frame.p50_ms"] < 0.02


def test_probe_ignores_demo_game_loads_and_strips_scaled(monkeypatch):
    from types import SimpleNamespace

    from scripts.frame_pacer import FramePacer
    from scripts.tilemap import Tilemap
    from tools.bench.probe import Probe

    # install() stubs FramePacer.tick on the real class; restore it afterwards
    monkeypatch.setattr(FramePacer, "tick", FramePacer.tick)
    recorded_modes = []
    fake_pg = SimpleNamespace(
        SCALED=512,
        display=SimpleNamespace(
            set_mode=lambda size=(0, 0), flags=0, depth=0, display=0, vsync=0: recorded_modes.append((flags, vsync)),
            flip=lambda: None,
            update=lambda: None,
        ),
        time=SimpleNamespace(Clock=None, wait=None, delay=None),
    )
    orig_load = Tilemap.load
    monkeypatch.setattr(Tilemap, "load", lambda self, path, *a, **k: None)
    try:
        probe = Probe(0.0)
        probe.install(fake_pg)
        # SCALED and vsync are stripped on the dummy video driver
        fake_pg.display.set_mode((1280, 720), 512 | 4, 0, 0, 1)
        assert recorded_modes == [(4, 0)]

        # DemoGame map loads on the title screen do not start gameplay timing
        class DemoGame:
            pass

        class Game:
            pass

        demo_tm = SimpleNamespace(game=DemoGame())
        Tilemap.load(demo_tm, "data/maps/36.json")
        assert probe.play_from is None and probe.loads == []

        # A real Game load starts gameplay timing
        probe.flips.extend([0.1] * 30)
        real_tm = SimpleNamespace(game=Game())
        Tilemap.load(real_tm, "data/maps/0.json")
        assert probe.play_from == 30 and len(probe.loads) == 1
    finally:
        Tilemap.load = orig_load
