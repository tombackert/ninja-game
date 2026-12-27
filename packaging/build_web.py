#!/usr/bin/env python3
"""Build a lean HTML5 / WebAssembly package of Ninja Game for itch.io via pygbag.

Usage:
    python packaging/build_web.py
    python packaging/build_web.py --itch-url https://<user>.itch.io/ninja-game
    python packaging/build_web.py --no-optimize --skip-pygbag   # stage only

Source assets under ``data/`` are never modified. Everything is copied into
``build/ninja-game/``, trimmed to runtime-only assets, optionally compressed
for fast (<10 s) browser loading, compiled with pygbag, and zipped into
``dist/ninja-game-web-itch.zip`` (with ``index.html`` at the archive root,
ready for direct itch.io HTML5 upload or ``butler push``).
"""

from __future__ import annotations

import argparse
import os
import runpy
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGE_DIR = ROOT / "build" / "ninja-game"
DEFAULT_TEMPLATE = ROOT / "packaging" / "web.tmpl"
DIST_ZIP = ROOT / "dist" / "ninja-game-web-itch.zip"
WEB_OUT_DIR = ROOT / "build" / "web"

# Player-state, dev-only, and legacy files under data/ never needed in the web build.
EXCLUDED_DATA = {
    "saves",
    "replays",
    "netlogs",
    "deaths",
    "maps-old",
    "online.json",
    "collectables.json",
    "best_times.json",
    "settings.json",
    "music.wav",
}
EXCLUDED_MAPS = {"scratch.json", "calibration.json"}
# Shadow Duel loads only these two checkpoints at runtime (see scripts/duel/policy.py).
WEB_MODELS = {"shadow_duel_apprentice.npz", "shadow_duel_v3.npz"}
# Legacy ambient WAV replaced by per-world OGG ambiences.
EXCLUDED_SFX = {"ambience.wav"}
# Loading screen files web.tmpl asks for, shipped next to index.html.
LOADING_ASSETS = {
    "loading_font.ttf": ROOT / "data" / "font.ttf",
    "loading_logo.png": ROOT / "data" / "images" / "logo.png",
    # The default skin's run animation as one strip, which CSS steps through (tools/gen_figures.py)
    "loading_ninja.png": ROOT / "packaging" / "loading_ninja.png",
}
# The page's own files, shipped next to index.html as well.
PAGE_FILES = {
    "landscape.js": ROOT / "packaging" / "landscape.js",
    "touch_controls.js": ROOT / "packaging" / "touch_controls.js",
    "manifest.json": ROOT / "packaging" / "manifest.json",  # the game on a phone's Home Screen
}

MAIN_PY_TEMPLATE = '''\
# /// script
# dependencies = [
#     "pygame-ce",
#     "numpy",
# ]
# ///
"""WebAssembly (pygbag) entry point for Ninja Game."""

import asyncio
import os

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("NINJA_GAME_TESTING", "0")

import pygame  # noqa: E402, F401

from scripts.web_runtime import refresh_page, restore_web_storage  # noqa: E402

refresh_page()
# Restore browser localStorage saves into Emscripten MEMFS before Settings loads.
restore_web_storage()

import app  # noqa: E402


async def main() -> None:
    await app.run_async([])


asyncio.run(main())
'''


def _ignore_pycache(_directory: str, names: list[str]) -> set[str]:
    return {n for n in names if n in ("__pycache__", ".DS_Store") or n.endswith((".pyc", ".pyo"))}


