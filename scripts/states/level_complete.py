"""The screen after a cleared level: the medal, the time, the coins, and what comes next."""

from __future__ import annotations

import math
from typing import Sequence

import pygame

from scripts import gpu_renderer
from scripts.menu_theme import LinkClicks
from scripts.states.results import ResultScreen

NEXT, REPLAY = "level_complete.next_level", "level_complete.replay"
ONWARD = "level_complete.onward"  # in place of NEXT after the campaign's last level
LEVELS, MENU = "level_complete.levels", "level_complete.menu"
TIERS = ("bronze", "silver", "gold")
NOTCHES = (0.3, 0.62, 0.94)  # where the medals' times are on the time bar


def draw_medal(tier: str, gleam: int = -1) -> pygame.Surface:
    """A medal on its folded ribbon, 44x54: a studded rim around an embossed shuriken."""
    from scripts.menu_theme import MEDAL_COLORS

    fill, high, shade, ribbon = MEDAL_COLORS[tier]
    surf = pygame.Surface((44, 54), pygame.SRCALPHA)
    dark = tuple(c * 6 // 10 for c in ribbon)
    light = tuple(min(255, c + 60) for c in ribbon)
    # The ribbon: two bands from behind, crossing where the medal hangs
    for side in (-1, 1):
        for y in range(1, 24):
            x = round(22 + side * (15 - y * 0.62)) - 5
            surf.fill(ribbon if side > 0 else dark, (x, y, 10, 1))
            surf.fill(light, (x + 4, y, 2, 1))
            surf.fill(dark, (x + (9 if side > 0 else 0), y, 1, 1))
    surf.fill(shade, (18, 19, 8, 3))  # the loop
    surf.fill(high, (19, 19, 5, 1))
    c = (22, 36)
    pygame.draw.circle(surf, shade, c, 16)
    pygame.draw.circle(surf, fill, c, 15)
    pygame.draw.circle(surf, high, c, 15, 1, draw_top_left=True)
    for n in range(16):  # studs
        a = math.tau * n / 16
        surf.set_at((round(c[0] + 13 * math.cos(a)), round(c[1] + 13 * math.sin(a))), high if n > 7 else shade)
    pygame.draw.circle(surf, shade, c, 11)
    for y in range(-10, 11):  # the field, darker toward its top edge, as if sunk in
        for x in range(-10, 11):
            if x * x + y * y <= 104:
                k = 0.72 + 0.28 * (y + 10) / 20
                surf.set_at((c[0] + x, c[1] + y), tuple(round(v * k) for v in fill))
    for (ox, oy), color in (((1, 1), shade), ((0, 0), high)):  # the shuriken stands out of it
        points = []
        for n in range(8):
            r = 9 if n % 2 == 0 else 3.4
            a = math.radians(n * 45 - 78)
            points.append((c[0] + ox + r * math.cos(a), c[1] + oy + r * math.sin(a)))
        pygame.draw.polygon(surf, color, points)
    pygame.draw.circle(surf, shade, c, 2)
    if gleam >= 0:
        for y in range(20, 53):
            for x in range(6, 39):
                along = x + (y - 20) * 0.6 - gleam * 3.2
                if 0 <= along < 5 and (x - c[0]) ** 2 + (y - c[1]) ** 2 < 240:
                    old = surf.get_at((x, y))
                    surf.set_at((x, y), tuple(min(255, v + 90) for v in old[:3]))
    edge = pygame.mask.from_surface(surf).to_surface(setcolor=(8, 10, 18, 255), unsetcolor=(0, 0, 0, 0))
    out = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    for o in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        out.blit(edge, o)
    out.blit(surf, (0, 0))
    return out


class LevelCompleteState(ResultScreen):
    """The level is cleared.

    It goes on from the level's last picture without a cut: the picture
    blurs, the dark bars of the level end draw back and its confetti keeps
    falling. The title comes in letter by letter, and two cards slide in. The
    left one counts up the time along a bar with the medals' times on it,
    stamps the medal it earned and adds up the coins. The right one shows the
    next level (or the one to replay) over the options, the ninja standing on
    it. A choice wipes the picture to black, and the next level opens from it.

    Laid out on a 1280x720 picture and scaled to the window (`_at`, `_text`).
    """

    name = "LevelCompleteState"
    # Frames
    BLUR = 26  # the level's picture blurs
    TITLE, LETTER_GAP, LETTER_IN = 6, 2, 10
    CARDS = 14  # the cards slide in: the left one, then the right one
    CARD_IN = 24
    COUNT = (34, 66)  # the time counts up between these
    VERDICT = 70  # the medal lands
    MEDAL_IN = 8
    BONUS, BONUS_GAP = 82, 6  # the coins' parts come in one by one
    OPTIONS = (44, 62)
    INTRO = 112
    FADE_OUT = 24
    AGAIN = (REPLAY,)
    NINJA_IN = 48  # the ninja drops onto the right card
    JOIN, JOIN_GAP, JOIN_IN = 118, 80, 30  # whoever the gold medals won joins, one by one
    # The picture's parts, on 1280x720
    LEFT = pygame.Rect(122, 184, 640, 416)
    RIGHT = pygame.Rect(786, 184, 372, 416)
    THUMB = (320, 180)
    ROW_H = 42

    _bar_y: float | None

    def __init__(
        self,
        current_level,
        next_level,
        time_str,
        best_time_str,
        new_best=False,
        old_best_str=None,
        time_ms=None,
        old_best_ms=None,  # the best time before this run
        coins=0,
        bonus=None,
        backdrop=None,
        confetti=None,
        joined=(),  # the skins this run won (scripts/companions.py)
    ):
        from scripts.confetti import Confetti
        from scripts.level_info import ends_chapter, level_info, medal_for_time

        ahead = [NEXT] if next_level is not None else [ONWARD] if ends_chapter(current_level) else []
        keys = [*ahead, REPLAY, LEVELS, MENU]
        super().__init__(current_level, keys, backdrop)
        self.widget.spacing = self.ROW_H
        self.current_level = current_level
        self.next_level = next_level
        self.time_str = time_str
        self.best_time_str = best_time_str
        self.new_best = new_best
        self.old_best_str = old_best_str
        self.time_ms = time_ms
        self.old_best_ms = None if old_best_ms in (None, float("inf")) else old_best_ms
        self.coins = max(0, int(coins or 0))
        self.medal = medal_for_time(current_level, time_ms)
        self.has_medals = level_info(current_level).gold_ms > 0
        self.parts = self._coin_parts(dict(bonus or {}))
        self.confetti = confetti if confetti is not None else Confetti()
        self._chips = Confetti()  # what the medal's blow throws up, in front of the card
        self._from_level = confetti is not None  # the dark bars are still in
        self.joined = [(skin, self._poses_of(skin.path)) for skin in joined]
        if self.joined:  # nobody dashes off before they are there
            self.INTRO = self.JOIN + self.JOIN_GAP * (len(self.joined) - 1) + self.JOIN_IN
        self._link_hits: list[tuple[pygame.Rect, str]] = []
        self._link_clicks = LinkClicks()
        self._hover_pos: tuple[int, int] | None = None
        self._scale = 1.0
        self._origin = (0.0, 0.0)
        self._title: tuple | None = None
        self._shown_thumb: str | None = None  # the option whose level the preview shows
        self._thumb_age = 99

    def _coin_parts(self, bonus: dict) -> list[tuple[str, int]]:
        """(label, coins) of what the run earned, the coins found in the level first."""
        found = self.coins - int(bonus.get("total", 0))
        parts = [("level_complete.found", found)] + [
            (f"level_complete.bonus_{k}", int(bonus.get(k, 0))) for k in ("base", "no_death", "new_best", "charm_bonus")
        ]
        return [(label, n) for label, n in parts if n > 0]

    # Input --------------------------------------------------------------
    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        super().handle(events)
        for e in events:
            if e.type == pygame.MOUSEMOTION:
                self._hover_pos = e.pos
        if self.intro_done and self._link_clicks.process(events, self._link_hits):
            self._sound("menu_select")

    # Update -------------------------------------------------------------
    @property
    def _notches_lit(self) -> int:
        return sum(self._progress() >= n - 0.001 for n in NOTCHES) if self.has_medals else 0

    def _tick(self) -> None:
        self.confetti.update()
        self._chips.update()
        age = self._age
        start, end = self.COUNT
        lit = getattr(self, "_lit", 0)
        self._lit = self._notches_lit
        if self._lit > lit and age <= end + 1:
            self._sound("coin", 0.8)
        elif start <= age < end and (age - start) % 3 == 0:
            self._sound("menu_move", 0.35)
        if age == self.NINJA_IN + 12:
            self._sound("land", 0.4)
        if age == self.VERDICT + self.MEDAL_IN:
            if self.medal is not None:
                self._sound("stomp", 0.8)
                self._sound("checkpoint")
                at = self._share(self.LEFT.x + 122, self.LEFT.y + 114)
                self._chips.burst(at, 40 if self.medal == "gold" else 22, speed=10, spread=180, life=(16, 38))
            elif self.new_best:
                self._sound("checkpoint")
            if self.new_best:
                self.confetti.burst((0.02, 0.92), 34, speed=17, angle=-62, spread=16)
                self.confetti.burst((0.98, 0.92), 34, speed=17, angle=-118, spread=16)
        for n in range(len(self.parts)):
            if age == self.BONUS + n * self.BONUS_GAP:
                self._sound("coin", 0.7)
        for n in range(len(self.joined)):
            if age == self.JOIN + n * self.JOIN_GAP + 12:
                self._sound("land", 0.4)
                self._sound("checkpoint")
                self._chips.burst(self._share(self._joined_x(n), self.RIGHT.y - 30), 30, speed=9, spread=150)
        if self._leaving == 1 and self._choice in (NEXT, ONWARD, REPLAY):
            self._sound("dash", 0.6)

        # The preview follows the selection
        key = self.options_keys[self.widget.selected_index]
        wanted = key if key in (NEXT, ONWARD, REPLAY) else (self._shown_thumb or self.options_keys[0])
        if wanted != self._shown_thumb:
            self._thumb_age = 0 if self._shown_thumb is not None else 99
            self._shown_thumb = wanted
        self._thumb_age += 1

    def _retry(self) -> None:
        if self.joined and not self.intro_done:
            self.enter = True  # who joins is not skipped unseen: it all shows at once first
        else:
            super()._retry()

    def _leave(self, choice) -> None:
        from scripts.settings import settings
        from scripts.states.game import GameState, fresh_game_state
        from scripts.states.levels import LevelsState
        from scripts.states.menu import MenuState
        from scripts.states.story import next_level_state

        manager = self.manager
        if manager is None:
            return
        if choice == NEXT:
            settings.selected_level = self.next_level
            manager.set(next_level_state(self.current_level, GameState))
        elif choice == ONWARD:
            manager.set(next_level_state(self.current_level, LevelsState))
        elif choice == REPLAY:
            manager.set(fresh_game_state(self.current_level))
        elif choice == LEVELS:
            manager.set(LevelsState())
        else:
            manager.set(MenuState())

    # The run ------------------------------------------------------------
    def _bar_share(self, time_ms: float) -> float:
        """Where a time is on the time bar (0..1): the medals' times at NOTCHES."""
        from scripts.level_info import level_info

        info = level_info(self.current_level)
        gold, silver, bronze = info.gold_ms, info.silver_ms or info.gold_ms, info.bronze_ms or info.silver_ms
        if not gold:
            return 0.0
        stops = [
            (bronze * 1.6, 0.03),
            (bronze, NOTCHES[0]),
            (silver, NOTCHES[1]),
            (gold, NOTCHES[2]),
            (gold * 0.7, 1.0),
        ]
        if time_ms >= stops[0][0]:
            return stops[0][1]
        for (t0, s0), (t1, s1) in zip(stops, stops[1:]):
            if time_ms >= t1:
                return s1 if t0 <= t1 else s0 + (s1 - s0) * (t0 - time_ms) / (t0 - t1)
        return 1.0

    def _counted(self) -> float:
        from scripts.transitions import ease_out_cubic

        start, end = self.COUNT
        return ease_out_cubic(self._phase(start, end - start))

    def _progress(self) -> float:
        """How far the time bar has filled."""
        if self.time_ms is None:
            return 0.0
        return self._bar_share(self.time_ms) * self._counted()

    # Drawing on 1280x720 --------------------------------------------------
    def _at(self, x: float, y: float) -> tuple[int, int]:
        return round(self._origin[0] + x * self._scale), round(self._origin[1] + y * self._scale)

    def _px(self, n: float) -> int:
        return max(1, round(n * self._scale))

    def _rect(self, rect, dx: float = 0, dy: float = 0) -> pygame.Rect:
        x, y = self._at(rect[0] + dx, rect[1] + dy)
        return pygame.Rect(x, y, self._px(rect[2]), self._px(rect[3]))

    def _share(self, x: float, y: float) -> tuple[float, float]:
        return x / 1280, y / 720

    def _text(self, surface, text, size, color, pos, anchor="center", outline=2, alpha=1.0, grow=1.0):
        label = self._label(text, max(6, round(size * self._scale)), color, max(1, round(outline * self._scale)))
        if grow != 1.0:
            w, h = label.get_size()
            label = pygame.transform.scale(label, (max(1, round(w * grow)), max(1, round(h * grow))))
        return self._put(surface, label, self._at(*pos), anchor, alpha)

    def render(self, surface: pygame.Surface) -> None:
        from scripts.transitions import ease_out_back, ease_out_cubic, render_bars

        size = surface.get_size()
        w, h = size
        self._scale = min(w / 1280, h / 720)
        self._origin = ((w - 1280 * self._scale) / 2, (h - 720 * self._scale) / 2)

        self._render_backdrop(surface)
        self.confetti.render(surface)  # behind the title and the cards: nothing falls over what is to be read
        self._render_title(surface)

        # The cards slide in from their sides, the options with the right one
        k = ease_out_back(self._phase(self.CARDS, self.CARD_IN), 0.9)
        if k > 0:
            self._render_results(surface, -(self.LEFT.right + 40) * (1 - k))
        k = ease_out_back(self._phase(self.CARDS + 6, self.CARD_IN), 0.9)
        if k > 0:
            self._render_next(surface, (1280 - self.RIGHT.x + 40) * (1 - k))
        self._render_ninja(surface)
        self._chips.render(surface)

        if self._from_level:
            render_bars(surface, 1 - ease_out_cubic(self._phase(0, 18)))
        if self.intro_done:
            self._render_footer(surface, w, h)
        if self._leaving is not None:
            self._render_wipe(surface, w, h)

    def _render_backdrop(self, surface) -> None:
        """The level's last picture, blurring."""
        from scripts.transitions import ease_in_out_cubic

        blurred = self._backdrop_for(surface)
        k = ease_in_out_cubic(self._phase(0, self.BLUR))
        if k >= 1 or self.backdrop is None:
            gpu_renderer.blit_picture(surface, blurred)
            return
        gpu_renderer.blit_picture(surface, self.backdrop)
        gpu_renderer.blit_picture(surface, blurred, round(255 * k))

    # The title
    def _render_title(self, surface) -> None:
        from scripts.level_info import level_name
        from scripts.transitions import GOLD, card_lines, clamp01, ease_in_cubic, ease_out_cubic

        small, _ = card_lines(self.level)
        k = ease_out_cubic(self._phase(self.TITLE + 10, 18))
        if small and k > 0:
            drawn = self._text(surface, small, 15, (190, 218, 240), (640, 42), alpha=k)
            if drawn is not None:  # hairlines grow out of it
                reach = self._px(150 * k)
                for x0, x1 in (
                    (drawn.left - 14 - reach, drawn.left - 14),
                    (drawn.right + 14, drawn.right + 14 + reach),
                ):
                    gpu_renderer.draw_line(surface, GOLD, (x0, drawn.centery), (x1, drawn.centery), self._px(2))
        text = self.loc.translate("level_complete.title")
        font = self._ui.get_font(max(6, round(56 * self._scale)))
        left = self._origin[0] + 640 * self._scale - font.size(text)[0] / 2
        y = self._at(0, 92)[1]
        whole = self.TITLE + len(text) * self.LETTER_GAP + self.LETTER_IN
        for n, letter in enumerate(text):
            k = self._phase(self.TITLE + n * self.LETTER_GAP, self.LETTER_IN)
            if k <= 0 or letter.isspace():
                continue
            label = self._label(letter, max(6, round(56 * self._scale)), GOLD, self._px(4))
            cx = left + font.size(text[:n])[0] + font.size(letter)[0] / 2
            if k < 1:  # it comes down onto the picture from in front of it
                grow = 1 + 0.9 * (1 - ease_in_cubic(k))
                label = pygame.transform.scale(
                    label, (round(label.get_width() * grow), round(label.get_height() * grow))
                )
            self._put(surface, label, (cx, y), alpha=clamp01(k * 1.3))
        self._render_shine(surface, text, left, y, whole)
        k = ease_out_cubic(self._phase(whole - 6, 16)) - ease_out_cubic(self._phase(self.JOIN, 12)) * bool(self.joined)
        self._text(surface, level_name(self.level), 24, (244, 246, 252), (640, 146 + 10 * (1 - k)), alpha=k)

    def _render_shine(self, surface, text: str, left: float, y: int, start: int) -> None:
        """A band of light runs over the title once it stands, and now and then again."""
        t = (self._age - start) % 260
        if self._age < start or t >= 34:
            return
        font = self._ui.get_font(max(6, round(56 * self._scale)))
        key = ("shine", text, font.get_height())
        white = self._cache.get(key)
        if white is None:
            white = self._cache[key] = font.render(text, True, (255, 255, 255))
        w, h = white.get_size()
        band = max(4, w // 14)
        x = round((w + 2 * band + h) * t / 34) - band - h
        strip = max(1, h // 10)
        top = y - h // 2
        for sy in range(0, h, strip):  # slanted
            sx = x + h - sy
            area = pygame.Rect(sx, sy, band, strip).clip(white.get_rect())
            if area.w > 0 and area.h > 0:
                surface.blit(white, (round(left) + area.x, top + sy), area)

    # The left card
    def _render_results(self, surface, dx: float) -> None:
        from scripts.menu_theme import PANEL_BG, TEXT_MUTED, draw_card, draw_divider, format_time_ms
        from scripts.transitions import GOLD, ease_out_cubic

        card = self.LEFT
        shake = self._age - self.VERDICT - self.MEDAL_IN
        dy = 0.0
        if self.medal is not None and 0 <= shake < 10:
            dy = 5 * (1 - shake / 10) * math.cos(shake * 1.9)
        draw_card(surface, self._rect(card, dx, dy), bg=PANEL_BG, shadow_offset=self._px(8), radius=self._px(5))
        x0, y0 = card.x + dx, card.y + dy
        self._render_medal(surface, x0 + 122, y0 + 114)

        # The time, counting up, then how it compares to the best one
        x1, x2 = x0 + 250, x0 + card.w - 28
        done = self._age >= self.COUNT[1]
        self._text(
            surface, self.loc.translate("level_complete.time_label").upper(), 15, TEXT_MUTED, (x1, y0 + 36), "midleft"
        )
        if self.time_ms is None or done:
            time_text = self.time_str
        else:
            time_text = self._fmt(self.time_ms * self._counted())
        grow = 1 + 0.07 * (1 - self._phase(self.COUNT[1], 10)) if done else 1.0
        color = GOLD if self.new_best and self._age >= self.VERDICT else (255, 255, 255)
        self._text(surface, time_text, 46, color, (x1 - 3, y0 + 84), "midleft", 3, grow=grow)
        k = ease_out_cubic(self._phase(self.VERDICT, 12))
        if k > 0:
            before = self.old_best_ms if self.new_best else None
            if self.new_best:
                label = self.loc.translate("level_complete.old_best_label" if before else "level_complete.first_clear")
                value = format_time_ms(before) if before else ""
            else:
                label, value = self.loc.translate("level_complete.best_label"), self.best_time_str
            drawn = self._text(surface, label, 13, TEXT_MUTED, (x1, y0 + 134), "midleft", alpha=k)
            if value and drawn is not None:
                at = (drawn.right + self._px(10), drawn.centery)
                font_size = max(6, round(15 * self._scale))
                self._put(surface, self._label(value, font_size, (228, 234, 244), self._px(2)), at, "midleft", k)
            self._render_delta(surface, x2, y0 + 134, k)
        if self.new_best and self._age >= self.VERDICT:
            self._render_badge(surface, x2, y0 + 38)

        if self.has_medals:
            self._render_time_bar(surface, x1, x2, y0 + 214)
        line_y = self._at(0, y0 + 286)[1]
        draw_divider(surface, self._at(x0 + 28, 0)[0], self._at(x0 + card.w - 28, 0)[0], line_y)
        self._render_coins(surface, x0, y0 + 286)

    def _render_delta(self, surface, right: float, y: float, k: float) -> None:
        """How much faster or slower than the best time before this run."""
        from scripts.menu_theme import SUCCESS_GREEN
        from scripts.timer import Timer

        if self.time_ms is None:
            return
        best = self.old_best_ms
        if best is None or best == self.time_ms:
            return
        delta = int(self.time_ms - best)
        color = SUCCESS_GREEN if delta < 0 else (240, 150, 130)
        self._text(surface, Timer.format_delta(delta), 15, color, (right, y), "midright", alpha=k)

    def _render_badge(self, surface, right: float, y: float) -> None:
        """NEW BEST, stamped beside the time."""
        from scripts.transitions import ease_out_back

        text = self.loc.translate("level_complete.new_best_badge")
        size = max(6, round(17 * self._scale))
        key = ("badge", text, size)
        badge = self._cache.get(key)
        if badge is None:
            label = self._ui.get_font(size).render(text, True, (52, 30, 0))
            badge = pygame.Surface(
                (label.get_width() + self._px(24), label.get_height() + self._px(12)), pygame.SRCALPHA
            )
            box = badge.get_rect()
            pygame.draw.rect(badge, (18, 12, 8), box, border_radius=self._px(5))
            pygame.draw.rect(badge, (255, 208, 84), box.inflate(-4, -4), border_radius=self._px(4))
            badge.fill((255, 240, 176), (self._px(6), 3, box.w - 2 * self._px(6), self._px(2)))
            badge.blit(label, label.get_rect(center=box.center))
            self._cache[key] = badge
        k = max(0.01, ease_out_back(self._phase(self.VERDICT, 14), 2.6))
        w, h = badge.get_size()
        img = badge if k == 1 else pygame.transform.scale(badge, (max(1, round(w * k)), max(1, round(h * k))))
        x, cy = self._at(right, y)
        surface.blit(img, img.get_rect(center=(x - w // 2, cy)))

    def _render_medal(self, surface, x: float, y: float) -> None:
        """The medal lands in its empty slot, light turning behind it."""
        from scripts.level_info import next_medal_target
        from scripts.menu_theme import MEDAL_COLORS, MEDAL_TEXT_COLORS, TEXT_MUTED, format_target_ms
        from scripts.transitions import ease_in_cubic, ease_out_cubic

        cx, cy = self._at(x, y)
        landed = self._age - self.VERDICT - self.MEDAL_IN
        if self.medal is not None and landed >= 0:
            rays = self._rays(MEDAL_COLORS[self.medal][0], self._age // 3 % 15)
            rays.set_alpha(round(255 * ease_out_cubic(min(1.0, landed / 16))))
            surface.blit(rays, rays.get_rect(center=(cx, cy)))
        if not self.has_medals:  # a level without target times: simply cleared
            from scripts.menu_theme import pixel_check_icon

            icon = pixel_check_icon(scale=self._px(10))
            surface.blit(icon, icon.get_rect(center=(cx, cy)))
            self._text(surface, self.loc.translate("level_complete.cleared"), 17, (255, 255, 255), (x, y + 100))
            return
        if self.medal is None or landed < 0:
            slot = self._medal_image("none")
            surface.blit(slot, slot.get_rect(center=(cx, cy)))
        k = self._phase(self.VERDICT, self.MEDAL_IN)
        if self.medal is not None and k > 0:
            gleam = (landed - 24) % 200
            icon = self._medal_image(self.medal, gleam if landed >= 24 and gleam < 20 else -1)
            if landed < 0:
                grow = 1 + 0.8 * (1 - ease_in_cubic(k))
                icon = pygame.transform.scale(icon, (round(icon.get_width() * grow), round(icon.get_height() * grow)))
                icon.set_alpha(round(255 * min(1.0, k * 1.5)))
            surface.blit(icon, icon.get_rect(center=(cx, cy)))
            if 0 <= landed < 18:  # the blow runs out in a ring
                p = landed / 18
                radius = self._px(50 + 70 * ease_out_cubic(p))
                gpu_renderer.draw_circle(surface, (255, 244, 200), (cx, cy), radius, max(1, round(5 * (1 - p))))
        k = ease_out_cubic(self._phase(self.VERDICT + self.MEDAL_IN, 12))
        tier = self.medal or "none"
        color = MEDAL_TEXT_COLORS[tier] if self.medal else TEXT_MUTED
        self._text(surface, self.loc.translate(f"level_complete.medal_{tier}"), 17, color, (x, y + 100), alpha=k)
        target = next_medal_target(self.current_level, self.time_ms)
        if target is not None:
            name = self.loc.translate(f"level_complete.tier_{target[0]}")
            text = self.loc.translate("level_complete.next_medal", name, format_target_ms(target[1]))
            self._text(surface, text, 12, TEXT_MUTED, (x, y + 128), outline=1, alpha=k)

    def _medal_image(self, tier: str, gleam: int = -1) -> pygame.Surface:
        """The medal at three window px to the pixel; `gleam` (0..19) runs a light over it."""
        key = ("medal", tier, gleam, self._scale)
        img = self._cache.get(key)
        if img is None:
            img = draw_medal(tier, gleam)
            img = self._cache[key] = pygame.transform.scale(
                img, (self._px(3 * img.get_width()), self._px(3 * img.get_height()))
            )
        return img

    def _rays(self, color, step: int) -> pygame.Surface:
        """Twelve rays of light, turned by `step` * 2 degrees (15 steps bring them round again)."""
        size = self._px(236)
        key = ("rays", color, size, step)
        surf = self._cache.get(key)
        if surf is None:
            surf = pygame.Surface((size, size), pygame.SRCALPHA)
            c = size / 2
            for n in range(12):
                a = math.radians(n * 30 + step * 2)
                points = [(c, c)] + [(c + c * math.cos(a + d), c + c * math.sin(a + d)) for d in (-0.13, 0.13)]
                pygame.draw.polygon(surf, (*color, 120), points)
            fade = self._cache.get(("fade", size))
            if fade is None:
                small = pygame.Surface((32, 32), pygame.SRCALPHA)
                for y in range(32):
                    for x in range(32):
                        d = math.hypot(x - 15.5, y - 15.5) / 15.5
                        small.set_at((x, y), (255, 255, 255, round(255 * max(0.0, 1 - d) ** 0.9)))
                fade = self._cache[("fade", size)] = pygame.transform.smoothscale(small, (size, size))
            surf.blit(fade, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            self._cache[key] = surf
        return surf

    def _render_time_bar(self, surface, x0: float, x1: float, y: float) -> None:
        """The time on its way to the medals' times: the bar fills as it counts."""
        from scripts.level_info import level_info
        from scripts.menu_theme import MEDAL_COLORS, MEDAL_TEXT_COLORS, TEXT_LOCKED, format_target_ms, pixel_medal_icon
        from scripts.transitions import ease_out_back

        info = level_info(self.current_level)
        progress = self._progress()
        track = self._rect((x0, y, x1 - x0, 12))
        gpu_renderer.draw_rect(surface, (6, 9, 18), track.inflate(4, 4))
        gpu_renderer.draw_rect(surface, (30, 40, 62), track)
        lit = self._lit if self._age else 0
        color = MEDAL_COLORS[TIERS[lit - 1]][0] if lit else (118, 160, 200)
        fill = pygame.Rect(track.x, track.y, round(track.w * progress), track.h)
        if fill.w > 0:
            gpu_renderer.draw_rect(surface, color, fill)
            high = (min(255, color[0] + 60), min(255, color[1] + 50), min(255, color[2] + 60))
            gpu_renderer.draw_rect(surface, high, (fill.x, fill.y, fill.w, max(1, fill.h // 4)))
            head = pygame.Rect(fill.right - self._px(2), track.y - self._px(4), self._px(4), track.h + 2 * self._px(4))
            gpu_renderer.draw_rect(surface, (255, 255, 255), head)
        times = (info.bronze_ms, info.silver_ms, info.gold_ms)
        for n, (tier, share, ms) in enumerate(zip(TIERS, NOTCHES, times)):
            cx = track.x + round(track.w * share)
            on = n < lit
            gpu_renderer.draw_rect(
                surface, (6, 9, 18), (cx - self._px(1), track.y - self._px(2), self._px(3), track.h + self._px(4))
            )
            icon = pixel_medal_icon(tier if on else "none", max(1, round(2 * self._scale)))
            if on:  # pops as the bar passes it
                seen = self._cache.setdefault(("lit", n), self._age)
                k = ease_out_back(min(1.0, (self._age - seen + 1) / 10), 3.0)
                if k != 1:
                    icon = pygame.transform.scale_by(icon, max(0.2, k))
            surface.blit(icon, icon.get_rect(center=(cx, track.y - self._px(20))))
            color_t = MEDAL_TEXT_COLORS[tier] if on else TEXT_LOCKED
            label = self._label(format_target_ms(ms), max(6, round(13 * self._scale)), color_t, 1)
            self._put(surface, label, (cx, track.bottom + self._px(16)))

    def _render_coins(self, surface, x0: float, y0: float) -> None:
        """What the run earned: the parts come in one by one, and the sum with them."""
        from scripts.menu_theme import COIN_GOLD, PANEL_INNER, PILL_BG, TEXT_MUTED, draw_pill
        from scripts.transitions import ease_out_back

        came = [n for n in range(len(self.parts)) if self._age >= self.BONUS + n * self.BONUS_GAP]
        total = sum(self.parts[n][1] for n in came)
        fresh = self.BONUS + came[-1] * self.BONUS_GAP if came else 0
        grow = 1 + 0.16 * (1 - self._phase(fresh, 7)) if came else 1.0
        self._text(
            surface,
            self.loc.translate("level_complete.coins_label").upper(),
            15,
            TEXT_MUTED,
            (x0 + 30, y0 + 30),
            "midleft",
        )
        icon = self._coin(self._px(32))
        cx, cy = self._at(x0 + 32, y0 + 78)
        if icon is not None:
            surface.blit(icon, icon.get_rect(midleft=(cx, cy)))
        self._text(surface, f"+{total}" if total else "0", 32, COIN_GOLD, (x0 + 68, y0 + 78), "midleft", 3, grow=grow)

        # The parts, in rows of pills
        size = max(6, round(13 * self._scale))
        font = self._ui.get_font(size)
        left, right = self._at(x0 + 206, 0)[0], self._at(x0 + self.LEFT.w - 24, 0)[0]
        px, py = left, self._at(0, y0 + 16)[1]
        height, gap, pad = self._px(28), self._px(7), self._px(9)
        for n, (key, coins) in enumerate(self.parts):
            label, value = self.loc.translate(key), f"+{coins}"
            width = font.size(label)[0] + font.size(value)[0] + 3 * pad
            if px + width > right and px > left:
                px, py = left, py + height + gap
            if n in came:
                k = ease_out_back(self._phase(self.BONUS + n * self.BONUS_GAP, 9), 1.8)
                pill = pygame.Rect(px, py + round((1 - k) * self._px(14)), width, height)
                draw_pill(surface, pill, bg=PILL_BG, border=(*PANEL_INNER[:3], 90), radius=self._px(4))
                self._put(
                    surface, self._label(label, size, (228, 234, 244), 1), (pill.x + pad - 2, pill.centery), "midleft"
                )
                self._put(
                    surface, self._label(value, size, COIN_GOLD, 1), (pill.right - pad + 2, pill.centery), "midright"
                )
            px += width + gap

    # The right card
    def _render_next(self, surface, dx: float) -> None:
        from scripts.level_info import level_info, level_name, level_number
        from scripts.menu_theme import PANEL_BG, draw_card, draw_media_frame
        from scripts.transitions import GOLD, clamp01

        card = self.RIGHT
        draw_card(surface, self._rect(card, dx), bg=PANEL_BG, shadow_offset=self._px(8), radius=self._px(5))
        x0, y0 = card.x + dx, card.y
        shown = self._shown_thumb or self.options_keys[0]
        level = self.next_level if shown == NEXT else self.current_level
        if shown == ONWARD:
            head = "level_complete.road_goes_on"
        elif self.next_level is None:
            head = "level_complete.last_level"
        else:
            head = "level_complete.up_next" if shown == NEXT else "level_complete.play_again"
        self._text(surface, self.loc.translate(head).upper(), 14, GOLD, (x0 + 28, y0 + 24), "midleft")

        spot = self._rect((x0 + (card.w - self.THUMB[0]) / 2, y0 + 42, *self.THUMB))
        draw_media_frame(surface, spot)
        surface.blit(self._thumb(level, spot.size), spot)
        # The level's name on a dark strip along its lower edge
        strip = self._cache.get(("strip", spot.size))
        if strip is None:
            strip = pygame.Surface((spot.w, self._px(46)), pygame.SRCALPHA)
            for y in range(strip.get_height()):
                strip.fill((6, 9, 18, round(225 * min(1.0, 1.6 * y / strip.get_height()))), (0, y, spot.w, 1))
            self._cache[("strip", spot.size)] = strip
        surface.blit(strip, strip.get_rect(bottomleft=spot.bottomleft))
        info = level_info(level)
        number = f"{info.chapter}-{level_number(level)}" if info.chapter else ""
        slide = 1 - clamp01(self._thumb_age / 10)
        x, y = spot.x + self._px(12) + round(self._px(16) * slide**2), spot.bottom - self._px(15)
        size = max(6, round(16 * self._scale))
        if number:
            drawn = self._put(surface, self._label(number, size, GOLD, self._px(2)), (x, y), "midleft")
            x = drawn.right + self._px(6) if drawn is not None else x
        self._put(surface, self._label(level_name(level), size, (255, 255, 255), self._px(2)), (x, y), "midleft")
        if slide > 0:  # the preview changes in a blink of white
            flash = self._cache.get(("white", spot.size))
            if flash is None:
                flash = self._cache[("white", spot.size)] = pygame.Surface(spot.size)
                flash.fill((255, 255, 255))
            flash.set_alpha(round(120 * slide))
            surface.blit(flash, spot)
        self._render_options(surface, x0, y0 + 254)

    def _thumb(self, level, size) -> pygame.Surface:
        """The level's preview picture; without one, the level as it just ended."""
        from scripts.level_info import thumbnail_path

        key = ("thumb", level, size)
        img = self._cache.get(key)
        if img is None:
            path = thumbnail_path(level)
            try:
                src = pygame.image.load(path) if path else (self.backdrop or self.bg)
            except (OSError, pygame.error):
                src = self.backdrop or self.bg
            if src is None:
                src = pygame.Surface(size)
            elif isinstance(src, gpu_renderer.GPUSurface):
                src = src.to_surface()
            img = self._cache[key] = src if src.get_size() == size else pygame.transform.scale(src, size)
        return img

    def _render_options(self, surface, x0: float, y0: float) -> None:
        from scripts.menu_theme import TEXT_MUTED, draw_selection_bar, glide, pixel_play_icon

        self.widget.clear_hit_rects()
        k = self._phase(self.OPTIONS[0], self.OPTIONS[1] - self.OPTIONS[0])
        if k <= 0:
            return
        width = self.RIGHT.w - 44
        self._bar_y = bar_y = glide(self._bar_y, self.widget.selected_index)
        self.widget.spacing = self._px(self.ROW_H)
        if k >= 1:
            draw_selection_bar(
                surface,
                self._rect((x0 + 22, y0 + self.ROW_H * bar_y - 18, width, 36)),
                alpha=78,
                edge_w=self._px(5),
            )
        for n, key in enumerate(self.options_keys):
            come = min(1.0, max(0.0, k * 2.2 - n * 0.3))
            chosen = n == self.widget.selected_index
            near = max(0.0, 1 - abs(bar_y - n))  # the text leans toward the bar
            y = y0 + self.ROW_H * n
            if chosen and self._leaving is not None and self._leaving // 3 % 2:
                color: tuple = (255, 214, 102)  # it blinks as it is taken
            else:
                color = (255, 255, 255) if chosen else TEXT_MUTED
            x = x0 + 46 + 18 * near + 24 * (1 - come)
            self._text(surface, self.loc.translate(key), 21, color, (x, y), "midleft", alpha=come)
            if chosen and k >= 1:
                icon = pixel_play_icon((255, 160, 90), max(1, round(2 * self._scale)))
                nudge = 2 * math.sin(self._age * 0.14)
                surface.blit(icon, icon.get_rect(center=self._at(x0 + 46 + nudge, y)))
            row = self._rect((x0 + 22, y - 18, width, 36))
            self.widget.record_row(n, row, pad_x=0)

    def _render_ninja(self, surface) -> None:
        """The ninja drops onto the right card, looks around and dashes off with the choice."""
        for n, (_, poses) in enumerate(self.joined):
            self._render_figure(surface, poses, self._joined_x(n), self.JOIN + n * self.JOIN_GAP, 3 + 3 * n)
        self._render_figure(surface, self._poses(), self.RIGHT.right - 52.0, self.NINJA_IN)
        self._render_joined(surface)

    def _joined_x(self, n: int) -> float:
        """Where the `n`th who joins stands: beside the ninja, looking the same way."""
        return self.RIGHT.right - 110.0 - 54 * n

    def _render_joined(self, surface) -> None:
        """Who just joined, in place of the level's name."""
        from scripts.menu_theme import TEXT_MUTED
        from scripts.transitions import GOLD, clamp01, ease_out_back

        came = [n for n in range(len(self.joined)) if self._age >= self.JOIN + n * self.JOIN_GAP + 12]
        if not came:
            return
        skin = self.joined[came[-1]][0]
        key = f"level_complete.joins.{skin.attr}"
        text = self.loc.translate(key)
        if text == key:
            text = self.loc.translate("level_complete.joins", skin.name)
        k = self._phase(self.JOIN + came[-1] * self.JOIN_GAP + 12, 14)
        grow = 0.7 + 0.3 * ease_out_back(k, 2.4)
        self._text(surface, text, 22, GOLD, (640, 142), outline=3, alpha=clamp01(k * 2), grow=grow)
        self._text(surface, self.loc.translate("level_complete.joins_hint"), 12, TEXT_MUTED, (640, 169), alpha=k)

    def _render_figure(self, surface, poses: dict, x: float, start: int, behind: int = 0) -> None:
        """Somebody who drops onto the right card at frame `start`, and dashes off
        `behind` frames after the choice."""
        from scripts.transitions import clamp01

        t = self._age - start
        if t < 0 or not poses.get("idle"):
            return
        ground = float(self.RIGHT.y + 2)
        sx = sy = 1.0
        frames = poses["idle"]
        pose = frames[max(0, t - 12) // 6 % len(frames)]
        if t < 12:
            pose = (poses["jump"] or frames)[0]
            ground -= 230 * (1 - (t / 12) ** 2)
            sx, sy = 0.9, 1.12
        elif t < 22:
            k = (t - 12) / 10
            squash = 0.26 * (1 - k) * math.cos(k * math.pi * 1.5)
            sx, sy = 1 + squash, 1 - squash
        if self._leaving is not None and self._leaving > behind and self._choice in (NEXT, ONWARD, REPLAY):
            k = clamp01((self._leaving - behind) / 12)
            pose = (poses["jump"] or frames)[0]
            x += 260 * k * k
            ground -= 46 * math.sin(k * math.pi / 2)
            sx, sy = 1.15, 0.9
        w, h = pose.get_size()
        pose = pygame.transform.scale(pose, (self._px(w * sx), self._px(h * sy)))
        surface.blit(pose, pose.get_rect(midbottom=self._at(x, ground)))

    def _render_footer(self, surface, w: int, h: int) -> None:
        from scripts.menu_theme import community_links, draw_link_pills

        self._ui.render_menu_ui_element(surface, self.loc.translate("menu.enter_hint"), 20, h - 40)
        self._link_hits = []
        if w >= 640:
            self._link_hits = draw_link_pills(
                surface, community_links(), right=w - 20, bottom=h - 14, hover_pos=self._hover_pos
            )

    def _render_wipe(self, surface, w: int, h: int) -> None:
        """Black sweeps in on a slant with a golden edge, until nothing is left."""
        from scripts.transitions import GOLD, clamp01, ease_in_out_cubic

        k = ease_in_out_cubic(clamp01((self._leaving or 0) / (self.FADE_OUT - 2)))
        lean = h // 3
        edge = round(-lean + (w + 2 * lean) * k)
        for width, color in ((self._px(26), GOLD), (self._px(9), (255, 255, 255)), (0, (0, 0, 0))):
            if edge + width + lean <= 0:
                continue
            points = [(-lean, 0), (edge + width + lean, 0), (edge + width - lean, h), (-lean, h)]
            gpu_renderer.draw_polygon(surface, color, points)

    # (The parts of the shared layout this screen does not use)
    def _render_header(self, surface, cx: int, cy: int) -> None:
        self._render_title(surface)


__all__ = ["LevelCompleteState"]
