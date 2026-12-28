"""Build the game's sound effects and world ambiences from recordings.

    python tools/gen_sfx.py             # data/sfx/<name>.wav and ambience_<world>.ogg
    python tools/gen_sfx.py sfx         # only the effects ("ambience": only the ambiences)
    python tools/gen_sfx.py balance     # then: BASE_VOLUME for scripts/audio_service.py

Almost everything here is cut and layered from real recordings and sampled
instruments in `tools/sounds/` (where each comes from and its licence:
data/sfx/CREDITS.md). Shots, hits and the Gatekeeper's fall are led by the
voices of an old console. What each sound is for: docs/sounds.md.

Some effects come in several takes (`TAKES` in scripts/audio_service.py): the
game picks another one each time, as no two footsteps sound the same. The coin
and the hits also come at every pitch of their combo.

Needs numpy, scipy and soundfile; the game itself needs none of them. Nothing
here is random from run to run: the same recordings give the same sounds.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from functools import lru_cache

import numpy as np
import soundfile as sf
from scipy import signal
from scipy.ndimage import uniform_filter1d

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from scripts.audio_service import COMBO_SCALES, COMBO_SFX, SFX_NAMES, TAKES  # noqa: E402

SOUNDS = os.path.join(ROOT, "tools", "sounds")
SFX_DIR = os.path.join(ROOT, "data", "sfx")
RATE = 44100
Clip = np.ndarray  # (samples, 2)


# --- Recordings ----------------------------------------------------------


def n(seconds: float) -> int:
    return max(0, round(seconds * RATE))


@lru_cache(maxsize=None)
def _load(name: str) -> Clip:
    folder, stem = name.split("/")
    path = next(
        os.path.join(SOUNDS, folder, f) for f in os.listdir(os.path.join(SOUNDS, folder)) if f.rsplit(".", 1)[0] == stem
    )
    x, rate = sf.read(path, always_2d=True)
    x = np.repeat(x, 2, axis=1) if x.shape[1] == 1 else x[:, :2]
    if rate != RATE:
        x = signal.resample_poly(x, RATE, rate, axis=0)
    top = np.abs(x).max(1)
    first = np.nonzero(top > top.max() * 0.08)[0][0]  # from where it can be heard: no delay
    last = np.nonzero(top > top.max() * 0.01)[0][-1]
    return x[max(0, first - n(0.0015)) : last + 1]


def rec(name: str, start: float = 0.0, dur: float | None = None, fade: float = 0.02, attack: float = 0.001) -> Clip:
    """A recording from `start` on, `dur` seconds long, at full level and faded at both ends."""
    x = _load(name)[n(start) :]
    x = x[: n(dur)] if dur is not None else x
    return ends(level(x), attack, fade)


def level(x: Clip, peak: float = 1.0) -> Clip:
    top = float(np.abs(x).max()) if len(x) else 0.0
    return x * (peak / top) if top > 0 else x


def ends(x: Clip, attack: float, release: float) -> Clip:
    x = x.copy()
    a, r = min(len(x), n(attack)), min(len(x), n(release))
    x[:a] *= np.linspace(0, 1, a)[:, None]
    x[len(x) - r :] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, r)))[:, None]
    return x


# --- Shaping -------------------------------------------------------------


def db(gain: float) -> float:
    return 10 ** (gain / 20)


def band(x: Clip, low: float | None = None, high: float | None = None, order: int = 2) -> Clip:
    """Only what lies between `low` and `high` Hz."""
    for freq, kind in ((low, "highpass"), (high, "lowpass")):
        if freq is not None:
            x = signal.sosfilt(signal.butter(order, freq, kind, fs=RATE, output="sos"), x, axis=0)
    return x


def boost(x: Clip, low: float, high: float, gain: float) -> Clip:
    """`gain` dB more between `low` and `high` Hz."""
    return x + band(x, low, high, 1) * (db(gain) - 1)


def pitch(x: Clip, semitones: float, to: float | None = None) -> Clip:
    """Faster and higher, or slower and lower, as a tape does; with `to` it glides there."""
    first, last = 2 ** (semitones / 12), 2 ** ((semitones if to is None else to) / 12)
    count = int(len(x) / ((first + last) / 2))
    at = np.cumsum(np.linspace(first, last, count))
    at = at[at < len(x) - 1]
    top = max(first, last)
    if top > 1:  # what would rise past the top of hearing would fold back down
        x = band(x, None, RATE * 0.45 / top, 6)
    # Four times the samples in between, then straight lines: no audible error
    fine = signal.resample_poly(x, 4, 1, axis=0)
    grid = np.arange(len(fine)) / 4
    return np.stack([np.interp(at, grid, fine[:, c]) for c in (0, 1)], axis=1)


def fall(x: Clip, tau: float, hold: float = 0.0) -> Clip:
    """Dies away with time constant `tau` after `hold` seconds."""
    t = np.arange(len(x)) / RATE
    return x * np.exp(-np.maximum(0, t - hold) / tau)[:, None]


def swell(x: Clip, peak: float) -> Clip:
    """Rises until `peak` seconds."""
    t = np.arange(len(x)) / RATE
    return x * np.minimum(1, (t / peak) ** 1.5)[:, None]


def mix(*layers: tuple[float, Clip, float]) -> Clip:
    """Layers (when, clip, dB) on top of each other."""
    out = np.zeros((max(n(at) + len(x) for at, x, _ in layers), 2))
    for at, x, gain in layers:
        out[n(at) : n(at) + len(x)] += x * db(gain)
    return out


def room(x: Clip, size: float, wet: float, seed: int = 7) -> Clip:
    """The sound of a place: `size` is how long it rings (s), `wet` how loud (dB)."""
    rng = np.random.default_rng(seed)
    t = np.arange(n(size * 1.6)) / RATE
    tail = rng.standard_normal((len(t), 2)) * np.exp(-t / (size * 0.25))[:, None]
    tail[: n(0.006)] = 0
    tail = band(tail, 180, 5200)
    tail /= np.sqrt((tail**2).sum(0))
    ring = np.stack([signal.fftconvolve(x[:, c], tail[:, c]) for c in (0, 1)], axis=1)
    out = ring * db(wet)
    out[: len(x)] += x
    return out


def rush(name: str, lead: float, semitones: float, to: float) -> Clip:
    """Air rushing past, loudest after `lead` seconds."""
    x = _load(f"wyzowl/whoosh-{name}")
    loud = uniform_filter1d((x**2).sum(1), n(0.02))
    x = x[max(0, int(np.argmax(loud)) - n(lead)) :]
    return pitch(swell(ends(level(x), 0, min(0.25, len(x) / RATE / 2)), lead * 0.8), semitones, to)


def press(x: Clip, drive: float) -> Clip:
    """Denser: peaks pushed down by `drive` dB, softly."""
    x = level(x) * db(drive)
    return np.tanh(x)


def finish(x: Clip, tail: float = 0.03, mono: bool = False) -> np.ndarray:
    """Without rumble and without the silence at the end, at full level."""
    x = band(x, 35)
    keep = np.nonzero(np.abs(x).max(1) > np.abs(x).max() * db(-46))[0][-1] + 1
    x = level(ends(x[:keep], 0.0008, min(tail, keep / RATE / 2)), 0.89)
    return x.mean(1) if mono else x


def note(name: str, dur: float, ring: float = 0.08) -> Clip:
    """A sampled note (tools/sounds/notes), let go after `dur` seconds."""
    return rec(f"notes/{name}", 0, dur + ring, fade=ring, attack=0.0)


# --- The voice of an old console ------------------------------------------
#
# A recorded shot is too real for a pixel ninja. Where a sound should be more
# game than film, the three voices of an 8-bit console lead and recordings
# only give them a body.


def slide(first: float, last: float, tau: float, dur: float) -> np.ndarray:
    """A frequency that drops (or climbs) from `first` to `last` Hz, quickly at first."""
    return last + (first - last) * np.exp(-np.arange(n(dur)) / RATE / tau)


def _voice(freq: np.ndarray, wave: Callable[[np.ndarray], np.ndarray]) -> Clip:
    # Drawn eight times as fine, or the edges of the wave would fold back as a whistle
    fine = np.repeat(freq, 8)
    x = signal.resample_poly(wave(np.cumsum(fine) / (8 * RATE) % 1), 1, 8)
    return np.repeat(x[:, None], 2, axis=1)


def pulse(freq: np.ndarray, duty: float = 0.25) -> Clip:
    """The lead voice: on for `duty` of every wave."""
    return _voice(freq, lambda phase: np.where(phase < duty, 1.0 - duty, -duty) * 1.3)


def triangle(freq: np.ndarray) -> Clip:
    """The bass voice."""
    return _voice(freq, lambda phase: 4 * np.abs(phase - 0.5) - 1)


def static(clock: np.ndarray, seed: int) -> Clip:
    """The noise voice: a new random level `clock` times a second. The slower, the darker."""
    step = (np.cumsum(clock) / RATE).astype(int)
    x = np.random.default_rng(seed).choice((-0.8, 0.8), step[-1] + 1)[step]
    return band(np.repeat(x[:, None], 2, axis=1), 60, 11000)


LOOP = 24.0  # seconds: the ambiences


def drift(seed: int, quick: float, dur: float = LOOP) -> np.ndarray:
    """A curve that wanders between 0 and 1 without a pattern and ends where it
    began; `quick` is its shortest breath (s)."""
    rng = np.random.default_rng(seed)
    t = np.arange(n(dur)) / RATE
    waves = range(1, max(2, int(dur / quick)) + 1)
    curve = sum(np.sin(2 * np.pi * (k * t / dur + rng.random())) * rng.uniform(0.6, 1) / k**0.6 for k in waves)
    low, high = np.percentile(curve, (2, 98))
    return np.clip((curve - low) / (high - low), 0, 1)


def hush(seed: int, low: float, high: float, slope: float = 1.0, dur: float = LOOP) -> Clip:
    """Noise between `low` and `high` Hz that falls by `slope` * 6 dB an octave."""
    rng = np.random.default_rng(seed)
    f = np.fft.rfftfreq(n(dur), 1 / RATE)
    shape = (np.maximum(f, 1) / low) ** -slope / np.sqrt((1 + (low / np.maximum(f, 1)) ** 6) * (1 + (f / high) ** 6))
    phase = np.exp(2j * np.pi * rng.random((len(f), 2)))
    x = np.fft.irfft(phase * shape[:, None], n(dur), axis=0)
    return x / np.sqrt((x**2).mean())


def a_level(x: np.ndarray, window: float | None = None) -> float:
    """How loud `x` seems (dB, A-weighted): on the whole, or its loudest `window` seconds."""
    x = x.mean(1) if x.ndim == 2 else x
    f2 = np.fft.rfftfreq(len(x), 1 / RATE) ** 2
    curve = 12194.0**2 * f2**2 / ((f2 + 20.6**2) * np.sqrt((f2 + 107.7**2) * (f2 + 737.9**2)) * (f2 + 12194.0**2))
    power = np.fft.irfft(np.fft.rfft(x) * curve * db(2.0), len(x)) ** 2
    if window is not None and len(power) > n(window):
        power = uniform_filter1d(power, n(window))[n(window) // 2 : len(power) - n(window) // 2]
        return 10 * np.log10(power.max() + 1e-12)
    return 10 * np.log10(power.mean() + 1e-12)


# --- The ninja -----------------------------------------------------------


def step(ground: str, i: int) -> Clip:
    """One light, quick step in cloth shoes: the foot comes down, then the toes push off."""
    sole = band(rec(f"kenney/footstep_carpet_{i}", 0, 0.14, 0.06), 90)
    gravel = [rec(f"cdogs/gravel_{(i * 3 + k) % 10}", 0, 0.2, 0.1) for k in (1, 2)]
    toes = 0.07 + 0.006 * i
    if ground == "grass":
        foot = boost(rec(f"kenney/footstep_grass_{i}", 0, 0.2, 0.1), 400, 3000, 6)
        rustle = [fall(band(g, 700, 6000), tau) for g, tau in zip(gravel, (0.05, 0.03), strict=True)]
        return mix((0, foot, 0), (0, rustle[0], -12), (toes, rustle[1], -18))
    if ground == "sand":
        grains = [band(g, 250, 5500) for g in gravel]
        return mix((0, fall(grains[0], 0.07, 0.03), -2), (0, sole, 0), (toes, fall(grains[1], 0.04), -13))
    if ground == "wood":  # recordings of steps on floorboards, heel and toes
        boards = rec("kenney/footstep02", 0, 0.23, 0.1) if i % 2 else rec("kenney/footstep08", 0, 0.25, 0.1)
        return mix((0, pitch(boards, (0, 1, 2, -1, -2)[i]), 0), (0, sole, -8))
    slab = [boost(rec(f"kenney/footstep_concrete_{(i + k) % 5}", 0, 0.11, 0.05), 500, 3500, 6) for k in (0, 1)]
    return room(mix((0, slab[0], 0), (toes, pitch(slab[1], 3), -12), (0, sole, -8)), 0.12, -20)


def steps(ground: str) -> list[Clip]:
    return [pitch(step(ground, i), (0, -0.7, 0.5, -0.3, 0.9)[i]) for i in range(5)]


def jump(i: int) -> Clip:
    """The push of the foot, then cloth and air going up."""
    cloth = band(rec("wyzowl/foley-fabric-touch", 0, 0.2, 0.1), 250)
    push = band(rec(f"kenney/footstep_carpet_{i}", 0, 0.14, 0.06), 90)
    return mix((0, push, -4), (0, rush("medium-soft", 0.05, 1 + i, 8 + i), 0), (0.01, pitch(cloth, 2 + i * 0.5), -9))


def double_jump(i: int) -> Clip:
    """A somersault: the cloth flaps round twice in the rising air."""
    flap = band(rec("opengameart/wing_flap-2", 0.1, 0.16, 0.1), 350)
    return mix(
        (0, rush("medium-medium", 0.05, 4 + i, 11 + i), 0),
        (0.005, pitch(flap, 5 + i * 0.6), -10),
        (0.09, pitch(flap, 8 + i * 0.6), -13),
    )


def wall_jump(i: int) -> Clip:
    kick = boost(rec(f"kenney/footstep_concrete_{i}", 0, 0.11, 0.05), 300, 2500, 6)
    scuff = fall(band(rec(f"cdogs/gravel_{i + 2}", 0, 0.2, 0.1), 700, 6000), 0.05)
    return mix((0, kick, 0), (0.004, scuff, -10), (0.01, rush("medium-soft", 0.05, 2 + i, 9 + i), -3))


def land(i: int) -> Clip:
    """Both feet, one just after the other, and the knees giving way."""
    foot = [boost(band(rec(f"kenney/footstep_grass_{i + k}", 0, 0.16, 0.08), 70), 300, 2000, 5) for k in (0, 1)]
    weight = band(rec(f"kenney/impactSoft_medium_{i}", 0, 0.14, 0.08), 50)
    cloth = band(rec("kenney/cloth1", 0.02, 0.18, 0.1), 300)
    return mix((0, foot[0], 0), (0.022, foot[1], -3), (0, weight, -4), (0.01, cloth, -15))


def dash(i: int) -> Clip:
    """The ninja cuts through the air: a snap of cloth, then wind that falls behind him."""
    snap = band(rec("kenney/cloth2", 0.05, 0.12, 0.07), 300)
    kick = band(rec(f"kenney/footstep_carpet_{i}", 0, 0.14, 0.06), 70)
    return mix((0, rush("medium-hard", 0.07, 2 + i, -4 + i), 0), (0, snap, -8), (0, kick, -9))


def sword(i: int) -> Clip:
    """A blade through the air: a sharp swish with a thin ring of steel."""
    swish = pitch(rec("wyzowl/swish-hard", 0, 0.17, 0.08, 0.02), 3 + i * 1.5, 7 + i * 1.5)
    steel = band(rec("kenney/drawKnife1", 0.05, 0.4, 0.25, 0.01), 3000)
    return mix(
        (0, rush("medium-hard", 0.055, 7 + i * 1.3, 1 + i), 0), (0.02, swish, -9), (0.035, fall(steel, 0.12), -14)
    )


def throw(i: int) -> Clip:
    """A throwing star: a flick of the wrist, then the points hissing off."""
    flick = rush("fast-soft", 0.03, 6 + i, 10 + i)
    hiss = rush("medium-soft", 0.04, 11 + i, 6 + i)
    t = np.arange(len(hiss)) / RATE
    hiss = hiss * (0.75 - 0.25 * np.cos(2 * np.pi * (27 + 2 * i) * t))[:, None]
    return mix((0, flick, -2), (0.02, hiss, 0))


def grapple() -> Clip:
    """The hook flies out on its chain and bites."""
    chain = pitch(band(rec("opengameart/chain-2", 0.02, 0.3, 0.12), 1500, 9000), -3)
    bite = rec("kenney/impactMetal_medium_0", 0, 0.2, 0.12)
    return mix((0, rush("medium-hard", 0.05, 5, 10), 0), (0.01, chain, -12), (0.13, bite, -10))


def hit(i: int) -> Clip:
    """A blow that lands, as an old console says it: pow! With a real fist behind it."""
    up = 2 ** ((0, 1.5, -1)[i] / 12)
    body = fall(triangle(slide(620 * up, 170 * up, 0.03, 0.16)), 0.05, 0.02)
    snap = fall(static(slide(12000, 2500, 0.03, 0.09), 40 + i), 0.022)
    lead = fall(pulse(slide(1250 * up, 480 * up, 0.025, 0.09)), 0.03)
    fist = band(pitch(rec(f"kenney/impactPunch_medium_{i}", 0, 0.2, 0.12), 5), 250)
    return mix((0, body, 0), (0, snap, -7), (0, lead, -9), (0, fist, -5))


def hurt(i: int) -> Clip:
    """The ninja is hit: a console's voice that gives way in two steps, ow-uh, over a soft thud on the body."""
    up = 2 ** ((0, 1, -1)[i] / 12)
    ow = ends(fall(pulse(slide(740 * up, 590 * up, 0.03, 0.1), 0.5), 0.09, 0.04), 0.002, 0.02)
    uh = ends(fall(pulse(slide(440 * up, 200 * up, 0.09, 0.24), 0.5), 0.09, 0.05), 0.002, 0.05)
    under = fall(triangle(slide(300 * up, 75 * up, 0.05, 0.26)), 0.08, 0.02)
    body = boost(rec(f"kenney/impactSoft_medium_{i}", 0, 0.22, 0.14), 200, 1200, 6)
    return mix((0, ow, -5), (0.085, uh, -3), (0, under, -7), (0, body, -6))


