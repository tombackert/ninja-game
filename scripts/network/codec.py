"""Compact binary wire codec for multiplayer UDP packets.

Replaces verbose JSON + dataclasses.asdict() framing with:
- A fixed 22-byte binary packet header (``!BBIIId``) instead of ~110 bytes of JSON.
- A dedicated bit-packed encoder for the 60 Hz ``input`` hot path (~35 bytes
  including 8 ticks of redundant movement history, vs ~230 bytes in JSON).
- A tagged binary encoder with 1-byte string interning for snapshots and control
  messages, plus adaptive zlib compression when the payload is large.
- Transparent fallback decoding for legacy JSON / ``Z``-compressed JSON packets.
"""

from __future__ import annotations

import json
import struct
import zlib
from typing import Any, Dict, List, Optional, Tuple

from scripts.network.messages import Message

# Packet magic bytes (all >= 0x40 so they never collide with STUN's < 0x40 prefix)
MAGIC_BIN = 0x4E  # 'N': binary header + raw binary payload
MAGIC_BIN_ZLIB = 0x4D  # 'M': binary header + zlib-compressed binary payload
MAGIC_JSON_ZLIB = 0x5A  # 'Z': legacy compressed JSON
MAGIC_JSON_RAW = 0x7B  # '{': legacy raw JSON

COMPRESS_THRESHOLD = 256

_HEADER_STRUCT = struct.Struct("!BBIIId")
_HEADER_SIZE = _HEADER_STRUCT.size  # 22 bytes

_U8 = struct.Struct("!B")
_U16 = struct.Struct("!H")
_I8 = struct.Struct("!b")
_I16 = struct.Struct("!h")
_I32 = struct.Struct("!i")
_U32 = struct.Struct("!I")
_I64 = struct.Struct("!q")
_F64 = struct.Struct("!d")
_PAIR_F64 = struct.Struct("!dd")

# Known message types -> 1-byte ID
_MSG_TYPES: Tuple[str, ...] = (
    "input",
    "snapshot",
    "heartbeat",
    "heartbeat_ack",
    "connect_request",
    "connect_accept",
    "connect_reject",
    "disconnect",
    "request_full",
    "player_joined",
    "player_left",
    "server_shutdown",
    "host_command",
    "host_command_ack",
    "punch",
    "punch_ack",
    "duel_state",
)
_MSG_TYPE_TO_ID: Dict[str, int] = {name: i for i, name in enumerate(_MSG_TYPES)}
_MSG_TYPE_CUSTOM = 255

# Hot-path action names -> 1-byte enum
_ACTION_NAMES: Tuple[str, ...] = ("jump", "dash", "shoot", "roll", "slash", "star", "block")
_ACTION_TO_ID: Dict[str, int] = {name: i for i, name in enumerate(_ACTION_NAMES)}
_ACTION_CUSTOM = 0x7F

# Payload format markers
_FMT_INPUT = 1
_FMT_VALUE = 2

# Tagged value markers
_T_NONE = 0
_T_FALSE = 1
_T_TRUE = 2
_T_I8 = 3
_T_I16 = 4
_T_I32 = 5
_T_I64 = 6
_T_F64 = 7
_T_INTERN = 8
_T_STR8 = 9
_T_STR16 = 10
_T_LIST = 11
_T_DICT = 12
_T_PAIR_F64 = 13
_T_BIGINT = 14

