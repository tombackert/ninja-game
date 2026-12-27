"""The water layer of a level (water world).

Water is a layer of its own beside the tile grid, so coins, enemies and
decor can sit in it: `Tilemap.water` maps a tile (tx, ty) to its flow, 0
for still water or 1-4 for a current (right, left, up, down; the push per
flow is WATER_CURRENTS in scripts/constants.py). Map files store it as
runs of equal flow, `[ty, tx0, tx1, flow]`, under map_data["water"].
Water has to be held like real water: rock or more water beside and
under every water tile (`water_leaks` lists where it would run out), so
air only ever sits over water, as its surface or trapped under rock.

Entities read the layer in scripts/entities.py. `WaterRenderer` draws it
as one body of water: its colour follows a single smooth gradient by
depth below the level's highest water row, so pools, shafts, caves and
currents all read as the same sea. Behind the level a dense blue (the sea
instead of the sky), over it a light tint, so tiles, coins and entities
in the water stay readable but look submerged, and a moving wave crest
where the water meets open air. Currents only add sparse light streaks
(rising bubbles in up-currents) that drift with the flow and fade out
towards the current's edges. Air pockets, air trapped under rock, are
drawn as hollows in the rock: a dark back wall of the surrounding tile,
lit from the water below with moving reflections, rounded top corners and
dripstones hanging from the ceiling.
"""

from __future__ import annotations

import math
import random
import sys
from collections import Counter, deque
from typing import NamedTuple

import pygame

from scripts import hd
from scripts.constants import WATER_CURRENTS

RIGHT, LEFT, UP, DOWN = 1, 2, 3, 4

# One gradient for the whole level, by depth below its highest water row
SHALLOW_COLOR = (68, 162, 216)
DEEP_COLOR = (24, 76, 142)
GRADIENT_ROWS = 40  # tiles down to the deepest colour
BACK_ALPHA = (216, 255)  # shallow, deep: the sky shows through only near the top
# Front tint over the level, a little stronger with depth
WATER_COLOR = (34, 112, 190)
SHALLOW_ALPHA, DEEP_ALPHA = 40, 72
SURFACE_ALPHA = 230


class Tint(NamedTuple):
    """The colours of one kind of water."""

    shallow: tuple[int, int, int]
    deep: tuple[int, int, int]
    body: tuple[int, int, int]  # over the level
    cast: tuple[int, int, int] = (255, 255, 255)  # multiplied into the crest and the streaks


SEA = Tint(SHALLOW_COLOR, DEEP_COLOR, WATER_COLOR)
# The water takes its colour from its banks. In the jungle the leaves stand over it
TINTS = {"jungle": Tint((74, 190, 168), (12, 70, 82), (20, 128, 112), (236, 255, 226))}
FRAME_TICKS = 8  # simulation ticks per crest frame
CREST_H = 4  # rows of the wave crest at the top of a surface tile

# Currents: lanes of streaks inside the current, a few per tile
STREAK_COLOR = (178, 228, 250)
STREAK_ALPHA = 130
BUBBLE_ALPHA = 200
LANE_OFFSETS = (3, 8, 13)  # lane positions across a tile, jittered by a pixel
STREAK_GAP = (40, 88)  # px between the streaks of a lane
STREAK_LEN = (4, 8)
FADE_PX = 28  # streaks fade in and out over this distance from a current's ends
FADE_LEVELS = 4
STREAK_SPEED = 1.3  # streak speed per px/frame of the current's push

# Air pockets: enclosed air over water, up to this many tiles. The back
# wall is the surrounding rock lit by the water's blue glow from below
POCKET_MAX = 400
GLOW_LOW = (176, 214, 236)  # light on the back wall just over the water
GLOW_HIGH = (92, 104, 132)  # and under the ceiling
GLOW_ROCK = (70, 78, 100)  # behind the rock around the pocket
CORNER_R = 20  # rounded top corners, at most (less in low pockets)
CAUSTIC_COLOR = (36, 56, 68)  # added light where the water's ripples focus it
CAUSTIC_TILE = 64  # px, the caustic net repeats seamlessly
CAUSTIC_FRAMES = 8
CAUSTIC_TICKS = 7
# Air in a wreck is a ship's hold: square corners, moss hanging off the deck
MOSS = ((80, 118, 76), (110, 152, 96))

# Reactive 1D spring surface waves (visual-only, zero physics/RNGService impact)
WAVE_STEP = 4  # px per spring column along a water surface crest
WAVE_TENSION = 0.032  # Hooke's law restoring spring stiffness
WAVE_DAMPING = 0.042  # per-frame velocity damping
WAVE_SPREAD = 0.24  # neighbor propagation coupling per pass
WAVE_SPREAD_PASSES = 2  # neighbor spread passes per frame
WAVE_MAX_HEIGHT = 5.0  # px vertical displacement clamp
WAVE_MAX_VEL = 8.0  # px/frame velocity clamp
WAVE_CALM_EPS = 0.03  # sleep threshold when max wave energy drops below this

# Displaced foam/crest palette (matches data/images/water/surface/*.png)
CREST_FOAM_COLOR = (226, 244, 255)
CREST_MID_COLOR = (160, 214, 244)
CREST_LOW_COLOR = (98, 172, 222)

# Lightweight pixel-art splash droplets & foam beads
DROP_GRAVITY = 0.14
DROP_MAX_ACTIVE = 160
DROP_COLORS = (
    (226, 244, 255),  # bright white-cyan foam bead
    (184, 230, 252),  # light sea spray
    (132, 202, 240),  # aqua splash droplet
)
DROP_SHAPES = ((1, 1), (2, 1), (2, 2))
DROP_ALPHA_LEVELS = 4


def water_from_rows(rows) -> dict:
    """Map-file runs [ty, tx0, tx1, flow] -> {(tx, ty): flow}."""
    water = {}
    for ty, x0, x1, flow in rows:
        for tx in range(x0, x1 + 1):
            water[(tx, ty)] = flow
    return water


def water_to_rows(water: dict) -> list:
    """{(tx, ty): flow} -> runs [ty, tx0, tx1, flow], top to bottom."""
    rows: list = []
    for tx, ty in sorted(water, key=lambda t: (t[1], t[0])):
        flow = water[(tx, ty)]
        if rows and rows[-1][0] == ty and rows[-1][2] == tx - 1 and rows[-1][3] == flow:
            rows[-1][2] = tx
        else:
            rows.append([ty, tx, tx, flow])
    return rows


def water_leaks(water: dict, is_solid) -> list:
    """Air tiles the water would run into: beside or under a water tile
    (rock in the water holds itself). Empty for a level whose water is held."""
    leaks = set()
    for tx, ty in water:
        if is_solid(tx, ty):
            continue
        for n in ((tx - 1, ty), (tx + 1, ty), (tx, ty + 1)):
            if n not in water and not is_solid(*n):
                leaks.add(n)
    return sorted(leaks, key=lambda t: (t[1], t[0]))


def depth_shade(d_px: float, ts: int = 16) -> float:
    """0 at the top water row, 1 at GRADIENT_ROWS down; light fades fastest near the top."""
    t = min(max(d_px / (GRADIENT_ROWS * ts), 0.0), 1.0)
    return 1 - (1 - t) ** 2


def _mix(a, b, t: float) -> tuple:
    if len(a) == 3:
        return (
            round(a[0] + (b[0] - a[0]) * t),
            round(a[1] + (b[1] - a[1]) * t),
            round(a[2] + (b[2] - a[2]) * t),
        )
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def _translucent(img: pygame.Surface, alpha: int) -> pygame.Surface:
    """Colorkeyed asset -> per-pixel alpha copy at `alpha` (fast to blend)."""
    return _tiled(img, img.get_width(), alpha)


def _tiled(img: pygame.Surface, width: int, alpha: int) -> pygame.Surface:
    """A row of `img`, `width` game pixels wide, at `alpha`."""

    def lay(picture: pygame.Surface, k: int = hd.DENSITY) -> pygame.Surface:
        out = pygame.Surface((width * k, picture.get_height()), pygame.SRCALPHA)
        for x in range(0, width * k, picture.get_width()):
            out.blit(picture, (x, 0))
        out.fill((255, 255, 255, alpha), special_flags=pygame.BLEND_RGBA_MULT)
        return out

    return hd.derive(lay(img, 1), img, lay)


def _cast(img: pygame.Surface, tint: Tint) -> pygame.Surface:
    """`img` in the light of `tint`; the sea leaves it as it is."""
    if tint.cast == SEA.cast:
        return img

    def dyed(picture: pygame.Surface, _k: int = 1) -> pygame.Surface:
        out = picture.copy()
        out.fill(tint.cast, special_flags=pygame.BLEND_RGB_MULT)
        return out

    return hd.derive(dyed(img), img, dyed)