def blow() -> Clip:
    """A heavy blow on the Gatekeeper: the cut, the body, the weight behind it."""
    cut = band(rec("kenney/knifeSlice", 0.12, 0.13, 0.08, 0.002), 1500)
    body = boost(rec("kenney/impactPunch_medium_1", 0, 0.3, 0.18), 500, 3000, 6)
    weight = rec("kenney/impactPunch_heavy_1", 0, 0.32, 0.2)
    return press(mix((0, body, 0), (0, weight, -4), (0, cut, -11)), 3)


def stomp(i: int) -> Clip:
    """Feet on a head: a soft thud, a pop, and off again."""
    thud = boost(rec(f"kenney/impactSoft_medium_{i}", 0, 0.2, 0.12), 250, 1800, 8)
    pop = pitch(rec(f"opengameart/pop-{(3, 5, 3)[i]}", 0, 0.16, 0.08), (3, 1, 5)[i], (9, 8, 11)[i])
    return mix((0, thud, -2), (0.01, pop, 0), (0.02, rush("medium-soft", 0.05, 3 + i, 9 + i), -5))


def shoot(i: int) -> Clip:
    """A shot from an old console: a crackle that darkens as it dies, over a short kick."""
    up = 2 ** ((0, 1, -1)[i] / 12)
    crackle = fall(static(slide(15000 * up, 1800 * up, 0.05, 0.2), 50 + i), 0.05, 0.01)
    kick = fall(triangle(slide(420 * up, 90 * up, 0.025, 0.14)), 0.05, 0.01)
    crack = band(rec("opengameart/gunshot-1", (0.0, 2.04, 3.42)[i], 0.07, 0.05, 0.0003), 2000)
    return room(mix((0, crackle, -1), (0, kick, 0), (0, crack, -9)), 0.35, -20)


