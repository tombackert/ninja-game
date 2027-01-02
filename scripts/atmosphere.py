"""Per-world atmosphere: parallax layers, ambient particles and light.

A level's world follows from its background image (map meta_data
"background"). Each world brings

- parallax layers (tools/gen_backdrops.py): strips that scroll at a fraction
  of the camera speed, between the sky and the clouds
- ambient particles: motes, sand or dust that drift through the picture,
  most behind the level and some in front of it
- light (caves, the deep sea): darkness with a pool of light around the
  player; the local lights (torches, crystals...) can fade toward the
  picture's edges by the light's "edge_dim" (light_fade), off by default:
  crystals glowing in the dark far off are the caves' magic
- a grade: the level (tiles, entities, particles) is tinted toward the
  world's light and mixed a few percent into its haze, so tiles from any
  tileset sit in the world's air instead of on top of it; plus a soft
  vignette that darkens the picture's edges and most its corners

Where it is drawn (scripts/renderer.py):

- Open worlds draw their layers at window resolution, between the window's
  background and the upscaled level, so they glide at exact sub-pixel
  positions like the level does (render_layers). Drawn into the game-sized
  display_2 they would snap to its pixels and shimmer as the camera glides,
  and every pixel they cover there makes the alpha blits drawn on top of
  them (outlines, clouds, water) and the window-sized upscale dearer. The
  GPU renderer (desktop and browser) draws them the same way; only the
  browser's software fallback composes open worlds at game resolution.
- Lit worlds have to darken the background and the layers too, so they
  compose background, layers, level and light at game resolution into an
  opaque buffer (compose_lit). The light is a multiply blit: ~0.06 ms, where
  an alpha blend of the same size costs ~0.5 ms.
- The grade is a multiply and an add fill on display_2 (grade_level,
  ~0.08 ms). The vignette is a multiply blit of only the edge strips it
  darkens (apply_vignette): at window size for open worlds (~0.27 ms; the
  whole window would cost ~0.7 ms), inside compose_lit at game size for lit
  ones.

Everything here is render-only. It keeps its own RNG and never touches the
simulation, so replays, netcode prediction and training stay deterministic
(tests/test_render_determinism.py). Nothing is built until the first frame
is drawn, so headless runs pay nothing for it.
"""

from __future__ import annotations

import math
import random
import zlib
from typing import Dict, List, Optional, Tuple

import pygame

from scripts import gpu_renderer, hd, ruins, web_runtime
from scripts.settings import settings

# Game resolution the layers are placed in (DisplayManager.BASE_W/H)
VIEW_W, VIEW_H = 640, 360
# The most the emissive glows may add to a channel, all lights together (of 255)
ADD_CAP = 84
# Shared scratch surface for overlapping additive glow clusters (sized to largest cluster)
_ADDMAP: Optional[pygame.Surface] = None
# Vertical parallax never moves a layer further than this (game px)
MAX_SHIFT_Y = 60

