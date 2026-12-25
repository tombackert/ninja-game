"""The level's two banners, drawn alive: the checkpoint in the middle and the flag at the end.

The simulation only knows their tiles: a 16x16 goal right above the ground
(`Game.flags`) and a 16x32 checkpoint (scripts/checkpoints.py). This module
draws them taller than that and moving, so neither is part of the tilemap's
still picture (tilemap.DYNAMIC_TILES).

- The flag waits halfway up its pole and waves, harder the closer the ninja
  comes. Reached, it dips, shoots up the pole and turns to gold from the
  pole outward; at the top it snaps tight in a pillar of light, and the
  shuriken on the pole's tip spins.
- The checkpoint hangs rolled up under its crossbar, tied with a cord, beside
  an unlit lantern. Reached, the cord gives way, the cloth rolls down with a
  bounce and the lantern lights up.

Cloth is drawn line by line: a wave runs from its fixed edge to its loose one
and each line is moved, and lit or shaded, by the slope the wave gives it
there. Everything follows from the game's tick and the age of the level end;
nothing here is simulated or random, so replays and the netcode never see it.
"""

from __future__ import annotations

import math

import pygame

from scripts import gpu_renderer, hd
from scripts.transitions import clamp01, ease_in_out_cubic, ease_out_back, ease_out_bounce, ease_out_cubic

PAD = 9  # px of room around a cloth for its wave
PHASES = 36  # steps of one wave
WAVE_TICKS = 2  # ticks per step
CREST = (
    "....W....",
    "....W....",
    "...WWW...",
    "..WW.WW..",
    "WWW...WWW",
    "..WW.WW..",
    "...WWW...",
    "....W....",
    "....W....",
)
LIGHT = (255, 236, 150)
WHITE = (255, 255, 255)
WOOD = ((186, 138, 84), (134, 92, 54), (84, 54, 34))  # lit, flat, shaded
STONE = ((158, 160, 172), (118, 120, 136), (74, 76, 92))
BRASS = ((255, 242, 170), (236, 184, 58), (166, 110, 30))
CORD = (206, 58, 62)
# How much of its colour a line of cloth shows, from turned to the light to turned away
LIGHTS = (1.28, 1.1, 0.97, 0.8, 0.62)

# The flag at the end -------------------------------------------------------
POLE_H = 58  # px from the ground to the pole's top, 44 under a low ceiling
POLE_LOW = 44
FLAG_W, FLAG_H = 34, 20
FLAG_HIGH = 8  # the cloth's top edge below the pole's top, raised
NEAR = 110  # px: from here on the flag feels the ninja coming
SWINGS = (1.8, 2.5, 3.3)  # px the loose end swings: calm, ninja near, right at it
# The raising, in frames since the touch. The snap at the top falls on the
# chord of the fanfare (data/sfx/level_clear.wav, 0.42 s in)
DIP, RISE, SNAP = 8, 13, 26

# The checkpoint ------------------------------------------------------------
POST_H = 46  # 34 under a low ceiling
POST_LOW = 34
CLOTH_W = 13
UNTIE, UNROLL = 5, 22  # the cord gives way, then the cloth takes this long down


# Cloth ---------------------------------------------------------------------
def _shades(flat: pygame.Surface) -> list[pygame.Surface]:
    """`flat` in the light and in the shade (LIGHTS)."""
    out = []
    for k in LIGHTS:
        surf = flat.copy()
        v = round(255 * min(1.0, k))
        surf.fill((v, v, min(255, v + (10 if k < 1 else 0)), 255), special_flags=pygame.BLEND_RGBA_MULT)
        if k > 1:
            add = round(150 * (k - 1))
            surf.fill((add, add, add, 0), special_flags=pygame.BLEND_RGBA_ADD)
        out.append(surf)
    return out


def _mix(a, b, t: float) -> tuple[int, int, int]:
    return (round(a[0] + (b[0] - a[0]) * t), round(a[1] + (b[1] - a[1]) * t), round(a[2] + (b[2] - a[2]) * t))


class _Pen:
    """Fills boxes given in game pixels on a picture with `k` pixels to each."""

    def __init__(self, w: int, h: int, k: int) -> None:
        self.k = k
        self.surf = pygame.Surface((w * k, h * k), pygame.SRCALPHA)

    def fill(self, color, box) -> None:
        x, y, w, h = box
        k = self.k
        left, top = round(x * k), round(y * k)
        self.surf.fill(color, (left, top, max(1, round((x + w) * k) - left), max(1, round((y + h) * k) - top)))


