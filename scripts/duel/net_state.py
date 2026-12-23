"""Shadow Duel over the network, as the players see it.

The host's server runs the duel (scripts/duel/net_game.py). This state is
one player's window onto it: it sends the keys of the player at the
keyboard, the same keys as the duel against the AI (`duel_key`), and draws
the state the server sends every tick with the duel's own renderer, sounds
and effects (DuelGameState). Nothing is predicted: what is drawn is what
the server ran, a few frames late.

MultiplayerGameState connects to the host and hands its client over to
this state once the server says it runs a duel, the host's own client the
same way. The host picks the arena (left / right while waiting or after a
match) and starts the rematch (ENTER).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import pygame

from scripts import bindings
from scripts.duel.arena import ARENAS
from scripts.duel.duel_state import (
    MOUSE_PRESSES,
    DuelGameState,
    _render_text,
    controls_legend,
    duel_key,
    leave_key,
    leave_label,
)
from scripts.duel.net_game import FIGHTER_FIELDS, PHASE_WAITING, PROJECTILE_FIELDS
from scripts.duel.sim import DuelProjectile
from scripts.input_glyphs import LegendItem
from scripts.menu_theme import ACCENT_RIM, PANEL_BG_DEEP, READY_CYAN, TEXT_MUTED, TEXT_PRIMARY, draw_card

# States waiting to be drawn beyond which the oldest are skipped: bounds the
# delay a burst of late packets adds to the picture
MAX_BACKLOG = 3


class DuelNetGameState(DuelGameState):
    """One player's view of a network duel: their keys out, the server's duel in."""

    name = "DuelNetGameState"

    def __init__(
        self,
        client: Any,
        *,
        host_process: Any = None,
        host_ip: Optional[str] = None,
        host_code: Optional[str] = None,
    ) -> None:
        self._client = client
        self._host_process = host_process
        self._host_ip = host_ip
        self._host_code = host_code
        super().__init__(arena_id=client.level, best_of=3)
        self.me = None  # until the server seats us
        self.show_brain_hud = False
        self.match.phase = PHASE_WAITING
        self.seats: List[List[Any]] = []
        self._seated = [False, False]  # whether a player steers each fighter
        self._seat_skins = (self.p0_skin, self.p1_skin)
        self._last_tick = -1  # the newest server tick drawn
        self._last_event_tick = -1  # the newest tick whose events were played
        self._presses: List[str] = []
        self._disconnect_reason = ""
        client.on_disconnected(self._on_disconnected)

    def _init_controllers(self) -> None:
        """No AI here: both fighters are people."""
        self.p0_label = "PLAYER 1"
        self.p1_label = "PLAYER 2"

    @property
    def is_host(self) -> bool:
        return bool(self._client.is_host)

    @property
    def legend(self) -> List[LegendItem]:
        return [*controls_legend("Star"), leave_key("Leave")]

    @property
    def end_hint(self) -> str:
        host = "ENTER Rematch | ←/→ Arena" if self.is_host else "The host starts the rematch"
        return f"{host} | {leave_label()} Leave"

    # --- input ----------------------------------------------------------------

    def handle_actions(self, actions: Sequence[str]) -> None:
        pass  # ESC (below) leaves; there is no pause in a match against a person

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        for e in events:
            if e.type == pygame.KEYDOWN:
                if bindings.key_action(e.key, duel=True) == "pause_toggle":
                    self._leave("client_disconnect")
                    return
                if self.is_host and self._host_key(e):
                    continue
                self._press(e.key, True)
            elif e.type == pygame.KEYUP:
                self._press(e.key, False)
            elif e.type == pygame.MOUSEBUTTONDOWN:
                press = MOUSE_PRESSES.get(e.button)
                if press:
                    self._presses.append(press)

    def _host_key(self, event: pygame.event.Event) -> bool:
        """The host's ENTER (rematch) and ←/→ (arena): whether `event` was one."""
        phase = self.match.phase
        key = event.key
        if getattr(event, "controller", False):  # its stick presses the player's own keys for left / right
            key = {"left": pygame.K_LEFT, "right": pygame.K_RIGHT}.get(duel_key(key)[0] or "", key)
        if key == pygame.K_RETURN and phase == "match_end":
            self._client.send_host_command("start_round")
            return True
        if key in (pygame.K_LEFT, pygame.K_RIGHT) and phase in (PHASE_WAITING, "match_end"):
            step = 1 if key == pygame.K_RIGHT else -1
            self._client.send_host_command("select_level", level=(self.arena_id + step) % len(ARENAS))
            return True
        return False

    def _press(self, key: int, down: bool) -> None:
        held, press = duel_key(key)
        if held == "left":
            self.intent.left = down
        elif held == "right":
            self.intent.right = down
        elif down and press:
            self._presses.append(press)

    # --- network --------------------------------------------------------------

    def _on_disconnected(self, reason: str) -> None:
        self._disconnect_reason = reason or "disconnected"

    def update(self, dt: float) -> None:
        client = self._client
        if client is None:
            return
        client.update()
        if not self._disconnect_reason and self._host_process is not None and self._host_process.poll() is not None:
            self._disconnect_reason = "server_shutdown"
        if self._disconnect_reason:
            self._leave(self._disconnect_reason)
            return

        client.send_input_state((self.intent.left, self.intent.right), self._presses)
        self._presses = []

        self._update_visuals()
        state = self._next_state(client.duel_states)
        if state is not None:
            self._apply(state)
        if self.match.hitstop == 0:
            self._advance_animations()

    def _next_state(self, states: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """The state to draw this frame: the next newer one, skipping ahead when too many wait."""
        last = self._last_tick
        # Drop states already drawn so the buffer stays O(1) instead of scanning 60 entries every frame
        if states and states[0]["tick"] <= last:
            states[:] = [s for s in states if s["tick"] > last]
        if not states:
            return None  # none arrived: the picture holds
        pick = max(0, len(states) - 1 - MAX_BACKLOG) if len(states) > MAX_BACKLOG else 0
        state = states[pick]
        del states[: pick + 1]
        self._last_tick = state["tick"]
        return state

    def _apply(self, st: Dict[str, Any]) -> None:
        """Make the duel drawn here the server's duel at `st`'s tick."""
        m = self.match
        if st["arena"] != self.arena_id:
            m.restart(arena_id=st["arena"])
            self._build_arena(st["arena"])
            self._start_round()
        if st["round"] != m.round_num or (st["phase"] == "countdown" and m.phase != "countdown"):
            self._start_round()  # a new round: effects start fresh
        m.phase = st["phase"]
        m.phase_timer = st["timer"]
        m.hitstop = st["hitstop"]
        m.round_num = st["round"]
        m.scores = list(st["scores"])
        m.best_of = st["best_of"]
        m.wins_needed = st["best_of"] // 2 + 1
        m.stats = st["stats"]

        sim = m.sim
        sim.tick, sim.max_ticks, sim.winner, sim.done = st["sim"]
        for fighter, values in zip(sim.fighters, st["f"]):
            for k, v in zip(FIGHTER_FIELDS, values):
                setattr(fighter, k, v)
        sim.projectiles = [DuelProjectile(**dict(zip(PROJECTILE_FIELDS, values))) for values in st["p"]]

        self._apply_seats(st["seats"])

        fresh = [(name, data) for tick, name, data in st["ev"] if tick > self._last_event_tick]
        if st["ev"]:
            self._last_event_tick = max(self._last_event_tick, max(e[0] for e in st["ev"]))
        self._consume_fx(fresh)

    def _apply_seats(self, seats: List[List[Any]]) -> None:
        """Names, skins and which fighter is ours."""
        self.seats = seats
        me = self._client.player_id
        labels = ["WAITING...", "WAITING..."]
        skins = list(self._seat_skins)
        self.me = None
        self._seated = [False, False]
        for pid, name, skin, fighter in seats:
            if fighter not in (0, 1):
                continue
            self._seated[fighter] = True
            labels[fighter] = "YOU" if pid == me else str(name).upper()[:16]
            skins[fighter] = skin
            if pid == me:
                self.me = fighter
        self.p0_label, self.p1_label = labels
        if tuple(skins) != self._seat_skins:
            self._seat_skins = (skins[0], skins[1])
            self._set_skins(skins[0], skins[1])

    def _leave(self, reason: str) -> None:
        if self.manager is None:
            return
        from scripts.multiplayer_menu import MultiplayerMenuState

        menu = MultiplayerMenuState()
        if reason and reason != "client_disconnect":
            menu.error = {
                "server_shutdown": "Host ended the session",
                "server_timeout": "Lost connection to host",
                "max_retries": "Could not reach host",
            }.get(reason, reason)
        self.manager.set(menu)

    def on_exit(self, next_state: "Any | None") -> None:
        super().on_exit(next_state)
        client, self._client = self._client, None
        if client is not None:
            if client.is_connected:
                client.disconnect()
            client.close()
        proc, self._host_process = self._host_process, None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    # --- drawing --------------------------------------------------------------

    def _draw_fighter(self, surf: pygame.Surface, idx: int, ox: int, oy: int) -> None:
        if self._seated[idx]:  # nobody there yet: no fighter
            super()._draw_fighter(surf, idx, ox, oy)

    def render(self, surface: pygame.Surface) -> None:
        super().render(surface)
        if self.match.phase == PHASE_WAITING:
            self._render_waiting(surface)

    def _render_waiting(self, surface: pygame.Surface) -> None:
        """Until the second player is there: who we wait for, and how to reach us."""
        w, h = surface.get_size()
        lines = ["Waiting for an opponent..."]
        if self._host_process is not None:
            if self._host_code:
                lines.append(f"Friend code: {self._host_code}")
            if self._host_ip:
                lines.append(f"LAN: {self._host_ip}")
            lines.append(f"Arena: {self.arena.name}  (←/→ to change)")
        else:
            lines.append("The host picks the arena")
        texts = [
            _render_text(text, 20 if i == 0 else 13, READY_CYAN if i == 0 else (TEXT_PRIMARY, TEXT_MUTED)[i > 1])
            for i, text in enumerate(lines)
        ]
        card = pygame.Rect(0, 0, max(t.get_width() for t in texts) + 56, 34 + 30 + 24 * (len(texts) - 1))
        card.center = (w // 2, h // 2 - 40)
        draw_card(surface, card, bg=PANEL_BG_DEEP, rim=ACCENT_RIM)
        y = card.y + 16
        for i, t in enumerate(texts):
            surface.blit(t, t.get_rect(centerx=card.centerx, y=y))
            y += 30 if i == 0 else 24
