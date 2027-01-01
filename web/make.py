"""Pages for the Home Screen of a simulator, one per way to lay out the page."""
import pathlib, struct, sys, zlib
out = pathlib.Path(sys.argv[1]); here = pathlib.Path(__file__).parent
BASE = """html, body { margin:0; padding:0; width:100%; height:100%; overflow:hidden; touch-action:none; background-color:#0a0f1c; color:#fff; font:14px monospace }
body { position:fixed; inset:0 }"""
GROW = "html.app { height:100vh }"
VARIANTS = {
    "V0": "", "V1": GROW,
    "V2": "html.app { min-height:min(100lvh, calc(100% + env(safe-area-inset-top))) }",
    "V3": GROW + "html body { position:absolute; inset:auto; top:0; left:0; width:100%; height:100% }",
    "V4": GROW + "html body { background-color:transparent }",
    "V5": "html body { position:absolute; inset:auto; top:0; left:0; width:100%; height:100%; background-color:transparent }",
    "G0": "", "G1": GROW,
}
PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>%(name)s</title>
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
<meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="%(name)s"><meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<link rel="apple-touch-icon" href="icon.png"><link rel="manifest" href="manifest.json">
<script>const raw = (n) => Object.getOwnPropertyDescriptor(window, n).get; const iw = raw("innerWidth"), ih = raw("innerHeight");
if (navigator.standalone) document.documentElement.classList.add("app");</script>
%(script)s<style>%(css)s
#pic { position:absolute; inset:0; width:100%%; height:100%% } #say { position:absolute; left:20%%; top:35%%; background:#000c; padding:6px; white-space:pre }
.p { position:absolute; width:0; visibility:hidden } #e { position:absolute; visibility:hidden; padding:env(safe-area-inset-top) 0 env(safe-area-inset-bottom) 0 }</style></head><body>
<canvas id="pic"></canvas><div id="say"></div><div class="p" id="a" style="height:100vh"></div><div class="p" id="b" style="height:100lvh"></div><div class="p" id="c" style="height:100dvh"></div><div id="e"></div>
<script>
const t0 = Date.now(), $ = (i) => document.getElementById(i); let was = "";
function paint() { const c = $("pic"), w = c.width = c.clientWidth, h = c.height = c.clientHeight, g = c.getContext("2d");
  for (let y = 0; y < h; y += 20) { g.fillStyle = `hsl(${y * 3 %% 360} 90%% ${y / 20 %% 2 ? 45 : 65}%%)`; g.fillRect(0, y, w, 20); g.fillStyle = "#000"; g.font = "14px monospace"; g.fillText(y, 4, y + 15); g.fillText(y, w - 40, y + 15); }
  g.strokeStyle = "#f00"; g.lineWidth = 4; g.strokeRect(2, 2, w - 4, h - 4); }
setInterval(() => { const s = getComputedStyle($("e")), d = { win: [iw.call(window), ih.call(window)], vv: [Math.round(visualViewport.width), Math.round(visualViewport.height)], screen: [screen.width, screen.height], client: [document.documentElement.clientWidth, document.documentElement.clientHeight],
  vh: $("a").offsetHeight, lvh: $("b").offsetHeight, dvh: $("c").offsetHeight, top: s.paddingTop, bottom: s.paddingBottom, pic: [$("pic").clientWidth, $("pic").clientHeight], scroll: scrollY, app: navigator.standalone, mode: ["fullscreen", "standalone", "browser"].find((m) => matchMedia(`(display-mode: ${m})`).matches) };
  const now = JSON.stringify(d); if (now === was) return; was = now; paint();
  $("say").textContent = "%(name)s\\n" + now.replaceAll(',"', '\\n"');
  fetch("/log", { method: "POST", body: `%(name)s ${Date.now() - t0}ms ${now}` }); }, 100);
</script></body></html>"""
def png(r, g, b, n=180):
    raw = b"".join(b"\0" + bytes((r, g, b)) * n for _ in range(n))
    part = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(raw)) + part(b"IEND", b"")
for name, css in VARIANTS.items():
    d = out / name; d.mkdir(parents=True, exist_ok=True)
    turned = name.startswith("G")
    (d / "index.html").write_text(PAGE % {"name": name, "css": BASE + css, "script": '<script src="landscape.js"></script>' if turned else ""})
    (d / "landscape.js").write_text((here / "landscape.js").read_text())
    (d / "icon.png").write_bytes(png(200, 60, 40))
    (d / "manifest.json").write_text('{"name":"%s","short_name":"%s","display":"fullscreen","orientation":"landscape","background_color":"#0a0f1c","theme_color":"#0a0f1c","start_url":"./","icons":[{"src":"icon.png","sizes":"180x180","type":"image/png"}]}' % (name, name))
