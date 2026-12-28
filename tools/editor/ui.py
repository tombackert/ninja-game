"""How the level editor looks: theme, fonts and the controls its panels are made of.

The window is drawn anew every frame, straight at its own resolution. `Ui` draws
a control and remembers the place where it was (`Hit`): what a click, the wheel
or a drag there does. So a panel is one function that draws it, and there is
nothing to keep in step.

    y = ui.heading(x, y, w, "Sky")
    ui.button(rect, "Undo", editor.undo, tip="Undo (Cmd Z)", enabled=bool(steps))
    ui.number(rect, "Width", "3 tiles", lambda steps: ...)

Zooms are multiples of 1/16: a tile is a whole number of screen pixels.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Sequence

import pygame

TS = 16
ZOOM_STEP = 1 / 16  # a tile is 16 * zoom screen pixels: whole pixels
MIN_ZOOM = 1 / 16
MAX_ZOOM = 8.0
DEFAULT_ZOOM = 2.0

# --- theme -----------------------------------------------------------------------
BG = (22, 24, 29)
PANEL = (30, 33, 40)
PANEL_2 = (38, 42, 51)
PANEL_3 = (48, 53, 64)
BORDER = (58, 63, 75)
TEXT = (230, 233, 240)
DIM = (150, 157, 172)
FAINT = (105, 112, 128)
ACCENT = (82, 150, 255)
ACCENT_DIM = (44, 78, 132)
OK = (84, 204, 126)
WARN = (242, 184, 64)
ERR = (238, 86, 86)
CANVAS = (196, 220, 238)  # sky behind the map
GRID = (0, 0, 0, 22)
CURSOR = (255, 255, 255)

UI_FONTS = "sfprotext,helveticaneue,segoeui,helvetica,arial"
MONO_FONTS = "menlo,sfmono,consolas,dejavusansmono"


def clamp_zoom(z: float) -> float:
    z = round(z / ZOOM_STEP) * ZOOM_STEP
    return max(MIN_ZOOM, min(MAX_ZOOM, z))


def zoom_label(z: float) -> str:
    pct = z * 100
    return f"{pct:.0f} %" if pct >= 10 else f"{pct:.1f} %"


def scale_image(img: pygame.Surface, size: tuple) -> pygame.Surface:
    """Pixel art scaled to `size`: sharp pixels when enlarged, smoothed when shrunk."""
    w, h = max(1, size[0]), max(1, size[1])
    if (w, h) == img.get_size():
        return img
    if w < img.get_width() or h < img.get_height():
        src = img if img.get_bitsize() in (24, 32) else img.convert_alpha()
        return pygame.transform.smoothscale(src, (w, h))
    return pygame.transform.scale(img, (w, h))


class Fonts:
    """System fonts at the window's resolution, and a cache of rendered text."""

    def __init__(self):
        pygame.font.init()
        self.small = self._font(UI_FONTS, 13)
        self.ui = self._font(UI_FONTS, 15)
        self.bold = self._font(UI_FONTS, 15, bold=True)
        self.title = self._font(UI_FONTS, 17, bold=True)
        self.mono = self._font(MONO_FONTS, 13)
        self.tiny = self._font(UI_FONTS, 10)
        self.big = self._font(UI_FONTS, 24, bold=True)
        self._cache: OrderedDict = OrderedDict()

    @staticmethod
    def _font(names: str, size: int, bold: bool = False) -> pygame.font.Font:
        try:
            font = pygame.font.SysFont(names, size, bold=bold)
        except Exception:  # no system font list (some headless setups)
            font = pygame.font.Font(None, size + 4)
            font.set_bold(bold)
        return font

    def text(self, s: str, font: pygame.font.Font | None = None, color=TEXT) -> pygame.Surface:
        font = font or self.ui
        key = (s, id(font), color)
        img = self._cache.get(key)
        if img is None:
            img = font.render(s, True, color)
            self._cache[key] = img
            if len(self._cache) > 2000:
                self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(key)
        return img


