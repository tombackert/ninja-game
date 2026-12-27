"""The web build's frame times in a real browser, HD graphics off and on.

Usage (from the repo root, after `python packaging/build_web.py`):
    python -m tools.bench.web                       # every scene, off and on
    python -m tools.bench.web --scenes sky --seconds 5
    python -m tools.bench.web --shots DIR           # + a picture of each scene
    python -m tools.bench.web --build DIR           # another build/web, e.g. main's
    python -m tools.bench.web --headless            # without a window
    python -m tools.bench.web --open                # prints the address: open it in any
                                                    # browser on this machine by hand

Serves build/web with a page (web_page.html) that plays each scene in a
frame and posts the numbers back, so no browser driver is needed. Each scene
is a fresh page load that goes through the menus into the level or duel, then
plays the same keys twice: paced by the browser (frame intervals, dropped
frames: what the player gets), then waiting for the GPU after every frame
(CPU + GPU cost of a frame; browsers may round these times to 0.1 ms or 1 ms).
The window has to stay visible: browsers stop hidden pages, and every page
while the screen is locked. Headless Chromium draws on the same GPU without a
window, so `python -m tools.bench --windows` uses that.
"""

from __future__ import annotations

import argparse
import base64
import glob
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading

from .metrics import DUEL_SCENE, WINDOW_SCENES
from .runner import ROOT, keep_awake

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web_page.html")
BUILD = os.path.join(ROOT, "build", "web")
SCENES = {scene: level for scene, _, level in WINDOW_SCENES} | {DUEL_SCENE[0]: 0}
# From the title menu into the level, or into a duel of two computer fighters in the third arena
START_KEYS = ["Enter"]
DUEL_KEYS = [*["ArrowDown"] * 3, "Enter", "ArrowDown", "ArrowRight", "ArrowRight", "ArrowDown", "ArrowRight", "Enter"]
SECONDS = 8.0  # of play per scene and pass
CHROMIUM = (
    "~/Library/Caches/ms-playwright/chromium-*/chrome-mac*/*.app/Contents/MacOS/*",
    "~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)
HEADLESS = ["--headless=new", "--enable-gpu", "--ignore-gpu-blocklist"]
if sys.platform == "darwin":
    HEADLESS.append("--use-angle=metal")
CHROMIUM_NAMES = ("google-chrome", "chromium", "chromium-browser")


def find_browser() -> str | None:
    for pattern in CHROMIUM:
        found = sorted(glob.glob(os.path.expanduser(pattern)))
        if found:
            return found[-1]
    return next((path for name in CHROMIUM_NAMES if (path := shutil.which(name))), None)


def jobs(scenes: list[str], modes: list[str], seconds: float) -> list[dict]:
    out = []
    for scene in scenes:
        for mode in modes:
            level = SCENES[scene]
            settings = {
                "music_volume": 0,
                "sound_volume": 0,
                "selected_level": level,
                "playable_levels": {str(level): True},
                "story_seen": ["opening", "gate_open"],  # Play goes straight into the level
                "ghost_enabled": False,
                "hd_graphics": mode == "hd",
            }
            keys = DUEL_KEYS if scene == DUEL_SCENE[0] else START_KEYS
            out.append({"name": f"{scene}-{mode}", "seconds": seconds, "settings": settings, "keys": keys})
    return out


class Bench:
    """Serves the page and the build, and collects what the page posts."""

    def __init__(self, build: str, todo: list[dict], log=print) -> None:
        self.results: dict[str, dict] = {}
        self.browser: dict = {}
        self.done = threading.Event()
        bench = self

        class Handler(SimpleHTTPRequestHandler):
            def translate_path(self, path: str) -> str:
                return super().translate_path(path.removeprefix("/game"))

            def _send(self, body: bytes, kind: str) -> None:
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                if self.path == "/":
                    with open(PAGE, "rb") as f:
                        self._send(f.read(), "text/html; charset=utf-8")
                elif self.path == "/jobs":
                    self._send(json.dumps(todo).encode(), "application/json")
                else:
                    super().do_GET()

            def do_POST(self) -> None:
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/result":
                    bench.results[data.pop("name")] = data
                    log(f"  {len(bench.results)}/{len(todo)} scenes")
                self._send(b"{}", "application/json")
                if self.path == "/done":
                    bench.browser = data
                    bench.done.set()

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), lambda *a: Handler(*a, directory=build))
        self.url = f"http://127.0.0.1:{self.server.server_port}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def run(build: str, todo: list[dict], browser: str | None, log=print, headless: bool = False) -> Bench:
    bench = Bench(build, todo, log)
    timeout = 60 + sum(60 + 3 * job["seconds"] for job in todo)
    if browser is None:
        log(f"Open {bench.url} and keep the window visible")
        bench.done.wait(timeout)
        return bench
    profile = tempfile.mkdtemp(prefix="ninja-web-bench-")
    args = [f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", "--mute-audio"]
    args += ["--window-size=1300,860", "--window-position=40,40", "--autoplay-policy=no-user-gesture-required"]
    # Keep drawing when another window covers this one
    args += ["--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding"]
    args += HEADLESS if headless else []
    proc = subprocess.Popen([browser, *args, bench.url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        bench.done.wait(timeout)
    finally:
        proc.terminate()
        proc.wait()
        bench.server.shutdown()
        shutil.rmtree(profile, ignore_errors=True)
    return bench


def metrics(bench: Bench) -> dict[str, float]:
    """The numbers of a run under their names in metrics.py."""
    out: dict[str, float] = {}
    slow: dict[str, list[int]] = {}
    for name, r in bench.results.items():
        if "error" in r or r["hidden"]:
            continue
        scene, mode = name.split("-")
        out[f"web.{scene}.{mode}_p50_ms"] = r["synced"]["frame_ms"]["p50"]
        out[f"web.{scene}.{mode}_p99_ms"] = r["synced"]["frame_ms"]["p99"]
        late, frames = slow.setdefault(mode, [0, 0])
        slow[mode] = [late + r["paced"]["hitches"], frames + r["paced"]["frame_interval_ms"]["n"]]
    for mode, (late, frames) in slow.items():
        out[f"web.{mode}_hitch_pct"] = 100 * late / max(1, frames)
    return out


def measure(log=print) -> dict[str, float]:
    """One run of every scene on build/web, for `python -m tools.bench --windows`."""
    browser = find_browser()
    if browser is None or not os.path.exists(os.path.join(BUILD, "index.html")):
        missing = "Chromium" if browser is None else "web build (python packaging/build_web.py)"
        log(f"  web: skipped, no {missing}")
        return {}
    todo = jobs(list(SCENES), ["sd", "hd"], SECONDS)
    bench = run(BUILD, todo, browser, log=lambda text: None, headless=True)
    failed = [job["name"] for job in todo if "error" in bench.results.get(job["name"], {"error": "no answer"})]
    if failed:
        log(f"  web: failed: {', '.join(failed)}")
    return metrics(bench)


def table(bench: Bench) -> None:
    print(f"\nBrowser: {bench.browser.get('agent', '?')}")
    first = next(iter(bench.results.values()), {})
    print(f"Renderer: {first.get('renderer')}, canvas {first.get('canvas')}")
    head = f"{'scene':10}{'render p50':>11}{'p99':>7}{'interval p50':>13}{'p99':>7}{'>25 ms':>10}"
    print(head + f"{'CPU+GPU p50':>13}{'p99':>7}{'start':>13}")
    for name, r in bench.results.items():
        if "error" in r:
            print(f"{name:10}failed: {r['error']}")
            continue
        paced, synced = r["paced"], r["synced"]
        interval = paced["frame_interval_ms"]
        print(
            f"{name:10}{paced['render_ms']['p50']:11.2f}{paced['render_ms']['p99']:7.2f}"
            f"{interval['p50']:13.1f}{interval['p99']:7.1f}{paced['hitches']:5d}/{interval['n']:<4d}"
            f"{synced['frame_ms']['p50']:13.2f}{synced['frame_ms']['p99']:7.2f}{r['start']['longest_frame_ms']:13.0f}"
            + ("  (window was hidden)" if r["hidden"] else "")
        )


def main() -> None:
    ap = argparse.ArgumentParser(
        prog="python -m tools.bench.web", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--build", default=BUILD, help="folder of the web build (default: build/web)")
    ap.add_argument("--scenes", default=",".join(SCENES), help=f"of {', '.join(SCENES)}")
    ap.add_argument("--modes", default="sd,hd", help="HD graphics off (sd) and on (hd)")
    ap.add_argument("--seconds", type=float, default=SECONDS, help="of play per scene and pass")
    ap.add_argument("--browser", help="a Chromium-based browser to start (default: the first one found)")
    ap.add_argument("--headless", action="store_true", help="show no window (works while the screen is locked)")
    ap.add_argument("--open", action="store_true", help="start no browser, print the address")
    ap.add_argument("--shots", metavar="DIR", help="save a picture of each scene")
    ap.add_argument("--json", metavar="PATH", help="also write the results to PATH")
    args = ap.parse_args()
    if not os.path.exists(os.path.join(args.build, "index.html")):
        ap.error(f"no web build in {args.build}: python packaging/build_web.py")
    browser = None if args.open else args.browser or find_browser()
    if browser is None and not args.open:
        ap.error("no Chromium found: --browser PATH, or --open to use any browser by hand")
    keep_awake()
    bench = run(
        args.build, jobs(args.scenes.split(","), args.modes.split(","), args.seconds), browser, headless=args.headless
    )
    for name, r in bench.results.items():
        shot = r.pop("shot", None)
        if shot and args.shots:
            os.makedirs(args.shots, exist_ok=True)
            with open(os.path.join(args.shots, f"{name}.png"), "wb") as f:
                f.write(base64.b64decode(shot.split(",", 1)[1]))
    table(bench)
    if args.json:
        with open(args.json, "w") as f:
            json.dump({"browser": bench.browser, "scenes": bench.results}, f, indent=1)
    if not bench.done.is_set() or any("error" in r for r in bench.results.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