# Frequently used dictionary keys and enum strings -> 1-byte intern ID (max 255)
_INTERN_STRINGS: Tuple[str, ...] = (
    # Snapshot envelope
    "tick",
    "is_delta",
    "base_tick",
    "acks",
    "holds",
    "data",
    # SimulationSnapshot & delta keys
    "rng_state",
    "players",
    "enemies",
    "projectiles",
    "players_diff",
    "players_added",
    "players_removed",
    "enemies_diff",
    "enemies_added",
    "enemies_removed",
    "projectiles_diff",
    "projectiles_added",
    "projectiles_removed",
    "score",
    "dead_count",
    "transition",
    "collected",
    "level",
    "mode",
    "phase",
    "round_timer",
    "round_elapsed",
    "round_number",
    "winner_id",
    "finished_players",
    "finish_times",
    "next_level",
    "host_id",
    "session_wins",
    # EntitySnapshot & ProjectileSnapshot fields
    "type",
    "id",
    "pos",
    "velocity",
    "flip",
    "action",
    "owner_id",
    "lives",
    "air_time",
    "jumps",
    "wall_slide",
    "dashing",
    "shoot_cooldown",
    "walking",
    "kind",
    "coins",
    "ammo",
    "breath",
    "swim_cooldown",
    "invulnerable",
    "weapon",
    "grapple_point",
    "grapple_frames",
    "name",
    "skin",
    "gear",
    "air_jumps",
    "shield_ready",
    "shield_rearm",
    "shield_charges",
    "timer",
    "owner",
    "vy",
    "gravity",
    # Common enum values
    "",
    "player",
    "enemy",
    "idle",
    "run",
    "jump",
    "dash",
    "swim",
    "shoot",
    "alert",
    "roll",
    "fall",
    "slide",
    "bullet",
    "star",
    "gunner",
    "turret",
    "patrol",
    "chaser",
    "jumper",
    "thrower",
    "race",
    "coop",
    "lobby",
    "countdown",
    "playing",
    "finished",
    "Default",
    "Gun",
    "Rifle",
    "Ninja Stars",
    "Sword",
    "Grapple Hook",
    "None",
    "Shield",
    "Moon Boots",
    "Coin Magnet",
    "Lucky Charm",
    # Control / heartbeat keys
    "client_time",
    "server_time",
    "hold_ms",
    "link",
    "online",
    "report",
    "player_id",
    "player_name",
    "server_tick",
    "version",
    "host_token",
    "reason",
    "seq",
    "cmd",
    "ok",
    "error",
    "session",
    "1",
    "2",
    "3",
    "4",
    # Protocol 7: run powerups and each player's own Item Blocks
    "star_timer",
    "blocks",
    "pickups",
    "Super Star",
    "Heart",
    # Protocol 7/8: hazard lockstep clock and Shadow Duel state keys/enums
    "hazard_clock",
    "duel",
    "waiting",
    "round_end",
    "match_end",
    "hitstop",
    "round",
    "scores",
    "best_of",
    "arena",
    "host",
    "stats",
    "seats",
    "sim",
    "f",
    "p",
    "ev",
    "parries",
    "clashes",
    "stomps",
    "counters",
    "wall_jumps",
)
_INTERN_TO_ID: Dict[str, int] = {s: i for i, s in enumerate(_INTERN_STRINGS)}

_INPUT_STANDARD_KEYS = frozenset(("tick", "move", "history", "actions", "snap"))


def _try_encode_input(payload: Dict[str, Any]) -> Optional[bytes]:
    """Encode a standard 60 Hz client input payload into ~12-20 bytes."""
    if not payload or not _INPUT_STANDARD_KEYS.issuperset(payload.keys()):
        return None
    if "tick" not in payload or "move" not in payload:
        return None
    tick = payload["tick"]
    move = payload["move"]
    if (
        isinstance(tick, bool)
        or not isinstance(tick, int)
        or not (0 <= tick <= 0xFFFFFFFF)
        or not isinstance(move, (list, tuple))
        or len(move) != 2
    ):
        return None

    has_snap = "snap" in payload and payload["snap"] is not None
    snap = payload.get("snap", 0)
    if has_snap and (isinstance(snap, bool) or not isinstance(snap, int) or not (0 <= snap <= 0xFFFFFFFF)):
        return None

    history = payload.get("history", ())
    if not isinstance(history, (list, tuple)) or len(history) > 255:
        return None

    actions = payload.get("actions", ())
    if not isinstance(actions, (list, tuple)) or len(actions) > 255:
        return None

    buf = bytearray()
    buf.append(_FMT_INPUT)
    flags = (1 if has_snap else 0) | (2 if move[0] else 0) | (4 if move[1] else 0)
    buf.append(flags)
    buf.extend(_U32.pack(tick))
    if has_snap:
        buf.extend(_U32.pack(snap))

    # Pack movement history: 2 bits per tick (4 ticks per byte)
    n_hist = len(history)
    buf.append(n_hist)
    cur = 0
    bits = 0
    for mv in history:
        if not isinstance(mv, (list, tuple)) or len(mv) != 2:
            return None
        pair = (1 if mv[0] else 0) | (2 if mv[1] else 0)
        cur |= pair << bits
        bits += 2
        if bits == 8:
            buf.append(cur)
            cur = 0
            bits = 0
    if bits:
        buf.append(cur)

    # Actions: [seq, name] or [seq, name, tick]
    buf.append(len(actions))
    for act in actions:
        if not isinstance(act, (list, tuple)) or len(act) not in (2, 3):
            return None
        seq, name = act[0], act[1]
        if isinstance(seq, bool) or not isinstance(seq, int) or not (0 <= seq <= 0xFFFFFFFF):
            return None
        if not isinstance(name, str):
            return None
        has_act_tick = len(act) == 3
        delta_t = 0
        if has_act_tick:
            at = act[2]
            if isinstance(at, bool) or not isinstance(at, int):
                return None
            delta_t = at - tick
            if not (-32768 <= delta_t <= 32767):
                return None
        aid = _ACTION_TO_ID.get(name, _ACTION_CUSTOM)
        buf.append((0x80 if has_act_tick else 0) | aid)
        buf.extend(_U32.pack(seq))
        if aid == _ACTION_CUSTOM:
            raw_name = name.encode("utf-8")
            if len(raw_name) > 255:
                return None
            buf.append(len(raw_name))
            buf.extend(raw_name)
        if has_act_tick:
            buf.extend(_I16.pack(delta_t))

    return bytes(buf)