def draw_text(surf, fonts: Fonts, s: str, pos, font=None, color=TEXT, anchor: str = "topleft") -> pygame.Rect:
    img = fonts.text(s, font, color)
    r = img.get_rect(**{anchor: pos})
    surf.blit(img, r)
    return r


def fit_text(fonts: Fonts, s: str, font, width: int) -> str:
    """`s`, cut with an ellipsis to fit `width` px."""
    if font.size(s)[0] <= width:
        return s
    while s and font.size(s + "…")[0] > width:
        s = s[:-1]
    return s + "…"


def key_chip_width(fonts: Fonts, label: str) -> int:
    return fonts.small.size(label)[0] + 12


def key_chip(surf, fonts: Fonts, label: str, pos) -> pygame.Rect:
    """A keyboard key drawn as a small rounded chip; returns its rect."""
    img = fonts.text(label, fonts.small, TEXT)
    r = pygame.Rect(pos[0], pos[1], img.get_width() + 12, img.get_height() + 4)
    pygame.draw.rect(surf, PANEL_3, r, border_radius=4)
    pygame.draw.rect(surf, BORDER, r, 1, border_radius=4)
    surf.blit(img, img.get_rect(center=r.center))
    return r


# --- controls --------------------------------------------------------------------


@dataclass
class Hit:
    """A place on the window that reacts to the mouse."""

    rect: pygame.Rect
    click: Callable[[], Any] | None = None
    tip: str = ""
    wheel: Callable[[int], Any] | None = None  # steps up (+) or down (-)
    roll: Callable[[int], Any] | None = None  # or, for what scrolls: px up (+) or down (-)
    drag: Callable[[tuple], Any] | None = None  # called with the mouse while the button is held
    cursor: str = ""  # "text": a field to type in
    keeps: bool = False  # what is being typed goes on


# What Cmd does in a text: all of it, copy, cut, paste, to its ends, away with the line, done
CMD_KEYS = {getattr(pygame, f"K_{k}") for k in "a c x v LEFT RIGHT HOME END BACKSPACE DELETE RETURN KP_ENTER".split()}


class TextField:
    """The text that is being typed: one field at a time has the keys."""

    def __init__(self, key: str, text: str, done: Callable[[str], Any], lines: bool = False, live: bool = False):
        self.key = key
        self.text = text
        self.start = text
        self.done = done
        self.lines = lines  # Return starts a new line, Cmd Return is done
        self.live = live  # `done` after every key (a search)
        self.at = len(text)
        self.mark: int | None = 0 if text else None  # the other end of what is selected

    def _span(self) -> tuple | None:
        if self.mark is None or self.mark == self.at:
            return None
        return min(self.mark, self.at), max(self.mark, self.at)

    def insert(self, new: str) -> None:
        span = self._span() or (self.at, self.at)
        self.text = self.text[: span[0]] + new + self.text[span[1] :]
        self.at = span[0] + len(new)
        self.mark = None

    @staticmethod
    def leaves(event) -> bool:
        """A key with Cmd that means nothing in a text: it is for the editor."""
        return bool(event.mod & (pygame.KMOD_META | pygame.KMOD_CTRL)) and event.key not in CMD_KEYS

    def key_down(self, event) -> str:
        """Act on a key: "" goes on, "done" and "cancel" end the typing."""
        k = event.key
        cmd = event.mod & (pygame.KMOD_META | pygame.KMOD_CTRL)
        shift = event.mod & pygame.KMOD_SHIFT
        before = self.text
        if k == pygame.K_ESCAPE:
            return "cancel"
        if k in (pygame.K_RETURN, pygame.K_KP_ENTER):
            if not self.lines or cmd:
                return "done"
            self.insert("\n")
        elif k == pygame.K_TAB:
            return "done"
        elif cmd and k == pygame.K_a:
            self.mark, self.at = 0, len(self.text)
        elif cmd and k in (pygame.K_c, pygame.K_x):
            span = self._span()
            if span:
                to_clipboard(self.text[span[0] : span[1]])
                if k == pygame.K_x:
                    self.insert("")
        elif cmd and k == pygame.K_v:
            text = from_clipboard()
            self.insert(text if self.lines else " ".join(text.split()))
        elif k in (pygame.K_BACKSPACE, pygame.K_DELETE):
            if self._span():
                self.insert("")
            elif k == pygame.K_BACKSPACE and self.at:
                word = self.text[: self.at].rstrip().rfind(" ") + 1 if event.mod & pygame.KMOD_ALT else self.at - 1
                self.mark = 0 if cmd else word
                self.insert("")
            elif k == pygame.K_DELETE and self.at < len(self.text):
                self.mark = self.at + 1
                self.insert("")
        elif k in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_HOME, pygame.K_END):
            old = self.at
            if k == pygame.K_HOME or (cmd and k == pygame.K_LEFT):
                self.at = 0
            elif k == pygame.K_END or (cmd and k == pygame.K_RIGHT):
                self.at = len(self.text)
            else:
                self.at = max(0, min(len(self.text), self.at + (1 if k == pygame.K_RIGHT else -1)))
            self.mark = (old if self.mark is None else self.mark) if shift else None
        elif not cmd and event.unicode and event.unicode.isprintable():
            self.insert(event.unicode)
        if self.live and self.text != before:
            self.done(self.text)
        return ""


