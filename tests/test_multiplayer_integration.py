"""Integration tests for multiplayer pipeline (MP-06).

Tests the full HeadlessGame + GameServer + GameClient pipeline end-to-end.
Uses ports 20001+ to avoid conflicts with existing tests.
"""

from __future__ import annotations

import os
import time

import pygame
import pytest

# Ensure testing mode
os.environ["NINJA_GAME_TESTING"] = "1"

from scripts.network.game_client import GameClient
from scripts.network.game_server import GameServer
from scripts.network.headless_game import HeadlessGame
from scripts.snapshot import SnapshotService


@pytest.fixture(autouse=True)
def init_pygame():
    """Ensure pygame is initialized for physics Rect usage."""
    pygame.init()
    yield


def _pump(server: GameServer, clients: list[GameClient], ticks: int = 1) -> None:
    """Run server + client update loops for N ticks."""
    for _ in range(ticks):
        server.update()
        for c in clients:
            c.update()
        time.sleep(0.005)


class TestHeadlessGame:
    """Tests for HeadlessGame in isolation."""

    def test_create_headless_game(self):
        game = HeadlessGame(level=0)
        assert game.tick == 0
        assert game.tilemap is not None
        assert game.players == []

    def test_add_and_remove_player(self):
        game = HeadlessGame(level=0)
        player = game.add_player(player_id=1)
        assert player.id == 1
        assert len(game.players) == 1
        assert game.player == player

        player2 = game.add_player(player_id=2)
        assert len(game.players) == 2

        removed = game.remove_player(1)
        assert removed is not None
        assert removed.id == 1
        assert len(game.players) == 1
        assert game.player == player2

    def test_simulate_tick_increments(self):
        game = HeadlessGame(level=0)
        game.add_player(player_id=1)
        assert game.tick == 0
        game.simulate_tick()
        assert game.tick == 1
        game.simulate_tick()
        assert game.tick == 2

    def test_pending_inputs_applied(self):
        game = HeadlessGame(level=0)
        player = game.add_player(player_id=1)
        initial_pos = list(player.pos)

        # Apply rightward movement for several ticks
        for _ in range(10):
            game._pending_inputs[1] = (1, 0)
            game.simulate_tick()

        # Player should have moved right
        assert player.pos[0] > initial_pos[0]

    def test_remove_nonexistent_player(self):
        game = HeadlessGame(level=0)
        result = game.remove_player(999)
        assert result is None