def _decode_input(data: memoryview, pos: int) -> Tuple[Dict[str, Any], int]:
    flags = data[pos]
    pos += 1
    (tick,) = _U32.unpack_from(data, pos)
    pos += 4
    payload: Dict[str, Any] = {
        "tick": tick,
        "move": [bool(flags & 2), bool(flags & 4)],
    }
    if flags & 1:
        (snap,) = _U32.unpack_from(data, pos)
        pos += 4
        payload["snap"] = snap

    n_hist = data[pos]
    pos += 1
    history: List[List[bool]] = []
    if n_hist:
        n_bytes = (n_hist + 3) // 4
        packed = data[pos : pos + n_bytes]
        pos += n_bytes
        for i in range(n_hist):
            byte_val = packed[i >> 2]
            pair = (byte_val >> ((i & 3) * 2)) & 3
            history.append([bool(pair & 1), bool(pair & 2)])
    payload["history"] = history

    n_actions = data[pos]
    pos += 1
    actions: List[List[Any]] = []
    for _ in range(n_actions):
        af = data[pos]
        pos += 1
        has_act_tick = bool(af & 0x80)
        aid = af & 0x7F
        (seq,) = _U32.unpack_from(data, pos)
        pos += 4
        if aid == _ACTION_CUSTOM:
            slen = data[pos]
            pos += 1
            name = bytes(data[pos : pos + slen]).decode("utf-8")
            pos += slen
        else:
            name = _ACTION_NAMES[aid]
        if has_act_tick:
            (delta_t,) = _I16.unpack_from(data, pos)
            pos += 2
            actions.append([seq, name, tick + delta_t])
        else:
            actions.append([seq, name])
    payload["actions"] = actions
    return payload, pos


