"""Control hints: a panel at the bottom of the screen in the tutorial levels.

A map lists its hints in map_data["hints"], each a box of tiles and the key
of its text in data/strings.json:

    {"box": [x0, y0, x1, y1], "text": "hint.jump"}

While the center of the player's hitbox is inside a box (tiles x0..x1,
y0..y1, inclusive), the hint is shown; the first box that holds the player
wins. Levels without hints show nothing. The editor places them. With
"show" a shadow makes the move for a player who stays (scripts/lessons.py).

A hint's text has one line per "\\n": the first, the move and its keys, is
drawn large; the others, a tip, small under it. An action in square brackets
("[jump]", "[dash]", "[pause_toggle]") is drawn as the keys bound to it
(scripts/bindings.py), the table the game plays the keys from, so a hint always
names the keys that work (a tip only the first); while a controller is in use (scripts/input_devices.py),
as the first of its buttons. "[left+right]" pairs the keys of two actions ("A D"
and the arrows). An upper-case word in brackets ("[X]") is a key cap with that
label. scripts/input_glyphs.py draws the caps and buttons. `render_hint` draws
the panel at the game's base resolution; Renderer._hint scales it, places it
and fades it in and out.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

import pygame

from scripts import bindings, input_glyphs
from scripts.input_devices import KEYBOARD, action_inputs, device_in_use
from scripts.input_glyphs import Glyph

BIG, SMALL = 16, 8  # font sizes of the first line and of the others (the pixel font is 8 px a step)
PAD_X, PAD_Y, GAP = 10, 6, 4  # panel padding and the space between lines
ROOM = (640 - 32, 60)  # the largest panel at the base resolution
BUBBLE = "hint.bubble"  # the text the game shows by itself, in co-op
PANEL = (14, 20, 36, 205)
PANEL_EDGE = (255, 255, 255, 46)
TEXT = (246, 244, 236)
TIP = (176, 198, 216)

_TOKEN = re.compile(r"\[([A-Za-z0-9_+]+)\]")


def bound_glyphs(action: str, device: Optional[str] = None) -> List[Glyph]:
    """The keys, or the first button, bound to `action` ("?" if there is none), on `device`
    (KEYBOARD or a controller family; None: the one in use)."""
    pad = (device or device_in_use()) != KEYBOARD
    if pad and action in ("left", "right"):
        return ["pad:stick"] if action == "left" else []  # one stick for "[left+right]"
    inputs, family = action_inputs(action, device=device)
    glyphs = [input_glyphs.glyph_of(i, family) for i in inputs] or ["?"]
    return glyphs[:1] if pad else glyphs


def key_groups(token: str, device: Optional[str] = None) -> List[List[Glyph]]:
    """The key caps of a bracketed token, in groups to show side by side:
    one group per key of an action, or per pair of keys of "a+b"."""
    if token.isupper() or token.isdigit():
        return [[token]]
    columns = [bound_glyphs(action, device) for action in token.split("+")]
    return [list(group) for group in zip(*[c for c in columns if c])]


def active_hint(tilemap, player) -> Optional[str]:
    """The text key of the hint whose box holds the player, or None."""
    if getattr(player, "bubble", False) is True:  # co-op (scripts/bubble.py)
        return BUBBLE
    hints = getattr(tilemap, "hints", None)
    if not hints or player is None:
        return None
    ts = getattr(tilemap, "tile_size", 16)
    cx, cy = player.rect().center
    tx, ty = cx // ts, cy // ts
    for hint in hints:
        x0, y0, x1, y1 = hint["box"]
        if x0 <= tx <= x1 and y0 <= ty <= y1:
            return hint["text"]
    return None


def _font(size: int) -> pygame.font.Font:
    from scripts.ui import UI

    return UI.get_font(size)


def _line(text: str, size: int, color, device: Optional[str] = None) -> pygame.Surface:
    """One line of a hint: its words with the [KEY]s drawn as key caps."""
    font = _font(size)
    cap_h = size + 4 if size >= BIG else size + 6
    small = _font(SMALL)
    parts: List[pygame.Surface] = []
    for i, piece in enumerate(_TOKEN.split(text)):
        if i % 2:  # keys
            groups = key_groups(piece, device)
            for g, group in enumerate(groups if size >= BIG else groups[:1]):  # a tip names one key
                if g:
                    parts.append(small.render("/", False, TIP))
                parts.extend(input_glyphs.draw(glyph, cap_h) for glyph in group)
        elif piece:
            parts.append(font.render(piece, False, color))
    h = max([p.get_height() for p in parts] or [size])
    w = sum(p.get_width() + 2 for p in parts) - 2 if parts else 0
    line = pygame.Surface((w, h), pygame.SRCALPHA)
    x = 0
    for p in parts:
        line.blit(p, (x, (h - p.get_height()) // 2))
        x += p.get_width() + 2
    return line


def render_hint(text: str, device: Optional[str] = None) -> pygame.Surface:
    """The panel of a hint's text at base resolution (see the module doc)."""
    rows = text.split("\n")
    lines = [_line(row, BIG if i == 0 else SMALL, TEXT if i == 0 else TIP, device) for i, row in enumerate(rows)]
    w = max(line.get_width() for line in lines) + 2 * PAD_X
    h = sum(line.get_height() for line in lines) + GAP * (len(lines) - 1) + 2 * PAD_Y
    panel = pygame.Surface((w, h), pygame.SRCALPHA)
    pygame.draw.rect(panel, PANEL, panel.get_rect(), border_radius=5)
    pygame.draw.rect(panel, PANEL_EDGE, panel.get_rect(), width=1, border_radius=5)
    y = PAD_Y
    for line in lines:
        panel.blit(line, ((w - line.get_width()) // 2, y))
        y += line.get_height() + GAP
    return panel


def unknown_actions(text: str) -> List[str]:
    """The names in square brackets that are neither an action nor a key cap."""
    names = [name for token in _TOKEN.findall(text) for name in token.split("+")]
    return [name for name in names if not (name.isupper() or name.isdigit() or name in bindings.ACTIONS)]


def too_large(text: str) -> str:
    """What is wrong with the size of a hint, whatever the player holds in his hands ("": nothing)."""
    panels = [render_hint(text, device) for device in (KEYBOARD, *bindings.DEFAULT_PADS)]
    wide, high = (max(size) for size in zip(*(panel.get_size() for panel in panels)))
    if wide > ROOM[0]:
        return f"{wide - ROOM[0]} px too wide for the screen"
    return "" if high <= ROOM[1] else "too many lines"


class HintFader:
    """Which hint is on screen and how opaque: a new hint fades in, a hint the
    player has left fades out before the next one fades in."""

    STEP = 34  # alpha per frame: about 8 frames from nothing to full

    def __init__(self) -> None:
        self.key: Optional[str] = None
        self.alpha = 0

    def update(self, target: Optional[str]) -> Tuple[Optional[str], int]:
        if self.key is None:
            self.key, self.alpha = target, 0
            if target is None:
                return None, 0
        if target == self.key:
            self.alpha = min(255, self.alpha + self.STEP)
        else:
            self.alpha -= self.STEP
            if self.alpha <= 0:
                self.key, self.alpha = target, 0
        return self.key, self.alpha
