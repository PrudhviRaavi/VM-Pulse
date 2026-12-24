"""Historical resource analytics with timestamp-weighted metrics and offline gap exclusion."""
from __future__ import annotations

from typing import Any

from core.network import summarize_period_network


def compute_analytics(
    rows: list[dict[str, Any]],
    limits: dict[str, int],
    stale_sec: float = 10.0,
    expected_interval: float = 2.0,
) -> dict[str, Any]:
    """Compute averages, peaks, minimums, breach counts, and time above threshold.

    Offline periods (gaps larger than max(stale_sec, expected_interval * 3)) are
    excluded from monitored duration and time-weighted averages rather than counted
    as zero usage.
    """
    if not rows:
        return {
            "has_data": False,
            "samples_count": 0,
            "monitored_duration_s": 0.0,
            "first_ts": None,
            "last_ts": None,
            "cpu": {"avg": None, "min": None, "max": None, "breaches": 0, "time_above_s": 0.0},
            "ram": {"avg": None, "min": None, "max": None, "breaches": 0, "time_above_s": 0.0},
            "disk": {"avg": None, "min": None, "max": None, "breaches": 0, "time_above_s": 0.0},
            "network": summarize_period_network([]),
            "disk_trend_delta_pct": None,
        }

    max_gap = max(float(stale_sec), float(expected_interval) * 3.0)
    n = len(rows)

    # Compute per-sample duration weight using forward delta capped against offline gaps
    weights: list[float] = []
    for i in range(n):
        if i < n - 1:
            dt = float(rows[i + 1]["ts"]) - float(rows[i]["ts"])
            if 0 < dt <= max_gap:
                weights.append(dt)
            else:
                # Gap indicates offline period: credit only nominal sample interval for the active sample
                weights.append(float(expected_interval))
        else:
            weights.append(float(expected_interval) if n == 1 else min(float(expected_interval), weights[-1] if weights else float(expected_interval)))

    total_weight = sum(weights)
    # Monitored duration based on actual contiguous intervals (0 if single sample)
    contiguous_duration = 0.0
    for i in range(n - 1):
        dt = float(rows[i + 1]["ts"]) - float(rows[i]["ts"])
        if 0 < dt <= max_gap:
            contiguous_duration += dt

    metrics_summary: dict[str, dict[str, Any]] = {}
    for key in ("cpu", "ram", "disk"):
        vals = [float(r[key]) for r in rows]
        limit = int(limits[key])
        if total_weight > 0:
            weighted_avg = sum(v * w for v, w in zip(vals, weights)) / total_weight
        else:
            weighted_avg = sum(vals) / len(vals)

        # Count distinct breach transitions (entry into >= limit) + samples above threshold
        breach_events = 0
        above_samples = 0
        time_above = 0.0
        in_breach = False
        for idx, (v, w) in enumerate(zip(vals, weights)):
            if v >= limit:
                above_samples += 1
                time_above += w if n > 1 else 0.0
                if not in_breach:
                    breach_events += 1
                    in_breach = True
            else:
                in_breach = False

        metrics_summary[key] = {
            "avg": round(weighted_avg, 2),
            "min": round(min(vals), 2),
            "max": round(max(vals), 2),
            "breaches": breach_events,
            "breach_samples": above_samples,
            "time_above_s": round(time_above, 1),
        }

    disk_delta = round(float(rows[-1]["disk"]) - float(rows[0]["disk"]), 2) if n >= 2 else 0.0
    net_summary = summarize_period_network(rows)

    return {
        "has_data": True,
        "samples_count": n,
        "monitored_duration_s": round(contiguous_duration, 1),
        "first_ts": rows[0]["ts"],
        "last_ts": rows[-1]["ts"],
        "cpu": metrics_summary["cpu"],
        "ram": metrics_summary["ram"],
        "disk": metrics_summary["disk"],
        "network": net_summary,
        "disk_trend_delta_pct": disk_delta,
    }
