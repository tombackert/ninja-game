# timer.py
import json
import os
from datetime import datetime

import pygame

BEST_TIMES_FILE = "data/best_times.json"
TICK_HZ = 60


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
        if os.path.exists(BEST_TIMES_FILE):
            try:
                with open(BEST_TIMES_FILE, "r") as file:
                    return json.load(file)
            except json.JSONDecodeError:
                print("Error reading best times file. Creating new one.")
                return {}
        return {}

    def get_best_time_value(self, level):
        val = self.best_times.get(level, float("inf"))
        if isinstance(val, dict):
            return val.get("time", float("inf"))
        else:
            return val

    def update_best_time(self):
        current_time = self.elapsed_time
        old_best = self.get_best_time_value(self.current_level)
        if current_time < old_best:
            self.best_times[self.current_level] = {
                "time": current_time,
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            self.best_time = current_time
            self.best_time_text = self.format_time(self.best_time)
            self.save_best_times()
            return old_best
        return None

    def save_best_times(self):
        payload = json.dumps(self.best_times, indent=4, sort_keys=True)
        parent = os.path.dirname(BEST_TIMES_FILE)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(BEST_TIMES_FILE, "w") as file:
            file.write(payload)
        from scripts.web_runtime import sync_web_file

        sync_web_file(BEST_TIMES_FILE, payload)
