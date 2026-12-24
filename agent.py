"""Collect readings inside a guest. Only psutil is needed in remote agents."""
import argparse
import getpass
import json
import os
from pathlib import Path
import platform
import re
import socket
import threading
import time
from urllib import request, error

import psutil

INTERVAL = 2
DETAILS_INTERVAL = 6
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,39}")

_NET_PREV = None
_STATIC_META = None
_PROC_CACHE = {}


def _get_static_meta():
    global _STATIC_META
    if _STATIC_META is not None:
        return _STATIC_META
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

    os_name = platform.system() or "Unknown"
    os_rel = platform.release() or ""
    _STATIC_META = {
        "hostname": hostname[:120] if hostname else None,
        "arch": (platform.machine() or "")[:64] or None,
        "os_version": f"{os_name} {os_rel}".strip()[:120] or None,
        "processor": (platform.processor() or "")[:120] or None,
        "cores_physical": phys_cores,
        "boot_time": boot_time,
        "python_version": platform.python_version(),
    }
    return _STATIC_META


def _read_network_counters():
    global _NET_PREV
    try:
        counters = psutil.net_io_counters()
    except (OSError, RuntimeError):
        counters = None
    if counters is None:
        return {}

    now_mono = time.monotonic()
    rx = int(counters.bytes_recv)
    tx = int(counters.bytes_sent)
    down_bps = 0.0
    up_bps = 0.0

    if _NET_PREV is not None:
        prev_t, prev_rx, prev_tx = _NET_PREV
        dt = now_mono - prev_t
        if dt > 0 and rx >= prev_rx and tx >= prev_tx:
            down_bps = round((rx - prev_rx) / dt, 2)
            up_bps = round((tx - prev_tx) / dt, 2)
    _NET_PREV = (now_mono, rx, tx)

    return {
        "net_rx_bytes": rx,
        "net_tx_bytes": tx,
        "net_rx_packets": int(counters.packets_recv),
        "net_tx_packets": int(counters.packets_sent),
        "net_err_in": int(getattr(counters, "errin", 0)),
        "net_err_out": int(getattr(counters, "errout", 0)),
        "net_down_bps": down_bps,
        "net_up_bps": up_bps,
    }


def collect():
    ram = psutil.virtual_memory()
    # Use the system partition, even when the script runs from a shared folder.
    root = Path(os.environ.get("SystemRoot", "/")).anchor or "/"
    disk = psutil.disk_usage(root)
    data = dict(
        cpu=psutil.cpu_percent(),
        cores=psutil.cpu_count() or 1,
        ram=ram.percent,
        ram_used=ram.total - ram.available,
        ram_total=ram.total,
        ram_available=ram.available,
        disk=disk.percent,
        disk_used=disk.used,
        disk_total=disk.total,
        root=root,
        os=platform.system(),
    )
    try:
        freq = psutil.cpu_freq()
        if freq and freq.current:
            data["cpu_freq_mhz"] = round(float(freq.current), 1)
    except (OSError, RuntimeError, AttributeError, NotImplementedError):
        pass
    try:
        swap = psutil.swap_memory()
        data["swap_used"] = int(swap.used)
        data["swap_total"] = int(swap.total)
    except (OSError, RuntimeError):
        pass

    data.update(_read_network_counters())
    for k, v in _get_static_meta().items():
        if v is not None:
            data[k] = v
    return data


