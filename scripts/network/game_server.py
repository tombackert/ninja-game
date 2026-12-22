"""Game Server Implementation (MP-04).

Authoritative game server that manages multiplayer simulation.
Receives inputs from clients, runs the game loop, and broadcasts state.

Usage:
    server = GameServer(port=7777)
    server.start()

    # In game loop:
    while running:
        server.update()

    server.shutdown()
"""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from scripts.logger import get_logger
from scripts.network.client_state import ClientManager, ClientState
from scripts.network.codec import encode_message_body
from scripts.network.delta import compute_delta
from scripts.network.messages import PROTOCOL_VERSION, Message
from scripts.network.netstats import NetStats
from scripts.network.udp_transport import UDPTransport
from scripts.weapons.armory import Armory
from scripts.snapshot import SimulationSnapshot, SnapshotService

log = get_logger("server")

# Type alias
Address = Tuple[str, int]

# A gap this long between a client's inputs is an input-side network stall
# (the client sends one input per frame, ~17 ms apart)
INPUT_STALL_MS = 100.0

# Longest player name kept from a connect request (it is part of every snapshot)
MAX_NAME_CHARS = 32


def _clean_name(raw: Any) -> str:
    """A player name from an untrusted connect request."""
    if not isinstance(raw, str):
        return "Player"
    return "".join(ch for ch in raw[:256] if ch.isprintable())[:MAX_NAME_CHARS].strip() or "Player"


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_action(action: Any) -> bool:
    """A well-formed ``[seq, name]`` or ``[seq, name, tick]``."""
    return (
        isinstance(action, (list, tuple))
        and len(action) in (2, 3)
        and _is_int(action[0])
        and isinstance(action[1], str)
        and (len(action) == 2 or _is_int(action[2]))
    )


