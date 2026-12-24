"""Rule-based resource recommendation engine using actual telemetry and observation windows."""
from __future__ import annotations

from typing import Any

from core.alerts import classify_severity
from core.network import format_speed

# Sustained high usage requires at least 60% of recent samples in the window above threshold (min 3 samples)
HIGH_NETWORK_BPS = 25 * 1024 * 1024  # 25 MB/s sustained threshold for advisory notice


def generate_recommendations(
    machine_name: str,
    online: bool,
    last: dict[str, Any] | None,
    recent_readings: list[dict[str, Any]],
    limits: dict[str, int],
) -> list[dict[str, Any]]:
    """Generate transparent rule-based recommendations from real telemetry."""
    if not last:
        return []

    if not online:
        return [
            {
                "resource": "connectivity",
                "severity": "offline",
                "pattern": "Disconnected",
                "title": "Machine is currently offline",
                "reason": f"No recent sample has been received from {machine_name}.",
                "observed": "Offline",
                "actions": [
                    "Verify the VM or guest operating system is running.",
                    "Confirm agent.py is running and reachable over the host-only network.",
                    "Check that the receiver token matches the current server session.",
                ],
            }
        ]

    recs: list[dict[str, Any]] = []
    window = recent_readings[-30:] if recent_readings else [last]

    # CPU, RAM, Disk evaluation with spike vs sustained distinction
    specs = [
        (
            "cpu",
            "CPU",
            [
                "Review CPU-intensive applications on the Processes page.",
                "Reduce unnecessary background workloads or scheduled tasks.",
                "Check whether the VM has sufficient allocated virtual CPU cores.",
            ],
        ),
        (
            "ram",
            "RAM",
            [
                "Review memory-intensive processes sorted by RAM usage.",
                "Close unused applications or background browser tabs.",
                "Evaluate VM memory allocation in VirtualBox if the host has sufficient free RAM.",
            ],
        ),
        (
            "disk",
            "Disk",
            [
                "Review temporary files, build caches, and unused applications.",
                "Check available free storage across mounted partitions.",
                "Consider increasing virtual disk capacity when appropriate.",
            ],
        ),
    ]

    for key, label, actions in specs:
        val = float(last[key])
        limit = int(limits[key])
        if val >= limit:
            above_count = sum(1 for r in window if float(r[key]) >= limit)
            sustained = len(window) >= 3 and (above_count / len(window)) >= 0.6
            sev = classify_severity(val, limit)
            pattern = "Sustained" if sustained else "Temporary spike"
            avg_win = sum(float(r[key]) for r in window) / len(window)
            reason = (
                f"{label} remained at or above {limit}% for {above_count} of the last {len(window)} samples (window avg {avg_win:.1f}%)."
                if sustained
                else f"{label} crossed the {limit}% threshold on the latest reading (window avg {avg_win:.1f}%)."
            )
            recs.append(
                {
                    "resource": key,
                    "severity": sev,
                    "pattern": pattern,
                    "title": f"{pattern} high {label} utilization",
                    "reason": reason,
                    "observed": f"{val:.1f}% (threshold {limit}%)",
                    "actions": actions,
                }
            )

    # Network activity advisory (sustained high throughput)
    net_samples = [
        r for r in window
        if r.get("net_down_bps") is not None and r.get("net_up_bps") is not None
    ]
    if net_samples:
        cur_down = float(last.get("net_down_bps") or 0.0)
        cur_up = float(last.get("net_up_bps") or 0.0)
        peak_rate = max(cur_down, cur_up)
        high_net = [
            r for r in net_samples
            if max(float(r["net_down_bps"]), float(r["net_up_bps"])) >= HIGH_NETWORK_BPS
        ]
        if peak_rate >= HIGH_NETWORK_BPS or (len(net_samples) >= 3 and len(high_net) / len(net_samples) >= 0.6):
            sustained_net = len(net_samples) >= 3 and len(high_net) / len(net_samples) >= 0.6
            pattern = "Sustained" if sustained_net else "Temporary spike"
            recs.append(
                {
                    "resource": "network",
                    "severity": "warning",
                    "pattern": pattern,
                    "title": f"{pattern} high network activity",
                    "reason": f"Observed transfer rate of {format_speed(peak_rate)} across the active network interface.",
                    "observed": f"Down {format_speed(cur_down)} / Up {format_speed(cur_up)}",
                    "actions": [
                        "Review ongoing file downloads, updates, or large uploads.",
                        "Check background synchronization or cloud backup applications.",
                    ],
                }
            )

    if not recs:
        recs.append(
            {
                "resource": "health",
                "severity": "normal",
                "pattern": "Healthy",
                "title": "All monitored resources are within configured thresholds",
                "reason": (
                    f"CPU ({last['cpu']:.1f}%), RAM ({last['ram']:.1f}%), and Disk ({last['disk']:.1f}%) "
                    "are operating below alert limits."
                ),
                "observed": f"CPU {last['cpu']:.1f}% · RAM {last['ram']:.1f}% · Disk {last['disk']:.1f}%",
                "actions": [
                    "Continue normal monitoring; no resource intervention is currently required.",
                ],
            }
        )

    return recs
