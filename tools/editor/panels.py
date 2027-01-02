"""The bars around the level: the top bar, the palette, the panel on the right, the status line.

Each is a function that draws it with the controls of ui.py (`Ui`); nothing is
kept here. What a panel shows comes from the editor and the level, what it
changes goes through the editor's actions.
"""

from __future__ import annotations

import time

import pygame

from scripts import hints
from scripts.enemy_kinds import BY_VARIANT
from scripts.ground import KINDS
from tools.editor import catalog, commands, overlays, ui
from tools.editor import selection as sel_
from tools.editor.words import KEYS
from tools.worlds import lint, roster

PAD = 14
CELL = 46  # palette cell
GAP = 6
ROW_H = 28  # a row of a list
CARD = (124, 96)  # an element or stamp
PAPER, PAPER_ON = (132, 160, 182), (164, 194, 216)  # behind their pictures
TS = ui.TS
SKIES = (
    (None, "Sky"),
    ("background-dusk.png", "Dusk"),
    ("background-fire.png", "Fire Mountain"),
    ("background-cave.png", "Cave"),
    ("background-desert.png", "Desert"),
    ("background-mars.png", "Mars"),
    ("background-lagoon.png", "Lagoon"),
    ("background-deep.png", "Deep sea"),
    ("background-jungle.png", "Jungle"),
)
MAP_COLORS = {
    "grass": (70, 150, 82),
    "stone": (112, 116, 130),
    "sand": (214, 180, 112),
    "mars": (190, 92, 58),
    "reef": (110, 110, 160),
    "wreck": (130, 96, 70),
    "jungle": (44, 120, 92),
    "coin": (255, 214, 70),
    "heart": (255, 90, 110),
    "flag": (255, 255, 255),
    "checkpoint": (120, 255, 170),
    "spikes": (225, 225, 235),
    "flamejet": (255, 140, 50),
    "sawblade": (225, 225, 235),
    "moving_platform": (150, 200, 255),
    "spring": (180, 255, 120),
}
MAP_SIDE = 260  # px of the small map


def tip(ed, name: str, more: str = "") -> str:
    """The tip of a button that does a command: its name and key."""
    key = commands.key_of(ed.commands, name)
    return (f"{name}  ({key})" if key else name) + (f": {more}" if more else "")


# --- the top bar --------------------------------------------------------------------


def top(ed, rect: pygame.Rect) -> None:
    u, f = ed.ui, ed.fonts
    pygame.draw.rect(u.surf, ui.PANEL, rect)
    pygame.draw.line(u.surf, ui.BORDER, rect.bottomleft, (rect.right, rect.bottom - 1))
    level = ed.level
    h = rect.h - 22
    x = 12
    r = pygame.Rect(x, rect.y + 11, 88, h)
    u.button(r, "Levels", ed.open_browser, icon=ui.icon_levels, tip=tip(ed, "Levels"))
    x = r.right + 10
    place = ed.place_of(level.doc.name)
    name = f"{place}  {level.title}" if place else level.title
    for label, step, what in (("‹", -1, "Level before"), ("›", 1, "Level after")):
        r = pygame.Rect(x, rect.y + 11, 24, h)
        u.button(r, label, lambda step=step: ed.neighbour(step), font=f.bold, tip=tip(ed, what), enabled=bool(place))
        x = r.right + 4
    x += 8
    actions = [
        ("Save", ed.save, tip(ed, "Save"), level.unsaved, level.unsaved),
        ("Redo", lambda: ed.undo(redo=True), _step_tip(ed, "Redo", level.doc.undone), bool(level.doc.undone), False),
        ("Undo", ed.undo, _step_tip(ed, "Undo", level.doc.done), bool(level.doc.done), False),
    ]
    bx = rect.right - 12
    r = pygame.Rect(bx - 92, rect.y + 11, 92, h)
    u.button(r, "Play", lambda: ed.start_play(here=False), icon=ui.icon_play, strong=True, tip=_play_tip(ed))
    bx = r.left - 8
    for label, action, text, enabled, strong in actions:
        w = f.small.size(label)[0] + 26
        r = pygame.Rect(bx - w, rect.y + 11, w, h)
        u.button(r, label, action, tip=text, enabled=enabled, active=strong)
        bx = r.left - 8
    tabs = pygame.Rect(bx - 176, rect.y + 9, 168, rect.h - 18)
    names = [("tiles", "Tiles", "Draw the level"), ("route", "Route", tip(ed, "Route mode"))]
    u.tabs(tabs, names, "route" if ed.route.active else "tiles", lambda _name: ed.toggle_route_mode())
    room = tabs.left - 16 - x
    r = u.text(name, (x, rect.centery), f.title, ui.TEXT, "midleft", max(40, room - 130))
    if level.unsaved:
        pygame.draw.circle(u.surf, ui.WARN, (r.right + 16, rect.centery), 4)
        u.text("Not saved", (r.right + 26, rect.centery), f.small, ui.WARN, "midleft")
    elif room > r.w + 80:
        u.text("✓ Saved", (r.right + 14, rect.centery), f.small, ui.OK, "midleft")


def _step_tip(ed, name: str, steps: list) -> str:
    return tip(ed, name, steps[-1].label if steps else "")


def _play_tip(ed) -> str:
    here = commands.key_of(ed.commands, "Play from the mouse")
    start = commands.key_of(ed.commands, "Play from the start")
    return f"Play the level as it is now, from its start ({start}). {here} plays from the mouse, Esc comes back"


def play_bar(ed, rect: pygame.Rect) -> None:
    """The bar over a level that is played."""
    u, f, play = ed.ui, ed.fonts, ed.play
    pygame.draw.rect(u.surf, ui.PANEL, rect)
    pygame.draw.line(u.surf, ui.ACCENT, rect.topleft, rect.topright, 2)
    bx = rect.right - 12
    for label, action, on, text in (
        ("Back  Esc", ed.stop_play, False, "Back to the drawing (Esc)"),
        ("Again  F5", play.restart, False, "From the same place again (F5)"),
        ("Unhurt  F7", lambda: setattr(play, "unhurt", not play.unhurt), play.unhurt, "Hits pass through (F7)"),
        ("Slow  F6", lambda: setattr(play, "slow", not play.slow), play.slow, "Half as fast (F6)"),
        ("Sound  F9", ed.toggle_sound, bool(ed.prefs["sound"]), "Music and sounds on or off (F9)"),
        ("Full screen  F11", ed.toggle_fullscreen, ed.full, "The whole screen (F11)"),
    ):
        w = f.small.size(label)[0] + 26
        r = pygame.Rect(bx - w, rect.y + 4, w, rect.h - 7)
        u.button(r, label, action, active=on, tip=text)
        bx = r.left - 8
    x, y = play.game.player.rect().center
    text = f"{play.trail.seconds:.1f} s   ·   tile {int(x // TS)}, {int(y // TS)}"
    if ed.away:
        text = "waits while another window is in front"
    room = bx - 16 - 20 - f.small.size(text)[0]
    name = ui.fit_text(f, ("Planned run: " if play.plan else "") + ed.level.title, f.title, max(60, room))
    r = u.text(name, (16, rect.centery), f.title, ui.TEXT, "midleft")
    u.text(text, (r.right + 20, rect.centery), f.small, ui.DIM, "midleft", max(20, bx - r.right - 28))