# depth: share of the camera's movement a layer follows (0 = fixed, 1 = with
# the level); ydepth the same vertically (default: half of depth).
# y: top of the strip on screen while the camera is where it settles at the
# level's start. anchor: "bottom" strips continue in their bottom color
# below, "top" strips in their top color above (caves), "free" ones end.
# drift: px a frame that the strip moves to the left by itself (clouds).
# clouds_behind: the layers are land or sea down to the bottom of the picture, so
# the clouds drift behind them (elsewhere they pass in front).
WORLDS: Dict[str, dict] = {
    "sky": {
        "grade": {"tint": (255, 250, 244), "haze": (130, 220, 246), "haze_a": 0.05, "vignette": 0.18},
        "glow_scale": 0.72,
        "background": "background-big.png",
        "layers": [
            {"depth": 0.05, "y": 20, "anchor": "free"},
            {"depth": 0.10, "y": 218, "anchor": "bottom", "drift": 0.02},
            {"depth": 0.20, "y": 60, "anchor": "free"},
            {"depth": 0.28, "y": 296, "anchor": "bottom", "drift": 0.045},
        ],
        "particles": {
            "kind": "petal",
            "count": 18,
            "colors": [(255, 214, 228), (246, 176, 202)],
            "vx": (0.12, 0.45),
            "vy": (0.08, 0.26),
        },
    },
    # The sky islands at dusk, where the Gatekeeper waits: the same world to
    # everything that asks for one (LOOK_OF), in another light
    "dusk": {
        "grade": {"tint": (255, 236, 230), "haze": (210, 80, 90), "haze_a": 0.05, "vignette": 0.24},
        "glow_scale": 1.0,
        "background": "background-dusk.png",
        "layers": [
            {"depth": 0.05, "y": 20, "anchor": "free"},
            {"depth": 0.10, "y": 218, "anchor": "bottom", "drift": 0.02},
            {"depth": 0.20, "y": 60, "anchor": "free"},
            {"depth": 0.28, "y": 296, "anchor": "bottom", "drift": 0.045},
        ],
        "particles": {
            "kind": "petal",
            "count": 30,
            "colors": [(255, 176, 190), (240, 128, 152)],
            "vx": (-0.75, -0.3),
            "vy": (0.12, 0.34),
        },
        "light": {"color": (34, 14, 54), "strength": 112, "inner": 130, "outer": 360, "edge_dim": 0.0},
    },
    # The evening over the Fire Mountain: what flies here is no longer petals but embers
    "fire": {
        "grade": {"tint": (255, 234, 224), "haze": (226, 92, 70), "haze_a": 0.05, "vignette": 0.22},
        "glow_scale": 1.0,
        "background": "background-fire.png",
        "layers": [
            {"depth": 0.05, "y": 20, "anchor": "free"},
            {"depth": 0.10, "y": 218, "anchor": "bottom", "drift": 0.02},
            {"depth": 0.20, "y": 60, "anchor": "free"},
            {"depth": 0.28, "y": 296, "anchor": "bottom", "drift": 0.045},
        ],
        "particles": {
            "kind": "mote",
            "count": 34,
            "colors": [(255, 176, 92), (244, 104, 60)],
            "vx": (-0.5, -0.1),
            "vy": (-0.42, -0.12),
        },
        "light": {"color": (40, 12, 42), "strength": 84, "inner": 150, "outer": 400, "edge_dim": 0.0},
    },
    "desert": {
        "grade": {"tint": (255, 246, 232), "haze": (196, 222, 236), "haze_a": 0.06, "vignette": 0.18},
        "glow_scale": 0.75,
        "background": "background-desert.png",
        "clouds_behind": True,
        "layers": [
            {"depth": 0.05, "y": 200, "anchor": "bottom"},
            {"depth": 0.12, "y": 180, "anchor": "bottom"},
            {"depth": 0.30, "y": 272, "anchor": "bottom"},
        ],
        "particles": {
            "kind": "streak",
            "count": 36,
            "colors": [(250, 226, 170), (236, 204, 146)],
            "vx": (1.2, 2.6),
            "vy": (-0.05, 0.15),
        },
    },
    "mars": {
        "grade": {"tint": (255, 234, 220), "haze": (240, 186, 140), "haze_a": 0.12, "vignette": 0.2},
        "glow_scale": 0.92,
        "background": "background-mars.png",
        "clouds_behind": True,
        "layers": [
            {"depth": 0.05, "y": 170, "anchor": "bottom"},
            {"depth": 0.13, "y": 126, "anchor": "bottom"},
            {"depth": 0.30, "y": 290, "anchor": "bottom"},
        ],
        "particles": {
            "kind": "mote",
            "count": 34,
            "colors": [(236, 170, 126), (200, 120, 90)],
            "vx": (0.4, 1.0),
            "vy": (0.02, 0.18),
        },
    },
    "lagoon": {
        "grade": {"tint": (250, 255, 255), "haze": (150, 214, 236), "haze_a": 0.05, "vignette": 0.16},
        "glow_scale": 0.78,
        "background": "background-lagoon.png",
        "clouds_behind": True,
        "layers": [
            # The water once more, before the clouds. Everything here lies on the
            # background's horizon, which does not move: no vertical parallax
            {"depth": 0.0, "y": 318, "anchor": "bottom", "ydepth": 0.0},
            {"depth": 0.03, "y": 238, "anchor": "free", "ydepth": 0.0},
            {"depth": 0.07, "y": 238, "anchor": "free", "ydepth": 0.0},
        ],
        "particles": {
            "kind": "mote",
            "count": 18,
            "colors": [(255, 255, 240), (230, 250, 255)],
            "vx": (0.05, 0.2),
            "vy": (-0.1, 0.05),
        },
    },
    "deep": {
        "grade": {"tint": (232, 244, 255), "haze": (30, 90, 131), "haze_a": 0.08, "vignette": 0.12},
        "glow_scale": 1.0,
        "background": "background-deep.png",
        "layers": [
            {"depth": 0.10, "y": 150, "anchor": "bottom"},
            {"depth": 0.25, "y": 180, "anchor": "bottom"},
        ],
        "particles": {
            "kind": "mote",
            "count": 40,
            "colors": [(170, 226, 240), (120, 190, 220)],
            "vx": (-0.1, 0.1),
            "vy": (-0.35, -0.1),
        },
        "light": {"color": (2, 16, 36), "strength": 120, "inner": 80, "outer": 300},
    },
    "cave": {
        "grade": {"tint": (255, 244, 232), "haze": (48, 40, 55), "haze_a": 0.05, "vignette": 0.2},
        "glow_scale": 1.05,
        "background": "background-cave.png",
        "layers": [
            {"depth": 0.12, "y": -20, "anchor": "top"},
            {"depth": 0.12, "y": 170, "anchor": "bottom"},
            {"depth": 0.30, "y": 134, "anchor": "bottom"},
        ],
        "particles": {
            "kind": "mote",
            "count": 34,
            "colors": [(250, 226, 180), (200, 180, 160)],
            "vx": (-0.06, 0.06),
            "vy": (0.04, 0.16),
        },
        # Dark edges for the cave's mood; enemies there still read as
        # silhouettes (gunners see ~336 px).
        # Radii in game px of the classic view; compose_lit shrinks them with
        # a closer camera, so the pool fills the same share of the screen
        "light": {"color": (6, 4, 12), "strength": 190, "inner": 70, "outer": 270, "edge_dim": 0.0},
    },
    "jungle": {
        "grade": {"tint": (252, 255, 240), "haze": (226, 238, 190), "haze_a": 0.06, "vignette": 0.16},
        "glow_scale": 0.8,
        "background": "background-jungle.png",
        "clouds_behind": True,
        "layers": [
            {"depth": 0.04, "y": 88, "anchor": "bottom"},
            {"depth": 0.12, "y": -70, "anchor": "bottom"},
            {"depth": 0.30, "y": 234, "anchor": "bottom"},
        ],
        # Pollen in the light
        "particles": {
            "kind": "mote",
            "count": 26,
            "colors": [(255, 250, 196), (236, 240, 160)],
            "vx": (0.03, 0.22),
            "vy": (-0.12, 0.06),
        },
    },
}

# Background image -> world. Maps without a background show the sky.
_BY_BACKGROUND = {spec["background"]: name for name, spec in WORLDS.items()}
_BY_BACKGROUND["background.png"] = "sky"
LOOK_OF = {"dusk": "sky", "fire": "sky"}  # looks that are another world in a different light


def look_for(background: Optional[str]) -> str:
    """The entry of WORLDS that `background` belongs to."""
    return _BY_BACKGROUND.get(background or "", "sky")


def world_for(background: Optional[str]) -> str:
    """The world of `background`: what grows, stands and sounds there."""
    look = look_for(background)
    return LOOK_OF.get(look, look)


def _smoothstep(e0: float, e1: float, x: float) -> float:
    t = min(1.0, max(0.0, (x - e0) / (e1 - e0)))
    return t * t * (3 - 2 * t)


# Local lights fade from this far out from the picture's middle (1: its edge, along an ellipse)
LIGHT_FADE_FROM = 0.4


def light_fade(x: float, y: float, w: int, h: int, dim: float) -> float:
    """How much of a local light at (x, y) of a `w` x `h` picture shines: all
    of it in the middle, fading to 1 - `dim` at the picture's edges and beyond."""
    d = math.hypot(2 * x / w - 1, 2 * y / h - 1)
    return 1.0 - dim * _smoothstep(LIGHT_FADE_FROM, 1.0, d)


# Light surfaces depend only on their parameters: each is built once per session
_light_cache: Dict[tuple, pygame.Surface] = {}


