"""Work that takes longer than a frame, in a process of its own: planning, the "ready" run.

The planner may search for a minute, so it never runs in the editor's process. A
`Job` starts `python -m tools.editor.jobs ...`, reads what it says while it goes
on, and can be stopped at any time.

    plan  <level> <map> <out>   plan the route of a map file; the plan goes to <out>
    ready <level>               all a changed level needs before a commit: its plan, a run of
                                the plan in the real game, its preview picture, its companion's
                                run to gold, the tables of docs/campaign.md, the checks

A worker writes lines: `@ done all text` is how far it is, `= text` what came of it;
the last of these is the outcome (of a worker that broke, its error).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading

FAR, SAID = "@ ", "= "
HEADLESS = {"SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"}  # no window and no sound
NOT_READY = 2  # exit code: the level needs work (1 is a worker that broke)


class Job:
    """A worker process and what it has said so far."""

    def __init__(self, label: str, *args: str):
        self.label = label
        self.lines: list[str] = []
        self.done = 0
        self.all = 0
        self.doing = ""
        self.stopped = False
        self._noise = ""
        env = {**os.environ, **HEADLESS, "PYTHONUNBUFFERED": "1"}
        self._process = subprocess.Popen(
            [sys.executable, "-m", "tools.editor.jobs", *map(str, args)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            env=env,
        )
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        assert self._process.stdout is not None
        for line in self._process.stdout:
            line = line.rstrip()
            if line.startswith(FAR):
                done, all_, *text = line[len(FAR) :].split(None, 2)
                self.done, self.all = int(done), int(all_)
                self.doing = text[0] if text else ""
            elif line.startswith(SAID):
                self.lines.append(line[len(SAID) :])
            elif line:
                self._noise = line

    @property
    def running(self) -> bool:
        return self._process.poll() is None or self._reader.is_alive()

    @property
    def ok(self) -> bool:
        return not self.running and self._process.returncode == 0 and not self.stopped

    @property
    def outcome(self) -> str:
        broke = not self.running and self._process.returncode not in (0, NOT_READY)
        return self._noise if broke or not self.lines else self.lines[-1]

    @property
    def share(self) -> float:
        return self.done / self.all if self.all else 0.0

    def stop(self) -> None:
        self.stopped = True
        if self._process.poll() is None:
            self._process.kill()

    def wait(self) -> "Job":
        self._process.wait()
        self._reader.join()
        return self


# --- in the worker -------------------------------------------------------------


def _far(done: int, all_: int, text: str = "") -> None:
    print(f"{FAR}{done} {all_} {text}", flush=True)


def _say(text: str) -> None:
    print(f"{SAID}{text}", flush=True)


def plan(level, map_file: str, told=None, thorough: bool = True) -> dict:
    """Plan a map's route: what of its saved plan still holds stays, the rest is searched
    (`thorough`: also with the searches that take minutes)."""
    from scripts import map_format
    from tools.worlds import cache
    from tools.worlds.mapfile import MapLevel
    from tools.worlds.plan import plan_map
    from tools.worlds.route import load_plan, tries_for

    level = int(level) if str(level).isdigit() else level
    ml = MapLevel(level, map_format.load(map_file), map_file)
    try:
        old = load_plan(level)
    except (OSError, ValueError):
        old = None
    tries = tries_for(ml.solids(), thorough)
    planned = plan_map(ml, verbose=False, cache=cache.route_store(), keep=old, told=told, tries=tries)
    res = planned.res
    return {
        "ok": res.ok,
        "failed_at": res.failed_at,
        "frames": res.frames,
        "segments": res.segments,
        "trail": [(round(x, 1), round(y, 1)) for x, y in planned.trail],
        "problems": planned.problems,
        "kept": sum(1 for stat in res.stats if stat.tries and stat.tries[0][0] == "kept"),
    }


def save(ml, result: dict) -> str:
    """Save a plan that `plan` made for `ml`."""
    from tools.worlds.route import save_plan

    return save_plan(ml.map_id, ml.spawn_px, [tuple(f) for f in result["frames"]], ml.route, result["segments"])


def ready(level) -> int:
    """Bring everything that follows from a level's map file in step with it."""
    from tools import campaign, gen_gold_ghosts, gold_runs, thumbnails
    from tools.worlds import lint
    from tools.worlds.mapfile import MapLevel

    level = int(level) if str(level).isdigit() else level
    ml = MapLevel.load(level)
    if not ml.route:
        _say("The level has no route from the start to the flag: R, then N drafts one")
        return NOT_READY
    steps = 5
    _far(0, steps, "Looking at the route")
    if any(f.rule == "plan" for f in lint.lint_level(level)) or not _has_plan(level):
        result = plan(level, ml.path, lambda i, n: _far(0, steps, f"Planning the route: stop {i + 1} of {n}"))
        if not result["ok"]:
            stop = ml.route[result["failed_at"]]
            _say(f"The route does not get to stop {result['failed_at'] + 1} {stop.label!r}")
            return NOT_READY
        save(ml, result)
        _say(f"Planned the route: {len(result['frames']) / 60:.1f} s")
    _far(1, steps, "Playing the route in the game")
    if not reaches_the_flag(level):
        _say("The planned run does not reach the flag in the game: watch it with F8")
        return NOT_READY
    _far(2, steps, "Taking the preview picture")
    if isinstance(level, int):
        thumbnails.render_level(thumbnails.tr.Studio(), level, False)
    _far(3, steps, "Finding the companion's run to gold")
    if level in gold_runs.levels() and gold_runs.problems(level, gold_runs.load_runs().get(str(level))):
        _level, run, text = gold_runs.solve(level)
        if run is None:
            _say(f"The companion has {text}: is the medal time too short?")
            return NOT_READY
        gold_runs.save_runs({**gold_runs.load_runs(), str(level): run})
        gen_gold_ghosts.main([])
    _far(4, steps, "Checking the level")
    campaign.write_docs(campaign.load())
    wrong = lint.errors(lint.lint_level(level))
    _far(5, steps)
    _say(f"{len(wrong)} errors in the checks" if wrong else "Ready: planned, played, pictured, checked")
    return NOT_READY if wrong else 0


def _has_plan(level) -> bool:
    from tools.worlds.route import PLANS_DIR

    return os.path.exists(os.path.join(PLANS_DIR, f"{level}.json"))


def reaches_the_flag(level) -> bool:
    """The plan, played by the game itself."""
    import pygame

    from tools.editor.document import Document
    from tools.editor.play import Playtest
    from tools.worlds.route import load_plan

    pygame.init()
    pygame.display.set_mode((640, 360))
    doc = Document(level)
    test = Playtest(doc, plan=load_plan(level))
    while not test.over:
        test.update()
        if test.trail.deaths:
            return False
    return test.trail.finished


def main(argv: list[str]) -> int:
    if argv[0] == "plan":
        _cmd, level, map_file, out = argv
        result = plan(level, map_file, _far)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(result, f)
        return 0
    if argv[0] == "ready":
        return ready(argv[1])
    raise SystemExit(__doc__)


if __name__ == "__main__":
    os.environ.update(HEADLESS)  # also from a terminal
    sys.exit(main(sys.argv[1:]))