def _make_icon(dst: Path, size: int = 64) -> bool:
    """Create a crisp pixel-art ninja icon: for the browser tab, larger for the Home Screen."""
    src = ROOT / "data" / "images_hd" / "entities" / "player" / "default" / "idle" / "00.png"
    if not src.is_file():
        return False
    try:
        from PIL import Image

        img = Image.open(src).convert("RGBA")
        # Crop transparent border, scale pixel-crisp into the square
        bbox = img.getbbox()
        if bbox:
            img = img.crop(bbox)
        scale = max(1, size * 7 // 8 // max(img.width, img.height))
        resized = img.resize((img.width * scale, img.height * scale), Image.Resampling.NEAREST)
        canvas = Image.new("RGBA", (size, size), (10, 15, 28, 255))
        canvas.paste(resized, ((size - resized.width) // 2, (size - resized.height) // 2), resized)
        canvas.save(dst, optimize=True)
        return True
    except Exception as exc:
        print(f"[web] skipped {dst.name} ({exc})")
        return False


def _optimize_thumbnails(thumb_dir: Path) -> tuple[int, int]:
    """Quantize level thumbnails in the stage folder (256-color palette PNG)."""
    try:
        from PIL import Image
    except ImportError:
        return 0, 0
    before = after = 0
    for png in sorted(thumb_dir.rglob("*.png")):
        sz0 = png.stat().st_size
        before += sz0
        try:
            with Image.open(png) as im:
                rgb = im.convert("RGB")
                # Keep crisp 16:9 thumbnail while trimming unnecessary high-res pixels
                if rgb.width > 360:
                    rgb = rgb.resize((360, round(rgb.height * 360 / rgb.width)), Image.Resampling.BILINEAR)
                pal = rgb.quantize(colors=128, method=Image.Quantize.MEDIANCUT)
                tmp = png.with_suffix(".opt.png")
                pal.save(tmp, format="PNG", optimize=True)
                if tmp.stat().st_size < sz0:
                    tmp.replace(png)
                else:
                    tmp.unlink()
        except Exception:
            pass
        after += png.stat().st_size
    return before, after


def _run_ffmpeg(args: list[str]) -> bool:
    try:
        res = subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args],
            check=False,
            capture_output=True,
        )
        return res.returncode == 0
    except OSError:
        return False


def _detect_vorbis_args(bitrate_k: int) -> list[str] | None:
    """Return ffmpeg Vorbis encoder flags (`libvorbis` preferred, native `vorbis` fallback)."""
    try:
        out = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            check=False,
            capture_output=True,
            text=True,
        ).stdout
    except OSError:
        return None
    if " libvorbis " in out:
        q = "3" if bitrate_k >= 96 else "1"
        return ["-ar", "44100", "-c:a", "libvorbis", "-q:a", q]
    if " vorbis " in out:
        return ["-ac", "2", "-ar", "44100", "-c:a", "vorbis", "-strict", "-2", "-b:a", f"{bitrate_k}k"]
    return None


def _optimize_audio(stage_data: Path) -> tuple[bool, int, int]:
    """Convert staged SFX WAVs to OGG and trim music OGG bitrate for fast web load.

    Returns ``(converted_all_wavs, bytes_before, bytes_after)``.
    """
    sfx_enc = _detect_vorbis_args(96)
    music_enc = _detect_vorbis_args(80)
    if not sfx_enc or not music_enc:
        print("[web] ffmpeg vorbis encoder not available; keeping original WAV/OGG files")
        return False, 0, 0

    before = after = 0
    all_wavs_ok = True

    sfx_dir = stage_data / "sfx"
    for wav in sorted(sfx_dir.glob("*.wav")):
        sz0 = wav.stat().st_size
        before += sz0
        ogg = wav.with_suffix(".ogg")
        if _run_ffmpeg(["-i", str(wav), *sfx_enc, str(ogg)]) and ogg.is_file():
            wav.unlink()
            after += ogg.stat().st_size
        else:
            all_wavs_ok = False
            after += sz0

    music_dir = stage_data / "music"
    for ogg in sorted(music_dir.glob("*.ogg")):
        sz0 = ogg.stat().st_size
        before += sz0
        tmp = ogg.with_suffix(".web.ogg")
        if _run_ffmpeg(["-i", str(ogg), *music_enc, str(tmp)]) and tmp.is_file():
            if tmp.stat().st_size < sz0:
                tmp.replace(ogg)
            else:
                tmp.unlink()
        after += ogg.stat().st_size

    return all_wavs_ok, before, after


