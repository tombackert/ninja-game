"""UDP network-impairment proxy for multiplayer testing (real processes).

Sits between a game client and the dedicated server and applies realistic
internet / WLAN impairments to every packet in both directions:

- Base one-way delay (--delay-ms)
- Random jitter, uniform 0..jitter (--jitter-ms) with optional temporal
  correlation (--jitter-corr 0..1, reflecting random walk preserving uniform
  spread while modelling queue buildup/drain without artificial reordering)
- Random or Gilbert-Elliott burst packet loss (--loss, --c2s-loss, --s2c-loss,
  --burst-loss) with optional per-fragment MTU drop modelling (--mtu)
- Packet duplication (--dup) with a short reordered delivery offset
- Periodic "doze" windows emulating Wi-Fi power-save/aggregation:
  server->client packets arriving during a doze window are held and
  released together at its end (--doze-ms / --doze-period-ms)
- Periodic bidirectional latency spikes emulating congestion / roaming
  (--spike-ms / --spike-period-ms / --spike-duration-ms)

Multiple clients are supported (per-client NAT table). Per-second
forwarding stats are printed and optionally written as JSONL.

Usage:
    python tools/mp_netem.py --listen-port 21999 --server-port 21777 \
        --delay-ms 15 --jitter-ms 25 --jitter-corr 0.65 --loss 0.02 \
        --burst-loss 0.45 --doze-ms 80 --doze-period-ms 300 --seed 7
"""

from __future__ import annotations

import argparse
import heapq
import itertools
import json
import random
import select
import socket
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass
class ImpairmentConfig:
    delay_ms: float = 0.0
    jitter_ms: float = 0.0
    jitter_corr: float = 0.0
    loss: float = 0.0
    c2s_loss: Optional[float] = None
    s2c_loss: Optional[float] = None
    mtu: int = 0
    burst_loss: float = 0.0
    dup: float = 0.0
    doze_ms: float = 0.0
    doze_period_ms: float = 0.0
    spike_ms: float = 0.0
    spike_period_ms: float = 0.0
    spike_duration_ms: float = 150.0


