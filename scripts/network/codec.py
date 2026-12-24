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

# Limits for untrusted packets. The largest snapshot of the campaign is under
# 3 KB uncompressed and nests 5 levels deep.
MAX_BODY_BYTES = 256 * 1024  # a decompressed body (a 60 KB packet can hold 60 MB)
MAX_DEPTH = 32  # nested lists / dicts
_MAX_U32 = 0xFFFFFFFF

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
_PAIR_DEC16 = struct.Struct("!hh")
_PAIR_DEC32 = struct.Struct("!ii")
_PAIR_I16 = struct.Struct("!hh")

_PACK_U16 = _U16.pack
_PACK_I16 = _I16.pack
_PACK_I32 = _I32.pack
_PACK_I64 = _I64.pack
_PACK_F64 = _F64.pack
_PACK_PAIR_F64 = _PAIR_F64.pack
_PACK_PAIR_DEC16 = _PAIR_DEC16.pack
_PACK_PAIR_DEC32 = _PAIR_DEC32.pack
_PACK_PAIR_I16 = _PAIR_I16.pack

_UNPACK_U16 = _U16.unpack_from
_UNPACK_I8 = _I8.unpack_from
_UNPACK_I16 = _I16.unpack_from
_UNPACK_I32 = _I32.unpack_from
_UNPACK_I64 = _I64.unpack_from
_UNPACK_F64 = _F64.unpack_from
_UNPACK_PAIR_F64 = _PAIR_F64.unpack_from
_UNPACK_PAIR_DEC16 = _PAIR_DEC16.unpack_from
_UNPACK_PAIR_DEC32 = _PAIR_DEC32.unpack_from
_UNPACK_PAIR_I16 = _PAIR_I16.unpack_from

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
_ACTION_NAMES: Tuple[str, ...] = ("jump", "dash", "shoot", "roll", "slash", "star", "block", "bubble")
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
_T_PAIR_DEC16 = 15  # 2x int16 fixed-point tenths (-3276.8..3276.7), 5B vs 17B
_T_PAIR_DEC32 = 16  # 2x int32 fixed-point tenths, 9B vs 17B
_T_PAIR_I16 = 17  # 2x int16 that stay ints (tile positions, indices, ticks), 5B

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
    # Protocol 10: the co-op bubble
    "bubble",
    # Protocol 11: the first wall kick (scripts/wall_kick.py)
    "kick_side",
    "kick_y",
    # ... and a projectile's range
    "max_range",
    "traveled",
    # Protocol 12: crumbling blocks in snapshots
    "crumbles",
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


def _decode_input(data: bytes, pos: int) -> Tuple[Dict[str, Any], int]:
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
            name = data[pos : pos + slen].decode("utf-8")
            pos += slen
        else:
            name = _ACTION_NAMES[aid]
        if has_act_tick:
            (delta_t,) = _UNPACK_I16(data, pos)
            pos += 2
            actions.append([seq, name, tick + delta_t])
        else:
            actions.append([seq, name])
    payload["actions"] = actions
    return payload, pos