class TestMultiplayerIntegration:
    """End-to-end tests with HeadlessGame + GameServer + GameClient."""

    def test_client_connects_and_receives_snapshot(self):
        game = HeadlessGame(level=0)
        server = GameServer(port=20001, max_clients=4, game=game)
        server.on_player_join(lambda pid, name: game.add_player(pid))
        server.on_player_leave(lambda pid, reason: game.remove_player(pid))

        client = GameClient(server_host="127.0.0.1", server_port=20001, player_name="Test1")
        client.connect()

        try:
            # Run enough ticks for connection + snapshot broadcast
            _pump(server, [client], ticks=20)

            assert client.is_connected
            assert client.player_id is not None
            assert len(game.players) == 1

            # Run more ticks to get a snapshot
            for _ in range(10):
                game.simulate_tick()
                server.update()
                client.update()
                time.sleep(0.005)

            snapshot = client.get_latest_snapshot()
            assert snapshot is not None
            assert len(snapshot.players) == 1
            assert snapshot.players[0].id == client.player_id
        finally:
            server.shutdown()
            client.close()

    def test_inputs_move_player(self):
        game = HeadlessGame(level=0)
        server = GameServer(port=20002, max_clients=4, game=game)
        server.on_player_join(lambda pid, name: game.add_player(pid))
        server.on_player_leave(lambda pid, reason: game.remove_player(pid))

        client = GameClient(server_host="127.0.0.1", server_port=20002, player_name="Mover")
        client.connect()

        try:
            # Connect
            _pump(server, [client], ticks=20)
            assert client.is_connected

            # Record initial position from snapshot
            for _ in range(10):
                game.simulate_tick()
                server.update()
                client.update()
                time.sleep(0.005)

            initial_snapshot = client.get_latest_snapshot()
            assert initial_snapshot is not None
            initial_x = initial_snapshot.players[0].pos[0]

            # Hold "right" for several ticks
            for _i in range(30):
                client.send_input_state((False, True), [])
                server.process_inputs()
                game.simulate_tick()
                server.post_tick()
                client.update()
                time.sleep(0.005)

            final_snapshot = client.get_latest_snapshot()
            assert final_snapshot is not None
            final_x = final_snapshot.players[0].pos[0]

            # Player should have moved right
            assert final_x > initial_x
        finally:
            server.shutdown()
            client.close()

    def test_two_clients_see_each_other(self):
        game = HeadlessGame(level=0)
        server = GameServer(port=20003, max_clients=4, game=game)
        server.on_player_join(lambda pid, name: game.add_player(pid))
        server.on_player_leave(lambda pid, reason: game.remove_player(pid))

        client1 = GameClient(server_host="127.0.0.1", server_port=20003, player_name="P1")
        client2 = GameClient(server_host="127.0.0.1", server_port=20003, player_name="P2")
        client1.connect()

        try:
            # Connect client 1
            _pump(server, [client1], ticks=15)
            assert client1.is_connected

            # Connect client 2
            client2.connect()
            _pump(server, [client1, client2], ticks=15)
            assert client2.is_connected

            assert len(game.players) == 2

            # Run ticks to broadcast snapshot
            for _ in range(15):
                game.simulate_tick()
                server.update()
                client1.update()
                client2.update()
                time.sleep(0.005)

            # Both clients should see 2 players
            snap1 = client1.get_latest_snapshot()
            snap2 = client2.get_latest_snapshot()
            assert snap1 is not None
            assert snap2 is not None
            assert len(snap1.players) == 2
            assert len(snap2.players) == 2
        finally:
            server.shutdown()
            client1.close()
            client2.close()

    def test_disconnect_removes_player(self):
        game = HeadlessGame(level=0)
        server = GameServer(port=20004, max_clients=4, game=game)
        server.on_player_join(lambda pid, name: game.add_player(pid))
        server.on_player_leave(lambda pid, reason: game.remove_player(pid))

        client1 = GameClient(server_host="127.0.0.1", server_port=20004, player_name="Stay")
        client2 = GameClient(server_host="127.0.0.1", server_port=20004, player_name="Leave")
        client1.connect()

        try:
            _pump(server, [client1], ticks=15)
            client2.connect()
            _pump(server, [client1, client2], ticks=15)
            assert len(game.players) == 2

            # Disconnect client 2
            client2.disconnect()
            _pump(server, [client1], ticks=15)

            assert len(game.players) == 1

            # Run more ticks to get updated snapshot
            for _ in range(10):
                game.simulate_tick()
                server.update()
                client1.update()
                time.sleep(0.005)

            snap = client1.get_latest_snapshot()
            assert snap is not None
            assert len(snap.players) == 1
        finally:
            server.shutdown()
            client1.close()
            client2.close()

    def test_lost_snapshots_do_not_break_the_delta_chain(self):
        """Deltas go against the acked snapshot: a lost packet costs that snapshot, nothing more."""
        game = HeadlessGame(level=0)
        server = GameServer(port=20005, max_clients=4, game=game)
        server.on_player_join(lambda pid, name: game.add_player(pid))
        server.on_player_leave(lambda pid, reason: game.remove_player(pid))
        client = GameClient(server_host="127.0.0.1", server_port=20005, player_name="Lossy")
        client.connect()

        send = server.transport.send
        snapshots = [0]

        def lossy_send(msg, addr):
            if msg.type == "snapshot":
                snapshots[0] += 1
                if snapshots[0] % 4 == 0:
                    return True  # lost on the way
            return send(msg, addr)

        server.transport.send = lossy_send
        try:
            _pump(server, [client], ticks=15)
            assert client.is_connected
            fulls = None
            for i in range(120):
                game.simulate_tick()
                server.update()
                client.update()
                client.send_input_state((i % 40 < 20, i % 40 >= 20), [])
                if i == 10:
                    fulls = client.net_stats["fulls_recv"]
                time.sleep(0.003)

            assert snapshots[0] >= 50
            assert client.net_stats["deltas_dropped"] == 0
            assert client.net_stats["deltas_deferred"] == 0
            assert client.net_stats["fulls_recv"] == fulls  # once acked, deltas only
            newest = client.get_latest_snapshot()
            assert SnapshotService.serialize(newest) == SnapshotService.serialize(server._sent_snapshots[newest.tick])
        finally:
            server.shutdown()
            client.close()

    @pytest.mark.parametrize("level,port", [(5, 20006), (9, 20007)])
    def test_level_5_plus_players_spawn_over_udp(self, level: int, port: int):
        """Regression test: Level 5+ snapshots (26-74 enemies) must arrive over real UDP so players spawn."""
        game = HeadlessGame(level=level)
        server = GameServer(port=port, max_clients=4, game=game)
        server.on_player_join(lambda pid, name: game.add_player(pid, name=name))
        server.on_player_leave(lambda pid, reason: game.remove_player(pid))

        client = GameClient(server_host="127.0.0.1", server_port=port, player_name="Tester")
        client.connect()
        try:
            _pump(server, [client], ticks=20)
            assert client.is_connected
            assert client.level == level

            for _ in range(12):
                game.simulate_tick()
                server.update()
                client.update()
                time.sleep(0.005)

            snap = client.get_latest_snapshot()
            assert snap is not None, f"Client never received snapshot for level {level}"
            assert snap.level == level
            assert len(snap.players) == 1
            assert snap.players[0].id == client.player_id
            assert snap.players[0].name == "Tester"
        finally:
            server.shutdown()
            client.close()

    def test_round_loop_countdown_finish_and_auto_advance_over_udp(self):
        """End-to-end over UDP: countdown -> playing -> flag win -> results -> next level."""
        game = HeadlessGame(level=5, mode="race", countdown_ticks=4, finish_ticks=4)
        server = GameServer(port=20008, max_clients=4, game=game)
        server.on_player_join(lambda pid, name: game.add_player(pid, name=name))
        server.on_player_leave(lambda pid, reason: game.remove_player(pid))

        client = GameClient(server_host="127.0.0.1", server_port=20008, player_name="Racer")
        client.connect()
        try:
            _pump(server, [client], ticks=20)
            assert client.is_connected
            assert client.mode == "race"

            # Tick through countdown -> playing
            for _ in range(6):
                server.process_inputs()
                game.simulate_tick()
                server.post_tick()
                client.update()
                time.sleep(0.005)
            snap = client.get_latest_snapshot()
            assert snap is not None and snap.phase == "playing"

            # Touch finish flag on Level 5 -> finished phase synced to client
            flag = game.flags[0]
            game.players[0].pos = [float(flag.x), float(flag.y)]
            for _ in range(2):
                server.process_inputs()
                game.simulate_tick()
                server.post_tick()
                client.update()
                time.sleep(0.005)
            snap = client.get_latest_snapshot()
            assert snap is not None
            assert snap.phase == "finished"
            assert snap.winner_id == client.player_id
            expected_next = snap.next_level
            assert expected_next is not None and expected_next != 5

            # Tick past finish_ticks -> server advances to next level & forces full snapshot
            for _ in range(8):
                server.process_inputs()
                game.simulate_tick()
                server.post_tick()
                client.update()
                time.sleep(0.005)
            snap = client.get_latest_snapshot()
            assert snap is not None
            assert snap.level == expected_next
            assert client.level == expected_next
            assert snap.round_number == 2
            assert len(snap.players) == 1
        finally:
            server.shutdown()
            client.close()

    def test_host_led_round_loop_over_udp_with_guest_rejection_and_dedup(self):
        """End-to-end over UDP: host token auth, guest rejection, and full host-led round loop."""
        game = HeadlessGame(level=5, mode="race", countdown_ticks=3, host_controlled=True)
        server = GameServer(port=20009, max_clients=4, game=game, host_token="night-secret")
        server.on_player_join(lambda pid, name: game.add_player(pid, name=name))
        server.on_player_leave(lambda pid, reason: game.remove_player(pid))

        guest = GameClient(server_host="127.0.0.1", server_port=20009, player_name="Guest")
        host = GameClient(
            server_host="127.0.0.1",
            server_port=20009,
            player_name="Host",
            host_token="night-secret",
        )
        try:
            # Guest connects first, host connects second with host_token -> host still wins authority
            guest.connect()
            _pump(server, [guest], ticks=15)
            assert guest.is_connected
            assert guest.is_host is False

            host.connect()
            _pump(server, [guest, host], ticks=15)
            assert host.is_connected
            assert host.is_host is True
            assert game.host_id == host.player_id
            assert game.phase == "lobby"

            def _step(n: int) -> None:
                for _ in range(n):
                    server.process_inputs()
                    game.simulate_tick()
                    server.post_tick()
                    host.update()
                    guest.update()
                    time.sleep(0.005)

            _step(4)
            assert host.get_latest_snapshot().phase == "lobby"
            assert guest.get_latest_snapshot().phase == "lobby"

            # Guest cannot start the round
            guest.send_host_command("start_round")
            _step(4)
            assert game.phase == "lobby"
            assert not guest._pending_host_cmds  # server acked rejection so guest stops retrying

            # Host starts the round -> countdown -> playing
            host.send_host_command("start_round")
            _step(2)
            assert not host._pending_host_cmds  # acked by server
            assert game.phase == "countdown"
            _step(4)
            assert game.phase == "playing"
            assert host.get_latest_snapshot().phase == "playing"
            assert guest.get_latest_snapshot().phase == "playing"

            # Host reaches finish flag -> finished (stays finished, no auto-advance)
            host_player = next(p for p in game.players if p.id == host.player_id)
            flag = game.flags[0]
            host_player.pos = [float(flag.x), float(flag.y)]
            _step(6)
            assert game.phase == "finished"
            assert game.winner_id == host.player_id
            assert game.session_wins[host.player_id] == 1
            expected_next = game.next_level
            assert host.get_latest_snapshot().phase == "finished"
            assert guest.get_latest_snapshot().phase == "finished"

            # Duplicate next_level with same seq must NOT advance twice
            seq = host.send_host_command("next_level")
            # Simulate a duplicate UDP delivery of the same seq
            from scripts.network.messages import Message

            dup_msg = Message(type="host_command", payload={"seq": seq, "cmd": "next_level"})
            host.transport.send(dup_msg, host.server_address)
            _step(6)
            assert game.level == expected_next
            assert game.round_number == 2
            assert game.phase == "lobby"
            assert host.get_latest_snapshot().level == expected_next
            assert guest.get_latest_snapshot().level == expected_next
            assert host.get_latest_snapshot().phase == "lobby"
            assert guest.get_latest_snapshot().phase == "lobby"

            # Host starts round 2 -> countdown -> playing
            host.send_host_command("start_round")
            _step(6)
            assert game.phase == "playing"
            assert host.get_latest_snapshot().phase == "playing"
        finally:
            server.shutdown()
            host.close()
            guest.close()
