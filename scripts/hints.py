"""Control hints: a panel at the bottom of the screen in the tutorial levels.

A map lists its hints in map_data["hints"], each a box of tiles and the key
of its text in data/strings.json:

    {"box": [x0, y0, x1, y1], "text": "hint.jump"}

While the center of the player's hitbox is inside a box (tiles x0..x1,
y0..y1, inclusive), the hint is shown; the first box that holds the player
wins. Levels without hints show nothing. Built levels place them with
`Level.hint` (tools/worlds/builder.py), hand-drawn maps by hand.

A hint's text has one line per "\\n": the first, the move and its keys, is
drawn large; the others, a tip, small under it. An action in square
brackets ("[jump]", "[dash]", "[pause_toggle]") is drawn as the key caps of
the keys that do it: the moves from keyboardManager.CONTROLS (the keys
single player reads), the rest from settings.key_bindings (GameState first,
then PauseState), so a hint always names keys that work; "[left+right]"
pairs the keys of two actions ("A D" and the arrows). An upper-case word in
brackets ("[X]") is a key cap with that label. LEFT, RIGHT, UP and DOWN are
drawn as arrows. `render_hint` draws the panel at the game's base
resolution; Renderer._hint scales it, places it and fades it in and out.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

import pygame

BIG, SMALL = 16, 8  # font sizes of the first line and of the others (the pixel font is 8 px a step)
KEY_LABEL = 8  # font size of a key cap's label
PAD_X, PAD_Y, GAP = 10, 6, 4  # panel padding and the space between lines
PANEL = (14, 20, 36, 205)
PANEL_EDGE = (255, 255, 255, 46)
TEXT = (246, 244, 236)
TIP = (176, 198, 216)
CAP_FACE = (236, 231, 214)
CAP_SIDE = (122, 116, 104)
CAP_EDGE = (34, 30, 40)
ARROWS = {"LEFT", "RIGHT", "UP", "DOWN"}
KEY_LABELS = {"escape": "ESC", "return": "ENTER", "left shift": "SHIFT", "right shift": "SHIFT"}
BINDING_STATES = ("GameState", "PauseState")

_TOKEN = re.compile(r"\[([A-Za-z0-9_+]+)\]")


def key_label(key: int) -> str:
    name = pygame.key.name(key)
    return KEY_LABELS.get(name, name.upper())


def bound_keys(action: str) -> List[str]:
    """Labels of the keys bound to `action` (see the module doc)."""
    from scripts.keyboardManager import CONTROLS
    from scripts.settings import settings

    if action in CONTROLS:
        return [key_label(k) for k in CONTROLS[action]]
    for state in BINDING_STATES:
        keys = settings.key_bindings.get(state, {}).get(action)
        if keys:
            return [key_label(k) for k in keys]
    return [action.upper()]


def key_groups(token: str) -> List[List[str]]:
    """The key caps of a bracketed token, in groups to show side by side:
    one group per key of an action, or per pair of keys of "a+b"."""
    if token.isupper() or token.isdigit():
        return [[token]]
    columns = [bound_keys(action) for action in token.split("+")]
    return [list(group) for group in zip(*columns)]


def active_hint(tilemap, player) -> Optional[str]:
    """The text key of the hint whose box holds the player, or None."""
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


def _arrow(surf: pygame.Surface, rect: pygame.Rect, direction: str) -> None:
    cx, cy = rect.center
    r = max(2, min(rect.w, rect.h) // 4)
    points = {
        "LEFT": [(cx - r, cy), (cx + r - 1, cy - r), (cx + r - 1, cy + r)],
        "RIGHT": [(cx + r, cy), (cx - r + 1, cy - r), (cx - r + 1, cy + r)],
        "UP": [(cx, cy - r), (cx - r, cy + r - 1), (cx + r, cy + r - 1)],
        "DOWN": [(cx, cy + r), (cx - r, cy - r + 1), (cx + r, cy - r + 1)],
    }[direction]
    pygame.draw.polygon(surf, CAP_EDGE, points)


def _key_cap(label: str, height: int) -> pygame.Surface:
    """A keyboard key `height` px tall (its side included) with `label` on it."""
    font = _font(KEY_LABEL)
    text = None if label in ARROWS else font.render(label, False, CAP_EDGE)
    w = max(height, (text.get_width() if text else 0) + 8)
    cap = pygame.Surface((w, height), pygame.SRCALPHA)
    side = 2
    pygame.draw.rect(cap, CAP_EDGE, cap.get_rect(), border_radius=3)
    pygame.draw.rect(cap, CAP_SIDE, cap.get_rect().inflate(-2, -2), border_radius=2)
    face = pygame.Rect(1, 1, w - 2, height - 2 - side)
    pygame.draw.rect(cap, CAP_FACE, face, border_radius=2)
    if text is None:
        _arrow(cap, face, label)
    else:
        cap.blit(text, text.get_rect(center=face.center))
    return cap


def _line(text: str, size: int, color) -> pygame.Surface:
    """One line of a hint: its words with the [KEY]s drawn as key caps."""
    font = _font(size)
    cap_h = size + 4 if size >= BIG else size + 6
    small = _font(KEY_LABEL)
    parts: List[pygame.Surface] = []
    for i, piece in enumerate(_TOKEN.split(text)):
        if i % 2:  # keys
            for g, group in enumerate(key_groups(piece)):
                if g:
                    parts.append(small.render("/", False, TIP))
                parts.extend(_key_cap(label, cap_h) for label in group)
        elif piece:
            parts.append(font.render(piece, False, color))
    h = max([p.get_height() for p in parts] or [size])
    line = pygame.Surface((sum(p.get_width() for p in parts) + 2 * (len(parts) - 1), h), pygame.SRCALPHA)
    x = 0
    for p in parts:
        line.blit(p, (x, (h - p.get_height()) // 2))
        x += p.get_width() + 2
    return line


def render_hint(text: str) -> pygame.Surface:
    """The panel of a hint's text at base resolution (see the module doc)."""
    lines = [_line(row, BIG if i == 0 else SMALL, TEXT if i == 0 else TIP) for i, row in enumerate(text.split("\n"))]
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
