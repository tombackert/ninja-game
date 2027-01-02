"""Level hazards and deterministic moving elements.

All elements are ordinary tiles of the map, placed in the editor or by the
level builder (tools/worlds/builder.py). Every moving element's position is a
pure function of `HazardSystem.clock` (simulation ticks since the level was
loaded), so single-player replays, ghosts, multiplayer server/client prediction,
and headless RL stay bit-for-bit deterministic without extra snapshot state:

- **Spikes** (`spikes`, variant = facing: 0 up, 1 down, 2 left, 3 right):
  not solid; touching their points costs a life.
- **Crumbling blocks** (`crumble`, variant 0): solid, but CRUMBLE_DELAY
  frames after a player first stands on one it falls away, and comes back
  CRUMBLE_RETURN frames later (once nobody is inside it). Which blocks crack
  depends on where players stand, so their state is no function of the clock:
  each block stepped on is a `Crack` (the tick it cracked), which snapshots
  carry (`crumble_state`), and the tilemap follows the cracks
  (`settle_crumbles`).
- **Flame jets** (`flamejet`, variant = facing as for spikes): a solid
  nozzle block that fires a flame FLAME_REACH tiles long on a beat
  (`period`, `on`, `phase`).
- **Moving platforms** (`moving_platform`, variant: 0 horizontal, 1 vertical,
  2 diagonal): deterministic one-way top-solid lift moving along `(dx, dy)`
  tiles with `width` tiles, `period`, `phase`, and `motion` ("sine" or
  "linear"). Carries standing players and enemies by exact per-tick delta
  while resolving against static solid tiles (no wall clipping or crushing).
- **Patrolling sawblades** (`sawblade`, variant: 0 horizontal, 1 vertical,
  2 stationary, 3 diagonal): deterministic spinning shuriken patrolling
  `(dx, dy)` tiles with `period`, `phase`, `motion`. Hurts players on touch
  (fair inset circular hitbox) and shreds enemies.
- **Spring pads** (`spring`, variant = facing: 0 up, 1 down, 2 left, 3 right):
  non-solid kinetic launch pad that boosts players (and enemies) along its
  facing with a bounce of its drum skin, SFX, and burst sparks.
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

import pygame

from scripts import gpu_renderer, hd

from scripts.constants import (
    DASH_MIN_ACTIVE_ABS,
    JUMP_STRETCH,
    PLATFORM_DEFAULT_WIDTH,
    PLATFORM_HEIGHT,
    PLATFORM_PERIOD,
    SAW_HIT_RADIUS,
    SAW_PERIOD,
    SPRING_ANIM_FRAMES,
    SPRING_DOWN_VY,
    SPRING_SIDE_VX,
    SPRING_SIDE_VY,
    SPRING_VELOCITY,
)

SPIKES = "spikes"
CRUMBLE = "crumble"
FLAMEJET = "flamejet"
MOVING_PLATFORM = "moving_platform"
SAWBLADE = "sawblade"
SPRING = "spring"
HAZARD_TILES = (SPIKES, CRUMBLE, FLAMEJET, MOVING_PLATFORM, SAWBLADE, SPRING)
DYNAMIC_HAZARD_TILES = frozenset((MOVING_PLATFORM, SAWBLADE, SPRING))

UP, DOWN, LEFT, RIGHT = range(4)
FACING = {UP: (0, -1), DOWN: (0, 1), LEFT: (-1, 0), RIGHT: (1, 0)}

# Default patrol displacement (dx_tiles, dy_tiles) by tile variant when not specified in tile data
PLATFORM_VARIANT_DELTA = {0: (4, 0), 1: (0, -4), 2: (3, -3)}
SAW_VARIANT_DELTA = {0: (4, 0), 1: (0, -4), 2: (0, 0), 3: (3, -3)}

# The deadly part of a spike tile (x, y, w, h inside the tile) by facing: the
# points' half, a pixel in from the sides
SPIKE_BOXES = {UP: (1, 9, 14, 7), DOWN: (1, 0, 14, 7), LEFT: (9, 1, 7, 14), RIGHT: (0, 1, 7, 14)}
# Active bounce pad box inside a 16x16 spring tile by facing
SPRING_BOXES = {UP: (1, 7, 14, 9), DOWN: (1, 0, 14, 9), LEFT: (7, 1, 9, 14), RIGHT: (0, 1, 9, 14)}

CRUMBLE_DELAY = 30  # frames from the first step on a block until it falls
CRUMBLE_RETURN = 180  # frames until a fallen block is back

FLAME_REACH = 3  # tiles
FLAME_WIDTH = 10  # px across the flame
FLAME_PERIOD = 120
FLAME_ON = 48
FLAME_WARN = 24  # frames of flicker before it fires (harmless)

FLAME_OUTER = (232, 106, 36)
FLAME_EDGE = (250, 156, 48)
FLAME_INNER = (252, 206, 84)
FLAME_CORE = (255, 246, 214)
SMOKE = (70, 64, 80)

# The rope a platform or a blade travels along, and what stands in for missing pictures:
# light wood and rope help the ninja, dark steel hurts (tools/gen_hazard_art.py)
ROPE_DARK = (74, 54, 52)
ROPE_LIGHT = (210, 184, 126)
PLAT_TOP = (236, 197, 138)
PLAT_BODY = (64, 66, 95)
PLAT_DARK = (26, 24, 48)
SAW_STEEL = (152, 165, 188)
SAW_DARK = (42, 41, 68)
SAW_HUB = (189, 66, 54)
DRUM_SKIN = (253, 246, 224)
DRUM_BODY = (189, 66, 54)
DRUM_FOOT = (42, 41, 68)

# Cached pre-assembled moving platform surfaces keyed by (width_tiles, parts_id)
_PLATFORM_SURF_CACHE: dict[tuple[int, int], pygame.Surface] = {}
# The jets' flames by (facing, length in px, step of the flicker)
_FLAMES: dict[tuple[int, int, int], pygame.Surface] = {}
FLAME_STEPS = 12


def oscillation(tick: int, period: int, phase: int = 0, motion: str = "sine") -> float:
    """Deterministic position factor in [0.0, 1.0] at `tick`.

    - "sine": smooth cosine ease-in-out ``0.5 * (1 - cos(2*pi*u))`` (slows at endpoints).
    - "linear": constant-speed triangular ping-pong.
    """
    p = period if period >= 2 else 2
    u = ((tick + phase) % p) / p
    if motion == "linear":
        return 2.0 * u if u < 0.5 else 2.0 * (1.0 - u)
    return 0.5 * (1.0 - math.cos(math.tau * u))


def spike_box(tx: int, ty: int, facing: int, ts: int = 16) -> tuple:
    """Deadly box (x, y, w, h) in px of a spike tile at tile (tx, ty)."""
    x, y, w, h = SPIKE_BOXES.get(facing, SPIKE_BOXES[UP])
    return (tx * ts + x, ty * ts + y, w, h)


def spring_box(tx: int, ty: int, facing: int, ts: int = 16) -> tuple:
    """Trigger box (x, y, w, h) in px of a spring tile at tile (tx, ty)."""
    x, y, w, h = SPRING_BOXES.get(facing, SPRING_BOXES[UP])
    return (tx * ts + x, ty * ts + y, w, h)


def flame_cells(tx: int, ty: int, facing: int, is_solid, reach: int = FLAME_REACH) -> list:
    """Tiles a flame jet at (tx, ty) burns: up to `reach` in its facing,
    stopped by the first solid tile (`is_solid(x, y)`)."""
    dx, dy = FACING.get(facing, FACING[UP])
    cells = []
    for i in range(1, reach + 1):
        c = (tx + dx * i, ty + dy * i)
        if is_solid(*c):
            break
        cells.append(c)
    return cells


def flame_box(cell: tuple, facing: int, ts: int = 16) -> tuple:
    """Deadly box (x, y, w, h) in px of one burning cell."""
    x, y = cell[0] * ts, cell[1] * ts
    pad = (ts - FLAME_WIDTH) // 2
    if facing in (UP, DOWN):
        return (x + pad, y, FLAME_WIDTH, ts)
    return (x, y + pad, ts, FLAME_WIDTH)


def flame_state(tick: int, period: int = FLAME_PERIOD, on: int = FLAME_ON, phase: int = 0) -> str:
    """ "burn", "warn" (the flicker before it fires) or "off" at `tick`."""
    t = (tick + phase) % period
    if t < on:
        return "burn"
    if t >= period - FLAME_WARN:
        return "warn"
    return "off"


class FlameJet:
    def __init__(self, tile: dict, cells: list, ts: int):
        self.pos = tuple(tile["pos"])
        self.facing = tile.get("variant", UP)
        self.period = max(1, int(tile.get("period", FLAME_PERIOD)))
        self.on = int(tile.get("on", FLAME_ON))
        self.phase = int(tile.get("phase", 0))
        self.cells = cells
        self.ts = ts

    def state(self, tick: int) -> str:
        return flame_state(tick, self.period, self.on, self.phase)

    def burning(self, tick: int) -> bool:
        return self.state(tick) == "burn"


class MovingPlatform:
    """Deterministic one-way top-solid platform driven purely by `hazards.clock`."""

    __slots__ = (
        "tile_pos",
        "variant",
        "width_tiles",
        "period",
        "phase",
        "motion",
        "ts",
        "x0",
        "y0",
        "dx_px",
        "dy_px",
        "w_px",
        "h_px",
        "min_x",
        "max_x",
        "min_y",
        "max_y",
        "ix",
        "iy",
        "rect",
        "last_dx",
        "last_dy",
        "_tick",
    )

    def __init__(self, tile: dict, ts: int = 16):
        tx, ty = tile["pos"]
        self.tile_pos = (int(tx), int(ty))
        self.variant = int(tile.get("variant", 0))
        def_dx, def_dy = PLATFORM_VARIANT_DELTA.get(self.variant, (4, 0))
        dx_tiles = float(tile["dx"]) if "dx" in tile else float(def_dx)
        dy_tiles = float(tile["dy"]) if "dy" in tile else float(def_dy)
        self.width_tiles = max(1, int(tile.get("width", PLATFORM_DEFAULT_WIDTH)))
        self.period = max(2, int(tile.get("period", PLATFORM_PERIOD)))
        self.phase = int(tile.get("phase", 0))
        self.motion = str(tile.get("motion", "sine"))
        self.ts = ts

        self.x0 = int(tx) * ts
        self.y0 = int(ty) * ts
        self.dx_px = dx_tiles * ts
        self.dy_px = dy_tiles * ts
        self.w_px = self.width_tiles * ts
        self.h_px = PLATFORM_HEIGHT

        x_end = self.x0 + self.dx_px
        y_end = self.y0 + self.dy_px
        self.min_x = int(math.floor(min(self.x0, x_end)))
        self.max_x = int(math.ceil(max(self.x0, x_end))) + self.w_px
        self.min_y = int(math.floor(min(self.y0, y_end)))
        self.max_y = int(math.ceil(max(self.y0, y_end))) + self.h_px

        ix, iy = self.pos_at(0)
        self.ix = ix
        self.iy = iy
        self.rect = pygame.Rect(ix, iy, self.w_px, self.h_px)
        self.last_dx = 0
        self.last_dy = 0
        self._tick = 0

    def pos_at(self, tick: int) -> tuple[int, int]:
        """Exact integer world pixel top-left at `tick`."""
        if self.dx_px == 0.0 and self.dy_px == 0.0:
            return self.x0, self.y0
        f = oscillation(tick, self.period, self.phase, self.motion)
        return round(self.x0 + self.dx_px * f), round(self.y0 + self.dy_px * f)

    def rect_at(self, tick: int) -> pygame.Rect:
        """Solid top-surface rect at `tick` (returns cached rect when synced)."""
        if tick == self._tick:
            return self.rect
        ix, iy = self.pos_at(tick)
        return pygame.Rect(ix, iy, self.w_px, self.h_px)

    def sync(self, tick: int, prev_tick: int | None = None) -> tuple[int, int, int, int]:
        """Update cached position to `tick`; returns `(prev_x, prev_y, dx, dy)`."""
        if prev_tick is None:
            prev_tick = tick - 1
        # Reuse cached (ix, iy) on normal sequential ticks (halves oscillation trig calls)
        if prev_tick == self._tick:
            px0, py0 = self.ix, self.iy
        else:
            px0, py0 = self.pos_at(prev_tick)
        px1, py1 = self.pos_at(tick)
        dx = px1 - px0
        dy = py1 - py0
        self.ix = px1
        self.iy = py1
        self.rect.x = px1
        self.rect.y = py1
        self.last_dx = dx
        self.last_dy = dy
        self._tick = tick
        return px0, py0, dx, dy


class Sawblade:
    """Deterministic patrolling/spinning sawblade hazard driven by `hazards.clock`."""

    __slots__ = (
        "tile_pos",
        "variant",
        "period",
        "phase",
        "motion",
        "ts",
        "cx0",
        "cy0",
        "dx_px",
        "dy_px",
        "radius",
        "r_sq",
        "min_x",
        "max_x",
        "min_y",
        "max_y",
        "cx",
        "cy",
        "_tick",
    )

    def __init__(self, tile: dict, ts: int = 16):
        tx, ty = tile["pos"]
        self.tile_pos = (int(tx), int(ty))
        self.variant = int(tile.get("variant", 0))
        def_dx, def_dy = SAW_VARIANT_DELTA.get(self.variant, (4, 0))
        dx_tiles = float(tile["dx"]) if "dx" in tile else float(def_dx)
        dy_tiles = float(tile["dy"]) if "dy" in tile else float(def_dy)
        self.period = max(2, int(tile.get("period", SAW_PERIOD)))
        self.phase = int(tile.get("phase", 0))
        self.motion = str(tile.get("motion", "sine"))
        self.ts = ts

        self.cx0 = int(tx) * ts + ts * 0.5
        self.cy0 = int(ty) * ts + ts * 0.5
        self.dx_px = dx_tiles * ts
        self.dy_px = dy_tiles * ts
        self.radius = SAW_HIT_RADIUS
        self.r_sq = SAW_HIT_RADIUS * SAW_HIT_RADIUS

        cx_end = self.cx0 + self.dx_px
        cy_end = self.cy0 + self.dy_px
        pad = self.radius + 4
        self.min_x = min(self.cx0, cx_end) - pad
        self.max_x = max(self.cx0, cx_end) + pad
        self.min_y = min(self.cy0, cy_end) - pad
        self.max_y = max(self.cy0, cy_end) + pad

        self._tick = -1
        self.cx, self.cy = self.center_at(0)
        self._tick = 0

    def center_at(self, tick: int) -> tuple[float, float]:
        """World pixel center `(cx, cy)` at `tick`."""
        if self.dx_px == 0.0 and self.dy_px == 0.0:
            return self.cx0, self.cy0
        if tick == self._tick:
            return self.cx, self.cy
        f = oscillation(tick, self.period, self.phase, self.motion)
        return self.cx0 + self.dx_px * f, self.cy0 + self.dy_px * f

    def sync(self, tick: int) -> None:
        if tick == self._tick:
            return
        if self.dx_px == 0.0 and self.dy_px == 0.0:
            self.cx, self.cy = self.cx0, self.cy0
        else:
            f = oscillation(tick, self.period, self.phase, self.motion)
            self.cx = self.cx0 + self.dx_px * f
            self.cy = self.cy0 + self.dy_px * f
        self._tick = tick

    def hits_box(self, x0: float, y0: float, x1: float, y1: float, tick: int) -> bool:
        """Zero-allocation circle-vs-AABB test against box `[x0, x1] x [y0, y1]` at `tick`."""
        if x1 <= self.min_x or x0 >= self.max_x or y1 <= self.min_y or y0 >= self.max_y:
            return False
        if tick == self._tick:
            cx, cy = self.cx, self.cy
        else:
            cx, cy = self.center_at(tick)
        r = self.radius
        if x1 <= cx - r or x0 >= cx + r or y1 <= cy - r or y0 >= cy + r:
            return False
        nx = x0 if cx < x0 else (x1 if cx > x1 else cx)
        ny = y0 if cy < y0 else (y1 if cy > y1 else cy)
        dx = cx - nx
        dy = cy - ny
        return dx * dx + dy * dy < self.r_sq

    def hits_rect(self, rect: pygame.Rect, tick: int) -> bool:
        """True if `rect` intersects this saw's inset circular hitbox at `tick`."""
        return self.hits_box(rect.left, rect.top, rect.right, rect.bottom, tick)

    def hitbox_at(self, tick: int) -> pygame.Rect:
        cx, cy = self.center_at(tick)
        r = self.radius
        return pygame.Rect(int(cx - r), int(cy - r), r * 2, r * 2)


