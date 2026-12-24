# VM Pulse — Virtual Machine Resource Monitoring System

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1%2B-000000?logo=flask&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?logo=sqlite&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-Vanilla%20ES6-F7DF1E?logo=javascript&logoColor=black)
![HTML5](https://img.shields.io/badge/HTML5-Semantic-E34F26?logo=html5&logoColor=white)
![CSS3](https://img.shields.io/badge/CSS3-Design%20Tokens-1572B6?logo=css3&logoColor=white)
![VirtualBox](https://img.shields.io/badge/Oracle%20VirtualBox-Host--Only%20Ready-183A61?logo=virtualbox&logoColor=white)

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

> **Deployment Note:** The architecture diagram above represents the intended Oracle VirtualBox deployment architecture. Local Windows monitoring and simulated local agent communication have been tested; real VirtualBox guest integration is currently pending verification.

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
├── requirements.txt
├── README.md
├── .gitignore
├── test_monitor.py
├── core/
│   ├── __init__.py
│   ├── alerts.py
│   ├── analytics.py
│   ├── database.py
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
    └── test_features.py
```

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

1. In Oracle VirtualBox (**File > Tools > Network**), create or select a Host-Only Network (for example `192.168.56.1/24`) with DHCP enabled.
2. On each guest VM, keep **Adapter 1** on NAT (for initial package installation) and set **Adapter 2** to **Host-only Adapter** attached to the same host-only network.
3. Start the receiver on the host bound to the host-only IPv4 address:
   ```powershell
   .\.venv\Scripts\python.exe app.py --listen 192.168.56.1
   ```
   Copy the **Receiver token** printed in the host terminal (or set `VM_PULSE_TOKEN`).
4. Inside each guest VM, install `psutil` and start `agent.py`:
   ```bash
   python3 -m venv .venv
   .venv/bin/python -m pip install "psutil>=6,<8"
   .venv/bin/python agent.py --server http://192.168.56.1:5050 --name Ubuntu-01
   ```
   Pass `--enable-processes` on the agent if you want the receiver to display read-only guest processes.
5. Open `http://192.168.56.1:5050` on the host browser.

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

## Testing

Run the automated test suite (`test_monitor.py` and `tests/test_features.py`):

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

Verified result: **20 / 20 tests passing** using temporary databases and mocked/local `psutil` counters without modifying `data/vm_pulse.db`.

## Technical Limitations

- **Trusted Private Networks Only**: Flask's built-in server uses plain HTTP; bind `--listen` exclusively to an isolated VirtualBox host-only IPv4 address rather than public interfaces.
- **Read-Only Telemetry**: Process termination, VM lifecycle actions, and automatic VM resource modifications are intentionally excluded.
- **Pending Live VirtualBox Lab Verification**: Local Windows monitoring, simulated local agent communication, and isolated headless browser UI checks have been verified; multi-VM telemetry with real Oracle VirtualBox guest VMs remains to be verified in the lab environment.

## Author

**Raavi Prudhvi Krishna**

B.Tech — Computer Science and Engineering
(Artificial Intelligence and Data Science)

Hindustan Institute of Technology and Science, Chennai

[GitHub](https://github.com/PrudhviRaavi)
