"""What the benchmark reports: labels, units, which way is better, how much noise to allow.

Shared by the comparison table (`python -m tools.bench`), the regression
check (`--check`) and BENCHMARKS.md, so a metric reads the same everywhere.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    unit: str = "ms"
    lower_is_better: bool = True
    # A change counts as real only beyond both the relative and the absolute
    # tolerance (run-to-run noise on the same machine)
    tolerance: float = 0.10
    floor: float = 0.3
    score: bool = False  # part of the score
    group: str = ""
    help: str = ""


GROUPS = [
    ("play", "Gameplay (campaign: levels 0-6 played to the finish)"),
    ("water", "Water world (level 25 played to the finish, outside the campaign)"),
    ("worlds", "Other worlds (one level each, 1500 frames, outside the campaign)"),
    ("diagnostics", "Render breakdown and camera zoom (diagnostic)"),
    ("gpu", "GPU renderer in a real window (CPU + GPU, HD graphics off and on)"),
    ("web", "Web build in headless Chromium (CPU + GPU, HD graphics off and on)"),
    ("stalls", "Loading and stalls (what the player waits for)"),
    ("screens", "Screens"),
    ("features", "Features and tools"),
    ("caches", "Caches and memory"),
]

# The slices both window benchmarks play (gpu.py, web.py)
WINDOW_SCENES = [("sky", "Sky", 6), ("cave", "Cave", 9), ("water", "Water", 25)]
DUEL_SCENE = ("duel", "Shadow Duel", "Two computer fighters in the third arena")
# Measured by gpu.py only
GAME_OVER_SCENE = ("game_over", "Game over", "The world turns grey and closes in on the ninja")
HD_MODES = [("sd", "HD off"), ("hd", "HD on")]


def _window_metrics(group: str, noise: float, scenes: list[tuple[str, str, str]]) -> list[Metric]:
    """Frame p50 and p99 of each scene, HD graphics off and on."""
    return [
        Metric(
            f"{group}.{scene}.{mode}_{stat}_ms",
            f"{name} {stat}, {label}",
            tolerance=noise if stat == "p50" else 2 * noise,
            floor=0.2 if stat == "p50" else 1,
            group=group,
            help=f"{what}: update + render + the wait until the GPU is done" if stat == "p50" else "",
        )
        for scene, name, what in scenes
        for mode, label in HD_MODES
        for stat in ("p50", "p99")
    ]


_LEVEL_SCENES = [(scene, name, f"Level {level}") for scene, name, level in WINDOW_SCENES]

METRICS = [
    # --- gameplay ----------------------------------------------------------
    Metric(
        "frame.p50_ms",
        "Frame p50",
        score=True,
        tolerance=0.08,
        floor=0.15,
        group="play",
        help="Typical cost of a gameplay frame (update + render + flip); budget 16.7 ms at 60 FPS",
    ),
    Metric(
        "frame.p99_ms",
        "Frame p99",
        score=True,
        floor=0.3,
        group="play",
        help="1 in 100 gameplay frames is slower than this",
    ),
    Metric(
        "frame.max_ms",
        "Frame max",
        tolerance=0.5,
        floor=3,
        group="play",
        help="Slowest gameplay frame (stalls such as respawns included)",
    ),
    Metric("update.p50_ms", "Update p50", floor=0.05, group="play", help="Simulation, camera, replay recording"),
    Metric("render.p50_ms", "Render p50", floor=0.15, group="play", help="Renderer.render, everything drawn"),
    Metric(
        "frame.budget_pct",
        "Budget used",
        unit="%",
        floor=1,
        group="play",
        help="Frame p50 as a share of the 16.7 ms a 60 FPS frame may take",
    ),
    Metric(
        "frames.over_budget",
        "Frames > 16.7 ms",
        unit="",
        tolerance=0.5,
        floor=2,
        group="play",
        help="Frames of the whole campaign (stalls included) that would miss a 60 Hz refresh",
    ),
    Metric(
        "frames.hitches",
        "Hitches > 25 ms",
        unit="",
        tolerance=0.5,
        floor=1,
        group="play",
        help="As the F1 HUD counts them: a visibly dropped frame",
    ),
    # --- water --------------------------------------------------------------
    Metric(
        "water.frame_p50_ms",
        "Water frame p50",
        tolerance=0.08,
        floor=0.15,
        group="water",
        help="Typical cost of a gameplay frame on the water level that costs the most to draw",
    ),
    Metric(
        "water.frame_p99_ms",
        "Water frame p99",
        floor=0.3,
        group="water",
        help="1 in 100 gameplay frames on level 25 is slower than this",
    ),
    Metric(
        "water.frames_over_budget",
        "Water frames > 16.7 ms",
        unit="",
        tolerance=0.5,
        floor=2,
        group="water",
        help="Frames of level 25 (stalls included) that would miss a 60 Hz refresh",
    ),
    # --- other worlds -------------------------------------------------------
    Metric(
        "world.cave.frame_p50_ms",
        "Cave frame p50",
        tolerance=0.08,
        floor=0.15,
        group="worlds",
        help="Typical gameplay frame on level 9, the cave world",
    ),
    Metric("world.cave.frame_p99_ms", "Cave frame p99", floor=0.3, group="worlds"),
    Metric(
        "world.desert.frame_p50_ms",
        "Desert frame p50",
        tolerance=0.08,
        floor=0.15,
        group="worlds",
        help="Typical gameplay frame on level 14, the desert world",
    ),
    Metric("world.desert.frame_p99_ms", "Desert frame p99", floor=0.3, group="worlds"),
    Metric(
        "world.mars.frame_p50_ms",
        "Mars frame p50",
        tolerance=0.08,
        floor=0.15,
        group="worlds",
        help="Typical gameplay frame on level 18, the mars world",
    ),
    Metric("world.mars.frame_p99_ms", "Mars frame p99", floor=0.3, group="worlds"),
    Metric(
        "world.lagoon.frame_p50_ms",
        "Lagoon frame p50",
        tolerance=0.08,
        floor=0.15,
        group="worlds",
        help="Typical gameplay frame on level 21, the lagoon world",
    ),
    Metric("world.lagoon.frame_p99_ms", "Lagoon frame p99", floor=0.3, group="worlds"),
    # --- diagnostics --------------------------------------------------------
    Metric(
        "render.world_p50_ms",
        "Render: world (tiles/entities)",
        floor=0.1,
        group="diagnostics",
        help="Renderer.render world stage p50 (sky L6): tiles, dressing, water, entities",
    ),
    Metric(
        "render.compose_p50_ms",
        "Render: compose (atmo/grade)",
        floor=0.05,
        group="diagnostics",
        help="Renderer.render compose stage p50: atmosphere front, grade, trails, popups",
    ),
    Metric(
        "render.hud_p50_ms",
        "Render: HUD",
        floor=0.05,
        group="diagnostics",
        help="Renderer.render HUD stage p50: GameHUD drawing",
    ),
    Metric(
        "render.present_p50_ms",
        "Render: present (parallax/scale)",
        floor=0.1,
        group="diagnostics",
        help="Renderer.render present stage p50: background, parallax/lighting, upscale, vignette, blit",
    ),
    Metric(
        "zoom.classic_cave_p50_ms",
        "Classic 640x360: Cave p50",
        tolerance=0.08,
        floor=0.2,
        group="diagnostics",
        help="Worst-case gameplay frame p50 in classic 640x360 zoom on Cave L9",
    ),
    Metric(
        "zoom.classic_water_p50_ms",
        "Classic 640x360: Water p50",
        tolerance=0.08,
        floor=0.2,
        group="diagnostics",
        help="Worst-case gameplay frame p50 in classic 640x360 zoom on submerged Water L25",
    ),
    # --- real windows (python -m tools.bench --windows) ----------------------
    *_window_metrics("gpu", 0.1, [*_LEVEL_SCENES, GAME_OVER_SCENE, DUEL_SCENE]),
    *(
        Metric(
            f"gpu.first_frame.{mode}_ms",
            f"First frame of a level, {label}",
            tolerance=0.25,
            floor=5,
            group="gpu",
            help="Longest frame of the start, slowest of the three levels, with empty caches:"
            " level built, images scaled and uploaded",
        )
        for mode, label in HD_MODES
    ),
    *_window_metrics("web", 0.15, [*_LEVEL_SCENES, DUEL_SCENE]),
    *(
        Metric(
            f"web.{mode}_hitch_pct",
            f"Frames > 25 ms, {label}",
            unit="%",
            tolerance=0.5,
            floor=1,
            group="web",
            help="Paced by the browser: visibly dropped frames, over all scenes",
        )
        for mode, label in HD_MODES
    ),
    # --- stalls -------------------------------------------------------------
    Metric(
        "startup.to_menu_ms",
        "Start-up to menu",
        score=True,
        tolerance=0.25,  # reads files: other programs' disk and CPU use show up here first
        floor=25,
        group="stalls",
        help="Launching the game until the menu is on screen (interpreter start included)",
    ),
    Metric(
        "level_start.first_ms",
        "First level start",
        score=True,
        tolerance=0.25,
        floor=10,
        group="stalls",
        help="Menu -> Play: the frame that builds the first level and loads every asset"
        " (data/ read once before, so the files cost what they cost a warm machine)",
    ),
    Metric(
        "level_start.first_files",
        "Files opened, first level start",
        unit="",
        tolerance=0,
        floor=0,
        group="stalls",
        help="Images the first level start loads; each costs ~0.02 ms warm, up to ~2 ms on a cold machine",
    ),
    Metric(
        "level_start.p50_ms",
        "Level start p50",
        score=True,
        floor=1,
        group="stalls",
        help="Level-complete -> next level: the stalled frame, levels 1-6",
    ),
    Metric(
        "levels.start_max_ms",
        "Level start, worst level",
        score=True,
        floor=3,
        group="stalls",
        help="Slowest start of any level (all of them, the 4 MB maps of levels 9 and 10 included)",
    ),
    Metric(
        "levels.cold_start_max_ms",
        "Level start, cold world visit",
        tolerance=0.25,
        floor=5,
        group="stalls",
        help="Slowest first visit to a level that triggers lazy asset loading for a new world",
    ),
    Metric(
        "levels.respawn_max_ms",
        "Respawn, worst level",
        score=True,
        floor=1,
        group="stalls",
        help="Dying and coming back: the respawn stall of the slowest level",
    ),
    Metric(
        "level_finish.max_ms",
        "Level finish, worst",
        floor=2,
        group="stalls",
        help="The frame that ends a level: replay and best time saved, level-complete screen built",
    ),
    Metric(
        "first_frame.render_p50_ms",
        "First frame render",
        floor=0.5,
        group="stalls",
        help="Rendering the first frame of a level (one-time work such as scaling the background)",
    ),
    Metric(
        "gc.max_pause_ms",
        "Longest GC pause",
        tolerance=0.5,
        floor=2,
        group="stalls",
        help="Python's garbage collector stops the game this long at most (campaign)",
    ),
    # --- screens ------------------------------------------------------------
    Metric("menu.frame_p50_ms", "Menu frame", score=True, floor=0.15, group="screens"),
    Metric(
        "menu.max_ms",
        "Menu frame max (preload stall)",
        tolerance=0.25,
        floor=3,
        group="screens",
        help="Slowest menu frame (captures menu preloader / audio init hitches)",
    ),
    Metric("pause.frame_p50_ms", "Pause frame", score=True, floor=0.1, group="screens"),
    Metric("pause.first_ms", "Opening the pause screen", floor=2, group="screens"),
    Metric("complete_screen.frame_p50_ms", "Level-complete frame", floor=0.15, group="screens"),
    # --- features -----------------------------------------------------------
    Metric(
        "hud.overhead_ms",
        "F1 perf HUD cost",
        floor=0.2,
        tolerance=0.2,
        group="features",
        help="Extra frame time p50 with the HUD on (level 1 played with and without it)",
    ),
    Metric("replay.save_ms", "Save a replay", floor=0.5, group="features", help="Level 5's best run, ~4900 ticks"),
    Metric("replay.load_ms", "Load a replay", floor=0.5, group="features"),
    Metric(
        "sim.steps_per_s",
        "Training env",
        unit="steps/s",
        lower_is_better=False,
        score=True,
        floor=200,
        group="features",
        help="TrainingEnv.step() per second, headless (snapshot + features included)",
    ),
    # --- caches -------------------------------------------------------------
    Metric(
        "cache.text_hit_pct",
        "Text cache hits",
        unit="%",
        lower_is_better=False,
        tolerance=0.02,
        floor=1,
        group="caches",
        help="UI outline-text cache over the campaign",
    ),
    Metric(
        "hud.text_cache_hit_pct",
        "Text cache hits, HUD on",
        unit="%",
        lower_is_better=False,
        tolerance=0.02,
        floor=1,
        group="caches",
    ),
    Metric("cache.text_evictions", "Text cache evictions", unit="", tolerance=0.2, floor=50, group="caches"),
    Metric(
        "memory.campaign_peak_mb",
        "Peak memory",
        unit="MB",
        tolerance=0.1,
        floor=10,
        group="caches",
        help="Most memory the process held from start-up to the end of the campaign",
    ),
]

BY_KEY = {m.key: m for m in METRICS}

# Black-box probe (every version of the game, see probe.py)
PROBE = [
    Metric("frame_p50_ms", "Frame p50", floor=0.15),
    Metric("frame_p99_ms", "Frame p99", floor=0.3),
    Metric("startup_ms", "Start-up to first frame", floor=25),
    Metric("level_start_ms", "Level start (menu -> play)", floor=5),
    Metric("peak_rss_mb", "Peak memory", unit="MB", floor=10),
]


def score(metrics: dict, reference: dict) -> float | None:
    """1000 x the geometric mean of the speed-ups against the reference run.

    1000 = as fast as the reference; 1100 = 10% faster on average across
    the score metrics. Only for comparing runs on the same machine.
    """
    ratios = []
    for m in METRICS:
        if not m.score:
            continue
        now, ref = metrics.get(m.key), reference.get(m.key)
        if not now or not ref:
            continue
        ratios.append(ref / now if m.lower_is_better else now / ref)
    if not ratios:
        return None
    product = 1.0
    for r in ratios:
        product *= r
    return 1000 * product ** (1 / len(ratios))


def change(metric: Metric, before: float, now: float) -> str:
    """'better', 'worse' or 'same' beyond the metric's noise tolerance."""
    diff = now - before
    if abs(diff) <= metric.floor or abs(diff) <= metric.tolerance * abs(before):
        return "same"
    return "better" if (diff < 0) == metric.lower_is_better else "worse"


def fmt(metric: Metric, value) -> str:
    if value is None:
        return "-"
    unit = metric.unit
    if unit == "steps/s":
        return f"{value:,.0f} steps/s"
    if unit == "":
        return f"{value:.0f}"
    if unit in ("%", "MB"):
        return f"{value:.1f} {unit}" if unit == "MB" else f"{value:.1f}%"
    return f"{value:.2f} ms" if value < 100 else f"{value:.0f} ms"