throws = True  # the trial: a drum with an aim throws in an arc (G in tools/play.py)


class SpringPad:
    """Kinetic launch pad (stateless physics trigger, cosmetic drum animation)."""

    __slots__ = ("tile_pos", "facing", "power", "has_custom_power", "aim", "ts", "rect", "triggered_at")

    def __init__(self, tile: dict, ts: int = 16):
        tx, ty = tile["pos"]
        self.tile_pos = (int(tx), int(ty))
        self.facing = int(tile.get("variant", UP))
        self.has_custom_power = "power" in tile
        self.power = abs(float(tile["power"])) if self.has_custom_power else abs(SPRING_VELOCITY)
        self.aim = float(tile.get("aim", 0.0))  # the trial: px a frame sideways the whole flight long
        self.ts = ts
        self.rect = pygame.Rect(spring_box(self.tile_pos[0], self.tile_pos[1], self.facing, ts))
        self.triggered_at = -1000

    def launch(self, vx: float, vy: float, dashing: int = 0) -> tuple[float, float] | None:
        """The velocity this pad gives a body that touches it at (vx, vy), or None if it is
        already on its way."""
        facing = self.facing
        # Cancelling an active high-speed dash into a vertical spring brakes it as its end does,
        # so clearing `dashing` does not cause an infinite horizontal fling
        braked = vx * 0.1 if abs(dashing) > DASH_MIN_ACTIVE_ABS else vx
        if facing == UP:
            # Gate lets a normal jump (-3.0) upgrade to full spring bounce when power > 3.5,
            # while scaling down for custom low-power springs so they never multi-trigger.
            return None if vy <= -min(3.5, self.power * 0.85) else (braked, -self.power)
        if facing == DOWN:
            down_v = self.power if self.has_custom_power else abs(SPRING_DOWN_VY)
            return None if vy >= min(1.5, down_v * 0.5) else (braked, down_v)
        side_vx = self.power if self.has_custom_power else SPRING_SIDE_VX
        if facing == LEFT:
            return None if vx <= -side_vx * 0.5 else (-side_vx, min(vy, SPRING_SIDE_VY))
        if facing == RIGHT:
            return None if vx >= side_vx * 0.5 else (side_vx, min(vy, SPRING_SIDE_VY))
        return None

    def trigger(self, entity, tick: int, game=None) -> bool:
        """Apply spring launch to `entity` if eligible. Returns True when triggered."""
        vel = entity.velocity
        thrown = self.launch(vel[0], vel[1], getattr(entity, "dashing", 0))
        if thrown is None:
            return False
        vel[0], vel[1] = thrown
        aim = self.aim if throws else 0.0
        if aim:
            vel[0] = aim
        if hasattr(entity, "carried"):
            entity.carried = aim

        # Clear contact flags so wall-adjacent springs never clamp launch via wall_slide
        col = entity.collisions
        col["down"] = False
        col["up"] = False
        col["left"] = False
        col["right"] = False
        if hasattr(entity, "wall_slide"):
            entity.wall_slide = False
        if hasattr(entity, "rolling"):
            entity.rolling = False
        if hasattr(entity, "spin"):
            entity.spin = 0
        if hasattr(entity, "air_time"):
            entity.air_time = 5
        if hasattr(entity, "jumps"):
            entity.jumps = 0
        if hasattr(entity, "_max_air_jumps"):
            entity.air_jumps = entity._max_air_jumps()
        if hasattr(entity, "kick_side"):
            entity.kick_side = 0
        if hasattr(entity, "dashing"):
            entity.dashing = 0
        if hasattr(entity, "grapple_point"):
            entity.grapple_point = None
        if hasattr(entity, "_squash"):
            entity._squash(-JUMP_STRETCH * 1.4)

        feedback_fn = getattr(entity, "feedback", None)
        allow_fx = getattr(game, "replaying", False) is not True and (feedback_fn is None or bool(feedback_fn()))
        if allow_fx:
            self.triggered_at = tick
        if game is not None and allow_fx:
            audio = getattr(game, "audio", None)
            if audio is not None:
                from scripts.audio_service import earshot_volume

                # an enemy bouncing far off is not heard (a frog on a pad would be, all level long)
                volume = earshot_volume(game, self.rect.center)
                if volume > 0.0:
                    audio.play("spring", volume=volume)
            sparks = getattr(game, "sparks", None)
            if isinstance(sparks, list):
                from scripts.spark import Spark

                dx, dy = FACING.get(self.facing, FACING[UP])
                base = math.atan2(dy, dx)
                cx, cy = self.rect.center
                # Deterministic burst angles (never consumes simulation RNG)
                for idx in range(5):
                    spread = (idx - 2) * 0.34
                    sparks.append(Spark((cx, cy), base + spread, 2.2 + (idx % 2) * 0.6))
        return True