def wall_slide() -> Clip:
    """Cloth and soles rubbing down a wall, as a loop without a seam."""
    rng = np.random.default_rng(34)
    dur = 2.0
    loop = np.zeros((n(dur), 2))
    cloth = band(rec("wyzowl/foley-fabric-slide", 0.1, 0.3), 250)
    wood = band(rec("wyzowl/foley-wood-slide", 0.12, 0.4), 250)
    at = 0
    while at < len(loop):  # uneven, or the ear hears a motor
        x = cloth if rng.random() < 0.6 else wood
        size = min(len(x), n(rng.uniform(0.14, 0.26)))
        a = rng.integers(0, len(x) - size + 1)
        grain = x[a : a + size] / (np.sqrt((x[a : a + size] ** 2).mean()) + 1e-6)
        grain = grain * np.hanning(size)[:, None] * rng.uniform(0.8, 1.0)
        loop[(at + np.arange(size)) % len(loop)] += grain[:, :: rng.choice((-1, 1))]
        at += n(rng.uniform(0.02, 0.05))
    grit = hush(35, 1200, 6000, 0.4, dur) * (0.55 + 0.45 * drift(36, 0.04, dur))[:, None]
    return level(loop / np.sqrt((loop**2).mean()) + 0.4 * grit, 0.8)


