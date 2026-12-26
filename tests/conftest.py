import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

# Ensure repository root is on sys.path for module imports (menu, scripts, etc.)
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Headless / test mode environment variables
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

# Optional: suppress pygame welcome if desired (could patch later)

# Tests save settings and collectables (coins, store items) the way the game
# does. Point both files at an empty scratch directory before any test module
# imports them, so a test run never touches the player's own data and starts
# from the defaults, the same on every machine and in CI.
_SAVE_DIR = tempfile.mkdtemp(prefix="ninja_test_data_")
atexit.register(shutil.rmtree, _SAVE_DIR, True)

from scripts import collectableManager as _collectables  # noqa: E402
from scripts.settings import Settings as _Settings  # noqa: E402

_collectables.DATA_FILE = os.path.join(_SAVE_DIR, "collectables.json")
_Settings.SETTINGS_FILE = os.path.join(_SAVE_DIR, "settings.json")

# Multiplayer session logs go to the scratch directory too
from scripts.network import netstats as _netstats  # noqa: E402

_netstats.NETLOG_DIR = os.path.join(_SAVE_DIR, "netlogs")

# ... and what a run writes in case it crashes
from scripts import crash_report as _crash_report  # noqa: E402

_crash_report.DIR = os.path.join(_SAVE_DIR, "crashes")

# Online identity and friends (data/online.json) as well
from scripts.network import online as _online  # noqa: E402

_online.ONLINE_FILE = os.path.join(_SAVE_DIR, "online.json")
# ... and no test ever talks to the real rendezvous (nothing listens on port 9)
os.environ.setdefault("NINJA_RENDEZVOUS_URL", "http://127.0.0.1:9")

import pygame  # noqa: E402
import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def pygame_runs():
    """Some modules quit pygame at their end, others start it only when they are imported."""
    if not pygame.font.get_init():
        pygame.init()
