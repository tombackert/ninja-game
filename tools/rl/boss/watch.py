"""Film a fight of the boss trial, drawn by the game's own renderer (needs ffmpeg).

python -m tools.rl.boss.watch mixed good --seed 3 --out out/boss/mixed.mp4
"""

from __future__ import annotations

import argparse
import subprocess

import numpy as np
import pygame


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("boss")
    ap.add_argument("ninja")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--level", type=float, default=1.0)
    ap.add_argument("--caption", default="")
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--out", default="out/boss/fight.mp4")
    args = ap.parse_args()

    from scripts.boss_policy import KINDS, PolicyBrain
    from scripts.renderer import Renderer
    from tools.rl.boss.fight import game, play
    from tools.rl.boss.measure import Player
    from tools.rl.boss.ninjas import make

    g = game()
    g.player.FEEDBACK = True
    size = (1280, 720)
    out = pygame.Surface(size)
    renderer = Renderer(show_perf=False)
    font = pygame.font.Font("data/font.ttf", 24)
    enc = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1280x720", "-r", "30"]
        + ["-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-crf", "21", args.out],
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
        if frames % 2 or frames > args.seconds * 60:
            return
        renderer.render(g, out)
        if args.caption:
            for shift, color in ((2, (0, 0, 0)), (0, (255, 255, 255))):
                text = font.render(args.caption, False, color)
                out.blit(text, (size[0] / 2 - text.get_width() / 2 + shift, 72 + shift))
        pipe.write(pygame.image.tobytes(out, "RGB"))

    brain = None
    if args.boss in KINDS:
        brain = PolicyBrain(args.boss, args.seed, args.level)
    result = play(
        args.boss, make(args.ninja, args.seed, Player.load(args.ninja, args.seed)), brain, tick, seed=args.seed
    )
    pipe.close()
    enc.wait()
    print(args.out, {k: result[k] for k in ("win", "frames", "lives", "hp")}, np.round(frames / 60, 1), "s")


if __name__ == "__main__":
    main()