# --- Water ---------------------------------------------------------------


def bubbles(start: float, dur: float) -> Clip:
    return band(rec("opengameart/bubbles-1", start, dur, 0.08), 220)


def splash() -> Clip:
    return mix(
        (0, rec("opengameart/splash-2", 0, 0.55, 0.3), 0),
        (0.02, band(rec("opengameart/splash-3", 0.32, 0.9, 0.6, 0.03), 120), -4),
        (0, rec("kenney/impactSoft_medium_1", 0, 0.15, 0.1), -4),
        (0.3, bubbles(0.05, 0.6), -11),
    )


def swim(i: int) -> Clip:
    """An arm through water."""
    stroke = band(rec("opengameart/splash-3", (0.7, 1.1, 1.45)[i], 0.6, 0.4, 0.08), 200, 5000)
    slosh = band(rec("opengameart/splash-2", 0.12, 0.45, 0.35, 0.08), 200, 3500)
    return mix((0, pitch(stroke, -2 + i), 0), (0.05, pitch(slosh, -4 + i), -10))


def breath_low() -> Clip:
    """Air is running out: two soft warning notes among bubbles."""
    pulse = note("vibes_81", 0.1, 0.09)
    return mix((0, pulse, 0), (0.15, pulse, 0), (0.02, bubbles(1.1, 0.4), -9))


# --- The world -----------------------------------------------------------


def crumble(i: int) -> Clip:
    """A block cracks and falls to pieces."""
    rng = np.random.default_rng(23 + i)
    first, second = (rec(f"opengameart/ground_slam-{k}", 0, dur, dur / 2) for k, dur in ((5, 0.36), (2, 0.42)))
    parts = [
        (0.0, pitch(first, -3 + i), 0),
        (0.09, pitch(second, -5 + i), -4),
        (0.24, pitch(first, -7 + i), -8),
        (0.4, pitch(second, -2 + i), -13),
    ]
    for k in range(14):  # small stones trickle down after it
        at = 0.1 + 0.6 * (k / 14) ** 1.2 + rng.uniform(0, 0.03)
        stone = pitch(rec(f"cdogs/gravel_{rng.integers(10)}", 0, 0.2, 0.1), rng.uniform(-8, 0))
        parts.append((at, stone[:, :: rng.choice((-1, 1))], -10 - 14 * at))
    return mix(*parts)


def spring() -> Clip:
    """A stroke on a war drum, and its note bends up as the skin throws back."""
    drum = press(fall(pitch(note("taiko_52", 1.3, 0.3), 14, 24), 0.24, 0.03), 7)
    slap = boost(pitch(rec("sonicpi/drum_tom_lo_hard", 0, 0.2, 0.12), 7), 500, 2500, 9)
    stick = boost(band(rec("kenney/impactWood_medium_0", 0, 0.09, 0.06), 500), 900, 3500, 4)
    # The rise has to be heard on a phone too, so the voices of a console carry it
    up = np.geomspace(185, 420, n(0.46))
    rise = fall(mix((0, triangle(up), 0), (0, band(pulse(up), 500, 3000), -7)), 0.22, 0.02)
    air = rush("medium-soft", 0.06, 2, 10)
    return mix((0, drum, 0), (0, slap, -5), (0, stick, -6), (0, rise, -7), (0.03, air, -4))


def coin() -> Clip:
    """Two bright notes, struck on metal."""
    clink = band(rec("kenney/beltHandle1", 0, 0.1, 0.07), 4000)
    return mix(
        (0, note("celesta_76", 0.05, 0.04), -2),
        (0, note("glock_88", 0.05, 0.04), -9),
        (0.06, note("celesta_81", 0.3, 0.3), 0),
        (0.06, note("glock_93", 0.3, 0.3), -8),
        (0, clink, -20),
    )


def collect() -> Clip:
    """Something good is yours now: a run up the harp, a glitter over it."""
    run = [(0.055 * k, note(f"harp_{m}", 0.5, 0.4), -3 + k) for k, m in enumerate((69, 73, 76, 81))]
    return room(
        mix(
            *run,
            (0.165, note("celesta_93", 0.4, 0.4), -9),
            (0.12, rec("wyzowl/shimmer-medium-sparkle", 0, 1.0, 0.5), -14),
        ),
        0.8,
        -18,
    )


def heart() -> Clip:
    """A warm chord, note by note."""
    notes = (60, 64, 67, 72)
    keys = [(0.075 * k, note(f"vibes_{m + 12}", 0.45, 0.4), -k * 0.5) for k, m in enumerate(notes)]
    harp = [(0.075 * k, note(f"harp_{m}", 0.5, 0.4), -5) for k, m in enumerate(notes)]
    return room(mix(*keys, *harp), 0.7, -18)


def checkpoint() -> Clip:
    """The banner snaps open, a bell answers."""
    cloth = band(pitch(rec("opengameart/wing_flap-2", 0.08, 0.3, 0.15), -3), 150)
    return room(
        mix(
            (0, cloth, -5),
            (0.02, rec("kenney/cloth4", 0.05, 0.25, 0.12), -11),
            (0.05, note("tubular_79", 0.9, 0.7), -2),
            (0.18, note("tubular_86", 1.0, 0.8), 0),
            (0.05, note("koto_67", 0.8, 0.5), -5),
            (0.18, note("koto_74", 0.9, 0.5), -4),
        ),
        1.0,
        -17,
    )