def _encode_value(
    val: Any,
    buf: bytearray,
    *,
    _intern_get=_INTERN_TO_ID.get,
    _pack_u16=_PACK_U16,
    _pack_i16=_PACK_I16,
    _pack_i32=_PACK_I32,
    _pack_i64=_PACK_I64,
    _pack_f64=_PACK_F64,
    _pack_pair_f64=_PACK_PAIR_F64,
    _pack_pair_dec16=_PACK_PAIR_DEC16,
    _pack_pair_dec32=_PACK_PAIR_DEC32,
    _pack_pair_i16=_PACK_PAIR_I16,
    _round=round,
) -> None:
    if val is None:
        buf.append(_T_NONE)
        return
    t = type(val)
    if t is int:
        if -128 <= val <= 127:
            buf.append(_T_I8)
            buf.append(val & 0xFF)
        elif -32768 <= val <= 32767:
            buf.append(_T_I16)
            buf.extend(_pack_i16(val))
        elif -2147483648 <= val <= 2147483647:
            buf.append(_T_I32)
            buf.extend(_pack_i32(val))
        elif -9223372036854775808 <= val <= 9223372036854775807:
            buf.append(_T_I64)
            buf.extend(_pack_i64(val))
        else:
            raw = str(val).encode("ascii")
            buf.append(_T_BIGINT)
            buf.extend(_pack_u16(len(raw)))
            buf.extend(raw)
    elif t is str:
        iid = _intern_get(val)
        if iid is not None:
            buf.append(_T_INTERN)
            buf.append(iid)
        else:
            raw = val.encode("utf-8", "replace")  # a lone surrogate becomes "?"
            n = len(raw)
            if n < 256:
                buf.append(_T_STR8)
                buf.append(n)
            else:
                buf.append(_T_STR16)
                buf.extend(_pack_u16(n))
            buf.extend(raw)
    elif t is dict:
        n = len(val)
        buf.append(_T_DICT)
        if n < 255:
            buf.append(n)
        else:
            buf.append(255)
            buf.extend(_pack_u16(n))
        for k, v in val.items():
            tk = type(k)
            if tk is str:
                iid = _intern_get(k)
                if iid is not None:
                    buf.append(_T_INTERN)
                    buf.append(iid)
                else:
                    _encode_value(k, buf)
            elif tk is int and -128 <= k <= 127:
                buf.append(_T_I8)
                buf.append(k & 0xFF)
            else:
                _encode_value(k, buf)
            _encode_value(v, buf)
    elif t is list or t is tuple:
        n = len(val)
        # Fast path for pairs. Two ints stay ints (a client indexes lists with them);
        # a 2D position/velocity vector [x, y] with a float in it decodes to floats
        if n == 2:
            v0, v1 = val[0], val[1]
            t0, t1 = type(v0), type(v1)
            if t0 is int and t1 is int:
                if -32768 <= v0 <= 32767 and -32768 <= v1 <= 32767:
                    buf.append(_T_PAIR_I16)
                    buf.extend(_pack_pair_i16(v0, v1))
                    return
            elif (t0 is float or t0 is int) and (t1 is float or t1 is int):
                f0 = float(v0)
                f1 = float(v1)
                # Lossless fixed-point tenths for quantized vectors (enemies, projectiles)
                if -214748364.0 <= f0 <= 214748364.0 and -214748364.0 <= f1 <= 214748364.0:
                    i0 = _round(f0 * 10.0)
                    i1 = _round(f1 * 10.0)
                    if i0 / 10.0 == f0 and i1 / 10.0 == f1:
                        if -32768 <= i0 <= 32767 and -32768 <= i1 <= 32767:
                            buf.append(_T_PAIR_DEC16)
                            buf.extend(_pack_pair_dec16(i0, i1))
                            return
                        buf.append(_T_PAIR_DEC32)
                        buf.extend(_pack_pair_dec32(i0, i1))
                        return
                buf.append(_T_PAIR_F64)
                buf.extend(_pack_pair_f64(f0, f1))
                return
        buf.append(_T_LIST)
        if n < 255:
            buf.append(n)
        else:
            buf.append(255)
            buf.extend(_pack_u16(n))
        for item in val:
            _encode_value(item, buf)
    elif t is float:
        buf.append(_T_F64)
        buf.extend(_pack_f64(val))
    elif t is bool:
        buf.append(_T_TRUE if val else _T_FALSE)
    else:
        # Subclasses (e.g. IntEnum, etc.)
        if isinstance(val, bool):
            buf.append(_T_TRUE if val else _T_FALSE)
        elif isinstance(val, int):
            _encode_value(int(val), buf)
        elif isinstance(val, float):
            buf.append(_T_F64)
            buf.extend(_pack_f64(float(val)))
        else:
            _encode_value(str(val), buf)


def _decode_value(
    data: bytes,
    pos: int,
    depth: int = 0,
    *,
    _intern=_INTERN_STRINGS,
    _unpack_u16=_UNPACK_U16,
    _unpack_i16=_UNPACK_I16,
    _unpack_i32=_UNPACK_I32,
    _unpack_i64=_UNPACK_I64,
    _unpack_f64=_UNPACK_F64,
    _unpack_pair_f64=_UNPACK_PAIR_F64,
    _unpack_pair_dec16=_UNPACK_PAIR_DEC16,
    _unpack_pair_dec32=_UNPACK_PAIR_DEC32,
    _unpack_pair_i16=_UNPACK_PAIR_I16,
) -> Tuple[Any, int]:
    tag = data[pos]
    pos += 1
    if tag == _T_INTERN:
        return _intern[data[pos]], pos + 1
    if tag == _T_I8:
        v = data[pos]
        return (v - 256 if v >= 128 else v), pos + 1
    if tag == _T_DICT:
        if depth >= MAX_DEPTH:
            raise ValueError("nested too deep")
        depth += 1
        n = data[pos]
        pos += 1
        if n == 255:
            (n,) = _unpack_u16(data, pos)
            pos += 2
        out_d: Dict[Any, Any] = {}
        for _ in range(n):
            ktag = data[pos]
            if ktag == _T_INTERN:
                k: Any = _intern[data[pos + 1]]
                pos += 2
            elif ktag == _T_I8:
                kv = data[pos + 1]
                k = kv - 256 if kv >= 128 else kv
                pos += 2
            else:
                k, pos = _decode_value(data, pos, depth)
            v, pos = _decode_value(data, pos, depth)
            out_d[k] = v
        return out_d, pos
    if tag == _T_PAIR_DEC16:
        i0, i1 = _unpack_pair_dec16(data, pos)
        return [i0 / 10.0, i1 / 10.0], pos + 4
    if tag == _T_PAIR_I16:
        return list(_unpack_pair_i16(data, pos)), pos + 4
    if tag == _T_PAIR_F64:
        x, y = _unpack_pair_f64(data, pos)
        return [x, y], pos + 16
    if tag == _T_PAIR_DEC32:
        i0, i1 = _unpack_pair_dec32(data, pos)
        return [i0 / 10.0, i1 / 10.0], pos + 8
    if tag == _T_I16:
        (v,) = _unpack_i16(data, pos)
        return v, pos + 2
    if tag == _T_LIST:
        if depth >= MAX_DEPTH:
            raise ValueError("nested too deep")
        depth += 1
        n = data[pos]
        pos += 1
        if n == 255:
            (n,) = _unpack_u16(data, pos)
            pos += 2
        out = []
        for _ in range(n):
            item, pos = _decode_value(data, pos, depth)
            out.append(item)
        return out, pos
    if tag == _T_FALSE:
        return False, pos
    if tag == _T_TRUE:
        return True, pos
    if tag == _T_NONE:
        return None, pos
    if tag == _T_F64:
        (v,) = _unpack_f64(data, pos)
        return v, pos + 8
    if tag == _T_I32:
        (v,) = _unpack_i32(data, pos)
        return v, pos + 4
    if tag == _T_STR8:
        n = data[pos]
        pos += 1
        return data[pos : pos + n].decode("utf-8"), pos + n
    if tag == _T_STR16:
        (n,) = _unpack_u16(data, pos)
        pos += 2
        return data[pos : pos + n].decode("utf-8"), pos + n
    if tag == _T_I64:
        (v,) = _unpack_i64(data, pos)
        return v, pos + 8
    if tag == _T_BIGINT:
        (n,) = _unpack_u16(data, pos)
        pos += 2
        return int(data[pos : pos + n].decode("ascii")), pos + n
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


