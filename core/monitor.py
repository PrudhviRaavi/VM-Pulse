"""Central Monitor coordinator combining live cache, SQLite persistence, alerts, analytics, and reports."""
from __future__ import annotations

from collections import deque
import threading
import time
from typing import Any, Callable

from core.alerts import AlertManager, critical_cutoff
from core.analytics import compute_analytics
from core.database import Database, STALE
from core.network import NetworkTracker, summarize_period_network
from core.recommendations import generate_recommendations
from core.reports import build_csv, build_pdf_report
from core.settings import SettingsManager
from core.system_info import (
    ProcessSampler,
    collect_disk_partitions,
    collect_network_interfaces,
    compute_metadata_hash,
    get_static_system_info,
)

APP_VERSION = "2.0.0"
DEFAULTS = {"cpu": 80, "ram": 85, "disk": 90}
WINDOW = 15 * 60
MAX_MACHINES = 32
DEFAULT_INTERVAL = 2
RETENTION_PURGE_INTERVAL = 600.0


class CoreMonitor:
    """Thread-safe VM Pulse monitor coordinating in-memory live state and SQLite storage."""

    def __init__(
        self,
        limits: dict[str, int] | None = None,
        db_path: str | None = None,
        cli_limits: dict[str, int] | None = None,
        local_mode: bool = False,
        time_fn: Callable[[], float] | None = None,
        monotonic_fn: Callable[[], float] | None = None,
    ):
        self._time = time_fn or time.time
        self._monotonic = monotonic_fn or time.monotonic
        self.local_mode = local_mode

        # Use in-memory SQLite when db_path is None (unit tests never touch disk DB)
        self.db = Database(db_path=db_path or ":memory:")
        effective_cli = dict(cli_limits) if cli_limits is not None else (dict(limits) if limits else {})
        self.settings = SettingsManager(self.db, cli_limits=effective_cli)
        if limits:
            # Ensure programmatic Monitor(limits=...) overrides apply cleanly in tests
            self.settings._settings.update(
                {f"{k}_threshold": int(v) for k, v in limits.items() if k in DEFAULTS}
            )
        self.alerts = AlertManager(self.db)
        self.net_tracker = NetworkTracker(monotonic_fn=self._monotonic)

        self.lock = threading.Lock()
        self.history: dict[str, deque[dict[str, Any]]] = {}
        self.machine_meta: dict[str, dict[str, Any]] = {}
        self.machine_meta_hashes: dict[str, str] = {}
        self.agent_details: dict[str, dict[str, Any]] = {}

        self._static_local_info: dict[str, Any] | None = None
        self._process_sampler: ProcessSampler | None = ProcessSampler() if local_mode else None
        self._process_bg_active: bool = False
        self._last_purge_ts: float = self._time()

        # Rehydrate known machine metadata & recent cache from persistent DB on startup
        if db_path and db_path != ":memory:":
            self._rehydrate_from_db()

    @property
    def limits(self) -> dict[str, int]:
        return self.settings.get_limits()

    @limits.setter
    def limits(self, value: dict[str, int]) -> None:
        for k in DEFAULTS:
            if k in value:
                self.settings._settings[f"{k}_threshold"] = int(value[k])

    def _rehydrate_from_db(self) -> None:
        """Load known machines and recent window readings after an app restart."""
        now = self._time()
        retention_days = int(self.settings.get_all()["retention_days"])
        self.db.purge_expired(now - retention_days * 86400)
        cutoff = now - WINDOW
        for m in self.db.get_machine_list()[:MAX_MACHINES]:
            name = m["name"]
            self.machine_meta[name] = m
            if m.get("metadata_hash"):
                self.machine_meta_hashes[name] = m["metadata_hash"]
            recent = self.db.get_readings(name, cutoff, now)
            if not recent:
                latest = self.db.get_latest_reading(name)
                if latest:
                    recent = [latest]
            dq: deque[dict[str, Any]] = deque(maxlen=WINDOW // DEFAULT_INTERVAL + 16)
            for r in recent:
                dq.append(self._db_row_to_live_dict(r, m))
            if dq:
                self.history[name] = dq

    @staticmethod
    def _db_row_to_live_dict(r: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
        return {
            "t": float(r["ts"]),
            "cpu": float(r["cpu"]),
            "ram": float(r["ram"]),
            "ram_used": int(r["ram_used"]),
            "ram_total": int(r["ram_total"]),
            "disk": float(r["disk"]),
            "disk_used": int(r["disk_used"]),
            "disk_total": int(r["disk_total"]),
            "cores": int(meta.get("cores_logical") or 1),
            "cores_physical": meta.get("cores_physical"),
            "os": meta.get("os") or "Unknown",
            "root": meta.get("root") or "/",
            "net_down_bps": r.get("net_down_bps"),
            "net_up_bps": r.get("net_up_bps"),
            "net_rx_bytes": r.get("net_rx_bytes"),
            "net_tx_bytes": r.get("net_tx_bytes"),
        }

    def _maybe_purge(self, now: float) -> None:
        if now - self._last_purge_ts < RETENTION_PURGE_INTERVAL:
            return
        self._last_purge_ts = now
        retention_days = int(self.settings.get_all()["retention_days"])
        self.db.purge_expired(now - retention_days * 86400)

    def record(self, name: str, reading: dict[str, Any]) -> None:
        """Store a new reading in memory cache and SQLite, updating network and alerts."""
        now = self._time()
        entry = dict(reading)
        entry["t"] = now

        # Fill network speeds via monotonic tracker if cumulative counters exist and speeds aren't provided
        rx_bytes = entry.get("net_rx_bytes")
        tx_bytes = entry.get("net_tx_bytes")
        if rx_bytes is not None and tx_bytes is not None:
            if entry.get("net_down_bps") is None or entry.get("net_up_bps") is None:
                down_bps, up_bps, _ = self.net_tracker.update(name, int(rx_bytes), int(tx_bytes))
                entry["net_down_bps"] = down_bps
                entry["net_up_bps"] = up_bps

        # Enrich local static metadata if in local mode
        meta_source = dict(entry)
        meta_source["name"] = name
        if self.local_mode:
            if self._static_local_info is None:
                self._static_local_info = get_static_system_info()
            for k, v in self._static_local_info.items():
                meta_source.setdefault(k, v)
        meta_source.setdefault("cores_logical", entry.get("cores"))

        with self.lock:
            if name not in self.history and len(self.history) >= MAX_MACHINES:
                raise OverflowError("Machine limit reached")
            records = self.history.setdefault(name, deque(maxlen=WINDOW // DEFAULT_INTERVAL + 16))
            while records and records[0]["t"] < now - WINDOW:
                records.popleft()
            records.append(entry)
            self.machine_meta[name] = {
                **self.machine_meta.get(name, {}),
                **{k: v for k, v in meta_source.items() if v is not None},
                "name": name,
                "last_seen": now,
            }

        limits = self.limits
        breached = self.alerts.evaluate_reading(name, entry, limits, now)
        alert_state = ",".join(breached) if breached else "normal"

        # Persist metadata only if changed
        meta_hash = compute_metadata_hash(meta_source)
        if self.machine_meta_hashes.get(name) != meta_hash:
            self.machine_meta_hashes[name] = meta_hash
            self.db.upsert_machine_metadata(meta_source, now, meta_hash)

        self.db.insert_reading(
            {
                "machine_name": name,
                "ts": now,
                "cpu": float(entry["cpu"]),
                "ram": float(entry["ram"]),
                "ram_used": int(entry["ram_used"]),
                "ram_total": int(entry["ram_total"]),
                "disk": float(entry["disk"]),
                "disk_used": int(entry["disk_used"]),
                "disk_total": int(entry["disk_total"]),
                "net_down_bps": entry.get("net_down_bps"),
                "net_up_bps": entry.get("net_up_bps"),
                "net_rx_bytes": entry.get("net_rx_bytes"),
                "net_tx_bytes": entry.get("net_tx_bytes"),
                "alert_state": alert_state,
            }
        )
        self._maybe_purge(now)

    def update_agent_details(self, name: str, details: dict[str, Any]) -> None:
        """Store optional bounded details (interfaces, partitions, opt-in processes) sent by remote agent."""
        now = self._time()
        with self.lock:
            existing = self.agent_details.get(name, {})
            updated = dict(existing)
            updated["updated_at"] = now
            if "interfaces" in details:
                updated["interfaces"] = details["interfaces"]
            if "partitions" in details:
                updated["partitions"] = details["partitions"]
            if "processes" in details:
                updated["processes"] = details["processes"]
            self.agent_details[name] = updated

    def snapshot(self) -> dict[str, Any]:
        """Return live dashboard snapshot (preserving all legacy keys for compatibility)."""
        now = self._time()
        limits = self.limits
        app_settings = self.settings.get_all()
        machines: list[dict[str, Any]] = []
        online_map: dict[str, bool] = {}

        with self.lock:
            items = sorted(self.history.items())
            meta_copy = {k: dict(v) for k, v in self.machine_meta.items()}

        for name, records in items:
            if not records:
                continue
            last = dict(records[-1])
            online = (now - last["t"]) < STALE
            online_map[name] = online
            if not online:
                self.alerts.mark_offline(name, last["t"], now, STALE)

            high = [k for k, limit in limits.items() if online and last[k] >= limit]
            severity = self.alerts.get_machine_severity(name, online, high, limits, last)

            # Live chart history [t, cpu, ram, disk]
            history = [
                [s["t"], s["cpu"], s["ram"], s["disk"]]
                for s in records
                if s["t"] >= now - WINDOW
            ]
            # Live network history [t, down_bps, up_bps]
            net_history = [
                [s["t"], s.get("net_down_bps"), s.get("net_up_bps")]
                for s in records
                if s["t"] >= now - WINDOW and s.get("net_down_bps") is not None
            ]
            meta = meta_copy.get(name, {})
            boot_time = last.get("boot_time") or meta.get("boot_time")
            uptime_s = max(0.0, now - float(boot_time)) if boot_time else None

            machines.append(
                {
                    "name": name,
                    "online": online,
                    "alerts": high,
                    "severity": severity,
                    "last": last,
                    "history": history,
                    "net_history": net_history,
                    "uptime_s": round(uptime_s, 0) if uptime_s is not None else None,
                    "meta": {
                        "hostname": meta.get("hostname"),
                        "arch": meta.get("arch"),
                        "os_version": meta.get("os_version"),
                        "cores_physical": meta.get("cores_physical") or last.get("cores_physical"),
                        "cores_logical": meta.get("cores_logical") or last.get("cores"),
                    },
                }
            )

        return {
            "now": now,
            "machines": machines,
            "limits": limits,
            "critical_limits": {k: critical_cutoff(v) for k, v in limits.items()},
            "stale": STALE,
            "active_alert_count": self.alerts.get_active_count(online_map),
            "mode": "local" if self.local_mode else "receiver",
            "sampling_interval": int(app_settings["sampling_interval"]),
            "auto_refresh": bool(app_settings["auto_refresh"]),
            "default_range_minutes": int(app_settings["default_range_minutes"]),
            "version": APP_VERSION,
        }

    def get_history(
        self,
        name: str,
        start_ts: float | None = None,
        end_ts: float | None = None,
        minutes: int | None = None,
        max_points: int = 320,
    ) -> dict[str, Any]:
        """Return historical readings from SQLite with peak-preserving downsampling."""
        now = self._time()
        end = float(end_ts) if end_ts is not None else now
        if start_ts is not None:
            start = float(start_ts)
        else:
            mins = int(minutes) if minutes is not None else 15
            start = end - mins * 60
        rows = self.db.get_readings(name, start, end, max_points=max_points)
        limits = self.limits
        return {
            "machine": name,
            "start_ts": start,
            "end_ts": end,
            "limits": limits,
            "critical_limits": {k: critical_cutoff(v) for k, v in limits.items()},
            "points": rows,
        }

    def get_system_details(self, name: str) -> dict[str, Any] | None:
        """Return detailed system info, partitions, interfaces, and recommendations."""
        now = self._time()
        with self.lock:
            records = list(self.history.get(name, []))
            meta = dict(self.machine_meta.get(name, {}))
            details = dict(self.agent_details.get(name, {}))

        if not records and not meta:
            return None

        last = dict(records[-1]) if records else None
        online = bool(last and (now - last["t"]) < STALE)
        boot_time = (last.get("boot_time") if last else None) or meta.get("boot_time")
        uptime_s = max(0.0, now - float(boot_time)) if boot_time else None

        if self.local_mode:
            partitions = collect_disk_partitions()
            interfaces = collect_network_interfaces()
            if self._static_local_info is None:
                self._static_local_info = get_static_system_info()
            merged_meta = {**self._static_local_info, **meta}
        else:
            partitions = details.get("partitions")
            interfaces = details.get("interfaces")
            merged_meta = meta

        specs = {
            "machine_name": name,
            "hostname": merged_meta.get("hostname") or (last.get("hostname") if last else None),
            "os": merged_meta.get("os") or (last.get("os") if last else None),
            "os_version": merged_meta.get("os_version") or (last.get("os_version") if last else None),
            "arch": merged_meta.get("arch") or (last.get("arch") if last else None),
            "processor": merged_meta.get("processor") or (last.get("processor") if last else None),
            "cores_physical": merged_meta.get("cores_physical") or (last.get("cores_physical") if last else None),
            "cores_logical": merged_meta.get("cores_logical") or (last.get("cores") if last else None),
            "cpu_freq_mhz": last.get("cpu_freq_mhz") if last else None,
            "ram_total": (last.get("ram_total") if last else None) or merged_meta.get("ram_total"),
            "ram_available": last.get("ram_available") if last else None,
            "swap_total": (last.get("swap_total") if last else None) or merged_meta.get("swap_total"),
            "swap_used": last.get("swap_used") if last else None,
            "disk_total": (last.get("disk_total") if last else None) or merged_meta.get("disk_total"),
            "disk_free": (
                int(last["disk_total"]) - int(last["disk_used"])
                if last and last.get("disk_total") is not None and last.get("disk_used") is not None
                else None
            ),
            "root": (last.get("root") if last else None) or merged_meta.get("root"),
            "boot_time": boot_time,
            "uptime_s": round(uptime_s, 0) if uptime_s is not None else None,
            "python_version": merged_meta.get("python_version") or (last.get("python_version") if last else None),
            "monitoring_mode": "Local monitor" if self.local_mode else "Multi-VM receiver",
            "last_sample_ts": last["t"] if last else merged_meta.get("latest_ts"),
            "online": online,
        }

        recs = generate_recommendations(name, online, last, records, self.limits)
        return {
            "specs": specs,
            "partitions": partitions,
            "interfaces": interfaces,
            "recommendations": recs,
        }

    def refresh_processes(self) -> None:
        """Run process scan in dedicated background thread without blocking Flask or metric sampling."""
        if self._process_sampler is not None:
            self._process_sampler.sample(force=True)

    def get_processes(self, name: str) -> dict[str, Any]:
        """Return read-only process telemetry. Never substitutes host processes in receiver mode."""
        if self.local_mode:
            if self._process_sampler is None:
                self._process_sampler = ProcessSampler()
            if self._process_bg_active:
                snap = self._process_sampler.get_cached()
                if snap is None:
                    return {
                        "machine": name,
                        "available": True,
                        "warming_up": True,
                        "mode": "local",
                        "collected_at": None,
                        "cpu_convention": "Normalized 0-100% across logical CPUs",
                        "total_processes": 0,
                        "processes": [],
                    }
            else:
                snap = self._process_sampler.sample()
            return {
                "machine": name,
                "available": True,
                "warming_up": False,
                "mode": "local",
                **snap,
            }

        with self.lock:
            details = self.agent_details.get(name, {})
            proc_data = details.get("processes")
            records = self.history.get(name)
            last = records[-1] if records else None
            online = bool(last and (self._time() - last["t"]) < STALE)

        if not proc_data:
            return {
                "machine": name,
                "available": False,
                "mode": "receiver",
                "reason": (
                    "Process telemetry is not enabled on this remote agent. "
                    "Start agent.py with --enable-processes to report guest processes."
                ),
                "processes": [],
                "total_processes": 0,
            }

        return {
            "machine": name,
            "available": True,
            "online": online,
            "mode": "receiver",
            "collected_at": proc_data.get("collected_at") or details.get("updated_at"),
            "cpu_convention": proc_data.get("cpu_convention", "Normalized 0-100% across logical CPUs"),
            "total_processes": proc_data.get("total_processes", len(proc_data.get("processes", []))),
            "processes": proc_data.get("processes", []),
        }

    def get_network_view(self, name: str, minutes: int = 15) -> dict[str, Any]:
        """Return network speeds, period vs cumulative counters, history, and interfaces."""
        now = self._time()
        start = now - max(1, minutes) * 60
        rows = self.db.get_readings(name, start, now, max_points=320)
        # Averages and cumulative byte deltas require the original counters.
        summary = summarize_period_network(self.db.get_analytics_rows(name, start, now))

        with self.lock:
            records = self.history.get(name)
            last = dict(records[-1]) if records else None
            online = bool(last and (now - last["t"]) < STALE)
            details = dict(self.agent_details.get(name, {}))

        interfaces = collect_network_interfaces() if self.local_mode else details.get("interfaces")
        history_pts = []
        network_breaks = []
        missing = False
        for row in rows:
            if row.get("net_down_bps") is None or row.get("net_up_bps") is None:
                missing = True
                continue
            history_pts.append([row["ts"], row["net_down_bps"], row["net_up_bps"]])
            network_breaks.append(True if missing else row.get("gap_before"))
            missing = False
        return {
            "machine": name,
            "online": online,
            "minutes": minutes,
            "summary": summary,
            "packets_recv": last.get("net_rx_packets") if last else None,
            "packets_sent": last.get("net_tx_packets") if last else None,
            "err_in": last.get("net_err_in") if last else None,
            "err_out": last.get("net_err_out") if last else None,
            "interfaces": interfaces,
            "history": history_pts,
            "gap_before": network_breaks,
        }

    def get_analytics(
        self,
        name: str,
        start_ts: float | None = None,
        end_ts: float | None = None,
        minutes: int = 60,
    ) -> dict[str, Any]:
        now = self._time()
        end = float(end_ts) if end_ts is not None else now
        start = float(start_ts) if start_ts is not None else (end - max(1, minutes) * 60)
        rows = self.db.get_analytics_rows(name, start, end)
        interval = int(self.settings.get_all()["sampling_interval"])
        stats = compute_analytics(rows, self.limits, stale_sec=STALE, expected_interval=interval)
        downsampled = self.db.get_readings(name, start, end, max_points=240)
        limits = self.limits
        return {
            "machine": name,
            "start_ts": start,
            "end_ts": end,
            "limits": limits,
            "critical_limits": {k: critical_cutoff(v) for k, v in limits.items()},
            "stats": stats,
            "series": downsampled,
        }

    def compare_machines(self) -> list[dict[str, Any]]:
        snap = self.snapshot()
        rows: list[dict[str, Any]] = []
        for m in snap["machines"]:
            last = m["last"]
            rows.append(
                {
                    "name": m["name"],
                    "online": m["online"],
                    "severity": m["severity"],
                    "alerts": m["alerts"],
                    "cpu": last["cpu"] if m["online"] else None,
                    "ram": last["ram"] if m["online"] else None,
                    "disk": last["disk"] if m["online"] else None,
                    "net_down_bps": last.get("net_down_bps") if m["online"] else None,
                    "net_up_bps": last.get("net_up_bps") if m["online"] else None,
                    "cores": last.get("cores"),
                    "ram_total": last.get("ram_total"),
                    "disk_total": last.get("disk_total"),
                    "os": last.get("os"),
                    "last_ts": last["t"],
                }
            )
        return rows

    def export(
        self,
        name: str,
        start_ts: float | None = None,
        end_ts: float | None = None,
        minutes: int | None = None,
    ) -> str | None:
        """Export CSV. Default (no range params) preserves original WINDOW behavior."""
        now = self._time()
        if start_ts is not None or end_ts is not None or minutes is not None:
            end = float(end_ts) if end_ts is not None else now
            start = float(start_ts) if start_ts is not None else (end - max(1, int(minutes or 15)) * 60)
            readings = self.db.get_readings(name, start, end, max_points=None)
            if not readings:
                return None
            return build_csv(name, readings, self.limits)

        with self.lock:
            cutoff = now - WINDOW
            readings = [dict(r) for r in self.history.get(name, []) if r["t"] >= cutoff]
        if not readings:
            return None
        return build_csv(name, readings, self.limits)

    def export_pdf(
        self,
        name: str,
        start_ts: float | None = None,
        end_ts: float | None = None,
        minutes: int = 60,
    ) -> bytes | None:
        now = self._time()
        end = float(end_ts) if end_ts is not None else now
        start = float(start_ts) if start_ts is not None else (end - max(1, minutes) * 60)

        with self.lock:
            meta = dict(self.machine_meta.get(name, {}))
            records = list(self.history.get(name, []))

        if not meta and not records:
            return None

        readings = self.db.get_readings(name, start, end, max_points=240)
        raw_rows = self.db.get_analytics_rows(name, start, end)
        interval = int(self.settings.get_all()["sampling_interval"])
        limits = self.limits
        analytics = compute_analytics(raw_rows, limits, stale_sec=STALE, expected_interval=interval)

        last = records[-1] if records else None
        online = bool(last and (now - last["t"]) < STALE)
        recs = generate_recommendations(name, online, last, records, limits)
        # One extra row tells the PDF whether the 12-row table was truncated.
        alerts = self.alerts.list_incidents(
            machine=name, now=now, started_from=start, started_to=end, limit=13
        )
        mode_label = "Local monitor" if self.local_mode else "Multi-VM receiver"

        if self.local_mode and self._static_local_info:
            meta = {**self._static_local_info, **meta}

        return build_pdf_report(
            machine_name=name,
            machine_meta=meta,
            readings=readings,
            analytics=analytics,
            alerts=alerts,
            recommendations=recs,
            limits=limits,
            start_ts=start,
            end_ts=end,
            mode_label=mode_label,
        )
