"""One-time installation for an existing ~/VM-Pulse agent on Ubuntu Server."""
import argparse
import getpass
import http.client
import ipaddress
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

SERVICE = "vm-pulse-agent.service"
NETWORKS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def unit_text(host, name, processes):
    if not any(ipaddress.IPv4Address(host) in net for net in NETWORKS):
        raise ValueError("Use the Windows host-only adapter's private IPv4 address.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}", name):
        raise ValueError("Use a short machine name such as Ubuntu-01.")
    flag = " --enable-processes" if processes else ""
    return f"""[Unit]
Description=VM Pulse guest monitoring agent

[Service]
WorkingDirectory=%h/VM-Pulse
EnvironmentFile=%h/.config/vm-pulse/agent.env
ExecStart="%h/VM-Pulse/.venv/bin/python" agent.py --server http://{host}:5050 --name {name}{flag}
Restart=always
RestartSec=15
NoNewPrivileges=yes
UMask=0077
StandardOutput=null
StandardError=journal

[Install]
WantedBy=default.target
"""


def verify_receiver(host, token):
    if not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError("Enter the 32 characters shown in Windows option 3.")
    # Direct host-only connection, without proxies or redirects.
    conn = http.client.HTTPConnection(host, 5050, timeout=6)
    try:
        conn.request("POST", "/api/agent/check", headers={"Authorization": "Bearer " + token})
        if conn.getresponse().status != 204:
            raise ValueError("Pairing failed. Check the receiver and token from option 3.")
    finally:
        conn.close()


def save(path, content):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        tmp.write(content)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def systemctl(*args):
    subprocess.run(["systemctl", "--user", *args], check=True)


def install(home, host, name):
    folder = home / "VM-Pulse"
    if not (folder / "agent.py").is_file():
        raise ValueError("Copy agent.py to ~/VM-Pulse first. See the README for setup.")
    subprocess.run([str(folder / ".venv/bin/python"), "-c", "import psutil"], check=True)
    print(f"Pairing {name} with {host}:5050. Stop any manual Ubuntu agent first.")
    processes = input("Share the Ubuntu process list? [y/N] ").strip().lower() in ("y", "yes")
    unit = unit_text(host, name, processes)
    token = getpass.getpass("Windows option 3 receiver token (hidden): ").strip()
    verify_receiver(host, token)
    print("Enabling boot without login. If sudo asks, enter your Ubuntu password.")
    subprocess.run(["sudo", "loginctl", "enable-linger", str(os.getuid())], check=True)
    save(home / ".config/vm-pulse/agent.env", f"VM_PULSE_TOKEN={token}\n")
    save(home / ".config/systemd/user" / SERVICE, unit)
    systemctl("daemon-reload")
    systemctl("enable", SERVICE)
    systemctl("restart", SERVICE)
    systemctl("is-active", SERVICE)
    print(f"Automatic startup enabled. Check Machines for {name} on Windows.")


def uninstall(home):
    unit = home / ".config/systemd/user" / SERVICE
    if unit.exists():
        systemctl("disable", "--now", SERVICE)
        unit.unlink()
        systemctl("daemon-reload")
    (home / ".config/vm-pulse/agent.env").unlink(missing_ok=True)
    print("Agent service and saved guest token removed. User lingering was left unchanged.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="192.168.56.1")
    parser.add_argument("--name", default="Ubuntu-01")
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args()
    if sys.platform != "linux" or os.getuid() == 0:
        parser.error("Run as your regular Ubuntu user, without sudo.")
    if args.remove:
        uninstall(Path.home())
    else:
        install(Path.home(), args.host, args.name)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, http.client.HTTPException) as exc:
        sys.exit(f"Setup failed: {exc}. Check the Windows launcher and Ubuntu setup, then retry.")