def _encode_value(val: Any, buf: bytearray) -> None:
    if val is None:
        buf.append(_T_NONE)
        return
    t = type(val)
    if t is bool:
        buf.append(_T_TRUE if val else _T_FALSE)
    elif t is int:
        if -128 <= val <= 127:
            buf.append(_T_I8)
            buf.extend(_I8.pack(val))
        elif -32768 <= val <= 32767:
            buf.append(_T_I16)
            buf.extend(_I16.pack(val))
        elif -2147483648 <= val <= 2147483647:
            buf.append(_T_I32)
            buf.extend(_I32.pack(val))
        elif -9223372036854775808 <= val <= 9223372036854775807:
            buf.append(_T_I64)
            buf.extend(_I64.pack(val))
        else:
            raw = str(val).encode("ascii")
            buf.append(_T_BIGINT)
            buf.extend(_U16.pack(len(raw)))
            buf.extend(raw)
    elif t is float:
        buf.append(_T_F64)
        buf.extend(_F64.pack(val))
    elif t is str:
        iid = _INTERN_TO_ID.get(val)
        if iid is not None:
            buf.append(_T_INTERN)
            buf.append(iid)
        else:
            raw = val.encode("utf-8")
            n = len(raw)
            if n < 256:
                buf.append(_T_STR8)
                buf.append(n)
            else:
                buf.append(_T_STR16)
                buf.extend(_U16.pack(n))
            buf.extend(raw)
    elif t is list or t is tuple:
        n = len(val)
        # Fast path for 2D position/velocity vectors [x, y]
        if n == 2 and type(val[0]) in (int, float) and type(val[1]) in (int, float):
            buf.append(_T_PAIR_F64)
            buf.extend(_PAIR_F64.pack(float(val[0]), float(val[1])))
            return
        buf.append(_T_LIST)
        if n < 255:
            buf.append(n)
        else:
            buf.append(255)
            buf.extend(_U16.pack(n))
        for item in val:
            _encode_value(item, buf)
    elif t is dict:
        n = len(val)
        buf.append(_T_DICT)
        if n < 255:
            buf.append(n)
        else:
            buf.append(255)
            buf.extend(_U16.pack(n))
        for k, v in val.items():
            _encode_value(k, buf)
            _encode_value(v, buf)
    else:
        # Subclasses (e.g. IntEnum, etc.)
        if isinstance(val, bool):
            buf.append(_T_TRUE if val else _T_FALSE)
        elif isinstance(val, int):
            _encode_value(int(val), buf)
        elif isinstance(val, float):
            buf.append(_T_F64)
            buf.extend(_F64.pack(float(val)))
        else:
            _encode_value(str(val), buf)


def _decode_value(data: memoryview, pos: int) -> Tuple[Any, int]:
    tag = data[pos]
    pos += 1
    if tag == _T_NONE:
        return None, pos
    if tag == _T_FALSE:
        return False, pos
    if tag == _T_TRUE:
        return True, pos
    if tag == _T_I8:
        (v,) = _I8.unpack_from(data, pos)
        return v, pos + 1
    if tag == _T_I16:
        (v,) = _I16.unpack_from(data, pos)
        return v, pos + 2
    if tag == _T_I32:
        (v,) = _I32.unpack_from(data, pos)
        return v, pos + 4
    if tag == _T_I64:
        (v,) = _I64.unpack_from(data, pos)
        return v, pos + 8
    if tag == _T_F64:
        (v,) = _F64.unpack_from(data, pos)
        return v, pos + 8
    if tag == _T_INTERN:
        return _INTERN_STRINGS[data[pos]], pos + 1
    if tag == _T_STR8:
        n = data[pos]
        pos += 1
        return bytes(data[pos : pos + n]).decode("utf-8"), pos + n
    if tag == _T_STR16:
        (n,) = _U16.unpack_from(data, pos)
        pos += 2
        return bytes(data[pos : pos + n]).decode("utf-8"), pos + n
    if tag == _T_PAIR_F64:
        x, y = _PAIR_F64.unpack_from(data, pos)
        return [x, y], pos + 16
    if tag == _T_LIST:
        n = data[pos]
        pos += 1
        if n == 255:
            (n,) = _U16.unpack_from(data, pos)
            pos += 2
        out = []
        for _ in range(n):
            item, pos = _decode_value(data, pos)
            out.append(item)
        return out, pos
    if tag == _T_DICT:
        n = data[pos]
        pos += 1
        if n == 255:
            (n,) = _U16.unpack_from(data, pos)
            pos += 2
        out_d: Dict[Any, Any] = {}
        for _ in range(n):
            k, pos = _decode_value(data, pos)
            v, pos = _decode_value(data, pos)
            out_d[k] = v
        return out_d, pos
    if tag == _T_BIGINT:
        (n,) = _U16.unpack_from(data, pos)
        pos += 2
        return int(bytes(data[pos : pos + n]).decode("ascii")), pos + n
    raise ValueError(f"Unknown codec tag: {tag}")