def _crest(surf, center, disc, sign, k: int) -> None:
    """A shuriken on a round field."""
    cx, cy = center
    if k == 1:
        pygame.draw.circle(surf, disc, (cx, cy), 6)
        for y, row in enumerate(CREST):
            for x, c in enumerate(row):
                if c == "W":
                    surf.set_at((cx - 4 + x, cy - 4 + y), sign)
        return
    mx, my = cx * k + (k - 1) / 2, cy * k + (k - 1) / 2
    for y in range(surf.get_height()):
        for x in range(surf.get_width()):
            dx, dy = x - mx, y - my
            r = math.hypot(dx, dy)
            if r > 6.3 * k:
                continue
            if r > 5.6 * k:
                color = _mix(disc, sign, 0.45)  # a stitched rim
            else:
                # the blades: a four-pointed star, half of each in the shade
                reach = 4.9 * k * 0.42 / (1 - 0.58 * abs(math.cos(2 * math.atan2(dy, dx))))
                color = disc if r > reach or r < 0.8 * k else _mix(sign, disc, 0.0 if dx * dy <= 0 else 0.3)
            surf.set_at((x, y), color)


def _flag_cloth(gold: bool, k: int = 1) -> pygame.Surface:
    """The flag lying flat: a swallowtail with a woven pattern, a trim and a crest."""
    if gold:
        top, bottom, weave, trim, seam = (
            (255, 214, 92),
            (238, 164, 44),
            (255, 230, 130),
            (255, 252, 226),
            (178, 104, 24),
        )
        disc, sign = (186, 34, 48), (255, 236, 150)
    else:
        top, bottom, weave, trim, seam = (232, 52, 58), (188, 28, 52), (246, 84, 78), (250, 200, 84), (120, 14, 38)
        disc, sign = (252, 240, 220), (196, 30, 48)
    w, h = FLAG_W * k, FLAG_H * k
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    mid = (h - 1) / 2
    for y in range(h):
        end = w - max(0, round(9 * k - abs(y - mid) * 1.15))
        for x in range(end):
            color = _mix(top, bottom, y / (h - 1))
            if _woven(x, y, k) and x > 2 * k:
                color = weave
            inner = min(y, h - 1 - y, end - 1 - x)
            if inner < k:
                color = trim if inner == 0 or k == 1 else _mix(trim, seam, 0.35)
            elif inner < 2 * k and (k == 1 or inner == k) or x < k:
                color = seam
            surf.set_at((x, y), color)
    _crest(surf, (12, 10), disc, sign, k)
    return surf


