"""Thread-safe SQLite persistence for VM Pulse 2.0."""
from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
import weakref
from pathlib import Path
from typing import Any

logger = logging.getLogger("vm_pulse.database")

SCHEMA_VERSION = 1
STALE = 10
DEFAULT_DB_PATH = os.path.join("data", "vm_pulse.db")


class Database:
    """Manages SQLite persistence, schema migrations, retention, and downsampled queries."""

    def __init__(self, db_path: str | None = DEFAULT_DB_PATH):
        self.db_path = db_path or ":memory:"
        self.is_memory = self.db_path == ":memory:"
        self._lock = threading.RLock()
        if not self.is_memory:
            parent = Path(self.db_path).parent
            if parent and str(parent) != ".":
                parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=10.0)
        self._conn.row_factory = sqlite3.Row
        weakref.finalize(self, self._safe_close, self._conn)
        self._init_schema()

    @staticmethod
    def _safe_close(conn: sqlite3.Connection) -> None:
        try:
            conn.close()
        except sqlite3.Error:
            pass

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            if not self.is_memory:
                cur.execute("PRAGMA journal_mode=WAL;")
                cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA foreign_keys=ON;")
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS schema_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS machines (
                    name TEXT PRIMARY KEY,
                    os TEXT,
                    root TEXT,
                    hostname TEXT,
                    arch TEXT,
                    os_version TEXT,
                    processor TEXT,
                    cores_physical INTEGER,
                    cores_logical INTEGER,
                    cpu_freq_mhz REAL,
                    ram_total INTEGER,
                    disk_total INTEGER,
                    swap_total INTEGER,
                    boot_time REAL,
                    python_version TEXT,
                    first_seen REAL NOT NULL,
                    last_seen REAL NOT NULL,
                    metadata_hash TEXT
                );

                CREATE TABLE IF NOT EXISTS readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    machine_name TEXT NOT NULL,
                    ts REAL NOT NULL,
                    cpu REAL NOT NULL,
                    ram REAL NOT NULL,
                    ram_used INTEGER NOT NULL,
                    ram_total INTEGER NOT NULL,
                    disk REAL NOT NULL,
                    disk_used INTEGER NOT NULL,
                    disk_total INTEGER NOT NULL,
                    net_down_bps REAL,
                    net_up_bps REAL,
                    net_rx_bytes INTEGER,
                    net_tx_bytes INTEGER,
                    alert_state TEXT NOT NULL DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_readings_machine_ts
                    ON readings(machine_name, ts);
                CREATE INDEX IF NOT EXISTS idx_readings_ts
                    ON readings(ts);

                CREATE TABLE IF NOT EXISTS alert_incidents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    machine_name TEXT NOT NULL,
                    resource TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    threshold REAL,
                    start_ts REAL NOT NULL,
                    last_ts REAL NOT NULL,
                    end_ts REAL,
                    peak_value REAL NOT NULL,
                    last_value REAL NOT NULL,
                    acknowledged INTEGER NOT NULL DEFAULT 0,
                    ack_ts REAL,
                    message TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_alerts_status_machine
                    ON alert_incidents(status, machine_name, start_ts);

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                """
            )
            cur.execute(
                "INSERT OR REPLACE INTO schema_meta(key, value) VALUES (?, ?)",
                ("schema_version", str(SCHEMA_VERSION)),
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    def upsert_machine_metadata(self, meta: dict[str, Any], ts: float, meta_hash: str) -> None:
        """Insert or update machine metadata only when metadata_hash changes."""
        with self._lock:
            try:
                row = self._conn.execute(
                    "SELECT metadata_hash FROM machines WHERE name = ?",
                    (meta["name"],),
                ).fetchone()
                if row is None:
                    self._conn.execute(
                        """
                        INSERT INTO machines (
                            name, os, root, hostname, arch, os_version, processor,
                            cores_physical, cores_logical, cpu_freq_mhz, ram_total,
                            disk_total, swap_total, boot_time, python_version,
                            first_seen, last_seen, metadata_hash
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            meta["name"],
                            meta.get("os"),
                            meta.get("root"),
                            meta.get("hostname"),
                            meta.get("arch"),
                            meta.get("os_version"),
                            meta.get("processor"),
                            meta.get("cores_physical"),
                            meta.get("cores_logical"),
                            meta.get("cpu_freq_mhz"),
                            meta.get("ram_total"),
                            meta.get("disk_total"),
                            meta.get("swap_total"),
                            meta.get("boot_time"),
                            meta.get("python_version"),
                            ts,
                            ts,
                            meta_hash,
                        ),
                    )
                    self._conn.commit()
                elif row["metadata_hash"] != meta_hash:
                    self._conn.execute(
                        """
                        UPDATE machines SET
                            os = ?, root = ?, hostname = ?, arch = ?, os_version = ?,
                            processor = ?, cores_physical = ?, cores_logical = ?,
                            cpu_freq_mhz = ?, ram_total = ?, disk_total = ?,
                            swap_total = ?, boot_time = ?, python_version = ?,
                            last_seen = ?, metadata_hash = ?
                        WHERE name = ?
                        """,
                        (
                            meta.get("os"),
                            meta.get("root"),
                            meta.get("hostname"),
                            meta.get("arch"),
                            meta.get("os_version"),
                            meta.get("processor"),
                            meta.get("cores_physical"),
                            meta.get("cores_logical"),
                            meta.get("cpu_freq_mhz"),
                            meta.get("ram_total"),
                            meta.get("disk_total"),
                            meta.get("swap_total"),
                            meta.get("boot_time"),
                            meta.get("python_version"),
                            ts,
                            meta_hash,
                            meta["name"],
                        ),
                    )
                    self._conn.commit()
            except sqlite3.Error as exc:
                logger.warning("Database metadata write failed: %s", exc)

    def insert_reading(self, row: dict[str, Any]) -> None:
        """Persist a single reading safely."""
        with self._lock:
            try:
                self._conn.execute(
                    """
                    INSERT INTO readings (
                        machine_name, ts, cpu, ram, ram_used, ram_total,
                        disk, disk_used, disk_total, net_down_bps, net_up_bps,
                        net_rx_bytes, net_tx_bytes, alert_state
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row["machine_name"],
                        row["ts"],
                        row["cpu"],
                        row["ram"],
                        row["ram_used"],
                        row["ram_total"],
                        row["disk"],
                        row["disk_used"],
                        row["disk_total"],
                        row.get("net_down_bps"),
                        row.get("net_up_bps"),
                        row.get("net_rx_bytes"),
                        row.get("net_tx_bytes"),
                        row.get("alert_state", ""),
                    ),
                )
                self._conn.commit()
            except sqlite3.Error as exc:
                logger.warning("Database reading insert failed: %s", exc)

    def get_machine_list(self) -> list[dict[str, Any]]:
        """Return known machines ordered by name with latest reading timestamp."""
        with self._lock:
            try:
                rows = self._conn.execute(
                    """
                    SELECT m.*,
                           COALESCE((SELECT MAX(r.ts) FROM readings r WHERE r.machine_name = m.name), m.last_seen) AS latest_ts
                    FROM machines m
                    ORDER BY m.name ASC
                    """
                ).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.Error as exc:
                logger.warning("Database machine list query failed: %s", exc)
                return []

    def get_latest_reading(self, machine_name: str) -> dict[str, Any] | None:
        """Return the latest stored reading for a machine."""
        with self._lock:
            try:
                row = self._conn.execute(
                    """
                    SELECT * FROM readings
                    WHERE machine_name = ?
                    ORDER BY ts DESC
                    LIMIT 1
                    """,
                    (machine_name,),
                ).fetchone()
                return dict(row) if row else None
            except sqlite3.Error as exc:
                logger.warning("Database latest reading query failed: %s", exc)
                return None

    def get_readings(
        self,
        machine_name: str,
        start_ts: float,
        end_ts: float,
        max_points: int | None = None,
    ) -> list[dict[str, Any]]:
        """Query readings in [start_ts, end_ts], optionally peak-preserving downsampled."""
        with self._lock:
            try:
                if max_points is None:
                    rows = self._conn.execute(
                        """
                        SELECT ts, cpu, ram, ram_used, ram_total, disk, disk_used, disk_total,
                               net_down_bps, net_up_bps, net_rx_bytes, net_tx_bytes, alert_state
                        FROM readings
                        WHERE machine_name = ? AND ts >= ? AND ts <= ?
                        ORDER BY ts ASC
                        """,
                        (machine_name, start_ts, end_ts),
                    ).fetchall()
                    return [dict(r) for r in rows]

                count_row = self._conn.execute(
                    """
                    SELECT COUNT(*) AS cnt, MIN(ts) AS min_ts, MAX(ts) AS max_ts
                    FROM readings
                    WHERE machine_name = ? AND ts >= ? AND ts <= ?
                    """,
                    (machine_name, start_ts, end_ts),
                ).fetchone()
                cnt = count_row["cnt"] if count_row else 0
                if cnt == 0:
                    return []
                if cnt <= max_points or max_points < 4:
                    rows = self._conn.execute(
                        """
                        SELECT ts, cpu, ram, ram_used, ram_total, disk, disk_used, disk_total,
                               net_down_bps, net_up_bps, net_rx_bytes, net_tx_bytes, alert_state
                        FROM readings
                        WHERE machine_name = ? AND ts >= ? AND ts <= ?
                        ORDER BY ts ASC
                        """,
                        (machine_name, start_ts, end_ts),
                    ).fetchall()
                    return [dict(r) for r in rows]

                span = max(1.0, (count_row["max_ts"] - count_row["min_ts"]))
                bucket_sec = max(1.0, span / max_points)
                # Split before averaging. A long bucket can contain an entire outage.
                rows = self._conn.execute(
                    """
                    WITH ordered AS (
                        SELECT ts, id, cpu, ram, disk, net_down_bps, net_up_bps,
                               ram_used, ram_total, disk_used, disk_total, alert_state,
                               LAG(ts) OVER w AS prev_ts,
                               LAG(net_down_bps IS NULL OR net_up_bps IS NULL) OVER w AS prev_missing
                        FROM readings
                        WHERE machine_name = ? AND ts >= ? AND ts <= ?
                        WINDOW w AS (ORDER BY ts, id)
                    ), segments AS (
                        SELECT *, SUM(CASE WHEN ts - prev_ts >= ?
                            OR prev_missing != (net_down_bps IS NULL OR net_up_bps IS NULL)
                            THEN 1 ELSE 0 END) OVER (ORDER BY ts, id) AS segment
                        FROM ordered
                    )
                    SELECT
                        MIN(ts) AS first_ts, MAX(ts) AS last_ts,
                        AVG(ts) AS ts,
                        ROUND(AVG(cpu), 2) AS cpu,
                        ROUND(AVG(ram), 2) AS ram,
                        ROUND(AVG(disk), 2) AS disk,
                        MAX(cpu) AS cpu_max,
                        MIN(cpu) AS cpu_min,
                        CAST(SUBSTR(MAX(printf('%08.4f|%.6f', cpu, ts)), 10) AS REAL) AS cpu_peak_ts,
                        MAX(ram) AS ram_max,
                        MIN(ram) AS ram_min,
                        CAST(SUBSTR(MAX(printf('%08.4f|%.6f', ram, ts)), 10) AS REAL) AS ram_peak_ts,
                        MAX(disk) AS disk_max,
                        MIN(disk) AS disk_min,
                        CAST(SUBSTR(MAX(printf('%08.4f|%.6f', disk, ts)), 10) AS REAL) AS disk_peak_ts,
                        AVG(net_down_bps) AS net_down_bps,
                        AVG(net_up_bps) AS net_up_bps,
                        MAX(net_down_bps) AS net_down_max,
                        MAX(net_up_bps) AS net_up_max,
                        MAX(ram_used) AS ram_used,
                        MAX(ram_total) AS ram_total,
                        MAX(disk_used) AS disk_used,
                        MAX(disk_total) AS disk_total,
                        GROUP_CONCAT(DISTINCT NULLIF(alert_state, '')) AS alert_state
                    FROM segments
                    GROUP BY segment, CAST((ts - ?) / ? AS INTEGER)
                    ORDER BY first_ts
                    """,
                    (machine_name, start_ts, end_ts, STALE, count_row["min_ts"], bucket_sec),
                ).fetchall()
                result = [dict(r) for r in rows]
                previous = None
                for row in result:
                    first = row.pop("first_ts")
                    row["gap_before"] = previous is not None and first - previous >= STALE
                    previous = row.pop("last_ts")
                return result
            except sqlite3.Error as exc:
                logger.warning("Database readings query failed: %s", exc)
                return []

    def get_analytics_rows(self, machine_name: str, start_ts: float, end_ts: float) -> list[dict[str, Any]]:
        """Return ordered lightweight rows for accurate time-weighted analytics."""
        with self._lock:
            try:
                rows = self._conn.execute(
                    """
                    SELECT ts, cpu, ram, disk, net_down_bps, net_up_bps,
                           net_rx_bytes, net_tx_bytes, alert_state
                    FROM readings
                    WHERE machine_name = ? AND ts >= ? AND ts <= ?
                    ORDER BY ts ASC
                    """,
                    (machine_name, start_ts, end_ts),
                ).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.Error as exc:
                logger.warning("Database analytics query failed: %s", exc)
                return []

    def insert_incident(self, incident: dict[str, Any]) -> int | None:
        with self._lock:
            try:
                cur = self._conn.execute(
                    """
                    INSERT INTO alert_incidents (
                        machine_name, resource, severity, status, threshold,
                        start_ts, last_ts, end_ts, peak_value, last_value,
                        acknowledged, ack_ts, message
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        incident["machine_name"],
                        incident["resource"],
                        incident["severity"],
                        incident["status"],
                        incident.get("threshold"),
                        incident["start_ts"],
                        incident["last_ts"],
                        incident.get("end_ts"),
                        incident["peak_value"],
                        incident["last_value"],
                        1 if incident.get("acknowledged") else 0,
                        incident.get("ack_ts"),
                        incident.get("message", ""),
                    ),
                )
                self._conn.commit()
                return cur.lastrowid
            except sqlite3.Error as exc:
                logger.warning("Database incident insert failed: %s", exc)
                return None

    def update_incident(self, incident_id: int, fields: dict[str, Any]) -> None:
        if not fields:
            return
        allowed = {
            "severity",
            "status",
            "last_ts",
            "end_ts",
            "peak_value",
            "last_value",
            "acknowledged",
            "ack_ts",
            "message",
            "threshold",
        }
        clean = {k: v for k, v in fields.items() if k in allowed}
        if not clean:
            return
        assignments = ", ".join(f"{k} = ?" for k in clean)
        values = list(clean.values()) + [incident_id]
        with self._lock:
            try:
                self._conn.execute(
                    f"UPDATE alert_incidents SET {assignments} WHERE id = ?",
                    values,
                )
                self._conn.commit()
            except sqlite3.Error as exc:
                logger.warning("Database incident update failed: %s", exc)

    def get_open_incidents(self) -> list[dict[str, Any]]:
        with self._lock:
            try:
                rows = self._conn.execute(
                    "SELECT * FROM alert_incidents WHERE status = 'active' ORDER BY start_ts DESC"
                ).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.Error as exc:
                logger.warning("Database open incidents query failed: %s", exc)
                return []

    def get_incidents(
        self,
        machine: str | None = None,
        resource: str | None = None,
        severity: str | None = None,
        status: str | None = None,
        limit: int = 200,
        *,
        started_from: float | None = None,
        started_to: float | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if machine:
            clauses.append("machine_name = ?")
            params.append(machine)
        if resource:
            clauses.append("resource = ?")
            params.append(resource)
        if severity:
            clauses.append("severity = ?")
            params.append(severity)
        if status:
            clauses.append("status = ?")
            params.append(status)
        # Filter before LIMIT so newer incidents cannot displace a historical report.
        if started_from is not None:
            clauses.append("start_ts >= ?")
            params.append(started_from)
        if started_to is not None:
            clauses.append("start_ts <= ?")
            params.append(started_to)
        order = "start_ts DESC, id DESC"
        if started_from is None and started_to is None:
            order = "CASE WHEN status = 'active' THEN 0 ELSE 1 END, " + order
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(limit, 1000)))
        with self._lock:
            try:
                rows = self._conn.execute(
                    f"""
                    SELECT * FROM alert_incidents
                    {where}
                    ORDER BY {order}
                    LIMIT ?
                    """,
                    params,
                ).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.Error as exc:
                logger.warning("Database incidents query failed: %s", exc)
                return []

    def get_incident_by_id(self, incident_id: int) -> dict[str, Any] | None:
        with self._lock:
            try:
                row = self._conn.execute(
                    "SELECT * FROM alert_incidents WHERE id = ?",
                    (incident_id,),
                ).fetchone()
                return dict(row) if row else None
            except sqlite3.Error as exc:
                logger.warning("Database incident lookup failed: %s", exc)
                return None

    def get_all_settings(self) -> dict[str, str]:
        with self._lock:
            try:
                rows = self._conn.execute("SELECT key, value FROM settings").fetchall()
                return {r["key"]: r["value"] for r in rows}
            except sqlite3.Error as exc:
                logger.warning("Database settings read failed: %s", exc)
                return {}

    def save_settings(self, items: dict[str, str], now: float | None = None) -> bool:
        ts = now if now is not None else time.time()
        with self._lock:
            try:
                for k, v in items.items():
                    self._conn.execute(
                        "INSERT OR REPLACE INTO settings(key, value, updated_at) VALUES (?, ?, ?)",
                        (str(k), str(v), ts),
                    )
                self._conn.commit()
                return True
            except sqlite3.Error as exc:
                logger.warning("Database settings write failed: %s", exc)
                return False

    def purge_expired(self, cutoff_ts: float) -> int:
        """Delete readings and resolved alerts older than cutoff_ts."""
        with self._lock:
            try:
                cur = self._conn.execute("DELETE FROM readings WHERE ts < ?", (cutoff_ts,))
                self._conn.execute(
                    "DELETE FROM alert_incidents WHERE status = 'resolved' AND COALESCE(end_ts, last_ts) < ?",
                    (cutoff_ts,),
                )
                self._conn.commit()
                return cur.rowcount or 0
            except sqlite3.Error as exc:
                logger.warning("Database retention purge failed: %s", exc)
                return 0

    def get_db_stats(self) -> dict[str, Any]:
        with self._lock:
            size_bytes = 0
            if not self.is_memory and os.path.exists(self.db_path):
                size_bytes = os.path.getsize(self.db_path)
                wal_path = self.db_path + "-wal"
                if os.path.exists(wal_path):
                    size_bytes += os.path.getsize(wal_path)
            try:
                counts = self._conn.execute(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM machines) AS machines_count,
                        (SELECT COUNT(*) FROM readings) AS readings_count,
                        (SELECT COUNT(*) FROM alert_incidents) AS alerts_count
                    """
                ).fetchone()
                return {
                    "path": self.db_path,
                    "size_bytes": size_bytes,
                    "machines_count": counts["machines_count"] if counts else 0,
                    "readings_count": counts["readings_count"] if counts else 0,
                    "alerts_count": counts["alerts_count"] if counts else 0,
                }
            except sqlite3.Error as exc:
                logger.warning("Database stats query failed: %s", exc)
                return {
                    "path": self.db_path,
                    "size_bytes": size_bytes,
                    "machines_count": 0,
                    "readings_count": 0,
                    "alerts_count": 0,
                }
