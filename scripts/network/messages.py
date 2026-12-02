from dataclasses import dataclass, asdict
from typing import Any, Dict
import json

# Bumped whenever the wire protocol changes; the server rejects a client
# with another version instead of letting it run with a broken state.
# 2: deltas against the snapshot the client acks in its inputs (``snap``)
# 3: players bring their single-player weapon (``weapon`` in connect; weapon
#    and grapple state in player snapshots)
# 4: compressed large UDP packets (fixes Level 5+ spawns) and authoritative
#    multiplayer round loop (mode, countdown, finish evaluation, level advance)
# 5: host-led multiplayer round director (lobby phase, host_id, session_wins,
#    reliable host_command / host_command_ack control messages)
# 6: compact binary wire codec, 60 Hz snapshots, player skins, and input buffer parity
PROTOCOL_VERSION = 6


@dataclass
class Message:
    type: str
    payload: Dict[str, Any]

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @staticmethod
    def from_json(json_str: str) -> "Message":
        data = json.loads(json_str)
        return Message(type=data["type"], payload=data["payload"])


# Connection protocol messages
@dataclass
class ConnectionRequest:
    """Client requests to join the game."""

    player_name: str = "Player"
    weapon: str = "Default"  # the weapon equipped in single player, if owned


@dataclass
class ConnectionAccept:
    """Server accepts the connection."""

    player_id: int
    server_tick: int


@dataclass
class ConnectionReject:
    """Server rejects the connection."""

    reason: str


@dataclass
class PlayerJoined:
    """Broadcast when a new player joins."""

    player_id: int
    player_name: str


@dataclass
class PlayerLeft:
    """Broadcast when a player leaves."""

    player_id: int
    reason: str = "disconnected"


@dataclass
class Heartbeat:
    """Keep-alive message."""

    client_time: float


@dataclass
class HeartbeatAck:
    """Server response to heartbeat."""

    client_time: float
    server_time: float