def _streak(length: int, level: int, flow: int) -> pygame.Surface:
    """A streak with its head downstream, brightest at the head."""
    img = pygame.Surface((length, 1), pygame.SRCALPHA)
    for i in range(length):
        img.set_at((i, 0), STREAK_COLOR + (STREAK_ALPHA * level * (i + 1) // (FADE_LEVELS * length),))
    if flow == LEFT:
        img = pygame.transform.flip(img, True, False)
    elif flow in (UP, DOWN):
        img = pygame.transform.rotate(img, 90 if flow == UP else -90)
    return img


def current_lanes(water: dict, is_solid, ts: int = 16, seed: int = 7):
    """Streak lanes along each current, split where rock stands in it.

    Horizontal flows: tile row -> lanes; vertical flows: tile column ->
    lanes. A lane is (across px, start px, end px, flow, speed, gap,
    phase, length, k), k its index across the tile (0 and 2 border the
    neighbouring tiles).
    """
    rng = random.Random(seed)
    by_row: dict = {}
    by_col: dict = {}
    for flow, index, key in ((RIGHT, by_row, 1), (LEFT, by_row, 1), (UP, by_col, 0), (DOWN, by_col, 0)):
        cells = sorted(
            (t[key], t[1 - key]) for t, f in water.items() if f == flow and not is_solid(*t)
        )  # (fixed, along)
        runs: list = []
        for fixed, along in cells:
            if runs and runs[-1][0] == fixed and runs[-1][2] == along - 1:
                runs[-1][2] = along
            else:
                runs.append([fixed, along, along])
        for fixed, a, b in runs:
            for k, off in enumerate(LANE_OFFSETS):
                across = fixed * ts + off + rng.randint(-1, 1)
                speed = sum(map(abs, WATER_CURRENTS[flow])) * STREAK_SPEED * rng.uniform(0.8, 1.25)
                gap = rng.randint(*STREAK_GAP)
                if flow == UP:
                    gap //= 2  # geysers: plenty of bubbles
                phase, length = rng.uniform(0, gap), rng.randint(*STREAK_LEN)
                index.setdefault(fixed, []).append((across, a * ts, (b + 1) * ts, flow, speed, gap, phase, length, k))
    return by_row, by_col


def find_pockets(water: dict, solid_type, limit: int = POCKET_MAX, solid_tiles=None) -> list:
    """Air trapped over water: connected air tiles (neither rock nor water)
    that rock and water close in, at most `limit` tiles, standing on water
    for at least half their floor (a dry cave by a pool is no pocket)."""
    seen: set = set()
    pockets = []
    # Only tiles with air directly above them can seed a pocket; sort only those
    # (a few dozen instead of thousands of submerged tiles) to preserve order.
    if solid_tiles is not None:
        candidates = [(tx, ty - 1) for tx, ty in water if (tx, ty - 1) not in water and (tx, ty - 1) not in solid_tiles]
    else:
        candidates = [(tx, ty - 1) for tx, ty in water if (tx, ty - 1) not in water]
    candidates.sort()
    for start in candidates:
        if start in seen or (solid_tiles is None and solid_type(*start)):
            continue
        region, queue, enclosed = {start}, deque([start]), True
        if solid_tiles is not None:
            while queue and enclosed:
                cx, cy = queue.popleft()
                for n in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if n in region or n in water or n in solid_tiles:
                        continue
                    region.add(n)
                    queue.append(n)
                    if len(region) > limit:
                        enclosed = False
                        break
        else:
            while queue and enclosed:
                cx, cy = queue.popleft()
                for n in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if n in region or n in water or solid_type(*n):
                        continue
                    region.add(n)
                    queue.append(n)
                    if len(region) > limit:
                        enclosed = False
                        break
        seen |= region
        floor = [(x, y + 1) for x, y in region if (x, y + 1) not in region]
        if enclosed and 2 * sum(t in water for t in floor) >= len(floor):
            pockets.append(region)
    return pockets


_caustic_tiles: list = []


def caustic_tiles() -> list:
    """CAUSTIC_FRAMES seamless tiles of the caustic net, light added on black.

    Two families of wavy lines (where a wave crosses zero) run across each
    other into a net of cells; every wave fits the tile a whole number of
    times and every phase turns a whole number of times per loop, so the
    net tiles and loops without a seam.
    """
    if not _caustic_tiles:
        n, k = CAUSTIC_TILE, 2 * math.pi / CAUSTIC_TILE
        cr, cg, cb = CAUSTIC_COLOR
        has_display = bool(pygame.display.get_init() and pygame.display.get_surface())
        np = sys.modules.get("numpy")
        if np is not None:
            xs = np.arange(n, dtype=np.float64)[None, :]
            ys = np.arange(n, dtype=np.float64)[:, None]
            kv_base = k * (xs + 2.0 * ys)
            ku_base = k * (2.0 * xs - ys)
            col = np.array((cr, cg, cb), dtype=np.float64)
            for f in range(CAUSTIC_FRAMES):
                p = f * 2.0 * math.pi / CAUSTIC_FRAMES
                sin_u = 1.1 * np.sin(ku_base - p)
                sin_v = 1.1 * np.sin(kv_base + 2.0 * p)
                a = np.sin(kv_base + p + sin_u)
                b = np.sin(ku_base - p + sin_v)
                ridge = np.maximum(1.0 - np.abs(a) * 4.0, 1.0 - np.abs(b) * 4.0)
                t = np.clip(ridge * 1.5, 0.0, 1.0)
                rgb = np.rint(t[:, :, None] * col).astype(np.uint8)
                tile = pygame.image.frombuffer(rgb.tobytes(), (n, n), "RGB")
                tile = tile.convert() if has_display else tile.copy()
                _caustic_tiles.append(tile)
        else:
            sin = math.sin
            u_off = n - 1
            for f in range(CAUSTIC_FRAMES):
                p = f * 2 * math.pi / CAUSTIC_FRAMES
                p2 = 2 * p
                buf = bytearray(n * n * 3)
                sin_u = [1.1 * sin(k * u - p) for u in range(-(n - 1), 2 * n - 1)]
                sin_v = [1.1 * sin(k * v + p2) for v in range(3 * n - 2)]
                kv_p = [k * v + p for v in range(3 * n - 2)]
                ku_mp = [k * u - p for u in range(-(n - 1), 2 * n - 1)]
                for y in range(n):
                    row_off = y * n * 3
                    y2 = 2 * y
                    for x in range(n):
                        v = x + y2
                        u = 2 * x - y + u_off
                        a = sin(kv_p[v] + sin_u[u])
                        b = sin(ku_mp[u] + sin_v[v])
                        ra = 1.0 - (a if a >= 0.0 else -a) * 4.0
                        rb = 1.0 - (b if b >= 0.0 else -b) * 4.0
                        ridge = ra if ra >= rb else rb
                        if ridge > 0.0:
                            t = ridge * 1.5
                            if t > 1.0:
                                t = 1.0
                            idx = row_off + x * 3
                            buf[idx] = round(cr * t)
                            buf[idx + 1] = round(cg * t)
                            buf[idx + 2] = round(cb * t)
                tile = pygame.image.frombuffer(buf, (n, n), "RGB")
                tile = tile.convert() if has_display else tile.copy()
                _caustic_tiles.append(tile)
    return _caustic_tiles


class Pocket:
    """One air pocket, drawn as a hollow in the rock: a back wall behind the
    level and the hollow's rounded rock in front of it, with the tiles."""

    def __init__(self, region: set, water: dict, solid_type, assets, ts: int, rng: random.Random) -> None:
        self.ts = ts
        self.region = region
        # Air plus the rock around it: rock tiles have see-through corners
        cover = set(region)
        types: Counter = Counter()
        for tx, ty in region:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    t = solid_type(tx + dx, ty + dy)
                    if t:
                        cover.add((tx + dx, ty + dy))
                        types[t] += 1
        self.x0 = min(x for x, _ in cover)
        self.y0 = min(y for _, y in cover)
        self.x1 = max(x for x, _ in cover)
        self.y1 = max(y for _, y in cover)
        self.rows: dict = {}  # ty -> [[tx0, tx1], ...]
        for tx, ty in sorted(cover, key=lambda t: (t[1], t[0])):
            runs = self.rows.setdefault(ty, [])
            if runs and runs[-1][1] == tx - 1:
                runs[-1][1] = tx
            else:
                runs.append([tx, tx])
        # Merge vertically contiguous runs of equal (a, b) into rectangles for fewer blits
        rects: list[tuple[int, int, int, int]] = []
        active: dict[tuple[int, int], list[int]] = {}
        for ty in sorted(self.rows):
            cur = {(a, b) for a, b in self.rows[ty]}
            for span in list(active):
                if span not in cur:
                    r = active.pop(span)
                    rects.append((span[0], span[1], r[0], r[1]))
            for span in cur:
                prev = active.get(span)
                if prev is not None and prev[1] == ty - 1:
                    prev[1] = ty
                else:
                    if prev is not None:
                        rects.append((span[0], span[1], prev[0], prev[1]))
                    active[span] = [ty, ty]
        for span, r in active.items():
            rects.append((span[0], span[1], r[0], r[1]))
        self._rects = [
            ((a - self.x0) * ts, (y0 - self.y0) * ts, (b - a + 1) * ts, (y1 - y0 + 1) * ts, a * ts, y0 * ts)
            for a, b, y0, y1 in rects
        ]
        kind = types.most_common(1)[0][0] if types else None
        self.wreck = kind == "wreck"
        tiles = assets.get(kind)
        self.tex = tiles[8] if tiles and len(tiles) > 8 else (tiles[0] if tiles else None)
        self.size = ((self.x1 - self.x0 + 1) * ts, (self.y1 - self.y0 + 1) * ts)
        shapes = self._shapes(solid_type, rng)
        tex_surf = self._texture(*self.size)
        self.rock = self._rock(shapes, tex_surf)
        self._back: pygame.Surface | None = self._back_wall(tex_surf)
        # Snapshot which air columns sit directly over water (cheap, immutable for lazy caustic bake)
        col_bounds: dict[int, list[int]] = {}
        for tx, ty in self.region:
            b = col_bounds.get(tx)
            if b is None:
                col_bounds[tx] = [ty, ty]
            else:
                if ty < b[0]:
                    b[0] = ty
                if ty > b[1]:
                    b[1] = ty
        self._water_cols: list[tuple[int, int, int]] = [
            (tx, bounds[0], bounds[1]) for tx, bounds in col_bounds.items() if (tx, bounds[1] + 1) in water
        ]
        self._frames: list[pygame.Surface] | None = None

    @property
    def frames(self) -> list[pygame.Surface]:
        if self._frames is None:
            back = self._back
            assert back is not None
            self._frames = self._caustics(back)
            self._back = None
        return self._frames

    def _air(self, x: int, y: int) -> bool:
        return (x // self.ts + self.x0, y // self.ts + self.y0) in self.region

    def _texture(self, w: int, h: int) -> pygame.Surface:
        """The surrounding tile repeated over w x h px, aligned with the tile grid (opaque)."""
        ts = self.ts
        surf = pygame.Surface((w, h))
        surf.fill((62, 84, 104))  # the reef's rock, should the tile be missing
        if self.tex:
            for x in range(0, w, ts):
                for y in range(0, h, ts):
                    surf.blit(self.tex, (x, y))
        return surf

    def _back_wall(self, tex_surf: pygame.Surface) -> pygame.Surface:
        """The rock behind the pocket in the water's glow: blue light from
        below that fades towards the ceiling and behind the rock around."""
        ts = self.ts
        back = tex_surf.copy()
        top = min(y for _, y in self.region)
        bottom = max(y for _, y in self.region)
        light = pygame.Surface((self.x1 - self.x0 + 3, self.y1 - self.y0 + 3))
        light.fill(GLOW_ROCK)
        for tx, ty in self.region:
            t = 1 - (bottom - ty) / max(1, bottom - top)
            light.set_at((tx - self.x0 + 1, ty - self.y0 + 1), _mix(GLOW_HIGH, GLOW_LOW, t))
        # Scaled up smoothly, tile by tile light shades the hollow round
        light = pygame.transform.smoothscale(light, (light.get_width() * ts, light.get_height() * ts))
        back.blit(light, (0, 0), (ts, ts, *self.size), special_flags=pygame.BLEND_RGB_MULT)
        return back

    def _shapes(self, solid_type, rng: random.Random) -> dict:
        """Pixels the hollow keeps inside its tiles, pixel -> colour (None for
        the rock's own): rounded corners under the ceiling, bumps and
        dripstones on it and bulges in the walls; in a wreck moss strands."""
        ts = self.ts
        shapes: dict = {}

        def disc(cx, cy, r):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if dx * dx + dy * dy <= r * r + 1:
                        shapes[(cx + dx, cy + dy)] = None

        for tx, ty in sorted(self.region):
            px, py = (tx - self.x0) * ts, (ty - self.y0) * ts
            if self.wreck:
                if solid_type(tx, ty - 1):
                    for _ in range(rng.choice((0, 1, 2, 2))):
                        x, length = px + rng.randrange(ts), rng.randint(2, 7)
                        for i in range(length):
                            shapes[(x, py + i)] = MOSS[i < length - 2]
                continue
            if solid_type(tx, ty - 1):  # under the ceiling
                below = 1
                while (tx, ty + below) in self.region:
                    below += 1
                r = min(CORNER_R, below * ts * 5 // 12)
                for side in (-1, 1):
                    if solid_type(tx + side, ty):
                        for dy in range(r):
                            for dx in range(r):
                                if (r - dx - 0.5) ** 2 + (r - dy - 0.5) ** 2 > r * r:
                                    shapes[(px + dx if side < 0 else px + ts - 1 - dx, py + dy)] = None
                for _ in range(rng.choice((1, 2, 2, 3))):
                    disc(px + rng.randrange(ts), py - 1, rng.randint(2, 3))
                for _ in range(rng.choice((0, 1, 1, 2))):
                    cx, length = px + rng.randint(3, ts - 4), rng.randint(4, min(9, below * 5))
                    for i in range(length):
                        half = 1 if i < length // 2 else 0
                        shapes.update(((x, py + i), None) for x in range(cx - half, cx + half + 1))
            for side in (-1, 1):
                if solid_type(tx + side, ty) and rng.random() < 0.6:
                    edge = px - 1 if side < 0 else px + ts
                    disc(edge, py + rng.randint(4, ts - 5), rng.randint(2, 3))
        w, h = self.size
        return {p: c for p, c in shapes.items() if 0 <= p[0] < w and 0 <= p[1] < h and self._air(*p)}

    def _rock(self, shapes: dict, tex: pygame.Surface) -> pygame.Surface:
        """The hollow's own rock, in the tile's colours, see-through elsewhere."""
        rock = pygame.Surface(self.size, pygame.SRCALPHA)
        for p, color in shapes.items():
            rock.set_at(p, color or tex.get_at(p))
        return rock

    def _caustics(self, back: pygame.Surface) -> list[pygame.Surface]:
        """The back wall with the light the water's ripples throw on it, one
        opaque surface per frame: the caustic net, strongest just over the water."""
        ts = self.ts
        w, h = self.size
        fade = pygame.Surface((self.x1 - self.x0 + 3, self.y1 - self.y0 + 3))
        fade.fill((0, 0, 0))
        region = self.region
        for tx, top, bottom in self._water_cols:
            ty = bottom
            span = max(1, bottom - top)
            while (tx, ty) in region:
                v = 255 * (1 - 0.85 * (bottom - ty) / span)
                fade.set_at((tx - self.x0 + 1, ty - self.y0 + 1), (round(v),) * 3)
                ty -= 1
        fade = pygame.transform.smoothscale(fade, (fade.get_width() * ts, fade.get_height() * ts))
        # The net is aligned with the world, so pockets side by side match
        sx, sy = -(self.x0 * ts) % CAUSTIC_TILE, -(self.y0 * ts) % CAUSTIC_TILE
        frames = []
        layer = pygame.Surface((w, h))
        for tile in caustic_tiles():
            for x in range(-sx, w, CAUSTIC_TILE):
                for y in range(-sy, h, CAUSTIC_TILE):
                    layer.blit(tile, (x, y))
            layer.blit(fade, (0, 0), (ts, ts, w, h), special_flags=pygame.BLEND_RGB_MULT)
            frame = back.copy()
            frame.blit(layer, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
            frames.append(frame)
        return frames

    def on_screen(self, offset, size) -> bool:
        ts, (ox, oy), (w, h) = self.ts, offset, size
        return (self.x1 + 1) * ts > ox and self.x0 * ts < ox + w and (self.y1 + 1) * ts > oy and self.y0 * ts < oy + h

    def render_back(self, surf: pygame.Surface, offset, tick: int) -> None:
        ox, oy = offset
        frame = self.frames[(tick // CAUSTIC_TICKS) % CAUSTIC_FRAMES]
        blit = surf.blit
        for sx, sy, rw, rh, wx, wy in self._rects:
            blit(frame, (wx - ox, wy - oy), (sx, sy, rw, rh))

    def render_rock(self, surf: pygame.Surface, offset) -> None:
        surf.blit(self.rock, (self.x0 * self.ts - offset[0], self.y0 * self.ts - offset[1]))


class _SplashDrop:
    """Visual-only pixel-art water splash droplet or foam bead."""

    __slots__ = ("x", "y", "vx", "vy", "surface_y", "life", "max_life", "color_idx", "shape_idx")

    def __init__(
        self,
        x: float,
        y: float,
        vx: float,
        vy: float,
        surface_y: float,
        life: int,
        color_idx: int,
        shape_idx: int,
    ) -> None:
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.surface_y = surface_y
        self.life = life
        self.max_life = life
        self.color_idx = color_idx
        self.shape_idx = shape_idx


class _WaveRun:
    """1D spring-column wave simulation for one contiguous open-air crest run."""

    __slots__ = (
        "ty",
        "tx0",
        "tx1",
        "ts",
        "x0",
        "x1",
        "n",
        "heights",
        "vels",
        "left_wall",
        "right_wall",
        "active",
        "_left_deltas",
        "_right_deltas",
        "_lo",
        "_hi",
    )

    def __init__(
        self,
        ty: int,
        tx0: int,
        tx1: int,
        ts: int,
        left_wall: bool = False,
        right_wall: bool = False,
    ) -> None:
        self.ty = ty
        self.tx0 = tx0
        self.tx1 = tx1
        self.ts = ts
        self.x0 = tx0 * ts
        self.x1 = (tx1 + 1) * ts
        self.n = (tx1 - tx0 + 1) * ts // WAVE_STEP + 1
        self.heights: list[float] = [0.0] * self.n
        self.vels: list[float] = [0.0] * self.n
        self._left_deltas: list[float] = [0.0] * self.n
        self._right_deltas: list[float] = [0.0] * self.n
        self._lo = self.n
        self._hi = -1
        self.left_wall = left_wall
        self.right_wall = right_wall
        self.active = False

    def splash(self, world_x: float, strength: float) -> None:
        """Inject a smooth 3-column velocity impulse at `world_x`."""
        if not strength:
            return
        n = self.n
        idx = max(0, min(n - 1, round((world_x - self.x0) / WAVE_STEP)))
        lo = idx - 1 if idx > 0 else 0
        hi = idx + 1 if idx + 1 < n else n - 1
        for off, weight in ((-1, 0.55), (0, 1.0), (1, 0.55)):
            j = idx + off
            if 0 <= j < n:
                v = self.vels[j] + strength * weight
                self.vels[j] = max(-WAVE_MAX_VEL, min(WAVE_MAX_VEL, v))
        if lo < self._lo:
            self._lo = lo
        if hi > self._hi:
            self._hi = hi
        self.active = True

    def wake(self, world_x: float, strength: float) -> None:
        """Inject a subtle continuous ripple for skimming/wading along the surface."""
        if not strength:
            return
        n = self.n
        idx = max(0, min(n - 1, round((world_x - self.x0) / WAVE_STEP)))
        lo = idx - 1 if idx > 0 else 0
        hi = idx + 1 if idx + 1 < n else n - 1
        for off, weight in ((-1, 0.4), (0, 1.0), (1, 0.4)):
            j = idx + off
            if 0 <= j < n:
                v = self.vels[j] + strength * weight
                self.vels[j] = max(-WAVE_MAX_VEL, min(WAVE_MAX_VEL, v))
        if lo < self._lo:
            self._lo = lo
        if hi > self._hi:
            self._hi = hi
        self.active = True

    def step(self) -> None:
        """Advance spring columns by one frame; sleeps automatically when calm."""
        if not self.active:
            return
        heights = self.heights
        vels = self.vels
        n = self.n
        tension = WAVE_TENSION
        damping = WAVE_DAMPING
        max_h = WAVE_MAX_HEIGHT
        max_v = WAVE_MAX_VEL

        # Spread can advance by at most WAVE_SPREAD_PASSES columns per frame
        lo = self._lo - WAVE_SPREAD_PASSES
        if lo < 0:
            lo = 0
        hi = self._hi + WAVE_SPREAD_PASSES
        if hi >= n:
            hi = n - 1
        if lo > hi:
            self.active = False
            self._lo = n
            self._hi = -1
            return

        for i in range(lo, hi + 1):
            hi_i = heights[i]
            vi_i = vels[i]
            v = vi_i + (-tension * hi_i - damping * vi_i)
            h = hi_i + v
            if h > max_h:
                h = max_h
                if v > 0.0:
                    v *= 0.5
            elif h < -max_h:
                h = -max_h
                if v < 0.0:
                    v *= 0.5
            heights[i] = h
            vels[i] = v

        if hi > lo:
            left_deltas = self._left_deltas
            right_deltas = self._right_deltas
            spread = WAVE_SPREAD
            for _ in range(WAVE_SPREAD_PASSES):
                for i in range(lo, hi + 1):
                    hi_val = heights[i]
                    if i > lo:
                        dl = spread * (hi_val - heights[i - 1])
                        left_deltas[i] = dl
                        vels[i - 1] += dl
                    if i < hi:
                        dr = spread * (hi_val - heights[i + 1])
                        right_deltas[i] = dr
                        vels[i + 1] += dr
                for i in range(lo, hi + 1):
                    if i > lo:
                        heights[i - 1] += left_deltas[i]
                    if i < hi:
                        heights[i + 1] += right_deltas[i]

        # Endpoint boundary damping: pin/damp where a run meets solid rock or a calm edge
        if lo == 0:
            left_damp = 0.65 if self.left_wall else 0.78
            heights[0] *= left_damp
            vels[0] *= left_damp
        if n > 1 and hi == n - 1:
            right_damp = 0.65 if self.right_wall else 0.78
            heights[n - 1] *= right_damp
            vels[n - 1] *= right_damp

        peak = 0.0
        new_lo = n
        new_hi = -1
        for i in range(lo, hi + 1):
            h = heights[i]
            if h > max_h:
                h = max_h
                heights[i] = h
            elif h < -max_h:
                h = -max_h
                heights[i] = h
            v = vels[i]
            if v > max_v:
                v = max_v
                vels[i] = v
            elif v < -max_v:
                v = -max_v
                vels[i] = v
            ah = h if h >= 0.0 else -h
            if ah > peak:
                peak = ah
            av = v if v >= 0.0 else -v
            if av > peak:
                peak = av
            if ah > 1e-6 or av > 1e-6:
                if new_lo == n:
                    new_lo = i
                new_hi = i

        if peak < WAVE_CALM_EPS:
            for i in range(lo, hi + 1):
                heights[i] = 0.0
                vels[i] = 0.0
            self.active = False
            self._lo = n
            self._hi = -1
        else:
            # Zero out tiny sub-1e-6 tails so active window shrinks cleanly
            for i in range(lo, min(new_lo, hi + 1)):
                heights[i] = 0.0
                vels[i] = 0.0
            for i in range(max(lo, new_hi + 1), hi + 1):
                heights[i] = 0.0
                vels[i] = 0.0
            self._lo = new_lo
            self._hi = new_hi


class WaterSurfaceWaves:
    """Manages 1D spring wave runs for every open-air water crest in a level."""

    def __init__(self, rows: dict, is_solid, tile_size: int = 16) -> None:
        self.ts = tile_size
        self.runs: list[_WaveRun] = []
        self.by_row: dict[int, list[_WaveRun]] = {}
        self.by_key: dict[tuple[int, int, int], _WaveRun] = {}
        for ty, row_runs in rows.items():
            for tx0, tx1, crest in row_runs:
                if not crest:
                    continue
                run = _WaveRun(
                    ty,
                    tx0,
                    tx1,
                    tile_size,
                    left_wall=is_solid(tx0 - 1, ty),
                    right_wall=is_solid(tx1 + 1, ty),
                )
                self.runs.append(run)
                self.by_row.setdefault(ty, []).append(run)
                self.by_key[(ty, tx0, tx1)] = run

    @property
    def active(self) -> bool:
        return any(r.active for r in self.runs)

    def find_run(
        self,
        world_x: float,
        world_y: float,
        prev_y: float | None = None,
        max_y_dist: float | None = None,
    ) -> _WaveRun | None:
        """Return the nearest open-air crest run horizontally matching `world_x`
        within vertical proximity of `world_y` (preferring a row crossed from `prev_y`)."""
        if not self.runs:
            return None
        ts = self.ts
        limit = float(ts * 3) if max_y_dist is None else max_y_dist
        lo_y = min(world_y, prev_y) if prev_y is not None else world_y
        hi_y = max(world_y, prev_y) if prev_y is not None else world_y
        best_crossed: tuple[float, _WaveRun] | None = None
        best_near: tuple[float, _WaveRun] | None = None
        for run in self.runs:
            if not (run.x0 - 4 <= world_x <= run.x1 + 4):
                continue
            sy = float(run.ty * ts)
            # Prefer a crest row directly crossed between prev_y and world_y
            if prev_y is not None and lo_y - 2.0 <= sy <= hi_y + 2.0:
                dist = abs(world_y - sy)
                if best_crossed is None or dist < best_crossed[0]:
                    best_crossed = (dist, run)
                continue
            dist = min(abs(world_y - sy), abs(prev_y - sy)) if prev_y is not None else abs(world_y - sy)
            if dist <= limit:
                # Slight penalty if outside exact horizontal bounds
                edge_pen = 0.0 if run.x0 <= world_x <= run.x1 else 6.0
                score = dist + edge_pen
                if best_near is None or score < best_near[0]:
                    best_near = (score, run)
        if best_crossed is not None:
            return best_crossed[1]
        return best_near[1] if best_near is not None else None

    def overlapping_runs(self, world_x: float, top_y: float, bot_y: float) -> list[_WaveRun]:
        """Return crest runs whose surface tile row overlaps `[top_y, bot_y]` at `world_x`."""
        ts = self.ts
        out: list[_WaveRun] = []
        ty0 = int(top_y // ts)
        ty1 = int(bot_y // ts)
        for ty in range(ty0, ty1 + 1):
            for run in self.by_row.get(ty, ()):
                if run.x0 <= world_x <= run.x1 and bot_y >= ty * ts - 2.0 and top_y <= (ty + 1) * ts + 2.0:
                    out.append(run)
        return out

    def step(self) -> None:
        for run in self.runs:
            if run.active:
                run.step()


def _wave_cap(k: int, phase: int, high: bool) -> pygame.Surface:
    """One column of a moving wave's crest at `k` pixels per game pixel: foam, then lighter and deeper water."""
    cap = pygame.Surface((WAVE_STEP * k, CREST_H * k), pygame.SRCALPHA)
    foam, mid = (1.5, 2.6) if high else (0.9, 1.9)
    for x in range(WAVE_STEP * k):
        roll = math.sin(((x + 0.5) / k + phase) * math.tau / WAVE_STEP)
        for y in range(CREST_H * k):
            down = (y + 0.5) / k
            if down < foam + 0.6 * roll or y == 0:
                color = CREST_FOAM_COLOR + (240,)
            elif down < mid + 0.6 * roll:
                color = CREST_MID_COLOR + (224,)
            elif down < mid + 1.3 + 0.6 * roll:
                color = CREST_LOW_COLOR + (180,)
            else:
                continue
            cap.set_at((x, y), color)
    return cap


def _build_wave_caps() -> tuple[list[pygame.Surface], list[pygame.Surface]]:
    """4 animated phases of displaced wave crest columns (normal and whitecap peak)."""
    return (
        [hd.painted(_wave_cap, phase, False) for phase in range(4)],
        [hd.painted(_wave_cap, phase, True) for phase in range(4)],
    )


def _build_drop_sprites() -> dict[tuple[int, int, int], pygame.Surface]:
    """Pre-bake tiny pixel-art droplet/foam sprites across color, shape, and fade levels."""
    sprites: dict[tuple[int, int, int], pygame.Surface] = {}
    for color_idx, color in enumerate(DROP_COLORS):
        for shape_idx, (w, h) in enumerate(DROP_SHAPES):
            for level in range(1, DROP_ALPHA_LEVELS + 1):
                alpha = round(240 * level / DROP_ALPHA_LEVELS)
                img = pygame.Surface((w, h), pygame.SRCALPHA)
                img.fill(color + (alpha,))
                if w == 2 and h == 2:
                    # Subtle bright foam glint on top-left pixel of 2x2 droplets
                    img.set_at((0, 0), CREST_FOAM_COLOR + (min(255, alpha + 15),))
                sprites[(color_idx, shape_idx, level)] = img
    return sprites


_DEEP_EXTRA_H = 400
_BUILD_CACHE: dict[tuple, tuple] = {}
_BUILD_CACHE_MAX = 8
_RECT_BAND = 16  # tile rows per vertical spatial band for calm water rects


class WaterRenderer:
    """Draws one level's water. Built once per map, cheap per frame: calm
    water runs are merged into maximal vertical rectangles per band and
    current lanes pre-resolve their sprites and border dimming."""

    def __init__(self, water: dict, assets, solid_type, tile_size: int = 16, *, solid_tiles=None) -> None:
        self.ts = tile_size
        self.assets = assets
        self.water = water

        def live_is_solid(tx, ty):
            return solid_type(tx, ty) is not None

        if solid_tiles is not None:

            def is_solid(tx, ty):
                return (tx, ty) in solid_tiles

            def fast_solid_type(tx, ty):
                t = solid_tiles.get((tx, ty))
                return t["type"] if t is not None else None

            open_water = [t for t in water if t not in solid_tiles]
        else:
            is_solid = live_is_solid
            fast_solid_type = solid_type
            open_water = [t for t in water if not is_solid(*t)]

        # Keep live lookup for post-init runtime checks so cache rebuilds never go stale.
        self._is_solid = live_is_solid

        # Water ends at solid tiles: solid cells kept inside map water runs are
        # skipped so water never draws behind, over, or with crests on rock.
        open_set = set(open_water)
        self._open_set = open_set
        self.top = min((ty for _, ty in open_water), default=0)

        # ty -> [[tx0, tx1, crest], ...]
        self.rows: dict = {}
        for tx, ty in sorted(open_water, key=lambda t: (t[1], t[0])):
            # The crest shows only where the water meets open air, not a ceiling
            above = (tx, ty - 1)
            crest = above not in water and (
                above not in solid_tiles if solid_tiles is not None else not is_solid(tx, ty - 1)
            )
            runs = self.rows.setdefault(ty, [])
            if runs and runs[-1][1] == tx - 1 and runs[-1][2] == crest:
                runs[-1][1] = tx
            else:
                runs.append([tx, tx, crest])

        # Merge vertically contiguous non-crest runs with identical (a0, b0) within
        # 16-row bands so calm water draws in ~8-15 rectangle blits/fills instead of
        # 70-90 individual row blits.
        self._crest_rows: dict[int, list[tuple[int, int]]] = {}
        self._calm_bands: dict[int, list[tuple[int, int, int, int]]] = {}
        active_by_band: dict[int, dict[tuple[int, int], list[int]]] = {}
        for ty in sorted(self.rows):
            band = ty // _RECT_BAND
            band_rects = self._calm_bands.setdefault(band, [])
            active = active_by_band.setdefault(band, {})
            cur_calm: set[tuple[int, int]] = set()
            for a0, b0, crest in self.rows[ty]:
                if crest:
                    self._crest_rows.setdefault(ty, []).append((a0, b0))
                else:
                    cur_calm.add((a0, b0))
            for span in list(active):
                if span not in cur_calm:
                    r = active.pop(span)
                    band_rects.append((r[0], r[1], span[0], span[1]))
            for span in cur_calm:
                prev = active.get(span)
                if prev is not None and prev[1] == ty - 1:
                    prev[1] = ty
                else:
                    if prev is not None:
                        band_rects.append((prev[0], prev[1], span[0], span[1]))
                    active[span] = [ty, ty]
        for band, active in active_by_band.items():
            band_rects = self._calm_bands[band]
            for span, r in active.items():
                band_rects.append((r[0], r[1], span[0], span[1]))

        # 2x2 sea patches behind rounded outer corners of submerged solid tiles
        # (autotiles 0/2/4/6 leave 3 transparent corner pixels), drawn only in
        # render_back when both sides of that corner hold open water.
        self._corners: dict = {}
        adj_solid: set = set()
        if solid_tiles is not None:
            for tx, ty in open_water:
                for n in ((tx - 1, ty), (tx + 1, ty), (tx, ty - 1), (tx, ty + 1)):
                    if n not in open_set and n in solid_tiles:
                        adj_solid.add(n)
        else:
            for tx, ty in open_water:
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    n = (tx + dx, ty + dy)
                    if n not in open_set and is_solid(*n):
                        adj_solid.add(n)
        for tx, ty in sorted(adj_solid, key=lambda t: (t[1], t[0])):
            for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                if (tx + dx, ty) in open_set and (tx, ty + dy) in open_set:
                    cx = 0 if dx < 0 else tile_size - 2
                    cy = 0 if dy < 0 else tile_size - 2
                    self._corners.setdefault(ty, []).append((tx, cx, cy))
        banks = Counter(solid_type(*n) for n in sorted(adj_solid))
        self.tint = TINTS.get(banks.most_common(1)[0][0], SEA) if banks else SEA
        self._deep_back_rgba = self.tint.deep + (BACK_ALPHA[1],)
        self._deep_body_rgba = self.tint.body + (DEEP_ALPHA,)
        self.lanes_h, self.lanes_v = current_lanes(water, is_solid, tile_size)
        self._baked_h: dict[int, list] = {}
        self._baked_v: dict[int, list] = {}
        self._lanes_baked = False
        rng = random.Random(11)
        self.pockets = [
            Pocket(r, water, fast_solid_type, assets, tile_size, rng)
            for r in find_pockets(water, fast_solid_type, solid_tiles=solid_tiles)
        ]
        self.waves = WaterSurfaceWaves(self.rows, live_is_solid, tile_size)
        self._drops: list[_SplashDrop] = []
        self._tracked: dict[int, tuple[float, float, bool]] = {}
        self._rng = random.Random(73)
        self._width = 0
        self._back = pygame.Surface((0, 0))
        self._body = pygame.Surface((0, 0))
        self._crest: list = []
        self._wave_caps_normal: list[pygame.Surface] = []
        self._wave_caps_peak: list[pygame.Surface] = []
        self._drop_sprites: dict[tuple[int, int, int], pygame.Surface] = {}
        self._streaks: dict = {}
        self._bubbles: dict = {}

    def _build(self, width: int) -> None:
        """Gradients one screen wide (runs blit a part of them), crest frames and streaks."""
        ts = self.ts
        w = (width // ts + 2) * ts
        crest_frames = self.assets["water/surface"]
        bubble_frames = self.assets["particle/bubble"].images[:4]
        tint = self.tint
        cache_key = (w, ts, tint, tuple(id(f) for f in crest_frames), tuple(id(f) for f in bubble_frames))
        cached = _BUILD_CACHE.get(cache_key)
        if cached is None:
            grad_h = GRADIENT_ROWS * ts
            total_h = grad_h + _DEEP_EXTRA_H
            back = hd.plain(pygame.Surface((w, total_h), pygame.SRCALPHA))
            body = hd.plain(pygame.Surface((w, total_h), pygame.SRCALPHA))
            for y in range(grad_h):
                t = depth_shade(y, ts)
                back.fill(_mix(tint.shallow, tint.deep, t) + _mix(BACK_ALPHA[:1], BACK_ALPHA[1:], t), (0, y, w, 1))
                body.fill(tint.body + (round(SHALLOW_ALPHA + (DEEP_ALPHA - SHALLOW_ALPHA) * t),), (0, y, w, 1))
            back.fill(self._deep_back_rgba, (0, grad_h, w, _DEEP_EXTRA_H))
            body.fill(self._deep_body_rgba, (0, grad_h, w, _DEEP_EXTRA_H))
            crest = [_cast(_tiled(frame, w, SURFACE_ALPHA), tint) for frame in crest_frames]
            wave_caps_normal, wave_caps_peak = ([_cast(cap, tint) for cap in caps] for caps in _build_wave_caps())
            drop_sprites = {key: _cast(img, tint) for key, img in _build_drop_sprites().items()}
            streaks = {
                (flow, length, level): _cast(_streak(length, level, flow), tint)
                for flow in (RIGHT, LEFT, UP, DOWN)
                for length in range(STREAK_LEN[0], STREAK_LEN[1] + 1)
                for level in range(1, FADE_LEVELS + 1)
            }
            bubbles = {
                (size, level): _translucent(img, BUBBLE_ALPHA * level // FADE_LEVELS)
                for size, img in enumerate(bubble_frames)
                for level in range(1, FADE_LEVELS + 1)
            }
            cached = (back, body, crest, wave_caps_normal, wave_caps_peak, drop_sprites, streaks, bubbles)
            if len(_BUILD_CACHE) >= _BUILD_CACHE_MAX:
                _BUILD_CACHE.clear()
            _BUILD_CACHE[cache_key] = cached
        (
            self._back,
            self._body,
            self._crest,
            self._wave_caps_normal,
            self._wave_caps_peak,
            self._drop_sprites,
            self._streaks,
            self._bubbles,
        ) = cached
        self._width = width
        if not self._lanes_baked:
            self._bake_lanes()

    def _bake_lanes(self) -> None:
        """Pre-resolve sprites and border-dimming tables for all current lanes."""
        ts = self.ts
        water_get = self.water.get
        streaks = self._streaks
        bubbles = self._bubbles
        fade_levels = FADE_LEVELS
        fade_px = FADE_PX

        def bake_dict(lanes: dict, horizontal: bool) -> dict[int, list]:
            out: dict[int, list] = {}
            for fixed, lane_list in lanes.items():
                baked = []
                for across, a, b, flow, speed, gap, phase, length, k in lane_list:
                    forward = flow == RIGHT or flow == DOWN
                    span = b - a
                    half_len = length // 2
                    is_border = k != 1
                    bubble = (not horizontal) and flow == UP and is_border
                    if bubble:
                        size = (length + k) % 4
                        raw_imgs = tuple(None if lv == 0 else bubbles[(size, lv)] for lv in range(fade_levels + 1))
                    else:
                        raw_imgs = tuple(
                            None if lv == 0 else streaks[(flow, length, lv)] for lv in range(fade_levels + 1)
                        )
                    dim_imgs = tuple(None if (lv // 2) == 0 else raw_imgs[lv // 2] for lv in range(fade_levels + 1))

                    a_tile = a // ts
                    b_tile = b // ts
                    dim_flags: bytes | None = None
                    if not is_border:
                        imgs = raw_imgs
                        dim_tbl = None
                        border_mode = 0  # never dimmed
                    else:
                        neighbor_fixed = fixed + (-1 if k == 0 else 1)
                        if horizontal:
                            flags = bytes(
                                0 if water_get((t, neighbor_fixed)) == flow else 1 for t in range(a_tile, b_tile)
                            )
                        else:
                            flags = bytes(
                                0 if water_get((neighbor_fixed, t)) == flow else 1 for t in range(a_tile, b_tile)
                            )
                        if not any(flags):
                            imgs = raw_imgs
                            dim_tbl = None
                            border_mode = 0  # neighbor matches everywhere
                        elif all(flags):
                            imgs = dim_imgs
                            dim_tbl = None
                            border_mode = 1  # neighbor differs everywhere (pre-folded into imgs)
                        else:
                            imgs = raw_imgs
                            dim_tbl = dim_imgs
                            dim_flags = flags
                            border_mode = 2  # mixed border

                    full_img = imgs[fade_levels]
                    s_inner_lo = length + fade_px
                    s_inner_hi = span - fade_px
                    baked.append(
                        (
                            across,
                            a,
                            b,
                            forward,
                            speed,
                            gap,
                            phase,
                            length,
                            span,
                            half_len,
                            bubble,
                            border_mode,
                            imgs,
                            dim_tbl,
                            dim_flags,
                            a_tile,
                            full_img,
                            s_inner_lo,
                            s_inner_hi,
                        )
                    )
                out[fixed] = baked
            return out

        self._baked_h = bake_dict(self.lanes_h, True) if self.lanes_h else {}
        self._baked_v = bake_dict(self.lanes_v, False) if self.lanes_v else {}
        self._lanes_baked = True

    def disturb(self, world_x: float, world_y: float, strength: float, spawn_drops: bool = True) -> bool:
        """Directly disturb the nearest open-air water surface crest at `(world_x, world_y)`.

        Positive `strength` injects a downward impact velocity; negative `strength`
        injects an upward ripple. Purely visual (uses private RNG, never `RNGService`).
        """
        run = self.waves.find_run(world_x, world_y)
        if run is None:
            return False
        self._splash_run(run, world_x, strength, entry=strength >= 0.0, spawn_drops=spawn_drops)
        return True

    def _splash_run(
        self,
        run: _WaveRun,
        world_x: float,
        strength: float,
        entry: bool = True,
        spawn_drops: bool = True,
        is_proj: bool = False,
    ) -> None:
        clamped_x = max(float(run.x0 + 1), min(float(run.x1 - 1), world_x))
        run.splash(clamped_x, strength)
        if spawn_drops and abs(strength) > 0.05:
            self._spawn_drops(run, clamped_x, strength, entry=entry, is_proj=is_proj)

    def _spawn_drops(
        self,
        run: _WaveRun,
        world_x: float,
        strength: float,
        entry: bool = True,
        is_proj: bool = False,
    ) -> None:
        rng = self._rng
        mag = abs(strength)
        surface_y = float(run.ty * self.ts)
        if is_proj:
            count = max(6, min(9, round(5 + mag * 1.8)))
        else:
            count = max(6, min(14, round(5 + mag * 2.3)))
        spread = (0.7 + 0.32 * mag) * (1.0 if entry else 0.85)
        lift = (0.75 + 0.38 * mag) * (1.0 if entry else 0.78)
        lo_x, hi_x = float(run.x0 + 1), float(run.x1 - 1)
        drops = self._drops
        for _ in range(count):
            dx = rng.uniform(-4.0, 4.0)
            x = max(lo_x, min(hi_x, world_x + dx))
            y = surface_y - rng.uniform(0.5, 2.5)
            vx = rng.uniform(-1.55, 1.55) * spread
            vy = -rng.uniform(1.05, 2.55) * lift
            life = rng.randint(14, 26)
            roll = rng.random()
            if roll < 0.4:
                color_idx = 0
                shape_idx = 0 if rng.random() < 0.65 else 1
            elif roll < 0.75:
                color_idx = 1
                shape_idx = 1 if rng.random() < 0.6 else 0
            else:
                color_idx = 2
                shape_idx = 2 if rng.random() < 0.55 else 1
            drops.append(_SplashDrop(x, y, vx, vy, surface_y, life, color_idx, shape_idx))
        if len(drops) > DROP_MAX_ACTIVE:
            del drops[: len(drops) - DROP_MAX_ACTIVE]

    def _spawn_spray_drop(self, run: _WaveRun, world_x: float, entity_dx: float) -> None:
        rng = self._rng
        surface_y = float(run.ty * self.ts)
        x = max(float(run.x0 + 1), min(float(run.x1 - 1), world_x + rng.uniform(-2.0, 2.0)))
        y = surface_y - rng.uniform(0.5, 1.5)
        vx = -math.copysign(rng.uniform(0.25, 0.9), entity_dx) + rng.uniform(-0.25, 0.25)
        vy = -rng.uniform(0.75, 1.45)
        life = rng.randint(10, 17)
        color_idx = 0 if rng.random() < 0.6 else 1
        self._drops.append(_SplashDrop(x, y, vx, vy, surface_y, life, color_idx, 0))
        if len(self._drops) > DROP_MAX_ACTIVE:
            del self._drops[: len(self._drops) - DROP_MAX_ACTIVE]

    def _iter_tracked_entities(self, game):
        """Yield `(eid, cx, cy, top_y, bot_y, vx, vy, is_proj)` for players, enemies, and projectiles."""
        for player in getattr(game, "players", ()) or ():
            if not getattr(player, "alive", True) or getattr(player, "lives", 1) <= 0:
                continue
            pos = getattr(player, "pos", None)
            if pos is None:
                continue
            size = getattr(player, "size", (8, 15))
            vel = getattr(player, "velocity", (0.0, 0.0))
            x, y = float(pos[0]), float(pos[1])
            w, h = float(size[0]), float(size[1])
            yield id(player), x + w * 0.5, y + h * 0.5, y, y + h, float(vel[0]), float(vel[1]), False

        for enemy in getattr(game, "enemies", ()) or ():
            if not getattr(enemy, "alive", True):
                continue
            pos = getattr(enemy, "pos", None)
            if pos is None:
                continue
            size = getattr(enemy, "size", (8, 15))
            vel = getattr(enemy, "velocity", (0.0, 0.0))
            x, y = float(pos[0]), float(pos[1])
            w, h = float(size[0]), float(size[1])
            yield id(enemy), x + w * 0.5, y + h * 0.5, y, y + h, float(vel[0]), float(vel[1]), False

        proj_sys = getattr(game, "projectiles", None)
        if proj_sys is not None:
            projs = getattr(proj_sys, "projectiles", None)
            if projs is None:
                projs = getattr(proj_sys, "_projectiles", None)
            if projs is None:
                try:
                    projs = tuple(proj_sys)
                except TypeError:
                    projs = ()
            for proj in projs or ():
                if isinstance(proj, dict):
                    pos = proj.get("pos")
                    vel = proj.get("vel", (0.0, 0.0))
                else:
                    pos = getattr(proj, "pos", None)
                    vel = getattr(proj, "velocity", getattr(proj, "vel", (0.0, 0.0)))
                if pos is None:
                    continue
                x, y = float(pos[0]), float(pos[1])
                yield id(proj), x, y, y - 2.0, y + 2.0, float(vel[0]), float(vel[1]), True

    def _update_drops(self) -> None:
        if not self._drops:
            return
        ts = self.ts
        is_solid = self._is_solid
        alive: list[_SplashDrop] = []
        for d in self._drops:
            d.x += d.vx
            d.y += d.vy
            d.vy += DROP_GRAVITY
            d.vx *= 0.985
            d.life -= 1
            if d.life <= 0:
                continue
            if d.vy > 0.0 and d.y >= d.surface_y + 1.5:
                continue
            if is_solid(int(d.x // ts), int(d.y // ts)):
                continue
            alive.append(d)
        self._drops = alive

    def update(self, game=None) -> None:
        """Track entity water entries/exits/wakes and advance surface wave & splash visuals.

        Purely visual: never mutates entity physics or calls `RNGService`.
        """
        if game is not None and self.waves.runs:
            ts = self.ts
            open_set = self._open_set
            tracked = self._tracked
            new_tracked: dict[int, tuple[float, float, bool]] = {}
            for eid, cx, cy, top_y, bot_y, vx, vy, is_proj in self._iter_tracked_entities(game):
                in_water = (int(cx // ts), int(cy // ts)) in open_set
                prev = tracked.get(eid)
                new_tracked[eid] = (cx, cy, in_water)
                if prev is None:
                    continue
                prev_x, prev_y, was_in_water = prev
                dx = cx - prev_x
                dy = cy - prev_y
                if not was_in_water and in_water:
                    speed = max(abs(vy), abs(dy))
                    if is_proj:
                        speed = max(speed, abs(vx) * 0.4, abs(dx) * 0.4)
                        strength = min(2.2, max(0.7, 0.5 + speed * 0.28))
                    else:
                        strength = min(4.2, max(1.1, 0.8 + speed * 0.55))
                    run = self.waves.find_run(cx, cy, prev_y=prev_y)
                    if run is not None:
                        self._splash_run(run, cx, strength, entry=True, spawn_drops=True, is_proj=is_proj)
                elif was_in_water and not in_water:
                    speed = max(abs(vy), abs(dy))
                    if is_proj:
                        speed = max(speed, abs(vx) * 0.4, abs(dx) * 0.4)
                        strength = -min(1.5, max(0.45, 0.35 + speed * 0.2))
                    else:
                        strength = -min(2.6, max(0.7, 0.5 + speed * 0.36))
                    run = self.waves.find_run(cx, (cy + prev_y) * 0.5, prev_y=prev_y)
                    if run is not None:
                        self._splash_run(run, cx, strength, entry=False, spawn_drops=True, is_proj=is_proj)
                elif abs(dx) > 0.6:
                    for run in self.waves.overlapping_runs(cx, top_y, bot_y):
                        wake_x = max(float(run.x0), min(float(run.x1), cx - math.copysign(3.0, dx)))
                        wake_strength = min(0.95, 0.14 + abs(dx) * 0.14)
                        if is_proj:
                            wake_strength *= 0.55
                        run.wake(wake_x, wake_strength)
                        if not is_proj and self._rng.random() < min(0.32, abs(dx) * 0.08):
                            self._spawn_spray_drop(run, wake_x, dx)
            self._tracked = new_tracked

        self.waves.step()
        self._update_drops()

    def _visible(self, surf: pygame.Surface, offset):
        """Rows on screen with their runs, and the first and last tile column on screen."""
        ts = self.ts
        width, height = surf.get_size()
        if width != self._width:
            self._build(width)
        ox, oy = offset
        rows = [(ty, self.rows[ty]) for ty in range(oy // ts, (oy + height) // ts + 1) if ty in self.rows]
        return rows, ox // ts, (ox + width) // ts

    def _gradient_y(self, ty: int) -> int:
        return min((ty - self.top) * self.ts, (GRADIENT_ROWS - 1) * self.ts)

    def _render_back_wave(
        self,
        surf: pygame.Surface,
        wave: _WaveRun,
        a: int,
        b: int,
        ox: int,
        py: int,
        gy: int,
    ) -> None:
        ts = self.ts
        blit = surf.blit
        back = self._back
        heights = wave.heights
        is_solid = self._is_solid
        ty_above = wave.ty - 1
        max_h = min(int(WAVE_MAX_HEIGHT), max(0, ts - 1))
        end_x = (b + 1) * ts
        k0 = max(0, (a * ts - wave.x0) // WAVE_STEP)
        k1 = min(wave.n - 1, (end_x - wave.x0 + WAVE_STEP - 1) // WAVE_STEP)
        span_sx = 0
        span_w = 0
        span_dh = 0
        last_tx = None
        last_blocked = False
        for k in range(k0, k1):
            wx = wave.x0 + k * WAVE_STEP
            cw = min(WAVE_STEP, end_x - wx)
            if cw <= 0:
                continue
            dh = round(0.5 * (heights[k] + heights[k + 1]))
            if dh < 0:
                tx = wx // ts
                if tx != last_tx:
                    last_tx = tx
                    last_blocked = is_solid(tx, ty_above)
                dh = -min(max_h, -dh) if not last_blocked else 0
            elif dh > max_h:
                dh = max_h
            sx = wx - ox
            if span_w and dh == span_dh and sx == span_sx + span_w:
                span_w += cw
            else:
                if span_w:
                    self._blit_back_span(blit, back, span_sx, py, gy, span_w, ts, span_dh)
                span_sx, span_w, span_dh = sx, cw, dh
        if span_w:
            self._blit_back_span(blit, back, span_sx, py, gy, span_w, ts, span_dh)

    @staticmethod
    def _blit_back_span(blit, src: pygame.Surface, sx: int, py: int, gy: int, w: int, ts: int, dh: int) -> None:
        if dh < 0:
            rise = -dh
            blit(src, (sx, py - rise), (0, gy, w, rise))
            blit(src, (sx, py), (0, gy, w, ts))
        elif dh > 0:
            blit(src, (sx, py + dh), (0, gy + dh, w, ts - dh))
        else:
            blit(src, (sx, py), (0, gy, w, ts))

    def render_back(self, surf: pygame.Surface, offset, tick: int = 0) -> None:
        """The sea behind the level, in place of the sky, and the air pockets' back walls."""
        ts, (ox, oy) = self.ts, offset
        width, height = surf.get_size()
        if width != self._width:
            self._build(width)
        size = (width, height)
        for pocket in self.pockets:
            if pocket.on_screen(offset, size):
                pocket.render_back(surf, offset, tick)
        x0, x1 = ox // ts, (ox + width) // ts
        y0_vis, y1_vis = oy // ts, (oy + height) // ts
        blit = surf.blit
        fill = surf.fill
        back = self._back
        top_row = self.top
        deep_ty = top_row + GRADIENT_ROWS - 1
        deep_rgba = self._deep_back_rgba
        calm_bands = self._calm_bands
        for band in range(y0_vis // _RECT_BAND, y1_vis // _RECT_BAND + 1):
            rects = calm_bands.get(band)
            if not rects:
                continue
            for ry0, ry1, a0, b0 in rects:
                if ry1 < y0_vis or ry0 > y1_vis or b0 < x0 or a0 > x1:
                    continue
                a = a0 if a0 > x0 else x0
                b = b0 if b0 < x1 else x1
                y_lo = ry0 if ry0 > y0_vis else y0_vis
                y_hi = ry1 if ry1 < y1_vis else y1_vis
                px = a * ts - ox
                w = (b - a + 1) * ts
                if y_lo >= deep_ty:
                    fill(deep_rgba, (px, y_lo * ts - oy, w, (y_hi - y_lo + 1) * ts))
                elif y_hi < deep_ty:
                    blit(back, (px, y_lo * ts - oy), (0, (y_lo - top_row) * ts, w, (y_hi - y_lo + 1) * ts))
                else:
                    grad_h = (deep_ty - y_lo) * ts
                    blit(back, (px, y_lo * ts - oy), (0, (y_lo - top_row) * ts, w, grad_h))
                    fill(deep_rgba, (px, deep_ty * ts - oy, w, (y_hi - deep_ty + 1) * ts))
        crest_rows = self._crest_rows
        if crest_rows:
            wave_by_key = self.waves.by_key
            for ty in range(y0_vis, y1_vis + 1):
                cruns = crest_rows.get(ty)
                if not cruns:
                    continue
                py = ty * ts - oy
                gy = self._gradient_y(ty)
                for a0, b0 in cruns:
                    if b0 >= x0 and a0 <= x1:
                        a = a0 if a0 > x0 else x0
                        b = b0 if b0 < x1 else x1
                        wave = wave_by_key.get((ty, a0, b0))
                        if wave is not None and wave.active:
                            self._render_back_wave(surf, wave, a, b, ox, py, gy)
                        elif ty >= deep_ty:
                            fill(deep_rgba, (a * ts - ox, py, (b - a + 1) * ts, ts))
                        else:
                            blit(back, (a * ts - ox, py), (0, gy, (b - a + 1) * ts, ts))
        if self._corners:
            for ty in range(y0_vis, y1_vis + 1):
                corners = self._corners.get(ty)
                if not corners:
                    continue
                py = ty * ts - oy
                if ty >= deep_ty:
                    for tx, cx, cy in corners:
                        if x0 <= tx <= x1:
                            fill(deep_rgba, (tx * ts + cx - ox, py + cy, 2, 2))
                else:
                    gy = (ty - top_row) * ts
                    for tx, cx, cy in corners:
                        if x0 <= tx <= x1:
                            blit(back, (tx * ts + cx - ox, py + cy), (0, gy + cy, 2, 2))

    def render_rock(self, surf: pygame.Surface, offset) -> None:
        """The air pockets' rounded rock, drawn with the tiles (so it gets their outline)."""
        for pocket in self.pockets:
            if pocket.on_screen(offset, surf.get_size()):
                pocket.render_rock(surf, offset)

    def _render_front_wave(
        self,
        surf: pygame.Surface,
        wave: _WaveRun,
        a: int,
        b: int,
        ox: int,
        py: int,
        gy: int,
        crest: pygame.Surface,
        frame_idx: int,
    ) -> None:
        ts = self.ts
        blit = surf.blit
        body = self._body
        heights = wave.heights
        vels = wave.vels
        is_solid = self._is_solid
        ty_above = wave.ty - 1
        max_rise = min(int(WAVE_MAX_HEIGHT), max(0, ts - 1))
        max_dip = min(int(WAVE_MAX_HEIGHT), max(0, ts - CREST_H))
        end_x = (b + 1) * ts
        k0 = max(0, (a * ts - wave.x0) // WAVE_STEP)
        k1 = min(wave.n - 1, (end_x - wave.x0 + WAVE_STEP - 1) // WAVE_STEP)
        caps_normal = self._wave_caps_normal
        caps_peak = self._wave_caps_peak

        span_sx = 0
        span_w = 0
        span_dh = 0
        last_tx = None
        last_blocked = False
        crest_blits: list[tuple[pygame.Surface, tuple[int, int]]] = []
        for k in range(k0, k1):
            wx = wave.x0 + k * WAVE_STEP
            cw = min(WAVE_STEP, end_x - wx)
            if cw <= 0:
                continue
            h_val = 0.5 * (heights[k] + heights[k + 1])
            v_val = 0.5 * (vels[k] + vels[k + 1])
            dh = round(h_val)
            if dh < 0:
                tx = wx // ts
                if tx != last_tx:
                    last_tx = tx
                    last_blocked = is_solid(tx, ty_above)
                dh = -min(max_rise, -dh) if not last_blocked else 0
            elif dh > max_dip:
                dh = max_dip
            sx = wx - ox
            if span_w and dh == span_dh and sx == span_sx + span_w:
                span_w += cw
            else:
                if span_w:
                    self._blit_back_span(blit, body, span_sx, py, gy, span_w, ts, span_dh)
                span_sx, span_w, span_dh = sx, cw, dh

            if dh == 0 and abs(h_val) < 0.35 and abs(v_val) < 0.15:
                blit(crest, (sx, py), (wx % ts, 0, cw, CREST_H))
            else:
                phase = (k + frame_idx) & 3
                cap = caps_peak[phase] if (dh < 0 or abs(h_val) > 1.2) else caps_normal[phase]
                if cw == WAVE_STEP:
                    crest_blits.append((cap, (sx, py + dh)))
                else:
                    blit(cap, (sx, py + dh), (0, 0, cw, CREST_H))
        if span_w:
            self._blit_back_span(blit, body, span_sx, py, gy, span_w, ts, span_dh)
        if crest_blits:
            surf.fblits(crest_blits)

    def _render_drops(self, surf: pygame.Surface, offset) -> None:
        if not self._drops:
            return
        ox, oy = offset
        width, height = surf.get_size()
        ts = self.ts
        is_solid = self._is_solid
        sprites = self._drop_sprites
        draw: list[tuple[pygame.Surface, tuple[int, int]]] = []
        for d in self._drops:
            wx = int(round(d.x))
            wy = int(round(d.y))
            w, h = DROP_SHAPES[d.shape_idx]
            sx = wx - ox
            sy = wy - oy
            if sx + w <= 0 or sx >= width or sy + h <= 0 or sy >= height:
                continue
            if is_solid(wx // ts, wy // ts):
                continue
            if w > 1 and is_solid((wx + w - 1) // ts, wy // ts):
                continue
            if h > 1 and (
                is_solid(wx // ts, (wy + h - 1) // ts) or (w > 1 and is_solid((wx + w - 1) // ts, (wy + h - 1) // ts))
            ):
                continue
            if d.life < 6:
                level = min(DROP_ALPHA_LEVELS, max(1, (d.life * DROP_ALPHA_LEVELS + 5) // 6))
            else:
                level = DROP_ALPHA_LEVELS
            draw.append((sprites[(d.color_idx, d.shape_idx, level)], (sx, sy)))
        if draw:
            surf.fblits(draw)

    def render(self, surf: pygame.Surface, offset, tick: int) -> None:
        """The tint, the crest, the currents, and splash droplets over the level."""
        ts, (ox, oy) = self.ts, offset
        width, height = surf.get_size()
        if width != self._width:
            self._build(width)
        x0, x1 = ox // ts, (ox + width) // ts
        y0_vis, y1_vis = oy // ts, (oy + height) // ts
        blit = surf.blit
        frame_idx = (tick // FRAME_TICKS) % len(self._crest)
        body, crest = self._body, self._crest[frame_idx]
        top_row = self.top
        max_gy = (GRADIENT_ROWS - 1) * ts
        body_h = body.get_height()
        calm_bands = self._calm_bands
        for band in range(y0_vis // _RECT_BAND, y1_vis // _RECT_BAND + 1):
            rects = calm_bands.get(band)
            if not rects:
                continue
            for ry0, ry1, a0, b0 in rects:
                if ry1 < y0_vis or ry0 > y1_vis or b0 < x0 or a0 > x1:
                    continue
                a = a0 if a0 > x0 else x0
                b = b0 if b0 < x1 else x1
                y_lo = ry0 if ry0 > y0_vis else y0_vis
                y_hi = ry1 if ry1 < y1_vis else y1_vis
                px = a * ts - ox
                w = (b - a + 1) * ts
                gy = (y_lo - top_row) * ts
                if gy > max_gy:
                    gy = max_gy
                rem_h = (y_hi - y_lo + 1) * ts
                py = y_lo * ts - oy
                avail = body_h - gy
                if rem_h <= avail:
                    blit(body, (px, py), (0, gy, w, rem_h))
                else:
                    blit(body, (px, py), (0, gy, w, avail))
                    py += avail
                    rem_h -= avail
                    while rem_h > 0:
                        chunk = rem_h if rem_h <= _DEEP_EXTRA_H else _DEEP_EXTRA_H
                        blit(body, (px, py), (0, max_gy, w, chunk))
                        py += chunk
                        rem_h -= chunk
        crest_rows = self._crest_rows
        if crest_rows:
            wave_by_key = self.waves.by_key
            for ty in range(y0_vis, y1_vis + 1):
                cruns = crest_rows.get(ty)
                if not cruns:
                    continue
                py = ty * ts - oy
                gy = self._gradient_y(ty)
                for a0, b0 in cruns:
                    if b0 >= x0 and a0 <= x1:
                        a = a0 if a0 > x0 else x0
                        b = b0 if b0 < x1 else x1
                        wave = wave_by_key.get((ty, a0, b0))
                        if wave is not None and wave.active:
                            self._render_front_wave(surf, wave, a, b, ox, py, gy, crest, frame_idx)
                        else:
                            px, w = a * ts - ox, (b - a + 1) * ts
                            blit(body, (px, py), (0, gy, w, ts))
                            blit(crest, (px, py), (0, 0, w, CREST_H))
        self._render_currents(surf, offset, tick)
        self._render_drops(surf, offset)

    def _render_currents(self, surf: pygame.Surface, offset, tick: int) -> None:
        """Streaks drift along each lane; near a current's ends, and where a
        border lane runs past still water, they fade."""
        baked_h = self._baked_h
        baked_v = self._baked_v
        if not baked_h and not baked_v:
            return
        ts, (ox, oy) = self.ts, offset
        width, height = surf.get_size()
        ceil = math.ceil
        sin = math.sin
        fade_levels = FADE_LEVELS
        fade_px = FADE_PX
        draw: list = []
        draw_append = draw.append

        if baked_h:
            lo = ox - ts
            hi = ox + width + ts
            lanes_get = baked_h.get
            for fixed in range(oy // ts, (oy + height) // ts + 1):
                lane_list = lanes_get(fixed)
                if not lane_list:
                    continue
                for (
                    across,
                    a,
                    b,
                    forward,
                    speed,
                    gap,
                    phase,
                    length,
                    span,
                    half_len,
                    _bubble,
                    border_mode,
                    imgs,
                    dim_tbl,
                    dim_flags,
                    a_tile,
                    full_img,
                    s_inner_lo,
                    s_inner_hi,
                ) in lane_list:
                    vis_a = a if a > lo else lo
                    vis_b = b if b < hi else hi
                    if vis_a >= vis_b:
                        continue
                    if forward:
                        s_lo = vis_a - a
                        s_hi = vis_b - a + length
                    else:
                        s_lo = b - vis_b
                        s_hi = b - vis_a + length
                    shift = (phase + tick * speed) % gap
                    n = ceil((s_lo - shift) / gap)
                    s = shift + (n * gap if n > 0 else 0)
                    across_off = across - oy
                    if border_mode != 2:
                        # Uniform border: fast-path interior streaks without fade math
                        if forward:
                            base = a - length - ox
                            while s <= s_hi:
                                if s_inner_lo <= s <= s_inner_hi:
                                    draw_append((full_img, (base + s, across_off)))
                                else:
                                    d1 = s - length
                                    d2 = span - s
                                    dist = d1 if d1 < d2 else d2
                                    if dist > 0:
                                        lv = 1 + int(dist * fade_levels // fade_px)
                                        if lv > fade_levels:
                                            lv = fade_levels
                                        img = imgs[lv]
                                        if img is not None:
                                            draw_append((img, (base + s, across_off)))
                                s += gap
                        else:
                            base = b - ox
                            while s <= s_hi:
                                if s_inner_lo <= s <= s_inner_hi:
                                    draw_append((full_img, (base - s, across_off)))
                                else:
                                    d1 = s - length
                                    d2 = span - s
                                    dist = d1 if d1 < d2 else d2
                                    if dist > 0:
                                        lv = 1 + int(dist * fade_levels // fade_px)
                                        if lv > fade_levels:
                                            lv = fade_levels
                                        img = imgs[lv]
                                        if img is not None:
                                            draw_append((img, (base - s, across_off)))
                                s += gap
                    else:
                        while s <= s_hi:
                            d1 = s - length
                            d2 = span - s
                            dist = d1 if d1 < d2 else d2
                            if dist > 0:
                                lv = 1 + int(dist * fade_levels // fade_px)
                                if lv > fade_levels:
                                    lv = fade_levels
                                pos = (a + s - length) if forward else (b - s)
                                img = dim_tbl[lv] if dim_flags[int((pos + half_len) // ts) - a_tile] else imgs[lv]
                                if img is not None:
                                    draw_append((img, (pos - ox, across_off)))
                            s += gap

        if baked_v:
            lo = oy - ts
            hi = oy + height + ts
            lanes_get = baked_v.get
            for fixed in range(ox // ts, (ox + width) // ts + 1):
                lane_list = lanes_get(fixed)
                if not lane_list:
                    continue
                for (
                    across,
                    a,
                    b,
                    forward,
                    speed,
                    gap,
                    phase,
                    length,
                    span,
                    half_len,
                    bubble,
                    border_mode,
                    imgs,
                    dim_tbl,
                    dim_flags,
                    a_tile,
                    full_img,
                    s_inner_lo,
                    s_inner_hi,
                ) in lane_list:
                    vis_a = a if a > lo else lo
                    vis_b = b if b < hi else hi
                    if vis_a >= vis_b:
                        continue
                    if forward:
                        s_lo = vis_a - a
                        s_hi = vis_b - a + length
                    else:
                        s_lo = b - vis_b
                        s_hi = b - vis_a + length
                    shift = (phase + tick * speed) % gap
                    n = ceil((s_lo - shift) / gap)
                    s = shift + (n * gap if n > 0 else 0)
                    across_off = across - ox
                    if bubble:
                        # UP geyser bubbles (always backward: pos = b - s)
                        ax_b = across_off - 3
                        base_b = b - 3 - oy
                        if border_mode != 2:
                            while s <= s_hi:
                                if s_inner_lo <= s <= s_inner_hi:
                                    draw_append((full_img, (ax_b + round(1.2 * sin((s + phase) * 0.18)), base_b - s)))
                                else:
                                    d1 = s - length
                                    d2 = span - s
                                    dist = d1 if d1 < d2 else d2
                                    if dist > 0:
                                        lv = 1 + int(dist * fade_levels // fade_px)
                                        if lv > fade_levels:
                                            lv = fade_levels
                                        img = imgs[lv]
                                        if img is not None:
                                            draw_append(
                                                (img, (ax_b + round(1.2 * sin((s + phase) * 0.18)), base_b - s))
                                            )
                                s += gap
                        else:
                            while s <= s_hi:
                                d1 = s - length
                                d2 = span - s
                                dist = d1 if d1 < d2 else d2
                                if dist > 0:
                                    lv = 1 + int(dist * fade_levels // fade_px)
                                    if lv > fade_levels:
                                        lv = fade_levels
                                    pos = b - s
                                    img = dim_tbl[lv] if dim_flags[int((pos + half_len) // ts) - a_tile] else imgs[lv]
                                    if img is not None:
                                        draw_append((img, (ax_b + round(1.2 * sin((s + phase) * 0.18)), base_b - s)))
                                s += gap
                    elif border_mode != 2:
                        if forward:
                            base = a - length - oy
                            while s <= s_hi:
                                if s_inner_lo <= s <= s_inner_hi:
                                    draw_append((full_img, (across_off, base + s)))
                                else:
                                    d1 = s - length
                                    d2 = span - s
                                    dist = d1 if d1 < d2 else d2
                                    if dist > 0:
                                        lv = 1 + int(dist * fade_levels // fade_px)
                                        if lv > fade_levels:
                                            lv = fade_levels
                                        img = imgs[lv]
                                        if img is not None:
                                            draw_append((img, (across_off, base + s)))
                                s += gap
                        else:
                            base = b - oy
                            while s <= s_hi:
                                if s_inner_lo <= s <= s_inner_hi:
                                    draw_append((full_img, (across_off, base - s)))
                                else:
                                    d1 = s - length
                                    d2 = span - s
                                    dist = d1 if d1 < d2 else d2
                                    if dist > 0:
                                        lv = 1 + int(dist * fade_levels // fade_px)
                                        if lv > fade_levels:
                                            lv = fade_levels
                                        img = imgs[lv]
                                        if img is not None:
                                            draw_append((img, (across_off, base - s)))
                                s += gap
                    else:
                        while s <= s_hi:
                            d1 = s - length
                            d2 = span - s
                            dist = d1 if d1 < d2 else d2
                            if dist > 0:
                                lv = 1 + int(dist * fade_levels // fade_px)
                                if lv > fade_levels:
                                    lv = fade_levels
                                pos = (a + s - length) if forward else (b - s)
                                img = dim_tbl[lv] if dim_flags[int((pos + half_len) // ts) - a_tile] else imgs[lv]
                                if img is not None:
                                    draw_append((img, (across_off, pos - oy)))
                            s += gap

        if draw:
            surf.fblits(draw)


__all__ = [
    "WaterRenderer",
    "WaterSurfaceWaves",
    "depth_shade",
    "find_pockets",
    "water_from_rows",
    "water_leaks",
    "water_to_rows",
]
