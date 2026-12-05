"""The hosted server lifts macOS background throttling (~30 instead of 60 ticks/s)."""

import shutil
import subprocess
import sys

import pytest

from scripts.network.process_priority import leave_background

CHECK = "from scripts.network.process_priority import leave_background as f; print(f(), f())"


def test_not_throttled_is_left_alone():
    assert leave_background() is False


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("taskpolicy"), reason="macOS only")
def test_lifts_background_state_once():
    # taskpolicy -b starts the process throttled, as App Nap does to the hosted server
    out = subprocess.run(
        ["taskpolicy", "-b", sys.executable, "-c", CHECK], capture_output=True, text=True, check=True
    ).stdout.split()
    assert out == ["True", "False"]
