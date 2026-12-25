"""Comprehensive automated tests for VM Pulse 2.0 features."""
from __future__ import annotations

import csv
import io
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import psutil

from agent import collect, collect_details
from app import Monitor, create_app, validate
from core.analytics import compute_analytics
from core.database import Database
from core.network import NetworkTracker, format_bytes, format_speed
from core.recommendations import generate_recommendations
from core.system_info import ProcessSampler, get_static_system_info

BASE_SAMPLE = dict(
    cpu=25.0,
    cores=4,
    ram=50.0,
    ram_used=2048,
    ram_total=4096,
    disk=60.0,
    disk_used=6000,
    disk_total=10000,
    os="Linux",
    root="/",
    net_rx_bytes=10000,
    net_tx_bytes=5000,
    net_down_bps=500.0,
    net_up_bps=250.0,
)


def extract_csrf(client) -> str:
    html = client.get("/").get_data(as_text=True)
    m = re.search(r'<meta name="csrf-token" content="([^"]+)"', html)
    return m.group(1) if m else ""


class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_vm_pulse.db")
        self.monitor = Monitor(db_path=self.db_path)
        self.app = create_app(self.monitor, token="secret-tok", listen_host="192.168.56.1")
        self.client = self.app.test_client()
        self.csrf = extract_csrf(self.client)

    def tearDown(self):
        self.monitor.db.close()
        self.tmpdir.cleanup()

    def post_reading(self, name="Ubuntu-01", token="secret-tok", **overrides):
        payload = dict(BASE_SAMPLE, name=name)
        payload.update(overrides)
        return self.client.post(
            "/api/readings",
            json=payload,
            headers={"Authorization": "Bearer " + token},
        )

    def test_network_speed_calculation_and_counter_reset(self):
        mono = [100.0]
        tracker = NetworkTracker(monotonic_fn=lambda: mono[0])

        # First sample initializes baseline with 0 rates
        down, up, init = tracker.update("VM1", 1000, 500)
        self.assertEqual((down, up, init), (0.0, 0.0, False))

        # Normal delta over 2.0 seconds
        mono[0] = 102.0
        down, up, init = tracker.update("VM1", 3000, 1500)
        self.assertTrue(init)
        self.assertEqual(down, 1000.0)
        self.assertEqual(up, 500.0)

        # Counter reset (e.g. NIC reset) yields 0.0, never negative
        mono[0] = 104.0
        down, up, init = tracker.update("VM1", 200, 100)
        self.assertEqual((down, up, init), (0.0, 0.0, True))

        # Zero time difference does not divide by zero
        down, up, init = tracker.update("VM1", 500, 300, mono_ts=104.0)
        self.assertEqual((down, up), (0.0, 0.0))

        # Missing counter handled safely
        self.assertEqual(tracker.update("VM1", None, 100), (None, None, False))

        self.assertEqual(format_speed(512), "512 B/s")
        self.assertEqual(format_speed(2048), "2.0 KB/s")
        self.assertEqual(format_speed(None), "Unavailable")
        self.assertEqual(format_bytes(1048576), "1.00 MB")

    def test_process_sampler_handles_psutil_exceptions(self):
        good_proc = unittest.mock.MagicMock()
        good_proc.info = {
            "pid": 123,
            "name": "python.exe",
            "status": "running",
            "num_threads": 4,
            "memory_info": SimpleNamespace(rss=50 * 1024 * 1024),
            "memory_percent": 1.25,
            "create_time": 1000.0,
        }
        good_proc.cpu_percent.return_value = 40.0

        denied_proc = unittest.mock.MagicMock()
        type(denied_proc).info = unittest.mock.PropertyMock(side_effect=psutil.AccessDenied(456))

        gone_proc = unittest.mock.MagicMock()
        gone_proc.info = {
            "pid": 789,
            "name": "gone",
            "status": "running",
            "num_threads": 1,
            "memory_info": None,
            "memory_percent": 0.0,
            "create_time": 1001.0,
        }
        gone_proc.cpu_percent.side_effect = psutil.NoSuchProcess(789)

        zombie_proc = unittest.mock.MagicMock()
        type(zombie_proc).info = unittest.mock.PropertyMock(side_effect=psutil.ZombieProcess(999))

        sampler = ProcessSampler(cache_ttl=0.0)
        with patch("core.system_info.psutil.process_iter", return_value=[good_proc, denied_proc, gone_proc, zombie_proc]), \
             patch("core.system_info.psutil.cpu_count", return_value=4):
            # First call primes PID 123
            snap1 = sampler.sample(force=True)
            self.assertEqual(len(snap1["processes"]), 1)
            self.assertEqual(snap1["processes"][0]["cpu_pct"], 0.0)

            # Second call reads primed CPU% normalized by 4 logical CPUs (40 / 4 = 10.0%)
            snap2 = sampler.sample(force=True)
            self.assertEqual(snap2["processes"][0]["cpu_pct"], 10.0)
            self.assertEqual(snap2["processes"][0]["mem_mb"], 50.0)

    def test_receiver_never_substitutes_host_processes(self):
        self.post_reading("Guest-A")
        res = self.client.get("/api/processes?name=Guest-A").get_json()
        self.assertFalse(res["available"])
        self.assertEqual(res["processes"], [])

        # When agent explicitly posts opt-in process details, receiver shows guest processes
        details = {
            "name": "Guest-A",
            "processes": {
                "collected_at": 1700000000.0,
                "cpu_convention": "Normalized 0-100%",
                "total_processes": 1,
                "processes": [{"pid": 42, "name": "nginx", "cpu_pct": 5.5, "mem_pct": 1.2, "mem_mb": 24.0, "status": "sleeping", "threads": 2}],
            },
        }
        r = self.client.post("/api/agent/details", json=details, headers={"Authorization": "Bearer secret-tok"})
        self.assertEqual(r.status_code, 201)
        res2 = self.client.get("/api/processes?name=Guest-A").get_json()
        self.assertTrue(res2["available"])
        self.assertEqual(res2["processes"][0]["name"], "nginx")

    def test_sqlite_persistence_after_restart_and_retention(self):
        self.assertEqual(self.post_reading("Ubuntu-01", cpu=42.5).status_code, 201)
        self.monitor.db.close()

        # Re-open a brand new Monitor on the same SQLite DB (simulates app restart)
        restarted = Monitor(db_path=self.db_path)
        try:
            snap = restarted.snapshot()
            self.assertEqual(len(snap["machines"]), 1)
            self.assertEqual(snap["machines"][0]["name"], "Ubuntu-01")
            self.assertEqual(snap["machines"][0]["last"]["cpu"], 42.5)

            # Test retention purge
            now = snap["now"]
            purged = restarted.db.purge_expired(now + 10)
            self.assertGreaterEqual(purged, 1)
            hist = restarted.get_history("Ubuntu-01", start_ts=0, end_ts=now + 100)
            self.assertEqual(hist["points"], [])
        finally:
            restarted.db.close()

    def test_alert_incident_deduplication_resolution_ack_and_offline(self):
        # Threshold crossing creates ONE incident, not duplicates on consecutive samples
        self.post_reading("VM-A", cpu=82.0)
        alerts_warn = self.client.get("/api/alerts?machine=VM-A").get_json()["incidents"]
        self.assertEqual(len(alerts_warn), 1)
        self.assertEqual(alerts_warn[0]["severity"], "warning")

        self.post_reading("VM-A", cpu=93.0)  # escalates to critical on same incident
        alerts_crit = self.client.get("/api/alerts?machine=VM-A").get_json()["incidents"]
        self.assertEqual(len(alerts_crit), 1)
        self.assertEqual(alerts_crit[0]["severity"], "critical")

        self.post_reading("VM-A", cpu=85.0)
        alerts = self.client.get("/api/alerts?machine=VM-A").get_json()["incidents"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["status"], "active")
        self.assertEqual(alerts[0]["peak_value"], 93.0)

        # Acknowledge does NOT resolve the alert
        inc_id = alerts[0]["id"]
        ack_res = self.client.post(
            f"/api/alerts/{inc_id}/acknowledge",
            json={},
            headers={"X-VM-Pulse-CSRF": self.csrf},
        )
        self.assertEqual(ack_res.status_code, 200)
        alerts_after_ack = self.client.get("/api/alerts?machine=VM-A").get_json()["incidents"]
        self.assertTrue(alerts_after_ack[0]["acknowledged"])
        self.assertEqual(alerts_after_ack[0]["status"], "active")

        # Machine goes offline -> opens separate connectivity incident without resolving CPU alert
        last_t = self.client.get("/api/status").get_json()["machines"][0]["last"]["t"]
        with patch("app.time.time", return_value=last_t + 15):
            snap = self.client.get("/api/status").get_json()
            self.assertFalse(snap["machines"][0]["online"])
            all_inc = self.client.get("/api/alerts?machine=VM-A").get_json()["incidents"]
            resources = {i["resource"]: i for i in all_inc}
            self.assertEqual(resources["connectivity"]["severity"], "offline")
            self.assertEqual(resources["connectivity"]["status"], "active")
            self.assertEqual(resources["cpu"]["status"], "active")
            self.assertTrue(resources["cpu"]["stale_paused"])

        # Reconnect below threshold resolves both offline and CPU incident
        with patch("app.time.time", return_value=last_t + 20):
            self.post_reading("VM-A", cpu=30.0)
            all_inc2 = self.client.get("/api/alerts?machine=VM-A").get_json()["incidents"]
            self.assertTrue(all(i["status"] == "resolved" for i in all_inc2))

    def test_settings_persistence_validation_and_csrf_protection(self):
        # Reject missing CSRF token
        r_no_csrf = self.client.post("/api/settings", json={"cpu_threshold": 75})
        self.assertEqual(r_no_csrf.status_code, 403)

        # Reject invalid threshold values
        for bad in [
            {"cpu_threshold": 0},
            {"cpu_threshold": 101},
            {"ram_threshold": "85"},
            {"disk_threshold": True},
            {"retention_days": 0},
            {"theme": "neon"},
        ]:
            r = self.client.post("/api/settings", json=bad, headers={"X-VM-Pulse-CSRF": self.csrf})
            self.assertEqual(r.status_code, 400)

        # Valid update persists in SQLite
        r_ok = self.client.post(
            "/api/settings",
            json={"cpu_threshold": 70, "retention_days": 14, "theme": "dark"},
            headers={"X-VM-Pulse-CSRF": self.csrf},
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.get_json()["settings"]["cpu_threshold"], 70)

        # Verify persisted across reload
        self.monitor.db.close()
        restarted = Monitor(db_path=self.db_path)
        try:
            self.assertEqual(restarted.settings.get_all()["cpu_threshold"], 70)
            self.assertEqual(restarted.settings.get_all()["retention_days"], 14)
        finally:
            restarted.db.close()

    def test_csv_and_pdf_report_generation(self):
        self.post_reading("ReportVM", cpu=33.0)
        self.post_reading("ReportVM", cpu=88.0)

        # CSV includes legacy columns + new network/alert columns
        csv_resp = self.client.get("/export.csv?name=ReportVM")
        self.assertEqual(csv_resp.status_code, 200)
        rows = list(csv.DictReader(io.StringIO(csv_resp.get_data(as_text=True))))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["high"], "cpu")
        self.assertIn("net_down_bps", rows[0])

        # PDF generates valid PDF bytes
        pdf_resp = self.client.get("/export.pdf?name=ReportVM&minutes=60")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp.mimetype, "application/pdf")
        self.assertTrue(pdf_resp.data.startswith(b"%PDF-"))
        self.assertGreater(len(pdf_resp.data), 1500)

        # Missing machine returns 404 cleanly
        self.assertEqual(self.client.get("/export.pdf?name=NoSuchVM").status_code, 404)

    def test_analytics_excludes_offline_gaps_and_handles_empty(self):
        empty = compute_analytics([], {"cpu": 80, "ram": 85, "disk": 90})
        self.assertFalse(empty["has_data"])
        self.assertEqual(empty["samples_count"], 0)

        # Samples at t=0, t=2 (cpu=20), then offline gap until t=1000, t=1002 (cpu=80)
        rows = [
            {"ts": 0.0, "cpu": 20.0, "ram": 40.0, "disk": 50.0, "net_down_bps": 100.0, "net_up_bps": 50.0, "net_rx_bytes": 1000, "net_tx_bytes": 500},
            {"ts": 2.0, "cpu": 20.0, "ram": 40.0, "disk": 50.0, "net_down_bps": 100.0, "net_up_bps": 50.0, "net_rx_bytes": 1200, "net_tx_bytes": 600},
            {"ts": 1000.0, "cpu": 80.0, "ram": 40.0, "disk": 50.0, "net_down_bps": 200.0, "net_up_bps": 100.0, "net_rx_bytes": 1600, "net_tx_bytes": 800},
            {"ts": 1002.0, "cpu": 80.0, "ram": 40.0, "disk": 50.0, "net_down_bps": 200.0, "net_up_bps": 100.0, "net_rx_bytes": 2000, "net_tx_bytes": 1000},
        ]
        stats = compute_analytics(rows, {"cpu": 80, "ram": 85, "disk": 90}, stale_sec=10.0, expected_interval=2.0)
        self.assertTrue(stats["has_data"])
        # Only 4s of contiguous monitoring, NOT 1002s!
        self.assertEqual(stats["monitored_duration_s"], 4.0)
        self.assertEqual(stats["cpu"]["avg"], 50.0)
        self.assertEqual(stats["cpu"]["breaches"], 1)

    def test_recommendations_spike_vs_sustained_and_healthy(self):
        limits = {"cpu": 80, "ram": 85, "disk": 90}
        healthy = generate_recommendations("VM1", True, {"cpu": 20, "ram": 40, "disk": 50}, [{"cpu": 20, "ram": 40, "disk": 50}], limits)
        self.assertEqual(healthy[0]["severity"], "normal")

        # Sustained CPU high
        window = [{"cpu": 85, "ram": 40, "disk": 50} for _ in range(4)]
        sustained = generate_recommendations("VM1", True, window[-1], window, limits)
        self.assertEqual(sustained[0]["resource"], "cpu")
        self.assertEqual(sustained[0]["pattern"], "Sustained")

        # Temporary spike
        spike_win = [{"cpu": 20, "ram": 40, "disk": 50}, {"cpu": 22, "ram": 40, "disk": 50}, {"cpu": 85, "ram": 40, "disk": 50}]
        spike = generate_recommendations("VM1", True, spike_win[-1], spike_win, limits)
        self.assertEqual(spike[0]["pattern"], "Temporary spike")

    def test_unsupported_system_info_and_agent_backward_compat(self):
        # Legacy payload (without any new network/system keys) must still validate and record
        legacy = {
            "name": "LegacyVM",
            "cpu": 10,
            "cores": 2,
            "ram": 30,
            "ram_used": 100,
            "ram_total": 1000,
            "disk": 40,
            "disk_used": 400,
            "disk_total": 1000,
            "os": "Linux",
            "root": "/",
        }
        self.assertTrue(validate(legacy))
        self.assertEqual(self.client.post("/api/readings", json=legacy, headers={"Authorization": "Bearer secret-tok"}).status_code, 201)
        sys_res = self.client.get("/api/system?name=LegacyVM").get_json()
        self.assertIsNone(sys_res["specs"]["hostname"])
        self.assertIsNone(sys_res["specs"]["cpu_freq_mhz"])

        # Unsupported cpu_freq in local helper returns None cleanly
        with patch("core.system_info.psutil.cpu_freq", side_effect=NotImplementedError):
            info = get_static_system_info()
            self.assertIn("os", info)

        # Agent collect + details under 4096 bytes for readings
        self.assertTrue(validate(dict(collect(), name="AgentTest")))
        d = collect_details(include_processes=False)
        self.assertNotIn("processes", d)

    def test_downsampled_history_preserves_spikes_and_peak_timestamps(self):
        # Record 50 samples spanning 100s with sharp spikes in CPU, RAM, and Disk
        t0 = 1_700_000_000.0
        for i in range(50):
            ts = t0 + i * 2.0
            cpu = 96.5 if i == 17 else (12.0 if i == 3 else 25.0)
            ram = 91.2 if i == 34 else (40.0 if i == 1 else 55.0)
            disk = 93.4 if i == 42 else 60.0
            with patch("app.time.time", return_value=ts):
                self.assertEqual(
                    self.post_reading("SpikeVM", cpu=cpu, ram=ram, disk=disk).status_code,
                    201,
                )

        # Request downsampled buckets (max_points=20 forces bucketing over 50 rows)
        with patch("app.time.time", return_value=t0 + 100.0):
            hist = self.client.get(
                f"/api/history?name=SpikeVM&start={t0 - 1}&end={t0 + 105}&max_points=20"
            ).get_json()
        pts = hist["points"]
        self.assertGreater(len(pts), 0)
        self.assertLessEqual(len(pts), 22)

        max_cpu_bucket = max(pts, key=lambda p: p["cpu_max"])
        self.assertEqual(max_cpu_bucket["cpu_max"], 96.5)
        self.assertAlmostEqual(max_cpu_bucket["cpu_peak_ts"], t0 + 17 * 2.0, places=2)
        self.assertEqual(min(p["cpu_min"] for p in pts), 12.0)

        max_ram_bucket = max(pts, key=lambda p: p["ram_max"])
        self.assertEqual(max_ram_bucket["ram_max"], 91.2)
        self.assertAlmostEqual(max_ram_bucket["ram_peak_ts"], t0 + 34 * 2.0, places=2)
        self.assertEqual(min(p["ram_min"] for p in pts), 40.0)

        max_disk_bucket = max(pts, key=lambda p: p["disk_max"])
        self.assertEqual(max_disk_bucket["disk_max"], 93.4)
        self.assertAlmostEqual(max_disk_bucket["disk_peak_ts"], t0 + 42 * 2.0, places=2)

    def test_critical_limits_exposed_on_status_history_and_analytics(self):
        self.post_reading("ThreshVM", cpu=45.0, ram=50.0, disk=60.0)
        # Update thresholds via CSRF-protected settings API
        res = self.client.post(
            "/api/settings",
            json={"cpu_threshold": 75, "ram_threshold": 90, "disk_threshold": 95},
            headers={"X-VM-Pulse-CSRF": self.csrf},
        )
        self.assertEqual(res.status_code, 200)

        status = self.client.get("/api/status").get_json()
        self.assertEqual(status["limits"], {"cpu": 75, "ram": 90, "disk": 95})
        self.assertEqual(status["critical_limits"], {"cpu": 85.0, "ram": 95.0, "disk": 99.0})

        hist = self.client.get("/api/history?name=ThreshVM&minutes=15").get_json()
        self.assertEqual(hist["critical_limits"], {"cpu": 85.0, "ram": 95.0, "disk": 99.0})

        analytics = self.client.get("/api/analytics?name=ThreshVM&minutes=60").get_json()
        self.assertEqual(analytics["critical_limits"], {"cpu": 85.0, "ram": 95.0, "disk": 99.0})


if __name__ == "__main__":
    unittest.main()
