# PyInstaller spec for the desktop build of Ninja Game.
#
#   pip install pyinstaller pillow
#   pyinstaller packaging/ninja-game.spec --noconfirm
#
# Output: dist/Ninja Game.app on macOS, dist/Ninja Game/ elsewhere.
# NINJA_GAME_VERSION sets the version shown by macOS (CI passes the tag).
# Only shipped assets go in: no saves, replays, logs, best times or settings,
# so the build starts like a fresh install (see packaging/desktop_main.py).
import os
import subprocess
import sys
import time
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
APP_NAME = "Ninja Game"
VERSION = os.environ.get("NINJA_GAME_VERSION", "3.7.0")

# Player-state and dev-only entries under data/ that a fresh install must not carry.
# Desktop keeps quality-first assets (lossless WAV SFX, full stereo + underwater OGG
# music, full-res PNG thumbnails) while dropping dev/training-only data just like the
# web build.
EXCLUDED_DATA = {
    "saves", "replays", "netlogs", "deaths", "maps-old",
    "online.json", "collectables.json", "best_times.json", "settings.json",
}
EXCLUDED_MAPS = {"scratch.json", "calibration.json"}
RUNTIME_MODELS = {"shadow_duel_apprentice.npz", "shadow_duel_v3.npz"}


def _collect_data_entries(data_root: Path) -> list[tuple[str, str]]:
    """Collect runtime-only data files, stripping dev-only maps/models and OS metadata."""
    collected: list[tuple[str, str]] = []
    for entry in sorted(data_root.iterdir()):
        name = entry.name
        # ".json." marks the copies kept of player files (scripts/save_file.py)
        if name in EXCLUDED_DATA or name.startswith(".") or ".json." in name:
            continue
        if name == "maps":
            for f in sorted(entry.glob("*.json")):
                if f.name not in EXCLUDED_MAPS:
                    collected.append((str(f), "data/maps"))
        elif name == "models":
            for f in sorted(entry.iterdir()):
                if f.is_file() and f.name in RUNTIME_MODELS:
                    collected.append((str(f), "data/models"))
        elif entry.is_dir():
            for f in sorted(entry.rglob("*")):
                if not f.is_file():
                    continue
                if f.name.startswith(".") or "__pycache__" in f.parts or f.suffix in (".pyc", ".pyo"):
                    continue
                rel_dir = f.parent.relative_to(data_root).as_posix()
                collected.append((str(f), f"data/{rel_dir}"))
        else:
            collected.append((str(entry), "data"))
    return collected


datas = _collect_data_entries(ROOT / "data")

# A build id, so the app refreshes the asset links/copies in the player's
# folder when a new build runs (packaging/desktop_main.py).
try:
    commit = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
except (OSError, subprocess.CalledProcessError):
    commit = "unknown"
build_id_file = Path(workpath) / "build_id.txt"
build_id_file.parent.mkdir(parents=True, exist_ok=True)
build_id_file.write_text(f"{VERSION} {commit} {time.strftime('%Y%m%dT%H%M%S', time.gmtime())}\n")
datas.append((str(build_id_file), "."))

# App icon: the default ninja's first idle frame, scaled up pixel-crisp.
icon = None
try:
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    import pygame

    frame = pygame.image.load(str(ROOT / "data/images_hd/entities/player/default/idle/00.png"))
    w, h = frame.get_size()
    scale = 900 // max(w, h)
    canvas = pygame.Surface((1024, 1024), pygame.SRCALPHA)
    big = pygame.transform.scale(frame, (w * scale, h * scale))
    canvas.blit(big, big.get_rect(center=(512, 512)))
    icon_png = Path(workpath) / "icon.png"
    icon_png.parent.mkdir(parents=True, exist_ok=True)
    pygame.image.save(canvas, str(icon_png))
    icon = str(icon_png)  # PyInstaller converts it to .icns/.ico when Pillow is installed
except Exception as exc:  # the icon is cosmetic: build without it
    print(f"ninja-game.spec: no app icon ({exc})")

hiddenimports = ["app", "game", "server"] + collect_submodules("scripts")

a = Analysis(
    [str(ROOT / "packaging" / "desktop_main.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "matplotlib", "torch"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    console=False,
    icon=icon,
)
coll = COLLECT(exe, a.binaries, a.datas, name=APP_NAME)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=icon,
        bundle_identifier="io.github.tombackert.ninjagame",
        info_plist={
            "CFBundleShortVersionString": VERSION,
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.games",
        },
    )