def glow_light(color, strength: int, inner: int, outer: int) -> pygame.Surface:
    """Multiply surface twice the view's size: a pool of light in its middle,
    shading toward `color` (by `strength`/255) from `inner` to `outer` px.

    compose_lit multiplies by the view-sized part that puts the light on the
    player, so following the player costs one blit and no redraw.
    """
    key = (tuple(color), strength, inner, outer)
    surf = _light_cache.get(key)
    if surf is None:
        w, h = 2 * VIEW_W + 2, 2 * VIEW_H + 2
        cx, cy = w / 2, h / 2
        # Computed on a coarse grid and smoothly scaled up: a full-resolution
        # pass in Python takes seconds
        step = 8
        cw, ch = w // step + 2, h // step + 2

        def shade(dist2: float) -> Tuple[int, ...]:
            a = strength / 255 * _smoothstep(inner, outer, math.sqrt(dist2))
            return tuple(round(255 + (c - 255) * a) for c in color)

        small = pygame.Surface((cw, ch), depth=32)
        # Only the pool shades; many of its cells lie equally far from the middle
        small.fill(shade(outer * outer))
        shades: Dict[float, Tuple[int, ...]] = {}
        for gy in range(ch):
            dy2 = (gy * step - cy) ** 2
            for gx in range(cw):
                dist2 = (gx * step - cx) ** 2 + dy2
                if dist2 < outer * outer:
                    rgb = shades.get(dist2)
                    if rgb is None:
                        rgb = shades[dist2] = shade(dist2)
                    small.set_at((gx, gy), rgb)
        surf = pygame.transform.smoothscale(small, (cw * step, ch * step)).subsurface((0, 0, w, h)).copy()
        _light_cache[key] = surf
    return surf


# Vignette: how far in from each edge it reaches (share of width / height)
VIGNETTE_X, VIGNETTE_Y = 0.16, 0.2
# Vignette surfaces and their edge strips by (size, strength): built once each
_vignette_cache: Dict[tuple, Tuple[pygame.Surface, List[pygame.Rect]]] = {}


def vignette(size: Tuple[int, int], strength: float) -> Tuple[pygame.Surface, List[pygame.Rect]]:
    """Multiply surface of `size` that darkens its edges by up to
    `strength` (in the corners; about half that mid-edge), and the four
    strips along the edges outside of which it is plain white."""
    key = (tuple(size), strength)
    hit = _vignette_cache.get(key)
    if hit is None:
        w, h = size
        mx, my = max(1, round(w * VIGNETTE_X)), max(1, round(h * VIGNETTE_Y))
        # A fixed coarse grid over the picture, whatever its size, smoothly
        # scaled up: ~4 ms once per world and session (a grid every 8 window
        # pixels took 35 ms at 1920x1080, a hitch on the level's first frame)
        gw, gh = 81, 46
        ys = [(1 - _smoothstep(0, VIGNETTE_Y, min(t, 1 - t))) ** 1.5 for t in (j / (gh - 1) for j in range(gh))]
        xs = [(1 - _smoothstep(0, VIGNETTE_X, min(t, 1 - t))) ** 1.5 for t in (i / (gw - 1) for i in range(gw))]
        small = pygame.Surface((gw, gh), depth=32)
        for gy, ey in enumerate(ys):
            for gx, ex in enumerate(xs):
                v = round(255 * (1 - strength * min(1.0, 0.55 * (ex + ey))))
                small.set_at((gx, gy), (v, v, v))
        surf = pygame.transform.smoothscale(small, (w, h))
        strips = [
            pygame.Rect(0, 0, w, my),
            pygame.Rect(0, h - my, w, my),
            pygame.Rect(0, my, mx, h - 2 * my),
            pygame.Rect(w - mx, my, mx, h - 2 * my),
        ]
        hit = (surf, strips)
        _vignette_cache[key] = hit
    return hit


