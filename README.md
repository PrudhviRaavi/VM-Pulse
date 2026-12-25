# VM Pulse — Virtual Machine Resource Monitoring System

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1%2B-000000?logo=flask&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?logo=sqlite&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-Vanilla%20ES6-F7DF1E?logo=javascript&logoColor=black)
![HTML5](https://img.shields.io/badge/HTML5-Semantic-E34F26?logo=html5&logoColor=white)
![CSS3](https://img.shields.io/badge/CSS3-Design%20Tokens-1572B6?logo=css3&logoColor=white)
![VirtualBox](https://img.shields.io/badge/Oracle%20VirtualBox-Ubuntu%20Guest%20Tested-183A61?logo=virtualbox&logoColor=white)

**Version:** `2.0.0`

## Project Overview

VM Pulse is a lightweight, offline-capable **Virtual Machine Resource Monitoring System** built for Virtualization and Cloud Computing coursework and local lab environments. It collects real operating-system telemetry using `psutil`, stores historical readings in SQLite, tracks threshold alert incidents, generates rule-based recommendations, and exports CSV and A4 PDF reports through a clean multi-page web dashboard.

## Problem Statement

Students and lab administrators running multiple VirtualBox virtual machines on modest hardware (such as an 8 GB RAM laptop) need a unified, low-overhead monitoring console to observe guest CPU, memory, disk, network, and process behavior, inspect historical utilization across restarts, and generate diagnostic reports without heavy enterprise agents or external cloud dependencies.

## Objectives

1. Collect real, non-simulated OS telemetry (CPU, RAM, Disk, Network I/O, Read-Only Processes, System Specifications) via `psutil`.
2. Support both **Local Monitoring** and **Multi-VM Receiver Mode** using token-authenticated HTTP over trusted private VirtualBox host-only networks.
3. Persist telemetry readings, alert incidents, and configuration in **SQLite** with automatic retention pruning and peak-preserving downsampling.
4. Provide rule-based resource recommendations, incident lifecycle management, and downloadable **CSV** and **A4 PDF** reports.
5. Keep resource overhead low and require zero internet connectivity after initial package installation.

## Key Features

- **8-Page Responsive Dashboard**: `Overview`, `Machines`, `Resource Analytics`, `Processes`, `Network`, `Alerts`, `Reports`, and `Settings` with collapsible desktop sidebar, mobile drawer, and Light / Dark / System themes.
- **Custom Machine Selector**: Accessible dropdown with live status dots, OS metadata, keyboard navigation, and automatic search when more than 5 machines are connected.
- **Interactive SVG Charts**: Live and historical CPU, RAM, and Disk charts (`1m` to `24h` and custom ranges) with hover crosshairs, series toggles, persistent threshold reference toggle, pause/resume, and fullscreen mode.
- **Real-Time Network Monitoring**: Download and upload speeds (`B/s`–`GB/s`) calculated via monotonic elapsed time with counter-reset protection, clearly separating period transfers from cumulative OS counters.
- **Read-Only Process Monitor**: Cached background scanning normalized `0–100%` across logical CPUs, with search, status filtering, sorting, pagination, and opt-in guest process reporting (`--enable-processes`).
- **SQLite Persistence & Analytics**: Thread-safe WAL-mode database (`data/vm_pulse.db`, auto-initialized on startup) with 7-day configurable retention, peak-preserving downsampling, and timestamp-weighted analytics excluding offline gaps.
- **Alert Incident Lifecycle**: `Normal`, `Warning`, `Critical`, and `Offline` severities, duplicate incident prevention, automatic resolution, separate offline tracking, and non-resolving acknowledgement.
- **CSV & A4 PDF Reports**: Backward-compatible CSV export and ReportLab A4 PDF reports with specification tables, summary statistics, vector charts, alerts, and rule-based recommendations.

## System Architecture

VM Pulse follows an agent-based monitoring architecture. A lightweight Python agent runs inside the Ubuntu virtual machine and collects resource utilization metrics using `psutil`. These readings are transmitted to a centralized Flask receiver running on the Windows host through a VirtualBox host-only network.

The receiver processes incoming readings, evaluates resource thresholds, stores historical monitoring data in SQLite and provides real-time visualization through the web dashboard.

```mermaid
flowchart TD
    A["Windows Laptop"] --> B["Oracle VirtualBox"]
    B --> C["Ubuntu Virtual Machine"]
    C --> D["Python Monitoring Agent"]
    D -->|Host-only network| E["Flask Receiver on Windows"]
    E --> F["SQLite Database"]
    E --> G["VM Pulse Dashboard"]
    G --> H["Live Monitoring"]
    G --> I["Alerts and Analytics"]
    G --> J["PDF and CSV Reports"]
```

### Architecture Components

| Component | Responsibility |
|---|---|
| Windows Laptop | Hosts the virtualization environment and monitoring receiver |
| Oracle VirtualBox | Creates and manages virtual machines |
| Ubuntu Virtual Machine | Provides the isolated guest operating system |
| Python Monitoring Agent | Collects real-time resource utilization metrics |
| Host-only Network | Enables communication between the guest and host |
| Flask Receiver | Receives, validates and processes monitoring data |
| SQLite Database | Stores historical readings, settings and alert incidents |
| VM Pulse Dashboard | Displays real-time and historical monitoring information |

### Monitoring Modes

#### Local Monitoring

VM Pulse collects resource utilization metrics directly from the machine running the Flask application.

#### Multi-VM Monitoring

Independent monitoring agents run inside virtual machines and transmit their readings to a centralized receiver using token-authenticated HTTP requests over a trusted private network.

> **[Verified in VirtualBox](#virtualbox-lab-results)** · An Ubuntu Server guest sent live readings to a Windows 11 receiver over a host-only network. A second agent on Windows let us compare the host and guest on the same dashboard.

## Application Modules

| Module | Purpose |
| --- | --- |
| [app.py](app.py) | Flask server, CLI parser, request validation, CSRF/token security, API routes |
| [agent.py](agent.py) | Lightweight standalone guest agent (`psutil` as sole third-party dependency) |
| [core/monitor.py](core/monitor.py) | Central `CoreMonitor` coordinating in-memory cache and SQLite storage |
| [core/database.py](core/database.py) | Thread-safe WAL-mode SQLite schema, retention pruning, downsampled queries |
| [core/network.py](core/network.py) | Monotonic-time delta speed calculation, counter-reset handling, unit formatting |
| [core/system_info.py](core/system_info.py) | Static hardware metadata, partitions, interfaces, non-blocking `ProcessSampler` |
| [core/alerts.py](core/alerts.py) | Incident lifecycle, severity classification, deduplication, acknowledgement |
| [core/analytics.py](core/analytics.py) | Timestamp-weighted statistics excluding offline periods |
| [core/recommendations.py](core/recommendations.py) | Rule-based spike vs. sustained resource recommendations |
| [core/reports.py](core/reports.py) | CSV exporter and ReportLab A4 PDF report generator |
| [core/settings.py](core/settings.py) | Validated SQLite settings with CLI override precedence |

## Technology Stack

| Layer | Technology |
| --- | --- |
| Backend | Python 3.10+, Flask 3.1+ |
| Telemetry | `psutil` 6.0–7.x |
| Persistence | Python built-in `sqlite3` (WAL mode) |
| Reporting | ReportLab 4+ (PDF), Python `csv` (CSV) |
| Frontend | HTML5, CSS3 (CSS Variables), Vanilla JavaScript, SVG |
| Testing | Python `unittest` |

## Project Structure

```text
VM-Pulse/
├── app.py
├── agent.py
├── launch.py
├── ubuntu.py
├── Start VM Pulse.cmd
├── requirements.txt
├── README.md
├── .gitignore
├── test_monitor.py
├── core/
│   ├── __init__.py
│   ├── alerts.py
│   ├── analytics.py
│   ├── database.py
│   ├── lab_token.py
│   ├── monitor.py
│   ├── network.py
│   ├── recommendations.py
│   ├── reports.py
│   ├── settings.py
│   └── system_info.py
├── templates/
│   └── index.html
├── static/
│   ├── css/
│   │   ├── responsive.css
│   │   ├── style.css
│   │   └── themes.css
│   └── js/
│       ├── alerts.js
│       ├── analytics.js
│       ├── app.js
│       ├── charts.js
│       ├── machines.js
│       ├── network.js
│       ├── overview.js
│       ├── processes.js
│       ├── reports.js
│       ├── settings.js
│       └── state.js
└── tests/
    ├── __init__.py
    ├── test_boot_reports.py
    ├── test_features.py
    └── test_lab.py
```

## Quick start on Windows

Extract the project to a writable folder. Double-click **Start VM Pulse.cmd**. On first use it creates a local virtual environment and installs dependencies if needed. This requires Python 3.10 or newer with the Windows `py` launcher and internet access for package installation.

- Choose **1** for Windows monitoring on localhost. The dashboard opens in the default browser.
- Choose **2** to run the receiver and Windows agent together. Enter the IPv4 address of the VirtualBox host-only adapter, then choose whether to share the Windows process list. Verify the adapter in `ipconfig` first. Other private interfaces can also appear in the list.
- Choose **3** once to pair an Ubuntu guest for automatic startup. After pairing, use **2** each time you start the lab. For temporary sessions you can still [run the agent manually](#3-start-the-ubuntu-agent).

Keep the launcher open while monitoring. **Ctrl+C** stops the receiver and its Windows agent.

### Start the Ubuntu agent automatically

This setup assumes the guest already has `~/VM-Pulse/agent.py` and `~/VM-Pulse/.venv/bin/python` with `psutil` installed. Use the [manual setup](#3-start-the-ubuntu-agent) first if needed. Only use a trusted VirtualBox host-only network. The receiver uses HTTP.

1. Stop any manual Ubuntu agent and the old Windows launcher with **Ctrl+C** in each terminal.
2. Open **Start VM Pulse.cmd** on Windows. Choose **3**, enter the host-only address (for example `192.168.56.1`) and choose whether to share Windows processes. Keep the displayed receiver token private.
3. Copy [ubuntu.py](ubuntu.py) into the guest's `~/VM-Pulse` folder. With SSH available, run this from the Windows project folder, substituting the guest login and address.

   ```powershell
   scp .\ubuntu.py username@192.168.56.101:~/VM-Pulse/
   ```

   Without SSH, download directly inside Ubuntu.

   ```bash
   cd ~/VM-Pulse
   wget -O ubuntu.py https://raw.githubusercontent.com/PrudhviRaavi/VM-Pulse/main/ubuntu.py
   ```

4. On Ubuntu, run the installer once as the regular guest user.

   ```bash
   cd ~/VM-Pulse
   python3 ubuntu.py
   ```

   Defaults are `--host 192.168.56.1 --name Ubuntu-01`. Add these options with your own values if needed. Choose whether to share the Ubuntu process list. Type the receiver token at the hidden prompt. If sudo asks for a password, enter the Ubuntu login password. The installer verifies the token before saving it. Rerun setup to change the address, token or process preference.

5. Check **Machines** for fresh Ubuntu readings. On subsequent runs choose **2** on Windows and start the VM in either order. The agent starts at guest boot, runs without a login and retries while the receiver is down. The launcher leaves starting the VM itself to you. Do not start a duplicate manual agent.

The user service uses `loginctl enable-linger`, so this account's user services can run at boot and after logout. Useful Ubuntu commands include

```bash
systemctl --user status vm-pulse-agent
systemctl --user stop vm-pulse-agent
systemctl --user start vm-pulse-agent
python3 ~/VM-Pulse/ubuntu.py --remove
```

Removal disables the service and deletes the guest token. It leaves other user services alone. If no other services need lingering and it was previously off, you can undo it with `sudo loginctl disable-linger "$USER"`.

The launcher stores the paired token under `%LOCALAPPDATA%\VM-Pulse\receiver.dpapi` using Windows user-scoped DPAPI. Ubuntu saves it outside the repository in `~/.config/vm-pulse/agent.env` with mode `0600`. Option **3** displays the existing token again. To rotate it, stop the launcher, remove the Windows token file and repeat pairing for every guest. An explicit `VM_PULSE_TOKEN` takes precedence in option **2** and must be unset for option **3**. The manual `app.py --listen` command has its own token handling.

## Installation and Setup

### Windows (PowerShell)

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Ubuntu / Debian

```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## Running the Application

### Local Monitoring

Windows:
```powershell
.\.venv\Scripts\python.exe app.py --name Windows-01
```

Ubuntu:
```bash
.venv/bin/python app.py --name Ubuntu-01
```

Open `http://127.0.0.1:5050` in your browser. The `data/vm_pulse.db` database is created automatically on first startup.

Optional threshold override flags:
```powershell
.\.venv\Scripts\python.exe app.py --name Windows-01 --cpu 75 --ram 80 --disk 90
```

## Multi-VM Monitoring

The example below uses one Windows host and one Ubuntu guest. Replace `192.168.56.1` throughout with the **Windows host-only adapter's IPv4 address**. Each agent needs a unique machine name.

### 1. Configure VirtualBox

In **File > Tools > Network**, create or select a host-only network with DHCP enabled. On the Ubuntu VM, set **Adapter 1** to **NAT** for package downloads and **Adapter 2** to **Host-only Adapter** for monitoring. Check the host-only address with `ipconfig` on Windows and the guest address with `ip -br -4 addr` on Ubuntu.

### 2. Start the Windows receiver

From the project directory in PowerShell, run the receiver and leave this terminal open.

```powershell
.\.venv\Scripts\python.exe app.py --listen 192.168.56.1
```

Use the receiver token printed at startup or the value you configured in `VM_PULSE_TOKEN`. Enter it privately at each agent's hidden prompt. Keep tokens out of commands, screenshots and commits.

### 3. Start the Ubuntu agent

Copy [agent.py](agent.py) to the guest using SCP or a shared folder. The guest needs only Python, virtual environment support and `psutil`. In the directory containing `agent.py`, run the first two commands once, then start the agent.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install "psutil>=6,<8"
.venv/bin/python agent.py --server http://192.168.56.1:5050 --name Ubuntu-01 --enable-processes
```

### 4. Include the Windows host in the comparison

Open a second PowerShell window in the project directory. The receiver collects incoming readings, so run a separate agent for the host's own metrics.

```powershell
.\.venv\Scripts\python.exe agent.py --server http://192.168.56.1:5050 --name Windows-01 --enable-processes
```

Process reporting is optional. Omit `--enable-processes` on either agent to keep its process list private.

### 5. Check the dashboard

Open `http://192.168.56.1:5050` on Windows and select **Machines**. Look for two machines online and advancing **Last Sample** times for both. A machine marked **High** is still reporting but has crossed a resource threshold.

## Database Architecture

VM Pulse initializes `data/vm_pulse.db` automatically using SQLite in WAL mode:
- **`machines`**: Stores machine names and slowly changing hardware/OS specifications (writes occur only when the metadata hash changes).
- **`readings`**: Stores timestamped UTC readings (`cpu`, `ram`, `disk`, byte counters, network rates, `alert_state`), indexed on `(machine_name, ts)` and `(ts)`.
- **`alert_incidents`**: Tracks incident lifecycle (`status`, `severity`, `start_ts`, `end_ts`, `peak_value`, `acknowledged`).
- **`settings`**: Stores validated UI and monitoring configuration.

Expired readings and resolved alerts older than the configured retention period (default **7 days**) are purged automatically.

## Alert Management

Default inclusive thresholds (`reading >= threshold`) are **CPU: 80%**, **RAM: 85%**, **Disk: 90%**:
- **Normal**: Below threshold.
- **Warning**: At or above threshold, below critical cutoff.
- **Critical**: At or above `min(98, limit + 10)` (or `min(99, limit + 5)` when `limit >= 90`).
- **Offline**: No reading received within `10` seconds (`STALE`).

Active alerts deduplicate consecutive high readings into a single incident, resolve automatically when readings return below threshold, and separate offline periods from normal resolution. Acknowledging an alert records operator review without prematurely resolving the incident.

### PDF alert dates

The PDF lists the latest 12 incidents that **started** on the selected machine during the report period, including both endpoints. Timestamps in the PDF are UTC. Older incidents stay on the Alerts page, even when they continued into the report window. Export a new PDF to see the updated filtering.

## Testing

Run the automated test suite from the project folder.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

The suite covers monitoring, chart gaps, network totals, PDF alert periods, launcher pairing and guest service setup. The service installation test uses mocks and runs on POSIX systems. Run it separately from the live VirtualBox checks below.

### VirtualBox lab results

On 24 December 2026, a Windows 11 host ran the Flask receiver and the `Windows-01` agent. The `Ubuntu-01` agent ran inside Ubuntu Server 24.04.5 LTS with 2 virtual CPUs, 2 GiB of memory and a 15 GB virtual disk.

| Check | Observed result |
| --- | --- |
| Live monitoring | The dashboard showed two machines online with separate CPU, memory, disk and network readings. |
| Memory warning | Windows reached 85.8% RAM usage, above the 85% threshold. Ubuntu remained healthy at 17.6% RAM usage. |
| Agent interruption | After the Ubuntu agent stopped, the receiver marked Ubuntu offline in about 10 seconds and showed its live metrics as unavailable. Windows kept reporting. |
| Recovery | Restarting the agent with the same name restored `Ubuntu-01` and resolved the connectivity incident. The dashboard returned to two online machines. |
| Reporting | The Ubuntu CSV contained 265 readings. A separate PDF export included 266 samples and the resolved incident. |

For a guest service, stop and start it with the systemctl commands above to repeat the connectivity check. For a manual agent, press **Ctrl+C** in the Ubuntu agent terminal only. Keep the VM, receiver and Windows agent running. Wait for **Offline**, then rerun the Ubuntu agent command and check **Machines** and **Alerts**.

## Technical Limitations

- **Network isolation.** The Flask receiver uses plain HTTP. Bind it only to a trusted, isolated host-only network.
- **Read-only monitoring.** VM Pulse cannot terminate processes, control VM power or change resource allocations.
- **Test coverage.** The lab covered one Windows host and one Ubuntu guest. Multiple simultaneous guest VMs remain untested.
- **Report interpretation.** The dashboard and PDF break lines when consecutive readings are at least 10 seconds apart. A gap alone cannot distinguish a stopped agent from an intentionally slow sampling interval. Check the timestamps and connectivity incidents. Independently generated exports can contain different sample counts while monitoring continues.

## Author

**Raavi Prudhvi Krishna**

B.Tech — Computer Science and Engineering
(Artificial Intelligence and Data Science)

Hindustan Institute of Technology and Science, Chennai

[GitHub](https://github.com/PrudhviRaavi)