def banner(ed, view: pygame.Rect, b) -> None:
    """A line at the top of the level, with its answers."""
    u, f = ed.ui, ed.fonts
    widths = [f.small.size(label)[0] + 26 for label, _act in b.answers]
    room = view.w - 24 - sum(widths) - 8 * len(widths) - 28
    text = ui.fit_text(f, b.text, f.small, room)
    w = f.small.size(text)[0] + sum(widths) + 8 * len(widths) + 28
    r = pygame.Rect(0, view.y + 10, w, 40)
    r.centerx = view.centerx
    u.panel(r, ui.PANEL, 8, ui.WARN)
    u.hit(r)
    u.text(text, (r.x + 14, r.centery), f.small, ui.TEXT, "midleft")
    x = r.right - 6
    for (label, act), bw in zip(reversed(b.answers), reversed(widths), strict=True):
        u.button(pygame.Rect(x - bw, r.y + 6, bw, 28), label, act)
        x -= bw + 8


# --- the left side -------------------------------------------------------------------


def left(ed, rect: pygame.Rect) -> None:
    u = ed.ui
    pygame.draw.rect(u.surf, ui.PANEL, rect)
    pygame.draw.line(u.surf, ui.BORDER, (rect.right - 1, rect.top), (rect.right - 1, rect.bottom))
    if ed.route.active:
        route_panel(ed, rect)
        return
    x, y, w = rect.x + PAD, rect.y + 12, rect.w - 2 * PAD
    n = len(ed.tools)
    side = (w - (n - 1) * GAP) // n
    names = {
        "select": "Select and move",
        "brush": "Brush",
        "rect": "Box",
        "fill": "Fill a room",
        "pick": "Pick a tile",
        "mark": "Write a hint",
    }
    for i, tool in enumerate(ed.tools.values()):
        r = pygame.Rect(x + i * (side + GAP), y, side, 38)
        key = commands.key_of(ed.commands, names[tool.name])
        on = ed.tool is tool and ed.floating is None
        text = f"{tool.label}  ({key}): {tool.tip}"
        u.button(
            r,
            "",
            lambda t=tool: ed.use_tool(t.name),
            active=on,
            icon=tool.icon,
            key=key if len(key) == 1 else "",
            tip=text,
        )
    y += 48
    tabs = [
        ("tiles", "Tiles", "Every tile and object"),
        ("elements", "Elements", tip(ed, "Elements", "ready parts, made to measure")),
        ("stamps", "Stamps", "Pieces of your own levels"),
    ]
    u.tabs(pygame.Rect(x, y, w, 34), tabs, ed.palette_tab, lambda name: setattr(ed, "palette_tab", name))
    y += 44
    below = pygame.Rect(rect.x, y, rect.w - 1, rect.bottom - y)
    {"tiles": palette, "elements": elements, "stamps": stamps}[ed.palette_tab](ed, below)