class _Layer:
    __slots__ = ("img", "depth", "ydepth", "y", "drift", "anchor", "fill", "rows", "part")

    def __init__(self, img: pygame.Surface, spec: dict) -> None:
        self.img = img
        self.depth = spec["depth"]
        self.ydepth = spec.get("ydepth", spec["depth"] * 0.5)
        self.y = spec["y"]
        self.drift = spec.get("drift", 0.0)
        self.anchor = spec.get("anchor", "free")
        # The color the strip continues in past its anchored edge
        self.fill = None
        if self.anchor == "bottom":
            self.fill = img.get_at((img.get_width() // 2, img.get_height() - 1))
        elif self.anchor == "top":
            self.fill = img.get_at((img.get_width() // 2, 0))
        # The rows it has pixels in (and one more: Scale2x looks at a pixel's
        # neighbours). The GPU blends every row it is given, empty or not
        w, h = img.get_size()
        box = img.get_bounding_rect()
        top, bottom = max(0, box.top - 1), min(h, box.bottom + 1)
        self.rows = (top, bottom - top)
        area = pygame.Rect(0, top, w, bottom - top)
        self.part = hd.derive(img.subsurface(area), img, lambda art: _rows(art, area, w), once=True)


def _rows(art: pygame.Surface, area: pygame.Rect, width: int) -> pygame.Surface:
    """`area` of a strip `width` px wide, cut out of its twin `art`."""
    k = art.get_width() // width
    return art.subsurface((area.x * k, area.y * k, area.w * k, area.h * k)).copy()


# Particles live on a field a little larger than the view and wrap around it
_PAD = 16
_FIELD_W, _FIELD_H = VIEW_W + 2 * _PAD, VIEW_H + 2 * _PAD
_TWINKLE = (110, 170, 230, 255)  # alpha steps a mote cycles through


def _mote_sprites(kind: str, color) -> List[pygame.Surface]:
    """The same mote at each twinkle brightness (pre-baked, no set_alpha per frame)."""
    out = []
    for turn, a in enumerate(_TWINKLE):
        if kind == "petal":
            # A cherry petal turning over as it falls: broad, on edge, broad, tilted
            s = pygame.Surface((4, 4), pygame.SRCALPHA)
            dark = tuple(c * 3 // 4 for c in color)
            for rect in (((0, 1, 4, 2),), ((1, 0, 2, 2), (1, 2, 1, 1)), ((0, 1, 3, 2),), ((1, 1, 2, 3),))[turn]:
                s.fill((*color, 235), rect)
            s.set_at((1, 2), (*dark, 235))
        elif kind == "streak":
            # 2 px tall like everything else in the picture: a fading dash
            s = pygame.Surface((6, 2), pygame.SRCALPHA)
            for i, f in enumerate((0.3, 0.3, 0.7, 0.7, 1.0, 1.0)):
                s.fill((*color, round(a * f)), (i, 0, 1, 2))
        else:
            s = pygame.Surface((2, 2), pygame.SRCALPHA)
            s.fill((*color, a))
            s.set_at((1, 1), (*color, a // 2))
        out.append(s)
    return out


class _Mote:
    __slots__ = ("x", "y", "vx", "vy", "depth", "phase", "sprites")

    def __init__(self, rng: random.Random, spec: dict, sprites_by_color: List[List[pygame.Surface]]) -> None:
        self.x = rng.uniform(0, _FIELD_W)
        self.y = rng.uniform(0, _FIELD_H)
        # Two in three float behind the level; the rest pass in front of it
        self.depth = rng.uniform(0.3, 0.8) if rng.random() < 2 / 3 else rng.uniform(1.05, 1.3)
        self.vx = rng.uniform(*spec["vx"]) * self.depth
        self.vy = rng.uniform(*spec["vy"]) * self.depth
        self.phase = rng.uniform(0, math.tau)
        self.sprites = rng.choice(sprites_by_color)


def _frac(v: float) -> float:
    return v - math.floor(v)


_FLAT: dict = {}


def _flat(like: pygame.Surface, color: Tuple[int, int, int]) -> pygame.Surface:
    """A surface of `like`'s size and format filled with `color` (cached).

    Blitting it with a blend flag gives the same pixels as `fill` with that
    flag, but in the browser build (no SIMD) `fill` takes a per-pixel path
    that is 4-5x slower (BLEND_RGB_MULT over 640x360: 1.95 -> 0.54 ms).
    """
    key = (like.get_size(), like.get_bitsize(), like.get_masks(), color)
    flat = _FLAT.get(key)
    if flat is None:
        if len(_FLAT) >= 8:
            _FLAT.pop(next(iter(_FLAT)))
        flat = _FLAT[key] = pygame.Surface(like.get_size(), 0, like)
        flat.fill((*color, 255))
    return flat


class Atmosphere:
    """The look of one level's world; Game builds one per level load."""

    # Layers scaled to the window, per (world, window size): the same for every
    # level of a world, so a level start reuses them instead of scaling and
    # RLE-encoding them again (~3 ms on its first frame)
    _scaled_cache: dict = {}

    def __init__(self, background: Optional[str]) -> None:
        self.world = world_for(background)
        self.look = look_for(background)
        self.spec = WORLDS[self.look]
        self.background = background or "background-big.png"
        self.light = self.spec.get("light")
        self.clouds_behind = bool(self.spec.get("clouds_behind"))
        # Grade as two fills: multiply by tint * (1 - a), then add haze * a
        grade = self.spec.get("grade") or {}
        a = grade.get("haze_a", 0.0)
        tint, haze = grade.get("tint", (255, 255, 255)), grade.get("haze", (0, 0, 0))
        self._grade_mul = tuple(round(c * (1 - a)) for c in tint)
        self._grade_add = tuple(round(c * a) for c in haze)
        self.vignette_strength = grade.get("vignette", 0.0)
        self.glow_scale = float(self.spec.get("glow_scale", 1.0))
        # A lit world draws its background itself, under its light
        # (compose_lit); the renderer then skips its own. When the runtime
        # prefers game-resolution world composition, open worlds do the same
        # (5-7x fewer pixels) and upscale in a single pass.
        caps = web_runtime.capabilities()
        self.owns_background = (self.light is not None) or caps.compose_world_at_game_res
        # Only pre-shift background/layers/motes by +frac(scroll) when the
        # renderer will cancel it with a -ox/-oy sub-pixel upscale shift;
        # skipping this prevents a +1 game-pixel sawtooth wobble on direct scale.
        self._compensate_subpixel = not caps.direct_world_upscale
        self.frame = 0
        self._ref_y: Optional[float] = None
        self._layers: Optional[List[_Layer]] = None
        self._motes: List[_Mote] = []
        self._motes_back: List[_Mote] = []
        self._motes_front: List[_Mote] = []
        self._bg: Optional[pygame.Surface] = None
        self._bg_fill: Tuple[int, ...] = (0, 0, 0)
        # Layers scaled to the window: (window size, [(scaled image, scaled fill)])
        self._scaled: Optional[tuple] = None
        # Local lighting / ambient fixtures / water godrays (lazy, render-only)
        self._lightmap: Optional[pygame.Surface] = None
        self._lit_bg_cache: Dict[tuple, pygame.Surface] = {}
        self._fixtures = None
        self._godrays = None
        self._arch = None
        self._foliage = None
        self._living = None

    def read_fine_art(self, background: pygame.Surface) -> None:
        """Read the big fine pictures while the level loads: in the first drawn frame,
        with everything else that is new to the GPU, they would make a long one. (In the
        browser it is the loading frame that is the longer one.)"""
        if web_runtime.is_web() or not (gpu_renderer.active() and settings.hd_graphics):
            return
        self._ensure()
        hd.twin(background)
        for layer in self._layers or ():
            hd.twin(layer.img)
        if self.world in ruins.WORLDS:
            hd.twin(ruins.sheet_of(self.world))

    # -- setup (lazy: the first rendered frame) --------------------------------

    def _ensure(self) -> None:
        if self._layers is not None:
            return
        from scripts.asset_manager import AssetManager

        am = AssetManager.get()
        if self.owns_background:
            # Without the asset's black colorkey: an opaque blit is a plain copy
            whole = am.get_image(self.background)
            self._bg = hd.derive(whole.copy(), whole, pygame.Surface.copy)
            self._bg.set_colorkey(None)
            self._bg_fill = tuple(pygame.transform.average_color(self._bg)[:3])
        self._layers = []
        for i, spec in enumerate(self.spec["layers"]):
            try:
                img = am.get_image(f"parallax/{self.look}/{i}.png")
            except (FileNotFoundError, pygame.error):
                continue
            img.set_colorkey((0, 0, 0), pygame.RLEACCEL)
            self._layers.append(_Layer(img, spec))
        pspec = self.spec.get("particles")
        if pspec:
            rng = random.Random(zlib.crc32(self.look.encode()))
            sprites = [_mote_sprites(pspec["kind"], c) for c in pspec["colors"]]
            self._motes = sorted((_Mote(rng, pspec, sprites) for _ in range(pspec["count"])), key=lambda m: m.depth)
            self._motes_back = [m for m in self._motes if m.depth <= 1.0]
            self._motes_front = [m for m in self._motes if m.depth > 1.0]

    def _place(self, layer: _Layer, scroll: Tuple[float, float]) -> Tuple[float, float]:
        """Exact screen position (game px) of the strip's left copy and its top."""
        iw = layer.img.get_width()
        ref_y = scroll[1] if self._ref_y is None else self._ref_y
        dy = max(-MAX_SHIFT_Y, min(MAX_SHIFT_Y, (scroll[1] - ref_y) * layer.ydepth))
        return (-scroll[0] * layer.depth - self.frame * layer.drift) % iw - iw, layer.y - dy

    @staticmethod
    def _draw_strip(
        surf: pygame.Surface, img: pygame.Surface, fill, anchor: str, x: int, y: int, layer: Optional[_Layer] = None
    ) -> None:
        """`img` repeated across `surf`; on the GPU only the rows of `layer` that have pixels."""
        sw, sh = surf.get_size()
        iw, ih = img.get_size()
        top = 0
        if layer is not None and gpu_renderer.is_gpu_surface(surf):
            img, top = layer.part, layer.rows[0]
        while x < sw:
            surf.blit(img, (x, y + top))
            x += iw
        if anchor == "bottom" and y + ih < sh:
            surf.fill(fill, (0, y + ih, sw, sh - y - ih))
        elif anchor == "top" and y > 0:
            surf.fill(fill, (0, 0, sw, y))

    # -- per frame ---------------------------------------------------------------

    def update(self) -> None:
        """Drift the particles one frame (the renderer skips it during hit-stop)."""
        self.frame += 1
        for m in self._motes:
            m.x = (m.x + m.vx) % _FIELD_W
            m.y = (m.y + m.vy) % _FIELD_H

    def render_back(self, surf: pygame.Surface, scroll: Tuple[float, float], home_y: Optional[float] = None) -> None:
        """The particles behind the level, onto display_2 (over the layers,
        which the renderer draws beneath it).

        `home_y` is where the camera settles at the level's start (centered
        on the player): the layers sit at their `y` there. The camera itself
        glides in from the map's origin, so its first position would not do.
        """
        self._ensure()
        if self._ref_y is None:
            self._ref_y = scroll[1] if home_y is None else home_y
        self._draw_motes(surf, scroll, front=False)

    def render_front(self, surf: pygame.Surface, scroll: Tuple[float, float]) -> None:
        """The particles in front of the level, onto display_2."""
        self._draw_motes(surf, scroll, front=True)

    def grade_level(self, surf: pygame.Surface) -> None:
        """Tint display_2 (the level, entities and particles) toward the world's
        light and haze. Only RGB changes: transparent pixels stay transparent."""
        if gpu_renderer.is_gpu_surface(surf):
            if self._grade_mul != (255, 255, 255):
                surf.fill(self._grade_mul, special_flags=pygame.BLEND_RGB_MULT)
            if any(self._grade_add):
                surf.fill(self._grade_add, special_flags=pygame.BLEND_RGB_ADD)
            return
        if self._grade_mul != (255, 255, 255):
            surf.blit(_flat(surf, self._grade_mul), (0, 0), special_flags=pygame.BLEND_RGB_MULT)
        if any(self._grade_add):
            surf.blit(_flat(surf, self._grade_add), (0, 0), special_flags=pygame.BLEND_RGB_ADD)

    def apply_vignette(self, surf: pygame.Surface) -> None:
        """Darken the edges of the finished picture `surf` (opaque)."""
        if self.vignette_strength <= 0:
            return
        vig, strips = vignette(surf.get_size(), self.vignette_strength)
        for r in strips:
            surf.blit(vig, r, r, special_flags=pygame.BLEND_RGB_MULT)

    def render_layers(self, frame: pygame.Surface, scroll: Tuple[float, float], twins: bool = False) -> None:
        """Open worlds: the layers onto the window-sized `frame`, over its
        background and under the upscaled level, at exact window pixels.
        `twins`: from their HD twins (GPU only)."""
        if self.light is not None or not self._layers or self._ref_y is None:
            return
        size = frame.get_size()
        # (the strips repeat to the sides: a picture of another shape shows more or less of them)
        sx = sy = size[1] / VIEW_H
        if gpu_renderer.is_gpu_surface(frame):  # scaled there, no scaled copies to keep
            fw, fh = size
            for layer in self._layers:
                x, y = self._place(layer, scroll)
                w, h = layer.img.get_size()
                iw, ih = round(w * sx), round(h * sy)
                wx, wy = round(x * sx) % iw - iw, round(y * sy)
                top, rows = layer.rows
                py, ph = wy + round(top * sy), round(rows * sy)
                if py < fh and py + ph > 0:
                    while wx < fw:
                        if wx + iw > 0:
                            frame.draw_scaled(  # type: ignore[attr-defined]
                                layer.part, (wx, py, iw, ph), blend_mode=gpu_renderer.BLEND_ALPHA, twin=twins
                            )
                        wx += iw
                if layer.fill is None:
                    continue
                if layer.anchor == "bottom" and wy + ih < fh:
                    frame.fill(layer.fill, (0, wy + ih, fw, fh - wy - ih))
                elif layer.anchor == "top" and wy > 0:
                    frame.fill(layer.fill, (0, 0, fw, wy))
            return
        if self._scaled is None or self._scaled[0] != size:
            key = (self.look, size)
            scaled = Atmosphere._scaled_cache.get(key)
            if scaled is None or len(scaled) != len(self._layers):
                scaled = []
                for layer in self._layers:
                    w, h = layer.img.get_size()
                    img = pygame.transform.scale(layer.img, (round(w * sx), round(h * sy)))
                    img.set_colorkey((0, 0, 0), pygame.RLEACCEL)
                    scaled.append(img)
                Atmosphere._scaled_cache[key] = scaled
            self._scaled = (size, scaled)
        for layer, img in zip(self._layers, self._scaled[1]):
            x, y = self._place(layer, scroll)
            # Whole copies of the scaled strip: its width, not 640 * sx rounded
            iw = img.get_width()
            wx = round(x * sx) % iw - iw
            self._draw_strip(frame, img, layer.fill, layer.anchor, wx, round(y * sy))

    def _fixtures_for(self, tilemap):
        if tilemap is None or not hasattr(tilemap, "tilemap"):
            return None
        from scripts.lighting import WorldFixtures

        if self._fixtures is None or self._fixtures.stale(tilemap, self.world):
            self._fixtures = WorldFixtures(tilemap, self.world)
        return self._fixtures

    def _godrays_for(self, tilemap):
        if tilemap is None or not getattr(tilemap, "water", None):
            return None
        from scripts.lighting import WaterGodrays

        if self._godrays is None or self._godrays.stale(tilemap):
            self._godrays = WaterGodrays(tilemap)
        return self._godrays

    def render_water_godrays(self, surf: pygame.Surface, tilemap, render_scroll: Tuple[int, int]) -> None:
        """Water worlds: subtle diagonal sunlight shafts descending from open
        water surfaces, onto display_2 right after render_water_back."""
        godrays = self._godrays_for(tilemap)
        if godrays is not None:
            godrays.render(surf, render_scroll, self.world, self.frame)

    def _living_for(self, tilemap):
        """Trees, crystals, torches, lanterns and leaves (scripts/living_decor.py), rebuilt on map change."""
        if tilemap is None or not getattr(tilemap, "tilemap", None):
            return None
        from scripts.living_decor import living_for

        self._living = living_for(tilemap, self.world, self._living)
        return self._living

    def render_trees(self, surf: pygame.Surface, tilemap, render_scroll: Tuple[int, int]) -> None:
        """The trees, onto the level surface before the tiles (the ground hides their roots)."""
        living = self._living_for(tilemap)
        if living is not None:
            living.render_back(surf, render_scroll)

    def render_fixtures(self, surf: pygame.Surface, tilemap, render_scroll: Tuple[int, int]) -> None:
        """Crystals, torches and lanterns onto the level surface before entities
        (so they get outlines and stay behind)."""
        living = self._living_for(tilemap)
        if living is not None:
            living.render_front(surf, render_scroll)

    def _arch_for(self, tilemap):
        """Background architecture behind solid tiles, rebuilt only on map change."""
        if tilemap is None or not getattr(tilemap, "tilemap", None):
            return None
        from scripts.background_arch import BackgroundArchSystem

        if self._arch is None or self._arch.stale(tilemap, self.world):
            self._arch = BackgroundArchSystem(tilemap, self.world)
        return self._arch

    def render_background_arch(self, surf: pygame.Surface, tilemap, render_scroll: Tuple[int, int]) -> None:
        """Biome-matched pillars, arches and ruin walls onto display_2 behind solid blocks."""
        arch = self._arch_for(tilemap)
        if arch is not None:
            arch.render(surf, render_scroll)

    def _foliage_for(self, tilemap):
        """Reactive swaying grass, reeds, moss and underwater kelp, rebuilt on map change."""
        if tilemap is None or not getattr(tilemap, "tilemap", None):
            return None
        from scripts.foliage import FoliageSystem

        if self._foliage is None or self._foliage.stale(tilemap, self.world):
            self._foliage = FoliageSystem(tilemap, self.world)
        return self._foliage

    def update_foliage(self, game) -> None:
        """Advance visual-only wind/current sway and entity brush response."""
        tilemap = getattr(game, "tilemap", None)
        foliage = self._foliage_for(tilemap)
        if foliage is not None:
            foliage.update(game)
        living = self._living_for(tilemap)
        if living is not None:
            living.update(game)

    def render_foliage(self, surf: pygame.Surface, tilemap, render_scroll: Tuple[int, int]) -> None:
        """Draw swaying grass tufts and underwater kelp onto display behind entities."""
        foliage = self._foliage_for(tilemap)
        if foliage is not None:
            foliage.render(surf, render_scroll)
        living = self._living_for(tilemap)
        if living is not None:
            living.render_leaves(surf, render_scroll)

    def collect_lights(self, game) -> list:
        """Gather visible local lights and emissive glows for the current frame."""
        if self.glow_scale <= 0 and self.light is None:
            return []
        from scripts.lighting import collect_lights

        tilemap = getattr(game, "tilemap", None)
        fixtures = self._fixtures_for(tilemap)
        if fixtures is not None:
            fixtures.live = self._living_for(tilemap)  # flashes and flares
        godrays = self._godrays_for(tilemap) if self.world == "deep" else None
        return collect_lights(game, self, fixtures=fixtures, godrays=godrays)

    def render_glows(
        self,
        frame: pygame.Surface,
        scroll: Tuple[float, float],
        lights,
        view_size: Tuple[int, int] = (VIEW_W, VIEW_H),
    ) -> None:
        """Open worlds: additive emissive glows onto the window-sized `frame`,
        aligned to exact window pixels (glides smoothly with the camera)."""
        if not lights or self.glow_scale <= 0:
            return
        from scripts.lighting import radial_glow

        size = frame.get_size()
        vw, vh = view_size
        sx, sy = size[0] / vw, size[1] / vh
        scale = self.glow_scale
        scroll_x, scroll_y = scroll
        blits = []
        peaks = []
        for wx, wy, radius, color, _mul_b, add_s in lights:
            strength = add_s * scale
            if strength <= 0.01:
                continue
            rx = max(2, round(radius * sx))
            ry = max(2, round(radius * sy))
            img = radial_glow(rx, ry, color, strength)
            if img is not None:
                gx = round((wx - scroll_x) * sx) - rx
                gy = round((wy - scroll_y) * sy) - ry
                blits.append((img, (gx, gy)))
                peaks.append(min(255.0, max(color) * strength + 4.0))
        if blits:
            self._add_capped(frame, blits, peaks)

    def _add_capped(self, target: pygame.Surface, blits, peak_channels=None) -> None:
        """Add the emissive glows `blits` onto `target`, their sum capped at ADD_CAP a channel:
        where many lights meet (torches, crystals, coins, a dash) they glow, but never bleach
        the ninja or the ground to white."""
        global _ADDMAP
        tw, th = target.get_size()
        # Clip each blit to target and group overlapping bounding boxes into disjoint clusters
        # Entry: [x0, y0, x1, y1, list_of_blits, peak_sum]
        clusters: list = []
        for idx, item in enumerate(blits):
            img, (x, y) = item
            x0 = x if x > 0 else 0
            y0 = y if y > 0 else 0
            x1 = x + img.get_width()
            if x1 > tw:
                x1 = tw
            y1 = y + img.get_height()
            if y1 > th:
                y1 = th
            if x0 >= x1 or y0 >= y1:
                continue
            peak = float(ADD_CAP + 1) if peak_channels is None else float(peak_channels[idx])
            c = [x0, y0, x1, y1, [item], peak]
            # Merge with any existing cluster whose bbox overlaps (transitive)
            merged = True
            while merged:
                merged = False
                i = 0
                while i < len(clusters):
                    o = clusters[i]
                    if c[0] < o[2] and c[2] > o[0] and c[1] < o[3] and c[3] > o[1]:
                        if o[0] < c[0]:
                            c[0] = o[0]
                        if o[1] < c[1]:
                            c[1] = o[1]
                        if o[2] > c[2]:
                            c[2] = o[2]
                        if o[3] > c[3]:
                            c[3] = o[3]
                        o[4].extend(c[4])
                        c[4] = o[4]
                        c[5] += o[5]
                        clusters.pop(i)
                        merged = True
                    else:
                        i += 1
            clusters.append(c)

        if not clusters:
            return

        direct = []
        gpu_target = gpu_renderer.is_gpu_surface(target)
        gpu_min_rects = []
        gpu_stream_items = []
        gpu_buf = None
        for x0, y0, x1, y1, items, peak_sum in clusters:
            if peak_sum <= ADD_CAP:
                direct.extend(items)
                continue
            w = x1 - x0
            h = y1 - y0
            if gpu_target and target.ctx._min_blend_mode is not None:  # type: ignore[attr-defined]
                smooth = target.density != 1  # type: ignore[attr-defined]
                gbuf = target.ctx.target_surface("world_addmap", (tw, th), smooth=smooth)  # type: ignore[attr-defined]
                rect = (x0, y0, w, h)
                # Filtered, a cluster's edge also reads the pixels next to it
                gbuf.fill((0, 0, 0, 255), (x0 - 1, y0 - 1, w + 2, h + 2) if smooth else rect)
                gbuf.fblits(items, pygame.BLEND_RGB_ADD)
                gbuf.fill((ADD_CAP, ADD_CAP, ADD_CAP), rect, special_flags=pygame.BLEND_RGB_MIN)
                gpu_min_rects.append(rect)
                continue
            buf = _ADDMAP
            req_w = tw if gpu_target else w
            req_h = th if gpu_target else h
            if (
                buf is None
                or buf.get_width() < req_w
                or buf.get_height() < req_h
                or (
                    not gpu_target
                    and (buf.get_bitsize() != target.get_bitsize() or buf.get_masks() != target.get_masks())
                )
            ):
                bw = max(req_w, buf.get_width() if buf is not None else 0)
                bh = max(req_h, buf.get_height() if buf is not None else 0)
                buf = _ADDMAP = pygame.Surface((bw, bh)) if gpu_target else pygame.Surface((bw, bh), 0, target)
            if gpu_target:
                rect_obj = pygame.Rect(x0, y0, w, h)
                buf.fill((0, 0, 0), rect_obj)
                buf.fblits(items, pygame.BLEND_RGB_ADD)
                buf.fill((ADD_CAP, ADD_CAP, ADD_CAP), rect_obj, special_flags=pygame.BLEND_RGB_MIN)
                gpu_buf = buf
                gpu_stream_items.append((rect_obj, (x0, y0, w, h)))
            else:
                sub = (0, 0, w, h)
                buf.fill((0, 0, 0), sub)
                buf.fblits([(img, (bx - x0, by - y0)) for img, (bx, by) in items], pygame.BLEND_RGB_ADD)
                buf.fill((ADD_CAP, ADD_CAP, ADD_CAP), sub, special_flags=pygame.BLEND_RGB_MIN)
                target.blit(buf, (x0, y0), sub, special_flags=pygame.BLEND_RGB_ADD)

        if gpu_min_rects:
            smooth = target.density != 1  # type: ignore[attr-defined]
            gbuf = target.ctx.target_surface("world_addmap", (tw, th), smooth=smooth)  # type: ignore[attr-defined]
            for rect in gpu_min_rects:
                target.blit(gbuf, (rect[0], rect[1]), rect, special_flags=pygame.BLEND_RGB_ADD)
        if gpu_stream_items and gpu_buf is not None:
            target.draw_streaming_rects("addmap", gpu_buf, gpu_stream_items, blend_mode=gpu_renderer.BLEND_ADD)  # type: ignore[attr-defined]

        if direct:
            target.fblits(direct, pygame.BLEND_RGB_ADD)

    def render_bg_and_layers(
        self,
        out: pygame.Surface,
        scroll: Tuple[float, float],
        home_y: Optional[float] = None,
        clouds=None,
    ) -> None:
        """Draw background, `clouds` (where they are behind the layers) and parallax
        layers onto the opaque `out` buffer."""
        self._ensure()
        if self._ref_y is None:
            self._ref_y = scroll[1] if home_y is None else home_y
        fx, fy = (
            (_frac(scroll[0]), _frac(scroll[1]))
            if (self._compensate_subpixel or gpu_renderer.is_gpu_surface(out))
            else (0.0, 0.0)
        )
        sw, sh = out.get_size()
        # Fill only the 1px spare border the sub-pixel shift may leave bare
        bx, by = round(fx), round(fy)
        if self._bg is not None:
            bg = self._bg
            if sw != VIEW_W or sh != VIEW_H:
                bg_key = (id(bg), sw, sh)
                cached_bg = self._lit_bg_cache.get(bg_key)
                if cached_bg is None:
                    cw = min(bg.get_width(), VIEW_W)
                    ch = min(bg.get_height(), VIEW_H)
                    if sw * ch > sh * cw:
                        ch = max(1, min(ch, round(cw * sh / sw)))
                    crop = bg.subsurface((0, 0, cw, ch))
                    cached_bg = pygame.transform.scale(crop, (sw, sh))
                    cached_bg.set_colorkey(None)
                    self._lit_bg_cache[bg_key] = cached_bg
                bg = cached_bg
            if bx > 0:
                out.fill(self._bg_fill, (0, 0, bx, sh))
            if by > 0:
                out.fill(self._bg_fill, (0, 0, sw, by))
            bw, bh = bg.get_size()
            if bx + bw < sw:
                out.fill(self._bg_fill, (bx + bw, 0, sw - bx - bw, sh))
            if by + bh < sh:
                out.fill(self._bg_fill, (0, by + bh, sw, sh - by - bh))
            out.blit(bg, (bx, by))
        else:
            out.fill(self._bg_fill)
        if clouds is not None and self.clouds_behind:
            clouds.render(out, offset=(math.floor(scroll[0]), math.floor(scroll[1])))
        for layer in self._layers or ():
            x, y = self._place(layer, scroll)
            if sh < VIEW_H:
                y = y * sh / VIEW_H
            self._draw_strip(out, layer.img, layer.fill, layer.anchor, round(x + fx), round(y + fy), layer)

    def apply_lit_post(
        self,
        out: pygame.Surface,
        scroll: Tuple[float, float],
        light_at: Optional[Tuple[float, float]],
        lights=None,
    ) -> None:
        """Apply light pool, local light boosts, emissive glows and vignette onto opaque `out`."""
        fx, fy = _frac(scroll[0]), _frac(scroll[1])
        sw, sh = out.get_size()
        light = self.light
        if light is None:
            if lights and self.glow_scale > 0:
                from scripts.lighting import radial_glow

                floor_sx = math.floor(scroll[0])
                floor_sy = math.floor(scroll[1])
                scale = self.glow_scale
                add_blits = []
                add_peaks = []
                for wx, wy, radius, color, _mul_b, add_s in lights:
                    strength = add_s * scale
                    if strength <= 0.01:
                        continue
                    img = radial_glow(radius, radius, color, strength)
                    if img is not None:
                        lx = round(wx - floor_sx) - radius
                        ly = round(wy - floor_sy) - radius
                        add_blits.append((img, (lx, ly)))
                        add_peaks.append(min(255.0, max(color) * strength + 4.0))
                if add_blits:
                    self._add_capped(out, add_blits, add_peaks)
            self.apply_vignette(out)
            return
        # The pool is sized for the classic view: a closer camera (smaller
        # `out`) shrinks it alike, or its dark rim would fall off the screen
        k = min(1.0, (sh - 1) / VIEW_H)
        overlay = glow_light(light["color"], light["strength"], round(light["inner"] * k), round(light["outer"] * k))
        if light_at is None:
            px, py = sw / 2, sh / 2
        else:
            px, py = light_at[0] - scroll[0] + fx, light_at[1] - scroll[1] + fy
        ow, oh = overlay.get_size()
        # The light's center is the overlay's middle: shift it onto the player
        ox = min(max(round(ow / 2 - px), 0), max(0, ow - sw))
        oy = min(max(round(oh / 2 - py), 0), max(0, oh - sh))

        mul_blits = []
        add_blits = []
        add_peaks = []
        if lights:
            from scripts.lighting import radial_glow

            floor_sx = math.floor(scroll[0])
            floor_sy = math.floor(scroll[1])
            scale = self.glow_scale
            dim = light.get("edge_dim", 0.0)
            for wx, wy, radius, color, mul_b, add_s in lights:
                x, y = wx - floor_sx, wy - floor_sy
                if dim:
                    fade = light_fade(x, y, sw, sh, dim)
                    mul_b *= fade
                    add_s *= fade
                lx = round(x) - radius
                ly = round(y) - radius
                if mul_b > 0.01:
                    img = radial_glow(radius, radius, color, mul_b)
                    if img is not None:
                        mul_blits.append((img, (lx, ly)))
                if scale > 0 and add_s > 0.01:
                    strength = add_s * scale
                    img = radial_glow(radius, radius, color, strength)
                    if img is not None:
                        add_blits.append((img, (lx, ly)))
                        add_peaks.append(min(255.0, max(color) * strength + 4.0))

        if mul_blits:
            if gpu_renderer.is_gpu_surface(out):
                lmap = out.ctx.target_surface("world_lightmap", (sw, sh), smooth=out.density != 1)  # type: ignore[attr-defined]
                lmap.blit(overlay, (0, 0), (ox, oy, sw, sh))
                lmap.fblits(mul_blits, pygame.BLEND_RGB_ADD)
                out.blit(lmap, (0, 0), special_flags=pygame.BLEND_RGB_MULT)
            else:
                if (
                    self._lightmap is None
                    or self._lightmap.get_size() != (sw, sh)
                    or self._lightmap.get_bitsize() != out.get_bitsize()
                    or self._lightmap.get_masks() != out.get_masks()
                ):
                    self._lightmap = pygame.Surface((sw, sh), 0, out)
                lmap = self._lightmap
                lmap.blit(overlay, (0, 0), (ox, oy, sw, sh))
                lmap.fblits(mul_blits, pygame.BLEND_RGB_ADD)
                out.blit(lmap, (0, 0), special_flags=pygame.BLEND_RGB_MULT)
        else:
            out.blit(overlay, (0, 0), (ox, oy, sw, sh), special_flags=pygame.BLEND_RGB_MULT)

        if add_blits:
            self._add_capped(out, add_blits, add_peaks)

        self.apply_vignette(out)

    def compose_lit(
        self,
        out: pygame.Surface,
        world: pygame.Surface,
        scroll: Tuple[float, float],
        light_at: Optional[Tuple[float, float]],
        lights=None,
    ) -> None:
        """Lit worlds: background, layers, `world` (display_2), the pool of
        light around `light_at` plus local light pools (multiply), and
        emissive glows (additive) into the opaque, display_2-sized `out`.

        `out` is shifted by the camera's sub-pixel remainder when upscaled, as
        display_2 is: positions add that remainder back, so background and
        layers stay within half a pixel of where they belong.
        """
        self.render_bg_and_layers(out, scroll)
        out.blit(world, (0, 0))
        self.apply_lit_post(out, scroll, light_at, lights=lights)

    def _draw_motes(self, surf: pygame.Surface, scroll: Tuple[float, float], front: bool) -> None:
        motes = self._motes_front if front else self._motes_back
        if not motes:
            return
        sx, sy = scroll[0], scroll[1]
        fx, fy = (
            (_frac(sx), _frac(sy)) if (self._compensate_subpixel or gpu_renderer.is_gpu_surface(surf)) else (0.0, 0.0)
        )
        t = self.frame * 0.05
        t07 = t * 0.7
        scale_steps = len(_TWINKLE) - 0.01
        sin = math.sin
        fw = max(_FIELD_W, surf.get_width() + 2 * _PAD)
        fh = _FIELD_H
        pad = _PAD
        blits = [
            (
                m.sprites[int((sin(t07 + m.phase * 3) * 0.5 + 0.5) * scale_steps)],
                (
                    round((m.x - sx * m.depth) % fw - pad + fx),
                    round((m.y - sy * m.depth) % fh - pad + fy + 3 * sin(t + m.phase)),
                ),
            )
            for m in motes
        ]
        surf.fblits(blits)


__all__ = ["Atmosphere", "WORLDS", "world_for", "glow_light", "light_fade", "vignette"]
