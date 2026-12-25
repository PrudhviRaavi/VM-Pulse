"""Alert incident tracking, severity rules, deduplication, and acknowledgement."""
from __future__ import annotations

import threading
from typing import Any

from core.database import Database

RESOURCES = ("cpu", "ram", "disk")


def critical_cutoff(limit: int | float) -> float:
    """Transparent severity cutoff: Warning at limit, Critical at cutoff."""
    lim = float(limit)
    if lim >= 100:
        return 100.0
    if lim >= 90:
        return min(99.0, lim + 5.0)
    return min(98.0, lim + 10.0)


def classify_severity(value: float, limit: int | float) -> str:
    """Return 'normal', 'warning', or 'critical' for a metric reading."""
    if value < limit:
        return "normal"
    if value >= critical_cutoff(limit):
        return "critical"
    return "warning"


class AlertManager:
    """Maintains alert incidents without duplicates and handles offline separation."""

    def __init__(self, db: Database):
        self.db = db
        self._lock = threading.Lock()
        # Active incidents indexed by (machine_name, resource)
        self._active: dict[tuple[str, str], dict[str, Any]] = {}
        self._load_open_incidents()

    def _load_open_incidents(self) -> None:
        for row in self.db.get_open_incidents():
            key = (row["machine_name"], row["resource"])
            self._active[key] = dict(row)

    def evaluate_reading(
        self,
        machine_name: str,
        reading: dict[str, Any],
        limits: dict[str, int],
        ts: float,
    ) -> list[str]:
        """Evaluate a fresh reading against thresholds; return active breached keys."""
        breached: list[str] = []
        with self._lock:
            # Resolve any active offline incident on reconnection
            offline_key = (machine_name, "connectivity")
            if offline_key in self._active:
                inc = self._active.pop(offline_key)
                self.db.update_incident(
                    inc["id"],
                    {
                        "status": "resolved",
                        "end_ts": ts,
                        "last_ts": ts,
                        "message": f"{machine_name} reconnected and resumed reporting.",
                    },
                )

            for resource in RESOURCES:
                val = float(reading[resource])
                limit = int(limits[resource])
                severity = classify_severity(val, limit)
                key = (machine_name, resource)
                existing = self._active.get(key)

                if severity != "normal":
                    breached.append(resource)
                    msg = f"{resource.upper()} reached {val:.1f}% (threshold {limit}%)"
                    if existing is None:
                        incident = {
                            "machine_name": machine_name,
                            "resource": resource,
                            "severity": severity,
                            "status": "active",
                            "threshold": limit,
                            "start_ts": ts,
                            "last_ts": ts,
                            "end_ts": None,
                            "peak_value": val,
                            "last_value": val,
                            "acknowledged": 0,
                            "ack_ts": None,
                            "message": msg,
                            "_persisted_ts": ts,
                        }
                        inc_id = self.db.insert_incident(incident)
                        incident["id"] = inc_id
                        self._active[key] = incident
                    else:
                        new_peak = max(float(existing["peak_value"]), val)
                        # Escalate severity or update peak/last_ts cleanly
                        sev_changed = severity != existing["severity"]
                        peak_jumped = new_peak - float(existing["peak_value"]) >= 0.5
                        time_elapsed = ts - float(existing.get("_persisted_ts", existing["last_ts"])) >= 10.0
                        existing["last_ts"] = ts
                        existing["last_value"] = val
                        existing["peak_value"] = new_peak
                        existing["severity"] = severity
                        existing["threshold"] = limit
                        existing["message"] = msg
                        if existing.get("id") and (sev_changed or peak_jumped or time_elapsed):
                            self.db.update_incident(
                                existing["id"],
                                {
                                    "severity": severity,
                                    "threshold": limit,
                                    "last_ts": ts,
                                    "last_value": val,
                                    "peak_value": new_peak,
                                    "message": msg,
                                },
                            )
                            existing["_persisted_ts"] = ts
                else:
                    if existing is not None:
                        if existing.get("id"):
                            self.db.update_incident(
                                existing["id"],
                                {
                                    "status": "resolved",
                                    "end_ts": ts,
                                    "last_ts": ts,
                                    "last_value": val,
                                },
                            )
                        self._active.pop(key, None)
        return breached

    def mark_offline(self, machine_name: str, last_ts: float, now: float, stale_sec: float) -> None:
        """Record an offline connectivity incident without falsely resolving resource alerts."""
        if now - last_ts < stale_sec:
            return
        with self._lock:
            key = (machine_name, "connectivity")
            if key not in self._active:
                incident = {
                    "machine_name": machine_name,
                    "resource": "connectivity",
                    "severity": "offline",
                    "status": "active",
                    "threshold": stale_sec,
                    "start_ts": last_ts + stale_sec,
                    "last_ts": now,
                    "end_ts": None,
                    "peak_value": 0.0,
                    "last_value": 0.0,
                    "acknowledged": 0,
                    "ack_ts": None,
                    "message": f"{machine_name} stopped reporting within {int(stale_sec)}s.",
                }
                incident["id"] = self.db.insert_incident(incident)
                self._active[key] = incident

    def get_active_count(self, online_map: dict[str, bool] | None = None) -> int:
        with self._lock:
            count = 0
            for (mname, res), inc in self._active.items():
                if res == "connectivity":
                    count += 1
                elif online_map is None or online_map.get(mname, True):
                    count += 1
            return count

    def get_machine_severity(self, machine_name: str, online: bool, breached: list[str], limits: dict[str, int], last: dict[str, Any] | None) -> str:
        if not online:
            return "offline"
        if not breached or last is None:
            return "normal"
        worst = "warning"
        for k in breached:
            if classify_severity(float(last[k]), int(limits[k])) == "critical":
                worst = "critical"
                break
        return worst

    def acknowledge(self, incident_id: int, now: float) -> dict[str, Any] | None:
        """Acknowledge an incident without falsely resolving it."""
        with self._lock:
            inc = self.db.get_incident_by_id(incident_id)
            if inc is None:
                return None
            self.db.update_incident(incident_id, {"acknowledged": 1, "ack_ts": now})
            key = (inc["machine_name"], inc["resource"])
            if key in self._active and self._active[key].get("id") == incident_id:
                self._active[key]["acknowledged"] = 1
                self._active[key]["ack_ts"] = now
            inc["acknowledged"] = 1
            inc["ack_ts"] = now
            return inc

    def list_incidents(
        self,
        machine: str | None = None,
        resource: str | None = None,
        severity: str | None = None,
        status: str | None = None,
        online_map: dict[str, bool] | None = None,
        now: float | None = None,
        limit: int = 200,
        *,
        started_from: float | None = None,
        started_to: float | None = None,
    ) -> list[dict[str, Any]]:
        """Return incidents enriched with duration and stale/offline context."""
        rows = self.db.get_incidents(
            machine=machine,
            resource=resource,
            severity=severity,
            status=status,
            limit=limit,
            started_from=started_from,
            started_to=started_to,
        )
        # Overlay fresher in-memory metrics for active incidents
        with self._lock:
            active_by_id = {inc.get("id"): inc for inc in self._active.values() if inc.get("id")}
        ref_now = now if now is not None else 0.0
        result: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            mem = active_by_id.get(item["id"])
            if mem and item["status"] == "active":
                item["last_ts"] = mem["last_ts"]
                item["last_value"] = mem["last_value"]
                item["peak_value"] = mem["peak_value"]
                item["severity"] = mem["severity"]
                item["message"] = mem["message"]
                item["acknowledged"] = mem["acknowledged"]
                item["ack_ts"] = mem["ack_ts"]
            end_ref = item["end_ts"] if item["end_ts"] is not None else (ref_now or item["last_ts"])
            item["duration_s"] = max(0.0, round(float(end_ref) - float(item["start_ts"]), 1))
            item["acknowledged"] = bool(item["acknowledged"])
            is_online = True if online_map is None else online_map.get(item["machine_name"], False)
            item["machine_online"] = is_online
            item["stale_paused"] = bool(item["status"] == "active" and item["resource"] != "connectivity" and not is_online)
            result.append(item)
        return result