def _assemble_platform_surface(width_tiles: int, parts: list | None, ts: int = 16) -> pygame.Surface:
    """Build and cache a single blit-ready surface for a `width_tiles`-wide moving platform."""
    key = (width_tiles, id(parts) if parts else 0)
    cached = _PLATFORM_SURF_CACHE.get(key)
    if cached is not None:
        return cached

    w = width_tiles * ts
    h = PLATFORM_HEIGHT

    def assemble(k: int) -> pygame.Surface:
        surf = pygame.Surface((w * k, h * k), pygame.SRCALPHA)
        if parts and len(parts) >= 3:
            left, mid, right = parts[:3] if k == 1 else [hd.twin(part) for part in parts[:3]]
            for i in range(width_tiles):
                part = mid if 0 < i < width_tiles - 1 or width_tiles == 1 else right if i else left
                surf.blit(part, (i * ts * k, 0))
        else:
            surf.fill(PLAT_DARK, (0, 0, w * k, h * k))
            surf.fill(PLAT_BODY, (k, k, (w - 2) * k, (h - 2) * k))
            surf.fill(PLAT_TOP, (k, k, (w - 2) * k, 3 * k))
        return surf if pygame.display.get_surface() is None else surf.convert_alpha()

    surf = hd.painted(assemble)
    if len(_PLATFORM_SURF_CACHE) > 64:
        _PLATFORM_SURF_CACHE.clear()
    _PLATFORM_SURF_CACHE[key] = surf
    return surf