def level_clear() -> Clip:
    """Won: the koto runs up, the drum lands, the flute holds the last note."""
    run = [(0.075 * k, note(f"koto_{m}", 0.5, 0.3), -5 + 0.6 * k) for k, m in enumerate((60, 62, 64, 67, 69, 72))]
    end = 0.075 * 6
    chord = [(end + 0.012 * k, note(f"koto_{m}", 1.5, 0.6), -4) for k, m in enumerate((60, 67, 72, 76))]
    return room(
        mix(
            *run,
            *chord,
            (0, note("taiko_52", 0.4, 0.2), -9),
            (end - 0.15, note("taiko_52", 0.2, 0.1), -7),
            (end, note("taiko_45", 1.0, 0.4), 0),
            (end, note("shaku_79", 1.0, 0.45), -9),
            (end + 0.02, note("glock_96", 1.0, 0.6), -13),
            (end, rec("wyzowl/shimmer-medium-soft", 0, 1.1, 0.6), -16),
        ),
        1.1,
        -16,
    )


def death() -> Clip:
    """A drum, a string that gives, a flute that breathes out."""
    return room(
        mix(
            (0, note("taiko_45", 0.9, 0.4), 0),
            (0, rec("kenney/impactPunch_heavy_1", 0, 0.35, 0.2), -4),
            (0.02, note("shamisen_57", 0.5, 0.3), -4),
            (0.2, pitch(note("shamisen_57", 0.6, 0.4), -5, -6), -5),
            (0.2, pitch(note("shaku_69", 0.55, 0.4), -12, -12.6), -10),
        ),
        0.9,
        -16,
    )


# --- Enemies -------------------------------------------------------------


def enemy_telegraph() -> Clip:
    """The warning before a shot: steel is drawn, a catch clicks shut."""
    steel = pitch(rec("kenney/drawKnife1", 0, 0.3, 0.12, 0.02), -2)
    return mix((0, steel, 0), (0.12, rec("opengameart/reload-3", 0, 0.2, 0.08), -2))


def enemy_hop(i: int) -> Clip:
    """A frog leaps: a croaking 'bwop' and a damp pat."""
    croak = pitch(rec(f"opengameart/frog-{(4, 3, 4)[i]}", 0, 0.2, 0.09), (-3, -4, -1)[i], (2, 1, 4)[i])
    return mix((0, croak, 0), (0, band(rec(f"kenney/footstep_carpet_{i}", 0, 0.08, 0.04), 150), -4))


# --- The Gatekeeper ------------------------------------------------------


def hall(x: Clip) -> Clip:
    return room(x, 1.0, -15, seed=9)


def boss_roar() -> Clip:
    deep = pitch(rec("opengameart/roar-5", 0, 0.76, 0.3), -5, -7)
    return hall(
        press(
            mix(
                (0, deep, 0),
                (0.03, pitch(rec("opengameart/roar-4", 0, 0.8, 0.35), -3, -6), -2),
                (0.0, swell(pitch(band(rec("opengameart/zombie-2", 0.1, 1.1, 0.6), 80), -4, -7), 0.1), -8),
            ),
            6,
        )
    )


def boss_leap() -> Clip:
    """He throws his weight off the floor."""
    grunt = pitch(rec("opengameart/zombie-4", 0.05, 0.4, 0.2, 0.01), -4, -2)
    air = pitch(rec("wyzowl/whoosh-medium-medium", 0.12, 0.38, 0.2, 0.03), -6, 0)
    foot = rec("kenney/impactPlank_medium_1", 0, 0.25, 0.15)
    return hall(mix((0, foot, -2), (0.0, grunt, -3), (0.04, air, 0)))


def boss_slam() -> Clip:
    """The club, or all of him, on the timber floor."""
    return hall(
        press(
            mix(
                (0, rec("kenney/impactPlank_medium_0", 0, 0.5, 0.3), 0),
                (0, rec("opengameart/ground_slam-3", 0.02, 0.26, 0.15), -1),
                (0, note("taiko_40", 0.9, 0.4), -1),
                (0, rec("wyzowl/impact-deep-hard", 0, 0.9, 0.5), -3),
                (0.03, pitch(rec("opengameart/ground_slam-2", 0.03, 0.4, 0.25), -5), -8),
            ),
            5,
        )
    )


def boss_charge() -> Clip:
    """He draws breath and storms off."""
    growl = pitch(rec("opengameart/zombie-2", 0.05, 0.62, 0.15, 0.03), -7, -1)
    air = pitch(rec("wyzowl/whoosh-medium-hard", 0.05, 0.45, 0.2, 0.05), -7, -1)
    return hall(press(mix((0, growl, 0), (0.12, air, -3)), 4))


def boss_hurt() -> Clip:
    cry = pitch(rec("opengameart/roar-4", 0, 0.6, 0.3), 2)
    struck = mix((0, blow(), 0), (0, rec("kenney/impactPlate_heavy_0", 0, 0.35, 0.2), -7))
    return hall(press(mix((0, struck, -2), (0.03, cry, 0)), 4))


def boss_defeat() -> Clip:
    """As in an old arcade: small blasts all over him while his strength sinks, then the big one and two koto notes."""
    rng = np.random.default_rng(8)
    layers = [(0.0, hit(0), 0.0)]
    for k in range(9):
        at = 0.12 + 0.15 * k
        crack = fall(static(slide(rng.uniform(5000, 10000), 1400, 0.05, 0.16), 80 + k), 0.05)
        layers.append((at, crack[:, :: rng.choice((-1, 1))], -7 - rng.uniform(0, 3)))
        layers.append((at, fall(triangle(slide(rng.uniform(300, 460), 90, 0.03, 0.14)), 0.05), -5))
    sinking = slide(950, 150, 0.7, 1.35) * (1 + 0.03 * np.sin(2 * np.pi * 9 * np.arange(n(1.35)) / RATE))
    layers += [
        (0.15, ends(fall(pulse(sinking, 0.5), 0.9), 0.01, 0.2), -12),
        (1.55, fall(static(slide(9000, 900, 0.15, 0.7), 95), 0.2, 0.03), -4),
        (1.55, fall(triangle(slide(260, 45, 0.07, 0.5)), 0.16, 0.03), 0),
        (1.55, note("taiko_45", 0.8, 0.4), -2),
        (1.62, note("koto_69", 0.8, 0.5), -9),
        (1.65, note("koto_76", 0.8, 0.5), -10),
    ]
    return hall(mix(*layers))


