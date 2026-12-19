"""Malformed and hostile packets are dropped; server and clients go on (stress test, December 2026)."""

import json
import struct
import time
import tracemalloc
import zlib

import pytest

from scripts.network import codec
from scripts.network.client_state import ClientState
from scripts.network.codec import MAGIC_BIN, MAGIC_BIN_ZLIB, decode_packet, encode_packet
from scripts.network.game_client import GameClient
from scripts.network.game_server import MAX_NAME_CHARS, GameServer
from scripts.network.messages import PROTOCOL_VERSION, Message
from scripts.network.netstats import LinkStats
from scripts.network.udp_transport import UDPTransport

ADDR = ("127.0.0.1", 5000)


def packed(msg_type, payload, seq=0):
    return encode_packet(seq, 0, 0, time.time(), Message(msg_type, payload))


def binary(body, magic=MAGIC_BIN, type_id=1):
    return codec._HEADER_STRUCT.pack(magic, type_id, 0, 0, 0, 0.0) + body


def as_json(message, header=None):
    return json.dumps({"header": {} if header is None else header, "message": message}).encode()


HEARTBEAT = {"type": "heartbeat", "payload": {}}

MALFORMED = {
    "deep binary list": binary(b"\x02" + b"\x0b\x01" * 5000 + b"\x00"),
    "deep binary dict": binary(b"\x02" + b"\x0c\x01\x03\x00" * 5000 + b"\x00"),
    "deep json list": b'{"header":' + b"[" * 60000,
    "deep json payload": b'{"header":{},"message":{"type":"x","payload":{"a":' + b"[" * 500 + b"]" * 500 + b"}}}",
    "json is a list": b'{"header":{},"message":[]}',
    "json header is a list": as_json(HEARTBEAT, [1]),
    "json sequence is infinite": b'{"header":{"sequence":Infinity},"message":{"type":"heartbeat","payload":{}}}',
    "json sequence is NaN": b'{"header":{"sequence":NaN},"message":{"type":"heartbeat","payload":{}}}',
    "json sequence out of range": as_json(HEARTBEAT, {"sequence": 1 << 40}),
    "json sequence negative": as_json(HEARTBEAT, {"sequence": -1}),
    "json payload is a list": as_json({"type": "input", "payload": [1]}),
    "json type is a list": as_json({"type": ["x"], "payload": {}}),
    "json lone surrogate": as_json({"type": "connect_request", "payload": {"player_name": "\ud800"}}),
    "json lone surrogate in a key": as_json({"type": "heartbeat", "payload": {"report": {"\ud800": 1}}}),
    "zlib bomb": binary(zlib.compress(b"\x02" + b"\x00" * 60_000_000, 9), MAGIC_BIN_ZLIB),
    "json zlib bomb": b"Z" + zlib.compress(b" " * 60_000_000, 9),
    "cut-off zlib stream": binary(zlib.compress(b"\x02\x0c\x00" * 200)[:-6], MAGIC_BIN_ZLIB),
}


class TestCodec:
    @pytest.mark.parametrize("name", MALFORMED)
    def test_malformed_packet_is_none(self, name):
        assert decode_packet(MALFORMED[name]) is None

    def test_zlib_bomb_is_not_inflated(self):
        data = MALFORMED["zlib bomb"]
        tracemalloc.start()
        try:
            decode_packet(data)
            assert tracemalloc.get_traced_memory()[1] < 4 * codec.MAX_BODY_BYTES
        finally:
            tracemalloc.stop()

    def test_legacy_json_still_decodes(self):
        raw = as_json({"type": "heartbeat", "payload": {"client_time": 1.5}}, {"sequence": 7, "ack": 3, "time": 2.0})
        for data in (raw, b"Z" + zlib.compress(raw)):
            seq, ack, _bits, sent, msg = decode_packet(data)
            assert (seq, ack, sent, msg.type, msg.payload) == (7, 3, 2.0, "heartbeat", {"client_time": 1.5})

    def test_large_snapshot_still_roundtrips(self):
        payload = {"tick": 1, "data": {"enemies": [{"id": i, "name": f"enemy {i}"} for i in range(5000)]}}
        assert decode_packet(packed("snapshot", payload))[4].payload == payload

    def test_lone_surrogate_encodes(self):
        assert decode_packet(packed("player_joined", {"player_name": "a\ud800"}))[4].payload == {"player_name": "a?"}


class TestTransport:
    def test_sequence_jump_needs_no_big_integer(self):
        with UDPTransport("127.0.0.1") as t:
            t._update_ack_tracking(ADDR, 0)
            tracemalloc.start()
            try:
                t._update_ack_tracking(ADDR, 0xFFFFFFFF)
                assert tracemalloc.get_traced_memory()[1] < 100_000
            finally:
                tracemalloc.stop()
            assert t.get_ack_status(ADDR) == (0xFFFFFFFF, 0)

    @pytest.mark.parametrize("shift", [1, 2, 31, 32, 33, 40])
    def test_ack_bits_match_the_window(self, shift):
        with UDPTransport("127.0.0.1") as t:
            for seq in (0, 1, 1 + shift):
                t._update_ack_tracking(ADDR, seq)
            expected = ((1 << shift) | (1 << (shift - 1))) & 0xFFFFFFFF
            assert t.get_ack_status(ADDR) == (1 + shift, expected)

    def test_infinite_send_time_leaves_jitter_alone(self):
        link = LinkStats()
        for seq, sent in enumerate((100.0, float("inf"), float("nan"), 1e308, 100.1)):
            link.on_receive(seq, 50, 100.2, sent)
        assert 0.0 <= link.jitter < 1.0