def stage_project(stage_dir: Path, *, optimize: bool = True, itch_url: str = "") -> bool:
    """Copy runtime code and filtered data assets into ``stage_dir``.

    Returns True when no WAV files remain in ``stage_dir/data/sfx`` (all converted to OGG).
    """
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)

    # Top-level game modules
    for mod in ("app.py", "game.py"):
        shutil.copy2(ROOT / mod, stage_dir / mod)

    # Scripts package
    shutil.copytree(ROOT / "scripts", stage_dir / "scripts", ignore=_ignore_pycache)

    # Optional build-time itch.io URL override (without touching the repo working tree)
    if itch_url:
        import re

        wr_path = stage_dir / "scripts" / "web_runtime.py"
        txt = wr_path.read_text(encoding="utf-8")
        txt = re.sub(r'^ITCH_URL = ".*"$', f"ITCH_URL = {itch_url!r}", txt, count=1, flags=re.MULTILINE)
        wr_path.write_text(txt, encoding="utf-8")

    # Filtered data/ assets
    src_data = ROOT / "data"
    dst_data = stage_dir / "data"
    dst_data.mkdir(parents=True, exist_ok=True)

    for entry in sorted(src_data.iterdir()):
        name = entry.name
        # ".json." marks the copies kept of player files (scripts/save_file.py)
        if name in EXCLUDED_DATA or name.startswith(".") or ".json." in name:
            continue
        dst = dst_data / name
        if name == "maps":
            dst.mkdir()
            for f in sorted(entry.glob("*.json")):
                if f.name not in EXCLUDED_MAPS:
                    shutil.copy2(f, dst / f.name)
        elif name == "models":
            dst.mkdir()
            for f in sorted(entry.iterdir()):
                if f.name in WEB_MODELS:
                    shutil.copy2(f, dst / f.name)
        elif name == "music":
            dst.mkdir()
            for f in sorted(entry.glob("*.ogg")):
                # Web streams dry OGG tracks via pygame.mixer.music (no dual-layer decode stall)
                if not f.name.endswith("_underwater.ogg"):
                    shutil.copy2(f, dst / f.name)
        elif name == "sfx":
            dst.mkdir()
            for f in sorted(entry.iterdir()):
                if f.is_file() and f.name not in EXCLUDED_SFX and not f.name.startswith("."):
                    shutil.copy2(f, dst / f.name)
        elif entry.is_dir():
            shutil.copytree(entry, dst, ignore=_ignore_pycache)
        else:
            shutil.copy2(entry, dst)

    (stage_dir / "main.py").write_text(MAIN_PY_TEMPLATE, encoding="utf-8")
    _make_icon(stage_dir / "favicon.png")

    all_ogg = False
    if optimize:
        tb, ta = _optimize_thumbnails(dst_data / "thumbnails")
        if tb:
            print(f"[web] thumbnails optimized: {tb / 1e6:.2f} MB -> {ta / 1e6:.2f} MB")
        all_ogg, ab, aa = _optimize_audio(dst_data)
        if ab:
            print(f"[web] audio optimized     : {ab / 1e6:.2f} MB -> {aa / 1e6:.2f} MB")
    return all_ogg


def _find_pygbag(explicit: str | None) -> list[str]:
    if explicit:
        return [explicit, "-m", "pygbag"]
    venv_py = ROOT / ".venv-web" / "bin" / "python"
    if venv_py.is_file():
        return [str(venv_py), "-m", "pygbag"]
    return [sys.executable, "-m", "pygbag"]