def gate() -> Clip:
    """Timber and iron run down their groove and come down on stone."""
    groove = pitch(rec("wyzowl/foley-wood-slide", 0, 0.4, 0.1), -6)
    chain = pitch(band(rec("opengameart/chain-3", 0, 0.3, 0.1), 700, 6000), -7)
    iron, timber = rec("kenney/impactPlate_heavy_0", 0, 0.49, 0.25), rec("kenney/doorClose_1", 0.05, 0.45, 0.25)
    return hall(
        mix(
            (0, groove, -4),
            (0, chain, -20),
            (0.23, pitch(iron, -4), 0),
            (0.23, pitch(timber, -3), -1),
            (0.23, rec("opengameart/ground_slam-3", 0.02, 0.26, 0.15), -2),
        )
    )


def taiko() -> Clip:
    skin = rec("sonicpi/drum_tom_lo_hard", 0, 0.35, 0.25)
    return hall(press(mix((0, note("taiko_45", 1.2, 0.5), 0), (0, pitch(skin, -4), -10)), 5))


def bell() -> Clip:
    """A temple bell, struck with a beam: partials that are no harmonics, each
    beating slowly with a twin, and the low hum that stays."""
    dur, t = 4.0, np.arange(n(4.0)) / RATE
    partials = (
        (110, 0.32, 2.2),
        (220, 0.5, 1.4),
        (331, 0.4, 1.0),
        (467, 0.26, 0.7),
        (741, 0.16, 0.36),
        (1103, 0.08, 0.2),
    )
    ring = np.zeros((len(t), 2))
    for k, (f, gain, tau) in enumerate(partials):
        body = np.exp(-t / tau) * (1 - np.exp(-t / 0.003)) * gain
        for c in (0, 1):
            twin = f + 0.7 + 0.12 * k
            ring[:, c] += body * (np.sin(2 * np.pi * f * t + k * c * 0.4) + 0.8 * np.sin(2 * np.pi * twin * t + k))
    struck = pitch(rec("kenney/impactBell_heavy_1", 0, 1.3, 0.9), -7)
    beam = rec("kenney/impactWood_medium_0", 0, 0.3, 0.2)
    return room(mix((0, ends(level(ring), 0.001, dur * 0.4), 0), (0, struck, -9), (0, beam, -8)), 1.6, -14, seed=9)


def ghost_fire() -> Clip:
    """A flame leaps out of the floor, something moans in it."""
    flame = rec("cdogs/fireball", 0.04, 0.72, 0.4, 0.02)
    moan = pitch(rec("sonicpi/ambi_haunted_hum", 1.0, 1.1, 0.5, 0.15), 3, 7)
    crackle = band(rec("freesound/matchstick-1", 0.02, 0.7, 0.4), 1500)
    return hall(mix((0, flame, 0), (0.03, moan, -9), (0.02, crackle, -12)))


def blade() -> Clip:
    """Steel on steel, ringing on as the blades part."""
    return room(
        mix(
            (0, rec("kenney/impactMetal_light_0", 0, 0.37, 0.25), 0),
            (0, pitch(rec("kenney/impactMetal_light_1", 0, 0.25, 0.15), 5), -7),
            (0.02, band(rec("kenney/drawKnife1", 0.02, 0.3, 0.2, 0.03), 2500), -9),
            (0.005, band(rec("kenney/knifeSlice2", 0.05, 0.4, 0.25), 2500), -10),
        ),
        0.7,
        -17,
    )


def smoke() -> Clip:
    """A puff of smoke, and the log that stood in for the ninja falls on the boards."""
    puff = band(rec("cdogs/fireball", 0.05, 0.6, 0.4, 0.05), 150, 3000)
    woods = (rec(f"kenney/impactWood_{k}", 0, 0.26, 0.15) for k in ("medium_2", "light_0", "light_1"))
    log = [boost(x, 400, 3000, 5) for x in woods]
    return mix(
        (0, puff, 0),
        (0, rush("slow-medium", 0.07, 2, 5), -2),
        (0.24, log[0], -10),
        (0.42, log[1], -12),
        (0.52, log[2], -17),
    )


# --- Menus ---------------------------------------------------------------


def menu_move() -> Clip:
    """A finger on bamboo."""
    return mix((0, note("woodblock_79", 0.05, 0.04), 0), (0, rec("wyzowl/foley-wood-touch", 0, 0.08, 0.05), -7))


def _pair(first: int, second: int, dur: float) -> Clip:
    knock = rec("wyzowl/foley-wood-touch", 0, 0.1, 0.06)
    pair = [(0, note(f"koto_{first}", 0.04, 0.04), -3), (0.075, note(f"koto_{second}", dur, dur * 0.7), 0)]
    return mix((0, knock, -8), *pair)


def menu_select() -> Clip:
    return _pair(72, 79, 0.22)


def menu_back() -> Clip:
    return _pair(76, 69, 0.18)


# --- Places --------------------------------------------------------------
#
# Loops for the worlds: the recordings lie on a bed of wind or water that is
# as round as the loop itself, so there is no seam to hide.


def wind(seed: int, dark: float, bright: float, quick: float = 3.0) -> Clip:
    """Gusts that wander from one ear to the other; the stronger, the brighter."""
    force = np.stack([0.75 * drift(seed, quick) + 0.25 * drift(seed + k, quick / 2) for k in (1, 2)], axis=1)
    return (
        hush(seed + 3, dark * 0.7, dark * 2) * (0.35 + 0.65 * force)
        + hush(seed + 4, dark, bright, 0.7) * 0.55 * force**1.8
        + hush(seed + 5, bright * 0.8, bright * 2.5, 0.8) * 0.12 * force**3
    )


def place(bed: Clip, clips: list[tuple[float, Clip, float, float]]) -> Clip:
    """Clips (when, clip, dB against the bed, side -1..1) on the bed, the tails round the seam."""
    out = bed.copy()
    for at, x, gain, side in clips:
        x = x / np.sqrt((x**2).mean() * len(x) / n(1.0)) * db(gain)  # as loud as one second of the bed
        x = x * np.array([min(1, 1 - side), min(1, 1 + side)])
        for k in range(0, len(x), len(out)):  # (longer than the loop: more than once round)
            part = x[k : k + len(out)]
            out[(n(at) + np.arange(len(part))) % len(out)] += part
    return out


def far(x: Clip, ring: float = 1.4, wet: float = -6, high: float = 5000) -> Clip:
    return room(band(x, 200, high), ring, wet, seed=21)


def sky() -> Clip:
    """High up: a mild wind, now and then a bird on another island."""
    song = [rec("opengameart/forest-1", at, dur, 0.4, 0.15) for at, dur in ((0.6, 1.8), (4.4, 2.2), (9.8, 2.0))]
    call = rec("opengameart/bird-5", 0, 2.6, 0.3, 0.05)
    leaves = band(rec("opengameart/leaves-2", 0, 1.4, 0.6, 0.4), 800, 7000)
    return place(
        wind(100, 340, 1200, 4.0),
        [
            (2.2, far(song[0]), -7, -0.6),
            (7.5, far(call), -9, 0.7),
            (12.4, far(song[1]), -8, 0.4),
            (18.6, far(song[2]), -9, -0.3),
            (5.6, leaves, -11, 0.3),
            (15.8, leaves, -12, -0.5),
        ],
    )