def _flame_picture(facing: int, length: int, step: int) -> pygame.Surface:
    """A jet's flame `length` px long, at one step of its flicker."""
    key = (facing, length, step)
    img = _FLAMES.get(key)
    if img is None:
        img = _FLAMES[key] = hd.painted(_paint_flame, *key)
    return img


def _paint_flame(k: int, facing: int, length: int, step: int) -> pygame.Surface:
    """Tongues of fire running out of the nozzle, torn off toward the tip."""
    wide = FLAME_WIDTH + 6
    surf = pygame.Surface((wide * k, length * k), pygame.SRCALPHA)
    turn = math.tau * step / FLAME_STEPS
    for row in range(length * k):
        out = (row + 0.5) / k  # px from the nozzle
        far = out / length
        half = FLAME_WIDTH / 2 * (1 - far**2.2) ** 0.6 * (0.72 + 0.28 * min(1.0, out / 5))
        mid = wide / 2 + 1.7 * far * math.sin(out * 0.21 - turn) + 0.7 * far * math.sin(out * 0.43 - 2 * turn + 1)
        ends = [
            half * (1 + 0.32 * (0.3 + far) * math.sin(out * 0.5 - 2 * turn + side) + 0.12 * math.sin(out - 3 * turn))
            for side in (-1.3, 1.3)
        ]
        for cool, color in ((0.0, FLAME_OUTER), (0.17, FLAME_EDGE), (0.36, FLAME_INNER), (0.62, FLAME_CORE)):
            share = 1 - cool / (1.15 - 0.75 * far)  # how far out it is hot enough
            left, right = round((mid - ends[0] * share) * k), round((mid + ends[1] * share) * k)
            if right > left:
                surf.fill(color, (left, length * k - 1 - row, right - left, 1))
    if facing == UP:
        return surf
    return pygame.transform.rotate(surf, {DOWN: 180, LEFT: 90, RIGHT: -90}[facing])


class Crack:
    """A crumbling block stepped on at tick `start` (the tick the step is seen).

    The tick it was seen in counts as the first of each countdown: the block
    falls at `fall` and is due back at `back`, and comes back then once nobody
    is inside it. `held` (multiplayer client only): the server was already past
    `back` and still kept the block away, so it comes back when the server's
    snapshots say so, not on its own.
    """

    __slots__ = ("start", "held")

    def __init__(self, start: int, held: bool = False):
        self.start = start
        self.held = held

    @property
    def fall(self) -> int:
        return self.start + CRUMBLE_DELAY - 1

    @property
    def back(self) -> int:
        return self.start + CRUMBLE_DELAY + CRUMBLE_RETURN - 2