def to_clipboard(text: str) -> None:
    try:
        pygame.scrap.put_text(text)
    except (pygame.error, AttributeError):  # no clipboard here (headless)
        _own_clipboard[:] = [text]


def from_clipboard() -> str:
    try:
        return pygame.scrap.get_text()
    except (pygame.error, AttributeError):
        return _own_clipboard[0] if _own_clipboard else ""


_own_clipboard: list = []


class Ui:
    """The window's controls of one frame."""

    def __init__(self, fonts: Fonts):
        self.fonts = fonts
        self.surf: pygame.Surface = pygame.Surface((1, 1))
        self.mouse = (0, 0)
        self.hits: list[Hit] = []
        self.typing: TextField | None = None
        self.held: Hit | None = None  # a control that is being dragged
        self.clip: pygame.Rect | None = None  # controls outside of it do not react
        self.blocked = False  # something lies over what is drawn now (a menu, a page)
        self._shown_field = ""

    # --- the frame -----------------------------------------------------------------
    def begin(self, surf: pygame.Surface, mouse: tuple) -> None:
        self.surf, self.mouse = surf, mouse
        self.hits = []
        self.clip = None
        self.blocked = False
        if self.typing is not None and self._shown_field != self.typing.key:
            self.blur()  # the panel it was on is gone
        self._shown_field = ""

    def cover(self) -> None:
        """What was drawn so far is behind something: it does not react any more."""
        self.hits = []

    def hit(self, rect: pygame.Rect, click=None, tip: str = "", **more) -> bool:
        """Remember a place that reacts; True while the mouse is over it."""
        rect = pygame.Rect(rect)
        if self.clip is not None:
            rect = rect.clip(self.clip)
            if not (rect.w and rect.h):
                return False
        self.hits.append(Hit(rect, click, tip, **more))
        return rect.collidepoint(self.mouse)

    def over(self, rect: pygame.Rect) -> bool:
        if self.clip is not None and not self.clip.collidepoint(self.mouse):
            return False
        return rect.collidepoint(self.mouse)

    def at(self, pos: tuple) -> Hit | None:
        """The topmost control at `pos`."""
        return next((h for h in reversed(self.hits) if h.rect.collidepoint(pos)), None)

    # --- the mouse and the keys --------------------------------------------------------
    def press(self, pos: tuple) -> bool:
        """The left button on the controls; True if one was there."""
        hit = self.at(pos)
        if self.typing is not None and (hit is None or not (hit.keeps or hit.cursor == "text")):
            self.blur()
        if hit is None:
            return False
        if hit.drag is not None:
            self.held = hit
            hit.drag(pos)
        if hit.click is not None:
            hit.click()
        return True

    def drag_to(self, pos: tuple) -> bool:
        if self.held is None or self.held.drag is None:
            return False
        self.held.drag(pos)
        return True

    def release(self) -> bool:
        held, self.held = self.held, None
        return held is not None

    def wheel(self, pos: tuple, steps: int, px: int) -> bool:
        """The wheel over a control: whole steps of it, or how far that scrolls."""
        for hit in reversed(self.hits):
            if (hit.wheel is None and hit.roll is None) or not hit.rect.collidepoint(pos):
                continue
            if hit.roll is not None:
                hit.roll(px)
            elif hit.wheel is not None and steps:
                hit.wheel(steps)
            return True
        return False

    def type_key(self, event) -> bool:
        """Give a key to the field that is being typed in; True if there is one."""
        if self.typing is None:
            return False
        end = self.typing.key_down(event)
        if end == "done":
            self.blur()
        elif end == "cancel":
            field, self.typing = self.typing, None
            if field.live:
                field.done(field.start)
        return True

    def focus(self, field: TextField) -> None:
        """The keys go to `field` from now on."""
        self.blur()
        self.typing = field
        self._shown_field = field.key

    def blur(self) -> None:
        """The typing is over: its text counts."""
        field, self.typing = self.typing, None
        if field is not None and not field.live and field.text != field.start:
            field.done(field.text)

    # --- drawing -------------------------------------------------------------------------
    def text(
        self, s: str, pos, font=None, color=TEXT, anchor: str = "topleft", width: int | None = None
    ) -> pygame.Rect:
        font = font or self.fonts.ui
        if width is not None:
            s = fit_text(self.fonts, s, font, width)
        return draw_text(self.surf, self.fonts, s, pos, font, color, anchor)

    def paragraph(self, s: str, x: int, y: int, w: int, font=None, color=DIM, lines: int = 99) -> int:
        """`s` broken to `w` px; the y after it."""
        font = font or self.fonts.small
        rows = wrap_text(font, s, w)
        for i, row in enumerate(rows[:lines]):
            if i == lines - 1 and len(rows) > lines:
                row = fit_text(self.fonts, row + " …", font, w)
            self.text(row, (x, y), font, color)
            y += font.get_linesize()
        return y

    def panel(self, rect: pygame.Rect, color=PANEL_2, radius: int = 8, border=None) -> None:
        pygame.draw.rect(self.surf, color, rect, border_radius=radius)
        if border is not None:
            pygame.draw.rect(self.surf, border, rect, 1, border_radius=radius)

    def heading(self, x: int, y: int, w: int, title: str, right: str = "") -> int:
        self.text(title.upper(), (x, y), self.fonts.small, FAINT)
        if right:
            self.text(right, (x + w, y), self.fonts.small, FAINT, "topright")
        return y + 22

    def button(
        self,
        rect: pygame.Rect,
        label: str,
        action,
        *,
        active: bool = False,
        tip: str = "",
        font=None,
        enabled: bool = True,
        icon: Callable | None = None,
        key: str = "",
        strong: bool = False,
        anchor: str = "center",
        keeps: bool = False,
    ) -> None:
        """A button; `icon` draws its picture into a rect, `key` shows its shortcut small, with
        `keeps` the typing goes on when it is pressed."""
        hover = self.over(rect) and enabled
        fill = ACCENT if strong else ACCENT_DIM if active else PANEL_3 if hover else PANEL_2
        pygame.draw.rect(self.surf, fill, rect, border_radius=6)
        edge = ACCENT if active or strong else BORDER
        pygame.draw.rect(self.surf, tuple(min(255, c + 30) for c in edge) if hover else edge, rect, 1, border_radius=6)
        color = TEXT if enabled else FAINT
        font = font or self.fonts.small
        if icon is not None:
            side = min(rect.h - 8, 22)
            box = pygame.Rect(0, 0, side, side)
            box.center = rect.center if not label else (rect.x + 8 + side // 2, rect.centery)
            icon(self.surf, box, color)
            if label:
                self.text(label, (box.right + 7, rect.centery), font, color, "midleft")
        elif anchor == "center":
            self.text(fit_text(self.fonts, label, font, rect.w - 8), rect.center, font, color, "center")
        else:
            self.text(label, (rect.x + 10, rect.centery), font, color, "midleft", rect.w - 20)
        if key:
            self.text(key, (rect.right - 5, rect.bottom - 2), self.fonts.tiny, FAINT, "bottomright")
        if enabled:
            self.hit(rect, action, tip, keeps=keeps)

    def tabs(self, rect: pygame.Rect, names: Sequence[tuple], current: str, pick: Callable[[str], Any]) -> None:
        """A row of tabs: (id, label, tip) each."""
        self.panel(rect, PANEL_2)
        w = (rect.w - 6) / len(names)
        for i, (name, label, tip) in enumerate(names):
            r = pygame.Rect(round(rect.x + 3 + i * w), rect.y + 3, round(w) - 2, rect.h - 6)
            on = name == current
            if on or self.over(r):
                pygame.draw.rect(self.surf, ACCENT if on else PANEL_3, r, border_radius=6)
            self.text(label, r.center, self.fonts.small if w < 90 else self.fonts.bold, TEXT if on else DIM, "center")
            self.hit(r, None if on else (lambda n=name: pick(n)), tip)

    def number(
        self,
        rect: pygame.Rect,
        label: str,
        value: str,
        step: Callable[[int], Any],
        *,
        tip: str = "",
        dim: bool = False,
        share: float | None = None,
        slide: Callable[[float], Any] | None = None,
    ) -> None:
        """A setting with - and +; the wheel over it steps too. With `share` (0-1) and
        `slide` its bar can be dragged."""
        f = self.fonts
        hover = self.over(rect)
        self.panel(rect, PANEL_3 if hover else PANEL_2, 6)
        if share is not None:
            bar = pygame.Rect(rect.x + 8, rect.bottom - 5, rect.w - 76, 2)
            pygame.draw.rect(self.surf, BORDER, bar)
            pygame.draw.rect(self.surf, ACCENT, (bar.x, bar.y, round(bar.w * max(0.0, min(1.0, share))), 2))
        minus = pygame.Rect(rect.right - 58, rect.y + 3, 26, rect.h - 6)
        plus = pygame.Rect(rect.right - 30, rect.y + 3, 26, rect.h - 6)
        self.text(label, (rect.x + 10, rect.centery), f.small, DIM, "midleft")
        self.text(value, (minus.x - 8, rect.centery), f.bold, DIM if dim else TEXT, "midright")
        drag = None
        if slide is not None:
            span = rect.w - 76

            def drag(pos):
                return slide(max(0.0, min(1.0, (pos[0] - rect.x - 8) / span)))

        self.hit(rect, None, tip, wheel=step, drag=drag)
        for r, sign, way in ((minus, "−", -1), (plus, "+", 1)):
            self.button(r, sign, lambda way=way: step(way), tip=tip, font=f.bold)

    def choice(self, x: int, y: int, w: int, label: str, options: Sequence[tuple], value, pick, tip: str = "") -> int:
        """One of a few: (value, label) each, as many in a row as fit. The y after it."""
        f = self.fonts
        if label:
            self.text(label, (x, y + 2), f.small, DIM)
            y += 20
        widest = max(f.small.size(name)[0] for _v, name in options) + 16
        cols = max(1, min(len(options), w // widest))
        cell = (w - (cols - 1) * 4) / cols
        for i, (v, name) in enumerate(options):
            r = pygame.Rect(round(x + (i % cols) * (cell + 4)), y + (i // cols) * 30, round(cell), 26)
            self.button(r, name, lambda v=v: pick(v), active=v == value, tip=tip)
        return y + ((len(options) + cols - 1) // cols) * 30 + 4

    def toggle(self, rect: pygame.Rect, label: str, on: bool, action, tip: str = "", key: str = "") -> None:
        """A switch with its name."""
        if self.over(rect):
            self.panel(rect, PANEL_2, 6)
        track = pygame.Rect(rect.x + 4, rect.centery - 7, 26, 14)
        pygame.draw.rect(self.surf, ACCENT if on else PANEL_3, track, border_radius=7)
        pygame.draw.circle(self.surf, TEXT if on else DIM, (track.right - 7 if on else track.x + 7, track.centery), 5)
        self.text(label, (track.right + 10, rect.centery), self.fonts.small, TEXT if on else DIM, "midleft")
        if key:
            self.text(key, (rect.right - 8, rect.centery), self.fonts.small, FAINT, "midright")
        self.hit(rect, action, tip)

    def field(
        self,
        rect: pygame.Rect,
        key: str,
        text: str,
        done: Callable[[str], Any],
        *,
        hint: str = "",
        lines: bool = False,
        live: bool = False,
        font=None,
    ) -> None:
        """A text to click and type in; Return or a click elsewhere is done, Esc is not."""
        font = font or self.fonts.small
        on = self.typing is not None and self.typing.key == key
        if on:
            self._shown_field = key
            assert self.typing is not None
            self.typing.done = done
            text = self.typing.text
        self.panel(rect, BG if on else PANEL_2, 6, ACCENT if on else BORDER)
        inner = rect.inflate(-16, -8)
        old = self.surf.get_clip()
        self.surf.set_clip(inner.inflate(4, 4).clip(old))
        if not text:
            self.text(
                hint, (inner.x, inner.y if lines else inner.centery), font, FAINT, "topleft" if lines else "midleft"
            )
        if lines:
            self._type_lines(inner, text, font, on)
        else:
            self._type_line(inner, text, font, on)
        self.surf.set_clip(old)

        def click():
            if self.typing is None or self.typing.key != key:
                self.focus(TextField(key, text, done, lines, live))

        self.hit(rect, click, "", cursor="text")

    def _type_line(self, inner: pygame.Rect, text: str, font, on: bool) -> None:
        field = self.typing
        if not on or field is None:
            self.text(text, (inner.x, inner.centery), font, TEXT, "midleft", inner.w)
            return
        cx = font.size(text[: field.at])[0]
        shift = max(0, cx - inner.w + 4)
        span = field._span()
        if span:
            a, b = (font.size(text[:i])[0] - shift for i in span)
            pygame.draw.rect(self.surf, ACCENT_DIM, (inner.x + a, inner.centery - 9, b - a, 18))
        self.text(text, (inner.x - shift, inner.centery), font, TEXT, "midleft")
        if pygame.time.get_ticks() // 500 % 2 == 0:
            pygame.draw.line(
                self.surf, TEXT, (inner.x + cx - shift, inner.centery - 8), (inner.x + cx - shift, inner.centery + 8)
            )

    def lines_high(self, text: str, w: int) -> int:
        """How high a field `w` px wide is that shows all of `text`, and one more line."""
        font = self.fonts.small
        return (len(wrap_spans(font, text, w - 16)) + 1) * font.get_linesize() + 8

    def _type_lines(self, inner: pygame.Rect, text: str, font, on: bool) -> None:
        rows = wrap_spans(font, text, inner.w)
        h = font.get_linesize()
        field = self.typing if on else None
        row_at = 0
        if field is not None:
            row_at = max((i for i, (a, _b) in enumerate(rows) if a <= field.at), default=0)
        fit = max(1, inner.h // h)
        first = max(0, row_at - fit + 1)
        for i, (a, b) in enumerate(rows[first : first + fit]):
            y = inner.y + i * h
            if field is not None and (span := field._span()) and span[0] < b + 1 and span[1] > a:
                x0 = font.size(text[a : max(a, span[0])])[0]
                x1 = font.size(text[a : min(b, span[1])])[0]
                pygame.draw.rect(self.surf, ACCENT_DIM, (inner.x + x0, y, x1 - x0, h))
            more = i == fit - 1 and first + fit < len(rows)
            self.text(fit_text(self.fonts, text[a:b] + " …", font, inner.w) if more else text[a:b], (inner.x, y), font)
            if field is not None and first + i == row_at and pygame.time.get_ticks() // 500 % 2 == 0:
                x = inner.x + font.size(text[a : field.at])[0]
                pygame.draw.line(self.surf, TEXT, (x, y), (x, y + h - 2))

    def scroll(self, area: pygame.Rect, content: int, at: int, move: Callable[[int], Any]) -> int:
        """A scrolled area `content` px high at offset `at` (kept in range, returned); the
        wheel over it calls `move` with the new offset. Draw between this and `end_scroll`."""
        at = rolled = max(0, min(at, content - area.h))

        def roll(px: int) -> None:  # (more than once before it is drawn again)
            nonlocal rolled
            rolled -= px
            move(rolled)

        self.hits.append(Hit(pygame.Rect(area), None, "", roll=roll))
        if content > area.h:
            h = max(30, area.h * area.h // content)
            y = area.y + (area.h - h) * at // max(1, content - area.h)
            pygame.draw.rect(self.surf, PANEL_3, (area.right - 6, y, 4, h), border_radius=2)
        self.clip = area
        self.surf.set_clip(area)
        return at

    def end_scroll(self) -> None:
        self.clip = None
        self.surf.set_clip(None)

    def tooltip(self) -> None:
        """The tip of the control under the mouse, over everything."""
        hit = self.at(self.mouse)
        if hit is None or not hit.tip or self.held is not None:
            return
        rows = wrap_text(self.fonts.small, hit.tip, 320)
        h = self.fonts.small.get_linesize()
        w = max(self.fonts.small.size(row)[0] for row in rows) + 16
        sw, sh = self.surf.get_size()
        r = pygame.Rect(self.mouse[0] + 14, self.mouse[1] + 18, w, h * len(rows) + 10)
        above = self.mouse[1] - 8
        if hit.rect.h < 60:  # beside the control, not over it
            r.y, above = max(r.y, hit.rect.bottom + 6), min(above, hit.rect.top - 6)
        r.right = min(r.right, sw - 4)
        if r.bottom > sh - 4:
            r.bottom = above
        self.panel(r, PANEL_3, 6, BORDER)
        for i, row in enumerate(rows):
            self.text(row, (r.x + 8, r.y + 5 + i * h), self.fonts.small)


@lru_cache(maxsize=2000)
def wrap_spans(font, text: str, w: int) -> tuple:
    """(start, end) of each line of `text` broken to `w` px at its spaces and line breaks."""
    out = []
    start = 0
    for part in text.split("\n"):
        a, end = start, start + len(part)
        while font.size(text[a:end])[0] > w:
            line = text[a:end]
            fits = bisect_right(range(1, len(line)), w, key=lambda n: font.size(line[:n])[0])
            n = max(1, fits)
            if line[n : n + 1] != " " and (cut := line.rfind(" ", 0, n)) > 0:
                n = cut
            out.append((a, a + n))
            a += n + (1 if line[n : n + 1] == " " else 0)
        out.append((a, end))
        start = end + 1
    return tuple(out)


def wrap_text(font, text: str, w: int) -> list[str]:
    return [text[a:b] for a, b in wrap_spans(font, text, w)]


# --- pictures of the tools --------------------------------------------------------


def _icon(draw):
    """`draw(surf, point, color, width)`, with points in a box from 0 to 16."""

    def run(surf, box: pygame.Rect, color):
        k = box.w / 16

        def at(x, y):
            return round(box.x + x * k), round(box.y + y * k)

        draw(surf, at, color, max(1, round(1.4 * k)))

    return run


@_icon
def icon_select(surf, at, color, w):
    pygame.draw.polygon(surf, color, [at(3, 1), at(3, 13), at(6, 10), at(8, 15), at(10, 14), at(8, 9), at(12, 9)])


@_icon
def icon_brush(surf, at, color, w):
    pygame.draw.line(surf, color, at(14, 1), at(7, 9), w * 2)
    pygame.draw.polygon(surf, color, [at(6, 8), at(9, 11), at(6, 14), at(1, 15), at(3, 10)])


@_icon
def icon_rect(surf, at, color, w):
    x0, y0 = at(2, 3)
    x1, y1 = at(14, 13)
    pygame.draw.rect(surf, color, (x0, y0, x1 - x0, y1 - y0), w + 1)


@_icon
def icon_fill(surf, at, color, w):
    pygame.draw.polygon(surf, color, [at(7, 2), at(13, 8), at(7, 14), at(1, 8)])
    pygame.draw.circle(surf, color, at(14, 12.5), max(2, w + 1))


@_icon
def icon_pick(surf, at, color, w):
    pygame.draw.line(surf, color, at(3, 13), at(9, 7), w * 2)
    pygame.draw.line(surf, color, at(7, 4), at(12, 9), w * 2)
    pygame.draw.circle(surf, color, at(12, 4), max(2, w * 2))


@_icon
def icon_hint(surf, at, color, w):
    x0, y0 = at(1, 2)
    x1, y1 = at(15, 11)
    pygame.draw.rect(surf, color, (x0, y0, x1 - x0, y1 - y0), w, border_radius=2 * w)
    pygame.draw.polygon(surf, color, [at(4, 10), at(9, 10), at(4, 15)])
    for y, x in ((5, 12), (8, 9)):
        pygame.draw.line(surf, color, at(4, y), at(x, y), w)


@_icon
def icon_element(surf, at, color, w):
    for x, y in ((1, 9), (8, 9), (4.5, 2)):
        x0, y0 = at(x, y)
        x1, y1 = at(x + 6, y + 6)
        pygame.draw.rect(surf, color, (x0, y0, x1 - x0, y1 - y0), w)


@_icon
def icon_mirror_x(surf, at, color, w):
    pygame.draw.line(surf, color, at(4, 8), at(12, 8), w)
    pygame.draw.polygon(surf, color, [at(0, 8), at(5, 4), at(5, 12)])
    pygame.draw.polygon(surf, color, [at(16, 8), at(11, 4), at(11, 12)])


@_icon
def icon_mirror_y(surf, at, color, w):
    pygame.draw.line(surf, color, at(8, 4), at(8, 12), w)
    pygame.draw.polygon(surf, color, [at(8, 0), at(4, 5), at(12, 5)])
    pygame.draw.polygon(surf, color, [at(8, 16), at(4, 11), at(12, 11)])


@_icon
def icon_play(surf, at, color, w):
    pygame.draw.polygon(surf, color, [at(4, 2), at(14, 8), at(4, 14)])


@_icon
def icon_levels(surf, at, color, w):
    for x in (1, 9):
        for y in (1, 9):
            x0, y0 = at(x, y)
            x1, y1 = at(x + 6, y + 6)
            pygame.draw.rect(surf, color, (x0, y0, x1 - x0, y1 - y0))


# --- the map ---------------------------------------------------------------------


def map_bounds(tilemap) -> pygame.Rect | None:
    """World px rect around every tile of the map (grid and offgrid), None when empty."""
    xs, ys = [], []
    for tile in tilemap.tilemap.values():
        xs.append(tile["pos"][0])
        ys.append(tile["pos"][1])
    if not xs and not tilemap.offgrid_tiles:
        return None
    rect = None
    if xs:
        rect = pygame.Rect(min(xs) * TS, min(ys) * TS, (max(xs) - min(xs) + 1) * TS, (max(ys) - min(ys) + 1) * TS)
    for tile in tilemap.offgrid_tiles:
        r = pygame.Rect(int(tile["pos"][0]), int(tile["pos"][1]), TS, TS)
        rect = r if rect is None else rect.union(r)
    return rect