def _inflate(data: bytes) -> bytes:
    """zlib.decompress with an output limit; ValueError beyond it or for a cut-off stream."""
    stream = zlib.decompressobj()
    out = stream.decompress(data, MAX_BODY_BYTES)
    if not stream.eof:
        raise ValueError("compressed body too large or incomplete")
    return out


def _check_json_value(value: Any, depth: int = 0) -> None:
    """Refuse what JSON can express but the binary codec cannot: deep nesting, lone surrogates."""
    if isinstance(value, str):
        value.encode("utf-8")  # UnicodeEncodeError is a ValueError
    elif isinstance(value, (dict, list)):
        if depth >= MAX_DEPTH:
            raise ValueError("nested too deep")
        if isinstance(value, dict):
            for key in value:
                key.encode("utf-8")
            value = value.values()
        for item in value:
            _check_json_value(item, depth + 1)


def _json_u32(value: Any) -> int:
    number = int(value)
    if not 0 <= number <= _MAX_U32:
        raise ValueError("header field out of range")
    return number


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
                body = _inflate(body)
            pos = 0
            if type_id == _MSG_TYPE_CUSTOM:
                tlen = body[pos]
                pos += 1
                msg_type = body[pos : pos + tlen].decode("utf-8")
                pos += tlen
            elif type_id < len(_MSG_TYPES):
                msg_type = _MSG_TYPES[type_id]
            else:
                return None
            fmt = body[pos]
            pos += 1
            if fmt == _FMT_INPUT:
                payload, pos = _decode_input(body, pos)
            elif fmt == _FMT_VALUE:
                payload, pos = _decode_value(body, pos)
                if not isinstance(payload, dict):
                    return None
            else:
                return None
            if pos != len(body):
                return None
            return seq, ack, ack_bf, send_time, Message(type=msg_type, payload=payload)
        except (IndexError, KeyError, TypeError, ValueError, UnicodeDecodeError, struct.error, zlib.error):
            return None

    # Legacy JSON / compressed-JSON fallback
    if magic == MAGIC_JSON_ZLIB or magic == MAGIC_JSON_RAW:
        try:
            raw = _inflate(data[1:]) if magic == MAGIC_JSON_ZLIB else data
            parsed = json.loads(raw.decode("utf-8"))
            hdr = parsed["header"]
            msg = parsed["message"]
            msg_type, payload = msg["type"], msg["payload"]
            if not isinstance(hdr, dict) or not isinstance(msg_type, str) or not isinstance(payload, dict):
                return None
            _check_json_value(msg_type)
            _check_json_value(payload)
            return (
                _json_u32(hdr.get("sequence", 0)),
                _json_u32(hdr.get("ack", 0)),
                _json_u32(hdr.get("ack_bitfield", 0)),
                float(hdr.get("time", 0.0)),
                Message(type=msg_type, payload=payload),
            )
        # RecursionError: the JSON parser itself, on deeply nested input
        except (KeyError, TypeError, ValueError, OverflowError, RecursionError, zlib.error):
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
