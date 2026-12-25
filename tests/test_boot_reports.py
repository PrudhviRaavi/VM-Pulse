"""Regression checks for period-scoped PDF alerts and one-time guest pairing."""
from datetime import datetime, timezone
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

import launch
import ubuntu
from app import create_app
from core.monitor import CoreMonitor
from core.lab_token import receiver_token
from tests.test_features import BASE_SAMPLE


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 25, 5, 5, 33, tzinfo=timezone.utc).timestamp()
        self.monitor = CoreMonitor(time_fn=lambda: self.now)
        self.addCleanup(self.monitor.db.close)
        self.monitor.record("Ubuntu-01", dict(BASE_SAMPLE))
        self.client = create_app(self.monitor).test_client()

    def incident(self, ts, machine="Ubuntu-01"):
        result = self.monitor.db.insert_incident(dict(
            machine_name=machine, resource="connectivity", severity="offline",
            status="resolved", start_ts=ts, last_ts=ts, end_ts=ts, peak_value=0, last_value=0))
        self.assertIsNotNone(result)

    def report_starts(self, **params):
        with patch("core.monitor.build_pdf_report", return_value=b"pdf") as render:
            result = self.client.get("/export.pdf", query_string=dict(name="Ubuntu-01", **params))
            self.assertEqual(result.status_code, 200)
            return [a["start_ts"] for a in render.call_args.kwargs["alerts"]]

    def test_fifteen_minutes_excludes_previous_day_and_other_machines(self):
        self.incident(self.now - 86400)
        self.incident(self.now - 622)
        self.incident(self.now - 2, "Windows-01")
        self.assertEqual(self.report_starts(minutes=15), [self.now - 622])
        self.assertEqual(self.report_starts(minutes=5), [])
        self.assertEqual(len(self.monitor.alerts.list_incidents(machine="Ubuntu-01")), 2)

    def test_historical_endpoints_inclusive_before_limit(self):
        for i in range(41):
            self.incident(self.now - i)
        self.assertEqual(self.report_starts(start=self.now - 38, end=self.now - 37),
                         [self.now - 37, self.now - 38])
        self.assertEqual(self.report_starts(minutes=1), [self.now - i for i in range(13)])

    def test_invalid_dates(self):
        for query in ("start=20&end=10", "start=nan", "end=invalid", "end=inf"):
            self.assertEqual(self.client.get("/export.pdf?name=Ubuntu-01&" + query).status_code, 400)

    def test_pairing_auth_does_not_record_readings(self):
        url = "/api/agent/check"
        self.assertEqual(self.client.post(url).status_code, 404)
        client = create_app(self.monitor, token="test").test_client()
        self.assertEqual(client.post(url).status_code, 401)
        self.assertEqual(client.post(url, headers={"Authorization": "Bearer test"}).status_code, 204)
        self.assertEqual(len(self.monitor.history["Ubuntu-01"]), 1)


class PairingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.path = self.home / "private" / "receiver"
        for p in (patch("core.lab_token.token_path", return_value=self.path),
                  patch.dict(os.environ, {"VM_PULSE_TOKEN": ""})):
            p.start()
            self.addCleanup(p.stop)

    def test_pair_once_then_reuse_privately(self):
        first, visible = receiver_token()
        self.assertTrue(visible)
        self.assertFalse(self.path.exists())
        token, visible = receiver_token(pair=True)
        self.assertTrue(visible)
        self.assertNotEqual(first, token)
        self.assertEqual(receiver_token(), (token, False))
        self.assertEqual(receiver_token(pair=True), (token, True))
        if os.name == "nt":
            self.assertNotIn(token.encode(), self.path.read_bytes())
        else:
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_env_override_never_saved(self):
        os.environ["VM_PULSE_TOKEN"] = "override"
        self.assertEqual(receiver_token(), ("override", False))
        with self.assertRaises(ValueError):
            receiver_token(pair=True)
        self.assertFalse(self.path.exists())

    @patch("launch.run")
    @patch("launch.local_addresses", return_value={"192.168.56.1": "VirtualBox"})
    @patch("builtins.input", side_effect=["3", "192.168.56.1", "y"])
    def test_pair_menu(self, _input, _addresses, run):
        launch.main()
        run.assert_called_once_with("192.168.56.1", True, True, pair=True)

    def test_unit_input_and_process_opt_in(self):
        for host, name in [("0.0.0.0", "Lab"), ("8.8.8.8", "Lab"), ("192.168.56.1", "Bad\nExecStart=x")]:
            with self.assertRaises(ValueError):
                ubuntu.unit_text(host, name, False)
        self.assertNotIn("--enable-processes", ubuntu.unit_text("192.168.56.1", "Lab", False))

    @unittest.skipUnless(os.name == "posix", "Linux user service")
    @patch("ubuntu.subprocess.run")
    @patch("ubuntu.verify_receiver")
    @patch("ubuntu.getpass.getpass", return_value="a" * 32)
    @patch("builtins.input", return_value="y")
    def test_service_install_and_remove(self, _input, _password, verify, run):
        agent = self.home / "VM-Pulse/agent.py"
        agent.parent.mkdir()
        agent.touch()
        env = self.home / ".config/vm-pulse/agent.env"
        unit = self.home / ".config/systemd/user" / ubuntu.SERVICE
        verify.side_effect = ValueError("rejected")
        with self.assertRaises(ValueError):
            ubuntu.install(self.home, "192.168.56.1", "Ubuntu-01")
        self.assertFalse(env.exists() or unit.exists())
        verify.side_effect = None
        ubuntu.install(self.home, "192.168.56.1", "Ubuntu-01")
        self.assertEqual(env.stat().st_mode & 0o777, 0o600)
        self.assertEqual(env.read_text(), "VM_PULSE_TOKEN=" + "a" * 32 + "\n")
        self.assertNotIn("a" * 32, unit.read_text() + str(run.call_args_list))
        self.assertIn("--name Ubuntu-01 --enable-processes", unit.read_text())
        run.assert_has_calls([
            call(["sudo", "loginctl", "enable-linger", str(os.getuid())], check=True),
            call(["systemctl", "--user", "daemon-reload"], check=True),
            call(["systemctl", "--user", "enable", ubuntu.SERVICE], check=True),
            call(["systemctl", "--user", "restart", ubuntu.SERVICE], check=True),
        ])
        ubuntu.uninstall(self.home)
        self.assertFalse(env.exists() or unit.exists())
        self.assertTrue(agent.exists())