def cave() -> Clip:
    """Still air under the rock, drops of water near and far."""
    drops = [band(rec(f"freesound/drip-{k}", 0, 0.5, 0.25, 0.0005), 250) for k in (1, 2, 4)]
    where = ((0.8, 0, 0, -0.5), (3.9, 1, -5, 0.6), (6.3, 2, -9, -0.2), (9.7, 0, -8, 0.8), (12.2, 1, -2, -0.7),
             (14.9, 2, -11, 0.3), (16.1, 0, -6, 0.1), (19.4, 1, -9, -0.4), (21.8, 2, -6, 0.6))  # fmt: skip
    rng = np.random.default_rng(5)
    falls = [
        (at, room(pitch(drops[k], rng.uniform(-3, 3)), 3.0, -3, seed=22), gain - 5, side) for at, k, gain, side in where
    ]
    return place(hush(110, 110, 420, 1.0) * (0.7 + 0.3 * drift(111, 6.0))[:, None], falls)


def desert() -> Clip:
    """A dry wind that comes and goes, sand running with it."""
    x = wind(120, 320, 1300, 2.5)
    force = 0.75 * drift(120, 2.5) + 0.25 * drift(121, 1.25)
    howl = hush(127, 420, 640, 0.0) * (drift(128, 5.0) ** 2)[:, None]
    sand = hush(126, 3000, 9000, 0.3) * (force**2.5 * (0.7 + 0.3 * drift(129, 0.4)))[:, None]
    return x + 0.35 * howl + 0.16 * sand


def mars() -> Clip:
    """Thin air over iron dust, and something that hums deep in the ground."""
    hum = rec("sonicpi/ambi_haunted_hum", 0.0, 9.0, 3.5, 3.0)
    low = [band(pitch(hum, semis), 40, 700) for semis in (-9, -12, -10)]
    return place(
        0.8 * wind(130, 520, 2100, 3.5),
        [(0.0, low[0], 1, -0.3), (9.5, low[1], 1, 0.4), (17.0, low[2], -1, -0.1)],
    )


def lagoon() -> Clip:
    """Waves roll up the beach one after the other, gulls far out."""
    waves = []
    for k, (at, gain, side) in enumerate(
        ((0.0, 5, -0.4), (3.4, 2, 0.5), (6.4, 5, 0.1), (10.1, 3, -0.6), (13.0, 5, 0.4), (16.6, 2, -0.2), (19.9, 4, 0.6))
    ):
        x = band(rec(f"opengameart/ocean_wave-{(1, 4, 3, 1, 4, 2, 4)[k]}", 0, None, 1.2, 0.5), 80, 7000)
        waves.append((at, room(pitch(x, -3 - k % 3), 0.8, -14), gain, side))
    gulls = [
        (4.6, far(rec("opengameart/seagull-2", 0, 1.6, 0.4, 0.05), 1.6, -4), -9, 0.7),
        (15.2, far(rec("opengameart/seagull-5", 0, 1.2, 0.4, 0.05), 1.6, -4), -11, -0.7),
    ]
    sea = 0.45 * wind(140, 220, 900, 4.0) + 0.3 * hush(146, 300, 2500, 0.8) * (0.5 + 0.5 * drift(147, 3.0))[:, None]
    return place(sea, waves + gulls)


def cicadas(seed: int, tone: float, every: float) -> Clip:
    """Insects in the leaves: a thin rattle in pulses, `every` seconds a new breath."""
    t = np.arange(n(LOOP)) / RATE
    rattle = 0.5 + 0.5 * np.sin(2 * np.pi * 37 * t)  # whole turns in the loop: no seam
    breath = np.clip(np.sin(2 * np.pi * round(LOOP / every) / LOOP * t + seed), 0, 1) ** 0.6
    return hush(seed, tone, tone * 1.25, 0.8) * (rattle * breath)[:, None]


def jungle() -> Clip:
    """Under the giants: water that falls far away, insects, big birds that call across the valley, frogs, drops."""
    fall = 0.8 * hush(160, 160, 900, 0.9) + 0.22 * hush(161, 900, 3200, 0.9) * (0.7 + 0.3 * drift(162, 3.0))[:, None]
    insects = 0.05 * cicadas(163, 4300, 6.0) + 0.035 * cicadas(164, 5600, 4.8)
    song = [rec("opengameart/forest-1", at, dur, 0.4, 0.15) for at, dur in ((0.6, 1.8), (4.4, 2.2), (9.8, 2.0))]
    call = rec("opengameart/bird-5", 0, 2.6, 0.3, 0.05)
    frogs = [band(rec(f"opengameart/frog-{k}", 0, 0.9, 0.3, 0.01), 200, 3500) for k in (3, 4)]
    leaves = band(rec("opengameart/leaves-2", 0, 1.4, 0.6, 0.4), 800, 7000)
    drop = band(rec("freesound/drip-2", 0, 0.5, 0.25, 0.0005), 250)
    return place(
        fall + insects,
        [
            (1.4, far(pitch(call, -5), 2.4, -3), -7, 0.7),  # tuned down it is a large bird
            (4.9, far(song[0], 1.8), -9, -0.5),
            (7.6, far(frogs[0], 1.2, -8), -11, -0.7),
            (8.5, far(pitch(frogs[1], -2), 1.2, -8), -12, 0.5),
            (10.8, far(pitch(song[1], -3), 2.2, -4), -8, 0.3),
            (13.1, room(drop, 2.0, -5, seed=22), -11, 0.2),
            (14.6, leaves, -12, -0.4),
            (16.2, far(pitch(call, -8), 2.6, -2), -9, -0.6),
            (19.0, far(song[2], 1.8), -10, 0.6),
            (21.3, far(pitch(frogs[0], 1), 1.2, -8), -12, 0.1),
        ],
    )


def below(low: float) -> Clip:
    """Water all around: a dull rush that swells and sinks."""
    return hush(150, low, low * 3, 1.0) * (0.6 + 0.4 * drift(151, 4.0))[:, None]


def deep() -> Clip:
    """The trench: weight, darkness, a long tone from somewhere, a bubble that got away."""
    hum = band(rec("sonicpi/ambi_haunted_hum", 0.0, 9.0, 3.5, 3.0), 60)
    tones = [(1.0, far(pitch(hum, -14), 3.0, -3, 900), 0, -0.5), (12.5, far(pitch(hum, -16), 3.0, -3, 900), -1, 0.5)]
    rise = [
        (at, far(pitch(bubbles(start, 0.7), -9), 2.0, -4, 900), -8, side)
        for at, start, side in ((4.0, 0.1, 0.6), (10.9, 1.8, -0.5), (20.1, 3.0, 0.2))
    ]
    return place(below(70), tones + rise)


