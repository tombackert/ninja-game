from scripts.perf_hud import PerformanceHUD


def test_performance_hud_ema_smoothing():
    hud = PerformanceHUD(enabled=True, alpha=0.1)
    hud.begin_frame()
    # simulate first work segment 10ms
    hud._t_work_start -= 0.010  # monkeypatch start time
    hud.end_work_segment()
    first = hud.last_sample
    assert first is not None
    assert 9.5 <= first.work_ms <= 10.5  # coarse bounds
    assert first.avg_work_ms == first.work_ms  # first sample seeds EMA

    # second frame with higher work cost 30ms
    hud.begin_frame()
    hud._t_work_start -= 0.030
    hud.end_work_segment()
    second = hud.last_sample
    assert second is not None
    # EMA: 0.1 * 30 + 0.9 * 10 = 12.0
    assert 11.5 <= (second.avg_work_ms or 0) <= 12.5


def test_performance_hud_metrics_collection():
    hud = PerformanceHUD(enabled=True)
    hud.begin_frame()
    hud.end_work_segment()
    hud.end_frame()
    sample = hud.last_sample
    assert sample is not None
    # Check fields exist (may be None if dependencies missing in test env)
    assert hasattr(sample, "memory_rss")
    assert hasattr(sample, "asset_count")


def test_performance_hud_tracks_frame_intervals_and_hitches(monkeypatch):
    import scripts.perf_hud as perf_hud

    now = [100.0]
    monkeypatch.setattr(perf_hud.time, "perf_counter", lambda: now[0])
    hud = PerformanceHUD(enabled=True)
    for step in (0.0, 0.0167, 0.0167, 0.040, 0.0167):  # one 40 ms hitch
        now[0] += step
        hud.begin_frame()
        hud.end_work_segment()
        hud.end_frame()
    sample = hud.last_sample
    assert sample is not None
    assert abs((sample.interval_ms or 0) - 16.7) < 0.01
    assert abs((sample.worst_interval_ms or 0) - 40.0) < 0.01
    assert sample.hitches == 1


def test_memory_is_what_is_used_now_not_the_peak():
    import mmap

    import pytest

    from scripts.perf_hud import current_memory_mb

    before = current_memory_mb()
    if before is None:
        pytest.skip("no current memory on this platform")
    block = mmap.mmap(-1, 64 << 20)
    for i in range(0, len(block), mmap.PAGESIZE):
        block[i] = 1  # touch every page, so that it is really used
    during = current_memory_mb()
    block.close()
    after = current_memory_mb()
    assert during - before > 48
    assert during - after > 48  # the peak (ru_maxrss) would not go down


def test_performance_hud_records_loop_update_flip_and_total(monkeypatch):
    import pygame
    import scripts.perf_hud as perf_hud
    from scripts.ui import UI

    pygame.init()
    now = [50.0]
    monkeypatch.setattr(perf_hud.time, "perf_counter", lambda: now[0])
    try:
        hud = PerformanceHUD(enabled=True)
        # Web / non-VSync: flip is CPU work and included in total_ms
        perf_hud.record_update_ms(1.5)
        perf_hud.record_flip_ms(2.0, is_cpu=True)
        hud.begin_frame()
        now[0] += 0.008
        hud.end_work_segment()
        now[0] += 0.002
        hud.end_frame()
        sample = hud.last_sample
        assert sample is not None
        assert sample.update_ms == 1.5
        assert sample.flip_ms == 2.0
        assert abs((sample.total_ms or 0.0) - 13.5) < 0.01  # 10.0 render + 1.5 update + 2.0 flip

        # Desktop VSync: flip waits for VBlank, so total_ms excludes flip wait
        perf_hud.record_flip_ms(5.0, is_cpu=False)
        hud.begin_frame()
        now[0] += 0.004
        hud.end_work_segment()
        now[0] += 0.001
        hud.end_frame()
        sample2 = hud.last_sample
        assert sample2 is not None
        assert sample2.flip_ms == 5.0
        assert abs((sample2.total_ms or 0.0) - 6.5) < 0.01  # 5.0 render + 1.5 update

        # Overlay renders cleanly with Total / Update / Flip rows
        UI._perf_overlay_cache = None
        UI._perf_overlay_frame = 0
        surf = hud.overlay()
        assert surf is not None and surf.get_height() >= 120
    finally:
        perf_hud.reset_loop_timings()
