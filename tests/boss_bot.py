"""A scripted ninja for the boss fight (tests/test_boss.py), with the moves every
player has from the start: run, jump and dash. It sees what a player sees and
answers `delay` frames late."""

from collections import deque

from scripts.boss import W


class BossBot:
    def __init__(self, game, delay: int = 12):
        self.game, self.delay = game, delay
        self.seen: deque = deque(maxlen=delay + 1)

    def _look(self) -> dict:
        b = self.game.boss
        waves = [(w.x, w.direction) for w in b.waves]
        fires = [f.x for f in b.flames]
        return {"state": b.state, "x": b.x, "to": b.jump[1], "flip": b.flip, "waves": waves, "fires": fires}

    def act(self) -> None:
        """Set this frame's input."""
        g = self.game
        b, p = g.boss, g.player
        self.seen.append(self._look())
        old, now = self.seen[0], self._look()
        x = p.rect().centerx
        state = old["state"]
        mid = b.arena.centerx
        go = 0
        if state in ("wait", "gone"):
            go = 1
        elif state == "dazed":
            go = 1 if old["x"] > x else -1
            if abs(old["x"] - x) < 70 and p.collisions["down"] and not p.dashing:
                p.flip = go < 0
                p.dash()
        elif state == "leap" and abs(old["to"] - x) < 60:
            go = -1 if x < old["to"] else 1  # off the marked spot ...
            if (go < 0 and x < b.arena.left + 40) or (go > 0 and x > b.arena.right - 40):
                go = -go  # ... but not into a corner
        elif state in ("charge", "wind_up", "turn"):
            side = -1 if old["flip"] else 1
            gap = (x - now["x"]) * side
            if state == "charge" and 0 < gap < 74 and not p.dashing:
                p.flip = side > 0  # through him
                p.dash()
        elif state == "call" or old["fires"]:  # to the nearest spot between the sparks
            free = [
                spot
                for spot in range(b.arena.left + 10, b.arena.right - 10, 2)
                if all(abs(spot - f) >= 14 for f in old["fires"]) and abs(spot - old["x"]) > 28
            ]
            spot = min(free, key=lambda s: abs(s - x), default=x)
            go = 0 if abs(spot - x) < 2 else 1 if spot > x else -1
        elif state in ("rest", "recover", "aim", "crouch", "hop") and abs(x - mid) > 40:
            go = 1 if x < mid else -1
        for wx, direction in now["waves"]:
            gap = (x - wx) * direction
            if 0 < gap < 34 and p.collisions["down"]:
                p.jump()
        g.movement = [go < 0, go > 0]


def fight(game, delay: int = 12, frames: int = 9000):
    """Play from the way in until he is beaten or the ninja has no life left;
    returns the frames it took, or None."""
    bot = BossBot(game, delay)
    boss = game.boss
    game.player.pos[:] = [boss.arena.left + 8.0, boss.arena.bottom - 15.0]
    for frame in range(frames):
        bot.act()
        game.step()
        if boss.state == "gone":
            return frame
        if game.dead or game.player.lives <= 0:
            return None
    return None


__all__ = ["BossBot", "W", "fight"]
