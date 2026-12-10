"""Tests for the netbench log reduction (tools/mp_netbench.py)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import mp_netbench  # noqa: E402


def _client_sample(t, **fields):
    sample = {
        "type": "sample",
        "t": t,
        "fps": 60.0,
        "link_lost": 0,
        "link_rx_packets": 30,
        "link_duplicates": 0,
        "link_late": 0,
    }
    sample.update(fields)
    return sample


def _peer(name, ticks=60, starved=0, burst=0, lost=0, rx=60, tx_bytes=1000, tx_max=900):
    return {
        "name": name,
        "ticks": {"ticks": ticks, "starved": starved, "burst": burst},
        "link": {
            "lost": lost,
            "rx_packets": rx,
            "duplicates": 0,
            "late": 0,
            "tx_bytes": tx_bytes,
            "tx_max_bytes": tx_max,
        },
    }


class TestReduceRun(unittest.TestCase):
    def setUp(self):
        # 10 friend samples at t = 100..109; the first WARMUP_S seconds are not scored
        self.friend = [{"type": "session", "t": 99.5}] + [
            _client_sample(100.0 + i, corrections=2, rtt_ms_p50=40.0 + i, view_age_ms_p95=150.0) for i in range(10)
        ]
        self.host = [_client_sample(100.0 + i, corrections=0) for i in range(12)]
        self.server = [
            {
                "type": "sample",
                "t": 100.0 + i,
                "tick_ms_p95": 0.5,
                "peers": {"1": _peer("Host"), "2": _peer("Friend", starved=6, burst=3, lost=1, tx_max=2500)},
            }
            for i in range(12)
        ]

    def test_scores_only_after_warmup(self):
        result = mp_netbench.reduce_run(self.server, self.host, self.friend)
        scored = 10 - int(mp_netbench.WARMUP_S)
        self.assertEqual(result["friend.seconds"], scored)
        # 2 corrections every second -> 120 per minute
        self.assertAlmostEqual(result["friend.corrections_per_min"], 120.0)
        self.assertEqual(result["host.corrections_per_min"], 0.0)
        self.assertEqual(result["friend.rtt_p50_ms"], 40.0 + 3 + (scored - 1) / 2)

    def test_server_side_is_split_by_player(self):
        result = mp_netbench.reduce_run(self.server, self.host, self.friend)
        self.assertAlmostEqual(result["server.friend_starved_pct"], 10.0)
        self.assertAlmostEqual(result["server.friend_burst_pct"], 5.0)
        self.assertEqual(result["server.host_starved_pct"], 0.0)
        # 1 lost of 61 expected (60 received + 1 lost) per second
        self.assertAlmostEqual(result["server.friend_c2s_loss_pct"], 100.0 / 61.0)
        self.assertEqual(result["server.max_packet_bytes"], 2500)
        self.assertAlmostEqual(result["server.friend_s2c_kbps"], 8.0)

    def test_loss_counts_expected_packets(self):
        for s in self.friend[1:]:
            s["link_lost"] = 3
            s["link_rx_packets"] = 27
        result = mp_netbench.reduce_run(self.server, self.host, self.friend)
        self.assertAlmostEqual(result["friend.s2c_loss_pct"], 10.0)

    def test_missing_friend_log_is_an_error(self):
        self.assertIn("error", mp_netbench.reduce_run(self.server, self.host, []))

    def test_median_of_runs_skips_missing_values(self):
        runs = [{"a": 1.0, "b": 5.0}, {"a": 3.0}, {"a": 2.0, "b": None}, {"error": "x"}]
        self.assertEqual(mp_netbench.median_of_runs(runs), {"a": 2.0, "b": 5.0})


class TestThresholdsAndProfiles(unittest.TestCase):
    def test_tough_profiles_and_workloads_defined(self):
        for name in ("loopback", "internet", "wlan", "bad_wlan", "burst_wlan", "heavy_combat"):
            self.assertIn(name, mp_netbench.PROFILES)
            self.assertIn(name, mp_netbench.THRESHOLDS)
        hc = mp_netbench.PROFILE_WORKLOADS["heavy_combat"]
        self.assertEqual(hc["level"], 9)
        self.assertEqual(hc["pattern"], "combat")
        self.assertEqual(hc["start_weapon"], "Rifle")

    def test_check_thresholds_passes_clean_results_and_flags_regressions(self):
        good = {
            "profiles": {
                "loopback": {
                    "median": {
                        "friend.corrections_per_min": 0.0,
                        "host.corrections_per_min": 0.0,
                        "friend.freezes_per_min": 0.0,
                        "host.freezes_per_min": 0.0,
                        "friend.view_age_p95_ms": 42.0,
                        "host.view_age_p95_ms": 44.0,
                        "server.max_packet_bytes": 270.0,
                        "server.friend_s2c_kbps": 114.0,
                        "server.tick_ms_p95": 0.7,
                        "friend.reconcile_ms_p95": 0.02,
                        "friend.fps_p50": 60.0,
                    }
                }
            }
        }
        self.assertEqual(mp_netbench.check_thresholds(good), [])

        bad = {
            "profiles": {
                "loopback": {
                    "median": {
                        **good["profiles"]["loopback"]["median"],
                        "friend.corrections_per_min": 3.0,
                        "server.max_packet_bytes": 1500.0,
                        "friend.fps_p50": 48.0,
                    }
                }
            }
        }
        failures = mp_netbench.check_thresholds(bad)
        self.assertEqual(len(failures), 3)
        self.assertTrue(any("corrections_per_min" in f for f in failures))
        self.assertTrue(any("max_packet_bytes" in f for f in failures))
        self.assertTrue(any("fps_p50" in f for f in failures))


class TestNetemImpairmentModel(unittest.TestCase):
    def test_correlated_jitter_has_positive_autocorrelation_and_bounds(self):
        import mp_netem

        model = mp_netem.NetworkImpairment(mp_netem.ImpairmentConfig(jitter_ms=25.0, jitter_corr=0.7), seed=42)
        samples = [model.sample_jitter_ms(s2c=True) for _ in range(400)]
        self.assertTrue(all(0.0 <= s <= 25.0 for s in samples))
        mean = sum(samples) / len(samples)
        num = sum((samples[i] - mean) * (samples[i + 1] - mean) for i in range(len(samples) - 1))
        den = sum((s - mean) ** 2 for s in samples)
        self.assertGreater(num / den, 0.5)

    def test_burst_loss_duplication_and_bidirectional_spikes(self):
        import mp_netem

        cfg = mp_netem.ImpairmentConfig(
            delay_ms=10.0,
            loss=0.05,
            burst_loss=0.6,
            dup=0.25,
            spike_ms=80.0,
            spike_period_ms=1000.0,
            spike_duration_ms=200.0,
        )
        model = mp_netem.NetworkImpairment(cfg, seed=7, start_time=0.0)
        max_streak = 0
        streak = 0
        dup_seen = 0
        spike_seen = False
        for i in range(300):
            now = i * 0.01
            deliveries = model.plan_deliveries(200, s2c=(i % 2 == 0), now=now)
            if not deliveries:
                streak += 1
                max_streak = max(max_streak, streak)
            else:
                streak = 0
                if len(deliveries) == 2:
                    dup_seen += 1
                    self.assertGreater(deliveries[1], deliveries[0])
                if (deliveries[0] - now) * 1000.0 > 30.0:
                    spike_seen = True
        self.assertGreaterEqual(max_streak, 2)
        self.assertGreater(dup_seen, 10)
        self.assertTrue(spike_seen)

    def test_asymmetric_loss_rates(self):
        import mp_netem

        cfg = mp_netem.ImpairmentConfig(loss=0.0, c2s_loss=1.0, s2c_loss=0.0)
        model = mp_netem.NetworkImpairment(cfg, seed=1)
        self.assertEqual(model.plan_deliveries(100, s2c=False, now=0.0), [])
        self.assertEqual(len(model.plan_deliveries(100, s2c=True, now=0.0)), 1)


if __name__ == "__main__":
    unittest.main()