@pytest.fixture
def server():
    s = GameServer(port=0)
    yield s
    s.shutdown()


class Inbox:
    """Feeds raw datagrams through the transport's own parsing."""

    def __init__(self, transport, addr=ADDR):
        self.transport, self.addr, self.data = transport, addr, []
        transport.receive = self.receive

    def receive(self):
        while self.data:
            got = self.transport._accept(self.data.pop(0), self.addr, time.time())
            if got is not None:
                return got
        return None


def connect(server, **extra):
    inbox = Inbox(server.transport)
    sent = []
    server.transport.send = lambda msg, addr: bool(sent.append(decode_packet(packed(msg.type, msg.payload))[4])) or True
    inbox.data.append(packed("connect_request", {"player_name": "A", "version": PROTOCOL_VERSION, **extra}))
    server.process_inputs()
    return inbox, sent


class TestServer:
    def test_goes_on_after_every_malformed_packet(self, server):
        inbox, sent = connect(server)
        for data in MALFORMED.values():
            inbox.data += [data, packed("heartbeat", {"client_time": 1.0})]
        sent.clear()
        server.process_inputs()
        assert [m.type for m in sent] == ["heartbeat_ack"] * len(MALFORMED)

    @pytest.mark.parametrize("tick", ["x", None, float("nan"), float("inf"), [1], True, 10**30, 10_000])
    def test_bad_action_tick_drops_only_that_action(self, server, tick):
        inbox, _ = connect(server)
        client = server.clients.get_client(ADDR)
        actions = [[1, "jump", tick], [2, "dash", 5]]
        inbox.data.append(packed("input", {"tick": 5, "move": [False, True], "history": [], "actions": actions}))
        server.process_inputs()
        assert client.queued_actions == {5: ["dash"]}

    def test_action_name_must_be_text(self, server):
        inbox, _ = connect(server)
        inbox.data.append(packed("input", {"tick": 5, "move": [0, 1], "actions": [[1, ["jump"], 5], [2, None]]}))
        server.process_inputs()
        assert server.clients.get_client(ADDR).queued_actions == {}

    def test_late_actions_are_bounded(self):
        client = ClientState(player_id=1, player_name="A", address=ADDR)
        client.receive_input(5, [False, True], [])
        client.take_steps()
        for seq in range(1, 1000):
            client.receive_input(5, [False, True], [[seq, "jump", 5]])
        assert len(client.late_actions) <= 32

    @pytest.mark.parametrize(
        "raw, name",
        [({"a": 1}, "Player"), (None, "Player"), ("  ", "Player"), ("\x1b[2J", "[2J"), ("Jörg 忍", "Jörg 忍")],
    )
    def test_player_name_is_cleaned(self, server, raw, name):
        connect(server, player_name=raw)
        assert server.clients.get_client(ADDR).player_name == name

    def test_player_name_is_bounded(self, server):
        connect(server, player_name="x" * 60000)
        assert server.clients.get_client(ADDR).player_name == "x" * MAX_NAME_CHARS

    def test_client_time_echo_must_be_a_number(self, server):
        inbox, sent = connect(server)
        inbox.data.append(packed("heartbeat", {"client_time": ["x"] * 1000}))
        server.process_inputs()
        assert sent[-1].payload["client_time"] == 0.0

    def test_failing_handler_does_not_end_the_server(self, server):
        inbox, sent = connect(server)

        def boom(payload, addr):
            raise RuntimeError("boom")

        server._handle_input = boom
        inbox.data += [packed("input", {"tick": 1}), packed("heartbeat", {"client_time": 2.0})]
        server.process_inputs()
        assert sent[-1].payload["client_time"] == 2.0
        assert server.netstats.totals["bad_messages"] == 1


class TestClient:
    def test_goes_on_after_malformed_messages(self):
        client = GameClient(server_host="127.0.0.1", server_port=5000)
        try:
            inbox = Inbox(client.transport, client.server_address)
            client.connect()
            bad = [
                packed("connect_accept", {}),
                packed("snapshot", {}),
                packed("snapshot", {"tick": "x", "data": None}),
                packed("heartbeat_ack", {"hold_ms": "x"}),
                packed("player_joined", {}),
            ]
            accept = {"player_id": 1, "server_tick": 10}
            inbox.data += [*MALFORMED.values(), *bad, packed("connect_accept", accept), *bad]
            client.update()
            assert client.is_connected and client.player_id == 1
        finally:
            client.close()


def test_struct_header_is_unchanged():
    assert codec._HEADER_STRUCT.format == "!BBIIId" and struct.calcsize("!BBIIId") == 22 and PROTOCOL_VERSION == 12