class NetworkImpairment:
    """Deterministic per-packet network impairment model (testable without sockets)."""

    def __init__(self, cfg: ImpairmentConfig, *, seed: Optional[int] = None, start_time: float = 0.0) -> None:
        self.cfg = cfg
        self.rng = random.Random(seed)
        self.start = start_time
        self.in_burst: Dict[str, bool] = {"c2s": False, "s2c": False}
        self._jitter_u: Dict[str, float] = {"c2s": self.rng.random(), "s2c": self.rng.random()}
        self.stats: Dict[str, int] = {
            "c2s": 0,
            "s2c": 0,
            "dropped": 0,
            "held": 0,
            "frag_dropped": 0,
            "dups": 0,
            "spiked": 0,
        }

    def _loss_rate(self, s2c: bool) -> float:
        override = self.cfg.s2c_loss if s2c else self.cfg.c2s_loss
        return self.cfg.loss if override is None else override

    def should_drop(self, data_len: int, s2c: bool) -> bool:
        loss = self._loss_rate(s2c)
        if loss <= 0.0:
            return False
        direction = "s2c" if s2c else "c2s"
        mtu = self.cfg.mtu
        frags = max(1, (data_len + mtu - 1) // mtu) if mtu > 0 else 1
        burst = self.cfg.burst_loss
        for frag_idx in range(frags):
            if burst > 0.0 and self.in_burst[direction]:
                dropped = self.rng.random() < burst
            else:
                dropped = self.rng.random() < loss
            if burst > 0.0:
                self.in_burst[direction] = dropped
            if dropped:
                if frag_idx > 0 or frags > 1:
                    self.stats["frag_dropped"] += 1
                return True
        return False

    def sample_jitter_ms(self, s2c: bool) -> float:
        jitter_ms = self.cfg.jitter_ms
        if jitter_ms <= 0.0:
            return 0.0
        corr = max(0.0, min(0.99, self.cfg.jitter_corr))
        if corr <= 0.0:
            return self.rng.uniform(0.0, jitter_ms)
        direction = "s2c" if s2c else "c2s"
        # Reflecting random walk on [0, 1]: preserves a uniform marginal
        # distribution across [0, jitter_ms] while correlating consecutive packets.
        step = (self.rng.random() * 2.0 - 1.0) * (1.0 - corr)
        u = self._jitter_u[direction] + step
        if u < 0.0:
            u = -u
        elif u > 1.0:
            u = 2.0 - u
        u = max(0.0, min(1.0, u))
        self._jitter_u[direction] = u
        return u * jitter_ms

    def doze_release_time(self, now: float) -> Optional[float]:
        """If ``now`` falls inside a Wi-Fi doze window, return the window's end."""
        if self.cfg.doze_ms <= 0.0 or self.cfg.doze_period_ms <= 0.0:
            return None
        phase = ((now - self.start) * 1000.0) % self.cfg.doze_period_ms
        if phase < self.cfg.doze_ms:
            return now + (self.cfg.doze_ms - phase) / 1000.0
        return None

    def spike_extra_ms(self, now: float) -> float:
        """Bidirectional congestion/roaming spike delay in ms (0 outside spike windows)."""
        if self.cfg.spike_ms <= 0.0 or self.cfg.spike_period_ms <= 0.0:
            return 0.0
        dur = max(1.0, min(self.cfg.spike_duration_ms, self.cfg.spike_period_ms * 0.5))
        phase = ((now - self.start) * 1000.0) % self.cfg.spike_period_ms
        if phase < dur:
            # Smooth triangular ramp up/down over the spike window
            half = dur * 0.5
            weight = (phase / half) if phase <= half else ((dur - phase) / half)
            return self.cfg.spike_ms * max(0.25, weight)
        return 0.0

    def plan_deliveries(self, data_len: int, s2c: bool, now: float) -> List[float]:
        """Return 0, 1, or 2 delivery timestamps (``[]`` if dropped, 2 if duplicated)."""
        if self.should_drop(data_len, s2c):
            self.stats["dropped"] += 1
            return []
        delay_ms = self.cfg.delay_ms + self.sample_jitter_ms(s2c)
        extra_spike = self.spike_extra_ms(now)
        if extra_spike > 0.0:
            delay_ms += extra_spike
            self.stats["spiked"] += 1
        due = now + delay_ms / 1000.0
        if s2c:
            release = self.doze_release_time(due)
            if release is not None:
                due = release
                self.stats["held"] += 1
        self.stats["s2c" if s2c else "c2s"] += 1
        deliveries = [due]
        if self.cfg.dup > 0.0 and self.rng.random() < self.cfg.dup:
            self.stats["dups"] += 1
            deliveries.append(due + self.rng.uniform(1.0, 8.0) / 1000.0)
        return deliveries

    def reset_stats(self) -> Dict[str, int]:
        out = dict(self.stats)
        for k in self.stats:
            self.stats[k] = 0
        return out


def main() -> int:
    parser = argparse.ArgumentParser(description="UDP impairment proxy")
    parser.add_argument("--listen-host", default="127.0.0.1")
    parser.add_argument("--listen-port", type=int, required=True)
    parser.add_argument("--server-host", default="127.0.0.1")
    parser.add_argument("--server-port", type=int, required=True)
    parser.add_argument("--delay-ms", type=float, default=0.0, help="Base one-way delay per direction")
    parser.add_argument("--jitter-ms", type=float, default=0.0, help="Uniform random extra delay 0..jitter")
    parser.add_argument(
        "--jitter-corr",
        type=float,
        default=0.0,
        help="Temporal correlation of jitter (0 = independent white noise, 0.6..0.8 = realistic queue waves)",
    )
    parser.add_argument("--loss", type=float, default=0.0, help="Packet loss probability (0..1)")
    parser.add_argument("--c2s-loss", type=float, default=None, help="Optional client->server loss override")
    parser.add_argument("--s2c-loss", type=float, default=None, help="Optional server->client loss override")
    parser.add_argument(
        "--mtu",
        type=int,
        default=0,
        help="Optional MTU bytes: packets larger than MTU split into fragments and drop if any fragment is lost",
    )
    parser.add_argument(
        "--burst-loss",
        type=float,
        default=0.0,
        help="Gilbert-Elliott stay-in-loss probability (0 = independent loss, e.g. 0.4 = correlated bursts)",
    )
    parser.add_argument("--dup", type=float, default=0.0, help="Packet duplication probability (0..1)")
    parser.add_argument("--doze-ms", type=float, default=0.0, help="Server->client hold window length")
    parser.add_argument("--doze-period-ms", type=float, default=0.0, help="Doze window repeats every this many ms")
    parser.add_argument("--spike-ms", type=float, default=0.0, help="Bidirectional congestion spike extra delay (ms)")
    parser.add_argument("--spike-period-ms", type=float, default=0.0, help="Spike repeats every this many ms")
    parser.add_argument("--spike-duration-ms", type=float, default=150.0, help="Duration of each spike window (ms)")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--stats-file", default=None, help="Write per-second stats as JSONL")
    args = parser.parse_args()

    cfg = ImpairmentConfig(
        delay_ms=args.delay_ms,
        jitter_ms=args.jitter_ms,
        jitter_corr=args.jitter_corr,
        loss=args.loss,
        c2s_loss=args.c2s_loss,
        s2c_loss=args.s2c_loss,
        mtu=args.mtu,
        burst_loss=args.burst_loss,
        dup=args.dup,
        doze_ms=args.doze_ms,
        doze_period_ms=args.doze_period_ms,
        spike_ms=args.spike_ms,
        spike_period_ms=args.spike_period_ms,
        spike_duration_ms=args.spike_duration_ms,
    )
    start = time.perf_counter()
    model = NetworkImpairment(cfg, seed=args.seed, start_time=start)
    server_addr = (args.server_host, args.server_port)

    def _tune_socket(sock: socket.socket) -> None:
        sock.setblocking(False)
        for opt in (socket.SO_RCVBUF, socket.SO_SNDBUF):
            try:
                sock.setsockopt(socket.SOL_SOCKET, opt, 262144)
            except OSError:
                pass

    listen_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    listen_sock.bind((args.listen_host, args.listen_port))
    _tune_socket(listen_sock)

    # NAT table: one server-facing socket per client address
    client_to_sock: dict[tuple[str, int], socket.socket] = {}
    sock_to_client: dict[socket.socket, tuple[str, int]] = {}

    # Delivery queue: (due_time, seq, out_sock, dest_addr, data)
    queue: list[Tuple[float, int, socket.socket, Tuple[str, int], bytes]] = []
    seq = itertools.count()

    delays_ms: list[float] = []
    stats_fh = open(args.stats_file, "a") if args.stats_file else None
    last_report = start

    def schedule(out_sock: socket.socket, dest: tuple[str, int], data: bytes, s2c: bool) -> None:
        now = time.perf_counter()
        for due in model.plan_deliveries(len(data), s2c, now):
            delays_ms.append((due - now) * 1000.0)
            heapq.heappush(queue, (due, next(seq), out_sock, dest, data))

    print(
        f"[netem] {args.listen_host}:{args.listen_port} -> {args.server_host}:{args.server_port} "
        f"delay={args.delay_ms}ms jitter={args.jitter_ms}ms(corr={args.jitter_corr}) loss={args.loss} "
        f"mtu={args.mtu} burst={args.burst_loss} dup={args.dup} "
        f"doze={args.doze_ms}/{args.doze_period_ms}ms spike={args.spike_ms}/{args.spike_period_ms}ms",
        flush=True,
    )

    try:
        while True:
            now = time.perf_counter()
            next_report_wait = max(0.001, 1.0 - (now - last_report))
            if queue:
                timeout = max(0.0, min(next_report_wait, queue[0][0] - now))
            else:
                timeout = min(0.05, next_report_wait)
            readable, _, _ = select.select([listen_sock, *sock_to_client], [], [], timeout)

            for sock in readable:
                # Drain all pending datagrams from this socket in one wakeup
                while True:
                    try:
                        data, addr = sock.recvfrom(65535)
                    except BlockingIOError:
                        break
                    except OSError:
                        break
                    if sock is listen_sock:
                        # client -> server
                        relay = client_to_sock.get(addr)
                        if relay is None:
                            relay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                            relay.bind(("127.0.0.1", 0))
                            _tune_socket(relay)
                            client_to_sock[addr] = relay
                            sock_to_client[relay] = addr
                            print(f"[netem] new client {addr} via {relay.getsockname()}", flush=True)
                        schedule(relay, server_addr, data, s2c=False)
                    else:
                        # server -> client
                        schedule(listen_sock, sock_to_client[sock], data, s2c=True)

            now = time.perf_counter()
            while queue and queue[0][0] <= now:
                _, _, out_sock, dest, data = heapq.heappop(queue)
                try:
                    out_sock.sendto(data, dest)
                except OSError:
                    pass

            if now - last_report >= 1.0:
                sample = {
                    "t": time.time(),
                    **model.reset_stats(),
                    "queued": len(queue),
                    "delay_ms_max": round(max(delays_ms), 2) if delays_ms else 0,
                }
                if stats_fh:
                    stats_fh.write(json.dumps(sample) + "\n")
                    stats_fh.flush()
                print(f"[netem] {sample}", flush=True)
                delays_ms.clear()
                last_report = now
    except KeyboardInterrupt:
        pass
    finally:
        listen_sock.close()
        for s in sock_to_client:
            s.close()
        if stats_fh:
            stats_fh.close()
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
