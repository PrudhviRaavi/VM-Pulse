"""Detailed system information, partitions, network interfaces, and read-only process sampling."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import socket
import time
from pathlib import Path
from typing import Any

import psutil


def get_static_system_info() -> dict[str, Any]:
    """Collect hardware/OS metadata that rarely changes (cached by callers)."""
    try:
        hostname = socket.gethostname() or None
    except OSError:
        hostname = None

    try:
        boot_time = float(psutil.boot_time())
    except (OSError, RuntimeError):
        boot_time = None

    try:
        phys_cores = psutil.cpu_count(logical=False)
    except (OSError, RuntimeError):
        phys_cores = None

    try:
        log_cores = psutil.cpu_count(logical=True) or 1
    except (OSError, RuntimeError):
        log_cores = 1

    try:
        mem = psutil.virtual_memory()
        ram_total = int(mem.total)
    except (OSError, RuntimeError):
        ram_total = None

    try:
        swap = psutil.swap_memory()
        swap_total = int(swap.total)
    except (OSError, RuntimeError):
        swap_total = None

    root = Path(os.environ.get("SystemRoot", "/")).anchor or "/"
    try:
        disk_total = int(psutil.disk_usage(root).total)
    except (OSError, RuntimeError):
        disk_total = None

    proc = platform.processor().strip() or None
    os_name = platform.system().strip() or None
    os_rel = platform.release().strip() or None
    os_ver = platform.version().strip() or None
    arch = platform.machine().strip() or None

    return {
        "hostname": hostname,
        "os": os_name,
        "os_version": f"{os_name or ''} {os_rel or ''} ({os_ver or ''})".strip(" ()") or None,
        "os_release": os_rel,
        "arch": arch,
        "processor": proc,
        "cores_physical": phys_cores,
        "cores_logical": log_cores,
        "ram_total": ram_total,
        "swap_total": swap_total,
        "disk_total": disk_total,
        "root": root,
        "boot_time": boot_time,
        "python_version": platform.python_version(),
    }


def get_dynamic_system_snapshot() -> dict[str, Any]:
    """Collect dynamic hardware counters (CPU frequency, swap used, RAM available)."""
    freq_mhz = None
    try:
        freq = psutil.cpu_freq()
        if freq and freq.current:
            freq_mhz = round(float(freq.current), 1)
    except (OSError, RuntimeError, AttributeError, NotImplementedError):
        freq_mhz = None

    swap_used = None
    swap_total = None
    try:
        swap = psutil.swap_memory()
        swap_used = int(swap.used)
        swap_total = int(swap.total)
    except (OSError, RuntimeError):
        pass

    return {
        "cpu_freq_mhz": freq_mhz,
        "swap_used": swap_used,
        "swap_total": swap_total,
    }


def collect_disk_partitions() -> list[dict[str, Any]]:
    """Return local mounted disk partitions with usage stats safely."""
    partitions: list[dict[str, Any]] = []
    try:
        parts = psutil.disk_partitions(all=False)
    except (OSError, RuntimeError):
        return partitions

    for part in parts[:24]:
        if os.name == "nt" and ("cdrom" in part.opts.lower() or not part.fstype):
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
            partitions.append(
                {
                    "device": part.device,
                    "mountpoint": part.mountpoint,
                    "fstype": part.fstype or "Unknown",
                    "total": int(usage.total),
                    "used": int(usage.used),
                    "free": int(usage.free),
                    "percent": round(float(usage.percent), 1),
                }
            )
        except (OSError, PermissionError):
            continue
    return partitions


def collect_network_interfaces() -> list[dict[str, Any]]:
    """Return available network interfaces with cumulative counters and link state."""
    interfaces: list[dict[str, Any]] = []
    try:
        io_per_nic = psutil.net_io_counters(pernic=True) or {}
    except (OSError, RuntimeError):
        io_per_nic = {}

    try:
        stats = psutil.net_if_stats() or {}
    except (OSError, RuntimeError):
        stats = {}

    for name in sorted(io_per_nic.keys())[:32]:
        io = io_per_nic[name]
        st = stats.get(name)
        interfaces.append(
            {
                "name": name[:64],
                "is_up": bool(st.isup) if st is not None else None,
                "speed_mbps": int(st.speed) if st is not None and st.speed else None,
                "mtu": int(st.mtu) if st is not None and st.mtu else None,
                "rx_bytes": int(io.bytes_recv),
                "tx_bytes": int(io.bytes_sent),
                "rx_packets": int(io.packets_recv),
                "tx_packets": int(io.packets_sent),
                "err_in": int(getattr(io, "errin", 0)),
                "err_out": int(getattr(io, "errout", 0)),
            }
        )
    return interfaces


def compute_metadata_hash(meta: dict[str, Any]) -> str:
    """Deterministic hash of slowly changing metadata to prevent redundant DB writes."""
    stable_keys = (
        "name",
        "os",
        "root",
        "hostname",
        "arch",
        "os_version",
        "processor",
        "cores_physical",
        "cores_logical",
        "ram_total",
        "disk_total",
        "swap_total",
        "boot_time",
        "python_version",
    )
    payload = {k: meta.get(k) for k in stable_keys}
    raw = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


class ProcessSampler:
    """Efficient, read-only, non-blocking process sampler with 5-second caching.

    CPU percentage convention:
    psutil returns per-process CPU time divided by elapsed wall time multiplied by 100
    (so multi-threaded processes can reach 100% * logical_cpus). VM Pulse normalizes
    process CPU% by dividing by logical CPU count so values align with the 0-100%
    overall CPU utilization shown on the dashboard.
    """

    def __init__(self, cache_ttl: float = 5.0, max_processes: int = 120):
        self.cache_ttl = cache_ttl
        self.max_processes = max_processes
        self._proc_cache: dict[int, tuple[float, psutil.Process]] = {}
        self._last_scan_ts: float = 0.0
        self._cached_snapshot: dict[str, Any] | None = None
        self._logical_cpus = max(1, psutil.cpu_count(logical=True) or 1)

    def get_cached(self) -> dict[str, Any] | None:
        """Return latest cached snapshot without blocking."""
        return self._cached_snapshot

    def sample(self, force: bool = False) -> dict[str, Any]:
        """Return cached or freshly sampled read-only process list."""
        now = time.monotonic()
        if not force and self._cached_snapshot is not None and (now - self._last_scan_ts) < self.cache_ttl:
            return self._cached_snapshot

        rows: list[dict[str, Any]] = []
        seen_pids: set[int] = set()
        logical_cpus = max(1, psutil.cpu_count(logical=True) or self._logical_cpus)
        self._logical_cpus = logical_cpus

        try:
            proc_iter = psutil.process_iter(
                attrs=["pid", "name", "status", "num_threads", "memory_info", "memory_percent", "create_time"]
            )
        except (OSError, RuntimeError):
            proc_iter = []

        for proc in proc_iter:
            try:
                info = proc.info
                pid = int(info["pid"])
                if pid == 0:
                    # Windows System Idle Process (PID 0) distorts CPU views; skip idle pseudo-process
                    continue
                create_time = float(info.get("create_time") or 0.0)
                seen_pids.add(pid)

                cached = self._proc_cache.get(pid)
                if cached is not None and abs(cached[0] - create_time) < 1e-3:
                    tracked_proc = cached[1]
                    raw_cpu = tracked_proc.cpu_percent(interval=None)
                else:
                    # Prime new process counter non-blockingly; initial value is 0.0
                    proc.cpu_percent(interval=None)
                    self._proc_cache[pid] = (create_time, proc)
                    raw_cpu = 0.0

                cpu_norm = min(100.0, max(0.0, round(float(raw_cpu) / logical_cpus, 2)))
                mem_info = info.get("memory_info")
                mem_mb = round(mem_info.rss / (1024 * 1024), 2) if mem_info else 0.0
                mem_pct = min(100.0, max(0.0, round(float(info.get("memory_percent") or 0.0), 2)))

                rows.append(
                    {
                        "pid": pid,
                        "name": str(info.get("name") or f"pid-{pid}")[:64],
                        "cpu_pct": cpu_norm,
                        "mem_pct": mem_pct,
                        "mem_mb": mem_mb,
                        "status": str(info.get("status") or "unknown")[:24],
                        "threads": int(info.get("num_threads") or 0),
                    }
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, KeyError, TypeError, ValueError):
                continue

        # Prune exited PIDs to prevent memory leaks
        stale_pids = [pid for pid in self._proc_cache if pid not in seen_pids]
        for pid in stale_pids:
            del self._proc_cache[pid]

        # Sort by CPU descending, then memory descending; cap payload cleanly
        rows.sort(key=lambda r: (r["cpu_pct"], r["mem_pct"]), reverse=True)
        total_count = len(rows)
        # Keep top by CPU and ensure top memory processes are included in bounded list
        top_cpu = rows[: self.max_processes]
        top_ids = {r["pid"] for r in top_cpu}
        extra_mem = [r for r in sorted(rows, key=lambda r: r["mem_pct"], reverse=True)[:15] if r["pid"] not in top_ids]
        combined = top_cpu + extra_mem

        snapshot = {
            "collected_at": time.time(),
            "cpu_convention": "Normalized 0-100% across logical CPUs",
            "total_processes": total_count,
            "processes": combined,
        }
        self._last_scan_ts = now
        self._cached_snapshot = snapshot
        return snapshot
