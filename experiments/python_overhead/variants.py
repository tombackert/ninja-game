"""What-if variants for probe.py: each patches the running game (never the
files) to measure what an idea would save, or the most it could save.

A "ceiling" variant removes the work an idea would move elsewhere (to a
shader, to a cache, to bake time): the frame cannot get faster than that,
and the real version also pays for its replacement.
"""

from __future__ import annotations

import gc
import importlib
from typing import Callable, Dict

_APPLIED: list[str] = []


def _noop(*_a, **_k):
    return None


def _patch(module: str, cls: str, method: str, fn) -> None:
    owner = getattr(importlib.import_module(module), cls)
    setattr(owner, method, fn)


def ai_lod(n: int) -> Callable[[], None]:
    """#1 Enemy AI at 1/n rate: decide() every n-th update of an enemy,
    staggered by its id; physics and collision still run every tick. On the
    other ticks the enemy keeps its last walking intent and does not shoot,
    jump or throw. Changes behavior: the timers decide() counts down
    (aim, cooldown, walk) run n times slower, so this measures cost only."""

    def apply() -> None:
        behaviors = importlib.import_module("scripts.ai.behaviors")
        for obj in list(vars(behaviors).values()):
            if not isinstance(obj, type) or "decide" not in obj.__dict__:
                continue
            orig = obj.__dict__["decide"]

            def decide(self, entity, context, _orig=orig):
                k = getattr(entity, "_lod_k", 0)
                entity._lod_k = k + 1
                last = getattr(entity, "_lod_last", None)
                if last is None or (k + entity.id) % n == 0:
                    d = _orig(self, entity, context)
                    entity._lod_last = d.get("movement", (0, 0))
                    return d
                return {"movement": last}

            obj.decide = decide

    return apply


def no_post() -> None:
    """#3 ceiling: post-processing in one shader. Drops grade, the lit
    worlds' light pool and glows, open worlds' glows, vignette and the
    silhouette outline pass (lights are still collected: a shader needs
    them as uniforms). A real shader pass adds back ~1 full-window draw."""
    _patch("scripts.atmosphere", "Atmosphere", "grade_level", _noop)
    _patch("scripts.atmosphere", "Atmosphere", "apply_lit_post", _noop)
    _patch("scripts.atmosphere", "Atmosphere", "render_glows", _noop)
    _patch("scripts.atmosphere", "Atmosphere", "apply_vignette", _noop)
    _patch("scripts.gpu_renderer", "GPUSurface", "draw_outline_from", _noop)


def no_anim_update() -> None:
    """#4 ceiling: sway and waves animated on the GPU from a time uniform.
    Drops the foliage/living-decor update and the water wave update."""
    _patch("scripts.atmosphere", "Atmosphere", "update_foliage", _noop)
    _patch("scripts.water", "WaterRenderer", "update", _noop)


def no_lights() -> None:
    """#5/#6 ceiling: all per-frame light work (collect, glows, pool) gone."""
    _patch("scripts.atmosphere", "Atmosphere", "collect_lights", lambda self, game: [])
    _patch("scripts.atmosphere", "Atmosphere", "render_glows", _noop)
    _patch("scripts.atmosphere", "Atmosphere", "apply_lit_post", _noop)


def hud_timer_only() -> None:
    """#7 ceiling: a cached HUD that only redraws the speedrun timer each frame."""
    hud = importlib.import_module("scripts.hud")
    cls = next(c for c in vars(hud).values() if isinstance(c, type) and "_render_timer_card" in c.__dict__)

    def render(self, game, surface):
        r = self._render_timer_card(game, surface)
        self.last_rects = [r] if r is not None else []
        return r

    cls.render = render


def low_quality() -> None:
    """#9: one quality step down, gameplay untouched: no foliage or living
    decor (draw and update), no ambient motes, no glows."""
    no_anim_update()
    _patch("scripts.atmosphere", "Atmosphere", "render_foliage", _noop)
    _patch("scripts.atmosphere", "Atmosphere", "render_back", _noop)
    _patch("scripts.atmosphere", "Atmosphere", "render_front", _noop)
    _patch("scripts.atmosphere", "Atmosphere", "render_glows", _noop)


def gc_freeze() -> None:
    """#8: marker only; probe.play_slice collects and freezes the heap after
    each level start (gc.freeze), as a level load would."""


VARIANTS: Dict[str, Callable[[], None]] = {
    "ai_lod2": ai_lod(2),
    "ai_lod4": ai_lod(4),
    "no_post": no_post,
    "no_anim_update": no_anim_update,
    "no_lights": no_lights,
    "hud_timer_only": hud_timer_only,
    "low_quality": low_quality,
    "gc_freeze": gc_freeze,
}


def apply(names: str) -> list[str]:
    for name in filter(None, names.split(",")):
        VARIANTS[name]()
        _APPLIED.append(name)
    return list(_APPLIED)


def applied(name: str) -> bool:
    return name in _APPLIED


class GcWatch:
    """Collections per generation and their pause times (gc.callbacks)."""

    def __init__(self) -> None:
        self.pauses: dict[int, list[float]] = {0: [], 1: [], 2: []}
        self._t = 0.0
        import time

        self._clock = time.perf_counter

    def __call__(self, phase, info) -> None:
        if phase == "start":
            self._t = self._clock()
        else:
            self.pauses[info["generation"]].append((self._clock() - self._t) * 1000)

    def reset(self) -> None:
        for v in self.pauses.values():
            v.clear()

    def install(self) -> None:
        gc.callbacks.append(self)
