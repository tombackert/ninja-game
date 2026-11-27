"""The benchmark session keeps measuring when recorded runs no longer fit the maps."""

import os

from tools.bench.runner import same_machine
from tools.bench.session import CAMPAIGN, RUNS, WORLD_LEVELS, Session, keep_alive, load_run_class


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