def collect_details(include_processes=False):
    """Collect optional partitions, network interfaces, and opt-in process list."""
    interfaces = []
    try:
        io_per_nic = psutil.net_io_counters(pernic=True) or {}
        if_stats = psutil.net_if_stats() or {}
        for nic_name in sorted(io_per_nic.keys())[:24]:
            io = io_per_nic[nic_name]
            st = if_stats.get(nic_name)
            interfaces.append({
                "name": nic_name[:64],
                "is_up": bool(st.isup) if st is not None else None,
                "speed_mbps": int(st.speed) if st is not None and st.speed else None,
                "rx_bytes": int(io.bytes_recv),
                "tx_bytes": int(io.bytes_sent),
                "rx_packets": int(io.packets_recv),
                "tx_packets": int(io.packets_sent),
                "err_in": int(getattr(io, "errin", 0)),
                "err_out": int(getattr(io, "errout", 0)),
            })
    except (OSError, RuntimeError):
        pass

    partitions = []
    try:
        for part in psutil.disk_partitions(all=False)[:16]:
            if os.name == "nt" and ("cdrom" in part.opts.lower() or not part.fstype):
                continue
            try:
                usage = psutil.disk_usage(part.mountpoint)
                partitions.append({
                    "device": part.device[:64],
                    "mountpoint": part.mountpoint[:64],
                    "fstype": (part.fstype or "Unknown")[:32],
                    "total": int(usage.total),
                    "used": int(usage.used),
                    "free": int(usage.free),
                    "percent": round(float(usage.percent), 1),
                })
            except (OSError, PermissionError):
                continue
    except (OSError, RuntimeError):
        pass

    details = {"interfaces": interfaces, "partitions": partitions}

    if include_processes:
        logical_cpus = max(1, psutil.cpu_count(logical=True) or 1)
        procs = []
        seen = set()
        try:
            for proc in psutil.process_iter(
                ["pid", "name", "status", "num_threads", "memory_info", "memory_percent", "create_time"]
            ):
                try:
                    info = proc.info
                    pid = int(info["pid"])
                    if pid == 0:
                        continue
                    ctime = float(info.get("create_time") or 0.0)
                    seen.add(pid)
                    cached = _PROC_CACHE.get(pid)
                    if cached is not None and abs(cached[0] - ctime) < 1e-3:
                        raw_cpu = cached[1].cpu_percent(interval=None)
                    else:
                        proc.cpu_percent(interval=None)
                        _PROC_CACHE[pid] = (ctime, proc)
                        raw_cpu = 0.0
                    mem_info = info.get("memory_info")
                    procs.append({
                        "pid": pid,
                        "name": str(info.get("name") or f"pid-{pid}")[:64],
                        "cpu_pct": min(100.0, max(0.0, round(float(raw_cpu) / logical_cpus, 2))),
                        "mem_pct": min(100.0, max(0.0, round(float(info.get("memory_percent") or 0.0), 2))),
                        "mem_mb": round(mem_info.rss / (1024 * 1024), 2) if mem_info else 0.0,
                        "status": str(info.get("status") or "unknown")[:24],
                        "threads": int(info.get("num_threads") or 0),
                    })
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, KeyError, TypeError, ValueError):
                    continue
        except (OSError, RuntimeError):
            pass

        for old_pid in [p for p in _PROC_CACHE if p not in seen]:
            del _PROC_CACHE[old_pid]

        procs.sort(key=lambda r: (r["cpu_pct"], r["mem_pct"]), reverse=True)
        details["processes"] = {
            "collected_at": time.time(),
            "cpu_convention": "Normalized 0-100% across logical CPUs",
            "total_processes": len(procs),
            "processes": procs[:100],
        }
    return details


def samples(interval=INTERVAL):
    psutil.cpu_percent()  # Discard the first, uninitialized reading.
    _read_network_counters()  # Prime network baseline.
    while True:
        time.sleep(interval)
        try:
            yield collect()
        except OSError as exc:
            print("Could not read system counters:", exc, flush=True)


def _post_json(url, token, body):
    payload = json.dumps(body).encode()
    req = request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    # Send directly to the local lab receiver, even on PCs with a web proxy.
    with request.build_opener(request.ProxyHandler({})).open(req, timeout=4) as response:
        if response.status not in (200, 201):
            raise ValueError("Unexpected response. Check the dashboard address.")


def send(server, token, name, reading):
    _post_json(server.rstrip("/") + "/api/readings", token, dict(name=name, **reading))


def send_details(server, token, name, details):
    _post_json(server.rstrip("/") + "/api/agent/details", token, dict(name=name, **details))


def _details_loop(server, token, name, include_processes):
    """Background loop sending interfaces, partitions, and optional processes without blocking readings."""
    while True:
        try:
            details = collect_details(include_processes=include_processes)
            send_details(server, token, name, details)
        except (OSError, error.URLError, error.HTTPError, ValueError):
            pass
        time.sleep(DETAILS_INTERVAL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True, help="Example http://192.168.56.1:5050")
    parser.add_argument("--name", required=True, help="Unique guest name, e.g. Ubuntu-01")
    parser.add_argument(
        "--enable-processes",
        action="store_true",
        help="Explicitly enable read-only guest process telemetry",
    )
    args = parser.parse_args()
    if not NAME.fullmatch(args.name):
        parser.error("Use 1-40 characters, starting with a letter or digit. Spaces, . - _ allowed.")
    token = os.getenv("VM_PULSE_TOKEN") or getpass.getpass("Receiver token (hidden): ").strip()
    if not token:
        parser.error("Enter the token printed in the host terminal.")

    threading.Thread(
        target=_details_loop,
        args=(args.server, token, args.name, args.enable_processes),
        daemon=True,
    ).start()

    for sample in samples():
        try:
            send(args.server, token, args.name, sample)
            print(
                time.strftime("%H:%M:%S"),
                args.name,
                "sent",
                "CPU {cpu}%  RAM {ram}%  Disk {disk}%".format(**sample),
                flush=True,
            )
        except error.HTTPError as exc:
            if exc.code == 401:
                parser.error("Token rejected. Restart the agent with the current receiver token.")
            if exc.code < 500:
                parser.error(f"Receiver rejected reading ({exc.code}). Check name and receiver.")
            print("Server error. Retrying...", exc, flush=True)
        except (OSError, error.URLError) as exc:
            print("Connection failed. Retrying...", exc, flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nAgent stopped.")
