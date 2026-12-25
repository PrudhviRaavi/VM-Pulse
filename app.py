"""VM Pulse 2.0. Run inside a guest, or receive readings from several guests."""
from __future__ import annotations

import argparse
import ipaddress
import logging
import math
import os
import secrets
import sys
import threading
import time
from urllib.parse import urlparse

from flask import Flask, Response, abort, jsonify, render_template, request

from agent import INTERVAL, NAME, collect
from core.database import DEFAULT_DB_PATH
from core.monitor import APP_VERSION, CoreMonitor, DEFAULTS, STALE, WINDOW

logger = logging.getLogger("vm_pulse.app")

READINGS_MAX_BYTES = 4096
DETAILS_MAX_BYTES = 65536


def _is_finite_num(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def validate(data) -> bool:
    """Validate incoming reading payload while preserving backward compatibility."""
    if not isinstance(data, dict):
        return False
    name = data.get("name")
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return False
    for key in DEFAULTS:
        value = data.get(key)
        if not _is_finite_num(value) or not 0 <= value <= 100:
            return False
    for key in ("ram", "disk"):
        used, total = data.get(key + "_used"), data.get(key + "_total")
        if type(used) is not int or type(total) is not int or not (0 <= used <= total and 0 < total < 2**63):
            return False
    cores = data.get("cores")
    if type(cores) is not int or not 1 <= cores <= 65536:
        return False
    if not all(isinstance(data.get(k), str) and 0 < len(data[k]) <= 64 for k in ("os", "root")):
        return False

    # Optional numeric fields
    if "cores_physical" in data and data["cores_physical"] is not None:
        cp = data["cores_physical"]
        if type(cp) is not int or not 1 <= cp <= 65536:
            return False
    for opt_float in ("cpu_freq_mhz", "net_down_bps", "net_up_bps", "boot_time"):
        if opt_float in data and data[opt_float] is not None:
            v = data[opt_float]
            if not _is_finite_num(v) or v < 0 or v > 1e14:
                return False
    for opt_int in (
        "ram_available",
        "swap_used",
        "swap_total",
        "net_rx_bytes",
        "net_tx_bytes",
        "net_rx_packets",
        "net_tx_packets",
        "net_err_in",
        "net_err_out",
    ):
        if opt_int in data and data[opt_int] is not None:
            v = data[opt_int]
            if type(v) is not int or not (0 <= v < 2**63):
                return False
    for opt_str in ("hostname", "arch", "os_version", "processor", "python_version"):
        if opt_str in data and data[opt_str] is not None:
            v = data[opt_str]
            if not isinstance(v, str) or len(v) > 160:
                return False
    return True


def validate_details(data) -> tuple[str | None, dict | None]:
    """Validate optional agent details payload (interfaces, partitions, opt-in processes)."""
    if not isinstance(data, dict):
        return None, None
    name = data.get("name")
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return None, None

    cleaned: dict = {}
    if "interfaces" in data and isinstance(data["interfaces"], list):
        ifaces = []
        for item in data["interfaces"][:32]:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                continue
            ifaces.append({
                "name": item["name"][:64],
                "is_up": bool(item["is_up"]) if item.get("is_up") is not None else None,
                "speed_mbps": int(item["speed_mbps"]) if type(item.get("speed_mbps")) is int else None,
                "rx_bytes": int(item["rx_bytes"]) if type(item.get("rx_bytes")) is int and item["rx_bytes"] >= 0 else 0,
                "tx_bytes": int(item["tx_bytes"]) if type(item.get("tx_bytes")) is int and item["tx_bytes"] >= 0 else 0,
                "rx_packets": int(item["rx_packets"]) if type(item.get("rx_packets")) is int and item["rx_packets"] >= 0 else 0,
                "tx_packets": int(item["tx_packets"]) if type(item.get("tx_packets")) is int and item["tx_packets"] >= 0 else 0,
                "err_in": int(item["err_in"]) if type(item.get("err_in")) is int and item["err_in"] >= 0 else 0,
                "err_out": int(item["err_out"]) if type(item["err_out"]) is int and item["err_out"] >= 0 else 0,
            })
        cleaned["interfaces"] = ifaces

    if "partitions" in data and isinstance(data["partitions"], list):
        parts = []
        for item in data["partitions"][:24]:
            if not isinstance(item, dict) or not isinstance(item.get("mountpoint"), str):
                continue
            if type(item.get("total")) is not int or type(item.get("used")) is not int:
                continue
            parts.append({
                "device": str(item.get("device", ""))[:64],
                "mountpoint": item["mountpoint"][:64],
                "fstype": str(item.get("fstype", "Unknown"))[:32],
                "total": item["total"],
                "used": item["used"],
                "free": int(item.get("free", max(0, item["total"] - item["used"]))),
                "percent": float(item.get("percent", 0.0)),
            })
        cleaned["partitions"] = parts

    if "processes" in data and isinstance(data["processes"], dict):
        proc_obj = data["processes"]
        proc_list = []
        for p in proc_obj.get("processes", [])[:150]:
            if not isinstance(p, dict) or type(p.get("pid")) is not int:
                continue
            proc_list.append({
                "pid": p["pid"],
                "name": str(p.get("name", ""))[:64],
                "cpu_pct": float(p.get("cpu_pct", 0.0)),
                "mem_pct": float(p.get("mem_pct", 0.0)),
                "mem_mb": float(p.get("mem_mb", 0.0)),
                "status": str(p.get("status", "unknown"))[:24],
                "threads": int(p.get("threads", 0)) if type(p.get("threads")) is int else 0,
            })
        cleaned["processes"] = {
            "collected_at": float(proc_obj.get("collected_at", time.time())),
            "cpu_convention": str(proc_obj.get("cpu_convention", "Normalized 0-100% across logical CPUs"))[:120],
            "total_processes": int(proc_obj.get("total_processes", len(proc_list))),
            "processes": proc_list,
        }

    return name, cleaned


class Monitor(CoreMonitor):
    """Compatibility wrapper binding time_fn to app.time.time for test patching."""

    def __init__(
        self,
        limits=None,
        db_path: str | None = None,
        cli_limits: dict[str, int] | None = None,
        local_mode: bool = False,
    ):
        super().__init__(
            limits=limits,
            db_path=db_path,
            cli_limits=cli_limits,
            local_mode=local_mode,
            time_fn=lambda: time.time(),
            monotonic_fn=lambda: time.monotonic(),
        )


def create_app(monitor: Monitor, token: str | None = None, listen_host: str | None = None):
    app = Flask(__name__)
    # Allow details endpoint up to 64 KB while strictly enforcing 4096 bytes on /api/readings
    app.config["MAX_CONTENT_LENGTH"] = DETAILS_MAX_BYTES
    csrf_secret = secrets.token_hex(16)
    local_admin_hosts = {"127.0.0.1", "::1"}
    if listen_host:
        local_admin_hosts.add(str(listen_host))

    def _check_admin_authorization() -> None:
        """Protect settings and alert mutation routes against remote and CSRF attacks."""
        # Reject cross-origin browser requests
        origin = request.headers.get("Origin")
        if origin:
            parsed = urlparse(origin)
            if parsed.netloc and parsed.netloc != request.host:
                abort(403)
        sec_fetch_site = request.headers.get("Sec-Fetch-Site")
        if sec_fetch_site and sec_fetch_site not in ("same-origin", "same-site", "none"):
            abort(403)

        auth = request.headers.get("Authorization", "")
        if token is not None and auth.startswith("Bearer "):
            if secrets.compare_digest(auth.encode(), ("Bearer " + token).encode()):
                return
            abort(401)

        # Restrict administrative mutations to local dashboard host by default
        remote_ip = request.remote_addr or ""
        if remote_ip and remote_ip not in local_admin_hosts:
            abort(403)

        csrf_hdr = request.headers.get("X-VM-Pulse-CSRF", "")
        if not csrf_hdr or not secrets.compare_digest(csrf_hdr.encode(), csrf_secret.encode()):
            abort(403)

    @app.get("/")
    def dashboard():
        return render_template(
            "index.html",
            receiver=token is not None,
            interval=monitor.settings.get_all()["sampling_interval"],
            app_version=APP_VERSION,
            csrf_token=csrf_secret,
        )

    @app.get("/api/status")
    def status():
        return jsonify(monitor.snapshot()), {"Cache-Control": "no-store"}

    def check_agent_token():
        if token is None:
            abort(404)
        auth = request.headers.get("Authorization", "")
        if not secrets.compare_digest(auth.encode(), ("Bearer " + token).encode()):
            abort(401)

    @app.post("/api/readings")
    def receive():
        if token is None:
            abort(404)
        if request.content_length is not None and request.content_length > READINGS_MAX_BYTES:
            abort(413)
        raw_len = len(request.get_data(cache=True) or b"")
        if raw_len > READINGS_MAX_BYTES:
            abort(413)
        check_agent_token()
        data = request.get_json(silent=True)
        if not validate(data):
            abort(400)
        name = data.pop("name")
        try:
            monitor.record(name, data)
        except OverflowError:
            abort(409)
        return jsonify(accepted=True), 201

    @app.post("/api/agent/check")
    def check_pairing():
        check_agent_token()
        return "", 204

    @app.post("/api/agent/details")
    def receive_details():
        check_agent_token()
        data = request.get_json(silent=True)
        name, cleaned = validate_details(data)
        if not name or cleaned is None:
            abort(400)
        monitor.update_agent_details(name, cleaned)
        return jsonify(accepted=True), 201

    @app.get("/api/history")
    def history():
        name = request.args.get("name", "")
        if not name:
            abort(400)
        minutes = request.args.get("minutes", type=int)
        start = request.args.get("start", type=float)
        end = request.args.get("end", type=float)
        max_points = max(20, min(request.args.get("max_points", default=320, type=int), 600))
        return jsonify(monitor.get_history(name, start_ts=start, end_ts=end, minutes=minutes, max_points=max_points)), {
            "Cache-Control": "no-store"
        }

    @app.get("/api/system")
    def system_info():
        name = request.args.get("name", "")
        if not name:
            abort(400)
        data = monitor.get_system_details(name)
        if data is None:
            abort(404)
        return jsonify(data), {"Cache-Control": "no-store"}

    @app.get("/api/processes")
    def processes():
        name = request.args.get("name", "")
        if not name:
            abort(400)
        data = monitor.get_processes(name)
        q = request.args.get("q", "").strip().lower()
        status_filter = request.args.get("status", "").strip().lower()
        sort_by = request.args.get("sort", "cpu_pct")
        order = request.args.get("order", "desc")
        page = max(1, request.args.get("page", default=1, type=int))
        per_page = max(5, min(request.args.get("per_page", default=20, type=int), 100))

        procs = list(data.get("processes", []))
        top_cpu = sorted(procs, key=lambda r: r["cpu_pct"], reverse=True)[:5]
        top_mem = sorted(procs, key=lambda r: r["mem_pct"], reverse=True)[:5]

        if q:
            procs = [p for p in procs if q in p["name"].lower() or q in str(p["pid"])]
        if status_filter and status_filter != "all":
            procs = [p for p in procs if p["status"].lower() == status_filter]

        sort_map = {
            "cpu_pct": lambda r: r["cpu_pct"],
            "mem_pct": lambda r: r["mem_pct"],
            "mem_mb": lambda r: r["mem_mb"],
            "name": lambda r: r["name"].lower(),
            "pid": lambda r: r["pid"],
            "threads": lambda r: r["threads"],
        }
        key_fn = sort_map.get(sort_by, sort_map["cpu_pct"])
        procs.sort(key=key_fn, reverse=(order != "asc"))

        filtered_total = len(procs)
        total_pages = max(1, (filtered_total + per_page - 1) // per_page)
        page = min(page, total_pages)
        start_idx = (page - 1) * per_page
        paged = procs[start_idx : start_idx + per_page]

        return jsonify(
            {
                **data,
                "processes": paged,
                "filtered_total": filtered_total,
                "page": page,
                "per_page": per_page,
                "total_pages": total_pages,
                "top_cpu": top_cpu,
                "top_mem": top_mem,
            }
        ), {"Cache-Control": "no-store"}

    @app.get("/api/network")
    def network_view():
        name = request.args.get("name", "")
        if not name:
            abort(400)
        minutes = max(1, min(request.args.get("minutes", default=15, type=int), 1440))
        return jsonify(monitor.get_network_view(name, minutes=minutes)), {"Cache-Control": "no-store"}

    @app.get("/api/analytics")
    def analytics_view():
        name = request.args.get("name", "")
        if not name:
            abort(400)
        minutes = max(1, min(request.args.get("minutes", default=60, type=int), 10080))
        start = request.args.get("start", type=float)
        end = request.args.get("end", type=float)
        return jsonify(monitor.get_analytics(name, start_ts=start, end_ts=end, minutes=minutes)), {
            "Cache-Control": "no-store"
        }

    @app.get("/api/compare")
    def compare():
        return jsonify({"machines": monitor.compare_machines()}), {"Cache-Control": "no-store"}

    @app.get("/api/alerts")
    def alerts_list():
        machine = request.args.get("machine") or None
        resource = request.args.get("resource") or None
        severity = request.args.get("severity") or None
        status_filter = request.args.get("status") or None
        snap = monitor.snapshot()
        online_map = {m["name"]: m["online"] for m in snap["machines"]}
        incidents = monitor.alerts.list_incidents(
            machine=machine,
            resource=resource,
            severity=severity,
            status=status_filter,
            online_map=online_map,
            now=snap["now"],
        )
        return jsonify(
            {
                "incidents": incidents,
                "active_count": snap["active_alert_count"],
                "limits": snap["limits"],
            }
        ), {"Cache-Control": "no-store"}

    @app.post("/api/alerts/<int:incident_id>/acknowledge")
    def acknowledge_alert(incident_id: int):
        _check_admin_authorization()
        inc = monitor.alerts.acknowledge(incident_id, monitor._time())
        if inc is None:
            abort(404)
        return jsonify({"acknowledged": True, "incident": inc})

    @app.get("/api/recommendations")
    def recommendations():
        name = request.args.get("name", "")
        if not name:
            abort(400)
        details = monitor.get_system_details(name)
        if details is None:
            return jsonify({"machine": name, "recommendations": []})
        return jsonify({"machine": name, "recommendations": details["recommendations"]}), {
            "Cache-Control": "no-store"
        }

    @app.get("/api/settings")
    def get_settings():
        return jsonify(
            {
                "settings": monitor.settings.get_all(),
                "cli_overrides": monitor.settings.cli_overrides,
                "db": monitor.db.get_db_stats(),
                "app": {
                    "version": APP_VERSION,
                    "mode": "local" if monitor.local_mode else "receiver",
                    "python_version": sys.version.split()[0],
                    "stack": ["Python", "Flask", "psutil", "SQLite", "ReportLab", "Vanilla JS", "SVG"],
                },
            }
        ), {"Cache-Control": "no-store"}

    @app.post("/api/settings")
    def update_settings():
        _check_admin_authorization()
        payload = request.get_json(silent=True)
        updated, errors = monitor.settings.update(payload, now=monitor._time())
        if errors:
            return jsonify({"ok": False, "errors": errors, "settings": updated}), 400
        return jsonify({"ok": True, "settings": updated, "cli_overrides": monitor.settings.cli_overrides})

    @app.post("/api/settings/reset")
    def reset_settings():
        _check_admin_authorization()
        updated = monitor.settings.reset_defaults(now=monitor._time())
        return jsonify({"ok": True, "settings": updated, "cli_overrides": monitor.settings.cli_overrides})

    @app.get("/export.csv")
    def export():
        name = request.args.get("name", "")
        minutes = request.args.get("minutes", type=int)
        start = request.args.get("start", type=float)
        end = request.args.get("end", type=float)
        content = monitor.export(name, start_ts=start, end_ts=end, minutes=minutes)
        if content is None:
            abort(404)
        return Response(
            content,
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{name}-usage.csv"'},
        )

    @app.get("/export.pdf")
    def export_pdf():
        name = request.args.get("name", "")
        if not name:
            abort(400)
        minutes = request.args.get("minutes", default=60, type=int)
        start = request.args.get("start", type=float)
        end = request.args.get("end", type=float)
        for key, value in (("start", start), ("end", end)):
            if key in request.args and (value is None or not math.isfinite(value) or not 0 <= value < 253402300800):
                abort(400, "Invalid report timestamp")
        if start is not None and end is not None and start > end:
            abort(400, "Report start must precede the end")
        pdf_bytes = monitor.export_pdf(name, start_ts=start, end_ts=end, minutes=minutes)
        if pdf_bytes is None:
            abort(404)
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{name}-report.pdf"'},
        )

    return app


def sample_here(monitor: Monitor, name: str) -> None:
    """Single background sampling thread using dynamic interval from settings."""
    import psutil

    psutil.cpu_percent()
    while True:
        interval = max(1, min(60, int(monitor.settings.get_all()["sampling_interval"])))
        time.sleep(interval)
        try:
            reading = collect()
            monitor.record(name, reading)
        except OSError as exc:
            logger.warning("Could not read system counters: %s", exc)
        except Exception as exc:
            logger.error("Unexpected sampler error: %s", exc)


def sample_processes_here(monitor: Monitor) -> None:
    """Single background thread refreshing read-only process cache every ~6s."""
    while True:
        try:
            monitor.refresh_processes()
        except Exception as exc:
            logger.warning("Process scan failed: %s", exc)
        time.sleep(6.0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--name", default="Local machine", help="Label for this computer")
    modes.add_argument("--listen", type=ipaddress.IPv4Address, help="Receive agents on this host-only IPv4")
    parser.add_argument("--port", type=int, default=5050)
    for key, default in DEFAULTS.items():
        parser.add_argument(
            "--" + key,
            default=None,
            type=int,
            help=f"High usage threshold override (default {default}%%)",
        )
    args = parser.parse_args()

    cli_limits: dict[str, int] = {}
    for key in DEFAULTS:
        val = getattr(args, key)
        if val is not None:
            if not 1 <= val <= 100:
                parser.error("Thresholds must be between 1 and 100.")
            cli_limits[key] = val

    if not NAME.fullmatch(args.name):
        parser.error("Use 1-40 characters starting with a letter or digit. Spaces, . - _ allowed.")
    if not 1 <= args.port <= 65535:
        parser.error("Invalid port")

    host = str(args.listen or "127.0.0.1")
    token = None
    if args.listen:
        if args.listen.is_unspecified or not args.listen.is_private or args.listen.is_multicast:
            parser.error("Choose the private IPv4 address of the host-only adapter.")
        token = os.getenv("VM_PULSE_TOKEN") or secrets.token_hex(8)
        print("Receiver token:", token, flush=True)

    monitor = Monitor(
        db_path=DEFAULT_DB_PATH,
        cli_limits=cli_limits,
        local_mode=(args.listen is None),
    )

    if args.listen is None:
        monitor._process_bg_active = True
        threading.Thread(target=sample_here, args=(monitor, args.name), daemon=True).start()
        threading.Thread(target=sample_processes_here, args=(monitor,), daemon=True).start()

    print(f"Open http://{host}:{args.port} in your browser. Press Ctrl+C to stop.", flush=True)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    create_app(monitor, token=token, listen_host=host).run(
        host=host,
        port=args.port,
        debug=False,
        use_reloader=False,
    )


if __name__ == "__main__":
    main()
