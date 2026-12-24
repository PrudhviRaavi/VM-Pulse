"""Real-time network speed calculation and formatting helpers."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any


def format_speed(bps: float | None) -> str:
    """Format bytes per second into B/s, KB/s, MB/s, or GB/s."""
    if bps is None or bps < 0:
        return "Unavailable"
    units = ("B/s", "KB/s", "MB/s", "GB/s")
    val = float(bps)
    for unit in units[:-1]:
        if val < 1024.0:
            return f"{val:.1f} {unit}" if unit != "B/s" else f"{int(round(val))} {unit}"
        val /= 1024.0
    return f"{val:.2f} {units[-1]}"


def format_bytes(num_bytes: int | float | None) -> str:
    """Format byte counts into B, KB, MB, GB, or TB."""
    if num_bytes is None or num_bytes < 0:
        return "Unavailable"
    units = ("B", "KB", "MB", "GB", "TB")
    val = float(num_bytes)
    for unit in units[:-1]:
        if val < 1024.0:
            return f"{val:.2f} {unit}" if unit != "B" else f"{int(val)} {unit}"
        val /= 1024.0
    return f"{val:.2f} {units[-1]}"


@dataclass
class _NetState:
    mono_ts: float
    rx_bytes: int
    tx_bytes: int


class NetworkTracker:
    """Computes transfer rates from cumulative OS byte counters using monotonic time."""

    def __init__(self, monotonic_fn=None):
        self._mono = monotonic_fn or time.monotonic
        self._prev: dict[str, _NetState] = {}

    def reset(self, machine: str | None = None) -> None:
        if machine is None:
            self._prev.clear()
        else:
            self._prev.pop(machine, None)

    def update(
        self,
        machine: str,
        rx_bytes: int | None,
        tx_bytes: int | None,
        mono_ts: float | None = None,
    ) -> tuple[float | None, float | None, bool]:
        """Return (download_bps, upload_bps, initialized).

        Handles first-sample initialization, counter resets, missing counters,
        and zero or invalid elapsed time safely.
        """
        if rx_bytes is None or tx_bytes is None or rx_bytes < 0 or tx_bytes < 0:
            return None, None, False

        now = float(mono_ts if mono_ts is not None else self._mono())
        prev = self._prev.get(machine)
        if prev is None:
            self._prev[machine] = _NetState(mono_ts=now, rx_bytes=rx_bytes, tx_bytes=tx_bytes)
            return 0.0, 0.0, False

        dt = now - prev.mono_ts
        if dt <= 0:
            # Invalid or zero elapsed time: keep baseline unchanged or update if counters grew?
            # Returning 0.0 avoids division by zero without inventing rates.
            return 0.0, 0.0, True

        # Counter reset detection (e.g. NIC reset, VM resume, counter wrap)
        if rx_bytes < prev.rx_bytes or tx_bytes < prev.tx_bytes:
            self._prev[machine] = _NetState(mono_ts=now, rx_bytes=rx_bytes, tx_bytes=tx_bytes)
            return 0.0, 0.0, True

        down_bps = (rx_bytes - prev.rx_bytes) / dt
        up_bps = (tx_bytes - prev.tx_bytes) / dt
        self._prev[machine] = _NetState(mono_ts=now, rx_bytes=rx_bytes, tx_bytes=tx_bytes)
        return round(down_bps, 2), round(up_bps, 2), True


def summarize_period_network(readings: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize network activity over a sequence of time-ordered readings.

    Clearly distinguishes OS cumulative counters from bytes transferred during
    the selected monitoring period (handling counter resets).
    """
    valid_rates = [
        r for r in readings
        if r.get("net_down_bps") is not None and r.get("net_up_bps") is not None
    ]
    down_vals = [float(r["net_down_bps"]) for r in valid_rates]
    up_vals = [float(r["net_up_bps"]) for r in valid_rates]

    # Period bytes transferred: sum non-negative deltas between consecutive readings.
    period_rx = 0
    period_tx = 0
    prev_rx: int | None = None
    prev_tx: int | None = None
    has_counter = False
    for r in readings:
        rx = r.get("net_rx_bytes")
        tx = r.get("net_tx_bytes")
        if rx is None or tx is None:
            prev_rx = None
            prev_tx = None
            continue
        has_counter = True
        if prev_rx is not None and prev_tx is not None:
            if rx >= prev_rx:
                period_rx += rx - prev_rx
            if tx >= prev_tx:
                period_tx += tx - prev_tx
        prev_rx = int(rx)
        prev_tx = int(tx)

    latest = readings[-1] if readings else {}
    return {
        "has_network_data": bool(valid_rates or has_counter),
        "current_down_bps": valid_rates[-1]["net_down_bps"] if valid_rates else None,
        "current_up_bps": valid_rates[-1]["net_up_bps"] if valid_rates else None,
        "avg_down_bps": round(sum(down_vals) / len(down_vals), 2) if down_vals else None,
        "avg_up_bps": round(sum(up_vals) / len(up_vals), 2) if up_vals else None,
        "peak_down_bps": round(max(down_vals), 2) if down_vals else None,
        "peak_up_bps": round(max(up_vals), 2) if up_vals else None,
        "period_rx_bytes": period_rx if has_counter else None,
        "period_tx_bytes": period_tx if has_counter else None,
        "cumulative_rx_bytes": latest.get("net_rx_bytes"),
        "cumulative_tx_bytes": latest.get("net_tx_bytes"),
    }
