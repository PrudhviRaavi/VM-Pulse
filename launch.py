"""Interactive launcher for local monitoring and a Windows + VirtualBox lab."""
from __future__ import annotations

import ipaddress
import logging
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import webbrowser

import psutil
from werkzeug.serving import make_server

from app import DEFAULT_DB_PATH, Monitor, create_app, sample_here, sample_processes_here
from core.lab_token import receiver_token

ROOT = Path(__file__).resolve().parent
PORT = 5050


def local_addresses():
    networks = tuple(ipaddress.ip_network(block) for block in
                     ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
    return {item.address: adapter
            for adapter, items in psutil.net_if_addrs().items() for item in items
            if item.family == socket.AF_INET and
            any(ipaddress.ip_address(item.address) in block for block in networks)}


def choose_host():
    addresses = local_addresses()
    print("Choose the IPv4 address of your VirtualBox host-only adapter.")
    print("Do not select your Wi-Fi or LAN address. Press Enter to cancel.")
    for address, adapter in addresses.items():
        print(f"  {address:16} {adapter}")
    host = input("Host-only IPv4 address: ").strip()
    if not host:
        return None
    if host not in addresses:
        raise ValueError("Address unavailable. Check the host-only adapter in VirtualBox.")
    return host


def run(host, lab, processes=False, *, pair=False):
    # Bind the server before handing a token to the local agent.
    token, show_token = receiver_token(pair) if lab else (None, False)
    monitor = Monitor(db_path=str(ROOT / DEFAULT_DB_PATH), local_mode=not lab)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    server = make_server(host, PORT, create_app(monitor, token=token, listen_host=host), threaded=True)
    url = f"http://{host}:{server.server_port}"
    agent = None
    try:
        if lab:
            if show_token:
                print(f"Receiver token (keep private): {token}", flush=True)
            if pair:
                print("Run python3 ubuntu.py in Ubuntu and enter the token once.")
                print("Next time choose 2. Keep this window open until setup finishes.")
            elif show_token:
                print(f"In the Ubuntu agent folder run:\n.venv/bin/python agent.py --server {url} --name Ubuntu-01")
                print("Enter this token at the hidden prompt. Add --enable-processes for guest processes.")
            elif os.getenv("VM_PULSE_TOKEN"):
                print("Using VM_PULSE_TOKEN instead of any saved pairing.")
            else:
                print("Using saved pairing. Start the Ubuntu VM to connect automatically.")
            args = [sys.executable, "agent.py", "--server", url, "--name", "Windows-01"]
            if processes:
                args.append("--enable-processes")
            agent = subprocess.Popen(args, cwd=ROOT, env={**os.environ, "VM_PULSE_TOKEN": token},
                                     stdout=subprocess.DEVNULL)
        else:
            monitor._process_bg_active = True
            threading.Thread(target=sample_here, args=(monitor, "Windows-01"), daemon=True).start()
            threading.Thread(target=sample_processes_here, args=(monitor,), daemon=True).start()
        print(f"Dashboard at {url}. Press Ctrl+C here to stop.", flush=True)
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        server.serve_forever()
    finally:
        server.server_close()
        if agent is not None and agent.poll() is None:
            agent.terminate()
            agent.wait(timeout=5)


def main():
    print("VM Pulse 2.0\n  1  Windows only\n  2  VirtualBox lab (receiver + Windows agent)")
    print("  3  Pair Ubuntu for automatic startup + start lab (shows saved token)")
    choice = input("Choose 1, 2 or 3, or press Enter to exit: ").strip()
    if choice == "1":
        run("127.0.0.1", False)
    elif choice in ("2", "3"):
        host = choose_host()
        if host:
            opt_in = input("Share the Windows process list with this lab? [y/N] ").strip().lower()
            processes = opt_in in ("y", "yes")
            if choice == "3":
                run(host, True, processes, pair=True)
            else:
                run(host, True, processes)
    elif choice:
        raise ValueError("Choose 1, 2 or 3.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nVM Pulse stopped.")
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
