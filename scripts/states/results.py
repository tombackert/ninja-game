"""Post-run result screens (LevelCompleteState and GameOverState)."""

from __future__ import annotations

from typing import Sequence

import pygame

from scripts import gpu_renderer
from scripts.states.base import State, opaque_surface
from scripts.ui_widgets import ScrollableListWidget


class ResultScreen(State):
    """The screen after a run (LevelCompleteState, GameOverState).

    It fades in from black over the world as the run ended, blurred and
    graded. A header comes down from above, a panel with the run's numbers
    rises, and the options come last. A choice fades to black before the
    next state starts, and the music follows it.

    Input is ignored for a moment after it appears, so a key held from the
    level does not pick an option. A select before everything is in shows
    it all at once instead of picking. Esc picks "Menu".
    """

    # Frames of the screen's intro and outro
    gpu_native = True
    INPUT_DELAY = 20
    FADE_IN = 16
    OPTIONS = (38, 56)  # the options fade in
    INTRO = 56
    FADE_OUT = 18
    ROW = 52  # px between the panel's rows
    PANEL_TOP = -118  # the panel's top, from the screen's middle
    # Colours
    ACCENT = (68, 157, 209)  # the panel's frame and line
    BAR = (221, 110, 66)  # the selected option's edge, and the band behind it
    BAR_FILL: tuple[int, int, int] | None = None  # the band's colour, if not BAR's
    BAR_ALPHA = 48
    VEIL = (6, 8, 18)  # over the backdrop, darker toward the bottom
    VEIL_ALPHA = (95, 75)  # the veil's alpha at the top, and how much it adds to the bottom
    MUTED = (150, 175, 200)  # the rows' labels
    PANEL = (8, 12, 24, 200)  # the panel's fill

    def __init__(self, level, options_keys: list[str], backdrop=None) -> None:
        from scripts.localization import LocalizationService
        from scripts.ui import UI

        self.loc = LocalizationService.get()
        self.level = level
        self.backdrop = backdrop  # the world as the run ended (GameState), window sized
        self.bg: pygame.Surface | None = None
        if backdrop is None:
            try:
                self.bg = pygame.image.load("data/images/background-big.png")
            except Exception:  # pragma: no cover - asset optional in tests
                pass
        self._ui = UI
        self.options_keys = options_keys
        self.widget = ScrollableListWidget(
            [self.loc.translate(k) for k in options_keys], visible_rows=len(options_keys), spacing=46, font_size=30
        )
        self.enter = False
        self._age = 0
        self._leaving: int | None = None  # frames since an option was picked
        self._choice: str | None = None
        self._cache: dict = {}
        self._backdrop: pygame.Surface | None = None  # the backdrop graded, once per size
        self._black: pygame.Surface | None = None
        self._layer: pygame.Surface | None = None
        self._bar_y: float | None = None  # the selection bar glides to the selected option
        self._options_y = 0  # the first option's middle (render)
        self._row_ys: list[int] = []

    @property
    def accepts_input(self) -> bool:
        return self._age >= self.INPUT_DELAY and self._leaving is None

    @property
    def intro_done(self) -> bool:
        return self._age >= self.INTRO

    def pointer_widgets(self):
        return (self.widget,) if self.intro_done else ()

    def handle_actions(self, actions: Sequence[str]) -> None:
        if not self.accepts_input:
            return
        for act in actions:
            if act == "menu_up":
                self.widget.move_up()
            elif act == "menu_down":
                self.widget.move_down()
            elif act == "menu_select":
                self.enter = True
            elif act in ("menu_quit", "menu_back") and "level_complete.menu" in self.options_keys:
                self.widget.selected_index = self.options_keys.index("level_complete.menu")
                self.enter = True

    # Sound ------------------------------------------------------------
    @staticmethod
    def _audio():
        import os

        if os.environ.get("NINJA_GAME_TESTING") == "1":
            return None
        try:
            from scripts.audio_service import AudioService

            return AudioService.get()
        except Exception:  # pragma: no cover - audio optional
            return None

    def _sound(self, name: str, volume: float = 1.0) -> None:
        audio = self._audio()
        if audio is not None:
            audio.play(name, volume=volume)

    def on_enter(self, previous: "State | None") -> None:
        audio = self._audio()
        if audio is not None:
            audio.set_wall_slide(False)
            audio.set_underwater(False)

    # Update -----------------------------------------------------------
    def update(self, dt: float) -> None:
        self._age += 1
        audio = self._audio()
        if audio is not None:
            audio.update()  # the music's dim eases here (no GameState runs)
        self._tick()

        if self.enter:
            self.enter = False
            if not self.intro_done:
                self._age = max(self._age, self.INTRO)  # show it all at once
            elif self._leaving is None:
                self._choice = self.options_keys[self.widget.selected_index]
                self._leaving = 0
                if audio is not None:
                    # into a level the music fades out (it comes back there); to the menu it comes back up
                    audio.dim_music(1.0 if self._choice == "level_complete.menu" else 0.0, self.FADE_OUT)

        if self._leaving is not None:
            self._leaving += 1
            if self._leaving >= self.FADE_OUT and self.manager:
                self._leave(self._choice)

    def _tick(self) -> None:
        """A frame of the screen's own effects and sounds."""

    def _leave(self, choice: str | None) -> None:
        """Start what `choice` picked."""
        raise NotImplementedError

    # Drawing helpers --------------------------------------------------
    def _phase(self, start: float, length: float) -> float:
        from scripts.transitions import clamp01

        return clamp01((self._age - start) / length)

    def _label(self, text: str, size: int, color, outline: int = 3, edge=(0, 0, 0)) -> pygame.Surface:
        """`text` in the menu font with an outline in `edge` (cached)."""
        key = (text, size, tuple(pygame.Color(color)), outline, tuple(pygame.Color(edge)))
        surf = self._cache.get(key)
        if surf is None:
            font = self._ui.get_font(size)
            base = font.render(text, True, color)
            shade = font.render(text, True, edge)
            pad = outline + 1
            surf = pygame.Surface((base.get_width() + 2 * pad, base.get_height() + 2 * pad), pygame.SRCALPHA)
            for ox in (-outline, 0, outline):
                for oy in (-outline, 0, outline):
                    if ox or oy:
                        surf.blit(shade, (pad + ox, pad + oy))
            surf.blit(base, (pad, pad))
            self._cache[key] = surf
        return surf

    @staticmethod
    def _put(surface, label: pygame.Surface, pos, anchor: str = "center", alpha: float = 1.0):
        """Blit `label` with its `anchor` at `pos`; the rect drawn on, or None."""
        if alpha <= 0:
            return None
        rect = label.get_rect(**{anchor: (round(pos[0]), round(pos[1]))})
        if alpha < 1:
            label = label.copy()
            label.set_alpha(round(255 * alpha))
        return surface.blit(label, rect)

    def _grade(self, picture: pygame.Surface) -> pygame.Surface:
        """The backdrop's look (a game over drains it to grey)."""
        return picture

    def _backdrop_for(self, size) -> pygame.Surface:
        """The world as the run ended, graded, blurred and veiled (built once per size)."""
        if self._backdrop is not None and self._backdrop.get_size() == size:
            return self._backdrop
        w, h = size
        src = self.backdrop
        if src is None:
            src = pygame.transform.scale(self.bg, size) if self.bg is not None else pygame.Surface(size)
        elif src.get_size() != size:
            src = pygame.transform.scale(src, size)
        src = self._grade(src)
        # A soft blur: down to a small picture and back up, smoothly
        small = pygame.transform.smoothscale(src, (max(1, w // 6), max(1, h // 6)))
        small = pygame.transform.smoothscale(small, (max(1, w // 14), max(1, h // 14)))
        out = opaque_surface(size)
        out.blit(pygame.transform.smoothscale(small, size), (0, 0))
        # Darker toward the bottom, where the text stands
        veil = pygame.Surface(size, pygame.SRCALPHA)
        for y in range(0, h, 4):
            veil.fill((*self.VEIL, int(self.VEIL_ALPHA[0] + self.VEIL_ALPHA[1] * y / h)), (0, y, w, 4))
        out.blit(veil, (0, 0))
        self._backdrop = out
        return out

    def _panel(self, size) -> tuple[pygame.Surface, pygame.Surface]:
        """The panel and its shadow (cached)."""
        key = ("panel", size)
        if key not in self._cache:
            card = pygame.Surface(size, pygame.SRCALPHA)
            card.fill(self.PANEL)
            pygame.draw.rect(card, (*self.ACCENT, 150), card.get_rect().inflate(-12, -12), 2)
            shadow = pygame.Surface(size, pygame.SRCALPHA)
            shadow.fill((0, 0, 0, 90))
            self._cache[key] = (card, shadow)
        return self._cache[key]

    def _coin(self, height: int) -> pygame.Surface | None:
        key = ("coin", height)
        if key not in self._cache:
            try:
                img = pygame.image.load("data/images/collectables/coin/0.png")
                if pygame.display.get_surface() is not None:
                    img = img.convert_alpha()
                self._cache[key] = pygame.transform.scale(img, (img.get_width() * height // img.get_height(), height))
            except Exception:  # pragma: no cover - asset optional
                self._cache[key] = None
        return self._cache[key]

    # Render -----------------------------------------------------------
    def _render_header(self, surface, cx: int, cy: int) -> None:
        """The title and the level's name above the panel."""
        raise NotImplementedError

    def _rows(self) -> list[dict]:
        """The panel's rows: label (string key), value (text), color, and
        optionally alpha, scale (a punch) and coin (an icon before the value)."""
        return []

    def _render_extras(self, surface, panel: pygame.Rect) -> None:
        """Whatever the screen draws over the panel (a badge, confetti)."""

    def _render_chapter_and_name(self, surface, cx: int, cy: int, chapter_color, name_color) -> None:
        from scripts.level_info import level_name
        from scripts.transitions import card_lines, ease_out_cubic

        small, _ = card_lines(self.level)
        if small:
            k = self._phase(8, 16)
            self._put(
                surface,
                self._label(small, 15, chapter_color, 2),
                (cx, cy - 268 + 10 * (1 - k)),
                alpha=ease_out_cubic(k),
            )
        k = ease_out_cubic(self._phase(10, 18))
        self._put(surface, self._label(level_name(self.level), 40, name_color), (cx, cy - 160 + 12 * (1 - k)), alpha=k)

    def render(self, surface: pygame.Surface) -> None:
        from scripts.transitions import clamp01, ease_in_cubic, ease_out_cubic

        size = surface.get_size()
        w, h = size
        cx, cy = w // 2, h // 2

        surface.blit(self._backdrop_for(size), (0, 0))
        self._render_header(surface, cx, cy)

        # The panel rises
        rows = self._rows()
        spacing = self.widget.spacing
        k = ease_out_cubic(self._phase(10, 20))
        height = 116 + self.ROW * len(rows) + spacing * (len(self.options_keys) - 1)
        panel = pygame.Rect(0, 0, min(540, w - 60), height)
        panel.midtop = (cx, round(cy + self.PANEL_TOP + 16 * (1 - k)))
        if k > 0:
            card, shadow = self._panel(panel.size)
            card.set_alpha(round(255 * k))
            shadow.set_alpha(round(255 * k))
            surface.blit(shadow, panel.move(8, 8))
            surface.blit(card, panel)

        # Its rows
        left, right = panel.left + 44, panel.right - 44
        rows_alpha = ease_out_cubic(self._phase(14, 14))
        y = panel.top + 52
        self._row_ys = []
        for row in rows:
            self._row_ys.append(y)
            alpha = rows_alpha * row.get("alpha", 1.0)
            self._put(
                surface, self._label(self.loc.translate(row["label"]), 30, self.MUTED), (left, y), "midleft", rows_alpha
            )
            value = self._label(row["value"], 30, row.get("color", (255, 255, 255)))
            scale = row.get("scale", 1.0)
            if scale != 1.0:
                value = pygame.transform.scale(
                    value, (round(value.get_width() * scale), round(value.get_height() * scale))
                )
            drawn = self._put(surface, value, (right, y), "midright", alpha)
            icon = self._coin(22) if row.get("coin") else None
            if drawn is not None and icon is not None:
                self._put(surface, icon, (drawn.left - 6, y), "midright", alpha)
            y += self.ROW

        # A line, then the options over a bar that glides to the selected one
        y -= 12
        if rows_alpha > 0:
            line = pygame.Surface((right - left, 2), pygame.SRCALPHA)
            line.fill((*self.ACCENT, round(110 * rows_alpha)))
            surface.blit(line, (left, y))
        opt_alpha = ease_out_cubic(self._phase(self.OPTIONS[0], self.OPTIONS[1] - self.OPTIONS[0]))
        options_y = y + 40
        self._options_y = options_y
        if opt_alpha > 0:
            target = options_y + spacing * self.widget.visible_selected_local_index()
            self._bar_y = target if self._bar_y is None else self._bar_y + (target - self._bar_y) * 0.35
            bar = pygame.Surface((right - left + 24, spacing - 8), pygame.SRCALPHA)
            bar.fill((*(self.BAR_FILL or self.BAR), round(self.BAR_ALPHA * opt_alpha)))
            bar.fill((*self.BAR, round(200 * opt_alpha)), (0, 0, 4, bar.get_height()))
            surface.blit(bar, bar.get_rect(midleft=(left - 12, round(self._bar_y))))
        if opt_alpha >= 1:
            self.widget.render(surface, cx, options_y)
        elif opt_alpha > 0:
            if self._layer is None or self._layer.get_size() != size:
                self._layer = pygame.Surface(size, pygame.SRCALPHA)
            self._layer.fill((0, 0, 0, 0))
            self.widget.render(self._layer, cx, options_y)
            if isinstance(surface, gpu_renderer.GPUSurface):
                surface.draw_ephemeral_scaled(
                    self._layer,
                    (0, 0, w, h),
                    blend_mode=gpu_renderer.BLEND_ALPHA,
                    alpha=round(255 * opt_alpha),
                )
            else:
                self._layer.set_alpha(round(255 * opt_alpha))
                surface.blit(self._layer, (0, 0))

        self._render_extras(surface, panel)

        if self.intro_done:
            self._ui.render_menu_ui_element(surface, self.loc.translate("menu.enter_hint"), 20, h - 40)

        # Black: fading in from the run's end, out to what comes next
        dark = 1 - ease_out_cubic(self._phase(0, self.FADE_IN))
        if self._leaving is not None:
            dark = max(dark, ease_in_cubic(clamp01(self._leaving / self.FADE_OUT)))
        if dark > 0:
            if self._black is None or self._black.get_size() != size:
                self._black = pygame.Surface(size)
            self._black.set_alpha(round(255 * dark))
            surface.blit(self._black, (0, 0))

    @staticmethod
    def _fmt(ms: float) -> str:
        ms = int(ms)
        return f"{(ms // 60000) % 60:02}:{(ms // 1000) % 60:02}.{ms % 1000 // 10:02}"


class LevelCompleteState(ResultScreen):
    """The level is cleared: its time, the best time and the coins, then what next.

    Over the world as it stood at the flag. The time counts up, and a new
    best time pops in with confetti.
    """

    name = "LevelCompleteState"
    COUNT = (18, 46)  # the time counts up between these frames
    VERDICT = 50  # the new-best badge (or the best line) comes in

    def __init__(
        self,
        current_level,
        next_level,
        time_str,
        best_time_str,
        new_best=False,
        old_best_str=None,
        time_ms=None,
        old_best_ms=None,
        coins=0,
        clear_bonus=0,
        backdrop=None,
    ):
        keys = (["level_complete.next_level"] if next_level else []) + ["level_complete.replay", "level_complete.menu"]
        super().__init__(current_level, keys, backdrop)
        self.current_level = current_level
        self.next_level = next_level
        self.time_str = time_str
        self.best_time_str = best_time_str
        self.new_best = new_best
        self.old_best_str = old_best_str
        self.time_ms = time_ms
        self.old_best_ms = old_best_ms
        self.coins = max(0, int(coins or 0))
        self.clear_bonus = max(0, int(clear_bonus or 0))
        self._verdict_shown = False
        self._burst = False
        self._confetti: list[list] = []
        self._rand = __import__("random").Random()  # looks only: never the game's seeded RNG
        self._link_hits: list[tuple[pygame.Rect, str]] = []
        self._hover_pos: tuple[int, int] | None = None

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        from scripts.menu_theme import click_link_pill

        for e in events:
            if e.type == pygame.MOUSEMOTION:
                self._hover_pos = e.pos
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and self.intro_done:
                if click_link_pill(self._link_hits, e.pos):
                    self._sound("menu_select")
                    return

    def _tick(self) -> None:
        start, end = self.COUNT
        if start <= self._age < end and (self._age - start) % 3 == 0:
            self._sound("menu_move", 0.35)
        elif self._age == end:
            self._sound("coin")
        if self._age >= self.VERDICT and not self._verdict_shown:
            self._verdict_shown = True
            if self.new_best:
                self._sound("checkpoint")
                self._burst = True
        for bit in self._confetti:
            bit[2] *= 0.985
            bit[3] = bit[3] * 0.985 + 0.12
            bit[0] += bit[2]
            bit[1] += bit[3]
            bit[6] += bit[7]
            bit[8] -= 1
        self._confetti = [b for b in self._confetti if b[8] > 0]

    def _leave(self, choice) -> None:
        from scripts.states.game import GameState, fresh_game_state
        from scripts.states.menu import MenuState

        manager = self.manager
        if manager is None:
            return
        if choice == "level_complete.next_level":
            from scripts.settings import settings

            settings.selected_level = self.next_level
            manager.set(GameState())
        elif choice == "level_complete.replay":
            manager.set(fresh_game_state(self.current_level))
        else:
            manager.set(MenuState())

    def _render_header(self, surface, cx, cy) -> None:
        from scripts.transitions import GOLD, clamp01, ease_out_back

        k = self._phase(4, 22)
        title = self._label(self.loc.translate("level_complete.title"), 50, GOLD)
        self._put(surface, title, (cx, cy - 222 - 70 * (1 - ease_out_back(k))), alpha=clamp01(k * 3))
        self._render_chapter_and_name(surface, cx, cy, GOLD, self._ui.PM_COLOR)

    def _rows(self) -> list[dict]:
        from scripts.transitions import GOLD, ease_out_cubic

        age = self._age
        start, end = self.COUNT
        if self.time_ms is not None and age < end:
            time_text = self._fmt(self.time_ms * ease_out_cubic(self._phase(start, end - start)))
        else:
            time_text = self.time_str
        verdict = age >= self.VERDICT
        if self.new_best:
            best = {"value": self.best_time_str if verdict else (self.old_best_str or "--:--:--")}
        else:
            best = {"value": self.best_time_str, "alpha": ease_out_cubic(self._phase(self.VERDICT - 6, 10))}
        rows = [
            {
                "label": "level_complete.time_label",
                "value": time_text,
                "color": GOLD if self.new_best and verdict else (255, 255, 255),
                "scale": 1 + 0.18 * (1 - self._phase(end, 10)) if age >= end else 1.0,
            },
            {"label": "level_complete.best_label", **best},
            {
                "label": "level_complete.coins_label",
                "value": f"+{self.coins}" if self.coins else "0",
                "color": GOLD if self.coins else (255, 255, 255),
                "coin": True,
            },
        ]
        if self.clear_bonus > 0:
            rows.append(
                {
                    "label": "level_complete.bonus_label",
                    "value": f"+{self.clear_bonus}",
                    "color": GOLD,
                    "coin": True,
                }
            )
        return rows

    def _render_extras(self, surface, panel) -> None:
        import math

        from scripts.transitions import ease_out_back, ease_out_cubic

        w, h = surface.get_size()
        # The new-best badge pops in beside the time (on the panel's corner
        # where the window is too narrow)
        if self.new_best and self._age >= self.VERDICT and self._row_ys:
            scale = max(0.01, ease_out_back(self._phase(self.VERDICT, 14), 3.0))
            badge = self._badge(self.loc.translate("level_complete.new_best_badge"))
            bw, bh = round(badge.get_width() * scale), round(badge.get_height() * scale)
            pos = (panel.right + 28 + badge.get_width() // 2, self._row_ys[0])
            if pos[0] + badge.get_width() // 2 > w - 10:
                pos = (panel.right - badge.get_width() // 2, panel.top - 6)
            surface.blit(pygame.transform.scale(badge, (bw, bh)), badge.get_rect(size=(bw, bh), center=pos))
            if self._burst:
                self._burst = False
                self._spawn_confetti(pos, h / 720)
            if self.time_ms is not None and self.old_best_ms not in (None, float("inf")):
                gain = self._label(f"-{(self.old_best_ms - self.time_ms) / 1000:.2f}s", 15, (120, 230, 140), 2)
                self._put(surface, gain, (pos[0], pos[1] + 38), alpha=ease_out_cubic(self._phase(self.VERDICT + 6, 10)))

        for x, y, _vx, _vy, color, bit, spin, _spin_v, life in self._confetti:
            rect = pygame.Rect(0, 0, max(1, round(bit * abs(math.cos(spin)))), round(bit))
            rect.center = (round(x), round(y))
            if life > 15 or life % 2:
                surface.fill(color, rect)

        if self.intro_done and w >= 640:
            from scripts.menu_theme import community_links, draw_link_pills

            self._link_hits = draw_link_pills(
                surface,
                community_links(),
                right=w - 20,
                bottom=h - 14,
                hover_pos=self._hover_pos,
            )
        else:
            self._link_hits = []

    def _spawn_confetti(self, origin, scale: float) -> None:
        import math

        colors = [(255, 214, 102), (255, 255, 255), (68, 157, 209), (221, 110, 66), (120, 220, 140)]
        rand = self._rand
        for _ in range(70):
            angle = -math.pi / 2 + rand.uniform(-1.2, 1.2)
            speed = rand.uniform(3, 9)
            self._confetti.append(
                [
                    origin[0],
                    origin[1],
                    math.cos(angle) * speed,
                    math.sin(angle) * speed,
                    rand.choice(colors),
                    rand.uniform(5, 9) * scale,
                    rand.uniform(0, math.tau),
                    rand.uniform(0.15, 0.35),
                    rand.randint(60, 110),
                ]
            )

    def _badge(self, text: str) -> pygame.Surface:
        key = ("badge", text)
        surf = self._cache.get(key)
        if surf is None:
            label = self._ui.get_font(30).render(text, True, (40, 24, 0))
            surf = pygame.Surface((label.get_width() + 32, label.get_height() + 16), pygame.SRCALPHA)
            surf.fill((0, 0, 0))
            surf.fill((255, 214, 102), surf.get_rect().inflate(-6, -6))
            surf.fill((255, 236, 170), (3, 3, surf.get_width() - 6, 3))
            surf.blit(label, label.get_rect(center=surf.get_rect().center))
            self._cache[key] = surf
        return surf


class GameOverState(ResultScreen):
    """The last life is gone: try the level again or go to the menu.

    With a checkpoint reached (`run`, the GameState that ended), "Continue"
    comes first: it goes on from there with full lives (GameState.continue_run).

    Over the world as it stood at the last death, faded and washed in the
    game's cyan. "Game Over" falls in letter by letter, each with a thud; the
    panel shows how long the run lasted and what it collected.

    The subtitle cheers the player on, by how far the run got (so close, past
    halfway, or one of a few kind words). Beside the first option the ninja lies
    dizzy, then gets back up, ready to go again, and hops off on a retry.
    """

    name = "GameOverState"
    # Only the title is red; the rest wears the game's own colours, as the
    # level-complete screen does (its blue frame, orange bar, sky-blue labels)
    RED = (220, 40, 40)
    DEPTH = (8, 44, 66)  # the title's drop shadow: the backdrop's cyan, deep
    VEIL = (10, 70, 105)  # the game's cyan, deepened
    VEIL_ALPHA = (60, 80)
    PANEL = (10, 36, 56, 215)  # deep teal, not black, over the cyan
    BAR_FILL = (150, 215, 245)  # a light band: orange over teal turns to mud
    BAR_ALPHA = 40
    MUTED = (160, 205, 230)
    CHAPTER = (160, 205, 230)
    NAME = (255, 248, 235)
    SUBTITLE = (205, 235, 250)
    LETTERS = 6  # frame the first letter starts falling
    LETTER_GAP = 3  # frames between letters
    LETTER_FALL = 18
    PANEL_TOP = -96  # (room for the subtitle)
    CLOSE = 0.8  # this far to the flag is "so close"
    HALFWAY = 0.5
    CHEERS = ("game_over.subtitle", "game_over.cheer_1", "game_over.cheer_2", "game_over.cheer_3")
    _last_cheer: str | None = None  # never the same kind word twice in a row
    # The ninja beside the first option (frames since the options start to come in)
    NINJA_SCALE = 3
    NINJA_DOWN = 34  # lies dizzy
    NINJA_TUCK = 8  # pulls its knees in
    NINJA_HOP = 12  # pops up
    NINJA_LAND = 8  # lands with a squash

    def __init__(
        self, level, time_ms=None, coins=0, best_time_str=None, backdrop=None, progress=None, run=None
    ) -> None:
        again = ["game_over.continue", "game_over.start_over"] if run is not None else ["game_over.retry"]
        super().__init__(level, again + ["level_complete.menu"], backdrop)
        self.run = run
        self.time_ms = time_ms
        self.coins = max(0, int(coins or 0))
        self.best_time_str = best_time_str
        self.progress = progress
        self.subtitle = self._cheer(progress)
        self._ninja: dict | None = None  # the skin's poses, scaled (loaded on first draw)

    @classmethod
    def _cheer(cls, progress) -> str:
        """The subtitle: how far the run got, or a kind word."""
        import random

        from scripts.localization import LocalizationService

        loc = LocalizationService.get()
        if progress is not None and progress >= cls.CLOSE:
            return loc.translate("game_over.so_close", min(99, round(progress * 100)))
        if progress is not None and progress >= cls.HALFWAY:
            return loc.translate("game_over.halfway")
        pool = [k for k in cls.CHEERS if k != GameOverState._last_cheer] or list(cls.CHEERS)
        key = random.Random().choice(pool)  # looks only: never the game's seeded RNG
        GameOverState._last_cheer = key
        return loc.translate(key)

    def _letters(self) -> list[tuple[int, str]]:
        """(index, letter) of the title's letters that fall (no spaces)."""
        return [(i, c) for i, c in enumerate(self.loc.translate("game_over.title")) if not c.isspace()]

    def _tick(self) -> None:
        # A thud as each letter lands (an ease-out bounce first touches down at ~36 %)
        land = round(self.LETTER_FALL * 0.36)
        for n, _ in enumerate(self._letters()):
            if self._age == self.LETTERS + n * self.LETTER_GAP + land:
                self._sound("land", 0.55)
        # The ninja's hop up and its landing
        t = self._age - self.OPTIONS[0]
        if t == self.NINJA_DOWN + self.NINJA_TUCK:
            self._sound("jump", 0.3)
        elif t == self.NINJA_DOWN + self.NINJA_TUCK + self.NINJA_HOP:
            self._sound("land", 0.35)
        if self._leaving == 1 and self._choice != "level_complete.menu":
            self._sound("jump", 0.4)

    def _leave(self, choice) -> None:
        from scripts.states.game import fresh_game_state
        from scripts.states.menu import MenuState

        manager = self.manager
        if manager is None:
            return
        if choice == "game_over.continue" and self.run is not None:
            self.run.continue_run()
            manager.set(self.run)
        elif choice in ("game_over.retry", "game_over.start_over"):
            manager.set(fresh_game_state(self.level))
        else:
            manager.set(MenuState())

    def _grade(self, picture):
        from scripts.transitions import GameOverOutro

        # Faded toward grey and washed in the game's cyan, not drained of colour
        out = pygame.transform.grayscale(picture)
        out.fill(GameOverOutro.TINT, special_flags=pygame.BLEND_MULT)
        picture = picture.copy()
        picture.set_alpha(80)
        out.blit(picture, (0, 0))
        return out

    def _render_header(self, surface, cx, cy) -> None:
        from scripts.transitions import ease_out_bounce

        text = self.loc.translate("game_over.title")
        font = self._ui.get_font(50)
        left = cx - font.size(text)[0] // 2
        y = cy - 222
        for n, (i, letter) in enumerate(self._letters()):
            k = self._phase(self.LETTERS + n * self.LETTER_GAP, self.LETTER_FALL)
            if k <= 0:
                continue
            x = left + font.size(text[:i])[0]
            drop = 150 * (1 - ease_out_bounce(k))
            alpha = min(1.0, k * 5)
            # A drop shadow on the ground that darkens as its letter comes down onto it
            shadow = self._label(letter, 50, self.DEPTH, 3, self.DEPTH)
            self._put(surface, shadow, (x - 4, y + 6), "midleft", 0.8 * min(1.0, k * 2.8) ** 2)
            self._put(surface, self._label(letter, 50, self.RED), (x - 4, y - drop), "midleft", alpha)
        self._render_chapter_and_name(surface, cx, cy, self.CHAPTER, self.NAME)
        k = self._phase(16, 14)
        self._put(
            surface,
            self._label(self.subtitle, 15, self.SUBTITLE, 2),
            (cx, cy - 118),
            alpha=k,
        )

    def _rows(self) -> list[dict]:
        return [
            {
                "label": "level_complete.time_label",
                "value": self._fmt(self.time_ms) if self.time_ms is not None else "--:--:--",
            },
            {"label": "level_complete.best_label", "value": self.best_time_str or "--:--:--"},
            {
                "label": "level_complete.coins_label",
                "value": f"+{self.coins}" if self.coins else "0",
                "color": (255, 214, 102) if self.coins else (255, 255, 255),
                "coin": True,
            },
        ]

    # The ninja -------------------------------------------------------------
    def _poses(self) -> dict:
        """The equipped skin's poses, scaled up (black is see-through, as in the game)."""
        if self._ninja is None:
            from scripts.collectableManager import CollectableManager as CM
            from scripts.settings import settings

            idx = getattr(settings, "selected_skin", 0)
            skin = CM.SKIN_PATHS[idx] if isinstance(idx, int) and 0 <= idx < len(CM.SKIN_PATHS) else "default"
            poses: dict = {}
            for name, files in (
                ("idle", [f"idle/{i:02}" for i in range(22)]),
                ("tuck", ["tuck/0"]),
                ("jump", ["jump/0"]),
            ):
                frames = []
                for f in files:
                    try:
                        img = pygame.image.load(f"data/images/entities/player/{skin}/{f}.png")
                        if pygame.display.get_surface() is not None:
                            img = img.convert()
                        elif img.get_flags() & pygame.SRCALPHA:
                            opaque = pygame.Surface(img.get_size(), 0, 32)
                            opaque.fill((0, 0, 0))
                            opaque.blit(img, (0, 0))
                            img = opaque
                    except Exception:  # pragma: no cover - asset optional
                        continue
                    img.set_colorkey((0, 0, 0))
                    frames.append(pygame.transform.scale_by(img, self.NINJA_SCALE))
                poses[name] = frames
            if poses.get("idle"):
                # Flat on its back: the standing pose turned over
                poses["down"] = [pygame.transform.rotate(poses["idle"][0], 90)]
            self._ninja = poses
        return self._ninja

    def _render_extras(self, surface, panel) -> None:
        import math

        from scripts.transitions import ease_out_cubic

        poses = self._poses()
        if not poses.get("idle"):
            return
        alpha = ease_out_cubic(self._phase(self.OPTIONS[0], self.OPTIONS[1] - self.OPTIONS[0]))
        if alpha <= 0:
            return
        t = self._age - self.OPTIONS[0]
        up = self.NINJA_DOWN + self.NINJA_TUCK  # the hop starts
        landed = up + self.NINJA_HOP
        ground = self._options_y + self.widget.spacing // 2 - 4  # the bottom of the first option's band
        x = panel.left + 84
        lift, sx, sy = 0.0, 1.0, 1.0
        stars = False
        if self._leaving is not None and self._choice != "level_complete.menu":
            # Off it goes, back into the level
            k = self._leaving / self.FADE_OUT
            pose, lift = (poses["jump"] or poses["idle"])[0], 60 * k * (2 - k)
            x += 40 * k
        elif t < self.NINJA_DOWN:
            pose, stars = poses["down"][0], True
        elif t < up:
            pose = poses["tuck"][0] if poses.get("tuck") else poses["idle"][0]
        elif t < landed:
            k = (t - up) / self.NINJA_HOP
            pose, lift = (poses["jump"] or poses["idle"])[0], 26 * math.sin(math.pi * k)
            sx, sy = 0.9, 1.1  # stretched in the air
        else:
            frames = poses["idle"]
            pose = frames[(t - landed) // 6 % len(frames)]
            k = (t - landed) / self.NINJA_LAND
            if k < 1:  # the squash of the landing, springing back
                squash = 0.22 * (1 - k) * math.cos(k * math.pi * 1.5)
                sx, sy = 1 + squash, 1 - squash
        if (sx, sy) != (1.0, 1.0):
            pose = pygame.transform.scale(pose, (round(pose.get_width() * sx), round(pose.get_height() * sy)))
        rect = pose.get_rect(midbottom=(round(x), round(ground - lift)))
        if alpha < 1:
            pose = pose.copy()
            pose.set_alpha(round(255 * alpha))
        # A soft shadow on the ground, smaller as it rises
        shadow_w = max(6, round(30 * (1 - min(lift, 40) / 60)))
        shade = pygame.Surface((shadow_w, 6), pygame.SRCALPHA)
        pygame.draw.ellipse(shade, (0, 0, 0, round(80 * alpha)), shade.get_rect())
        surface.blit(shade, shade.get_rect(center=(round(x), round(ground))))
        surface.blit(pose, rect)
        if stars:  # dizzy: three little stars circling over its head
            head = (rect.left + 12, rect.top - 8)
            for n in range(3):
                a = self._age * 0.12 + n * 2.094
                px, py = head[0] + 16 * math.cos(a), head[1] + 6 * math.sin(a)
                size = 4 if math.sin(a) > 0 else 3  # nearer stars are bigger
                color = (255, 226, 120, round(255 * alpha))
                star = pygame.Surface((2 * size + 1, 2 * size + 1), pygame.SRCALPHA)
                pygame.draw.line(star, color, (size, 0), (size, 2 * size))
                pygame.draw.line(star, color, (0, size), (2 * size, size))
                surface.blit(star, star.get_rect(center=(round(px), round(py))))
