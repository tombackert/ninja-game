"""Synthesize the game's sound effects, world ambiences, and stereo OGG music.

    python tools/gen_audio.py            # everything (sfx, ambience, music)
    python tools/gen_audio.py sfx        # only data/sfx/<name>.wav
    python tools/gen_audio.py ambience   # only data/sfx/ambience_<world>.ogg
    python tools/gen_audio.py music      # only data/music/music_<world>[_underwater].ogg
    python tools/gen_audio.py balance    # print calibrated BASE_VOLUME entries

Needs numpy (+ scipy & soundfile, or ffmpeg fallback) at generation time;
the game runtime itself needs none of them. Every generator is seeded, so a
run writes identical assets every time.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import wave

import numpy as np

try:
    from scipy import signal as sp_signal
except ImportError:  # pragma: no cover
    sp_signal = None

try:
    import soundfile as sf
except ImportError:  # pragma: no cover
    sf = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SFX_DIR = os.path.join(ROOT, "data", "sfx")
MUSIC_DIR = os.path.join(ROOT, "data", "music")

SFX_RATE = 44100
MUSIC_RATE = 44100  # stereo 44.1 kHz OGG Vorbis


# --- I/O -----------------------------------------------------------------


def write_wav(path: str, x: np.ndarray, rate: int) -> None:
    arr = np.asarray(x, dtype=np.float64)
    channels = 1 if arr.ndim == 1 else arr.shape[1]
    pcm = (np.clip(arr, -1.0, 1.0) * 32767).astype("<i2")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def write_ogg(path: str, x: np.ndarray, rate: int) -> None:
    """Write mono or stereo float array to a 44.1 kHz OGG Vorbis file."""
    arr = np.clip(np.asarray(x, dtype=np.float32), -1.0, 1.0)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if sf is not None:
        sf.write(path, arr, rate, format="OGG", subtype="VORBIS")
        return
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("Need either 'soundfile' or 'ffmpeg' to write OGG Vorbis files.")
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        write_wav(tmp_path, arr, rate)
        subprocess.run(
            [ffmpeg, "-y", "-loglevel", "error", "-i", tmp_path, "-c:a", "libvorbis", "-q:a", "5", path],
            check=True,
        )
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


# --- Building blocks -----------------------------------------------------


def samples(dur: float, rate: int) -> int:
    return max(1, int(round(dur * rate)))


def osc(kind: str, freq, dur: float, rate: int, duty: float = 0.5) -> np.ndarray:
    """One oscillator; `freq` is a number or an array (a sweep) of the same length."""
    n = samples(dur, rate)
    f = np.broadcast_to(np.asarray(freq, dtype=float), (n,))
    phase = np.cumsum(f) / rate
    frac = phase % 1.0
    if kind == "sine":
        return np.sin(2 * np.pi * phase)
    if kind == "square":
        return np.where(frac < duty, 1.0, -1.0)
    if kind == "triangle":
        return 2 * np.abs(2 * frac - 1) - 1
    if kind == "saw":
        return 2 * frac - 1
    raise ValueError(kind)


def bl_osc(kind: str, freq, dur: float, rate: int, duty: float = 0.5, max_harm: int = 18) -> np.ndarray:
    """Band-limited additive oscillator (warm, alias-free at 44.1 kHz)."""
    n = samples(dur, rate)
    f = np.broadcast_to(np.asarray(freq, dtype=float), (n,))
    phase = 2 * np.pi * np.cumsum(f) / rate
    f_max = float(np.max(np.abs(f)))
    if f_max <= 0:
        return np.zeros(n)
    limit = min(max_harm, int((rate * 0.42) / max(f_max, 20.0)))
    if kind == "sine" or limit <= 1:
        return np.sin(phase)
    out = np.zeros(n)
    if kind == "saw":
        for k in range(1, limit + 1):
            out += ((-1) ** (k + 1)) * np.sin(k * phase) / k
        return out * (2.0 / np.pi)
    if kind == "square":
        for k in range(1, limit + 1):
            amp = np.sin(np.pi * k * duty) / k
            if abs(amp) > 1e-6:
                out += amp * np.cos(k * phase - np.pi * k * duty)
        return out * (2.0 / np.pi)
    if kind == "triangle":
        for k in range(1, limit + 1, 2):
            sign = 1.0 if ((k - 1) // 2) % 2 == 0 else -1.0
            out += sign * np.sin(k * phase) / (k * k)
        return out * (8.0 / (np.pi * np.pi))
    raise ValueError(kind)


def sweep(f0: float, f1: float, dur: float, rate: int, curve: float = 1.0) -> np.ndarray:
    """Frequencies from f0 to f1 (curve > 1 moves late, < 1 early)."""
    t = np.linspace(0, 1, samples(dur, rate)) ** curve
    return f0 + (f1 - f0) * t


def decay(dur: float, rate: int, tau: float, attack: float = 0.002) -> np.ndarray:
    n = samples(dur, rate)
    t = np.arange(n) / rate
    env = np.exp(-t / max(tau, 1e-5))
    a = min(n, samples(attack, rate))
    if a > 0:
        env[:a] *= np.linspace(0, 1, a)
    return env


def gate(dur: float, rate: int, attack: float, release: float) -> np.ndarray:
    """Flat envelope with a smooth attack and release."""
    n = samples(dur, rate)
    env = np.ones(n)
    a = min(n, samples(attack, rate))
    r = min(n, samples(release, rate))
    if a > 0:
        env[:a] *= np.linspace(0, 1, a)
    if r > 0:
        env[n - r :] *= np.linspace(1, 0, r)
    return env


def lowpass(x: np.ndarray, width: int) -> np.ndarray:
    """Soft Hann low-pass filter (for mono SFX compatibility)."""
    if width <= 1:
        return x
    k = np.hanning(width + 2)[1:-1]
    return np.convolve(x, k / k.sum(), mode="same")


def highpass(x: np.ndarray, width: int) -> np.ndarray:
    return x - lowpass(x, width)


def bandpass(x: np.ndarray, narrow: int, wide: int) -> np.ndarray:
    return lowpass(x, narrow) - lowpass(x, wide)


def bq_filter(x: np.ndarray, rate: int, cutoff, btype: str = "low", order: int = 2) -> np.ndarray:
    """Clean Butterworth filter working on 1D (mono) or 2D (N, 2) stereo arrays."""
    nyq = rate * 0.5
    if isinstance(cutoff, (tuple, list)):
        wn = [max(10.0, min(nyq * 0.95, c)) / nyq for c in cutoff]
    else:
        wn = max(10.0, min(nyq * 0.95, float(cutoff))) / nyq
    if sp_signal is not None:
        sos = sp_signal.butter(order, wn, btype=btype, output="sos")
        return sp_signal.sosfilt(sos, x, axis=0)
    # Fallback FFT brickwall-smooth filter if scipy is absent
    n = x.shape[0]
    freqs = np.fft.rfftfreq(n, 1.0 / rate)
    if btype == "low":
        fc = cutoff if not isinstance(cutoff, (tuple, list)) else cutoff[0]
        h = 1.0 / np.sqrt(1.0 + (freqs / max(fc, 1.0)) ** (2 * order))
    elif btype == "high":
        fc = cutoff if not isinstance(cutoff, (tuple, list)) else cutoff[0]
        h = 1.0 / np.sqrt(1.0 + (max(fc, 1.0) / np.maximum(freqs, 1e-3)) ** (2 * order))
    else:
        lo, hi = cutoff
        h = (1.0 / np.sqrt(1.0 + (lo / np.maximum(freqs, 1e-3)) ** (2 * order))) * (
            1.0 / np.sqrt(1.0 + (freqs / max(hi, 1.0)) ** (2 * order))
        )
    if x.ndim == 2:
        h = h[:, None]
    return np.fft.irfft(np.fft.rfft(x, axis=0) * h, n=n, axis=0)


def pad_to(x: np.ndarray, n: int) -> np.ndarray:
    if len(x) == n:
        return x
    if x.ndim == 1:
        return np.pad(x, (0, max(0, n - len(x))))[:n]
    return np.pad(x, ((0, max(0, n - len(x))), (0, 0)))[:n]


def mix(*parts: np.ndarray) -> np.ndarray:
    n = max(len(p) for p in parts)
    return sum(pad_to(p, n) for p in parts)


def seq(*parts: np.ndarray) -> np.ndarray:
    return np.concatenate(parts, axis=0)


def silence(dur: float, rate: int) -> np.ndarray:
    return np.zeros(samples(dur, rate))


def normalize(x: np.ndarray, peak: float = 0.9) -> np.ndarray:
    m = float(np.max(np.abs(x)))
    return x if m == 0 else x * (peak / m)


def fade_edges(x: np.ndarray, rate: int, ms: float = 3.0) -> np.ndarray:
    """No click at either end."""
    n = min(len(x) // 2, samples(ms / 1000, rate))
    if n <= 1:
        return x
    x = x.copy()
    ramp_in = np.linspace(0, 1, n)
    ramp_out = np.linspace(1, 0, n)
    if x.ndim == 2:
        ramp_in = ramp_in[:, None]
        ramp_out = ramp_out[:, None]
    x[:n] *= ramp_in
    x[len(x) - n :] *= ramp_out
    return x


def midi_hz(note: float) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def pan(mono: np.ndarray, pos: float = 0.0) -> np.ndarray:
    """Equal-power stereo pan: pos in [-1.0 (left), +1.0 (right)]."""
    if mono.ndim == 2:
        return mono
    angle = (np.clip(pos, -1.0, 1.0) + 1.0) * (np.pi * 0.25)
    return np.column_stack((mono * np.cos(angle), mono * np.sin(angle)))


def stereo_width(stereo: np.ndarray, width: float = 1.0) -> np.ndarray:
    """Adjust mid/side stereo width (1.0 = original, >1.0 = wider, 0.0 = mono)."""
    mid = 0.5 * (stereo[:, 0] + stereo[:, 1])
    side = 0.5 * (stereo[:, 0] - stereo[:, 1]) * width
    return np.column_stack((mid + side, mid - side))


def circular_reverb(
    stereo: np.ndarray,
    rate: int,
    decay_s: float = 1.6,
    predelay_s: float = 0.018,
    damp_hz: float = 4800.0,
    wet: float = 0.28,
    seed: int = 101,
) -> np.ndarray:
    """Seamless circular stereo algorithmic reverb (FFT convolution, wraps cleanly)."""
    n = stereo.shape[0]
    rng = np.random.default_rng(seed)
    ir_len = min(n, samples(min(decay_s * 3.0, 4.0), rate))
    t = np.arange(ir_len) / rate
    env = np.exp(-t / max(decay_s * 0.35, 0.05))
    # Build slightly decorrelated left/right diffused impulse responses
    ir = rng.standard_normal((ir_len, 2)) * env[:, None]
    # Add sparse early reflections for spatial realism
    for tap_s, g_l, g_r in (
        (0.013, 0.55, 0.35),
        (0.023, 0.30, 0.52),
        (0.037, 0.42, 0.28),
        (0.053, 0.25, 0.40),
    ):
        idx = samples(tap_s, rate)
        if idx < ir_len:
            ir[idx, 0] += g_l
            ir[idx, 1] += g_r
    ir = bq_filter(ir, rate, damp_hz, btype="low", order=2)
    ir = bq_filter(ir, rate, 120.0, btype="high", order=1)
    # Normalize IR energy so wet gain is predictable
    energy = np.sqrt(np.mean(np.sum(ir * ir, axis=0)))
    if energy > 0:
        ir /= energy
    # Pad IR to exact loop length n for circular FFT convolution
    ir_pad = np.zeros((n, 2), dtype=np.float64)
    ir_pad[:ir_len] = ir
    pre = samples(predelay_s, rate)
    if pre > 0:
        ir_pad = np.roll(ir_pad, pre, axis=0)
    # Cross-feed slight amount so mono-panned dry elements blossom across stereo
    src_l = stereo[:, 0] * 0.8 + stereo[:, 1] * 0.2
    src_r = stereo[:, 1] * 0.8 + stereo[:, 0] * 0.2
    wet_l = np.fft.irfft(np.fft.rfft(src_l) * np.fft.rfft(ir_pad[:, 0]), n=n)
    wet_r = np.fft.irfft(np.fft.rfft(src_r) * np.fft.rfft(ir_pad[:, 1]), n=n)
    return stereo + np.column_stack((wet_l, wet_r)) * wet


def ping_pong_echo(
    stereo: np.ndarray,
    rate: int,
    delay_s: float,
    feedback: float = 0.32,
    taps: int = 4,
    damp_hz: float = 3400.0,
) -> np.ndarray:
    """Circular stereo ping-pong delay (wraps seamlessly across loop boundary)."""
    d = samples(delay_s, rate)
    out = stereo.copy()
    cur = stereo.copy()
    for i in range(1, taps + 1):
        cur = bq_filter(cur, rate, damp_hz, btype="low", order=1)
        cur = cur[:, ::-1]  # swap L/R each tap for ping-pong movement
        out += np.roll(cur, i * d, axis=0) * (feedback**i)
    return out


def make_underwater_version(stereo: np.ndarray, rate: int) -> np.ndarray:
    """Warm, muffled Celeste/Ori-style low-pass underwater version (exact same length)."""
    # Deep 4th-order Butterworth low-pass at 420 Hz removes crisp highs
    lpf = bq_filter(stereo, rate, 420.0, btype="low", order=4)
    # Subtle resonant underwater warmth around 140 Hz
    warm = bq_filter(stereo, rate, (85.0, 240.0), btype="band", order=2) * 0.35
    # Gentle diffuse underwater wash so transients soften organically
    submerged = circular_reverb(lpf + warm, rate, decay_s=1.1, predelay_s=0.01, damp_hz=650.0, wet=0.22, seed=404)
    submerged = stereo_width(submerged, 0.72)
    # Keep level slightly lower than dry peak so crossfade feels cozy & immersive
    rms_dry = float(np.sqrt(np.mean(stereo * stereo))) + 1e-9
    rms_wet = float(np.sqrt(np.mean(submerged * submerged))) + 1e-9
    gain = min(1.8, (rms_dry * 0.88) / rms_wet)
    return np.clip(submerged * gain, -0.95, 0.95)


def seamless_loop_noise(x: np.ndarray, xfade_samples: int) -> np.ndarray:
    """Fold the tail into the start with equal-power crossfade for click-free looping."""
    n = len(x) - xfade_samples
    out = x[:n].copy()
    tail = x[n:]
    t = np.linspace(0.0, np.pi * 0.5, xfade_samples)
    fade_in = np.sin(t)
    fade_out = np.cos(t)
    if x.ndim == 2:
        fade_in = fade_in[:, None]
        fade_out = fade_out[:, None]
    out[:xfade_samples] = out[:xfade_samples] * fade_in + tail * fade_out
    return out


# --- Sound effects -------------------------------------------------------


def bubble(f0: float, tau: float, rise: float, rate: int = SFX_RATE) -> np.ndarray:
    """One bubble: a sine at f0 Hz that rises by `rise` per decay time `tau`."""
    n = samples(tau * 6, rate)
    t = np.arange(n) / rate
    f = f0 * (1 + rise * t / tau)
    x = np.sin(2 * np.pi * np.cumsum(f) / rate) * np.exp(-t / tau)
    a = samples(0.0006, rate)
    x[:a] *= np.linspace(0, 1, a)
    return x


def place(buf: np.ndarray, at: float, x: np.ndarray, gain: float = 1.0, rate: int = SFX_RATE) -> None:
    start = samples(at, rate) if at > 0 else 0
    end = min(len(buf), start + len(x))
    if end > start:
        buf[start:end] += x[: end - start] * gain


def bubble_cloud(rng, buf, start, dur, count, fmin, fmax, gain=1.0, cluster=2.0):
    for _ in range(count):
        at = start + dur * rng.random() ** cluster
        f0 = fmin * (fmax / fmin) ** rng.random()
        tau = rng.uniform(0.006, 0.02) * (900 / f0) ** 0.5
        amp = (fmin / f0) ** 0.4 * rng.uniform(0.4, 1.0)
        place(buf, at, bubble(f0, tau, rng.uniform(0.15, 0.5)), gain * amp)


def splash(rng) -> np.ndarray:
    R = SFX_RATE
    buf = np.zeros(samples(0.7, R))
    n = samples(0.12, R)
    slap = bandpass(rng.uniform(-1, 1, n), 3, 18) * decay(0.12, R, 0.022, attack=0.0008)
    body = bandpass(rng.uniform(-1, 1, n), 18, 110) * decay(0.12, R, 0.04, attack=0.002)
    place(buf, 0, slap, 0.45)
    place(buf, 0, body, 0.6)
    place(buf, 0.018, bubble(170, 0.05, 1.3), 0.9)
    place(buf, 0.05, bubble(260, 0.035, 1.0), 0.45)
    bubble_cloud(rng, buf, 0.03, 0.45, 34, 450, 2600, gain=0.35, cluster=2.2)
    m = samples(0.5, R)
    wash = lowpass(rng.uniform(-1, 1, m), 40) * gate(0.5, R, 0.06, 0.4) * decay(0.5, R, 0.18)
    place(buf, 0.04, wash, 0.5)
    return buf


def swim_stroke(rng) -> np.ndarray:
    R = SFX_RATE
    buf = np.zeros(samples(0.36, R))
    n = samples(0.24, R)
    swish = bandpass(rng.uniform(-1, 1, n), 12, 90) * gate(0.24, R, 0.07, 0.15)
    place(buf, 0, swish, 0.5)
    place(buf, 0.05, bubble(320, 0.028, 0.9), 0.35)
    bubble_cloud(rng, buf, 0.06, 0.22, 7, 700, 2200, gain=0.25, cluster=1.5)
    return buf


def spring_bounce(rng) -> np.ndarray:
    """Punchy metallic coil boing: crisp snap + upward FM pitch sweep + warm twang."""
    R = SFX_RATE
    dur = 0.28
    n = samples(dur, R)
    t = np.arange(n, dtype=float) / R
    # Quick spring release sweep (190 Hz -> 620 Hz) with subtle coil vibrato
    base_f = sweep(190.0, 620.0, dur, R, 0.45)
    vib = 1.0 + 0.055 * np.sin(2 * np.pi * 28.0 * t) * np.exp(-t / 0.14)
    f = base_f * vib
    body = osc("triangle", f, dur, R) * decay(dur, R, 0.085, attack=0.002)
    twang = osc("sine", f * 2.02, dur, R) * decay(dur, R, 0.055, attack=0.001)
    snap = bandpass(rng.uniform(-1, 1, samples(0.02, R)), 2, 12) * decay(0.02, R, 0.004, attack=0.0002)
    buf = np.zeros(n)
    place(buf, 0.0, body, 0.85)
    place(buf, 0.0, twang, 0.28)
    place(buf, 0.0, snap, 0.45)
    return lowpass(buf, 2)


def crumble(rng) -> np.ndarray:
    R = SFX_RATE
    buf = np.zeros(samples(0.65, R))
    snap = bandpass(rng.uniform(-1, 1, samples(0.03, R)), 2, 10) * decay(0.03, R, 0.005, attack=0.0002)
    ping = osc("sine", 2300, 0.03, R) * decay(0.03, R, 0.007)
    place(buf, 0, snap, 0.8)
    place(buf, 0, ping, 0.15)
    thump = osc("sine", sweep(95, 50, 0.15, R, 0.5), 0.15, R) * decay(0.15, R, 0.045)
    place(buf, 0.004, thump, 0.75)
    for _ in range(140):
        at = 0.01 + 0.5 * rng.random() ** 1.7
        dur = rng.uniform(0.002, 0.007)
        grain = rng.uniform(-1, 1, samples(dur, R)) * np.hanning(samples(dur, R))
        grain = bandpass(grain, 2, 14) if rng.random() < 0.6 else lowpass(grain, 6)
        place(buf, at, grain, np.exp(-at / 0.16) * rng.uniform(0.25, 0.8))
    for _ in range(6):
        at = rng.uniform(0.06, 0.4)
        f0 = rng.uniform(140, 320)
        chunk = osc("sine", f0, 0.05, R) * decay(0.05, R, 0.012)
        chunk += bandpass(rng.uniform(-1, 1, samples(0.05, R)), 6, 30) * decay(0.05, R, 0.008)
        place(buf, at, chunk, 0.35 * np.exp(-at / 0.3))
    return buf


def _swept_bandpass_noise(
    rng: np.random.Generator,
    dur: float,
    f_start: float,
    f_peak: float,
    f_end: float,
    peak_pos: float = 0.25,
    q_width: float = 0.55,
    rate: int = SFX_RATE,
) -> np.ndarray:
    """Smooth time-varying stereo wind-whoosh via crossfaded resonant filter bands."""
    n = samples(dur, rate)
    t = np.linspace(0.0, 1.0, n)
    bands = [
        (260.0, 620.0),
        (550.0, 1300.0),
        (1150.0, 2600.0),
        (2300.0, 5200.0),
        (4500.0, 10500.0),
    ]
    centers = np.array([np.sqrt(lo * hi) for lo, hi in bands])
    up = t <= peak_pos
    traj = np.empty(n)
    traj[up] = f_start * (f_peak / f_start) ** (t[up] / max(peak_pos, 1e-4))
    traj[~up] = f_peak * (f_end / f_peak) ** ((t[~up] - peak_pos) / max(1.0 - peak_pos, 1e-4))
    log_traj = np.log2(traj)
    log_centers = np.log2(centers)

    raw = rng.standard_normal((n, 2))
    out = np.zeros((n, 2), dtype=np.float64)
    for (lo, hi), lc in zip(bands, log_centers):
        filtered = bq_filter(raw, rate, (lo, hi), btype="band", order=2)
        w = np.exp(-0.5 * ((log_traj - lc) / q_width) ** 2)
        out += filtered * w[:, None]
    return out


def dash_katana_wind(rng: np.random.Generator) -> np.ndarray:
    """Signature Ninja Dash ('Kaze / Katana-Wind'): tight air kick-off, fast
    Doppler wind-blade slice, subtle steel glint, and silk scarf flutter."""
    R = SFX_RATE
    dur = 0.27
    n = samples(dur, R)
    buf = np.zeros((n, 2), dtype=np.float64)

    def place_st(at: float, x: np.ndarray, gain: float = 1.0) -> None:
        start = samples(at, R) if at > 0 else 0
        st = pan(x, 0.0) if x.ndim == 1 else x
        end = min(len(buf), start + len(st))
        if end > start:
            buf[start:end] += st[: end - start] * gain

    # 1. Tight air-displacement kick-off (centered punch)
    kick_d = 0.065
    punch = osc("sine", sweep(190, 48, kick_d, R, 0.35), kick_d, R) * decay(kick_d, R, 0.022, attack=0.001)
    place_st(0.0, punch, 0.85)

    # 2. Fast Doppler wind-blade slice (wide stereo air)
    whoosh = _swept_bandpass_noise(rng, dur, f_start=700.0, f_peak=4600.0, f_end=480.0, peak_pos=0.14, q_width=0.62)
    whoosh *= (gate(dur, R, 0.004, 0.14) * decay(dur, R, 0.082, attack=0.003))[:, None]
    place_st(0.0, whoosh, 1.35)

    # 3. Delicate steel-blade glint right on the leading edge
    g_d = 0.075
    f1 = sweep(3400.0, 2150.0, g_d, R, 0.6)
    glint = (osc("sine", f1, g_d, R) * 0.55 + osc("sine", f1 * 1.498, g_d, R) * 0.35) * decay(
        g_d, R, 0.020, attack=0.0015
    )
    place_st(0.004, pan(glint, 0.15) + pan(glint * 0.7, -0.15), 0.20)

    # 4. Crisp ninja-scarf / cloth whip snap
    cloth_d = 0.12
    cloth = bq_filter(rng.standard_normal((samples(cloth_d, R), 2)), R, (1600.0, 6200.0), btype="band", order=2)
    t_c = np.linspace(0, 1, len(cloth))
    flutter = 0.65 + 0.35 * np.sin(2 * np.pi * 4.5 * t_c)
    cloth *= (decay(cloth_d, R, 0.042, attack=0.012) * flutter)[:, None]
    place_st(0.022, cloth, 0.42)

    return np.tanh(buf * 1.15)


# --- New micro-feedback SFX ----------------------------------------------


def step_grass(rng) -> np.ndarray:
    """Soft ninja footstep on grass: muted earth pat + delicate leaf/blade rustle."""
    R = SFX_RATE
    dur = 0.095
    n = samples(dur, R)
    # Soft cushioned low thump
    thump = osc("sine", sweep(130, 62, 0.06, R, 0.6), 0.06, R) * decay(0.06, R, 0.018, attack=0.003)
    # Brushed grass blades (mid-high filtered noise)
    raw = rng.standard_normal(n)
    rustle = bq_filter(raw, R, (1600.0, 5200.0), btype="band", order=2) * decay(dur, R, 0.024, attack=0.004)
    # Tiny secondary scuff
    scuff = bq_filter(rng.standard_normal(samples(0.05, R)), R, (900.0, 2600.0), btype="band", order=2)
    scuff *= decay(0.05, R, 0.014, attack=0.003)
    buf = np.zeros(n)
    place(buf, 0.0, thump, 0.55)
    place(buf, 0.003, rustle, 0.52)
    place(buf, 0.018, scuff, 0.28)
    return buf


def step_stone(rng) -> np.ndarray:
    """Crisp, light ninja tabi tap on stone: tight woody-mineral click + tiny grit."""
    R = SFX_RATE
    dur = 0.075
    n = samples(dur, R)
    # Tight resonant mineral tap
    tap_hi = osc("sine", sweep(1450, 680, 0.022, R, 0.5), 0.022, R) * decay(0.022, R, 0.005, attack=0.0005)
    tap_lo = osc("sine", sweep(260, 110, 0.045, R, 0.5), 0.045, R) * decay(0.045, R, 0.012, attack=0.001)
    # Crisp transient click + fine pebble grit
    click = bq_filter(rng.standard_normal(samples(0.018, R)), R, (1800.0, 6200.0), btype="band", order=2)
    click *= decay(0.018, R, 0.004, attack=0.0003)
    grit = bq_filter(rng.standard_normal(samples(0.04, R)), R, (2400.0, 7500.0), btype="band", order=2)
    grit *= decay(0.04, R, 0.010, attack=0.002)
    buf = np.zeros(n)
    place(buf, 0.0, tap_lo, 0.60)
    place(buf, 0.0, tap_hi, 0.25)
    place(buf, 0.0, click, 0.55)
    place(buf, 0.008, grit, 0.22)
    return buf


def step_sand(rng) -> np.ndarray:
    """Soft granular crunch on dry sand: micro-grain burst + cushioned pad."""
    R = SFX_RATE
    dur = 0.115
    n = samples(dur, R)
    buf = np.zeros(n)
    # Soft damped pad
    pad = osc("sine", sweep(110, 58, 0.055, R, 0.7), 0.055, R) * decay(0.055, R, 0.018, attack=0.004)
    place(buf, 0.0, pad, 0.35)
    # Granular sand hiss
    hiss = bq_filter(rng.standard_normal(n), R, (2000.0, 7800.0), btype="band", order=2)
    hiss *= gate(dur, R, 0.008, 0.065) * decay(dur, R, 0.036, attack=0.006)
    place(buf, 0.0, hiss, 0.65)
    # Individual sand grains crunching under sole
    for _ in range(36):
        at = 0.004 + 0.065 * (rng.random() ** 1.4)
        gd = rng.uniform(0.0015, 0.0045)
        gn = samples(gd, R)
        grain = rng.standard_normal(gn) * np.hanning(gn)
        grain = bq_filter(grain, R, (2800.0, 9000.0), btype="band", order=1)
        place(buf, at, grain, rng.uniform(0.15, 0.45) * np.exp(-at / 0.04))
    return buf


def wall_slide_loop(rng) -> np.ndarray:
    """Seamless loopable rock-wall slide friction scrape (~0.85s)."""
    R = SFX_RATE
    loop_dur = 0.85
    xfade_dur = 0.12
    total_n = samples(loop_dur + xfade_dur, R)
    t = np.arange(total_n) / R
    # Subtle natural pressure/texture modulation
    mod = 0.78 + 0.22 * np.sin(2 * np.pi * (2.0 / loop_dur) * t + 0.4)
    mod *= 0.88 + 0.12 * np.sin(2 * np.pi * (5.0 / loop_dur) * t + 1.9)
    raw = rng.standard_normal(total_n)
    scrape_mid = bq_filter(raw, R, (520.0, 2100.0), btype="band", order=2) * 0.65
    scrape_hi = bq_filter(rng.standard_normal(total_n), R, (2400.0, 6200.0), btype="band", order=2) * 0.40
    # Soft stony low friction rumble
    rumble = bq_filter(rng.standard_normal(total_n), R, (130.0, 380.0), btype="band", order=2) * 0.35
    x = (scrape_mid + scrape_hi + rumble) * mod
    # Add occasional tiny stone grit ticks along the wall
    for _ in range(55):
        at = rng.uniform(0.01, loop_dur + xfade_dur - 0.02)
        gd = rng.uniform(0.002, 0.006)
        gn = samples(gd, R)
        g = bq_filter(rng.standard_normal(gn) * np.hanning(gn), R, (1400.0, 5200.0), btype="band", order=1)
        place(x, at, g, rng.uniform(0.12, 0.32))
    return seamless_loop_noise(x, samples(xfade_dur, R))


def enemy_telegraph(rng) -> np.ndarray:
    """Short, crisp acoustic 'glint / charge' warning (~150 ms) before enemy shot."""
    R = SFX_RATE
    dur = 0.155
    # Mechanical lock-on click at start
    click = bq_filter(rng.standard_normal(samples(0.012, R)), R, (2200.0, 7500.0), btype="band", order=2)
    click *= decay(0.012, R, 0.003, attack=0.0003)
    # Rising crystalline metallic glint (two harmonically sweet rising sines)
    f1 = sweep(1180.0, 1760.0, dur, R, 1.4)
    f2 = f1 * 1.502  # bright fifth shimmer
    f3 = f1 * 2.0
    env = gate(dur, R, 0.012, 0.045) * (0.45 + 0.55 * np.linspace(0, 1, samples(dur, R)) ** 0.7)
    glint = (
        osc("sine", f1, dur, R) * 0.55
        + osc("sine", f2, dur, R) * 0.32
        + osc("sine", f3, dur, R) * 0.16 * decay(dur, R, 0.07)
    ) * env
    # Subtle final bright ping right at peak
    ping = osc("sine", 2349.3, 0.055, R) * decay(0.055, R, 0.018, attack=0.001)
    buf = np.zeros(samples(dur + 0.03, R))
    place(buf, 0.0, click, 0.42)
    place(buf, 0.004, glint, 0.85)
    place(buf, 0.105, ping, 0.38)
    return buf


def enemy_hop(rng) -> np.ndarray:
    """A frog's hop (~130 ms): a soft rubbery 'bwup' rising as it leaves the
    ground, a damp pat of its feet, and a little grit, quieter than the player."""
    R = SFX_RATE
    dur = 0.13
    n = samples(dur, R)
    t = np.arange(samples(0.09, R), dtype=float) / R
    f = sweep(150.0, 330.0, 0.09, R, 0.7) * (1.0 + 0.04 * np.sin(2 * np.pi * 34.0 * t))
    bwup = (osc("sine", f, 0.09, R) + 0.25 * osc("triangle", f * 2.0, 0.09, R)) * decay(0.09, R, 0.035, attack=0.006)
    pat = osc("sine", sweep(120, 60, 0.05, R, 0.6), 0.05, R) * decay(0.05, R, 0.014, attack=0.002)
    grit = bq_filter(rng.standard_normal(samples(0.04, R)), R, (900.0, 3200.0), btype="band", order=2)
    grit *= decay(0.04, R, 0.009, attack=0.002)
    buf = np.zeros(n)
    place(buf, 0.0, pat, 0.5)
    place(buf, 0.002, grit, 0.22)
    place(buf, 0.012, bwup, 0.8)
    return lowpass(buf, 2)


def boss_sfx() -> dict[str, np.ndarray]:
    """The boss fight (scripts/boss.py): the oni's voice and club, the hall's gate."""
    R = SFX_RATE

    def noise(rng, dur):
        return rng.uniform(-1, 1, samples(dur, R))

    def growl(rng, dur, high, low, curve=0.7):
        """A throat: a detuned saw-like pair, roughened by a fast flutter, with breath over it."""
        t = np.arange(samples(dur, R)) / R
        flutter = 1 + 0.10 * np.sin(2 * np.pi * 27 * t) + 0.05 * np.sin(2 * np.pi * 41 * t)
        f = sweep(high, low, dur, R, curve) * flutter
        voice = osc("square", f, dur, R, 0.35) * 0.5 + osc("triangle", f * 0.503, dur, R) * 0.8
        voice *= 0.72 + 0.28 * np.sign(np.sin(2 * np.pi * 33 * t))
        return lowpass(voice, 7) + lowpass(noise(rng, dur), 11) * 0.35

    out: dict[str, np.ndarray] = {}

    d = 1.0
    out["boss_roar"] = growl(np.random.default_rng(61), d, 210, 72) * gate(d, R, 0.05, 0.55)

    # The club or his whole weight on stone: a deep thump, a crack, falling grit
    rng = np.random.default_rng(62)
    thump = osc("sine", sweep(120, 34, 0.42, R, 0.5), 0.42, R) * decay(0.42, R, 0.13)
    crack = lowpass(noise(rng, 0.12), 3) * decay(0.12, R, 0.022)
    grit = lowpass(noise(rng, 0.45), 14) * decay(0.45, R, 0.12)
    out["boss_slam"] = mix(thump * 1.1, crack * 0.6, grit * 0.45)

    d = 0.42
    out["boss_charge"] = growl(np.random.default_rng(63), d, 120, 190, 1.0) * gate(d, R, 0.03, 0.2)

    # A blow that glances off: struck iron
    d = 0.32
    ring = sum(g * osc("sine", f, d, R) for f, g in ((1180, 0.5), (1873, 0.35), (2710, 0.22), (3960, 0.12)))
    out["boss_guard"] = mix(ring * decay(d, R, 0.07), lowpass(noise(np.random.default_rng(64), 0.03), 3) * 0.4)

    # A hit that counts: a crunch and a yelp
    rng = np.random.default_rng(65)
    punch = osc("square", sweep(300, 60, 0.14, R, 0.4), 0.14, R) * decay(0.14, R, 0.05)
    crunch = lowpass(noise(rng, 0.16), 4) * decay(0.16, R, 0.04)
    yelp = growl(rng, 0.38, 330, 130, 0.5) * gate(0.38, R, 0.02, 0.24)
    out["boss_hurt"] = mix(lowpass(punch, 4), crunch * 0.6, seq(silence(0.05, R), yelp * 0.8))

    # The end: a long falling roar over three blows
    rng = np.random.default_rng(66)
    fall = growl(rng, 1.5, 260, 40, 0.6) * gate(1.5, R, 0.02, 0.9)
    blows = [seq(silence(at, R), thump * g) for at, g in ((0.0, 1.0), (0.45, 0.8), (0.85, 1.1))]
    out["boss_defeat"] = mix(fall * 0.8, *blows)

    # The gate: rattling chain, then wood and iron on stone
    rng = np.random.default_rng(67)
    links = [seq(silence(0.028 * k, R), lowpass(noise(rng, 0.02), 2) * decay(0.02, R, 0.006)) for k in range(8)]
    bang = osc("triangle", sweep(170, 60, 0.25, R, 0.5), 0.25, R) * decay(0.25, R, 0.07)
    iron = osc("sine", 740, 0.3, R) * decay(0.3, R, 0.05) * 0.25
    out["gate"] = mix(*(x * 0.35 for x in links), seq(silence(0.23, R), mix(bang, iron)))

    # A taiko: the skin drops in pitch, the stick clicks, the barrel hums on
    rng = np.random.default_rng(68)
    d = 0.75
    skin = osc("sine", sweep(132, 66, d, R, 0.22), d, R) * decay(d, R, 0.17)
    hum = osc("sine", 99, d, R) * decay(d, R, 0.09) * 0.35
    stick = lowpass(noise(rng, 0.04), 3) * decay(0.04, R, 0.008)
    out["taiko"] = mix(skin * 1.1, hum, stick * 0.5)

    # A temple bell: partials that are no harmonics, each beating with a twin
    d = 2.4
    parts = ((220, 0.5, 0.9), (331, 0.42, 0.7), (467, 0.3, 0.5), (741, 0.2, 0.28), (1103, 0.1, 0.16))
    ring = sum(
        g * (osc("sine", f, d, R) + 0.8 * osc("sine", f * 1.004, d, R)) * decay(d, R, tau, attack=0.004)
        for f, g, tau in parts
    )
    out["bell"] = fade_edges(ring + pad_to(lowpass(noise(np.random.default_rng(69), 0.03), 5) * 0.3, len(ring)), R, 40)

    # Ghost fire shoots up: a breath of air with a hollow whistle in it
    rng = np.random.default_rng(70)
    d = 0.6
    air = highpass(lowpass(noise(rng, d), 9), 60) * gate(d, R, 0.03, 0.45)
    whistle = osc("sine", sweep(240, 620, d, R, 0.5), d, R) * gate(d, R, 0.05, 0.4)
    out["ghost_fire"] = mix(air * 1.4, whistle * 0.22)

    # A blade: a hiss that rises and is cut off by its own ring
    rng = np.random.default_rng(71)
    d = 0.34
    hiss = highpass(noise(rng, 0.16), 5) * np.linspace(0, 1, samples(0.16, R)) ** 2
    ring = sum(g * osc("sine", f, d, R) for f, g in ((2960, 0.4), (4430, 0.28), (5870, 0.16))) * decay(d, R, 0.08)
    out["blade"] = mix(hiss * 0.7, seq(silence(0.09, R), ring))

    # A puff of smoke, and wood that falls on wood
    rng = np.random.default_rng(72)
    puff = lowpass(noise(rng, 0.3), 12) * decay(0.3, R, 0.07, attack=0.01)
    knock = osc("triangle", sweep(520, 400, 0.09, R), 0.09, R) * decay(0.09, R, 0.02)
    out["smoke"] = mix(puff * 1.2, seq(silence(0.07, R), knock * 0.6), seq(silence(0.3, R), knock * 0.35))
    return out


def make_sfx(rng: np.random.Generator) -> dict[str, np.ndarray]:
    R = SFX_RATE

    def noise(dur):
        return rng.uniform(-1, 1, samples(dur, R))

    out: dict[str, np.ndarray] = {}

    # Feet on the ground: a low thump and a puff of grit
    thump = osc("sine", sweep(170, 55, 0.11, R, 0.6), 0.11, R) * decay(0.11, R, 0.04)
    grit = lowpass(noise(0.07), 9) * decay(0.07, R, 0.018)
    out["land"] = mix(thump, grit * 0.5)

    # Kick off a wall: a low, soft push and a scuff of the sole
    push = osc("triangle", sweep(150, 290, 0.08, R, 0.6), 0.08, R) * decay(0.08, R, 0.032)
    scuff = lowpass(noise(0.05), 16) * decay(0.05, R, 0.015)
    out["wall_jump"] = mix(push * 0.8, scuff * 0.35)

    # Second jump in the air: a rising flutter
    f = sweep(520, 1040, 0.15, R, 0.8) * (1 + 0.04 * np.sin(2 * np.pi * 38 * np.arange(samples(0.15, R)) / R))
    flutter = osc("square", f, 0.15, R, 0.5) * decay(0.15, R, 0.07)
    air = lowpass(noise(0.15), 14) * gate(0.15, R, 0.02, 0.1)
    out["double_jump"] = mix(lowpass(flutter, 6) * 0.5, air * 0.25)

    # Water
    out["swim"] = swim_stroke(np.random.default_rng(21))
    out["splash"] = splash(np.random.default_rng(22))

    # Landing on an enemy: a pop and a springy bounce
    pop = osc("square", sweep(240, 90, 0.07, R, 0.5), 0.07, R) * decay(0.07, R, 0.03)
    boing = osc("triangle", sweep(300, 620, 0.12, R, 0.6), 0.12, R) * decay(0.12, R, 0.06)
    out["stomp"] = mix(lowpass(pop, 4) * 0.8, seq(silence(0.03, R), boing * 0.6))

    # Coin: crisp mellow two-note ping
    def ping(note, dur, tau):
        f_note = midi_hz(note)
        tone = osc("triangle", f_note, dur, R) + 0.22 * osc("sine", f_note * 2, dur, R) * decay(dur, R, tau / 2)
        return tone * decay(dur, R, tau)

    n1 = ping(76, 0.05, 0.04) * gate(0.05, R, 0.002, 0.008)
    n2 = ping(81, 0.22, 0.07)
    out["coin"] = seq(n1, n2)

    # Heart: a quick major arpeggio up
    notes = [72, 76, 79, 84]
    arp = [osc("triangle", midi_hz(m), 0.07, R) * gate(0.07, R, 0.003, 0.01) for m in notes[:-1]]
    last = osc("triangle", midi_hz(notes[-1]), 0.3, R) * decay(0.3, R, 0.12)
    out["heart"] = seq(*arp, last)

    # Checkpoint: a two-note bell
    def bell(note, dur):
        f_note = midi_hz(note)
        tone = osc("sine", f_note, dur, R) + 0.45 * osc("sine", f_note * 2.76, dur, R) * decay(dur, R, 0.08)
        return tone * decay(dur, R, dur / 3.5)

    out["checkpoint"] = mix(bell(79, 0.9), seq(silence(0.13, R), bell(86, 0.9)))

    # Death: a falling, wobbling slide and a crunch
    d = 0.65
    wob = 1 + 0.06 * np.sin(2 * np.pi * 9 * np.arange(samples(d, R)) / R)
    slide = osc("square", sweep(620, 70, d, R, 0.7) * wob, d, R, 0.5) * gate(d, R, 0.005, 0.2)
    crunch = lowpass(noise(0.18), 4) * decay(0.18, R, 0.05)
    out["death"] = mix(lowpass(slide, 7) * 0.55, crunch * 0.5)

    # Level clear: an arpeggio up into a held chord
    up = [72, 76, 79, 84, 88]
    steps = [
        (osc("square", midi_hz(m), 0.085, R, 0.25) * 0.5 + osc("triangle", midi_hz(m), 0.085, R) * 0.5)
        * gate(0.085, R, 0.003, 0.012)
        for m in up
    ]
    chord = sum(
        osc("square", midi_hz(m), 0.9, R, 0.25) * 0.25 + osc("triangle", midi_hz(m), 0.9, R) * 0.35
        for m in (84, 88, 91)
    ) * decay(0.9, R, 0.35)
    out["level_clear"] = lowpass(seq(*steps, chord), 4)

    # Menus: subtle crisp UI feedback
    out["menu_move"] = osc("square", 1250, 0.03, R, 0.5) * decay(0.03, R, 0.01)
    out["menu_select"] = lowpass(
        seq(
            osc("square", midi_hz(76), 0.05, R, 0.5) * gate(0.05, R, 0.002, 0.005),
            osc("square", midi_hz(83), 0.11, R, 0.5) * decay(0.11, R, 0.04),
        ),
        3,
    )
    out["menu_back"] = lowpass(
        seq(
            osc("square", midi_hz(76), 0.05, R, 0.5) * gate(0.05, R, 0.002, 0.005),
            osc("square", midi_hz(69), 0.1, R, 0.5) * decay(0.1, R, 0.035),
        ),
        3,
    )

    # Running out of air: two short warning beeps
    beep = osc("square", 880, 0.07, R, 0.5) * gate(0.07, R, 0.003, 0.02)
    out["breath_low"] = lowpass(seq(beep, silence(0.06, R), beep), 3)

    out["crumble"] = crumble(np.random.default_rng(23))
    out["spring"] = spring_bounce(np.random.default_rng(24))
    out["dash"] = dash_katana_wind(np.random.default_rng(101))

    # Micro-feedback SFX (own seeds so tuning never perturbs others)
    out["step_grass"] = step_grass(np.random.default_rng(31))
    out["step_stone"] = step_stone(np.random.default_rng(32))
    out["step_sand"] = step_sand(np.random.default_rng(33))
    out["enemy_telegraph"] = enemy_telegraph(np.random.default_rng(35))
    out["enemy_hop"] = enemy_hop(np.random.default_rng(36))

    out.update(boss_sfx())

    result = {name: fade_edges(normalize(x), R) for name, x in out.items()}
    # wall_slide is a seamless loop — do NOT fade its edges!
    result["wall_slide"] = normalize(wall_slide_loop(np.random.default_rng(34)), 0.85)
    return result


# --- World & Underwater Ambiences (44.1 kHz stereo OGG loops) ------------


def _stereo_pink(rng: np.random.Generator, n: int) -> np.ndarray:
    """1/f-like soft pink noise in stereo."""
    white = rng.standard_normal((n, 2))
    freqs = np.fft.rfftfreq(n, 1.0 / MUSIC_RATE)
    tilt = 1.0 / np.maximum(freqs, 18.0) ** 0.52
    tilt[0] = 0.0
    pink = np.fft.irfft(np.fft.rfft(white, axis=0) * tilt[:, None], n=n, axis=0)
    return normalize(pink, 1.0)


def ambience_sky(rng: np.random.Generator) -> np.ndarray:
    """High-altitude sky wind: airy stereo breeze with gentle sweeping gusts."""
    R = MUSIC_RATE
    dur, xf = 14.0, 2.0
    n = samples(dur + xf, R)
    t = np.arange(n) / R
    pink = _stereo_pink(rng, n)
    # Slow gust envelopes offset between left and right for sweeping spatial feel
    gust_l = 0.55 + 0.30 * np.sin(2 * np.pi * t / 7.0) + 0.15 * np.sin(2 * np.pi * t / 3.5 + 1.1)
    gust_r = 0.55 + 0.30 * np.sin(2 * np.pi * t / 7.0 + 1.3) + 0.15 * np.sin(2 * np.pi * t / 3.5 + 2.6)
    breeze = bq_filter(pink, R, (240.0, 1450.0), btype="band", order=2)
    breeze[:, 0] *= gust_l
    breeze[:, 1] *= gust_r
    # High wispy altitude air
    whistle = bq_filter(_stereo_pink(rng, n), R, (720.0, 1950.0), btype="band", order=3) * 0.25
    whistle[:, 0] *= 0.4 + 0.6 * np.clip(np.sin(2 * np.pi * t / 14.0 + 0.4), 0, 1)
    whistle[:, 1] *= 0.4 + 0.6 * np.clip(np.sin(2 * np.pi * t / 14.0 + 2.2), 0, 1)
    # Warm soft air bed
    bed = bq_filter(_stereo_pink(rng, n), R, 260.0, btype="low", order=2) * 0.25
    out = seamless_loop_noise(breeze * 0.65 + whistle + bed, samples(xf, R))
    return normalize(out, 0.55)


def ambience_cave(rng: np.random.Generator) -> np.ndarray:
    """Subterranean cavern: deep hollow room tone + echoing stereo water drips."""
    R = MUSIC_RATE
    dur, xf = 16.0, 2.0
    n = samples(dur + xf, R)
    t = np.arange(n) / R
    # Subtle resonant cavern air
    air = bq_filter(_stereo_pink(rng, n), R, (45.0, 260.0), btype="band", order=2) * 0.45
    breath = 0.8 + 0.2 * np.sin(2 * np.pi * t / 8.0)
    air *= breath[:, None]
    out = seamless_loop_noise(air, samples(xf, R))
    # Place echoing water droplets around the cavern in stereo
    drips = np.zeros_like(out)
    drip_times = [0.7, 2.3, 3.1, 4.9, 6.4, 7.8, 9.2, 10.6, 11.4, 13.1, 14.7]
    for at in drip_times:
        f0 = rng.uniform(750.0, 1850.0)
        d_snd = bubble(f0, rng.uniform(0.014, 0.028), rng.uniform(0.55, 0.95), R)
        pan_pos = rng.uniform(-0.85, 0.85)
        gain = rng.uniform(0.22, 0.58)
        st = pan(d_snd, pan_pos) * gain
        start = samples(at, R)
        end = min(len(drips), start + len(st))
        drips[start:end] += st[: end - start]
    drips = circular_reverb(drips, R, decay_s=2.4, predelay_s=0.025, damp_hz=3200.0, wet=0.65, seed=202)
    return normalize(out * 0.55 + drips * 0.75, 0.60)


def ambience_desert(rng: np.random.Generator) -> np.ndarray:
    """Dry desert wind: warm howling low-mid gusts + fine blowing sand hiss."""
    R = MUSIC_RATE
    dur, xf = 14.0, 2.0
    n = samples(dur + xf, R)
    t = np.arange(n) / R
    # Sweeping warm wind
    wind = bq_filter(_stereo_pink(rng, n), R, (180.0, 950.0), btype="band", order=2)
    g_l = 0.5 + 0.35 * np.sin(2 * np.pi * t / 7.0) + 0.15 * np.sin(2 * np.pi * t / 2.8)
    g_r = 0.5 + 0.35 * np.sin(2 * np.pi * t / 7.0 + 0.9) + 0.15 * np.sin(2 * np.pi * t / 2.8 + 1.5)
    wind[:, 0] *= g_l
    wind[:, 1] *= g_r
    # Fine dry sand grains blowing across dunes
    sand = bq_filter(rng.standard_normal((n, 2)), R, (2600.0, 6800.0), btype="band", order=2) * 0.18
    sand[:, 0] *= np.clip(g_l**1.4, 0.1, 1.0)
    sand[:, 1] *= np.clip(g_r**1.4, 0.1, 1.0)
    # Soft whistling desert resonance
    howl = bq_filter(_stereo_pink(rng, n), R, (480.0, 740.0), btype="band", order=3) * 0.35
    howl *= (0.4 + 0.6 * np.sin(2 * np.pi * t / 14.0 + 0.5) ** 2)[:, None]
    out = seamless_loop_noise(wind * 0.65 + sand + howl, samples(xf, R))
    return normalize(out, 0.55)


def ambience_mars(rng: np.random.Generator) -> np.ndarray:
    """Thin alien Martian wind + eerie low resonant mineral/tectonic hum."""
    R = MUSIC_RATE
    dur, xf = 16.0, 2.0
    n = samples(dur + xf, R)
    t = np.arange(n) / R
    # Thin dusty wind
    wind = bq_filter(_stereo_pink(rng, n), R, (320.0, 1800.0), btype="band", order=2) * 0.45
    gust = 0.55 + 0.45 * np.sin(2 * np.pi * t / 8.0)
    wind[:, 0] *= gust
    wind[:, 1] *= 0.55 + 0.45 * np.sin(2 * np.pi * t / 8.0 + 1.6)
    # Subtle tectonic / alien crystalline drone (A1 + E2 + shimmering detune)
    f0 = 55.0
    hum_l = 0.30 * np.sin(2 * np.pi * f0 * t) + 0.16 * np.sin(2 * np.pi * (f0 * 1.501) * t + 0.5)
    hum_r = 0.30 * np.sin(2 * np.pi * (f0 * 1.003) * t + 0.3) + 0.16 * np.sin(2 * np.pi * (f0 * 1.498) * t)
    hum_env = 0.72 + 0.28 * np.sin(2 * np.pi * t / 16.0)
    hum = np.column_stack((hum_l, hum_r)) * hum_env[:, None] * 0.45
    out = seamless_loop_noise(wind + hum, samples(xf, R))
    return normalize(out, 0.52)


def ambience_lagoon(rng: np.random.Generator) -> np.ndarray:
    """Coastal lagoon: gentle rhythmic surf waves + warm sea breeze."""
    R = MUSIC_RATE
    dur, xf = 16.0, 2.0
    n = samples(dur + xf, R)
    t = np.arange(n) / R
    # Two overlapping wave cycles (period 8s and 5.33s) rolling across stereo
    wave_l = 0.25 + 0.75 * (0.5 + 0.5 * np.sin(2 * np.pi * t / 8.0)) ** 2.0
    wave_r = 0.25 + 0.75 * (0.5 + 0.5 * np.sin(2 * np.pi * t / 8.0 - 0.55)) ** 2.0
    surf_body = bq_filter(_stereo_pink(rng, n), R, (120.0, 900.0), btype="band", order=2)
    surf_foam = bq_filter(rng.standard_normal((n, 2)), R, (1400.0, 4600.0), btype="band", order=2) * 0.22
    surf = surf_body * 0.7 + surf_foam
    surf[:, 0] *= wave_l
    surf[:, 1] *= wave_r
    breeze = bq_filter(_stereo_pink(rng, n), R, (300.0, 1200.0), btype="band", order=2) * 0.18
    out = seamless_loop_noise(surf + breeze, samples(xf, R))
    return normalize(out, 0.55)


def ambience_deep(rng: np.random.Generator) -> np.ndarray:
    """Deep sea trench: abyssal pressure drone, slow sub-currents, distant bubbles."""
    R = MUSIC_RATE
    dur, xf = 16.0, 2.0
    n = samples(dur + xf, R)
    t = np.arange(n) / R
    # Deep resonant ocean pressure rumble
    rumble = bq_filter(_stereo_pink(rng, n), R, (32.0, 165.0), btype="band", order=2) * 0.85
    swell = 0.72 + 0.28 * np.sin(2 * np.pi * t / 8.0)
    rumble[:, 0] *= swell
    rumble[:, 1] *= 0.72 + 0.28 * np.sin(2 * np.pi * t / 8.0 + 1.2)
    # Slow distant abyssal tone (deep whale/trench resonance)
    f_tone = 73.42 * (1.0 + 0.015 * np.sin(2 * np.pi * t / 16.0))
    phase = 2 * np.pi * np.cumsum(f_tone) / R
    drone = np.column_stack((np.sin(phase), np.sin(phase * 1.002 + 0.8))) * 0.18
    out = seamless_loop_noise(rumble + drone, samples(xf, R))
    # Occasional muted deep bubbles
    bubs = np.zeros_like(out)
    for at in (1.5, 4.2, 6.9, 9.8, 12.1, 14.3):
        b = bq_filter(bubble(rng.uniform(180, 420), rng.uniform(0.03, 0.06), 0.7, R), R, 750.0, btype="low", order=2)
        st = pan(b, rng.uniform(-0.7, 0.7)) * rng.uniform(0.18, 0.35)
        start = samples(at, R)
        end = min(len(bubs), start + len(st))
        bubs[start:end] += st[: end - start]
    return normalize(out + bubs, 0.58)


def ambience_underwater(rng: np.random.Generator) -> np.ndarray:
    """Submerged underwater ambience: warm muffled liquid rush + close rising bubbles."""
    R = MUSIC_RATE
    dur, xf = 12.0, 2.0
    n = samples(dur + xf, R)
    t = np.arange(n) / R
    # Warm submerged pressure & muffled current rush
    sub = bq_filter(_stereo_pink(rng, n), R, (40.0, 260.0), btype="band", order=3) * 0.80
    flow = bq_filter(_stereo_pink(rng, n), R, (180.0, 540.0), btype="band", order=3) * 0.38
    swirl_l = 0.65 + 0.35 * np.sin(2 * np.pi * t / 6.0)
    swirl_r = 0.65 + 0.35 * np.sin(2 * np.pi * t / 6.0 + 1.8)
    flow[:, 0] *= swirl_l
    flow[:, 1] *= swirl_r
    out = seamless_loop_noise(sub + flow, samples(xf, R))
    # Gentle floating underwater bubbles
    bubs = np.zeros_like(out)
    for at in (0.6, 1.9, 2.4, 3.8, 5.1, 6.3, 7.7, 8.2, 9.6, 10.9):
        b = bubble(rng.uniform(240.0, 620.0), rng.uniform(0.018, 0.042), rng.uniform(0.45, 0.9), R)
        b = bq_filter(b, R, 1100.0, btype="low", order=2)
        st = pan(b, rng.uniform(-0.75, 0.75)) * rng.uniform(0.14, 0.30)
        start = samples(at, R)
        end = min(len(bubs), start + len(st))
        bubs[start:end] += st[: end - start]
    return normalize(out * 0.8 + bubs * 0.5, 0.60)


AMBIENCES = {
    "sky": ambience_sky,
    "cave": ambience_cave,
    "desert": ambience_desert,
    "mars": ambience_mars,
    "lagoon": ambience_lagoon,
    "deep": ambience_deep,
    "underwater": ambience_underwater,
}


# --- Stereo 44.1 kHz Music Engine ---------------------------------------


class StereoSong:
    """A seamless stereo loop of `bars` bars at `bpm`, placed by 16th-note step."""

    def __init__(self, bpm: float, bars: int, rate: int = MUSIC_RATE):
        self.rate = rate
        self.step = 60.0 / bpm / 4.0
        self.bars = bars
        self.length = samples(self.step * 16 * bars, rate)
        self._size = self.length + samples(4.0, rate)
        self.buses: dict[str, np.ndarray] = {}

    def bus(self, name: str) -> np.ndarray:
        if name not in self.buses:
            self.buses[name] = np.zeros((self._size, 2), dtype=np.float64)
        return self.buses[name]

    def put(self, bus: str, bar: int, step: float, sound: np.ndarray, gain: float = 1.0, pan_pos: float = 0.0) -> None:
        start = samples((bar * 16 + step) * self.step, self.rate)
        buf = self.bus(bus)
        st = pan(sound, pan_pos) if sound.ndim == 1 else sound
        end = min(len(buf), start + len(st))
        if end > start:
            buf[start:end] += st[: end - start] * gain

    def loop(self, buf: np.ndarray) -> np.ndarray:
        """Fold the tail past the loop end seamlessly onto the start."""
        out = buf[: self.length].copy()
        tail = buf[self.length :]
        n_tail = min(len(tail), self.length)
        out[:n_tail] += tail[:n_tail]
        return out

    def dur(self, steps: float) -> float:
        return steps * self.step


class StudioInstruments:
    """Rich 44.1 kHz stereo acoustic & hybrid synth instruments."""

    def __init__(self, rate: int, rng: np.random.Generator):
        self.R = rate
        self.rng = rng

    def noise(self, dur: float) -> np.ndarray:
        return self.rng.standard_normal(samples(dur, self.R))

    # --- Plucked Strings (Karplus-Strong physical modeling) ---
    def karplus(self, note: float, dur: float, brightness: float = 0.55, damp: float = 0.9965) -> np.ndarray:
        """Organic plucked string (koto / oud / harp) via Karplus-Strong waveguide."""
        d = max(dur, 0.45)
        n = samples(d, self.R)
        f = midi_hz(note)
        period = max(2, int(round(self.R / f)))
        # Exciter: soft filtered noise burst + subtle woody impulse
        exc = self.rng.uniform(-1.0, 1.0, period)
        exc = bq_filter(exc, self.R, 800.0 + 4800.0 * brightness, btype="low", order=1)
        exc -= np.mean(exc)
        out = np.zeros(n, dtype=np.float64)
        out[:period] = exc
        # Vectorized block recurrence (fast in numpy!)
        a = 0.5 * (1.0 - 0.35 * (1.0 - brightness))
        b = 1.0 - a
        # Pitch-dependent damping so high notes decay naturally faster than low notes
        eff_damp = damp ** (1.0 + max(0.0, (note - 60) / 36.0))
        pos = period
        while pos < n:
            end = min(n, pos + period)
            k = end - pos
            prev = out[pos - period : pos - period + k]
            prev_shift = np.empty_like(prev)
            prev_shift[0] = out[pos - period - 1] if (pos - period - 1) >= 0 else prev[0]
            if k > 1:
                prev_shift[1:] = prev[:-1]
            out[pos:end] = eff_damp * (b * prev + a * prev_shift)
            pos = end
        # Resonant body warmth
        out = bq_filter(out, self.R, 85.0, btype="high", order=1)
        return out * gate(d, self.R, 0.001, 0.04)

    def koto(self, note: float, dur: float) -> np.ndarray:
        """Crisp Japanese koto pluck with glassy harmonic sheen."""
        s = self.karplus(note, max(dur, 0.55), brightness=0.72, damp=0.996)
        shimmer = osc("sine", midi_hz(note) * 2.0, len(s) / self.R, self.R) * decay(len(s) / self.R, self.R, 0.09)
        return normalize(s * 0.88 + shimmer[: len(s)] * 0.14, 0.9)

    def oud(self, note: float, dur: float) -> np.ndarray:
        """Warm wooden Middle-Eastern oud pluck (double-course slightly detuned)."""
        d = max(dur, 0.45)
        s1 = self.karplus(note, d, brightness=0.45, damp=0.995)
        s2 = self.karplus(note + 0.06, d, brightness=0.40, damp=0.9945)
        x = bq_filter(0.6 * s1 + 0.4 * s2, self.R, 3200.0, btype="low", order=2)
        return normalize(x, 0.9)

    # --- Wind / Flute ---
    def shakuhachi(self, note: float, dur: float, vibrato: float = 1.0) -> np.ndarray:
        """Expressive breathy bamboo flute: pitch scoop, breath chiff, warm vibrato."""
        d = max(dur, 0.14)
        n = samples(d, self.R)
        t = np.arange(n) / self.R
        f0 = midi_hz(note)
        # Subtle upward pitch scoop on entry + delayed expressive vibrato
        scoop = 1.0 - 0.022 * np.exp(-t / 0.032)
        vib_depth = 0.0085 * vibrato * np.clip((t - 0.14) / 0.22, 0.0, 1.0)
        vib = 1.0 + vib_depth * np.sin(2 * np.pi * 5.2 * t)
        f = f0 * scoop * vib
        phase = 2 * np.pi * np.cumsum(f) / self.R
        body = (
            np.sin(phase) * 0.72
            + np.sin(2 * phase) * 0.20 * (0.7 + 0.3 * np.exp(-t / 0.25))
            + np.sin(3 * phase) * 0.08 * np.exp(-t / 0.18)
        )
        # Breathy air chiff on onset + gentle continuous air
        air_raw = self.noise(d)
        chiff = bq_filter(air_raw, self.R, (f0 * 1.4, min(6800.0, f0 * 5.0)), btype="band", order=2)
        chiff *= decay(d, self.R, 0.045, attack=0.004) * 0.32 + gate(d, self.R, 0.04, 0.08) * 0.045
        env = gate(d, self.R, min(0.038, d * 0.25), min(0.11, d * 0.35))
        return (body + chiff) * env

    # --- Keys & Bells ---
    def celesta(self, note: float, dur: float) -> np.ndarray:
        """Glass-clear celesta / crystal bell with shimmering overtone."""
        d = max(dur, 0.95)
        f = midi_hz(note)
        x = (
            osc("sine", f, d, self.R) * 0.70
            + osc("sine", f * 2.0, d, self.R) * 0.22 * decay(d, self.R, 0.22)
            + osc("sine", f * 4.0, d, self.R) * 0.08 * decay(d, self.R, 0.06)
            + osc("sine", f * 2.756, d, self.R) * 0.06 * decay(d, self.R, 0.08)
        )
        return x * decay(d, self.R, min(0.48, d * 0.55), attack=0.002)

    def rhodes(self, notes: list[float], dur: float) -> np.ndarray:
        """Warm FM electric piano chord in stereo."""
        d = dur + 0.25
        n = samples(d, self.R)
        t = np.arange(n) / self.R
        out = np.zeros((n, 2), dtype=np.float64)
        for i, note in enumerate(notes):
            f = midi_hz(note)
            mod_env = 1.4 * np.exp(-t / 0.16) + 0.15
            mod = np.sin(2 * np.pi * f * 2.0 * t) * mod_env
            tone = np.sin(2 * np.pi * f * t + mod) * 0.72 + np.sin(2 * np.pi * f * 3.0 * t) * 0.08 * np.exp(-t / 0.06)
            tone *= decay(d, self.R, max(0.8, dur * 0.9), attack=0.006) * gate(d, self.R, 0.005, 0.18)
            p = -0.35 + 0.70 * (i / max(1, len(notes) - 1))
            out += pan(tone, p)
        return out / max(1, len(notes) ** 0.65)

    # --- Synths & Pads ---
    def stereo_pad(self, notes: list[float], dur: float, cutoff: float = 1350.0, attack: float = 0.45) -> np.ndarray:
        """Lush wide detuned stereo analog pad."""
        d = dur + 0.85
        n = samples(d, self.R)
        out = np.zeros((n, 2), dtype=np.float64)
        detunes = [(-0.0055, -0.75), (-0.0022, -0.25), (0.0022, 0.25), (0.0055, 0.75)]
        for note in notes:
            f = midi_hz(note)
            for det, p in detunes:
                voice = bl_osc("saw", f * (1.0 + det), d, self.R, max_harm=10)
                out += pan(voice, p)
        out /= len(notes) * len(detunes)
        out = bq_filter(out, self.R, cutoff, btype="low", order=2)
        out = bq_filter(out, self.R, 90.0, btype="high", order=1)
        env = gate(d, self.R, attack, 0.75)
        return out * env[:, None]

    def synth_lead(self, note: float, dur: float, bright: float = 2800.0) -> np.ndarray:
        """Expressive warm retro-modern stereo-friendly synth lead."""
        d = max(dur, 0.10)
        n = samples(d, self.R)
        t = np.arange(n) / self.R
        f0 = midi_hz(note)
        vib = 1.0 + 0.0065 * np.sin(2 * np.pi * 5.6 * t) * np.clip((t - 0.15) / 0.18, 0.0, 1.0)
        v1 = bl_osc("saw", f0 * vib * 0.9985, d, self.R, max_harm=14)
        v2 = bl_osc("square", f0 * vib * 1.0015, d, self.R, duty=0.30, max_harm=12)
        x = bq_filter(v1 * 0.55 + v2 * 0.45, self.R, bright, btype="low", order=2)
        return x * gate(d, self.R, 0.012, min(0.09, d * 0.35))

    def arp_pluck(self, note: float, dur: float, cutoff: float = 2400.0) -> np.ndarray:
        """Tight, resonant synth arpeggio pluck."""
        d = max(dur, 0.14)
        f = midi_hz(note)
        x = (
            bl_osc("saw", f, d, self.R, max_harm=14) * 0.65
            + bl_osc("square", f * 2.0, d, self.R, 0.25, max_harm=8) * 0.35
        )
        x = bq_filter(x, self.R, cutoff, btype="low", order=2)
        return x * decay(d, self.R, min(0.11, d * 0.65), attack=0.002)

    def brass_lead(self, note: float, dur: float) -> np.ndarray:
        """Heroic wide brassy synth lead for finale tracks."""
        d = max(dur, 0.12)
        n = samples(d, self.R)
        t = np.arange(n) / self.R
        f0 = midi_hz(note)
        vib = 1.0 + 0.005 * np.sin(2 * np.pi * 5.8 * t) * np.clip((t - 0.18) / 0.2, 0.0, 1.0)
        v_l = bl_osc("saw", f0 * vib * 0.996, d, self.R, max_harm=16)
        v_c = bl_osc("saw", f0 * vib, d, self.R, max_harm=16)
        v_r = bl_osc("saw", f0 * vib * 1.004, d, self.R, max_harm=16)
        st = np.column_stack((0.6 * v_l + 0.4 * v_c, 0.6 * v_r + 0.4 * v_c))
        st = bq_filter(st, self.R, 3400.0, btype="low", order=2)
        env = gate(d, self.R, 0.022, min(0.10, d * 0.3))
        return st * env[:, None]

    # --- Bass ---
    def bass(self, note: float, dur: float, punch: float = 0.45) -> np.ndarray:
        """Full, warm bass: clean sine sub + filtered harmonic body."""
        d = max(dur, 0.10)
        f = midi_hz(note)
        sub = osc("sine", f, d, self.R) * 0.65
        body = (
            bq_filter(bl_osc("saw", f, d, self.R, max_harm=10), self.R, 420.0 + 680.0 * punch, btype="low", order=2)
            * 0.42
        )
        x = sub + body
        return x * gate(d, self.R, 0.005, 0.035) * decay(d, self.R, max(0.45, d * 0.85), attack=0.004)

    # --- Percussion ---
    def kick(self, punch: float = 1.0) -> np.ndarray:
        d = 0.22
        body = osc("sine", sweep(145, 42, d, self.R, 0.38), d, self.R) * decay(d, self.R, 0.075, attack=0.001)
        click = bq_filter(self.noise(0.014), self.R, (1200.0, 4800.0), btype="band", order=1) * decay(
            0.014, self.R, 0.003
        )
        return mix(body, click * 0.22 * punch)

    def taiko(self, f0: float = 95.0) -> np.ndarray:
        """Deep resonant Japanese taiko drum with skin slap."""
        d = 0.36
        body = osc("sine", sweep(f0 * 1.45, f0 * 0.72, d, self.R, 0.35), d, self.R) * decay(
            d, self.R, 0.12, attack=0.002
        )
        over = osc("triangle", sweep(f0 * 2.2, f0 * 1.4, 0.12, self.R, 0.5), 0.12, self.R) * decay(0.12, self.R, 0.035)
        slap = bq_filter(self.noise(0.03), self.R, (600.0, 2800.0), btype="band", order=2) * decay(0.03, self.R, 0.008)
        return mix(body * 0.9, over * 0.25, slap * 0.35)

    def snare(self) -> np.ndarray:
        d = 0.19
        body = osc("triangle", sweep(215, 140, 0.09, self.R, 0.5), 0.09, self.R) * decay(0.09, self.R, 0.032)
        wires = bq_filter(self.noise(d), self.R, (1400.0, 8200.0), btype="band", order=2) * decay(
            d, self.R, 0.055, attack=0.001
        )
        return mix(body * 0.52, wires * 0.72)

    def rim(self) -> np.ndarray:
        d = 0.045
        tone = osc("triangle", 640, d, self.R) * decay(d, self.R, 0.009)
        click = bq_filter(self.noise(d), self.R, (1800.0, 6000.0), btype="band", order=2) * decay(d, self.R, 0.007)
        return tone * 0.55 + click * 0.45

    def hat(self, tau: float = 0.020) -> np.ndarray:
        d = max(0.055, tau * 4.0)
        return bq_filter(self.noise(d), self.R, (5800.0, 13500.0), btype="band", order=2) * decay(
            d, self.R, tau, attack=0.0006
        )

    def shaker(self, tau: float = 0.028) -> np.ndarray:
        d = 0.08
        return (
            bq_filter(self.noise(d), self.R, (3600.0, 9500.0), btype="band", order=2)
            * gate(d, self.R, 0.012, 0.045)
            * decay(d, self.R, tau)
        )

    def tom(self, f0: float = 155.0) -> np.ndarray:
        d = 0.24
        return osc("sine", sweep(f0 * 1.15, f0 * 0.62, d, self.R, 0.45), d, self.R) * decay(
            d, self.R, 0.085, attack=0.001
        )

    def tek(self) -> np.ndarray:
        d = 0.07
        snap = bq_filter(self.noise(d), self.R, (2200.0, 8500.0), btype="band", order=2) * decay(d, self.R, 0.014)
        ring = osc("sine", 860, d, self.R) * decay(d, self.R, 0.013)
        return snap * 0.62 + ring * 0.42


def master_stereo(
    song: StereoSong,
    mixes: dict[str, float],
    fx: dict[str, callable] | None = None,
    reverb: dict | None = None,
    target_rms: float = 0.165,
) -> np.ndarray:
    """Mix all stereo buses, apply bus FX + mastering reverb + warm limiter + consistent loudness."""
    total = np.zeros((song.length, 2), dtype=np.float64)
    for name, buf in song.buses.items():
        x = song.loop(buf)
        if fx and name in fx:
            x = fx[name](x)
        total += x * mixes.get(name, 1.0)
    if reverb:
        total = circular_reverb(total, song.rate, **reverb)
    # Remove sub-25 Hz DC/rumble
    total = bq_filter(total, song.rate, 28.0, btype="high", order=1)
    # Consistent musical RMS across all world tracks, then warm analog soft-clip
    rms = float(np.sqrt(np.mean(total * total)))
    if rms > 1e-6:
        total *= target_rms / rms
    total = np.tanh(total * 1.25) / np.tanh(1.25)
    peak = float(np.max(np.abs(total)))
    if peak > 0.88:
        total *= 0.88 / peak
    return total


def place_melody(
    song: StereoSong,
    inst,
    bar0: int,
    phrase,
    root: int,
    bus: str = "melody",
    gain: float = 1.0,
    pan_pos: float = 0.0,
):
    for b, notes in enumerate(phrase):
        for step, semi, length in notes:
            song.put(bus, bar0 + b, step, inst(root + semi, song.dur(length)), gain, pan_pos)


# --- Eight World / Menu / Finale Compositions ----------------------------


def music_menu(rng: np.random.Generator) -> np.ndarray:
    """Menu theme — D Dorian/minor, 88 bpm: atmospheric bamboo flute, koto arps, lush pad & taiko."""
    s = StereoSong(bpm=88, bars=16)
    inst = StudioInstruments(s.rate, rng)
    root = 62  # D4
    chords = [
        (0, [0, 3, 7, 10]),  # Dm7
        (-2, [0, 4, 7, 11]),  # Cmaj7
        (-4, [0, 4, 7, 11]),  # Bbmaj7
        (-5, [0, 3, 7, 10]),  # Am7
    ]
    # Serene, memorable ninja motif on shakuhachi flute
    melody = [
        [[(0, 7, 6), (6, 10, 2), (8, 12, 8)], [(0, 10, 4), (4, 7, 4), (8, 5, 8)]],
        [[(0, 7, 6), (6, 5, 2), (8, 3, 6), (14, 5, 2)], [(0, 7, 12), (12, 3, 4)]],
        [[(0, 12, 6), (6, 10, 2), (8, 9, 4), (12, 7, 4)], [(0, 10, 8), (8, 7, 8)]],
        [[(0, 5, 4), (4, 7, 4), (8, 3, 4), (12, 2, 4)], [(0, 0, 14)]],
    ]
    arp_idx = [0, 1, 2, 3, 2, 1, 0, 2]
    for i in range(8):
        bar = i * 2
        r, shape = chords[i % 4]
        tones = [root + r + t for t in shape]
        s.put(
            "pad",
            bar,
            0,
            inst.stereo_pad([t - 12 for t in tones[:3]] + [tones[0]], s.dur(32), cutoff=1150.0, attack=0.6),
        )
        for b in range(2):
            for k, idx in enumerate(arp_idx):
                p = -0.55 + 1.1 * ((k % 4) / 3.0)
                s.put("koto", bar + b, k * 2, inst.koto(tones[idx], s.dur(2.5)), 0.75, pan_pos=p)
            s.put("bass", bar + b, 0, inst.bass(root - 24 + r, s.dur(10), punch=0.2), 0.9)
            s.put("bass", bar + b, 10, inst.bass(root - 24 + r + 7, s.dur(6), punch=0.15), 0.6)
        # Flute enters warmly on bar 0 (section A) and blooms with celesta counter on bars 8-15
        place_melody(
            s, inst.shakuhachi, bar, melody[i % 4], root + 12 if i >= 4 else root, bus="flute", gain=0.85, pan_pos=0.08
        )
        if i >= 4:
            s.put("bells", bar, 0, inst.celesta(tones[3] + 12, s.dur(8)), 0.55, pan_pos=-0.45)
            s.put("bells", bar + 1, 8, inst.celesta(tones[2] + 12, s.dur(8)), 0.45, pan_pos=0.45)
    for bar in range(s.bars):
        s.put("drums", bar, 0, inst.taiko(88), 0.72)
        if bar % 2 == 1:
            s.put("drums", bar, 10, inst.taiko(108), 0.45, pan_pos=-0.2)
            s.put("drums", bar, 14, inst.rim(), 0.35, pan_pos=0.25)
        for step in (4, 12):
            s.put("drums", bar, step, inst.shaker(0.025), 0.25, pan_pos=-0.3 if step == 4 else 0.3)
    return master_stereo(
        s,
        {"pad": 0.42, "koto": 0.36, "bass": 0.48, "flute": 0.62, "bells": 0.35, "drums": 0.42},
        {
            "koto": lambda x: ping_pong_echo(x, s.rate, s.dur(3), 0.30, 3, 3600.0),
            "flute": lambda x: ping_pong_echo(x, s.rate, s.dur(6), 0.25, 3, 3000.0),
        },
        reverb={"decay_s": 2.0, "predelay_s": 0.022, "damp_hz": 4400.0, "wet": 0.28, "seed": 11},
        target_rms=0.145,
    )


def music_sky(rng: np.random.Generator) -> np.ndarray:
    """Sky Islands — G major / E minor pentatonic, 118 bpm: bright uplifting ninja adventure."""
    s = StereoSong(bpm=118, bars=16)
    inst = StudioInstruments(s.rate, rng)
    root = 67  # G4
    chords = [
        (0, [0, 4, 7, 11]),  # Gmaj7
        (-3, [0, 3, 7, 10]),  # Em7
        (-7, [0, 4, 7, 11]),  # Cmaj7
        (-5, [0, 4, 7, 9]),  # D6
    ]
    melody_a = [
        [[(0, 7, 3), (3, 9, 3), (6, 12, 4), (10, 9, 2), (12, 7, 4)], [(0, 4, 4), (4, 7, 4), (8, 9, 8)]],
        [[(0, 12, 3), (3, 14, 3), (6, 16, 4), (10, 14, 2), (12, 12, 4)], [(0, 9, 6), (6, 7, 2), (8, 4, 8)]],
        [[(0, 5, 3), (3, 7, 3), (6, 9, 4), (10, 12, 6)], [(0, 14, 4), (4, 12, 4), (8, 9, 8)]],
        [[(0, 11, 4), (4, 9, 4), (8, 7, 4), (12, 4, 4)], [(0, 7, 12)]],
    ]
    melody_b = [
        [[(0, 12, 2), (2, 14, 2), (4, 16, 4), (8, 19, 4), (12, 16, 4)], [(0, 14, 4), (4, 12, 4), (8, 14, 8)]],
        [[(0, 16, 3), (3, 14, 3), (6, 12, 4), (10, 9, 6)], [(0, 12, 6), (6, 9, 2), (8, 7, 8)]],
        [[(0, 12, 3), (3, 14, 3), (6, 16, 4), (10, 14, 2), (12, 12, 4)], [(0, 16, 6), (6, 19, 2), (8, 16, 8)]],
        [[(0, 14, 4), (4, 12, 4), (8, 11, 4), (12, 9, 4)], [(0, 12, 12)]],
    ]
    koto_pat = [0, 2, 1, 3, 2, 0, 3, 2]
    for i in range(8):
        bar = i * 2
        r, shape = chords[i % 4]
        tones = [root + r + t for t in shape]
        s.put("pad", bar, 0, inst.stereo_pad([t - 12 for t in tones[:3]], s.dur(32), cutoff=1650.0, attack=0.3))
        s.put("rhodes", bar, 0, inst.rhodes(tones, s.dur(14)), 0.65)
        s.put("rhodes", bar + 1, 0, inst.rhodes(tones, s.dur(14)), 0.55)
        for b in range(2):
            for k, idx in enumerate(koto_pat):
                pan_p = -0.5 + (k % 2) * 1.0
                s.put("koto", bar + b, k * 2, inst.koto(tones[idx], s.dur(2)), 0.72, pan_pos=pan_p)
            for step, interval, dur_s in ((0, 0, 4), (6, 0, 2), (8, 7, 4), (12, 12, 2), (14, 7, 2)):
                s.put("bass", bar + b, step, inst.bass(root - 24 + r + interval, s.dur(dur_s), punch=0.55))
        if i < 4:
            place_melody(s, inst.shakuhachi, bar, melody_a[i % 4], root, bus="melody", gain=0.9, pan_pos=0.05)
        else:
            place_melody(s, inst.shakuhachi, bar, melody_b[i % 4], root, bus="melody", gain=0.92, pan_pos=-0.08)
            place_melody(s, inst.celesta, bar, melody_b[i % 4], root + 12, bus="bells", gain=0.38, pan_pos=0.35)
    for bar in range(s.bars):
        s.put("drums", bar, 0, inst.kick(), 0.95)
        s.put("drums", bar, 6, inst.kick(), 0.65)
        s.put("drums", bar, 10, inst.kick(), 0.85)
        s.put("drums", bar, 4, inst.snare(), 0.72, pan_pos=0.08)
        s.put("drums", bar, 12, inst.snare(), 0.78, pan_pos=-0.08)
        if bar % 4 == 3:
            s.put("drums", bar, 14, inst.taiko(125), 0.7, pan_pos=-0.25)
            s.put("drums", bar, 15, inst.taiko(105), 0.75, pan_pos=0.25)
        for step in range(0, 16, 2):
            s.put(
                "hats",
                bar,
                step,
                inst.hat(0.018 if step % 4 else 0.028),
                0.42 if step % 4 == 2 else 0.25,
                pan_pos=-0.35 if step % 4 else 0.35,
            )
    return master_stereo(
        s,
        {
            "pad": 0.28,
            "rhodes": 0.32,
            "koto": 0.36,
            "bass": 0.52,
            "melody": 0.62,
            "bells": 0.30,
            "drums": 0.48,
            "hats": 0.24,
        },
        {
            "koto": lambda x: ping_pong_echo(x, s.rate, s.dur(3), 0.22, 3, 4200.0),
            "melody": lambda x: ping_pong_echo(x, s.rate, s.dur(6), 0.20, 2, 3200.0),
        },
        reverb={"decay_s": 1.35, "predelay_s": 0.015, "damp_hz": 5200.0, "wet": 0.22, "seed": 12},
    )


def music_cave(rng: np.random.Generator) -> np.ndarray:
    """Underground Caves — C# Dorian, 90 bpm: echoing crystals, cavernous drone, mysterious flute."""
    s = StereoSong(bpm=90, bars=16)
    inst = StudioInstruments(s.rate, rng)
    root = 61  # C#4
    chords = [
        (0, [0, 3, 7, 10]),  # C#m7
        (-2, [0, 4, 7, 11]),  # Bmaj7
        (-4, [0, 4, 7, 11]),  # Amaj7
        (-5, [0, 3, 7, 10]),  # G#m7
    ]
    melody = [
        [[(0, 7, 6), (6, 9, 2), (8, 7, 4), (12, 3, 4)], [(0, 2, 6), (6, 3, 2), (8, 0, 8)]],
        [[(0, 3, 4), (4, 7, 4), (8, 10, 6), (14, 9, 2)], [(0, 7, 12)]],
        [[(0, 12, 6), (6, 10, 2), (8, 7, 6), (14, 5, 2)], [(0, 3, 6), (6, 2, 2), (8, 3, 8)]],
        [[(0, 7, 4), (4, 5, 4), (8, 3, 4), (12, 2, 4)], [(0, 0, 14)]],
    ]
    crystal_steps = [(0, 0, -0.65), (3, 2, 0.55), (6, 3, -0.35), (10, 1, 0.65), (13, 2, -0.50)]
    for i in range(8):
        bar = i * 2
        r, shape = chords[i % 4]
        tones = [root + r + t for t in shape]
        s.put(
            "pad",
            bar,
            0,
            inst.stereo_pad([tones[0] - 12, tones[2] - 12, tones[1]], s.dur(32), cutoff=900.0, attack=0.7),
        )
        for b in range(2):
            for stp, idx, p in crystal_steps:
                s.put("crystal", bar + b, stp, inst.celesta(tones[idx] + 12, s.dur(4)), 0.72, pan_pos=p)
            s.put("bass", bar + b, 0, inst.bass(root - 24 + r, s.dur(12), punch=0.22), 0.95)
            if b == 1:
                s.put("bass", bar + b, 12, inst.bass(root - 24 + r + 7, s.dur(4), punch=0.18), 0.55)
        if i >= 2:
            place_melody(s, inst.shakuhachi, bar, melody[i % 4], root, bus="flute", gain=0.78, pan_pos=0.12)
        if i >= 4:
            for b in range(2):
                for stp in (0, 4, 8, 12):
                    s.put(
                        "koto",
                        bar + b,
                        stp,
                        inst.koto(tones[(stp // 4) % 4], s.dur(2.5)),
                        0.42,
                        pan_pos=-0.4 if stp % 8 == 0 else 0.4,
                    )
    for bar in range(s.bars):
        s.put("drums", bar, 0, inst.taiko(76), 0.78)
        if bar % 2 == 1:
            s.put("drums", bar, 8, inst.tom(130), 0.45, pan_pos=-0.3)
            s.put("drums", bar, 11, inst.rim(), 0.42, pan_pos=0.38)
        if bar >= 4:
            s.put("drums", bar, 6, inst.rim(), 0.30, pan_pos=-0.42)
            s.put("drums", bar, 14, inst.shaker(0.03), 0.28, pan_pos=0.3)
    return master_stereo(
        s,
        {"pad": 0.44, "crystal": 0.40, "koto": 0.28, "bass": 0.52, "flute": 0.56, "drums": 0.40},
        {
            "crystal": lambda x: ping_pong_echo(x, s.rate, s.dur(3), 0.42, 4, 3800.0),
            "flute": lambda x: ping_pong_echo(x, s.rate, s.dur(6), 0.34, 3, 2600.0),
        },
        reverb={"decay_s": 2.6, "predelay_s": 0.028, "damp_hz": 3600.0, "wet": 0.36, "seed": 13},
        target_rms=0.15,
    )


def music_desert(rng: np.random.Generator) -> np.ndarray:
    """Desert of Kings — D Hijaz (D Eb F# G A Bb C), 106 bpm: Karplus oud, drone, darbuka."""
    s = StereoSong(bpm=106, bars=16)
    inst = StudioInstruments(s.rate, rng)
    root = 62  # D4
    phrases = {
        "A": [
            [(0, 7, 2), (2, 8, 2), (4, 7, 2), (6, 5, 2), (8, 4, 4), (12, 1, 2), (14, 4, 2)],
            [(0, 0, 6), (8, 1, 2), (10, 4, 2), (12, 5, 4)],
        ],
        "B": [
            [(0, 7, 2), (2, 8, 2), (4, 10, 2), (6, 12, 2), (8, 10, 4), (12, 8, 2), (14, 7, 2)],
            [(0, 5, 4), (4, 4, 2), (6, 1, 2), (8, 0, 8)],
        ],
        "C": [
            [(0, 12, 4), (4, 10, 2), (6, 8, 2), (8, 7, 6), (14, 8, 2)],
            [(0, 7, 2), (2, 5, 2), (4, 4, 4), (8, 5, 2), (10, 7, 2), (12, 4, 4)],
        ],
        "D": [
            [(0, 8, 3), (3, 7, 3), (6, 5, 2), (8, 4, 2), (10, 1, 2), (12, 4, 4)],
            [(0, 0, 12)],
        ],
    }
    roots = {"A": [0, 0], "B": [-2, 0], "C": [5, 0], "D": [-2, 0]}
    order = ["A", "B", "A", "D", "C", "B", "C", "D"]
    for i, name in enumerate(order):
        bar = i * 2
        place_melody(s, inst.oud, bar, phrases[name], root, bus="melody", gain=0.95, pan_pos=-0.12)
        if i >= 4:
            place_melody(s, inst.oud, bar, phrases[name], root - 12, bus="double", gain=0.60, pan_pos=0.28)
            place_melody(s, inst.shakuhachi, bar, phrases[name], root + 12, bus="flute", gain=0.42, pan_pos=0.20)
        for b, r in enumerate(roots[name]):
            bass_note = root - 24 + r
            for step, interval in ((0, 0), (6, 0), (8, 7), (12, 0)):
                s.put("bass", bar + b, step, inst.bass(bass_note + interval, s.dur(3.2), punch=0.45))
            s.put(
                "drone", bar + b, 0, inst.stereo_pad([root - 12, root - 5, root], s.dur(16), cutoff=1100.0, attack=0.35)
            )
    for bar in range(s.bars):
        for step in (0, 6, 8):
            s.put("drums", bar, step, inst.taiko(125 if step == 0 else 155), 0.85, pan_pos=-0.15 if step else 0.0)
        for step in (4, 12):
            s.put("drums", bar, step, inst.tek(), 0.72, pan_pos=0.30 if step == 4 else -0.30)
        for step in (2, 10, 14):
            s.put("drums", bar, step, inst.tek(), 0.38, pan_pos=0.45 if step == 10 else -0.40)
        for step in range(0, 16, 2):
            s.put(
                "shaker",
                bar,
                step,
                inst.shaker(0.022),
                0.38 if step % 4 == 2 else 0.22,
                pan_pos=0.4 if step % 4 else -0.4,
            )
        if bar % 4 == 3:
            s.put("drums", bar, 15, inst.tek(), 0.55, pan_pos=0.2)
    return master_stereo(
        s,
        {"melody": 0.62, "double": 0.36, "flute": 0.36, "bass": 0.50, "drone": 0.30, "drums": 0.48, "shaker": 0.22},
        {
            "melody": lambda x: ping_pong_echo(x, s.rate, s.dur(3), 0.28, 3, 3400.0),
            "flute": lambda x: ping_pong_echo(x, s.rate, s.dur(6), 0.26, 2, 2800.0),
        },
        reverb={"decay_s": 1.65, "predelay_s": 0.018, "damp_hz": 4200.0, "wet": 0.26, "seed": 14},
    )


def music_mars(rng: np.random.Generator) -> np.ndarray:
    """Ancient Mars — A minor, 92 bpm: wide analog synth pads, stereo 16th arp, soaring lead."""
    s = StereoSong(bpm=92, bars=16)
    inst = StudioInstruments(s.rate, rng)
    root = 57  # A3
    chords = [(0, [0, 3, 7]), (-4, [0, 4, 7]), (5, [0, 3, 7]), (7, [0, 4, 7])]  # Am F Dm E
    melody = [
        [[(0, 7, 6), (6, 5, 2), (8, 3, 8)], [(0, 2, 4), (4, 3, 4), (8, 0, 8)]],
        [[(0, 3, 6), (6, 7, 2), (8, 8, 8)], [(0, 7, 8), (8, 3, 8)]],
        [[(0, 5, 6), (6, 3, 2), (8, 2, 4), (12, 3, 4)], [(0, 5, 12), (12, 7, 4)]],
        [[(0, 8, 4), (4, 7, 4), (8, 11, 8)], [(0, 12, 8), (8, 11, 4), (12, 7, 4)]],
    ]
    arp = [0, 1, 2, 3, 2, 1, 0, 1, 2, 3, 4, 3, 2, 1, 2, 3]
    for i in range(8):
        bar = i * 2
        r, shape = chords[i % 4]
        tones = [root + r + t for t in shape]
        s.put(
            "pad", bar, 0, inst.stereo_pad([t + 12 for t in tones] + [tones[0]], s.dur(32), cutoff=1500.0, attack=0.5)
        )
        ladder = [t + 12 for t in tones] + [tones[0] + 24, tones[1] + 24]
        for b in range(2):
            for step, k in enumerate(arp):
                cutoff = 1500.0 + 1300.0 * (0.5 + 0.5 * np.sin(2 * np.pi * (bar + b + step / 16.0) / 8.0))
                p = -0.55 + 1.1 * (step / 15.0)
                s.put("arp", bar + b, step, inst.arp_pluck(ladder[k], s.dur(1.2), cutoff=cutoff), 0.72, pan_pos=p)
            for step in (0, 6, 8, 14):
                s.put("bass", bar + b, step, inst.bass(root - 12 + r, s.dur(2 if step in (6, 14) else 5), punch=0.65))
        if i >= 4:
            place_melody(s, inst.synth_lead, bar, melody[i % 4], root + 12, bus="melody", gain=0.88, pan_pos=0.06)
        else:
            place_melody(s, inst.celesta, bar, melody[i % 4], root + 12, bus="bells", gain=0.45, pan_pos=-0.25)
    for bar in range(s.bars):
        s.put("drums", bar, 0, inst.kick(1.2), 0.95)
        s.put("drums", bar, 8, inst.kick(1.0), 0.85 if bar % 2 else 0.95)
        if bar % 2:
            s.put("drums", bar, 10, inst.kick(0.8), 0.65)
        if bar >= 4:
            for step in (4, 12):
                s.put("drums", bar, step, inst.snare(), 0.70, pan_pos=-0.1 if step == 4 else 0.1)
        for step in range(2, 16, 4):
            s.put("hats", bar, step, inst.hat(0.022), 0.40, pan_pos=0.4 if step % 8 == 2 else -0.4)
    return master_stereo(
        s,
        {"pad": 0.42, "arp": 0.28, "bass": 0.54, "melody": 0.52, "bells": 0.32, "drums": 0.48, "hats": 0.22},
        {
            "arp": lambda x: ping_pong_echo(x, s.rate, s.dur(3), 0.34, 3, 3200.0),
            "melody": lambda x: ping_pong_echo(x, s.rate, s.dur(6), 0.32, 3, 3000.0),
        },
        reverb={"decay_s": 2.1, "predelay_s": 0.02, "damp_hz": 4600.0, "wet": 0.28, "seed": 15},
    )


def music_sea(rng: np.random.Generator) -> np.ndarray:
    """The Sea / Lagoon — F Lydian, 94 bpm: dreamy celesta arps, warm Rhodes, flowing flute."""
    s = StereoSong(bpm=94, bars=16)
    inst = StudioInstruments(s.rate, rng)
    root = 65  # F4
    chords = [(0, [0, 4, 7, 11]), (2, [2, 6, 9, 14]), (4, [4, 7, 11, 14]), (5, [5, 9, 12, 16])]
    melody = [
        [[(0, 12, 4), (4, 14, 2), (6, 16, 6), (12, 19, 4)], [(0, 16, 8), (8, 14, 8)]],
        [[(0, 18, 4), (4, 16, 2), (6, 14, 6), (12, 11, 4)], [(0, 14, 12), (12, 9, 4)]],
        [[(0, 16, 4), (4, 19, 4), (8, 23, 4), (12, 21, 4)], [(0, 19, 8), (8, 16, 8)]],
        [[(0, 17, 6), (6, 16, 2), (8, 14, 4), (12, 12, 4)], [(0, 9, 8), (8, 12, 8)]],
    ]
    arp = [0, 1, 2, 3, 2, 1, 2, 3]
    for i in range(8):
        bar = i * 2
        r, shape = chords[i % 4]
        tones = [root + t for t in shape]
        s.put("pad", bar, 0, inst.stereo_pad([t - 12 for t in tones[:3]], s.dur(32), cutoff=1250.0, attack=0.55))
        s.put("rhodes", bar, 0, inst.rhodes([t - 12 for t in tones], s.dur(16)), 0.72)
        s.put("rhodes", bar + 1, 0, inst.rhodes([t - 12 for t in tones], s.dur(16)), 0.65)
        for b in range(2):
            for k, idx in enumerate(arp):
                p = -0.60 + 1.20 * (k / 7.0)
                s.put("bells", bar + b, k * 2, inst.celesta(tones[idx], s.dur(2.5)), 0.70, pan_pos=p)
            for step, length in ((0, 6), (6, 4), (10, 6)):
                s.put(
                    "bass",
                    bar + b,
                    step,
                    inst.bass(root - 24 + r + (12 if step == 10 else 0), s.dur(length), punch=0.25),
                )
        if i >= 4:
            place_melody(s, inst.shakuhachi, bar, melody[i % 4], root, bus="melody", gain=0.88, pan_pos=0.05)
        else:
            place_melody(s, inst.celesta, bar, melody[i % 4], root, bus="melody", gain=0.65, pan_pos=-0.15)
    for bar in range(s.bars):
        for step in range(16):
            s.put(
                "shaker",
                bar,
                step,
                inst.shaker(0.028),
                0.45 if step % 4 == 2 else 0.22,
                pan_pos=-0.45 if step % 2 else 0.45,
            )
        s.put("drums", bar, 0, inst.kick(0.75), 0.80)
        s.put("drums", bar, 10, inst.kick(0.6), 0.52)
        if bar >= 4:
            s.put("drums", bar, 8, inst.tom(210), 0.40, pan_pos=0.25)
    return master_stereo(
        s,
        {"pad": 0.34, "rhodes": 0.36, "bells": 0.34, "bass": 0.50, "melody": 0.58, "shaker": 0.18, "drums": 0.40},
        {
            "bells": lambda x: ping_pong_echo(x, s.rate, s.dur(3), 0.38, 4, 4200.0),
            "melody": lambda x: ping_pong_echo(x, s.rate, s.dur(6), 0.28, 3, 3200.0),
        },
        reverb={"decay_s": 2.2, "predelay_s": 0.020, "damp_hz": 4800.0, "wet": 0.30, "seed": 16},
    )


def music_deep(rng: np.random.Generator) -> np.ndarray:
    """The Deep Sea — D Dorian/minor, 80 bpm: vast bioluminescent abyss, sonar bells, deep sub."""
    s = StereoSong(bpm=80, bars=16)
    inst = StudioInstruments(s.rate, rng)
    root = 62  # D4
    chords = [
        (0, [0, 3, 7, 10]),  # Dm7
        (-5, [0, 3, 7, 10]),  # Am7
        (-4, [0, 4, 7, 11]),  # Bbmaj7
        (-2, [0, 4, 7, 9]),  # C6
    ]
    melody = [
        [[(0, 12, 8), (8, 10, 4), (12, 7, 4)], [(0, 9, 10), (10, 7, 6)]],
        [[(0, 5, 8), (8, 7, 4), (12, 3, 4)], [(0, 2, 12)]],
        [[(0, 10, 6), (6, 12, 2), (8, 14, 8)], [(0, 12, 8), (8, 9, 8)]],
        [[(0, 7, 6), (6, 5, 2), (8, 3, 4), (12, 2, 4)], [(0, 0, 14)]],
    ]
    for i in range(8):
        bar = i * 2
        r, shape = chords[i % 4]
        tones = [root + r + t for t in shape]
        s.put(
            "pad",
            bar,
            0,
            inst.stereo_pad([t - 12 for t in tones[:3]] + [tones[3] - 12], s.dur(32), cutoff=920.0, attack=0.85),
        )
        s.put("rhodes", bar, 0, inst.rhodes([t - 12 for t in tones], s.dur(28)), 0.55)
        for b in range(2):
            # Sonar-like crystalline pings wide in stereo
            s.put("sonar", bar + b, 0, inst.celesta(tones[3] + 12, s.dur(6)), 0.62, pan_pos=-0.65 if b == 0 else 0.65)
            s.put("sonar", bar + b, 6, inst.celesta(tones[2] + 12, s.dur(4)), 0.45, pan_pos=0.45 if b == 0 else -0.45)
            s.put("sonar", bar + b, 12, inst.celesta(tones[1] + 12, s.dur(4)), 0.40, pan_pos=-0.35 if b == 0 else 0.35)
            s.put("bass", bar + b, 0, inst.bass(root - 24 + r, s.dur(10), punch=0.18), 0.95)
            s.put("bass", bar + b, 10, inst.bass(root - 24 + r + 7, s.dur(6), punch=0.15), 0.60)
        if i >= 2:
            place_melody(s, inst.shakuhachi, bar, melody[i % 4], root, bus="flute", gain=0.72, pan_pos=0.10)
    for bar in range(s.bars):
        # Slow deep ocean heartbeat pulse
        s.put("drums", bar, 0, inst.kick(0.45), 0.72)
        s.put("drums", bar, 3, inst.kick(0.35), 0.42)
        if bar >= 4:
            s.put("drums", bar, 8, inst.tom(105), 0.45, pan_pos=-0.25)
            s.put("drums", bar, 12, inst.shaker(0.035), 0.25, pan_pos=0.35)
    return master_stereo(
        s,
        {"pad": 0.48, "rhodes": 0.30, "sonar": 0.38, "bass": 0.54, "flute": 0.52, "drums": 0.36},
        {
            "sonar": lambda x: ping_pong_echo(x, s.rate, s.dur(3), 0.45, 4, 3400.0),
            "flute": lambda x: ping_pong_echo(x, s.rate, s.dur(6), 0.35, 3, 2400.0),
        },
        reverb={"decay_s": 2.8, "predelay_s": 0.03, "damp_hz": 3200.0, "wet": 0.38, "seed": 17},
        target_rms=0.15,
    )


def music_finale(rng: np.random.Generator) -> np.ndarray:
    """Chapter & Campaign Finales — E minor heroic, 132 bpm: driving taiko, fierce ostinato, soaring anthem."""
    s = StereoSong(bpm=132, bars=16)
    inst = StudioInstruments(s.rate, rng)
    root = 64  # E4
    chords = [
        (0, [0, 3, 7]),  # Em
        (-4, [0, 4, 7]),  # C
        (-2, [0, 4, 7]),  # D
        (-5, [0, 3, 7]),  # Bm
    ]
    hero_a = [
        [[(0, 7, 3), (3, 7, 1), (4, 10, 2), (6, 12, 4), (10, 10, 2), (12, 7, 4)], [(0, 5, 4), (4, 7, 4), (8, 3, 8)]],
        [[(0, 7, 3), (3, 7, 1), (4, 12, 2), (6, 14, 4), (10, 12, 2), (12, 10, 4)], [(0, 12, 8), (8, 7, 8)]],
        [[(0, 14, 4), (4, 12, 2), (6, 10, 2), (8, 12, 4), (12, 7, 4)], [(0, 9, 4), (4, 10, 4), (8, 12, 8)]],
        [[(0, 11, 4), (4, 12, 4), (8, 14, 4), (12, 11, 4)], [(0, 12, 6), (6, 11, 2), (8, 7, 8)]],
    ]
    hero_b = [
        [[(0, 19, 6), (6, 17, 2), (8, 15, 4), (12, 14, 4)], [(0, 15, 4), (4, 14, 4), (8, 12, 8)]],
        [[(0, 15, 4), (4, 17, 4), (8, 19, 6), (14, 17, 2)], [(0, 14, 8), (8, 12, 8)]],
        [[(0, 12, 4), (4, 14, 4), (8, 15, 4), (12, 17, 4)], [(0, 19, 8), (8, 17, 4), (12, 15, 4)]],
        [[(0, 14, 4), (4, 15, 2), (6, 14, 2), (8, 11, 8)], [(0, 12, 12)]],
    ]
    ostinato = [0, 0, 7, 0, 12, 0, 7, 10]
    for i in range(8):
        bar = i * 2
        r, shape = chords[i % 4]
        tones = [root + r + t for t in shape]
        s.put(
            "pad", bar, 0, inst.stereo_pad([t - 12 for t in tones] + [tones[0]], s.dur(32), cutoff=2100.0, attack=0.2)
        )
        for b in range(2):
            for k, semi in enumerate(ostinato):
                p = -0.55 if k % 2 == 0 else 0.55
                s.put("ostinato", bar + b, k * 2, inst.koto(root - 12 + r + semi, s.dur(1.8)), 0.75, pan_pos=p)
                s.put(
                    "arp",
                    bar + b,
                    k * 2 + 1,
                    inst.arp_pluck(tones[k % 3] + 12, s.dur(1.0), cutoff=2600.0),
                    0.45,
                    pan_pos=-p * 0.7,
                )
            for step in range(0, 16, 2):
                oct_up = 12 if step in (6, 14) else 0
                s.put("bass", bar + b, step, inst.bass(root - 24 + r + oct_up, s.dur(1.9), punch=0.80))
        if i < 4:
            place_melody(s, inst.brass_lead, bar, hero_a[i % 4], root, bus="lead", gain=0.78)
            place_melody(s, inst.shakuhachi, bar, hero_a[i % 4], root + 12, bus="flute", gain=0.58, pan_pos=-0.12)
        else:
            place_melody(s, inst.brass_lead, bar, hero_b[i % 4], root, bus="lead", gain=0.84)
            place_melody(s, inst.shakuhachi, bar, hero_b[i % 4], root, bus="flute", gain=0.65, pan_pos=0.12)
    for bar in range(s.bars):
        # Driving epic taiko + punchy kit
        for step in (0, 3, 6, 8, 11):
            s.put("drums", bar, step, inst.kick(1.25), 0.95 if step in (0, 8) else 0.62)
        s.put("drums", bar, 0, inst.taiko(82), 0.85)
        s.put("drums", bar, 10, inst.taiko(98), 0.65, pan_pos=-0.2)
        for step in (4, 12):
            s.put("drums", bar, step, inst.snare(), 0.85, pan_pos=0.06 if step == 4 else -0.06)
        if bar % 4 == 3:
            for j, stp in enumerate((12, 13, 14, 15)):
                s.put("drums", bar, stp, inst.taiko(140 - j * 14), 0.78, pan_pos=-0.4 + 0.25 * j)
        for step in range(16):
            s.put(
                "hats", bar, step, inst.hat(0.015), 0.42 if step % 4 == 2 else 0.20, pan_pos=0.35 if step % 2 else -0.35
            )
    return master_stereo(
        s,
        {
            "pad": 0.30,
            "ostinato": 0.34,
            "arp": 0.24,
            "bass": 0.54,
            "lead": 0.54,
            "flute": 0.42,
            "drums": 0.52,
            "hats": 0.22,
        },
        {
            "arp": lambda x: ping_pong_echo(x, s.rate, s.dur(3), 0.28, 3, 3600.0),
            "lead": lambda x: ping_pong_echo(x, s.rate, s.dur(6), 0.22, 2, 3400.0),
        },
        reverb={"decay_s": 1.6, "predelay_s": 0.016, "damp_hz": 5000.0, "wet": 0.24, "seed": 18},
        target_rms=0.18,
    )


def music_boss(rng: np.random.Generator) -> np.ndarray:
    """A boss fight — D Phrygian, 152 bpm: war drums, a grinding low riff, brass that never comes to rest."""
    s = StereoSong(bpm=152, bars=16)
    inst = StudioInstruments(s.rate, rng)
    root = 50  # D3
    # Riff in 16ths (step, semitones, length): it leans on the flat second
    riff = [(0, 0, 2), (3, 0, 1), (4, 1, 2), (6, 0, 2), (8, 0, 1), (10, 3, 2), (12, 1, 2), (14, -2, 2)]
    answer = [(0, 0, 2), (3, 0, 1), (4, 1, 2), (6, 0, 2), (8, 5, 2), (10, 3, 2), (12, 1, 4)]
    chords = [(0, [0, 3, 7]), (1, [0, 4, 7]), (0, [0, 3, 7]), (-2, [0, 3, 7])]  # Dm, Eb, Dm, Cm
    call = [
        [[(0, 12, 6), (6, 13, 2), (8, 12, 4), (12, 8, 4)], [(0, 7, 10), (12, 8, 4)]],
        [[(0, 13, 6), (6, 15, 2), (8, 13, 4), (12, 12, 4)], [(0, 8, 12)]],
        [[(0, 12, 4), (4, 15, 4), (8, 17, 4), (12, 15, 4)], [(0, 19, 8), (8, 17, 4), (12, 15, 4)]],
        [[(0, 13, 4), (4, 12, 4), (8, 10, 4), (12, 8, 4)], [(0, 7, 14)]],
    ]
    for i in range(8):
        bar = i * 2
        shift, shape = chords[i % 4]
        tones = [root + shift + t for t in shape]
        s.put("pad", bar, 0, inst.stereo_pad([*tones, root - 12], s.dur(32), cutoff=1700.0, attack=0.1))
        for b in range(2):
            for step, semi, length in riff if b == 0 else answer:
                s.put("riff", bar + b, step, inst.brass_lead(root - 12 + shift + semi, s.dur(length * 0.9)), 0.9)
                s.put("bass", bar + b, step, inst.bass(root - 24 + shift + semi, s.dur(length * 0.95), punch=0.9))
            for k in range(16):
                note = tones[(k * 2 + b) % 3] + (24 if k % 4 == 3 else 12)
                pan_pos = 0.6 if k % 2 else -0.6
                s.put("arp", bar + b, k, inst.koto(note, s.dur(0.9)), 0.55 if k % 4 == 0 else 0.34, pan_pos=pan_pos)
        if i >= 2:  # two chords of drums and riff first
            lead = inst.brass_lead if i >= 4 else inst.shakuhachi
            place_melody(s, lead, bar, call[i % 4], root + 12, bus="lead", gain=0.7)
        if i >= 6:
            place_melody(s, inst.shakuhachi, bar, call[i % 4], root + 24, bus="lead", gain=0.4, pan_pos=0.15)
    for bar in range(s.bars):
        for step in (0, 6, 8, 11) if bar % 2 == 0 else (0, 3, 8, 10):
            s.put("drums", bar, step, inst.kick(1.3), 0.95 if step in (0, 8) else 0.65)
        for step, f0, side in ((0, 72, 0.0), (3, 88, -0.3), (6, 88, 0.3), (10, 80, -0.2), (14, 96, 0.25)):
            s.put("drums", bar, step, inst.taiko(f0), 0.9 if step == 0 else 0.6, pan_pos=side)
        for step in (4, 12):
            s.put("drums", bar, step, inst.snare(), 0.85)
        if bar % 4 == 3:
            for j, step in enumerate((10, 11, 12, 13, 14, 15)):
                s.put("drums", bar, step, inst.taiko(150 - j * 12), 0.5 + 0.07 * j, pan_pos=-0.5 + 0.2 * j)
        for step in range(0, 16, 2):
            s.put("hats", bar, step, inst.hat(0.014 if step % 4 else 0.03), 0.4, pan_pos=0.3 if step % 4 else -0.3)
    return master_stereo(
        s,
        {"pad": 0.24, "riff": 0.44, "arp": 0.22, "bass": 0.56, "lead": 0.46, "drums": 0.60, "hats": 0.20},
        {"lead": lambda x: ping_pong_echo(x, s.rate, s.dur(3), 0.24, 2, 3200.0)},
        reverb={"decay_s": 1.3, "predelay_s": 0.012, "damp_hz": 4400.0, "wet": 0.20, "seed": 19},
        target_rms=0.185,
    )


# Tracks: (generator_fn, generate_underwater_version)
MUSIC = {
    "menu": (music_menu, False),
    "sky": (music_sky, True),
    "cave": (music_cave, True),
    "desert": (music_desert, True),
    "mars": (music_mars, True),
    "sea": (music_sea, True),
    "deep": (music_deep, True),
    "finale": (music_finale, True),
    "boss": (music_boss, False),
}


# --- Loudness balance ----------------------------------------------------
#
# How loud each effect should sound, in dB against a plain jump.
# `python tools/gen_audio.py balance` measures every file and prints
# AudioService.BASE_VOLUME entries.
TARGET_DB = {
    "jump": 0.0,
    "wall_jump": 0.0,
    "double_jump": 0.0,
    "land": -5.0,
    "dash": -4.0,
    "hit": 4.0,
    "stomp": -1.0,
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
    "step_grass": -15.0,
    "step_stone": -15.5,
    "step_sand": -14.5,
    "wall_slide": -13.0,
    "enemy_telegraph": -4.0,
    "enemy_hop": -12.0,
    # Boss fights
    "boss_roar": 4.0,
    "boss_slam": 1.4,
    "boss_charge": 0.0,
    "boss_guard": -3.0,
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
REFERENCE_VOLUME = 0.7


def a_weighting(freqs: np.ndarray) -> np.ndarray:
    """IEC 61672 A-weighting as a linear gain."""
    f2 = np.maximum(freqs, 1e-3) ** 2
    ra = (12194.0**2 * f2**2) / ((f2 + 20.6**2) * np.sqrt((f2 + 107.7**2) * (f2 + 737.9**2)) * (f2 + 12194.0**2))
    return ra * 10 ** (2.0 / 20)


def loudness_db(x: np.ndarray, rate: int) -> float:
    """Peak short-term loudness: loudest 50 ms of A-weighted sound, in dB."""
    spec = np.fft.rfft(x)
    weighted = np.fft.irfft(spec * a_weighting(np.fft.rfftfreq(len(x), 1 / rate)), len(x))
    win, hop = samples(0.05, rate), samples(0.0125, rate)
    if len(weighted) <= win:
        rms = np.sqrt(np.mean(weighted**2))
    else:
        rms = max(np.sqrt(np.mean(weighted[i : i + win] ** 2)) for i in range(0, len(weighted) - win, hop))
    return 20 * np.log10(max(rms, 1e-9))


def read_wav(path: str) -> tuple[np.ndarray, int]:
    with wave.open(path) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float) / 32768
        if w.getnchannels() == 2:
            x = x.reshape(-1, 2).mean(axis=1)
        return x, w.getframerate()


def balance() -> dict[str, float]:
    """Base volumes that put every effect at its TARGET_DB (none above 1.0)."""
    level = {name: loudness_db(*read_wav(os.path.join(SFX_DIR, f"{name}.wav"))) for name in TARGET_DB}
    ref = level[REFERENCE]
    gains = {name: 10 ** ((TARGET_DB[name] - (level[name] - ref)) / 20) for name in TARGET_DB}
    scale = min(REFERENCE_VOLUME, 1.0 / max(gains.values()))
    return {name: round(g * scale, 3) for name, g in gains.items()}


def main(argv: list[str]) -> None:
    if argv == ["balance"]:
        for name, v in balance().items():
            print(f'    "{name}": {v},')
        return
    what = set(argv) or {"sfx", "ambience", "music"}
    if "sfx" in what:
        for name, x in make_sfx(np.random.default_rng(7)).items():
            path = os.path.join(SFX_DIR, f"{name}.wav")
            write_wav(path, x, SFX_RATE)
            print(f"{os.path.relpath(path, ROOT):42s} {len(x) / SFX_RATE:5.2f} s")
    if "ambience" in what:
        for idx, (name, build) in enumerate(AMBIENCES.items()):
            x = build(np.random.default_rng(50 + idx))
            path = os.path.join(SFX_DIR, f"ambience_{name}.ogg")
            write_ogg(path, x, MUSIC_RATE)
            kb = os.path.getsize(path) / 1024
            print(f"{os.path.relpath(path, ROOT):42s} {len(x) / MUSIC_RATE:5.1f} s  ({kb:5.0f} KB)")
    if "music" in what:
        for idx, (name, (build, with_underwater)) in enumerate(MUSIC.items()):
            x = build(np.random.default_rng(11 + idx))
            path = os.path.join(MUSIC_DIR, f"music_{name}.ogg")
            write_ogg(path, x, MUSIC_RATE)
            kb = os.path.getsize(path) / 1024
            print(f"{os.path.relpath(path, ROOT):42s} {len(x) / MUSIC_RATE:5.1f} s  ({kb:5.0f} KB)")
            if with_underwater:
                uw = make_underwater_version(x, MUSIC_RATE)
                uw_path = os.path.join(MUSIC_DIR, f"music_{name}_underwater.ogg")
                write_ogg(uw_path, uw, MUSIC_RATE)
                ukb = os.path.getsize(uw_path) / 1024
                print(f"{os.path.relpath(uw_path, ROOT):42s} {len(uw) / MUSIC_RATE:5.1f} s  ({ukb:5.0f} KB)")


if __name__ == "__main__":
    main(sys.argv[1:])