class GameServer:
    """Authoritative multiplayer game server.

    The server:
    - Accepts client connections and assigns player IDs
    - Receives and buffers client inputs by tick
    - Runs the authoritative game simulation
    - Broadcasts state snapshots to all clients

    Attributes:
        transport: UDP transport for network communication
        clients: Manager for connected clients
        game: The game instance (set via set_game or start)
        tick: Current simulation tick
    """

    # Broadcast snapshot every N ticks (60 Hz with compact binary deltas)
    SNAPSHOT_INTERVAL = 1

    # Broadcasts kept as delta bases (~2.1 s at 60 Hz): a client whose acked
    # snapshot is older than that gets a full snapshot
    SNAPSHOT_HISTORY = 128

    # Client timeout in seconds
    CLIENT_TIMEOUT = 10.0

    def __init__(
        self,
        port: int = 7777,
        max_clients: int = 4,
        game: Any = None,
        host_token: str = "",
    ):
        """Initialize game server.

        Args:
            port: Port to listen on
            max_clients: Maximum number of clients
            game: Optional game instance to use
            host_token: Optional secret token identifying the hosting player
        """
        self.transport = UDPTransport("::", port)
        self.clients = ClientManager(max_clients=max_clients)
        self.game = game
        self._host_token = host_token
        self._host_player_id: Optional[int] = None
        self._last_snapshot_tick = 0
        self._sent_snapshots: Dict[int, SimulationSnapshot] = {}  # tick -> broadcast, oldest first
        self._clients_needing_full: set[Address] = set()
        self._last_round_key: Tuple[int, int] | None = None  # (level, round_number)
        self._running = False
        # Lightweight performance counters (read by server.py metrics loop)
        self.stats: Dict[str, int] = {
            "snapshots_sent": 0,
            "last_snapshot_bytes": 0,
        }
        # Netcode health metrics and events (sizes, stalls, joins/leaves)
        self.netstats = NetStats()

        # Callbacks for game events
        self._on_player_join: Optional[Callable[[int, str], None]] = None
        self._on_player_leave: Optional[Callable[[int, str], None]] = None
        # Hole punching for online play (scripts/network/online.py): a punch
        # from a friend who found us through the rendezvous
        self.on_punch: Optional[Callable[[Message, Address], None]] = None
        # "online" once registered at the rendezvous, else why not; told to
        # clients with their heartbeat acks (None: not hosting online)
        self.online_status: Optional[str] = None

    @property
    def port(self) -> int:
        """Get the server port."""
        return self.transport.port

    @property
    def tick(self) -> int:
        """Get current game tick."""
        return getattr(self.game, "tick", 0) if self.game else 0

    @property
    def host_player_id(self) -> Optional[int]:
        """Player ID of the current session host (None until a host connects)."""
        return self._host_player_id

    def set_game(self, game: Any) -> None:
        """Set the game instance.

        Args:
            game: Game instance with tick, players, enemies attributes
        """
        self.game = game
        if self.game is not None and self._host_player_id is not None:
            self.game.host_id = self._host_player_id

    def on_player_join(self, callback: Callable[[int, str], None]) -> None:
        """Register callback for player join events.

        Args:
            callback: Function(player_id, player_name) called when player joins
        """
        self._on_player_join = callback

    def on_player_leave(self, callback: Callable[[int, str], None]) -> None:
        """Register callback for player leave events.

        Args:
            callback: Function(player_id, reason) called when player leaves
        """
        self._on_player_leave = callback

    def process_inputs(self) -> None:
        """Process incoming messages and apply inputs. Call BEFORE simulate_tick."""
        self._process_incoming_messages()
        self._check_timeouts()
        if self.game:
            self._apply_client_inputs()

    def post_tick(self) -> None:
        """Broadcast snapshot if needed. Call AFTER simulate_tick."""
        if self.game and self.tick - self._last_snapshot_tick >= self.SNAPSHOT_INTERVAL:
            self._broadcast_snapshot()
            self._last_snapshot_tick = self.tick

    def update(self) -> None:
        """Run one server update cycle (legacy combined method).

        Prefer using process_inputs() → simulate_tick() → post_tick() instead.
        """
        self.process_inputs()
        self.post_tick()

    def _process_incoming_messages(self) -> None:
        """Process all pending incoming messages."""
        while True:
            result = self.transport.receive()
            if result is None:
                break

            message, addr, header = result
            try:
                self._handle_message(message, addr)
            except Exception as e:
                # One packet must never end the game for everybody else
                self.netstats.count("bad_messages")
                log.error(f"dropped a {message.type[:32]!r} message: {type(e).__name__}: {e}")

    def _handle_message(self, message: Message, addr: Address) -> None:
        """Handle a single incoming message.

        Args:
            message: The received message
            addr: Sender's address
        """
        msg_type = message.type
        payload = message.payload

        if msg_type == "connect_request":
            self._handle_connect_request(payload, addr)
        elif msg_type == "input":
            self._handle_input(payload, addr)
        elif msg_type == "heartbeat":
            self._handle_heartbeat(payload, addr)
        elif msg_type == "disconnect":
            self._handle_disconnect(addr)
        elif msg_type == "request_full":
            self._handle_request_full(addr)
        elif msg_type == "host_command":
            self._handle_host_command(payload, addr)
        elif msg_type == "punch" and self.on_punch is not None:
            self.on_punch(message, addr)

    def _handle_connect_request(self, payload: Dict[str, Any], addr: Address) -> None:
        """Handle connection request from new client."""
        player_name = _clean_name(payload.get("player_name", "Player"))

        # Another game version would misread our packets (clients from
        # before the version check send none and are let in)
        version = payload.get("version")
        if version is not None and version != PROTOCOL_VERSION:
            self._send_connection_reject(
                f"Different game version (host {PROTOCOL_VERSION}, you {str(version)[:16]}): update both games", addr
            )
            return

        # Check if already connected
        existing = self.clients.get_client(addr)
        if existing:
            # Re-send accept (client may not have received it)
            self._send_connection_accept(existing, addr)
            return

        # Check if server is full
        if self.clients.is_full:
            self._send_connection_reject("Server is full", addr)
            return

        # Accept connection
        try:
            client = self.clients.add_client(addr, player_name)
            client.armory = Armory.from_payload(payload.get("armory"))
            raw_skin = payload.get("skin", 0)
            client.skin = (
                raw_skin if isinstance(raw_skin, int) and not isinstance(raw_skin, bool) and raw_skin >= 0 else 0
            )
            token = payload.get("host_token", "")
            if self._host_token:
                if isinstance(token, str) and token == self._host_token:
                    self._host_player_id = client.player_id
            elif self._host_player_id is None:
                self._host_player_id = client.player_id
            if self.game is not None:
                self.game.host_id = self._host_player_id
            self._clients_needing_full.add(addr)
            self._send_connection_accept(client, addr)
            self.netstats.event("client_joined", tick=self.tick, player=client.player_id, name=player_name)

            # Notify other clients
            self._broadcast_player_joined(client)

            # Trigger callback
            if self._on_player_join:
                self._on_player_join(client.player_id, client.player_name)

        except ValueError as e:
            self._send_connection_reject(str(e), addr)

    def _send_connection_accept(self, client: ClientState, addr: Address) -> None:
        """Send connection acceptance to client."""
        msg = Message(
            type="connect_accept",
            payload={
                "player_id": client.player_id,
                "server_tick": self.tick,
                "level": getattr(self.game, "level", 0) if self.game else 0,
                "mode": getattr(self.game, "mode", "race") if self.game else "race",
                "host_id": self._host_player_id,
            },
        )
        self.transport.send(msg, addr)

    def _send_connection_reject(self, reason: str, addr: Address) -> None:
        """Send connection rejection to client."""
        msg = Message(
            type="connect_reject",
            payload={"reason": reason},
        )
        self.transport.send(msg, addr)

    def _broadcast_player_joined(self, new_client: ClientState) -> None:
        """Broadcast player joined message to all other clients."""
        msg = Message(
            type="player_joined",
            payload={
                "player_id": new_client.player_id,
                "player_name": new_client.player_name,
            },
        )
        for client in self.clients.get_all_clients():
            if client.address != new_client.address:
                self.transport.send(msg, client.address)

    def _handle_input(self, payload: Dict[str, Any], addr: Address) -> None:
        """Handle input message from client (held movement state + action events)."""
        client = self.clients.get_client(addr)
        if not client:
            return  # Unknown client

        tick = payload.get("tick", 0)
        if isinstance(tick, bool) or not isinstance(tick, int) or tick < 0:
            return
        move = payload.get("move", [False, False])
        if not isinstance(move, (list, tuple)) or len(move) != 2:
            return
        actions = payload.get("actions", [])
        history = payload.get("history", [])
        if not isinstance(actions, (list, tuple)) or not isinstance(history, (list, tuple)):
            return
        valid_history = [mv for mv in history if isinstance(mv, (list, tuple)) and len(mv) == 2]
        valid_actions = [a for a in actions if _is_action(a)]
        # The newest snapshot the client has reconstructed: the base of its
        # next delta (inputs can arrive reordered, so only ever move forward)
        snap = payload.get("snap")
        if isinstance(snap, int) and not isinstance(snap, bool) and snap >= 0:
            if client.snapshot_ack is None or snap > client.snapshot_ack:
                client.snapshot_ack = snap
        previous = client.last_input_arrival
        client.receive_input(
            tick,
            list(move),
            valid_actions,
            arrival=self.transport.last_arrival,
            history=valid_history,
        )
        gap_ms = (client.last_input_arrival - previous) * 1000.0
        if previous and gap_ms >= INPUT_STALL_MS:
            self.netstats.count("input_stalls")
            self.netstats.event("input_stall", tick=self.tick, player=client.player_id, ms=round(gap_ms, 1))

    def _handle_heartbeat(self, payload: Dict[str, Any], addr: Address) -> None:
        """Handle heartbeat from client."""
        client = self.clients.get_client(addr)
        if not client:
            return

        client_time = payload.get("client_time", 0.0)
        if not isinstance(client_time, (int, float)):
            client_time = 0.0
        arrival = self.transport.last_arrival
        server_time = time.time()
        report = payload.get("report")
        if isinstance(report, dict):
            client.report = report

        # Update client activity
        client.last_activity = server_time

        # Send heartbeat response. hold_ms is how long the heartbeat waited
        # here (until this tick read it), so the client can subtract it from
        # its RTT; link tells the client how we receive it.
        msg = Message(
            type="heartbeat_ack",
            payload={
                "client_time": client_time,
                "server_time": server_time,
                "hold_ms": round(max(0.0, server_time - arrival) * 1000.0, 3),
                "link": client.server_view,
                "online": self.online_status,
            },
        )
        self.transport.send(msg, addr)

    def _handle_request_full(self, addr: Address) -> None:
        """Client could not apply a delta; send it a full snapshot."""
        if self.clients.get_client(addr) is not None:
            self._clients_needing_full.add(addr)

    def _handle_host_command(self, payload: Dict[str, Any], addr: Address) -> None:
        """Execute an authoritative host round-director command (deduplicated by seq)."""
        client = self.clients.get_client(addr)
        if client is None:
            return
        client.last_activity = time.time()
        seq = payload.get("seq", 0)
        if isinstance(seq, bool) or not isinstance(seq, int):
            seq = 0

        if client.player_id != self._host_player_id:
            self.transport.send(
                Message(type="host_command_ack", payload={"seq": seq, "ok": False, "error": "not_host"}),
                addr,
            )
            return

        if seq > 0 and seq <= client.last_host_cmd_seq:
            self.transport.send(Message(type="host_command_ack", payload={"seq": seq, "ok": True}), addr)
            return
        if seq > 0:
            client.last_host_cmd_seq = seq

        cmd = str(payload.get("cmd", ""))
        ok = self._dispatch_host_command(cmd, payload)
        game = self.game
        self.netstats.event(
            "host_cmd",
            tick=self.tick,
            player=client.player_id,
            cmd=cmd,
            ok=ok,
            level=getattr(game, "level", None),
            mode=getattr(game, "mode", None),
        )
        self.transport.send(Message(type="host_command_ack", payload={"seq": seq, "ok": ok}), addr)
        if ok:
            # Broadcast updated phase/level on the very next post_tick
            self._last_snapshot_tick = -self.SNAPSHOT_INTERVAL

    def _dispatch_host_command(self, cmd: str, payload: Dict[str, Any]) -> bool:
        """Apply a validated host command onto self.game."""
        game = self.game
        if game is None:
            return False
        if cmd == "start_round" and hasattr(game, "start_round"):
            return bool(game.start_round())
        if cmd == "end_round" and hasattr(game, "end_round"):
            return bool(game.end_round())
        if cmd == "next_level" and hasattr(game, "advance_level"):
            if getattr(game, "phase", None) not in ("finished", "lobby"):
                return False
            game.advance_level()
            return True
        if cmd == "replay_level" and hasattr(game, "replay_level"):
            if getattr(game, "phase", None) not in ("finished", "lobby"):
                return False
            game.replay_level()
            return True
        if cmd == "prev_level" and hasattr(game, "select_level") and hasattr(game, "prev_level_id"):
            return bool(game.select_level(game.prev_level_id()))
        if cmd == "skip_level" and hasattr(game, "select_level") and hasattr(game, "next_level_id"):
            return bool(game.select_level(game.next_level_id()))
        if cmd == "select_level" and hasattr(game, "select_level"):
            lvl = payload.get("level")
            if isinstance(lvl, int):
                return bool(game.select_level(lvl))
            return False
        if cmd == "set_mode" and hasattr(game, "set_mode"):
            mode = payload.get("mode")
            if isinstance(mode, str):
                return bool(game.set_mode(mode))
            return False
        return False

    def _handle_disconnect(self, addr: Address) -> None:
        """Handle disconnect message from client."""
        self._remove_client(addr, "disconnected")

    def _check_timeouts(self) -> None:
        """Check for and remove timed out clients."""
        timed_out = self.clients.get_timed_out_clients(self.CLIENT_TIMEOUT)
        for client in timed_out:
            self._remove_client(client.address, "timeout")

    def _remove_client(self, addr: Address, reason: str) -> None:
        """Remove a client and notify others."""
        client = self.clients.remove_client(addr)
        if not client:
            return
        self.transport.forget(addr)
        self.netstats.event("client_left", tick=self.tick, player=client.player_id, reason=reason)

        # Transfer host authority if the host disconnected
        if client.player_id == self._host_player_id:
            remaining = sorted(self.clients.get_all_clients(), key=lambda c: c.player_id)
            self._host_player_id = remaining[0].player_id if remaining else None
            if self.game is not None:
                self.game.host_id = self._host_player_id

        # Notify other clients
        msg = Message(
            type="player_left",
            payload={
                "player_id": client.player_id,
                "reason": reason,
            },
        )
        for other in self.clients.get_all_clients():
            self.transport.send(msg, other.address)

        # Trigger callback
        if self._on_player_leave:
            self._on_player_leave(client.player_id, reason)

    def _apply_client_inputs(self) -> None:
        """Hand each player's input steps for this tick to the game.

        Every client input is one physics step for its player, in input
        order and with that input's actions (ClientState.take_steps), so the
        server's trajectory matches the client's prediction step for step,
        whenever the packets arrive. The game runs them in simulate_tick
        (``game._pending_steps``: player id -> [(movement, actions), ...]).
        """
        if not self.game or not hasattr(self.game, "players"):
            return

        player_ids = {getattr(p, "id", None) for p in self.game.players}
        steps_by_player = getattr(self.game, "_pending_steps", None)

        for client in self.clients.get_all_clients():
            client.count_tick_inputs()
            steps = client.take_steps()
            if steps_by_player is None or client.player_id not in player_ids:
                continue
            steps_by_player[client.player_id] = [
                ((int(move[1]) - int(move[0]), 0), actions) for _, move, actions in steps
            ]

    def _broadcast_snapshot(self) -> None:
        """Broadcast game state snapshot to all clients.

        Each client gets a delta against the newest snapshot it has acked
        (``snap`` in its inputs), as Quake 3 does: a lost packet only makes
        the next delta against an older base, the client never waits for a
        missing base. Clients without a usable ack (just connected, acked
        snapshot no longer kept, or a delta failed to apply) get a full
        snapshot.
        """
        if not self.game:
            return
        net_state = getattr(self.game, "net_state", None)
        if callable(net_state):
            self._broadcast_net_state(net_state())
            return

        # Capture current state (without RNG state and with compact enemy
        # coordinates so stationary enemies produce zero delta traffic)
        snapshot = SnapshotService.capture(self.game, include_rng=False, network=True)

        # When the level or round advances, force a clean full snapshot to
        # every client so nobody applies a delta across different levels.
        round_key = (snapshot.level, snapshot.round_number)
        if self._last_round_key is not None and round_key != self._last_round_key:
            self._sent_snapshots.clear()
            for client in self.clients.get_all_clients():
                self._clients_needing_full.add(client.address)
        self._last_round_key = round_key

        all_clients = self.clients.get_all_clients()
        if not all_clients:
            self._sent_snapshots[snapshot.tick] = snapshot
            while len(self._sent_snapshots) > self.SNAPSHOT_HISTORY:
                del self._sent_snapshots[next(iter(self._sent_snapshots))]
            return

        # Per-player input acknowledgements (client tick of the newest input
        # that has run) — clients use these for prediction reconciliation.
        acks = {str(c.player_id): c.ack_tick for c in all_clients}

        # Stamp input hold times once right before serializing & sending so
        # shared messages (full or same-base delta) can be encoded/compressed
        # ONCE and sent to all matching clients.
        now = time.time()
        holds = {
            str(c.player_id): round(max(0.0, now - c.last_processed_arrival) * 1000.0, 3)
            for c in all_clients
            if c.last_processed_arrival
        }

        # Use the fast pre-encoded broadcast path unless transport.send or
        # _send_snapshot was monkeypatched on this instance (e.g. unit tests).
        use_encoded = (
            hasattr(self.transport, "send_encoded")
            and "send" not in getattr(self.transport, "__dict__", {})
            and "_send_snapshot" not in getattr(self, "__dict__", {})
        )

        self.stats["snapshots_sent"] += 1
        full_msg: Optional[Message] = None
        deltas: Dict[int, Message] = {}  # base tick -> delta message, shared by clients with the same base
        encoded_cache: Dict[int, Tuple[int, int, bytes]] = {}
        self._encoded_cache = encoded_cache
        try:
            for client in all_clients:
                base = self._sent_snapshots.get(client.snapshot_ack) if client.snapshot_ack is not None else None
                if base is None or client.address in self._clients_needing_full:
                    if full_msg is None:
                        full_msg = Message(
                            type="snapshot",
                            payload={
                                "tick": snapshot.tick,
                                "is_delta": False,
                                "acks": acks,
                                "holds": holds,
                                "data": SnapshotService.serialize(snapshot),
                            },
                        )
                        if use_encoded:
                            encoded_cache[id(full_msg)] = encode_message_body(full_msg)
                    self._send_snapshot(full_msg, client.address, "full_bytes")
                    self._clients_needing_full.discard(client.address)
                    continue
                msg = deltas.get(base.tick)
                if msg is None:
                    msg = Message(
                        type="snapshot",
                        payload={
                            "tick": snapshot.tick,
                            "is_delta": True,
                            # Clients apply it to exactly this snapshot
                            "base_tick": base.tick,
                            "acks": acks,
                            "holds": holds,
                            "data": compute_delta(base, snapshot),
                        },
                    )
                    deltas[base.tick] = msg
                    if use_encoded:
                        encoded_cache[id(msg)] = encode_message_body(msg)
                self._send_snapshot(msg, client.address, "delta_bytes")
        finally:
            self._encoded_cache = {}

        self._sent_snapshots[snapshot.tick] = snapshot
        while len(self._sent_snapshots) > self.SNAPSHOT_HISTORY:
            del self._sent_snapshots[next(iter(self._sent_snapshots))]

    def _broadcast_net_state(self, state: Dict[str, Any]) -> None:
        """Send a game that draws from one small state (the Shadow Duel, scripts/duel/net_game.py)
        to everybody, whole every tick: no deltas, a lost packet is replaced by the next."""
        all_clients = self.clients.get_all_clients()
        if not all_clients:
            return
        now = time.time()
        state["acks"] = {str(c.player_id): c.ack_tick for c in all_clients}
        state["holds"] = {
            str(c.player_id): round(max(0.0, now - c.last_processed_arrival) * 1000.0, 3)
            for c in all_clients
            if c.last_processed_arrival
        }
        msg = Message(type="duel_state", payload=state)
        self.stats["snapshots_sent"] += 1
        use_encoded = (
            hasattr(self.transport, "send_encoded")
            and "send" not in getattr(self.transport, "__dict__", {})
            and "_send_snapshot" not in getattr(self, "__dict__", {})
        )
        encoded_cache: Dict[int, Tuple[int, int, bytes]] = {}
        if use_encoded:
            encoded_cache[id(msg)] = encode_message_body(msg)
        self._encoded_cache = encoded_cache
        try:
            for client in all_clients:
                self._send_snapshot(msg, client.address, "full_bytes")
        finally:
            self._encoded_cache = {}

    def _send_snapshot(self, msg: Message, addr: Address, size_metric: str) -> None:
        """Send one snapshot (reusing pre-encoded bytes when available); record its size."""
        encoded = getattr(self, "_encoded_cache", {}).get(id(msg))
        if encoded is not None:
            sent = self.transport.send_encoded(encoded[0], encoded[1], encoded[2], addr)
        else:
            sent = self.transport.send(msg, addr)
        if sent:
            size = self.transport.last_send_bytes
            self.netstats.add(size_metric, size)
            self.stats["last_snapshot_bytes" if size_metric == "full_bytes" else "last_delta_bytes"] = size

    def client_reports(self) -> Dict[str, Dict[str, Any]]:
        """Per-client netcode health for the last report window (call once per second).

        Keyed by player id. Each report holds the link statistics as the
        server sees them (rx = client to server, tx = server to client), how
        the client's inputs arrive per tick, and the client's own summary
        from its heartbeats. A compact part is cached for heartbeat acks.
        """
        reports: Dict[str, Dict[str, Any]] = {}
        for client in self.clients.get_all_clients():
            link = self.transport.link(client.address).take()
            counts = client.take_tick_counts()
            ticks = counts["ticks"]
            view = {
                "c2s_loss_pct": link["loss_pct"],
                "c2s_jitter_ms": link["jitter_ms"],
                "starved_pct": round(100.0 * counts["starved"] / ticks, 1) if ticks else 0.0,
                "burst_pct": round(100.0 * counts["burst"] / ticks, 1) if ticks else 0.0,
                "no_step_pct": round(100.0 * counts["no_step"] / ticks, 1) if ticks else 0.0,
                "multi_step_pct": round(100.0 * counts["multi_step"] / ticks, 1) if ticks else 0.0,
                "backlog": len(client.input_queue),
                "s2c_max_bytes": link["tx_max_bytes"],
                "s2c_oversize": link["tx_oversize"],
            }
            client.server_view = view
            reports[str(client.player_id)] = {
                "name": client.player_name,
                **view,
                "ticks": counts,
                "link": link,
                "client": client.report,
            }
        return reports

    def get_client_count(self) -> int:
        """Get number of connected clients."""
        return self.clients.client_count

    def get_client_info(self) -> List[Dict[str, Any]]:
        """Get info about all connected clients."""
        return [
            {
                "player_id": c.player_id,
                "player_name": c.player_name,
                "address": c.address,
                "rtt": c.rtt_estimate,
            }
            for c in self.clients.get_all_clients()
        ]

    def shutdown(self) -> None:
        """Shutdown the server."""
        self._running = False

        # Notify all clients
        msg = Message(
            type="server_shutdown",
            payload={"reason": "Server shutting down"},
        )
        for client in self.clients.get_all_clients():
            self.transport.send(msg, client.address)

        self.transport.close()

    def __enter__(self) -> GameServer:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.shutdown()


__all__ = ["GameServer"]
