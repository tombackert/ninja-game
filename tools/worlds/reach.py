"""How far the ninja gets from one spot with a jump: with and without a dash.

The editor shows it at the mouse (J), so a gap can be measured while it is drawn.
It is the planner's physics (tools/worlds/physics.py) with a fan of inputs: left
and right, the key held for shorter and longer, a dash early, at the top or late.
Wall kicks are not in it: what they reach depends on what stands around.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tools.worlds import physics as ph

TS = ph.TS
FRAMES = 130  # a jump with a dash is over by then
HOLDS = (6, 14, 22, 32, FRAMES)  # frames the run key is held
DASHES = (4, 14, 24, 34)
MAX_DROP = 14 * TS  # a fall that deep is no jump any more


@dataclass
class Reach:
    start: tuple  # tile
    jump: list = field(default_factory=list)  # paths of the ninja's middle, px
    dash: list = field(default_factory=list)
    stands: dict = field(default_factory=dict)  # tile he can land on -> "jump" or "dash"


def standing(solids, tile: tuple, look: int = 40) -> tuple | None:
    """The first tile at or under `tile` with ground to stand on."""
    x, y = tile
    if (x, y) in solids:
        return None
    for down in range(look):
        if (x, y + down + 1) in solids:
            return x, y + down
    return None


def reach_from(tile: tuple, solids) -> Reach:
    """Every jump of the fan from standing on `tile`."""
    out = Reach(tile)
    x, y = tile
    for way in (-1, 1):
        # at the edge of the tile he jumps towards
        s = ph.spawn_state(x * TS + (8 if way > 0 else 0), y * TS + 1)
        for _ in range(4):  # settle on the ground
            s, _down, _dead = ph.apply_frame(s, 0, False, False, solids)
        for hold in HOLDS:
            path = _fly(s, way, hold, None, solids, out, "jump")
            out.jump.append(path)
        for at in DASHES:
            path = _fly(s, way, FRAMES, at, solids, out, "dash")
            out.dash.append(path)
    return out


def _fly(s: tuple, way: int, hold: int, dash_at: int | None, solids, out: Reach, kind: str) -> list:
    path = [(s[ph.X] + 4, s[ph.Y] + 7)]
    y0 = s[ph.Y]
    for i in range(FRAMES):
        s, down, dead = ph.apply_frame(s, way if i < hold else 0, i == 0, i == dash_at, solids)
        px, py = s[ph.X] + 4, s[ph.Y] + 7
        path.append((px, py))
        if dead or py - y0 > MAX_DROP:
            break
        if down and i > 3:
            spot = (int(px // TS), int(py // TS))
            if out.stands.get(spot) != "jump":
                out.stands[spot] = kind
            break
    return path


__all__ = ["Reach", "reach_from", "standing"]