def palette(ed, rect: pygame.Rect) -> None:
    u, f = ed.ui, ed.fonts
    x, y, w = rect.x + PAD, rect.y, rect.w - 2 * PAD
    card = pygame.Rect(x, y, w, 56)
    u.panel(card)
    box = pygame.Rect(card.x + 6, card.y + 6, 44, 44)
    pygame.draw.rect(u.surf, ui.CANVAS, box, border_radius=6)
    icon = ed.pics.icon(ed.group, ed.variant, 38)
    u.surf.blit(icon, icon.get_rect(center=box.center))
    u.text(catalog.GROUP_NAMES.get(ed.group, ed.group), (box.right + 12, card.y + 10), f.bold)
    more = "the edges fit by themselves" if ed.group in KINDS else catalog.variant_name(ed.group, ed.variant)
    u.text(more, (box.right + 12, card.y + 31), f.small, ui.DIM, width=card.right - box.right - 18)
    y = card.bottom + 8
    third = (w - 2 * GAP) // 3
    snap = tip(ed, "Snap to the grid", "off places coins, enemies and banners freely")
    u.button(pygame.Rect(x, y, third, 30), "Snap  G", ed.toggle_snap, active=ed.snap, tip=snap)
    r = pygame.Rect(x + third + GAP, y, third, 30)
    u.button(r, "Square  M", ed.toggle_square, active=ed.square, tip=tip(ed, "Square brush"))
    r = pygame.Rect(r.right + GAP, y, x + w - r.right - GAP, 30)
    u.panel(r, ui.PANEL_2, 6, ui.BORDER)
    u.text(f"{ed.size} × {ed.size}", r.center, f.small, ui.TEXT if ed.square else ui.FAINT, "center")
    u.hit(r, None, "Size of the square brush: [ and ], or the wheel here", wheel=ed.resize_brush)
    for sign, dx, step in (("−", 0, -1), ("+", r.w - 22, 1)):
        b = pygame.Rect(r.x + dx, r.y, 22, r.h)
        u.text(sign, b.center, f.bold, ui.TEXT if u.over(b) else ui.DIM, "center")
        u.hit(b, lambda step=step: ed.resize_brush(step), "Size of the square brush: [ and ]", wheel=ed.resize_brush)
    y += 40
    pygame.draw.line(u.surf, ui.BORDER, (rect.x, y), (rect.right - 1, y))

    area = pygame.Rect(rect.x, y + 1, rect.w, rect.bottom - y - 1)
    cols = max(1, (area.w - 2 * PAD + GAP) // (CELL + GAP))
    rows = [(title, [(g, v) for g in groups for v in catalog.cells_of(g, ed.assets)]) for title, groups in SECTIONS]
    content = sum(30 + (len(cells) + cols - 1) // cols * (CELL + GAP) + 6 for _t, cells in rows) + 12
    at = ed.scroll_area("palette", area, content)
    cy = area.y + 8 - at
    for title, cells in rows:
        u.text(title.upper(), (x, cy + 8), f.small, ui.FAINT)
        cy += 30
        for i, (g, v) in enumerate(cells):
            c = pygame.Rect(x + (i % cols) * (CELL + GAP), cy + (i // cols) * (CELL + GAP), CELL, CELL)
            if c.bottom < area.top or c.top > area.bottom:
                continue
            on = (g, v) == (ed.group, ed.variant)
            hover = u.over(c)
            pygame.draw.rect(u.surf, ui.ACCENT_DIM if on else ui.PANEL_3 if hover else ui.PANEL_2, c, border_radius=7)
            if on or hover:
                pygame.draw.rect(u.surf, ui.ACCENT if on else ui.BORDER, c, 2 if on else 1, border_radius=7)
            ic = ed.pics.icon(g, v, CELL - 8)
            u.surf.blit(ic, ic.get_rect(center=c.center))
            u.hit(c, lambda g=g, v=v: ed.select_tile(g, v), tile_tip(g, v))
        cy += (len(cells) + cols - 1) // cols * (CELL + GAP) + 6
    u.end_scroll()


SECTIONS = catalog.SECTIONS


def tile_tip(group: str, variant: int) -> str:
    name = catalog.variant_name(group, variant)
    text = catalog.GROUP_NAMES.get(group, group) + (f" · {name}" if name else "")
    kind = BY_VARIANT.get(variant) if group == catalog.SPAWNER and variant else None
    return text + (f": {catalog.ENEMY_TIPS[kind.name]}" if kind is not None and kind.name in catalog.ENEMY_TIPS else "")


def cards(ed, name: str, rect: pygame.Rect, sections: list, empty: str = "") -> None:
    """Pictures to pick from, two in a row: (title, [(label, tip, clip, action, delete)])."""
    u, f = ed.ui, ed.fonts
    w, h = (rect.w - 2 * PAD - 8) // 2, CARD[1]
    content = sum((30 if title else 0) + (len(rows) + 1) // 2 * (h + 8) for title, rows in sections) + 20
    at = ed.scroll_area(name, rect, content)
    y = rect.y + 4 - at
    if empty:
        u.paragraph(empty, rect.x + PAD, y + 4, rect.w - 2 * PAD)
    for title, rows in sections:
        if title:
            u.text(title.upper(), (rect.x + PAD, y + 8), f.small, ui.FAINT)
            y += 30
        for i, (label, text, clip, action, delete) in enumerate(rows):
            r = pygame.Rect(rect.x + PAD + (i % 2) * (w + 8), y + i // 2 * (h + 8), w, h)
            if r.bottom < rect.top or r.top > rect.bottom:
                continue
            on = ed.floating is not None and ed.floating.clip.name == clip.name
            hover = u.over(r)
            u.panel(r, ui.ACCENT_DIM if on else ui.PANEL_3 if hover else ui.PANEL_2, 7, ui.ACCENT if on else ui.BORDER)
            box = pygame.Rect(r.x + 5, r.y + 5, r.w - 10, r.h - 27)
            pygame.draw.rect(u.surf, PAPER_ON if on or hover else PAPER, box, border_radius=5)
            box.inflate_ip(-8, -8)
            img = ed.pics.clip(clip)
            cut = img.get_bounding_rect()
            k = min(box.w / max(1, cut.w), box.h / max(1, cut.h), 2)
            size = (max(1, round(cut.w * k)), max(1, round(cut.h * k)))
            small = ed.pics.scaled(("card", clip.serial, size), 1, lambda: ui.scale_image(img.subsurface(cut), size))
            u.surf.blit(small, small.get_rect(center=box.center))
            u.text(label, (r.centerx, r.bottom - 11), f.small, ui.TEXT, "center", r.w - 8)
            u.hit(r, action, text)
            if delete is not None and hover:
                x = pygame.Rect(r.right - 22, r.y + 4, 18, 18)
                u.button(x, "×", delete, tip="Throw this stamp away")
        y += (len(rows) + 1) // 2 * (h + 8)
    u.end_scroll()


def elements(ed, rect: pygame.Rect) -> None:
    from tools.worlds.elements import ELEMENTS, GROUPS

    kind = ed.ground_kind_for_element()
    sections = []
    for group in GROUPS:
        rows = []
        for name, el in ELEMENTS.items():
            if el.group == group:
                clip = ed.element_clip(name, kind)
                rows.append((name, el.tip, clip, lambda name=name: ed.hold_element(name), None))
        sections.append((group, rows))
    cards(ed, "elements", rect, sections)


def stamps(ed, rect: pygame.Rect) -> None:
    u = ed.ui
    x, y, w = rect.x + PAD, rect.y, rect.w - 2 * PAD
    r = pygame.Rect(x, y, w, 30)
    if ed.sel:
        hint = "Name the selection to keep it"
        u.field(r, "stamp", "", ed.save_stamp, hint=hint)
    else:
        u.panel(r, ui.PANEL_2, 6, ui.BORDER)
        u.text("Select a piece to keep it as a stamp", (r.x + 10, r.centery), ed.fonts.small, ui.FAINT, "midleft")
    rows = []
    for name, clip in ed.stamp_clips().items():
        label = name.replace("-", " ").capitalize()
        size = f"{clip.size[0]} × {clip.size[1]} tiles"
        act = lambda clip=clip, label=label: ed.hold(clip, f"Place {label.lower()}", stays=True)  # noqa: E731
        rows.append((label, size, clip, act, lambda name=name: ed.drop_stamp(name)))
    empty = "" if rows else "A stamp is a piece of a level you keep: it is saved with the project, for every level."
    cards(ed, "stamps", pygame.Rect(rect.x, y + 40, rect.w, rect.bottom - y - 40), [("", rows)], empty)


def route_panel(ed, rect: pygame.Rect) -> None:
    from tools.editor.route import FAILED, GROUND, GUIDE, STOP

    u, f, layer = ed.ui, ed.fonts, ed.route
    route = layer.route
    x, y, w = rect.x + PAD, rect.y + 14, rect.w - 2 * PAD
    u.text("Route", (x, y), f.title)
    u.text(f"{len(route)} stops", (x + w, y + 3), f.small, ui.DIM, "topright")
    y += 34
    third = (w - 16) // 3

    def shift() -> bool:
        return bool(pygame.key.get_mods() & pygame.KMOD_SHIFT)

    def act(run):
        def go():
            run()
            if layer.status:
                ed.flash(layer.status)

        return go

    planning = layer.planning
    for i, (label, run, text) in enumerate(
        (
            ("Draft  N", lambda: layer.draft(shift()), "From the start over the banners to the flag (Shift: replace)"),
            ("Best run  L", lambda: layer.from_replay(shift()), "The way of your best run (Shift: replace)"),
            ("Stop" if planning else "Plan  P", layer.stop if planning else layer.plan, "Save, then find the way"),
        )
    ):
        r = pygame.Rect(x + i * (third + 8), y, third, 32)
        u.button(r, label, act(run), tip=text, active=planning and i == 2)
    y += 40
    if planning and layer.job is not None:
        bar = pygame.Rect(x, y, w, 4)
        pygame.draw.rect(u.surf, ui.PANEL_3, bar, border_radius=2)
        pygame.draw.rect(u.surf, ui.ACCENT, (bar.x, bar.y, round(bar.w * layer.job.share), 4), border_radius=2)
        y += 8
    text, good = (layer.status, layer.failed_at is None) if layer.status else ed.level.checks.route_text
    y = u.paragraph(text, x, y + 2, w, color=ui.DIM if good else ui.WARN, lines=3) + 8
    lx = x
    for name, color in (("stand", GROUND), ("pass", STOP), ("guide", GUIDE), ("not reached", FAILED)):
        pygame.draw.rect(u.surf, color, (lx, y + 4, 10, 10), border_radius=2)
        lx = u.text(name, (lx + 15, y), f.small, ui.DIM).right + 10
    y += 26
    if layer.selected is not None and layer.selected < len(route):
        wp = route[layer.selected]
        u.field(pygame.Rect(x, y, w, 30), f"stop {layer.selected}", wp.label, layer.rename, hint="Name of the stop")
        y += 38
    pygame.draw.line(u.surf, ui.BORDER, (rect.x, y), (rect.right - 1, y))
    area = pygame.Rect(rect.x, y + 1, rect.w - 1, rect.bottom - y - 1)
    if layer.selected is not None and ed.followed != (layer.selected, len(route)):
        # keep the selected row in sight when it changes by key
        first, at = layer.selected * ROW_H, ed.scrolls.get("route", 0)
        ed.scrolls["route"] = min(first, max(at, first + ROW_H - area.h + 8))
        ed.followed = (layer.selected, len(route))
    at = ed.scroll_area("route", area, len(route) * ROW_H + 8)
    if not route:
        u.text("No route yet.", (x, area.y + 14), f.ui, ui.DIM)
        u.text("Drag over the level, or press N.", (x, area.y + 38), f.small, ui.FAINT)
    for i, wp in enumerate(route):
        r = pygame.Rect(area.x + 6, area.y + 4 + i * ROW_H - at, area.w - 14, ROW_H - 2)
        if r.bottom < area.top or r.top > area.bottom:
            continue
        on = i == layer.selected
        if on or u.over(r):
            u.panel(r, ui.ACCENT_DIM if on else ui.PANEL_2, 6)
        color = FAILED if i == layer.failed_at else GUIDE if wp.guide else GROUND if wp.ground else STOP
        pygame.draw.rect(u.surf, color, (r.x + 8, r.centery - 5, 10, 10), border_radius=2)
        u.text(str(i + 1), (r.x + 48, r.centery), f.small, ui.DIM, "midright")
        u.text(wp.label, (r.x + 58, r.centery), f.small, ui.TEXT, "midleft", r.w - 66)

        def go(i=i, wp=wp):
            layer.selected = i
            ed.center_on((wp.x0 + wp.x1 + 1) / 2 * TS, (wp.y0 + wp.y1 + 1) / 2 * TS)

        u.hit(r, go)
    u.end_scroll()


# --- the right side --------------------------------------------------------------------------


def right(ed, rect: pygame.Rect) -> None:
    u = ed.ui
    pygame.draw.rect(u.surf, ui.PANEL, rect)
    pygame.draw.line(u.surf, ui.BORDER, rect.topleft, rect.bottomleft)
    x, w = rect.x + PAD, rect.w - 2 * PAD
    checks = ed.level.checks
    n = len(checks.errors) + len(checks.warnings)
    tabs = [
        ("properties", "Object", "What is selected, and its settings"),
        ("level", "Level", tip(ed, "Name, story, sky, medals")),
        ("checks", f"Checks {n}" if n else "Checks ✓", tip(ed, "Checks", "what is wrong with the level")),
        ("keys", "Keys", "Every key"),
    ]
    u.tabs(pygame.Rect(x, rect.y + 12, w, 34), tabs, ed.panel_tab, lambda name: setattr(ed, "panel_tab", name))
    if checks.errors:
        cell = (w - 6) / len(tabs)
        pygame.draw.circle(u.surf, ui.ERR, (round(x + 3 + 3 * cell - 8), rect.y + 20), 4)
    area = pygame.Rect(rect.x + 1, rect.y + 54, rect.w - 1, rect.h - 54)
    draw = TABS[ed.panel_tab]
    name = f"panel {ed.panel_tab}"
    at = ed.scroll_area(name, area, ed.heights.get(name, 0))
    y0 = area.y + 4 - at
    y = draw(ed, x, y0, w)
    ed.heights[name] = y - y0 + 24
    u.end_scroll()


def properties(ed, x: int, y: int, w: int) -> int:
    """What is at the mouse or selected, with its settings."""
    u, f = ed.ui, ed.fonts
    if ed.element is not None and ed.floating is not None:
        return element_numbers(ed, x, y, w)
    if not ed.sel:
        u.text("Nothing is selected", (x, y), f.bold)
        text = (
            f"Press {commands.key_of(ed.commands, 'Select and move')} and click an object, a tile or a hint, "
            "or drag a frame around a piece of the level. Its settings are here then."
        )
        y = u.paragraph(text, x, y + 26, w) + 12
        return add_marks(ed, x, y, w)
    one = ed.one_selected()
    title = ed.one_name() if one is not None else ed.selection_text()
    u.text(title[:1].upper() + title[1:], (x, y), f.title, width=w)
    y += 28
    if one is not None and one[0] == "mark":
        y = mark_fields(ed, *one[1], x, y, w)
    else:
        y = object_fields(ed, x, y, w)
    half = (w - 8) // 2
    y += 6
    buttons = [
        ("Duplicate", "Duplicate", ed.duplicate, None),
        ("Delete", "Delete the selection", ed.delete, None),
        ("Mirror", "Mirror left to right", lambda: ed.flip("x"), ui.icon_mirror_x),
        ("Mirror", "Mirror upside down", lambda: ed.flip("y"), ui.icon_mirror_y),
    ]
    for i, (label, name, act, icon) in enumerate(buttons):
        r = pygame.Rect(x + (i % 2) * (half + 8), y + (i // 2) * 36, half, 30)
        u.button(r, label, act, tip=tip(ed, name), icon=icon)
    return y + 80


def object_fields(ed, x: int, y: int, w: int) -> int:
    """The settings the selected objects share."""
    u = ed.ui
    found = ed.level.once(
        "objects",
        lambda: [t for c in sorted(ed.sel.tiles) if (t := ed.doc.at(c)) is not None and catalog.props_of(t)],
    )
    kinds = {t["type"] for t in found}
    if len(kinds) != 1:
        if len(kinds) > 1:
            y = u.paragraph("Objects of one kind can be set together: select only them.", x, y, w) + 6
        return y
    if len(found) > 1:
        u.text(f"All {len(found)} are set together", (x, y), ed.fonts.small, ui.DIM)
        y += 24
    first = found[0]
    for prop in catalog.props_of(first):
        values = {prop.value(t) for t in found}
        value = prop.value(first)
        if prop.choices:
            picked = value if len(values) == 1 else None
            y = u.choice(x, y, w, prop.label, prop.choices, picked, lambda v, p=prop: ed.set_prop(p, v), prop.tip) + 4
            continue

        def step(n, p=prop, v=value):
            ed.set_prop(p, p.clamp(v + n * p.step))

        def slide(share, p=prop):
            ed.set_prop(p, p.clamp(p.lo + round(share * (p.hi - p.lo) / p.step) * p.step))

        text = prop.text(value) if len(values) == 1 else "mixed"
        dim = prop.name not in first
        share = (value - prop.lo) / (prop.hi - prop.lo)
        u.number(pygame.Rect(x, y, w, 32), prop.label, text, step, tip=prop.tip, dim=dim, share=share, slide=slide)
        y += 38
    if kinds == {catalog.SPAWNER} and len(found) == 1:
        y = enemy_facts(ed, first, x, y + 4, w)
    return y


def enemy_facts(ed, tile: dict, x: int, y: int, w: int) -> int:
    u, doc = ed.ui, ed.doc
    kind = BY_VARIANT.get(tile.get("variant", 1))
    if kind is None:
        return u.paragraph("An enemy this version of the game does not know.", x, y, w) + 4
    y = u.paragraph(catalog.ENEMY_TIPS.get(kind.name, "").capitalize() + ".", x, y, w) + 4
    cell = (tile["pos"][0], tile["pos"][1])
    left, right_ = overlays.walk(doc, cell, kind.pace)
    y = u.paragraph(f"Room to walk: {right_ - left + 1} tiles.", x, y, w) + 4
    if isinstance(doc.map_id, int):
        fit = ed.level.once(("suits", cell), lambda: kind_for(doc, cell))
        if fit != kind.name:
            variant = next(v for v, k in BY_VARIANT.items() if k.name == fit)
            r = pygame.Rect(x, y + 2, w, 30)
            text = "The kind this stretch and this chapter ask for (tools/worlds/roster.py)"
            u.button(r, f"Suits this place: {fit}", lambda: ed.set_prop(catalog.KIND, variant), tip=text)
            y += 38
    return y


def kind_for(doc, cell: tuple) -> str:
    """The enemy that a place asks for."""
    ml = doc.level()
    water = ml.water
    return roster.cast(doc.map_id, ml.is_solid, *cell, in_water=lambda a, b: (a, b) in water)


def element_numbers(ed, x: int, y: int, w: int) -> int:
    from tools.worlds.elements import ELEMENTS

    u, f = ed.ui, ed.fonts
    name, values = ed.element
    el = ELEMENTS[name]
    u.text(name, (x, y), f.title)
    y = u.paragraph(el.tip + ". Click in the level to place it.", x, y + 26, w) + 10
    for n in el.numbers:
        value = values[n.name]

        def step(k, n=n, value=value):
            ed.hold_element(name, **{n.name: max(n.lo, min(n.hi, value + k))})

        def slide(share, n=n):
            ed.hold_element(name, **{n.name: round(n.lo + share * (n.hi - n.lo))})

        share = (value - n.lo) / max(1, n.hi - n.lo)
        u.number(
            pygame.Rect(x, y, w, 32), n.name.replace("_", " ").capitalize(), str(value), step, share=share, slide=slide
        )
        y += 38
    kinds = [(k, catalog.GROUP_NAMES[k]) for k in catalog.GROUND_KINDS]
    y = u.choice(x, y + 4, w, "Made of", kinds, ed.ground_kind_for_element(), ed.set_ground)
    half = (w - 8) // 2
    for i, (icon, axis) in enumerate(((ui.icon_mirror_x, "x"), (ui.icon_mirror_y, "y"))):
        u.button(pygame.Rect(x + i * (half + 8), y + 6, half, 30), "Mirror", lambda a=axis: ed.flip(a), icon=icon)
    return y + 44


def add_marks(ed, x: int, y: int, w: int) -> int:
    u = ed.ui
    y = u.heading(x, y, w, "Add to the level")
    half = (w - 8) // 2
    write = lambda kind: lambda: ed.write_mark(kind)  # noqa: E731
    rows = (
        ("Hint", write("hints"), tip(ed, "Write a hint", "words the player reads while he is in a frame")),
        ("Note", write("notes"), "A note for you: the game does not show it"),
        ("Part", write("parts"), "Names a stretch of the level"),
        ("Scenery", ed.add_scenery, "Gates, lanterns, fences: only to look at"),
    )
    for i, (label, act, text) in enumerate(rows):
        u.button(pygame.Rect(x + (i % 2) * (half + 8), y + (i // 2) * 36, half, 30), label, act, tip=text)
    return hint_list(ed, x, y + 84, w)


def hint_list(ed, x: int, y: int, w: int) -> int:
    """Every hint of the level by its title: a click goes there to change it."""
    u, f = ed.ui, ed.fonts
    rows = ed.doc.get("hints", ())
    if not rows:
        return y
    y = u.heading(x, y, w, "Hints in this level", str(len(rows)))

    def go(i: int) -> None:
        ed.go_to(tuple(rows[i]["box"]))
        ed.write_on("hints", i)

    for i, row in enumerate(rows):
        r = pygame.Rect(x - 6, y + i * 26, w + 12, 26)
        if u.over(r):
            u.panel(r, ui.PANEL_2, 6)
        words = ed.hint_words(row["text"]).split("\n")[0]
        u.text(words or "No words yet", (x, r.centery), f.small, ui.TEXT if words else ui.ERR, "midleft", w)
        u.hit(r, lambda i=i: go(i), "Go there and change the words")
    return y + 26 * len(rows) + 12


def mark_fields(ed, kind: str, i: int, x: int, y: int, w: int) -> int:
    u, f = ed.ui, ed.fonts
    rows = sel_.rows_of(ed.doc, kind)
    if i >= len(rows):
        return y
    row = rows[i]

    def field(name: str, label: str, value: str, done, h: int = 30, lines: bool = False) -> int:
        u.text(label, (x, y), f.small, ui.DIM)
        u.field(pygame.Rect(x, y + 20, w, h), f"{kind} {i} {name}", value, done, lines=lines)
        return y + 20 + h + 10

    def words(label: str, h: int = 30) -> int:
        return field("words", label, ed.words_of(kind, i), lambda t: ed.set_words(kind, i, t), h, h > 30)

    if kind == "hints":
        y = hint_fields(ed, i, row["text"], x, words("What the player reads", 96), w)
    elif kind == "notes":
        y = words("Note", 110)
    elif kind == "parts":
        y = words("Name of the part")
    elif kind == "obstacles":
        y = words("Name")
        y = field("before", "Comes after the stop", row["before"], lambda t: ed.edit_mark(kind, i, before=t))
        y = field("after", "Comes before the stop", row["after"], lambda t: ed.edit_mark(kind, i, after=t))
    elif kind == "scenery":
        y = u.choice(x, y, w, "Picture", ed.scenery_choices(), row[0], lambda v: ed.edit_mark(kind, i, sprite=v))
    elif kind == "route":
        y = u.paragraph(f"Stop {i + 1}: {row['label']}. Route mode (R) has its settings.", x, y, w) + 8
    elif kind == "boss":
        text = f"{row['kind'].capitalize()} fights here. Drag the frame to change the hall; its gates close it."
        y = u.paragraph(text, x, y, w) + 8
    x0, y0, x1, y1 = sel_.box_of(kind, row)
    size = f"{x1 - x0 + 1} × {y1 - y0 + 1} tiles at {x0}, {y0}"
    u.text(size, (x, y), f.small, ui.FAINT)
    return y + 26


def hint_fields(ed, i: int, name: str, x: int, y: int, w: int) -> int:
    """Below the words of a hint: the keys it can show, what is wrong with it, and who else shows it."""
    u, f = ed.ui, ed.fonts
    u.text("Show a key", (x, y), f.small, ui.DIM)
    third = (w - 2 * GAP) // 3
    for k, (label, token) in enumerate(KEYS):
        r = pygame.Rect(x + (k % 3) * (third + GAP), y + 20 + (k // 3) * 32, third, 26)
        text = f"{token} in the text: the player sees the key he has for it, or the button of his controller"
        u.button(r, label, lambda token=token: ed.add_key(i, token), tip=text, keeps=True)
    y += 20 + 2 * 32 + 6
    y = u.paragraph("The first line is large, the others are small below it.", x, y, w) + 8
    words = ed.hint_words(name)
    unknown = hints.unknown_actions(words)
    wrong = f"There is no action [{unknown[0]}]" if unknown else hints.too_large(words)
    if wrong:
        y = u.paragraph(wrong[:1].upper() + wrong[1:], x, y, w, color=ui.ERR) + 4
    here = sum(1 for row in ed.doc.get("hints", ()) if row["text"] == name) - 1
    also = [ed.place_of(n) or n for n in ed.also_in(name)] + (["another hint here"] if here else [])
    if also:
        more = f" and {len(also) - 4} more" if len(also) > 4 else ""
        text = f"Also shown in {', '.join(also[:4])}{more}. A change here changes it there."
        y = u.paragraph(text, x, y + 2, w, color=ui.WARN) + 6
        u.button(
            pygame.Rect(x, y, w, 30), "Own words for this hint", lambda: ed.own_words(i), tip="Only this one changes"
        )
        y += 36
    text = "Show the same words as another hint"
    u.button(pygame.Rect(x, y, w, 30), "Take a text that is there …", lambda: ed.open_hint_texts(i), tip=text)
    return y + 42


def hint_preview(ed, view: pygame.Rect, words: str) -> None:
    """The panel of a hint as the game shows it, at the bottom of the view."""
    if not words:
        return
    panel = hints.render_hint(words)
    k = 2 if panel.get_width() * 2 <= view.w - 40 else 1
    panel = pygame.transform.scale(panel, (panel.get_width() * k, panel.get_height() * k))
    r = panel.get_rect(midbottom=(view.centerx, view.bottom - 24))
    ed.screen.blit(panel, r)
    name = "As the player reads it"
    plate = pygame.Rect(0, 0, ed.fonts.small.size(name)[0] + 12, ed.fonts.small.get_linesize() + 4)
    plate.midbottom = (r.centerx, r.y - 4)
    pygame.draw.rect(ed.screen, ui.BG, plate, border_radius=4)  # readable over any sky
    ui.draw_text(ed.screen, ed.fonts, name, plate.center, ed.fonts.small, ui.TEXT, "center")


def level_tab(ed, x: int, y: int, w: int) -> int:
    u, f, doc = ed.ui, ed.fonts, ed.doc
    entry = doc.get("entry")

    def label(text: str, y: int) -> int:
        u.text(text, (x, y), f.small, ui.DIM)
        return y + 20

    if entry is not None:
        y = label("Name", y)
        u.field(pygame.Rect(x, y, w, 30), "name", entry["name"], lambda t: ed.edit_entry(name=t.strip()), font=f.bold)
        y = label("Story, as the level menu tells it", y + 40)
        story = entry.get("setting", "")
        u.field(pygame.Rect(x, y, w, 62), "setting", story, lambda t: ed.edit_entry(setting=t.strip()), lines=True)
        y = label("The line of the tale as the level starts", y + 72)
        u.field(pygame.Rect(x, y, w, 46), "card", ed.card_line(), ed.set_card_line, lines=True)
        y = label("What the player does there, for the docs", y + 56)
        play = entry.get("gameplay", "")
        u.field(pygame.Rect(x, y, w, 110), "gameplay", play, lambda t: ed.edit_entry(gameplay=t.strip()), lines=True)
        tip = "Medal times that fit the planned run, as the other levels have them"
        u.button(pygame.Rect(x + w - 76, y + 116, 76, 22), "Suggest", ed.suggest_targets, tip=tip, font=f.small)
        y = label("Medal times in seconds", y + 120)
        third = (w - 16) // 3
        targets = list(entry.get("targets") or [0, 0, 0])
        for i, (medal, color) in enumerate(
            (("Gold", (240, 200, 80)), ("Silver", (190, 200, 215)), ("Bronze", (200, 140, 90)))
        ):
            r = pygame.Rect(x + i * (third + 8), y, third, 30)
            u.field(r, medal, f"{targets[i]:g}" if targets[i] else "", lambda t, i=i: ed.set_target(i, t), hint=medal)
            pygame.draw.circle(u.surf, color, (r.right - 12, r.centery), 4)
        y += 38
        solo = bool(entry.get("solo"))
        text = "Not in the online game (a boss fight)"
        u.toggle(pygame.Rect(x, y, w, 28), "Only for one player", solo, lambda: ed.edit_entry(solo=not solo), text)
        y += 40
    else:
        u.text("A draft: not in the campaign", (x, y), f.bold)
        y = u.paragraph("It is kept in data/maps under its own name. Players do not see it.", x, y + 24, w) + 8
        text = "Give it a number and its place in the campaign"
        u.button(pygame.Rect(x, y, w, 32), "Add to the campaign …", ed.open_place, tip=text)
        y += 46

    y = u.heading(x, y, w, "World")
    cols, cell = 4, (w - 18) // 4
    sky = doc.get("background")
    for i, (image, name) in enumerate(SKIES):
        r = pygame.Rect(x + (i % cols) * (cell + 6), y + (i // cols) * 62, cell, 40)
        u.surf.blit(ed.sky_picture(image, r.size), r)
        on = sky == image
        pygame.draw.rect(u.surf, ui.ACCENT if on else ui.BORDER, r, 2 if on else 1, border_radius=3)
        u.text(name, (r.centerx, r.bottom + 9), f.small, ui.TEXT if on else ui.DIM, "center", cell)
        u.hit(
            r,
            lambda image=image: ed.set_field("background", image, "Change the sky"),
            f"The world of this level: {name}",
        )
    y += 62 * ((len(SKIES) + cols - 1) // cols) + 4
    clouds = doc.get("clouds", True) is not False
    flip = lambda: ed.set_field("clouds", False if clouds else None, "Clouds")  # noqa: E731
    u.toggle(pygame.Rect(x, y, w, 28), "Clouds", clouds, flip, "Clouds in the sky of this level")
    y += 40

    y = u.heading(x, y, w, "In it")
    y = u.paragraph(ed.level_facts(), x, y, w) + 12
    y = u.heading(x, y, w, "About this level, for you")
    about = "\n".join(doc.get("about", []))
    high = max(130, u.lines_high(about, w))
    u.field(
        pygame.Rect(x, y, w, high),
        "about",
        about,
        lambda t: ed.set_field("about", [row.strip() for row in t.split("\n") if row.strip()], "Change the notes"),
        lines=True,
    )
    y += high + 12
    y = add_marks(ed, x, y, w)
    text = "Plan the route, play it in the game, take the preview picture, write the docs, check"
    ready(ed, x, y, w, text)
    return y + 60


def ready(ed, x: int, y: int, w: int, text: str) -> None:
    """The button that brings all that follows from the map in step, or how far that is."""
    u, job = ed.ui, ed.job
    r = pygame.Rect(x, y, w, 34)
    if job is None:
        u.button(r, "Make ready", ed.make_ready, strong=True, tip=tip(ed, "Make ready", text), font=ed.fonts.bold)
        return
    u.panel(r, ui.PANEL_2, 6, ui.BORDER)
    pygame.draw.rect(u.surf, ui.ACCENT_DIM, (r.x, r.y, round(r.w * job.share), r.h), border_radius=6)
    u.text(job.doing or "Starting", r.center, ed.fonts.small, ui.TEXT, "center", r.w - 12)


def checks_tab(ed, x: int, y: int, w: int) -> int:
    u, f, checks = ed.ui, ed.fonts, ed.level.checks
    errors, warnings = checks.errors, checks.warnings
    if checks.broke:
        u.text("The checks stopped", (x, y), f.bold, ui.ERR)
        return u.paragraph(checks.broke, x, y + 24, w)
    if errors:
        title, color = f"{len(errors)} to repair", ui.ERR
    elif warnings:
        title, color = f"{len(warnings)} worth a look", ui.WARN
    else:
        title, color = "All is well", ui.OK
    pygame.draw.circle(u.surf, color, (x + 6, y + 9), 6)
    u.text(title, (x + 20, y), f.bold)
    if not checks.fresh:
        u.text("looking …", (x + w, y + 2), f.small, ui.FAINT, "topright")
    y += 28
    text, good = checks.route_text
    if ed.route.planning:
        text, good = ed.route.status, True
    y = u.paragraph(text, x, y, w, color=ui.DIM if good else ui.WARN, lines=4) + 8
    half = (w - 8) // 2
    r = pygame.Rect(x, y, half, 30)
    if ed.route.planning:
        u.button(r, "Stop planning", ed.route.stop, active=True)
    else:
        u.button(r, "Plan the route", ed.route.plan, active=checks.needs_plan, tip="Save, then search the way again")
    r = pygame.Rect(x + half + 8, y, half, 30)
    u.button(
        r, "Watch it", lambda: ed.start_play(plan=True), tip=tip(ed, "Watch the planned run"), enabled=bool(checks.plan)
    )
    y += 40
    open_ = [found for found in checks.found if not found.waived]
    for found in open_:
        y = finding(ed, found, x, y, w)
    waived = {row["rule"]: row["why"] for row in ed.doc.get("waivers", [])}
    if waived:
        y = u.heading(x, y + 8, w, "Allowed in this level")
        for rule, why in waived.items():
            u.text(rule, (x, y), f.small, ui.DIM)
            r = pygame.Rect(x + w - 86, y - 3, 86, 22)
            u.button(r, "Check again", lambda rule=rule: ed.waive(rule, ""), tip="Do not allow it any more")
            y = u.paragraph(why, x, y + 20, w, color=ui.FAINT) + 8
    y = u.heading(x, y + 8, w, "What is checked", f"{len(lint.RULES)} rules")
    bad = {found.rule for found in open_}
    for rule in lint.RULES:
        mark, color = ("!", ui.WARN) if rule.name in bad else ("–", ui.FAINT) if rule.name in waived else ("✓", ui.OK)
        u.text(mark, (x + 4, y), f.small, color)
        y = u.paragraph(rule.promise, x + 20, y, w - 20, color=ui.DIM) + 2
    y += 12
    ready(ed, x, y, w, "Plan the route, play it in the game, take the preview picture, write the docs, check")
    return y + 40


def finding(ed, found, x: int, y: int, w: int) -> int:
    """One thing the checks found: a click goes there."""
    u, f = ed.ui, ed.fonts
    text = found.text[:1].upper() + found.text[1:]
    rows = ui.wrap_text(f.small, text, w - 34)
    asking = ed.waiving == found.rule
    h = len(rows) * f.small.get_linesize() + 34 + (36 if asking else 0)
    r = pygame.Rect(x, y, w, h)
    color = ui.ERR if found.severity == lint.ERROR else ui.WARN
    u.panel(r, ui.PANEL_3 if u.over(r) else ui.PANEL_2, 6, color if found is ed.level.hot else None)
    pygame.draw.rect(u.surf, color, (r.x, r.y + 4, 3, r.h - 8))
    u.hit(r, lambda: ed.show_finding(found), "Go there" if found.at else "")
    ty = y + 8
    for row in rows:
        u.text(row, (x + 12, ty), f.small)
        ty += f.small.get_linesize()
    where = f"{found.rule}  at {found.at[0]}, {found.at[1]}" if found.at else found.rule
    u.text(where, (x + 12, ty + 2), f.small, ui.FAINT)
    b = pygame.Rect(r.right - 82, ty, 74, 20)
    u.button(b, "Allow it", lambda: ed.ask_waiver(found.rule), tip="It is meant to be so here: say why")
    if asking:
        r = pygame.Rect(x + 10, ty + 26, w - 20, 28)
        u.field(r, f"why {found.rule}", "", lambda why: ed.waive(found.rule, why), hint="Why is it fine here?")
    return y + h + 6


def keys_tab(ed, x: int, y: int, w: int) -> int:
    u, f = ed.ui, ed.fonts

    def rows(title: str, pairs: list, y: int) -> int:
        y = u.heading(x, y, w, title)
        for keys, text in pairs:
            right_ = ui.key_chip(u.surf, f, commands.shown_key(keys), (x, y)).right
            u.text(text, (max(right_ + 8, x + 104), y + 2), f.small, ui.DIM, width=x + w - max(right_ + 8, x + 104))
            y += 25
        return y + 10

    from tools.editor.route import KEYS as ROUTE_KEYS

    if ed.route.active:
        y = rows("Route", ROUTE_KEYS, y)
    y = rows("Mouse", commands.MOUSE, y)
    for group in ("Tools", "Edit", "Play", "View", "Level"):
        y = rows(group, [(c.keys[0], c.name) for c in ed.commands if c.group == group and c.keys and c.shown], y)
    extra = [(c.keys[0], c.name) for c in ed.commands if c.group == "Platform or saw"]
    return rows("Over a platform or saw", [*commands.MOVER, *extra], y)


# The tabs of the panel on the right
TABS = {"properties": properties, "level": level_tab, "checks": checks_tab, "keys": keys_tab}


# --- the status line ----------------------------------------------------------------------------


def status(ed, rect: pygame.Rect) -> None:
    u, f = ed.ui, ed.fonts
    pygame.draw.rect(u.surf, ui.PANEL, rect)
    pygame.draw.line(u.surf, ui.BORDER, rect.topleft, rect.topright)
    zoom = pygame.Rect(rect.right - 74, rect.y + 4, 66, rect.h - 8)
    text = "Click: default zoom. 0 shows the whole level"
    u.button(zoom, ui.zoom_label(ed.zoom), ed.reset_zoom, tip=text, active=ed.zoom == ui.DEFAULT_ZOOM)
    look = pygame.Rect(zoom.left - 100, rect.y + 4, 92, rect.h - 8)
    name = "Game look" if ed.prefs["look"] == "game" else "Plain tiles"
    u.button(look, name, ed.toggle_look, tip=tip(ed, "The game's look / plain tiles"))
    full = pygame.Rect(look.left - 100, rect.y + 4, 92, rect.h - 8)
    on = ed.full
    u.button(full, "Full screen", ed.toggle_fullscreen, tip=tip(ed, "Full screen"), active=on)
    x = rect.x + 14
    if ed.over_view:
        tx, ty = ed.tile_at(ed.mouse)
        r = u.text(f"{tx}, {ty}", (x, rect.centery), f.mono, ui.TEXT, "midleft")
        x = max(r.right + 14, rect.x + 92)
        here = under(ed, (tx, ty))
        if here:
            x = u.text(here, (x, rect.centery), f.small, ui.DIM, "midleft").right + 18
    message, color, at = ed.message
    if message and time.monotonic() - at < ed.message_seconds:
        u.text(message, (x, rect.centery), f.small, color, "midleft", full.left - x - 12)
    elif ed.sel:
        u.text("Selected: " + ed.selection_text(), (x, rect.centery), f.small, ui.DIM, "midleft", full.left - x - 12)


def message(ed, view: pygame.Rect) -> None:
    """What the status line would say, over the level while the line is away."""
    text, color, at = ed.message
    if not text or time.monotonic() - at >= ed.message_seconds:
        return
    u, f = ed.ui, ed.fonts
    text = ui.fit_text(f, text, f.small, view.w - 80)
    r = pygame.Rect(0, 0, f.small.size(text)[0] + 28, 34)
    r.midbottom = view.centerx, view.bottom - 14
    u.panel(r, ui.PANEL, 8, ui.BORDER)
    u.text(text, r.center, f.small, color, "center")


def under(ed, cell: tuple) -> str:
    """What is at a tile, for the status line."""
    mover = ed.mover_at(((cell[0] + 0.5) * TS, (cell[1] + 0.5) * TS))
    if mover is not None:
        return catalog.mover_text(mover)
    tile = ed.doc.at(cell)
    if tile is not None:
        return catalog.name_of(tile)
    flow = ed.doc.water.get(cell)
    return f"Water, {catalog.variant_name(catalog.WATER, flow)}" if flow is not None else ""


# --- the small map ----------------------------------------------------------------------------------


def minimap(doc) -> tuple | None:
    """(picture, world px it covers) of the whole level."""
    b = ui.map_bounds(doc.map)
    if b is None:
        return None
    b = b.inflate(4 * TS, 4 * TS)
    w, h = b.w // TS, b.h // TS
    img = pygame.Surface((w, h), pygame.SRCALPHA)
    x0, y0 = b.x // TS, b.y // TS
    for x, y in doc.water:
        img.set_at((x - x0, y - y0), (60, 130, 200, 160))
    for tile in doc.tiles.values():
        x, y = int(tile["pos"][0]) - x0, int(tile["pos"][1]) - y0
        if tile["type"] == catalog.SPAWNER:
            color = (90, 160, 255) if tile.get("variant", 0) == 0 else (240, 80, 90)
        else:
            color = MAP_COLORS.get(tile["type"], (160, 160, 170))
        if 0 <= x < w and 0 <= y < h:
            img.set_at((x, y), color)
    k = min(MAP_SIDE / w, MAP_SIDE * 0.8 / h)
    return ui.scale_image(img, (max(1, round(w * k)), max(1, round(h * k)))), b


__all__ = ["TABS", "banner", "left", "minimap", "play_bar", "right", "status", "top"]
