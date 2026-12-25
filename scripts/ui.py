from collections import OrderedDict

import pygame

from scripts import banners, gpu_renderer, web_runtime

# The world's silhouette outline: its opacity and the colorkey of the mask path
OUTLINE_ALPHA = 180
OUTLINE_KEY = (255, 0, 255)


class UI:
    COLOR = "#137547"
    GAME_UI_COLOR = "#2C8C99"
    PM_COLOR = "#449DD1"
    SELECTOR_COLOR = "#DD6E42"
    # Simple in-memory LRU cache for UI images
    _image_cache: "OrderedDict[tuple[str, float], pygame.Surface]" = OrderedDict()
    _cache_capacity: int = 64
    _cache_stats = {"hits": 0, "misses": 0, "evictions": 0}
    # Text outline cache
    _text_cache: "OrderedDict[tuple[str, int, str, tuple[int,int,int], tuple[int,int,int]], pygame.Surface]" = (
        OrderedDict()
    )
    _text_cache_capacity: int = 256
    _text_cache_stats = {"hits": 0, "misses": 0, "evictions": 0}
    # Loaded fonts by size (avoids re-reading the TTF on every call)
    _font_cache: "dict[int, pygame.font.Font]" = {}

    # Performance overlay caching
    _perf_overlay_cache: pygame.Surface | None = None
    _perf_overlay_frame: int = 0

    # ---------- Cache management helpers (restored) ----------
    @staticmethod
    def clear_image_cache():
        UI._image_cache.clear()
        UI._cache_stats = {"hits": 0, "misses": 0, "evictions": 0}
        UI._text_cache.clear()
        UI._text_cache_stats = {"hits": 0, "misses": 0, "evictions": 0}

    @staticmethod
    def configure_image_cache(capacity: int | None = None, clear: bool = False):
        if capacity is not None and capacity > 0:
            UI._cache_capacity = capacity
            while len(UI._image_cache) > UI._cache_capacity:
                UI._image_cache.popitem(last=False)
                UI._cache_stats["evictions"] += 1
        if clear:
            UI.clear_image_cache()

    @staticmethod
    def get_image_cache_stats():
        return dict(UI._cache_stats | {"size": len(UI._image_cache), "capacity": UI._cache_capacity})

    @staticmethod
    def get_text_cache_stats():
        return dict(UI._text_cache_stats | {"size": len(UI._text_cache), "capacity": UI._text_cache_capacity})

    @staticmethod
    def perf_overlay(
        *,
        work_ms: float,
        frame_full_ms: float | None = None,
        total_ms: float | None = None,
        update_ms: float | None = None,
        flip_ms: float | None = None,
        avg_work_ms: float | None = None,
        fps: float | None = None,
        theor_fps: float | None = None,
        memory_rss: float | None = None,
        asset_count: int | None = None,
        interval_ms: float | None = None,
        worst_interval_ms: float | None = None,
        hitches: int | None = None,
        update_every: int = 10,
        min_width: int = 190,
        game_counts: dict | None = None,
    ) -> pygame.Surface:
        """Performance HUD overlay (throttled): rebuilt every `update_every`
        calls, the same cached surface in between.

        The caller places it on screen (see Renderer); text starts at a small
        fixed inset inside the overlay.
        """
        UI._perf_overlay_frame += 1
        rebuild = UI._perf_overlay_cache is None or (UI._perf_overlay_frame % update_every) == 1
        if not rebuild and UI._perf_overlay_cache is not None:
            # If caller now requests a wider overlay than cached, force rebuild.
            try:  # pragma: no cover - defensive
                if UI._perf_overlay_cache.get_width() < min_width:
                    rebuild = True
            except Exception:
                rebuild = True
            if not rebuild:
                return UI._perf_overlay_cache
        font = UI.get_font(8)
        # We'll size width dynamically based on measured text so large values fit.
        # Fallback height remains fixed (120) for layout stability.
        # Build rows first (existing logic continues below) then compute width.
        # (Overlay surface created later after measuring text.)

        # Build rows first so we can size columns dynamically (prevents overlap).
        from scripts.localization import LocalizationService

        loc = LocalizationService.get()

        rows: list[tuple[str, str]] = []
        section_breaks: list[int] = []  # indices where a visual gap inserted
        if total_ms is not None:
            rows.append((loc.translate("perf.total"), f"{total_ms:.2f}ms"))
        if update_ms is not None:
            rows.append((loc.translate("perf.update"), f"{update_ms:.2f}ms"))
        if frame_full_ms is not None:
            rows.append((loc.translate("perf.frame"), f"{frame_full_ms:.2f}ms"))
        if flip_ms is not None:
            rows.append((loc.translate("perf.flip"), f"{flip_ms:.2f}ms"))
        rows.append((loc.translate("perf.work"), f"{work_ms:.2f}ms"))
        if avg_work_ms is not None:
            rows.append((loc.translate("perf.avg_work"), f"{avg_work_ms:.2f}ms"))
        if fps is not None:
            rows.append((loc.translate("perf.fps"), f"{fps:.1f}"))
        if interval_ms is not None:
            rows.append((loc.translate("perf.interval"), f"{interval_ms:.2f}ms"))
        if worst_interval_ms is not None:
            rows.append((loc.translate("perf.worst_interval"), f"{worst_interval_ms:.1f}ms"))
        if hitches is not None:
            rows.append((loc.translate("perf.hitches"), f"{hitches}"))
        if theor_fps is not None:
            rows.append((loc.translate("perf.theor_fps"), f"{theor_fps:.0f}"))
        if memory_rss is not None:
            rows.append((loc.translate("perf.mem"), f"{memory_rss:.1f}MB"))
        if asset_count is not None:
            rows.append((loc.translate("perf.asset_cnt"), f"{asset_count}"))

        section_breaks.append(len(rows))  # end of perf section
        img = UI.get_image_cache_stats()
        txt = UI.get_text_cache_stats()

        def ratio(stats: dict):
            total = stats.get("hits", 0) + stats.get("misses", 0)
            return (stats.get("hits", 0) / total * 100.0) if total else 0.0

        rows.append((loc.translate("perf.ui_img_cache"), f"{img['size']}/{img['capacity']} {ratio(img):.0f}%"))
        rows.append((loc.translate("perf.txt_cache"), f"{txt['size']}/{txt['capacity']} {ratio(txt):.0f}%"))
        rows.append((loc.translate("perf.txt_stats"), f"{txt['hits']}/{txt['misses']}/{txt['evictions']}"))
        section_breaks.append(len(rows))  # end of cache section
        if game_counts:
            rows.extend((f"{k.capitalize()}:", str(game_counts[k])) for k in sorted(game_counts.keys()))
            section_breaks.append(len(rows))

        # Determine max label width for alignment (use fixed inner padding 5).
        inner_x = 5
        label_w = 0
        for lbl, _ in rows:
            w = font.render(lbl, True, UI.GAME_UI_COLOR).get_width()
            if w > label_w:
                label_w = w
        value_x = inner_x + label_w + 4

        # Compute dynamic column widths (labels already measured above) and max value width
        value_w = 0
        for _, val in rows:
            wv = font.render(val, True, UI.GAME_UI_COLOR).get_width()
            if wv > value_w:
                value_w = wv
        # Reserve space for optional icon (approx 22px) + padding
        icon_pad = 24
        dynamic_width = inner_x + label_w + 4 + value_w + 6 + icon_pad
        overlay_w = max(min_width, dynamic_width)

        gaps = max(0, len(section_breaks) - 1)
        dyn_height = 5 + len(rows) * 8 + gaps * 3 + 5
        overlay_h = max(120, dyn_height)  # maintain minimum for layout stability
        overlay = pygame.Surface((overlay_w, overlay_h), pygame.SRCALPHA)

        line = 5
        for idx, (lbl, val) in enumerate(rows):
            UI.draw_text_with_outline(
                surface=overlay,
                font=font,
                text=lbl,
                x=inner_x,
                y=line,
                text_color=UI.GAME_UI_COLOR,
            )
            UI.draw_text_with_outline(
                surface=overlay,
                font=font,
                text=val,
                x=value_x,
                y=line,
                text_color=UI.GAME_UI_COLOR,
            )
            line += 8
            if idx + 1 in section_breaks and idx + 1 != len(rows):
                line += 3  # small gap between sections
        # Small icon to exercise image cache in overlay path.
        try:  # pragma: no cover - depends on asset existing
            icon = UI.load_image_cached("data/images/projectile.png", scale=0.4)
            overlay.blit(icon, (overlay.get_width() - icon.get_width() - 2, 2))
        except Exception:  # pragma: no cover
            pass
        # Cache composed overlay for fast reuse.
        UI._perf_overlay_cache = overlay
        return overlay

    @staticmethod
    def load_image_cached(path, scale=1):
        """Load and scale an image with caching.

        Cache key includes the path and scale factor so repeated calls avoid
        disk IO and redundant scaling work.
        """
        key = (path, scale)
        img = UI._image_cache.get(key)
        if img is not None:
            # LRU touch: move to end
            UI._image_cache.move_to_end(key)
            UI._cache_stats["hits"] += 1
            return img

        UI._cache_stats["misses"] += 1
        base = pygame.image.load(path)
        if scale != 1:
            base = pygame.transform.scale(
                base,
                (
                    int(base.get_width() * scale),
                    int(base.get_height() * scale),
                ),
            )

        # Evict if at capacity (before adding new)
        if len(UI._image_cache) >= UI._cache_capacity:
            UI._image_cache.popitem(last=False)
            UI._cache_stats["evictions"] += 1
        UI._image_cache[key] = base
        return base

    @staticmethod
    def get_font(size):
        font = UI._font_cache.get(size)
        if font is None:
            if not UI._font_cache:
                # Fonts are invalid after pygame.quit(); quit hooks run once,
                # so re-register whenever the cache starts filling again.
                pygame.register_quit(UI._font_cache.clear)
            font = pygame.font.Font("data/font.ttf", size)
            UI._font_cache[size] = font
        return font

    @staticmethod
    def draw_text_with_outline(
        surface,
        font,
        text,
        x,
        y,
        text_color=PM_COLOR,
        outline_color=(0, 0, 0),
        center=False,
        scale=1,
    ):
        # Cache key uses font id (size via font.get_height()), text, colors
        font_size = font.get_height()
        key = (
            text,
            font_size,
            f"{text_color}-{outline_color}-{scale}-{center}",
            tuple(text_color),
            tuple(outline_color),
        )
        cached = UI._text_cache.get(key)
        if cached is not None:
            UI._text_cache.move_to_end(key)
            UI._text_cache_stats["hits"] += 1
            text_surf = cached
        else:
            UI._text_cache_stats["misses"] += 1
            base = font.render(text, True, text_color)
            offsets = [
                (-1 * scale, -1 * scale),
                (-1 * scale, 0),
                (-1 * scale, 1 * scale),
                (0 * scale, -1 * scale),
                (0 * scale, 1 * scale),
                (1 * scale, -1 * scale),
                (1 * scale, 0),
                (1 * scale, 1 * scale),
            ]
            # Create surface large enough for outlines
            w, h = base.get_width(), base.get_height()
            outline_pad = scale + 1
            surf = pygame.Surface((w + outline_pad * 2, h + outline_pad * 2), pygame.SRCALPHA)
            outline_surf = font.render(text, True, outline_color)
            for ox, oy in offsets:
                surf.blit(
                    outline_surf,
                    (ox + outline_pad, oy + outline_pad),
                )
            surf.blit(base, (outline_pad, outline_pad))
            text_surf = surf
            # Enforce capacity strictly (handles runtime capacity shrink)
            while len(UI._text_cache) >= UI._text_cache_capacity:
                UI._text_cache.popitem(last=False)
                UI._text_cache_stats["evictions"] += 1
            UI._text_cache[key] = text_surf

        draw_x, draw_y = x, y
        if center:
            rect = text_surf.get_rect(center=(x, y))
            draw_x, draw_y = rect.topleft
        return surface.blit(text_surf, (draw_x, draw_y))

    @staticmethod
    def render_backdrop_elements(game, render_scroll, dst, clouds=True):
        # Clouds (the GPU renderer draws them at window pixels instead)
        atmosphere = getattr(game, "atmosphere", None)
        behind = atmosphere is not None and atmosphere.clouds_behind  # drawn already, under the world's layers
        if clouds and not behind and getattr(game, "show_clouds", True):
            game.clouds.render(dst, offset=render_scroll)
        # The sea behind the level (water world), over the sky and clouds
        if getattr(game.tilemap, "water", None):
            game.tilemap.render_water_back(dst, render_scroll, getattr(game, "tick", 0))
        # Biome background architecture (pillars, arches, ruin walls) sits on
        # backdrop behind solid tiles with no foreground silhouette outline,
        # and receives water godrays and front water tint when submerged.
        if atmosphere is not None:
            atmosphere.render_background_arch(dst, game.tilemap, render_scroll)
        if getattr(game.tilemap, "water", None) and atmosphere is not None:
            atmosphere.render_water_godrays(dst, game.tilemap, render_scroll)

    @staticmethod
    def render_game_elements(game, render_scroll, backdrop=None, *, skip_backdrop: bool = False):
        dst = backdrop if backdrop is not None else game.display_2
        atmosphere = getattr(game, "atmosphere", None)
        if not skip_backdrop:
            UI.render_backdrop_elements(game, render_scroll, dst)
        if atmosphere is not None:
            atmosphere.render_trees(game.display, game.tilemap, render_scroll)
        boss = getattr(game, "boss", None)
        if boss is not None:
            boss.render_back(game.display, render_scroll)
        game.tilemap.render(game.display, offset=render_scroll)
        banners.render(game.display, game, render_scroll)
        if getattr(game.tilemap, "water", None):
            game.tilemap.render_water_rock(game.display, render_scroll)
        if atmosphere is not None:
            atmosphere.render_fixtures(game.display, game.tilemap, render_scroll)
            atmosphere.render_foliage(game.display, game.tilemap, render_scroll)
        if boss is not None:
            boss.render_hall(game.display, render_scroll)
        # Dynamic hazards & moving elements (flames, moving platforms, sawblades, springs)
        hazards = getattr(game, "hazards", None)
        if hazards is not None and getattr(hazards, "has_renderables", bool(getattr(hazards, "jets", None))):
            hazards.render(game.display, render_scroll)
        # Item blocks bounce overlay & emerging powerup pickups
        item_blocks = getattr(game, "item_blocks", None)
        if item_blocks is not None and not item_blocks.empty:
            item_blocks.render(game.display, render_scroll)

        # Enemies
        for enemy in game.enemies:
            enemy.render(game.display, offset=render_scroll)
        if boss is not None:
            boss.render(game.display, render_scroll)

        if not game.dead:
            for player in game.players:
                if player.lives > 0:
                    player.render(game.display, offset=render_scroll)
        if boss is not None:
            boss.render_over(game.display, render_scroll)

        # Projectiles (render only; simulation handled by ProjectileSystem)
        for img, dx, dy in game.projectiles.get_draw_commands():
            game.display.blit(
                img,
                (
                    dx - render_scroll[0],
                    dy - render_scroll[1],
                ),
            )

        # Update & render sparks / particles via central system if present
        if hasattr(game, "particle_system"):
            draw_refs = game.particle_system.get_draw_commands()
            for spark in draw_refs["sparks"]:
                spark.render(game.display, offset=render_scroll)
            for particle in draw_refs["particles"]:
                particle.render(game.display, offset=render_scroll)
        else:
            # Legacy path (should be phased out)
            for spark in game.sparks.copy():
                spark.render(game.display, offset=render_scroll)

        # Collectables update & render
        game.cm.render(game.display, offset=render_scroll)
        if boss is not None and boss.finishing:
            boss.render_finish(game.display)

        # Display silhouette: pixels with alpha > 127 become (0, 0, 0, 180).
        # On WebGL GPU targets, compose the 4-direction union on a GPU render
        # target and blend once (~0.01 ms vs 1.7 ms CPU mask).
        if gpu_renderer.is_gpu_surface(dst) and gpu_renderer.is_gpu_surface(game.display):
            dst.draw_outline_from(game.display, OUTLINE_ALPHA)
            return
        # Dilate 1 px in 4 directions with BLEND_RGBA_MAX (pure integer max),
        # then alpha-blend once onto display_2 (~2x faster than 4 SRCALPHA blits).
        if web_runtime.capabilities().mask_outline:
            dst.blit(UI._mask_outline(game.display, dst), (0, 0))
            return
        sil = game.display.copy()
        # The colours go too: the MAX blends below would carry those of faint
        # pixels (a glow over the sky) into the outline.
        sil.fill((255, 255, 255, 127), special_flags=pygame.BLEND_RGBA_SUB)
        pygame.transform.solid_overlay(sil, (0, 0, 0, OUTLINE_ALPHA), dest_surface=sil)
        outline = sil.copy()
        outline.blit(sil, (-1, 0), special_flags=pygame.BLEND_RGBA_MAX)
        outline.blit(sil, (1, 0), special_flags=pygame.BLEND_RGBA_MAX)
        outline.blit(sil, (0, -1), special_flags=pygame.BLEND_RGBA_MAX)
        outline.blit(sil, (0, 1), special_flags=pygame.BLEND_RGBA_MAX)
        dst.blit(outline, (0, 0))
        # Front water tint & breath meters are composed onto backdrop right after
        # backdrop.blit(display) in scripts/renderer.py so open water stays alpha=0
        # on game.display (and hits SDL2's fast RGBA->RGB path on opaque backdrops).

    _outline_buf: "pygame.Surface | None" = None

    @staticmethod
    def _mask_outline(display: pygame.Surface, dst: pygame.Surface) -> pygame.Surface:
        """The silhouette outline of `display` without per-pixel blending.

        The same picture as the blend path in render_game_elements (to +-1
        rounding): a 1-bit mask of the pixels with alpha > 127, dilated by
        1 px in 4 directions, drawn as black into an opaque buffer whose
        colorkey drops the rest and whose surface alpha (180) blends it.
        Without SIMD (the browser build) this is 4x faster than blending
        RGBA surfaces; with SIMD (desktop) the blend path is faster. The
        buffer takes the format of an opaque `dst`, so the blit converts
        nothing.
        """
        mask = pygame.mask.from_surface(display, 127)
        outline = mask.copy()
        for offset in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            outline.draw(mask, offset)
        buf = UI._outline_buf
        opaque_dst = dst.get_bitsize() == 32 and not dst.get_masks()[3]
        if buf is None or buf.get_size() != display.get_size() or (opaque_dst and buf.get_masks() != dst.get_masks()):
            buf = UI._outline_buf = pygame.Surface(display.get_size(), 0, dst if opaque_dst else 32)
            buf.set_colorkey(OUTLINE_KEY)
            buf.set_alpha(OUTLINE_ALPHA)
        outline.to_surface(buf, setcolor=(0, 0, 0), unsetcolor=OUTLINE_KEY)
        return buf

    # Particle update now handled above when particle_system present.

    @staticmethod
    def render_o_box(screen, options, selected_option, x, y, spacing, font_size=30):
        option_rects = []
        font = UI.get_font(font_size)

        for i, option in enumerate(options):
            if i == selected_option:
                button_color = UI.SELECTOR_COLOR
            else:
                button_color = UI.PM_COLOR

            button_text = f"{option}"
            rect = UI.draw_text_with_outline(
                surface=screen,
                font=font,
                text=button_text,
                x=x,
                y=y + i * spacing,
                text_color=button_color,
                center=True,
                scale=3,
            )
            option_rects.append(rect)

        return option_rects

    @staticmethod
    def render_info_box(screen, info, y, spacing):
        font_15 = UI.get_font(15)
        for i, text in enumerate(info):
            UI.draw_text_with_outline(
                surface=screen,
                font=font_15,
                text=text,
                x=320,
                y=y + i * spacing,
                text_color=UI.PM_COLOR,
                center=True,
                scale=3,
            )

    @staticmethod
    def render_menu_title(screen, title, x, y):
        font = UI.get_font(50)
        UI.draw_text_with_outline(
            surface=screen,
            font=font,
            text=title,
            x=x,
            y=y,
            text_color=UI.PM_COLOR,
            center=True,
            scale=3,
        )

    @staticmethod
    def render_menu_subtitle(screen, subtitle, x, y):
        font = UI.get_font(40)
        UI.draw_text_with_outline(
            surface=screen,
            font=font,
            text=subtitle,
            x=x,
            y=y,
            text_color=UI.PM_COLOR,
            center=True,
            scale=3,
        )

    @staticmethod
    def render_menu_bg(screen, display, bg):
        """The menus' backdrop: the title screen's living world, dimmed
        (scripts/menu_demo.py), else the plain sky `bg`."""
        from scripts import menu_demo

        if menu_demo.backdrop(screen):
            return
        if gpu_renderer.is_gpu_surface(screen):
            sw, sh = screen.get_size()
            screen.draw_scaled(bg, (0, 0, sw, sh), blend_mode=gpu_renderer.BLEND_NONE)
            return
        display.blit(bg, (0, 0))
        scaled_display = pygame.transform.scale(display, screen.get_size())
        screen.blit(scaled_display, (0, 0))

    @staticmethod
    def render_menu_msg(screen, msg, x, y, color=None):
        if color is None:
            color = UI.GAME_UI_COLOR
        font_15 = UI.get_font(30)
        UI.draw_text_with_outline(
            surface=screen,
            font=font_15,
            text=msg,
            x=x,
            y=y,
            text_color=color,
            center=True,
            scale=3,
        )

    @staticmethod
    def render_menu_ui_element(display, text, x, y, align="left"):
        font = UI.get_font(15)
        if align == "right":
            text_surface = font.render(text, True, UI.GAME_UI_COLOR)
            x = x - text_surface.get_width()
        UI.draw_text_with_outline(
            surface=display,
            font=font,
            text=text,
            x=x,
            y=y,
            text_color=UI.GAME_UI_COLOR,
            scale=2,
        )

    @staticmethod
    def render_game_ui_element(display, text, x, y, align="left"):
        font = UI.get_font(8)
        if align == "right":
            x = x - font.size(text)[0]
        elif align == "center":
            x = x - font.size(text)[0] // 2
        return UI.draw_text_with_outline(
            surface=display,
            font=font,
            text=text,
            x=x,
            y=y,
            text_color=UI.GAME_UI_COLOR,
        )

    @staticmethod
    def draw_img_outline(surface, img, x, y, outline_color=(0, 0, 0), scale=2):
        mask = pygame.mask.from_surface(img)
        outline_surf = mask.to_surface(setcolor=outline_color, unsetcolor=(0, 0, 0, 0))

        offsets = [
            (-1 * scale, -1 * scale),
            (-1 * scale, 0),
            (-1 * scale, 1 * scale),
            (0 * scale, -1 * scale),
            (0 * scale, 1 * scale),
            (1 * scale, -1 * scale),
            (1 * scale, 0),
            (1 * scale, 1 * scale),
        ]
        for ox, oy in offsets:
            surface.blit(outline_surf, (x + ox, y + oy))

        surface.blit(img, (x, y))

    @staticmethod
    def render_ui_img(display, p, x, y, scale=1):
        img = UI.load_image_cached(p, scale=scale)
        display.blit(img, (x - img.get_width() / 2, y - img.get_height() / 2))
        UI.draw_img_outline(display, img, x - img.get_width() / 2, y - img.get_height() / 2)