class HazardSystem:
    """The hazards and moving elements of the loaded level.

    Built by every level load (Game.load_level, HeadlessGame._load_level);
    `restore()` puts fallen crumbling blocks back before a respawn.
    """

    def __init__(self, tilemap):
        self.tilemap = tilemap
        ts = self.ts = tilemap.tile_size
        self.jets: list[FlameJet] = []
        self.platforms: list[MovingPlatform] = []
        self.saws: list[Sawblade] = []
        self.springs: list[SpringPad] = []
        self._spring_cells: dict[tuple[int, int], list[SpringPad]] = {}
        self._spring_near: set[tuple[int, int]] = set()
        # tile -> [(rect, cause, jet or None)]: static/flame deadly zones overlapping that tile
        self.zones: dict[tuple, list] = {}
        self.cracks: dict[str, Crack] = {}  # tile key -> crack of a block stepped on (cracked or fallen)
        self.fallen: dict[str, dict] = {}  # tile key -> tile taken out of the tilemap (fallen)
        self._cracked: set[str] = set()  # tile keys shown cracked (variant 1)
        self._crumble_tiles: dict[str, dict] = {}  # tile key -> tile of every crumbling block
        self.clock = 0  # ticks since the level was loaded (update() counts them)
        # Cached asset frames for zero LazyAssetMap lookup per render frame
        self._cached_assets_id: int = -1
        self._cached_plat_parts = None
        self._cached_saw_frames = None
        self._cached_spring_frames = None

        def solid(x, y):
            return bool(tilemap.solid_check((x * ts, y * ts)))

        tiles_iter = (
            tilemap.tiles_of_type(SPIKES, FLAMEJET, CRUMBLE, MOVING_PLATFORM, SAWBLADE, SPRING)
            if hasattr(tilemap, "tiles_of_type")
            else tilemap.tilemap.values()
        )
        for tile in tiles_iter:
            kind = tile["type"]
            tx, ty = tile["pos"]
            if kind == SPIKES:
                self._zone((tx, ty), pygame.Rect(spike_box(tx, ty, tile.get("variant", UP), ts)), "spikes", None)
            elif kind == FLAMEJET:
                jet = FlameJet(tile, flame_cells(tx, ty, tile.get("variant", UP), solid), ts)
                self.jets.append(jet)
                for cell in jet.cells:
                    self._zone(cell, pygame.Rect(flame_box(cell, jet.facing, ts)), "flame", jet)
            elif kind == CRUMBLE:
                self._crumble_tiles[f"{int(tx)};{int(ty)}"] = tile
            elif kind == MOVING_PLATFORM:
                self.platforms.append(MovingPlatform(tile, ts))
            elif kind == SAWBLADE:
                self.saws.append(Sawblade(tile, ts))
            elif kind == SPRING:
                pad = SpringPad(tile, ts)
                self.springs.append(pad)
                ix, iy = int(tx), int(ty)
                self._spring_cells.setdefault((ix, iy), []).append(pad)
                # Pre-expand 1-tile neighborhood for O(1) zero-alloc rejection in check_springs
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        self._spring_near.add((ix + dx, iy + dy))

        # Precompute aggregate sweep bounding boxes for O(1) hot-path culling
        self._bound_platforms()

        if self.saws:
            self._s_min_x = min(s.min_x for s in self.saws)
            self._s_max_x = max(s.max_x for s in self.saws)
            self._s_min_y = min(s.min_y for s in self.saws)
            self._s_max_y = max(s.max_y for s in self.saws)
        else:
            self._s_min_x = self._s_max_x = self._s_min_y = self._s_max_y = 0.0

        # Every crumbling block in a fixed order: snapshots name a block by its index
        self.crumble_keys: list[str] = sorted(
            self._crumble_tiles, key=lambda k: (self._crumble_tiles[k]["pos"][0], self._crumble_tiles[k]["pos"][1])
        )
        self._crumble_index: dict[str, int] = {key: i for i, key in enumerate(self.crumble_keys)}
        self.crumble_count = len(self.crumble_keys)

        self.has_renderables: bool = bool(self.jets or self.platforms or self.saws or self.springs)
        self._has_update_work: bool = bool(self.platforms or self.crumble_count)

    def _bound_platforms(self) -> None:
        if self.platforms:
            self._p_min_x = min(p.min_x for p in self.platforms)
            self._p_max_x = max(p.max_x for p in self.platforms)
            self._p_min_y = min(p.min_y for p in self.platforms)
            self._p_max_y = max(p.max_y for p in self.platforms)
        else:
            self._p_min_x = self._p_max_x = self._p_min_y = self._p_max_y = 0

    def hang(self, platforms: list[MovingPlatform]) -> None:
        """Platforms that are no tiles of the map: a boss hangs them in his hall, and draws them himself
        (scripts/guardians/ember.py). They take the place of those hung before."""
        kind = {type(p) for p in platforms}
        self.platforms = [p for p in self.platforms if type(p) not in kind] + platforms
        self._bound_platforms()

    def _zone(self, cell, rect, cause, jet):
        self.zones.setdefault(cell, []).append((rect, cause, jet))

    @property
    def empty(self) -> bool:
        return not self.zones and not self.crumble_count and not self.platforms and not self.saws and not self.springs

    def sync_clock(self, tick: int) -> None:
        """Jump `clock` to `tick` and sync cached platform/saw coordinates (e.g. snapshot restore)."""
        self.clock = int(tick)
        prev = max(0, self.clock - 1)
        for plat in self.platforms:
            plat.sync(self.clock, prev)
        for saw in self.saws:
            saw.sync(self.clock)

    # --- moving platforms -----------------------------------------------------------
    def _carry_entity(self, entity, dx: int, dy: int) -> None:
        """Translate a riding entity by `(dx, dy)` while blocking against static solid tiles."""
        tm = self.tilemap
        if dx != 0:
            entity.pos[0] += dx
            er = entity.rect()
            for rect in tm.physics_rects_around(entity.pos):
                if er.colliderect(rect):
                    if dx > 0:
                        er.right = rect.left
                    else:
                        er.left = rect.right
                    entity.pos[0] = float(er.x)
        if dy != 0:
            entity.pos[1] += dy
            er = entity.rect()
            for rect in tm.physics_rects_around(entity.pos):
                if er.colliderect(rect):
                    if dy > 0:
                        er.bottom = rect.top
                    else:
                        er.top = rect.bottom
                    entity.pos[1] = float(er.y)

    def _carry_rider_list(
        self, riders: list, plat: MovingPlatform, px0: int, py0: int, dx: int, dy: int, carried: set
    ) -> None:
        prev_left = px0
        prev_right = px0 + plat.w_px
        prev_top = py0
        top_lo = prev_top - 1
        top_hi = prev_top + 2
        for ent in riders:
            eid = id(ent)
            if eid in carried:
                continue
            pos = ent.pos
            sz = ent.size
            ex = int(pos[0])
            if ex + sz[0] <= prev_left or ex >= prev_right:
                continue
            eb = int(pos[1]) + sz[1]
            if eb < top_lo or eb > top_hi:
                continue
            # Only carry genuinely standing entities (not fast-falling entities grazing past)
            if not ent.collisions.get("down") and (eb > prev_top + 1 or eb < prev_top or ent.velocity[1] > 0.5):
                continue
            self._carry_entity(ent, dx, dy)
            carried.add(eid)

    def step_platforms(self, entities: Iterable, prev_clock: int, curr_clock: int) -> None:
        """Advance moving platforms from `prev_clock` to `curr_clock` and carry standing entities."""
        if not self.platforms:
            return
        p_min_x = self._p_min_x
        p_max_x = self._p_max_x
        p_min_y = self._p_min_y - 4
        p_max_y = self._p_max_y + 4
        # Filter down to entities actually inside the aggregate platform region
        riders = []
        for e in entities:
            if not e.alive or e.velocity[1] < 0:
                continue
            if getattr(e, "lives", 1) <= 0 or getattr(e, "grapple_point", None) is not None:
                continue
            pos = e.pos
            sz = e.size
            ex = pos[0]
            ey = pos[1]
            if ex + sz[0] <= p_min_x or ex >= p_max_x or ey + sz[1] < p_min_y or ey > p_max_y:
                continue
            riders.append(e)

        carried: set[int] | None = None
        for plat in self.platforms:
            px0, py0, dx, dy = plat.sync(curr_clock, prev_clock)
            if (dx == 0 and dy == 0) or not riders:
                continue
            if carried is None:
                carried = set()
            self._carry_rider_list(riders, plat, px0, py0, dx, dy, carried)

    def carry_ghost(self, entity) -> None:
        """Carry a replay ghost entity by the current tick's platform delta without advancing clock."""
        if not self.platforms or entity.velocity[1] < 0 or getattr(entity, "grapple_point", None) is not None:
            return
        pos = entity.pos
        sz = entity.size
        ex = int(pos[0])
        eb = int(pos[1]) + sz[1]
        for plat in self.platforms:
            dx = plat.last_dx
            dy = plat.last_dy
            if dx == 0 and dy == 0:
                continue
            prev_left = plat.ix - dx
            prev_top = plat.iy - dy
            if ex + sz[0] <= prev_left or ex >= prev_left + plat.w_px:
                continue
            if prev_top - 1 <= eb <= prev_top + 2:
                if entity.collisions.get("down") or (prev_top <= eb <= prev_top + 1 and entity.velocity[1] <= 0.5):
                    self._carry_entity(entity, dx, dy)
                    return

    def landing_platform_top(self, entity_rect: pygame.Rect, prev_bottom: int) -> int | None:
        """Top Y of the highest moving platform `entity_rect` lands on or stands on, else None."""
        if not self.platforms:
            return None
        el = entity_rect.left
        er = entity_rect.right
        eb = entity_rect.bottom
        if er <= self._p_min_x or el >= self._p_max_x or eb < self._p_min_y or prev_bottom > self._p_max_y + 4:
            return None
        tick = self.clock
        best_top: int | None = None
        for plat in self.platforms:
            if er <= plat.min_x or el >= plat.max_x or eb < plat.min_y or prev_bottom > plat.max_y + 4:
                continue
            pr = plat.rect_at(tick)
            if er <= pr.left or el >= pr.right:
                continue
            top = pr.top
            prev_plat_top = top - plat.last_dy
            allow_top = (top if top >= prev_plat_top else prev_plat_top) + 2
            if prev_bottom <= allow_top and eb >= top:
                if best_top is None or top < best_top:
                    best_top = top
        return best_top

    def has_platform_at(self, pos: tuple[float, float], tick: int | None = None) -> bool:
        """True if point `(x, y)` lies inside a moving platform's support top band (for enemy edge AI)."""
        if not self.platforms:
            return False
        px, py = pos[0], pos[1]
        if px < self._p_min_x or px >= self._p_max_x or py < self._p_min_y or py >= self._p_max_y + 4:
            return False
        if tick is None:
            tick = self.clock
        for plat in self.platforms:
            if px < plat.min_x or px >= plat.max_x or py < plat.min_y or py >= plat.max_y + 4:
                continue
            pr = plat.rect_at(tick)
            if pr.left <= px < pr.right and pr.top <= py < pr.bottom + 4:
                return True
        return False

    # --- spring pads ----------------------------------------------------------------
    def check_springs(self, entity, game=None) -> bool:
        """Trigger any spring pad overlapping `entity`. Returns True if launched."""
        near = self._spring_near
        if not near:
            return False
        ts = self.ts
        pos = entity.pos
        tx0 = int(pos[0]) // ts
        ty0 = int(pos[1]) // ts
        # O(1) zero-allocation reject for 99.9% of ticks
        if (tx0, ty0) not in near:
            return False
        rect = entity.rect()
        tick = self.clock
        x0 = rect.left // ts
        x1 = (rect.right - 1) // ts
        y0 = rect.top // ts
        y1 = (rect.bottom - 1) // ts
        cells = self._spring_cells
        for tx in range(x0, x1 + 1):
            for ty in range(y0, y1 + 1):
                pads = cells.get((tx, ty))
                if not pads:
                    continue
                for pad in pads:
                    if pad.rect.colliderect(rect) and pad.trigger(entity, tick, game):
                        return True
        return False

    # --- deadly zones (spikes, flames, sawblades) -----------------------------------
    def lethal(self, rect: pygame.Rect, tick: int | None = None, only: str | None = None) -> str | None:
        """Cause of a hit ("spikes", "flame", "saw") if `rect` touches a deadly zone at
        `tick` (default: now, `clock`), else None. `only`: that cause alone."""
        if tick is None:
            tick = self.clock
        if self.zones and only != "saw":
            ts = self.ts
            for tx in range(rect.left // ts, (rect.right - 1) // ts + 1):
                for ty in range(rect.top // ts, (rect.bottom - 1) // ts + 1):
                    for zone, cause, jet in self.zones.get((tx, ty), ()):
                        if only is not None and cause != only:
                            continue
                        if zone.colliderect(rect) and (jet is None or jet.burning(tick)):
                            return cause
        if self.saws and (only is None or only == "saw"):
            rl, rt, rr, rb = rect.left, rect.top, rect.right, rect.bottom
            if rr > self._s_min_x and rl < self._s_max_x and rb > self._s_min_y and rt < self._s_max_y:
                for saw in self.saws:
                    if saw.hits_box(rl, rt, rr, rb, tick):
                        return "saw"
        return None

    def touching(
        self, rect: pygame.Rect, tick: int | None = None, only: str | None = None
    ) -> "tuple[str, pygame.Rect] | None":
        """(cause, zone) of the deadly zone `rect` touches at `tick`, or None."""
        if tick is None:
            tick = self.clock
        if self.zones and only != "saw":
            ts = self.ts
            for tx in range(rect.left // ts, (rect.right - 1) // ts + 1):
                for ty in range(rect.top // ts, (rect.bottom - 1) // ts + 1):
                    for zone, cause, jet in self.zones.get((tx, ty), ()):
                        if only is not None and cause != only:
                            continue
                        if zone.colliderect(rect) and (jet is None or jet.burning(tick)):
                            return cause, zone
        if self.saws and (only is None or only == "saw"):
            rl, rt, rr, rb = rect.left, rect.top, rect.right, rect.bottom
            if rr > self._s_min_x and rl < self._s_max_x and rb > self._s_min_y and rt < self._s_max_y:
                for saw in self.saws:
                    if saw.hits_box(rl, rt, rr, rb, tick):
                        return "saw", saw.hitbox_at(tick)
        return None

    def saw_hits_box(self, x0: float, y0: float, x1: float, y1: float, tick: int | None = None) -> bool:
        """Fast scalar check whether any sawblade intersects `[x0, x1] x [y0, y1]`."""
        if not self.saws:
            return False
        if x1 <= self._s_min_x or x0 >= self._s_max_x or y1 <= self._s_min_y or y0 >= self._s_max_y:
            return False
        if tick is None:
            tick = self.clock
        for saw in self.saws:
            if saw.hits_box(x0, y0, x1, y1, tick):
                return True
        return False

    def burn_enemies(self, enemies: list, game=None) -> int:
        """Remove enemies standing in a burning flame or hit by a sawblade. Returns how many died.

        Cosmetic death sparks use deterministic angles (never consuming RNGService),
        so headless and rendered runs stay bit-for-bit identical.
        """
        has_jets = bool(self.jets)
        has_saws = bool(self.saws)
        if not (has_jets or has_saws) or not enemies:
            return 0
        tick = self.clock
        s_min_x = self._s_min_x
        s_max_x = self._s_max_x
        s_min_y = self._s_min_y
        s_max_y = self._s_max_y
        dead_enemies = None
        for enemy in enemies:
            pos = enemy.pos
            sz = enemy.size
            x0 = pos[0]
            y0 = pos[1]
            x1 = x0 + sz[0]
            y1 = y0 + sz[1]
            hit = False
            if has_saws and x1 > s_min_x and x0 < s_max_x and y1 > s_min_y and y0 < s_max_y:
                for saw in self.saws:
                    if saw.hits_box(x0, y0, x1, y1, tick):
                        hit = True
                        break
            if not hit and has_jets:
                er = enemy.rect()
                if self.lethal(er, tick, only="flame"):
                    hit = True
            if hit:
                if dead_enemies is None:
                    dead_enemies = []
                dead_enemies.append(enemy)
        if not dead_enemies:
            return 0
        for enemy in dead_enemies:
            enemies.remove(enemy)
            enemy.alive = False
            if game is not None:
                er = enemy.rect()
                sparks = getattr(game, "sparks", None)
                if isinstance(sparks, list):
                    from scripts.spark import Spark

                    cx, cy = er.center
                    for idx in range(10):
                        ang = idx * (math.tau / 10.0) + (tick & 7) * 0.11
                        sparks.append(Spark((cx, cy), ang, 2.0 + (idx % 3) * 0.9))
                from scripts.combat_fx import emit_enemy_death_fx

                emit_enemy_death_fx(game, enemy, impact_vel=(0.0, -1.5))
        return len(dead_enemies)

    # --- tick update ----------------------------------------------------------------
    def update(
        self, players: Iterable, game=None, enemies: Iterable = (), occupants: Iterable | None = None
    ) -> Sequence[str]:
        """Advance one tick: the clock, moving platforms (carrying riders), saw caches,
        and crumbling blocks (`step_crumbles`). Returns the keys of the blocks
        `players` cracked in this tick."""
        prev_clock = self.clock
        self.clock += 1
        curr_clock = self.clock

        player_list = None
        if self.platforms:
            if enemies:
                player_list = list(players)
                self.step_platforms(player_list + list(enemies), prev_clock, curr_clock)
            else:
                self.step_platforms(players, prev_clock, curr_clock)

        if not self.crumble_count:
            return ()
        if player_list is None:
            player_list = list(players)
        return self.step_crumbles(player_list, game, occupants)

    # --- crumbling blocks -------------------------------------------------------------
    def step_crumbles(self, players: Sequence, game=None, occupants: Iterable | None = None) -> Sequence[str]:
        """One tick of the crumbling blocks at `clock`: crack the blocks `players`
        stand on, let the due ones come back once none of `occupants` (default:
        `players`) is inside, and show the result in the tilemap. Returns the
        keys cracked in this tick."""
        cracked = self._crack_under(players)
        self.settle_crumbles(game, players if occupants is None else occupants)
        return cracked

    def _crack_under(self, players: Sequence) -> Sequence[str]:
        tm = self.tilemap.tilemap
        ts = self.ts
        crumble_tiles = self._crumble_tiles
        cracked: list[str] | None = None
        for p in players:
            if not p.collisions.get("down"):
                continue
            r = p.rect()
            for x in (r.left, r.right - 1):
                key = f"{x // ts};{r.bottom // ts}"
                if key in crumble_tiles and key not in self.cracks and key in tm:
                    self.cracks[key] = Crack(self.clock)
                    if cracked is None:
                        cracked = []
                    cracked.append(key)
        return cracked or ()

    def _return_due(self, occupants: Sequence) -> None:
        clock = self.clock
        ts = self.ts
        due = [key for key, crack in self.cracks.items() if not crack.held and clock >= crack.back]
        for key in due:
            pos = self._crumble_tiles[key]["pos"]
            rect = pygame.Rect(pos[0] * ts, pos[1] * ts, ts, ts)
            if any(rect.colliderect(p.rect()) for p in occupants):
                continue  # wait until nobody stands inside it
            del self.cracks[key]

    def settle_crumbles(self, game=None, occupants: Iterable | None = None) -> None:
        """Show every crumbling block as `cracks` say at `clock`: cracked, fallen
        (out of the tilemap) or whole. With `occupants`, the blocks due back come
        back first, unless one of them is inside. With `game`, a block that falls
        throws its rubble and sparks and plays the crumble sound."""
        if not self.cracks and not self.fallen and not self._cracked:
            return
        if occupants is not None and self.cracks:
            self._return_due(list(occupants))
        clock = self.clock
        broke = False
        for key, crack in self.cracks.items():
            if clock >= crack.fall:
                if key not in self.fallen:
                    # Rubble and sound only while it falls, not for a late correction
                    falling = clock < crack.back
                    self._take_out(key, game if falling else None)
                    broke = broke or falling
            else:
                if key in self.fallen:
                    self._put_back(key)  # clock went back (client replay)
                if key not in self._cracked:
                    self._crumble_tiles[key]["variant"] = 1
                    self._cracked.add(key)
        # Every block shown cracked or fallen without a crack left is whole again
        if len(self.fallen) + len(self._cracked) > len(self.cracks):
            for key in [k for k in self.fallen if k not in self.cracks]:
                self._put_back(key)
            for key in [k for k in self._cracked if k not in self.cracks]:
                self._crumble_tiles[key]["variant"] = 0
                self._cracked.discard(key)
        audio = getattr(game, "audio", None)
        if broke and audio is not None:
            audio.play("crumble")  # once, however many blocks give way together

    def _take_out(self, key: str, game=None) -> None:
        tile = self._crumble_tiles[key]
        if self.tilemap.tilemap.pop(key, None) is not None and hasattr(self.tilemap, "_cache_remove_tile"):
            self.tilemap._cache_remove_tile(tile)
        tile["variant"] = 0
        self._cracked.discard(key)
        self.fallen[key] = tile
        if game is not None and hasattr(game, "sparks"):
            from scripts import dust
            from scripts.effects_util import spawn_hit_sparks

            ts = self.ts
            spawn_hit_sparks(game, ((tile["pos"][0] + 0.5) * ts, (tile["pos"][1] + 0.5) * ts), count=6)
            frames = getattr(game, "assets", {}).get(CRUMBLE)
            rect = pygame.Rect(tile["pos"][0] * ts, tile["pos"][1] * ts, ts, ts)
            dust.rubble(game, rect, frames[0] if frames else None)

    def _put_back(self, key: str) -> None:
        tile = self.fallen.pop(key)
        tile["variant"] = 0
        self.tilemap.tilemap[key] = tile
        if hasattr(self.tilemap, "_cache_add_tile"):
            self.tilemap._cache_add_tile(tile)

    def crumble_state(self) -> list[list[int]]:
        """`[[index, start], ...]` of every block stepped on (cracked or fallen),
        by index into `crumble_keys`: what a snapshot carries."""
        index = self._crumble_index
        return sorted([index[key], crack.start] for key, crack in self.cracks.items())

    def load_crumble_state(self, entries: Iterable, server_clock: int | None = None) -> None:
        """Take the cracks of a snapshot (`crumble_state`) in place of the own ones;
        `settle_crumbles()` shows them. A multiplayer client passes the snapshot's
        clock as `server_clock`: a block the server kept away past its `back` (a
        player was inside) then waits for the server instead of coming back on its own."""
        keys = self.crumble_keys
        self.cracks = {}
        for index, start in entries:
            if 0 <= index < len(keys):
                crack = Crack(int(start))
                crack.held = server_clock is not None and crack.back <= server_clock
                self.cracks[keys[index]] = crack

    def predict_crack(self, key: str, start: int) -> None:
        """Multiplayer client: the local player cracked `key` at `start` in an
        input the server has not run yet (the snapshot's cracks win)."""
        if key in self._crumble_tiles and key not in self.cracks:
            self.cracks[key] = Crack(start)

    def restore(self) -> None:
        """Put every fallen or cracking block back whole and reset cosmetic spring timers (respawn)."""
        self.cracks.clear()
        self.settle_crumbles()
        for pad in self.springs:
            pad.triggered_at = -1000

    # --- drawing --------------------------------------------------------------------
    def _ensure_render_assets(self, assets: dict | None) -> None:
        aid = id(assets) if assets is not None else 0
        if aid == self._cached_assets_id:
            return
        self._cached_assets_id = aid
        if assets is None:
            self._cached_plat_parts = None
            self._cached_saw_frames = None
            self._cached_spring_frames = None
            return
        self._cached_plat_parts = assets.get("moving_platform_body") if self.platforms else None
        self._cached_saw_frames = assets.get("sawblade_spin") if self.saws else None
        self._cached_spring_frames = assets.get("spring_anim") if self.springs else None

    def render(self, surf: pygame.Surface, offset=(0, 0), tick: int | None = None, assets: dict | None = None) -> None:
        """Draw flames, moving platforms, patrolling sawblades, and animated springs.
        Reads nothing but `tick` and `assets`: no RNG, so drawing never changes the game."""
        if not self.has_renderables:
            return
        if tick is None:
            tick = self.clock
        if assets is None:
            game = getattr(self.tilemap, "game", None)
            assets = getattr(game, "assets", None) if game is not None else None
        self._ensure_render_assets(assets)
        ox, oy = offset[0], offset[1]
        w, h = surf.get_size()

        if self.platforms:
            self._render_platforms(surf, ox, oy, w, h, tick)
        if self.springs:
            self._render_springs(surf, ox, oy, w, h, tick)
        if self.saws:
            self._render_saws(surf, ox, oy, w, h, tick)
        if self.jets:
            ts = self.ts
            reach = (FLAME_REACH + 1) * ts
            for jet in self.jets:
                jx, jy = jet.pos[0] * ts - ox, jet.pos[1] * ts - oy
                if jx < -reach or jy < -reach or jx > w + reach or jy > h + reach:
                    continue
                state = jet.state(tick)
                if state == "off":
                    continue
                if state == "warn":
                    self._draw_warn(surf, jet, offset, tick)
                else:
                    self._draw_flame(surf, jet, offset, tick)

    def _draw_track(self, surf: pygame.Surface, x0: int, y0: int, x1: int, y1: int) -> None:
        """Draw the taut rope the way runs along, with a knot at each end."""
        gpu_renderer.draw_line(surf, ROPE_DARK, (x0, y0), (x1, y1), 3)
        gpu_renderer.draw_line(surf, ROPE_LIGHT, (x0, y0), (x1, y1), 1)
        for bx, by in ((x0, y0), (x1, y1)):
            surf.fill(ROPE_DARK, (bx - 2, by - 2, 5, 5))
            surf.fill(ROPE_LIGHT, (bx - 1, by - 1, 3, 3))

    def _render_platforms(self, surf: pygame.Surface, ox: float, oy: float, w: int, h: int, tick: int) -> None:
        if self._p_max_x < ox - 8 or self._p_min_x > ox + w + 8 or self._p_max_y < oy - 8 or self._p_min_y > oy + h + 8:
            return
        parts = self._cached_plat_parts
        for plat in self.platforms:
            if plat.max_x < ox - 8 or plat.min_x > ox + w + 8 or plat.max_y < oy - 8 or plat.min_y > oy + h + 8:
                continue
            if plat.dx_px != 0.0 or plat.dy_px != 0.0:
                hw = plat.w_px // 2
                hh = plat.h_px // 2
                tx0 = int(plat.x0 + hw - ox)
                ty0 = int(plat.y0 + hh - oy)
                tx1 = int(plat.x0 + plat.dx_px + hw - ox)
                ty1 = int(plat.y0 + plat.dy_px + hh - oy)
                self._draw_track(surf, tx0, ty0, tx1, ty1)
            pr = plat.rect_at(tick)
            px = int(pr.x - ox)
            py = int(pr.y - oy)
            body = _assemble_platform_surface(plat.width_tiles, parts, self.ts)
            surf.blit(body, (px, py))

    def _render_saws(self, surf: pygame.Surface, ox: float, oy: float, w: int, h: int, tick: int) -> None:
        if (
            self._s_max_x < ox - 12
            or self._s_min_x > ox + w + 12
            or self._s_max_y < oy - 12
            or self._s_min_y > oy + h + 12
        ):
            return
        frames = self._cached_saw_frames
        frame = frames[(tick // 3) % len(frames)] if frames else None
        fw_half = frame.get_width() // 2 if frame is not None else 0
        fh_half = frame.get_height() // 2 if frame is not None else 0
        for saw in self.saws:
            if saw.max_x < ox - 12 or saw.min_x > ox + w + 12 or saw.max_y < oy - 12 or saw.min_y > oy + h + 12:
                continue
            if saw.dx_px != 0.0 or saw.dy_px != 0.0:
                tx0 = int(saw.cx0 - ox)
                ty0 = int(saw.cy0 - oy)
                tx1 = int(saw.cx0 + saw.dx_px - ox)
                ty1 = int(saw.cy0 + saw.dy_px - oy)
                self._draw_track(surf, tx0, ty0, tx1, ty1)
            cx, cy = saw.center_at(tick)
            sx = int(round(cx - ox))
            sy = int(round(cy - oy))
            if frame is not None:
                surf.blit(frame, (sx - fw_half, sy - fh_half))
            else:
                gpu_renderer.draw_circle(surf, SAW_STEEL, (sx, sy), saw.radius + 2)
                gpu_renderer.draw_circle(surf, SAW_DARK, (sx, sy), saw.radius, 1)
                gpu_renderer.draw_circle(surf, SAW_HUB, (sx, sy), 2)

    def _render_springs(self, surf: pygame.Surface, ox: float, oy: float, w: int, h: int, tick: int) -> None:
        ts = self.ts
        frames = self._cached_spring_frames
        has_frames = frames is not None and len(frames) >= 12
        for pad in self.springs:
            px = pad.tile_pos[0] * ts - ox
            py = pad.tile_pos[1] * ts - oy
            if px < -ts or py < -ts or px > w + ts or py > h + ts:
                continue
            age = tick - pad.triggered_at
            if 0 <= age < 3:
                state_idx = 1
            elif 3 <= age < 11:
                state_idx = 2
            elif 11 <= age < SPRING_ANIM_FRAMES:
                state_idx = 1 if (age // 2) % 2 == 0 else 0
            else:
                state_idx = 0
            if has_frames and frames is not None:
                surf.blit(frames[pad.facing * 3 + state_idx], (int(px), int(py)))
            else:
                r = pad.rect
                rx, ry = int(r.x - ox), int(r.y - oy)
                stretch = 3 if state_idx == 2 else (-2 if state_idx == 1 else 0)
                if pad.facing == UP:
                    surf.fill(DRUM_FOOT, (rx, ry + r.h - 3, r.w, 3))
                    surf.fill(DRUM_BODY, (rx + 3, ry + 3 - stretch, r.w - 6, max(2, r.h - 6 + stretch)))
                    surf.fill(DRUM_SKIN, (rx, ry - stretch, r.w, 3))
                else:
                    surf.fill(DRUM_SKIN, (rx, ry, r.w, r.h))

    def _mouth(self, jet: FlameJet, offset) -> tuple:
        """Screen px of the middle of the nozzle's open side."""
        ts = self.ts
        dx, dy = FACING.get(jet.facing, FACING[UP])
        cx = jet.pos[0] * ts + ts / 2 + dx * ts / 2 - offset[0]
        cy = jet.pos[1] * ts + ts / 2 + dy * ts / 2 - offset[1]
        return cx, cy

    def _draw_warn(self, surf, jet: FlameJet, offset, tick: int) -> None:
        dx, dy = FACING.get(jet.facing, FACING[UP])
        cx, cy = self._mouth(jet, offset)
        for i in range(3):
            # puffs drift out of the mouth and flicker on alternate frames
            t = (tick // 3 + i * 2) % 6
            if (tick + i) % 2:
                continue
            px, py = cx + dx * (t + 1) + (i - 1) * 2 * abs(dy), cy + dy * (t + 1) + (i - 1) * 2 * abs(dx)
            color = FLAME_OUTER if t < 2 else SMOKE
            surf.fill(color, (int(px), int(py), 2, 2))

    def _draw_flame(self, surf, jet: FlameJet, offset, tick: int) -> None:
        if not jet.cells:
            return
        dx, dy = FACING.get(jet.facing, FACING[UP])
        length = len(jet.cells) * self.ts
        cx, cy = self._mouth(jet, offset)
        img = _flame_picture(jet.facing, length, tick // 2 % FLAME_STEPS)
        w, h = img.get_size()
        x = cx - w / 2 if dy else cx if dx > 0 else cx - w
        y = cy - h / 2 if dx else cy if dy > 0 else cy - h
        surf.blit(img, (int(x), int(y)))
