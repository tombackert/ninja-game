"""The released game for the Home Screen of a simulator: OLD as it is, CSS with the taller page, NEW with both fixes."""
import pathlib, re, subprocess, sys
out, here = pathlib.Path(sys.argv[1]), pathlib.Path(__file__).parent
LIVE = "https://tombackert.github.io/ninja-game/play/"
SAY = """<script>(() => { const d = (n) => Object.getOwnPropertyDescriptor(window, n).get, iw = d("innerWidth"), ih = d("innerHeight"), t0 = Date.now(); let was = "";
setInterval(() => { const c = document.getElementById("canvas"), l = document.getElementById("loading"); if (!c || !l || !l.classList.contains("done")) return;
const r = { win: [iw.call(window), ih.call(window)], canvas: [c.style.width, c.style.height], box: __ninjaSafeArea(), app: navigator.standalone === true }, now = JSON.stringify(r);
if (now !== was) { was = now; fetch("/log", { method: "POST", body: `NAME ${Date.now() - t0}ms ${now}` }); } }, 50); })();</script>
<style>html { min-height: min(100lvh, calc(100% + env(safe-area-inset-top))); }</style>"""
files = {}
for f in ["index.html", "landscape.js", "touch_controls.js", "manifest.json", "ninja-game.apk", "app_icon.png", "favicon.png", "loading_font.ttf", "loading_logo.png", "loading_ninja.png"]:
    files[f] = subprocess.run(["curl", "-sfL", LIVE + f], capture_output=True, check=True).stdout
for name in ["OLD", "CSS", "NEW"]:
    d = out / name; d.mkdir(parents=True, exist_ok=True)
    for f, b in files.items():
        if f == "index.html":
            say = SAY.replace("NAME", name)
            if name == "OLD": say = re.sub(r"<style>.*</style>", "", say)
            b = b.decode().replace('content="Ninja Game"', f'content="{name}"').replace('<script src="landscape.js"></script>', say + '<script src="landscape.js"></script>').encode()
            assert name.encode() in b
        if f == "manifest.json": b = b.decode().replace('"Ninja Game"', f'"{name}"').encode()
        if f == "landscape.js" and name == "NEW": b = (here / "fix/landscape.js").read_bytes()
        (d / f).write_bytes(b)
