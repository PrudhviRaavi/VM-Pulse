"""Run with python -m unittest -v from this directory."""
import csv
import io
import unittest
from unittest.mock import patch

from agent import collect
from app import Monitor, create_app, validate, WINDOW, STALE

SAMPLE = dict(cpu=25, cores=2, ram=50, ram_used=1024, ram_total=2048,
              disk=75, disk_used=3072, disk_total=4096, os="Linux", root="/")


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.monitor = Monitor()
        self.client = create_app(self.monitor, "test-token").test_client()

    def post(self, name="VM1", token="test-token", **changes):
        data = dict(SAMPLE, name=name)
        data.update(changes)
        return self.client.post("/api/readings", json=data, headers={"Authorization": "Bearer " + token})

    def machines(self):
        return self.client.get("/api/status").get_json()["machines"]

    def test_actual_psutil_sample_format(self):
        self.assertTrue(validate(dict(collect(), name="VM1")))

    def test_receiver_starts_empty(self):
        self.assertEqual(self.machines(), [])
        self.assertIn(b"Waiting for a virtual machine", self.client.get("/").data)

    def test_token_rejected(self):
        self.assertEqual(self.post(token="other").status_code, 401)
        self.assertEqual(self.machines(), [])

    def test_local_mode_does_not_accept_remote_samples(self):
        local = create_app(self.monitor).test_client()
        self.assertEqual(local.post("/api/readings").status_code, 404)

    def test_invalid_data(self):
        for changes in [dict(cpu=-1), dict(disk=101), dict(ram=True), dict(cpu=float("nan")),
                        dict(name="=formula"), dict(cores=0), dict(ram_used=3000)]:
            with self.subTest(changes=changes):
                self.assertEqual(self.post(**changes).status_code, 400)
        self.assertEqual(self.machines(), [])

    def test_alerts_inclusive_and_clear(self):
        self.assertEqual(self.post(cpu=80, ram=85, disk=90).status_code, 201)
        self.assertEqual(self.machines()[0]["alerts"], ["cpu", "ram", "disk"])
        self.post()
        self.assertEqual(self.machines()[0]["alerts"], [])

    def test_machine_histories_separate(self):
        self.post("VM1", cpu=99)
        self.post("VM2", cpu=12)
        self.post("VM2", cpu=14)
        a, b = self.machines()
        self.assertEqual([s[1] for s in a["history"]], [99])
        self.assertEqual([s[1] for s in b["history"]], [12, 14])
        self.assertEqual(b["alerts"], [])

    def test_offline_and_reconnect(self):
        self.post(cpu=90)
        now = self.machines()[0]["last"]["t"]
        with patch("app.time.time", return_value=now + STALE):
            offline = self.machines()[0]
            self.assertFalse(offline["online"])
            self.assertEqual(offline["alerts"], [])
            self.post()
            self.assertTrue(self.machines()[0]["online"])

    def test_csv_per_machine(self):
        self.post("VM1", cpu=90)
        self.post("VM2")
        response = self.client.get("/export.csv?name=VM1")
        rows = list(csv.DictReader(io.StringIO(response.get_data(as_text=True))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["machine"], "VM1")
        self.assertEqual(rows[0]["high"], "cpu")

    def test_retention(self):
        self.post()
        now = self.machines()[0]["last"]["t"]
        with patch("app.time.time", return_value=now + WINDOW + 1):
            self.assertEqual(self.machines()[0]["history"], [])
            self.assertEqual(self.client.get("/export.csv?name=VM1").status_code, 404)
            self.post()
            self.assertEqual(len(self.machines()[0]["history"]), 1)


if __name__ == "__main__":
    unittest.main()
