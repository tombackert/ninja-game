"""Film a fight against a guardian, drawn by the game's own renderer (needs ffmpeg).

python -m tools.rl.boss.watch deep_warden --ninja good --seed 3 --out out/boss/fight.mp4
"""

from __future__ import annotations

import argparse
import os
import subprocess

import pygame


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("kind")
    ap.add_argument("--ninja", default="good", help="beginner, average, good, masher or ninja_<kind>")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--seconds", type=float, default=120)
    ap.add_argument("--start", type=float, default=0, help="seconds to leave out")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--out", default="out/boss/fight.mp4")
    args = ap.parse_args()

    from tools.trailer import Studio

    studio = Studio(hd=True)  # (first: it opens the GPU's window, off screen)
    from scripts.renderer import Renderer
    from tools.rl.boss.fight import game, play
    from tools.rl.boss.measure import Player
    from tools.rl.boss.ninjas import make

    g = game(args.kind)
    out = pygame.Surface(tuple(int(v) for v in args.size.split("x")))
    renderer = Renderer(show_perf=False)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    enc = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", args.size, "-r", "30"]
        + [
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "20",
            "-vf",
            "scale=1280:-2",
            args.out,
        ],
        stdin=subprocess.PIPE,
    )
    assert enc.stdin is not None
    pipe = enc.stdin
    frames = 0

    def tick(lost: int, struck: int) -> None:
        nonlocal frames
        frames += 1
        g.particle_system.update()
        g.transition = 0  # (no iris)
        g.update_camera()
        if frames % 2 or not args.start * 60 < frames <= (args.start + args.seconds) * 60:
            return
        studio.paint(lambda surface: renderer.render(g, surface), out)
        pipe.write(pygame.image.tobytes(out, "RGB"))

    tick.feedback = True  # type: ignore[attr-defined]
    ninja = make(args.ninja, args.seed, Player.load(args.ninja, args.seed), args.kind)
    result = play(args.kind, ninja, None, tick, seed=args.seed)
    pipe.close()
    enc.wait()
    print(args.out, {k: result[k] for k in ("win", "frames", "lives", "hp")}, round(frames / 60, 1), "s")


if __name__ == "__main__":
    main()
