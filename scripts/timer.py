# timer.py
import math
from datetime import datetime
from typing import Any, Dict

import pygame

from scripts import save_file

BEST_TIMES_FILE = "data/best_times.json"
TICK_HZ = 60


def read_best_times() -> Dict[str, Any]:
    """Saved best times by level key (``{"time": ms, ...}``, or just ms in old
    saves); entries without a usable time are left out."""
    times = {}
    for level, entry in (save_file.read(BEST_TIMES_FILE) or {}).items():
        time = entry.get("time") if isinstance(entry, dict) else entry
        if isinstance(time, (int, float)) and math.isfinite(time) and time >= 0:
            times[level] = entry
    return times


class Timer:
    """Deterministic run timer driven by simulation ticks (60 Hz).

    Counting active gameplay ticks instead of wall-clock milliseconds keeps
    run times independent of frame-rate hitches, pauses, hit-stop holds and
    fast-forwarded headless runs (benchmarks, tests).
    """

    def __init__(self, level):
        self.current_level = str(level)
        self.font = pygame.font.Font(None, 36)
        self.start_time = pygame.time.get_ticks()
        self.current_time = 0
        self.ticks = 0
        self.elapsed_time = 0
        self.best_times = self.load_best_times()
        self.best_time = self.get_best_time_value(self.current_level)
        self.text = "00:00.00"
        self.best_time_text = self.format_time(self.best_time) if self.best_time != float("inf") else "--:--.--"

    def update(self, level):
        level_key = str(level)
        if level_key != self.current_level:
            self.current_level = level_key
            self.best_time = self.get_best_time_value(self.current_level)
            self.best_time_text = self.format_time(self.best_time) if self.best_time != float("inf") else "--:--.--"
        self.ticks += 1
        self.elapsed_time = round(self.ticks * 1000 / TICK_HZ)
        self.current_time = self.start_time + self.elapsed_time
        self.text = self.format_time(self.elapsed_time)

    def adjust_for_pause(self, duration_ms):
        """Adjust legacy start_time wall-clock metadata for pause duration.

        Elapsed gameplay time is tick-driven, so pauses and hit-stop holds
        never advance `elapsed_time` on their own.
        """
        self.start_time += duration_ms

    @property
    def delta_ms(self) -> int | None:
        """Difference vs. best time in ms (negative = ahead, positive = behind)."""
        if self.best_time == float("inf"):
            return None
        return int(self.elapsed_time - self.best_time)

    def format_time(self, time):
        if time == float("inf"):
            return "--:--.--"
        t = max(0, int(time))
        centiseconds = (t % 1000) // 10
        seconds = (t // 1000) % 60
        minutes = (t // 60000) % 60
        return f"{minutes:02}:{seconds:02}.{centiseconds:02}"

    @staticmethod
    def format_delta(delta_ms: int) -> str:
        """Compact speedrun delta string such as '-03.42' or '+01.85'."""
        sign = "+" if delta_ms > 0 else "-"
        a = abs(int(delta_ms))
        cs = (a % 1000) // 10
        sec = (a // 1000) % 60
        mins = a // 60000
        if mins > 0:
            return f"{sign}{mins}:{sec:02}.{cs:02}"
        return f"{sign}{sec:02}.{cs:02}"

    @staticmethod
    def format_pace(delta_ms: int) -> str:
        """The split to a ghost in tenths, '-0.4' or '+1.8': it changes all the
        time, and hundredths would only flicker."""
        tenths = round(abs(delta_ms) / 100)
        sign = "+" if delta_ms > 0 and tenths else "-" if tenths else ""
        mins, tenths = divmod(tenths, 600)
        return f"{sign}{mins}:{tenths / 10:04.1f}" if mins else f"{sign}{tenths / 10:.1f}"

    def reset(self, level=None):
        if level is not None:
            self.current_level = str(level)
        self.start_time = pygame.time.get_ticks()
        self.ticks = 0
        self.elapsed_time = 0
        self.current_time = self.start_time
        self.best_time = self.get_best_time_value(self.current_level)
        self.best_time_text = self.format_time(self.best_time) if self.best_time != float("inf") else "--:--.--"
        self.text = self.format_time(self.elapsed_time)

    def load_best_times(self):
        return read_best_times()

    def get_best_time_value(self, level):
        val = self.best_times.get(level, float("inf"))
        if isinstance(val, dict):
            return val.get("time", float("inf"))
        else:
            return val

    def update_best_time(self):
        """Save this run's time if it is the best, and its gold medal (scripts/companions.py);
        returns the best time before, or None if this run was no better."""
        from scripts.level_info import medal_for_time

        current_time = self.elapsed_time
        level = self.current_level
        old_best = self.get_best_time_value(level)
        before = self.best_times.get(level)
        had_gold = isinstance(before, dict) and before.get("gold") is True
        gold = had_gold or medal_for_time(level, current_time) == "gold"
        if current_time < old_best:
            entry = {
                "time": current_time,
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            self.best_time = current_time
            self.best_time_text = self.format_time(self.best_time)
        elif gold and not had_gold:  # slower than a time from before the clock ran through checkpoints
            entry = dict(before) if isinstance(before, dict) else {"time": old_best}
        else:
            return None
        if gold:
            entry["gold"] = True
        self.best_times[level] = entry
        self.save_best_times()
        return old_best if current_time < old_best else None

    def save_best_times(self):
        save_file.write(BEST_TIMES_FILE, self.best_times, sort_keys=True)