def _woven(x: int, y: int, k: int) -> bool:
    """Whether the weave shows at this pixel: dots, or waves of three arcs where there is room."""
    if k == 1:
        return (x + 2 * (y // 2 % 2) * 2) % 8 == y % 2 * 4
    row = y // 5
    r = math.hypot((x + row % 2 * 5) % 10 - 4.5, y - row * 5 - 5)
    return 3.6 <= r < 4.6 or r < 1.6


def _checkpoint_cloth(height: int, k: int = 1) -> pygame.Surface:
    """The checkpoint's long banner lying flat: teal, trimmed, with a crest and two bars."""
    top, bottom, weave = (52, 208, 180), (22, 142, 136), (86, 226, 198)
    trim, seam = (240, 250, 240), (12, 92, 96)
    w, h = CLOTH_W * k, height * k
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    mid = (w - 1) / 2
    for y in range(h):
        for x in range(w):
            if y >= h - max(0, round(4 * k - abs(x - mid) * 0.8)):
                continue  # a notch in the lower edge
            color = _mix(top, bottom, y / max(1, h - 1))
            if _woven(x, y, k) if k > 1 else (y + x // 2 % 2 * 3) % 7 == 0:
                color = _mix(color, weave, 1.0 if k == 1 else 0.6)
            inner = min(x, w - 1 - x)
            if inner < k:
                color = trim if inner == 0 else _mix(trim, seam, 0.3)
            elif inner < 2 * k and (k == 1 or inner == k):
                color = seam
            surf.set_at((x, y), color)
    _crest(surf, (6, 9), (240, 250, 240), (16, 120, 118), k)
    for y in (height - 10, height - 8):
        if y > 17:
            surf.fill(trim, (4 * k, y * k, 5 * k, k))
            if k > 1:
                surf.fill(seam, (4 * k, y * k + k, 5 * k, 1))
    return surf


_CACHE: dict[tuple, pygame.Surface] = {}  # finished pictures (still parts, steps of a wave)
_CLOTHS: dict[tuple, list[pygame.Surface]] = {}  # flat cloths, by light


def _cloth(kind: str, height: int = 0, k: int = 1) -> list[pygame.Surface]:
    key = (kind, height, k)
    if key not in _CLOTHS:
        flat = _checkpoint_cloth(height, k) if kind == "checkpoint" else _flag_cloth(kind == "gold", k)
        _CLOTHS[key] = _shades(flat)
    return _CLOTHS[key]


def _light_of(slope: float) -> int:
    """The index into LIGHTS for a slope from -1 (turned away) to 1 (to the light)."""
    return max(0, min(4, round(2 - 2.4 * slope)))


def flag_image(phase: float, swing: float, gilded: float = 0.0, lag: float = 0.0, white: float = 0.0):
    """The flag in the wind, flying to the right of its pole.

    `gilded` (0..1) is how much of it, from the pole outward, has turned to
    gold, `lag` the px its loose end trails behind a flag on the move and
    `white` (0..1) how brightly it flashes.
    """
    return hd.painted(_paint_flag, phase, swing, gilded, lag, white)


def _paint_flag(k: int, phase: float, swing: float, gilded: float, lag: float, white: float) -> pygame.Surface:
    w = FLAG_W * k
    out = pygame.Surface((w, (FLAG_H + 2 * PAD) * k), pygame.SRCALPHA)
    red, gold = _cloth("red", k=k), _cloth("gold", k=k)
    edge = gilded * (FLAG_W + 3)
    for column in range(w):
        x = column / k
        t = column / (w - 1)
        a = phase - x * 0.27
        # Folds draw the cloth together: neighbouring lines show the same bit of it
        src = max(0, min(w - 1, round(column + 1.2 * k * t * t * math.sin(a + 1.1))))
        dy = swing * t * (math.sin(a) + 0.3 * math.sin(2 * a + 0.8)) + 1.6 * t * t + lag * t**1.4
        light = _light_of(math.cos(a) * min(1.0, 0.3 + t))
        if 0 < gilded < 1 and edge - 3 <= x < edge:
            light = 0  # a bright edge where the gold spreads
        y = PAD * k + max(-PAD * k, min(PAD * k, round(dy * k)))
        out.blit((gold if x < edge else red)[light], (column, y), (src, 0, 1, FLAG_H * k))
    if white > 0:
        v = round(210 * min(1.0, white))
        out.fill((v, v, v, 0), special_flags=pygame.BLEND_RGBA_ADD)
    return out


def _ribbon_image(phase: float, swing: float, gold: bool) -> pygame.Surface:
    """Two thin streamers from the pole's tip, flying to the right."""
    return hd.painted(_paint_ribbon, phase, swing, gold)


def _paint_ribbon(k: int, phase: float, swing: float, gold: bool) -> pygame.Surface:
    pen = _Pen(30, 26, k)
    colors = (BRASS[0], (255, 255, 255)) if gold else (BRASS[1], (240, 90, 80))
    for n, (length, drop) in enumerate(((28, -0.12), (20, 0.02)) if gold else ((28, 0.22), (20, 0.5))):
        for step in range(length * k):
            x = step / k
            t = x / length
            y = 8 + drop * x * 0.7 + (0.6 + swing) * t * math.sin(phase * (1 if n else 2) - x * 0.42 + n * 2)
            shade = colors[n] if math.cos(phase - x * 0.42 + n * 2) > -0.3 else _mix(colors[n], (60, 20, 30), 0.4)
            pen.fill(shade, (x, round(y * k) / k, 1 / k, 2 if t < 0.5 else 1))
    return pen.surf


def banner_image(height: int, phase: float, down: float = 1.0, swing: float = 1.4, white: float = 0.0):
    """The checkpoint's banner hanging from its crossbar, rolled down as far as
    `down` (0..1), with the rest of it still on the roll."""
    return hd.painted(_paint_banner, height, phase, down, swing, white)


def _paint_banner(k: int, height: int, phase: float, down: float, swing: float, white: float) -> pygame.Surface:
    pen = _Pen(CLOTH_W + 2 * PAD, height + 5, k)
    out = pen.surf
    cloth = _cloth("checkpoint", height, k)
    shown = max(0, min(height * k, round(height * k * down)))
    dx: float = 0
    for y in range(shown):
        t = y / (height * k)
        a = phase - y / k * 0.24
        dx = round(k * (swing * t * (math.sin(a) + 0.35 * math.sin(2 * a + 1)) + 1.2 * t))
        out.blit(cloth[_light_of(math.cos(a) * min(1.0, 0.25 + t))], (PAD * k + dx, y), (0, y, CLOTH_W * k, 1))
    if down < 0.97:
        r = 4 if down < 0.55 else 3
        _roll(pen, (PAD + dx / k, shown / k), CLOTH_W, r, ((86, 226, 198), (34, 170, 152), (14, 96, 98)))
    if white > 0:
        v = round(200 * min(1.0, white))
        out.fill((v, v, v, 0), special_flags=pygame.BLEND_RGBA_ADD)
    return out


def _roll(pen: _Pen, pos, width: int, thick: int, colors) -> None:
    """A roll of cloth seen from the front."""
    x, y = pos
    pen.fill(colors[1], (x, y, width, thick))
    pen.fill(colors[0], (x + 1, y, width - 2, 1))
    pen.fill(colors[2], (x, y + thick - 1, width, 1))
    pen.fill(colors[2], (x, y, 1, thick))
    pen.fill(colors[2], (x + width - 1, y, 1, thick))
    if pen.k > 1:  # the layers of the roll at its ends
        for left in (x, x + width - 1):
            pen.fill(colors[1], (left + 0.5, y + 1, 0.5, thick - 2))
        pen.fill(_mix(colors[0], WHITE, 0.4), (x + 2, y + 0.5, width - 4, 0.5))


# Still parts ---------------------------------------------------------------
def _cached(key: tuple, build) -> pygame.Surface:
    img = _CACHE.get(key)
    if img is None:
        img = _CACHE[key] = build()
    return img


def _draw_post(pen: _Pen, x: int, top: int, bottom: int) -> None:
    """A 3 px pole with rope windings and brass bands, on a stone foot."""
    fine = pen.k > 1
    for i in range(3):
        pen.fill(WOOD[i], (x + i, top, 1, bottom - top))
    if fine:  # rounder, with a rim of light
        pen.fill(_mix(WOOD[0], WHITE, 0.25), (x + 0.5, top, 0.5, bottom - top))
        pen.fill(_mix(WOOD[2], (30, 16, 24), 0.4), (x + 2.5, top, 0.5, bottom - top))
    for y in range(top + 9, bottom - 8, 11):  # the grain
        pen.fill(WOOD[2], (x + 1, y, 0.5 if fine else 1, 3))
        if fine:
            pen.fill(WOOD[2], (x + 1.5, y + 4, 0.5, 2.5))
    for y in (top + 1, bottom - 9):
        for i in range(3):
            pen.fill(BRASS[i], (x + i, y, 1, 2))
        if fine:
            pen.fill(_mix(BRASS[2], (60, 30, 20), 0.4), (x, y + 1.5, 3, 0.5))
    for y in range(bottom - 15, bottom - 10, 2):  # windings of cord
        pen.fill(CORD, (x, y, 3, 1))
        if fine:
            pen.fill(_mix(CORD, WHITE, 0.3), (x + 0.5, y, 1, 0.5))
            pen.fill(_mix(CORD, (40, 0, 20), 0.45), (x + 2, y + 0.5, 1, 0.5))
    for n, w in enumerate((7, 11, 13)):  # the foot, in steps
        y = bottom - 5 + (n * 2 if n < 2 else 4)
        left = x + 1 - w // 2
        deep = 2 if n < 2 else 1
        pen.fill(STONE[1], (left, y, w, deep))
        pen.fill(STONE[0], (left, y, w - 2, 0.5 if fine else 1))
        pen.fill(STONE[2], (left + w - 2, y, 2, deep))
        if fine and n < 2:  # joints
            pen.fill(STONE[2], (left, y + 1.5, w, 0.5))
            pen.fill(STONE[2], (left + 2.5 + 3 * n, y + 0.5, 0.5, 1.5))
    pen.fill((104, 150, 74), (x - 4, bottom - 2, 2, 1))  # a little moss
    pen.fill((104, 150, 74), (x + 5, bottom - 4, 1, 1))
    if fine:
        pen.fill((146, 190, 92), (x - 4, bottom - 2, 1, 0.5))
        pen.fill((104, 150, 74), (x - 3.5, bottom - 1, 0.5, 0.5))


def _pole(height: int) -> pygame.Surface:
    def paint(k: int) -> pygame.Surface:
        pen = _Pen(15, height, k)
        _draw_post(pen, 6, 0, height)
        return pen.surf

    return _cached(("pole", height), lambda: hd.painted(paint))


def _star(angle: int) -> pygame.Surface:
    """The brass shuriken on the pole's tip, turned by `angle` (0..89 degrees)."""

    def paint(k: int) -> pygame.Surface:
        surf = pygame.Surface((15 * k, 15 * k), pygame.SRCALPHA)
        mid = (15 * k - 1) / 2
        points = []
        for n in range(8):
            a = math.radians(angle + n * 45)
            r = k * (6.6 if n % 2 == 0 else 2.4)
            points.append((mid + r * math.cos(a), mid + r * math.sin(a)))
        pygame.draw.polygon(surf, BRASS[1], points)
        for n in range(0, 8, 2):  # each blade has a lit and a shaded side
            pygame.draw.polygon(surf, BRASS[0 if n < 4 else 2], [(mid, mid), points[n], points[n - 1]])
        surf.fill(BRASS[2], (6 * k, 6 * k, 3 * k, 3 * k))
        if k > 1:
            surf.fill(BRASS[0], (6 * k, 6 * k, 3 * k - 1, 1))
        surf.fill((60, 34, 20), (7 * k, 7 * k, k, k))
        return surf

    return _cached(("star", angle), lambda: hd.painted(paint))


def _post(height: int) -> pygame.Surface:
    """The checkpoint's post with its crossbar (24 px wide, the post at x 6)."""

    def paint(k: int) -> pygame.Surface:
        pen = _Pen(26, height, k)
        _draw_post(pen, 6, 0, height)
        for i in range(2):
            pen.fill(WOOD[i * 2], (0, 3 + i, 25, 1))
        if k > 1:
            pen.fill(_mix(WOOD[0], WHITE, 0.25), (1, 3, 23, 0.5))
            pen.fill(WOOD[1], (0, 4, 25, 0.5))
        for x in (0, 24):
            pen.fill(BRASS[1], (x, 2, 1, 4))
            if k > 1:
                pen.fill(BRASS[0], (x, 2, 0.5, 2))
        pen.fill(BRASS[0], (6, 0, 2, 1))
        pen.fill(CORD, (5, 3, 1, 3))
        pen.fill(CORD, (9, 3, 1, 3))
        return pen.surf

    return _cached(("post", height), lambda: hd.painted(paint))


def _lantern(lit: bool) -> pygame.Surface:
    def paint(k: int) -> pygame.Surface:
        pen = _Pen(7, 11, k)
        paper = (
            ((255, 250, 210), (255, 206, 104), (240, 146, 58))
            if lit
            else ((150, 148, 150), (116, 114, 124), (84, 82, 98))
        )
        pen.fill((70, 52, 44), (3, 0, 1, 2))
        pen.fill((48, 36, 40), (2, 2, 3, 1))
        if k == 1:
            for y, w in ((3, 5), (4, 7), (5, 7), (6, 7), (7, 5)):
                left = (7 - w) // 2
                pen.fill(paper[1], (left, y, w, 1))
                pen.fill(paper[2], (left + w - 1, y, 1, 1))
                pen.fill(paper[0], (left + 1, y, max(1, w - 4), 1))
            pen.fill(paper[2], (1, 5, 5, 1))  # a rib
        else:
            for row, w in enumerate((4, 6, 7, 7, 7, 7, 7, 6, 5, 4)):
                at, start = 3 + row / 2, (7 - w) / 2
                rib = row % 3 == 2
                pen.fill(_mix(paper[1], paper[2], 0.6 if rib else 0.0), (start, at, w, 0.5))
                pen.fill(paper[2], (start + w - 1, at, 1, 0.5))
                pen.fill(_mix(paper[0], paper[1], 0.6 if rib else 0.0), (start + 1, at, w - 3.5, 0.5))
        pen.fill((48, 36, 40), (2, 8, 3, 1))
        pen.fill(CORD, (3, 9, 1, 2))
        return pen.surf

    return _cached(("lantern", lit), lambda: hd.painted(paint))


def _furled() -> pygame.Surface:
    """The checkpoint's cloth rolled up, faded until it is reached."""

    def paint(k: int) -> pygame.Surface:
        pen = _Pen(CLOTH_W, 5, k)
        _roll(pen, (0, 0), CLOTH_W, 5, ((158, 176, 178), (112, 130, 138), (70, 82, 98)))
        return pen.surf

    return _cached(("furled",), lambda: hd.painted(paint))


def _pillar(color) -> pygame.Surface:
    """A pillar of light, brightest at its foot and in its middle."""

    def build() -> pygame.Surface:
        w, h = 32, 96
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        for y in range(h):
            for x in range(w):
                side = 1 - abs(x - (w - 1) / 2) / (w / 2)
                surf.set_at((x, y), (*color, round(112 * side**1.3 * (y / h) ** 0.8)))
        return surf

    return _cached(("pillar", color), build)


# Effects both share --------------------------------------------------------
def _render_pillar(surf, x, bottom, t: int, length: int, color) -> None:
    if not 0 <= t < length:
        return
    k = t / length
    img = _pillar(color)
    width = max(2, round(img.get_width() * (ease_out_back(clamp01(k * 4)) * (1 - 0.7 * k))))
    img = pygame.transform.scale(img, (width, img.get_height()))
    img.set_alpha(round(255 * (1 - k) ** 1.2))
    surf.blit(img, (round(x - width / 2), bottom - img.get_height()))


def _render_glint(surf, x, y, k: float, reach: float, color=LIGHT) -> None:
    """A star of light that opens and closes as `k` runs from 0 to 1."""
    if not 0 <= k < 1:
        return
    r = round(reach * math.sin(math.pi * k))
    if r < 1:
        return
    gpu_renderer.draw_rect(surf, color, (x - r, y, 2 * r + 1, 1))
    gpu_renderer.draw_rect(surf, color, (x, y - r, 1, 2 * r + 1))
    inner = 1 if r > 5 else 0
    gpu_renderer.draw_rect(surf, WHITE, (x - inner, y - inner, 2 * inner + 1, 2 * inner + 1))


def _render_motes(surf, x, bottom, height: int, t: int, count: int, color) -> None:
    """Lights winding up around the pole."""
    for n in range(count):
        k = (t - n * 3) / 38
        if not 0 <= k < 1:
            continue
        a = n * 2.4 + k * 5.5
        px = x + math.cos(a) * (8 + 9 * k)
        py = bottom - 4 - (height + 8) * ease_out_cubic(k)
        size = 2 if k < 0.6 else 1
        gpu_renderer.draw_rect(surf, WHITE if n % 3 == 0 else color, (round(px), round(py), size, size))


def _solid(game, x: float, y: float) -> bool:
    check = getattr(getattr(game, "tilemap", None), "solid_check", None)
    return bool(check is not None and check((x, y)))


def _wind(game, center) -> int:
    """How hard a flag waves: harder the nearer the ninja is."""
    player = getattr(game, "player", None)
    if player is None:
        return 0
    away = math.dist(player.rect().center, center)
    return 2 if away < NEAR * 0.45 else 1 if away < NEAR else 0


def _mirrored(part: pygame.Surface) -> pygame.Surface:
    return pygame.transform.flip(part, True, False)


def _on_screen(surf, x, y, margin: int = 100) -> bool:
    w, h = surf.get_size()
    return -margin <= x <= w + margin and -margin <= y <= h + margin


# The flag at the end -------------------------------------------------------
class FinishFlag:
    """What one flag of the level shows."""

    def __init__(self, game, rect: pygame.Rect) -> None:
        self.rect = rect
        x, ground = rect.centerx, rect.bottom
        low = any(_solid(game, x + dx, ground - POLE_H - 4) for dx in (-6, 0, 6))
        self.pole_h = POLE_LOW if low else POLE_H
        self.low = self.pole_h - FLAG_H - 13  # the cloth's top edge below the pole's top, waiting

        def blocked(side: int) -> bool:
            return any(_solid(game, x + side * 18, ground - y) for y in range(12, self.pole_h, 12))

        # The cloth flies to the right, or to the left if only that side is free
        self.side = -1 if blocked(1) and not blocked(-1) else 1
        self.raised_at: int | None = None  # the tick it was reached at (without a level end to count)

    @property
    def top(self) -> int:
        """The pole's top (world px)."""
        return self.rect.bottom - self.pole_h

    def age(self, game) -> int | None:
        """Frames since the flag was reached, or None. The level end counts on
        through the hit-stop, the game's tick does not."""
        outro = getattr(game, "outro", None)
        center = getattr(outro, "flag_center", None)
        if outro is not None and center is not None:
            return outro.age if tuple(center) == self.rect.center else None
        if not (getattr(game, "endpoint", False) or getattr(game, "flag_raised", False)):
            self.raised_at = None
            return None
        tick = getattr(game, "tick", 0)
        if self.raised_at is None:
            self.raised_at = tick
        return max(0, tick - self.raised_at)

    def height(self, age: int | None) -> float:
        """The cloth's top edge, in px below the pole's top."""
        if age is None or age < DIP:
            return self.low
        dipped = self.low + 4
        if age < RISE:
            return self.low + 4 * ease_out_cubic((age - DIP) / (RISE - DIP))
        return dipped + (FLAG_HIGH - dipped) * ease_out_back(clamp01((age - RISE) / (SNAP - RISE)), 1.1)

    def render(self, surf, game, offset) -> None:
        x = self.rect.centerx - offset[0]
        bottom = self.rect.bottom - offset[1]
        if not _on_screen(surf, x, bottom):
            return
        top = bottom - self.pole_h
        tick = getattr(game, "tick", 0)
        age = self.age(game)
        if age is not None:
            _render_pillar(surf, x, bottom, age - SNAP + 4, 70, LIGHT)
        surf.blit(_pole(self.pole_h), (x - 7, top))

        step = tick // WAVE_TICKS % PHASES
        settled = SNAP + 44
        gold = age is not None and age >= SNAP
        strength = _wind(game, self.rect.center) if age is None else 1
        # Streamers from the tip, then the cloth
        ribbon = _cached(
            ("ribbon", gold, strength, step),
            lambda: _ribbon_image(math.tau * step / PHASES, SWINGS[strength], gold),
        )
        if age is None or age >= settled:
            img = _cached(
                ("flag", gold, strength, step),
                lambda: flag_image(math.tau * step / PHASES, SWINGS[strength], 1.0 if gold else 0.0),
            )
        else:
            speed = self.height(age) - self.height(age + 1)  # px it climbs this frame
            gust = 1 - clamp01((age - SNAP) / (settled - SNAP))
            img = flag_image(
                math.tau * (tick / WAVE_TICKS / PHASES + age * 0.05 * gust),
                SWINGS[1] + 1.8 * gust,
                gilded=ease_in_out_cubic(clamp01((age - RISE + 1) / (SNAP - RISE))),
                lag=2.2 * speed,
                white=0.8 * (1 - clamp01(age / 9)) + 0.6 * (1 - clamp01(abs(age - SNAP) / 5)),
            )
        for part, y in ((ribbon, top - 7), (img, round(top + self.height(age)) - PAD)):
            if self.side < 0:
                part = hd.derive(pygame.transform.flip(part, True, False), part, _mirrored)
            surf.blit(part, (x + 2 if self.side > 0 else x - 1 - part.get_width(), y))
        # Two brass rings hold the cloth on the pole
        for dy in (2, FLAG_H - 4):
            gpu_renderer.draw_rect(surf, BRASS[1], (x - 2, round(top + self.height(age)) + dy, 5, 2))

        turn = 0.0
        if age is not None and age > RISE:  # the shuriken spins up and runs down
            turn = 1080 * ease_out_cubic(clamp01((age - RISE) / 80))
        star = _star(round(turn / 6) * 6 % 90)
        surf.blit(star, (x - 7, top - 12))

        if age is None:
            _render_glint(surf, x, top - 5, tick % 170 / 18, 4)
        else:
            _render_glint(surf, x, top - 5, (age - SNAP) / 22, 15)
            _render_motes(surf, x, bottom, self.pole_h, age - SNAP, 14, LIGHT)

    def light(self, game) -> tuple:
        """(x, y, radius, how much it shines 0..1) for the world's light."""
        age = self.age(game)
        raised = 0.0 if age is None else clamp01((age - RISE) / (SNAP - RISE))
        return self.rect.centerx + 10 * self.side, self.top + self.height(age) + 9, 50 + 44 * raised, raised


# The checkpoint ------------------------------------------------------------
class CheckpointBanner:
    """What one checkpoint of the level shows."""

    def __init__(self, game, checkpoint) -> None:
        self.checkpoint = checkpoint
        rect = checkpoint.rect
        low = any(_solid(game, rect.x + dx, rect.bottom - POST_H - 2) for dx in (0, 8, 20))
        self.post_h = POST_LOW if low else POST_H
        self.cloth_h = self.post_h - 16
        self.furled = not checkpoint.hoisted
        self.hoisted_at: int | None = None  # the tick it was seen to be hoisted at

    def age(self, game) -> int | None:
        """Ticks since it was hoisted (long ago if that was before a respawn), or None."""
        if not self.checkpoint.hoisted:
            self.furled, self.hoisted_at = True, None
            return None
        tick = getattr(game, "tick", 0)
        if self.furled:
            self.furled, self.hoisted_at = False, tick
        if self.hoisted_at is None or tick < self.hoisted_at:
            return 9999
        return tick - self.hoisted_at

    def render(self, surf, game, offset) -> None:
        rect = self.checkpoint.rect
        x = rect.x + 4 - offset[0]  # the post's left edge
        bottom = rect.bottom - offset[1]
        if not _on_screen(surf, x, bottom):
            return
        top = bottom - self.post_h
        tick = getattr(game, "tick", 0)
        age = self.age(game)
        snap = UNTIE + round(UNROLL * 0.36)  # the cloth first runs out (ease_out_bounce)
        if age is not None:
            _render_pillar(surf, x + 5, bottom, age - snap + 3, 54, (140, 255, 226))

        # The cloth hangs from the bar, right of the post; the lantern left of it
        cloth_at = (x + 5 - PAD, top + 5)
        step = tick // WAVE_TICKS % PHASES
        if age is None or age < UNTIE:
            shake = 0 if age is None else (1 if age % 2 else -1)
            surf.blit(_furled(), (x + 5 + shake, top + 5))
            for cx in (3, 9):
                gpu_renderer.draw_rect(surf, CORD, (x + 5 + cx + shake, top + 4, 1, 7))
            sway = round(1.2 * math.sin(tick * 0.05))
            gpu_renderer.draw_rect(surf, CORD, (x + 8 + shake, top + 10, 1, 3))
            gpu_renderer.draw_rect(surf, CORD, (x + 8 + shake + sway, top + 13, 1, 2))
        elif age < UNTIE + UNROLL + 30:
            t = age - UNTIE
            gust = 1 - clamp01((t - snap) / 40)
            surf.blit(
                banner_image(
                    self.cloth_h,
                    math.tau * (tick / WAVE_TICKS / PHASES + 0.035 * t * gust),
                    ease_out_bounce(clamp01(t / UNROLL)),
                    1.4 + 2.2 * gust,
                    0.75 * (1 - clamp01(abs(age - snap) / 6)),
                ),
                cloth_at,
            )
            if t < 24:  # the cut cord drops
                for n, cx in enumerate((3, 9)):
                    y = min(bottom - 4, top + 9 + 0.16 * t * t)
                    gpu_renderer.draw_rect(surf, CORD, (round(x + 5 + cx + (n - 0.5) * t * 0.7), round(y), 1, 4))
        else:
            surf.blit(
                _cached(
                    ("checkpoint", self.cloth_h, step), lambda: banner_image(self.cloth_h, math.tau * step / PHASES)
                ),
                cloth_at,
            )
        surf.blit(_post(self.post_h), (x - 6, top))
        lit = age is not None and (age > snap + 8 or (age > snap and age % 3 == 0))  # flickers on
        swing = math.sin(tick * 0.06) * (0.9 if age is None or age > 60 else 0.9 + 2 * (1 - age / 60))
        surf.blit(_lantern(lit), (x - 7 + round(swing), top + 5))

        if age is None:
            _render_glint(surf, x + 1, top, tick % 210 / 16, 3, (190, 220, 235))
        else:
            _render_glint(surf, x + 11, top + 14, (age - snap) / 20, 11, (190, 255, 236))
            _render_motes(surf, x + 5, bottom, self.post_h - 8, age - snap, 10, (150, 255, 228))

    def light(self, game) -> tuple:
        """(x, y, how much it shines 0..1) for the world's light."""
        rect = self.checkpoint.rect
        age = self.age(game)
        shine = 0.0 if age is None else clamp01((age - UNTIE) / 20)
        return rect.x + 4, rect.bottom - self.post_h + 12, shine


# The level's banners -------------------------------------------------------
def _views(game, name: str, source, make) -> list:
    """The drawn side of `source` (a list the level load makes anew), kept on the game."""
    if not source:
        return []
    cached = getattr(game, name, None)
    if cached is None or cached[0] is not source:
        cached = (source, [make(game, item) for item in source])
        setattr(game, name, cached)
    return cached[1]


def finish_flags(game) -> list[FinishFlag]:
    return _views(game, "_finish_flags", getattr(game, "flags", None), FinishFlag)


def checkpoint_banners(game) -> list[CheckpointBanner]:
    return _views(game, "_checkpoint_banners", getattr(game, "checkpoints", None), CheckpointBanner)


def render(surf, game, offset) -> None:
    for checkpoint in checkpoint_banners(game):
        checkpoint.render(surf, game, offset)
    for flag in finish_flags(game):
        flag.render(surf, game, offset)


__all__ = [
    "FinishFlag",
    "CheckpointBanner",
    "finish_flags",
    "checkpoint_banners",
    "flag_image",
    "banner_image",
    "render",
    "POLE_H",
    "POST_H",
    "RISE",
    "SNAP",
]
