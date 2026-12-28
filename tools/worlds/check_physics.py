"""Verify tools/worlds/physics.py against the real game, frame by frame.

Plays random inputs on real maps with the real `Game` / `Player` (headless)
and the replica side by side, and fails on the first frame where position,
velocity or any movement state differs. With --route both are put down at
a random point of the level's planned route every 300 frames, so the
random player also reaches what lies far from the spawn (currents, say).

Usage:
    python -m tools.worlds.check_physics [--maps 8 9 10] [--frames 20000] [--route]
"""

from __future__ import annotations

import argparse
import os
import random
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

from tools.worlds import physics as ph  # noqa: E402


def real_state(p) -> tuple:
    return (
        p.pos[0],
        p.pos[1],
        p.velocity[0],
        p.velocity[1],
        p.air_time,
        p.jumps,
        p.wall_slide,
        p.dashing,
        p.flip,
        p.last_movement[0],
        p.breath,
        p.swim_cooldown,
        p.kick_side,
        p.kick_y,
    )


def set_state(p, s: tuple) -> None:
    """Put the real player into replica state `s`."""
    p.pos = [s[ph.X], s[ph.Y]]
    p.velocity = [s[ph.VX], s[ph.VY]]
    p.air_time, p.jumps, p.wall_slide, p.dashing, p.flip = s[ph.AIR : ph.LASTM]
    p.last_movement = (s[ph.LASTM], 0)
    p.breath, p.swim_cooldown, p.kick_side, p.kick_y = s[ph.BREATH : ph.CLOCK]
    p.collisions = {"up": False, "down": s[ph.AIR] == 0, "right": False, "left": False}


def route_states(map_id, solids) -> list:
    """Replica state after every frame of the level's planned route."""
    from tools.worlds.route import load_plan

    data = load_plan(map_id)
    states = [ph.spawn_state(*data["spawn"], solids)]
    for m, j, d in data["frame_list"]:
        states.append(ph.apply_frame(states[-1], m, j, d, solids)[0])
    return states


def check_map(game, map_id, frames: int, seed: int, route: bool = False) -> int:
    game.load_level(map_id)
    solids = ph.Terrain(ph.solids_from_map(game.tilemap.tilemap), game.tilemap.water)
    spots = route_states(map_id, solids) if route else []
    return compare(game, f"map {map_id}", solids, frames, seed, spots)


def compare(game, name: str, solids, frames: int, seed: int, spots: list = ()) -> int:
    """Play random keys in the level that `game` has loaded, in the game and in the replica,
    now and then from one of the states `spots`. Returns 1 at the first difference."""
    # The replica knows movement only: no stomps and hits that throw the player and no
    # crumbling blocks that fall (they are solid tiles to it)
    game.enemies.clear()
    timed = solids.moves
    if solids.things:
        game.hazards.crumble_count = 0
    else:
        game.hazards = None
    p = game.player

    def now() -> tuple:
        return (*real_state(p), game.hazards.clock) if timed else real_state(p)

    s = now()
    rng = random.Random(seed)
    m, hold = 0, 0
    wet = currents = ridden = thrown = 0
    for f in range(frames):
        if spots and f % 300 == 0:
            game.dead = 0
            s = rng.choice(spots)
            set_state(p, s)
            if timed:
                game.hazards.sync_clock(s[ph.CLOCK])
        if hold <= 0:
            m = rng.choice((-1, 0, 1, 1, -1))
            hold = rng.randint(1, 40)
        hold -= 1
        jump = rng.random() < 0.06
        dash = rng.random() < 0.01
        # Real game: key presses (KeyboardManager), then Game.step()
        if jump:
            p.jump()
        if dash:
            p.dash()
        game.movement = [m < 0, m > 0]
        if solids.things:
            p.invulnerable = 2  # a saw or a spike is not to throw the player: the replica says when it kills
        game.step()
        s, down, dead = ph.apply_frame(s, m, jump, dash, solids)
        wet += p.water is not None
        currents += bool(p.water)
        under = (int(p.pos[0]) // 16, int(p.pos[1] + 15) // 16), (int(p.pos[0] + 7) // 16, int(p.pos[1] + 15) // 16)
        ridden += down and not any(c in solids for c in under)
        thrown += abs(p.velocity[1]) > 3.2 and p.air_time == 5
        r = now()
        if r != s:
            print(f"{name} frame {f}: MISMATCH\n real    {r}\n replica {s}")
            return 1
        if dead or game.dead:
            # Respawn both at the spawn point, as the game does
            game.dead = 0
            p.pos = list(p.respawn_pos)
            p.velocity = [0, 0]
            p.air_time = 0
            p.breath = ph.BREATH_FRAMES
            s = now()
    met = [f"{n} of them {what}" for n, what in ((wet, "in water"), (currents, "in a current")) if wet]
    met += [f"{n} {what}" for n, what in ((ridden, "on a platform"), (thrown, "thrown by a spring")) if solids.things]
    print(f"{name}: {frames} frames identical" + (f" ({', '.join(met)})" if met else ""))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--maps", nargs="+", default=["8", "9", "10"])
    ap.add_argument("--frames", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--route", action="store_true", help="also start from points of the planned route")
    args = ap.parse_args()

    from game import Game

    game = Game(fullscreen=False)
    fails = 0
    for i, map_id in enumerate(args.maps):
        fails += check_map(game, map_id, args.frames, args.seed + i, args.route)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