def pressure() -> Clip:
    """The weight of the water in the ears: a dark, even rush that goes slowly round the head."""
    t = np.arange(n(LOOP)) / RATE
    round_ = np.stack([0.65 + 0.35 * np.sin(2 * np.pi * t / 6 + turn) for turn in (0.0, 1.8)], axis=1)
    return hush(152, 40, 260, 0.52) + 0.36 * hush(153, 180, 540, 0.52) * round_


def underwater() -> Clip:
    """Head under water: the rush in the ears, a current that gurgles past, bubbles close by."""
    flow = band(rec("opengameart/water_flow-2", 0, 8.0, 2.0, 2.0), 90, 700)
    drift_by = [(0.0, pitch(flow, -7), 3, -0.3), (9.0, pitch(flow, -8), 3, 0.3), (17.0, pitch(flow, -7), 3, 0.0)]
    rise = [
        (at, band(pitch(bubbles(start, dur), -4), None, 1600), gain, side)
        for at, start, dur, gain, side in (
            (1.2, 0.1, 0.9, -3, 0.5), (4.8, 1.0, 1.2, -6, -0.6), (8.9, 2.4, 0.8, -4, 0.2),
            (12.7, 0.4, 1.3, -7, 0.7), (16.0, 3.0, 1.0, -3, -0.4), (20.6, 1.6, 1.1, -5, 0.0),
        )
    ]  # fmt: skip
    return place(below(110), drift_by + rise) + 1.5 * pressure()


# --- All of them ---------------------------------------------------------


# Heard while the ninja runs and fights right there: one channel is enough
MONO = {
    "jump", "double_jump", "wall_jump", "land", "dash", "sword", "throw", "hit", "hurt", "stomp", "swim",
    "enemy_hop", "wall_slide", "menu_move", "menu_select", "menu_back",
}  # fmt: skip
RINGING = {"collect", "heart", "checkpoint", "level_clear", "death", "bell", "taiko", "gate", "blade"}


def make_sfx() -> dict[str, np.ndarray]:
    """Every effect by file name (scripts/audio_service.py, sfx_files)."""
    out: dict[str, np.ndarray] = {}
    for name in SFX_NAMES:
        make = globals().get(name)
        mono = name in MONO or name.startswith("step_")
        if name == "wall_slide":
            out[name] = wall_slide().mean(1)  # a loop: no ends to fade
            continue
        if name.startswith("step_"):
            clips = steps(name.removeprefix("step_"))
        elif name in TAKES:
            clips = [make(i) for i in range(TAKES[name])]
        else:
            clips = [make()]
        done = [finish(x, 0.12 if name in RINGING or name.startswith("boss_") else 0.03, mono) for x in clips]
        # One take is as loud as the other
        loud = [a_level(x, 0.05) for x in done]
        for i, x in enumerate(done):
            out[name if i == 0 else f"{name}_{i + 1}"] = x * db(min(loud) - loud[i])
        if name in COMBO_SFX:
            for k, semitones in enumerate(COMBO_SCALES[COMBO_SFX[name]][1:], start=1):
                x = finish(pitch(clips[0], semitones), 0.03, mono)
                out[f"{name}_c{k}"] = x * db(min(loud) - a_level(x, 0.05))
    return out


# How loud each place is (dB, A-weighted): what lives in it should be noticed, not heard over the music
AMBIENCES = {
    sky: -28.0,
    cave: -33.0,
    desert: -27.5,
    mars: -30.0,
    lagoon: -26.5,
    deep: -33.0,
    underwater: -28.6,
    jungle: -28.0,
}


def make_ambiences() -> dict[str, Clip]:
    out = {}
    for make, loudness in AMBIENCES.items():
        x = make()
        x = x * db(loudness - a_level(x))
        out[f"ambience_{make.__name__}"] = np.tanh(x / 0.85) * 0.85  # (a rare peak)
    return out


# --- Loudness balance ----------------------------------------------------
#
# How loud each effect should sound, in dB against a plain jump.
TARGET_DB = {
    "jump": 0.0,
    "wall_jump": 0.0,
    "double_jump": 0.0,
    "land": -5.0,
    "dash": -4.0,
    "hit": 4.0,
    "hurt": 4.0,
    "stomp": -1.0,
    "sword": -3.0,
    "throw": -3.0,
    "grapple": -2.0,
    "shoot": -1.0,
    "coin": -8.0,
    "collect": -6.0,
    "heart": -2.0,
    "checkpoint": -1.0,
    "death": 3.0,
    "level_clear": 1.0,
    "splash": -2.0,
    "swim": -7.0,
    "crumble": -2.0,
    "spring": -1.5,
    "breath_low": -3.0,
    "menu_move": -11.0,
    "menu_select": -7.0,
    "menu_back": -8.0,
    # Micro-feedback SFX: tactile & readable without overwhelming the mix
    "step_grass": -13.5,
    "step_stone": -13.5,
    "step_sand": -13.5,
    "step_wood": -13.5,
    "wall_slide": -13.0,
    "enemy_telegraph": -4.0,
    "enemy_hop": -12.0,
    # Boss fights
    "boss_roar": 4.0,
    "boss_leap": 0.0,
    "boss_slam": 1.4,
    "boss_charge": 0.0,
    "boss_hurt": 4.0,
    "boss_defeat": 2.8,
    "gate": 1.0,
    "taiko": 1.5,
    "bell": -1.0,
    "ghost_fire": 0.0,
    "blade": 1.0,
    "smoke": -1.0,
}
REFERENCE = "jump"
REFERENCE_VOLUME = 0.31


def balance() -> dict[str, float]:
    """Base volumes that put every effect at its TARGET_DB (none above 1.0)."""
    loud = {name: a_level(sf.read(os.path.join(SFX_DIR, f"{name}.wav"))[0], 0.05) for name in SFX_NAMES}
    gains = {name: db(TARGET_DB[name] - (loud[name] - loud[REFERENCE])) for name in SFX_NAMES}
    scale = min(REFERENCE_VOLUME, 1.0 / max(gains.values()))
    return {name: round(g * scale, 3) for name, g in gains.items()}


def main(argv: list[str]) -> None:
    if argv == ["balance"]:
        for name, v in balance().items():
            print(f'    "{name}": {v},')
        return
    files: list[tuple[str, np.ndarray, str]] = []
    if not argv or "sfx" in argv:
        files += [(f"{name}.wav", x, "PCM_16") for name, x in make_sfx().items()]
    if not argv or "ambience" in argv:
        files += [(f"{name}.ogg", x, "VORBIS") for name, x in make_ambiences().items()]
    for file, x, kind in files:
        sf.write(os.path.join(SFX_DIR, file), x, RATE, subtype=kind)
        print(f"data/sfx/{file:28s} {len(x) / RATE:5.2f} s")


if __name__ == "__main__":
    main(sys.argv[1:])