def build_pygbag(
    stage_dir: Path,
    *,
    python_exe: str | None = None,
    all_ogg: bool = False,
    ume_block: int = 0,
    template: str | None = None,
) -> Path:
    cmd = [
        *_find_pygbag(python_exe),
        "--build",
        "--archive",
        "--title",
        "Ninja Game",
        "--app_name",
        "ninja-game",
        "--width",
        "1280",
        "--height",
        "720",
        "--ume_block",
        str(ume_block),
        "--can_close",
        "1",
    ]
    if (stage_dir / "favicon.png").is_file():
        cmd += ["--icon", str((stage_dir / "favicon.png").resolve())]
    if template:
        cmd += ["--template", str(Path(template).resolve())]
    if not all_ogg:
        cmd.append("--disable-sound-format-error")
    cmd.append(str(stage_dir))

    print("[web] running:", " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, check=True)
    web_dir = stage_dir / "build" / "web"
    if not (web_dir / "index.html").is_file():
        raise RuntimeError(f"pygbag did not produce {web_dir / 'index.html'}")
    return web_dir


def package_itch_zip(web_dir: Path, stage_dir: Path, out_zip: Path, out_dir: Path) -> None:
    """Copy built web folder to ``build/web`` and zip with ``index.html`` at root."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for file in sorted(web_dir.iterdir()):
        # Our template always unpacks the .apk archive, so omit the duplicate .tar.gz and web.zip
        if not file.is_file() or file.name.endswith(".tar.gz") or file.name == "web.zip":
            continue
        shutil.copy2(file, out_dir / file.name)

    index = out_dir / "index.html"
    version = runpy.run_path(str(ROOT / "scripts" / "version.py"))["VERSION"]
    index.write_text(index.read_text(encoding="utf-8").replace("@VERSION@", version), encoding="utf-8")

    # Always ship our pixel-art ninja favicon (instead of pygbag's default CDN icon)
    custom_icon = stage_dir / "favicon.png"
    if custom_icon.is_file():
        shutil.copy2(custom_icon, out_dir / "favicon.png")
    for name, src in (LOADING_ASSETS | PAGE_FILES).items():
        shutil.copy2(src, out_dir / name)
    _make_icon(out_dir / "app_icon.png", 512)

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    if out_zip.exists():
        out_zip.unlink()

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for file in sorted(out_dir.rglob("*")):
            if not file.is_file():
                continue
            zf.write(file, file.relative_to(out_dir).as_posix())

    print(f"\n[web] built itch.io bundle: {out_zip}")
    print(f"[web] local preview dir   : {out_dir}")
    for file in sorted(out_dir.iterdir()):
        if file.is_file():
            print(f"      {file.name:30s} {file.stat().st_size / 1e6:6.2f} MB")
    print(f"      {'TOTAL ZIP':30s} {out_zip.stat().st_size / 1e6:6.2f} MB")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Ninja Game HTML5/WASM bundle for itch.io")
    parser.add_argument(
        "--itch-url",
        default=os.environ.get("NINJA_GAME_ITCH_URL", ""),
        help="Optional itch.io game URL embedded into in-game feedback/download links",
    )
    parser.add_argument("--no-optimize", action="store_true", help="Skip thumbnail/audio compression in staging")
    parser.add_argument("--ume-block", type=int, default=0, choices=(0, 1), help="pygbag UME audio gate (0=instant)")
    parser.add_argument(
        "--template",
        default=str(DEFAULT_TEMPLATE) if DEFAULT_TEMPLATE.is_file() else None,
        help="Optional custom pygbag .tmpl file",
    )
    parser.add_argument("--python", default=None, help="Python executable that has pygbag installed")
    parser.add_argument("--out", default=str(DIST_ZIP), help="Output itch.io zip path")
    parser.add_argument("--skip-pygbag", action="store_true", help="Only stage files without running pygbag")
    args = parser.parse_args(argv)

    all_ogg = stage_project(STAGE_DIR, optimize=not args.no_optimize, itch_url=args.itch_url)
    if args.skip_pygbag:
        print(f"[web] staged project in {STAGE_DIR}")
        return 0

    web_dir = build_pygbag(
        STAGE_DIR,
        python_exe=args.python,
        all_ogg=all_ogg,
        ume_block=args.ume_block,
        template=args.template,
    )
    package_itch_zip(web_dir, STAGE_DIR, Path(args.out), WEB_OUT_DIR)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
