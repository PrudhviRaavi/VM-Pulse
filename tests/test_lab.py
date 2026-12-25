"""Regression checks for chart discontinuities and the desktop launcher."""
import unittest
from unittest.mock import patch

from reportlab.graphics.shapes import Circle, PolyLine

import launch
from core.monitor import CoreMonitor
from core.reports import _chart, _chart_runs
from tests.test_features import BASE_SAMPLE


class ChartTests(unittest.TestCase):
    def setUp(self):
        self.now = 10_000
        self.monitor = CoreMonitor(time_fn=lambda: self.now)
        self.addCleanup(self.monitor.db.close)

    def record(self, times):
        for ts in times:
            self.now = 10_000 + ts
            self.monitor.record("Lab", dict(BASE_SAMPLE, net_rx_bytes=1000 + ts * 10))

    def test_outage_inside_one_bucket(self):
        self.record([*range(0, 22, 2), *range(32, 602, 2)])
        points = self.monitor.get_history("Lab", max_points=4)["points"]
        self.assertEqual(sum(p['gap_before'] for p in points), 1)
        for key in ("cpu", "ram", "disk", "net_down_bps", "net_up_bps"):
            lines = list(_chart_runs(points, key))
            self.assertEqual(len(lines), 2)
            self.assertEqual(len(lines[0]), 1)

    def test_slow_buckets_stay_connected(self):
        self.record(range(0, 1800, 2))
        data = self.monitor.get_history("Lab", minutes=60, max_points=15)
        self.assertEqual(len(list(_chart_runs(data["points"], "cpu"))), 1)
        self.assertTrue(all(p["cpu_max"] == BASE_SAMPLE["cpu"] for p in data["points"]))

    def test_network_breaks_and_unaggregated_counters(self):
        self.record([*range(0, 502, 2), *range(576, 902, 2)])
        data = self.monitor.get_network_view("Lab", minutes=30)
        self.assertEqual(len(data["gap_before"]), len(data["history"]))
        self.assertEqual(sum(data["gap_before"]), 1)
        self.assertEqual(data["summary"]["period_rx_bytes"], 9000)
        self.assertEqual(data["summary"]["cumulative_rx_bytes"], 10000)

    def test_pdf_chart_gap_and_singletons(self):
        points = [dict(ts=t, cpu=2) for t in (0, 2, 12, 22, 24)]
        chart = _chart("CPU", points, [("cpu", "#008877")], 80)
        self.assertEqual(sum(isinstance(el, PolyLine) for el in chart.contents), 2)
        self.assertEqual(sum(isinstance(el, Circle) for el in chart.contents), 1)

    def test_missing_rates_are_not_zero(self):
        data = [dict(ts=t, net_down_bps=v) for t, v in [(0, 0), (2, None), (4, 123)]]
        self.assertEqual(list(_chart_runs(data, "net_down_bps")), [[(0, 0)], [(4, 123)]])


class LauncherTests(unittest.TestCase):
    @patch("launch.run")
    @patch("builtins.input", return_value="1")
    def test_windows_only(self, _, run):
        launch.main()
        run.assert_called_once_with("127.0.0.1", False)

    @patch("launch.run")
    @patch("launch.local_addresses", return_value={"192.168.56.1": "Ethernet 2"})
    @patch("builtins.input", side_effect=["2", "192.168.56.1", ""])
    def test_lab_processes_opt_in(self, _input, _addresses, run):
        launch.main()
        run.assert_called_once_with("192.168.56.1", True, False)

    @patch("launch.run")
    @patch("launch.local_addresses", return_value={"192.168.56.1": "Ethernet 2"})
    @patch("builtins.input", side_effect=["2", "0.0.0.0"])
    def test_no_wildcard(self, _input, _addresses, run):
        with self.assertRaises(ValueError):
            launch.main()
        run.assert_not_called()