def encode_message_body(message: Message) -> Tuple[int, int, bytes]:
    """Encode a Message's type + payload into ``(magic, type_id, body_bytes)``.

    Can be called once and reused across multiple peers when broadcasting the
    same snapshot.
    """
    type_id = _MSG_TYPE_TO_ID.get(message.type, _MSG_TYPE_CUSTOM)
    raw_body: Optional[bytes] = None
    if type_id == 0:  # "input"
        raw_body = _try_encode_input(message.payload)
    if raw_body is None:
        buf = bytearray()
        if type_id == _MSG_TYPE_CUSTOM:
            raw_type = message.type.encode("utf-8")
            buf.append(len(raw_type))
            buf.extend(raw_type)
        buf.append(_FMT_VALUE)
        _encode_value(message.payload, buf)
        raw_body = bytes(buf)

    if len(raw_body) >= COMPRESS_THRESHOLD:
        compressed = zlib.compress(raw_body, level=1)
        if len(compressed) < len(raw_body):
            return MAGIC_BIN_ZLIB, type_id, compressed
    return MAGIC_BIN, type_id, raw_body


def pack_packet(
    sequence: int,
    ack: int,
    ack_bitfield: int,
    send_time: float,
    magic: int,
    type_id: int,
    body: bytes,
) -> bytes:
    """Attach the 22-byte binary packet header to an encoded message body."""
    header = _HEADER_STRUCT.pack(
        magic,
        type_id,
        sequence & 0xFFFFFFFF,
        ack & 0xFFFFFFFF,
        ack_bitfield & 0xFFFFFFFF,
        send_time,
    )
    return header + body


def encode_packet(
    sequence: int,
    ack: int,
    ack_bitfield: int,
    send_time: float,
    message: Message,
) -> bytes:
    """Serialize header + message into compact binary bytes."""
    magic, type_id, body = encode_message_body(message)
    return pack_packet(sequence, ack, ack_bitfield, send_time, magic, type_id, body)


def decode_packet(data: bytes) -> Optional[Tuple[int, int, int, float, Message]]:
    """Deserialize binary or legacy JSON packet bytes into
    ``(sequence, ack, ack_bitfield, time, Message)``, or ``None`` if malformed.
    """
    if not data:
        return None
    magic = data[0]
    if magic == MAGIC_BIN or magic == MAGIC_BIN_ZLIB:
        if len(data) < _HEADER_SIZE + 1:
            return None
        try:
            _, type_id, seq, ack, ack_bf, send_time = _HEADER_STRUCT.unpack_from(data, 0)
            body = data[_HEADER_SIZE:]
            if magic == MAGIC_BIN_ZLIB:
                body = zlib.decompress(body)
            mv = memoryview(body)
            pos = 0
            if type_id == _MSG_TYPE_CUSTOM:
                tlen = mv[pos]
                pos += 1
                msg_type = bytes(mv[pos : pos + tlen]).decode("utf-8")
                pos += tlen
            elif type_id < len(_MSG_TYPES):
                msg_type = _MSG_TYPES[type_id]
            else:
                return None
            fmt = mv[pos]
            pos += 1
            if fmt == _FMT_INPUT:
                payload, pos = _decode_input(mv, pos)
            elif fmt == _FMT_VALUE:
                payload, pos = _decode_value(mv, pos)
                if not isinstance(payload, dict):
                    return None
            else:
                return None
            if pos != len(mv):
                return None
            return seq, ack, ack_bf, send_time, Message(type=msg_type, payload=payload)
        except (IndexError, KeyError, TypeError, ValueError, UnicodeDecodeError, struct.error, zlib.error):
            return None

    # Legacy JSON / compressed-JSON fallback
    if magic == MAGIC_JSON_ZLIB or magic == MAGIC_JSON_RAW:
        try:
            raw = zlib.decompress(data[1:]) if magic == MAGIC_JSON_ZLIB else data
            parsed = json.loads(raw.decode("utf-8"))
            hdr = parsed["header"]
            msg = parsed["message"]
            return (
                int(hdr.get("sequence", 0)),
                int(hdr.get("ack", 0)),
                int(hdr.get("ack_bitfield", 0)),
                float(hdr.get("time", 0.0)),
                Message(type=msg["type"], payload=msg["payload"]),
            )
        except (json.JSONDecodeError, KeyError, TypeError, ValueError, UnicodeDecodeError, zlib.error):
            return None

    return None


__all__ = [
    "COMPRESS_THRESHOLD",
    "MAGIC_BIN",
    "MAGIC_BIN_ZLIB",
    "encode_message_body",
    "pack_packet",
    "encode_packet",
    "decode_packet",
]
