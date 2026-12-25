# VM Pulse — Virtual Machine Resource Monitoring System

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1%2B-000000?logo=flask&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?logo=sqlite&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-Vanilla%20ES6-F7DF1E?logo=javascript&logoColor=black)
![HTML5](https://img.shields.io/badge/HTML5-Semantic-E34F26?logo=html5&logoColor=white)
![CSS3](https://img.shields.io/badge/CSS3-Design%20Tokens-1572B6?logo=css3&logoColor=white)
![VirtualBox](https://img.shields.io/badge/Oracle%20VirtualBox-Host%20%26%20Ubuntu%20Tested-183A61?logo=virtualbox&logoColor=white)

> **Version:** `2.0.0` · A lightweight, offline-capable host and virtual machine telemetry platform powered by Python, `psutil`, SQLite, ReportLab, and Vanilla ES6 + SVG.

---

## Project Overview

**VM Pulse** (**Virtual Machine Resource Monitoring System**) is an individual B.Tech Virtualization and Cloud Computing project built to monitor host machines and virtual machine guests without external cloud services, Docker containers, heavy frontend frameworks, or internet dependency after setup.

Real operating-system telemetry is collected via `psutil` every `2` seconds (`DEFAULT_INTERVAL`), transmitted over an isolated VirtualBox host-only network using Bearer-token HTTP requests (or sampled directly in local standalone mode), persisted in a thread-safe WAL-mode SQLite database (`data/vm_pulse.db`), and surfaced across an eight-page web dashboard featuring peak-preserving interactive charts, incident tracking, rule-based resource recommendations, and downloadable CSV and A4 PDF reports.

---

## Problem Statement

Students, developers, and lab administrators running virtual machines on modest hardware (such as an 8 GB RAM, 8-logical-CPU laptop) need a unified, low-overhead way to monitor both the host and guest operating systems simultaneously—tracking CPU spikes, memory pressure, disk capacity, network throughput, and connectivity dropouts across restarts—without deploying heavyweight monitoring stacks or exposing telemetry to external servers.

---

## Project Objectives

1. **Collect Real System Telemetry**: Measure live CPU, RAM, Disk, Network I/O, optional read-only Processes, and hardware metadata directly from `psutil` with zero simulated production data.
2. **Support Standalone & Multi-VM Topologies**: Run seamlessly on a single machine (`--name`) or as a centralized receiver (`--listen`) collecting authenticated telemetry from Windows hosts and VirtualBox Ubuntu guests.
3. **Persist & Downsample Accurately**: Store historical telemetry, alert incidents, and settings in SQLite with automatic retention pruning, outage segmentation, and peak-preserving downsampling.
4. **Surface Actionable Diagnostics**: Provide deduplicated Warning/Critical/Offline alert incidents, rule-based spike-vs-sustained recommendations, and exportable CSV and vector A4 PDF reports.
5. **Operate Reliably After Reboot**: Persist receiver tokens securely (`DPAPI` on Windows, `0600` config on Linux), start the Ubuntu guest agent at boot via `systemd --user` lingering, and recover automatically when the host receiver restarts.

---

## Key Features

- **Eight-Page Web Dashboard**: `Overview`, `Machines`, `Resource Analytics`, `Processes`, `Network`, `Alerts`, `Reports`, and `Settings` with a collapsible desktop sidebar, mobile drawer, and instant Light / Dark / System themes.
- **Custom Machine Selector**: Accessible top-bar dropdown showing live online/offline indicators, operating system labels, keyboard navigation, and automatic search filtering when more than 5 machines are connected.
- **Peak-Preserving SVG Telemetry Charts**: Live and historical CPU, RAM, and Disk visualizations (`1m` to `24h` plus custom ranges) featuring `Cur / Min / Avg / Max` summary strips, exact peak timestamps, min–max spike envelopes, toggleable Warning (`W`) and Critical (`C`) threshold lines, crosshairs, pause/resume, and fullscreen view.
- **Multi-VM Comparison & System Inventory**: Side-by-side comparison across up to `32` monitored machines (`MAX_MACHINES`) alongside hardware metadata and mounted partition breakdowns.
- **Real-Time Network Monitoring**: Monotonic-time throughput calculation (`B/s` to `GB/s`) with counter-reset protection, period transfer totals separated from cumulative OS counters, and per-interface link/packet/error tables.
- **Read-Only Process Inspection**: Cached ~6-second background process scans normalized `0–100%` across logical CPUs, with search, status filtering, sorting, pagination, and explicit opt-in (`--enable-processes`) for remote guests.
- **Incident Lifecycle & Recommendations**: Deduplicated incidents (`Normal`, `Warning`, `Critical`, `Offline`), automatic resolution, non-resolving operator acknowledgement, and rule-based recommendations distinguishing brief spikes from sustained load.
- **CSV & Vector A4 PDF Export**: Backward-compatible CSV export and ReportLab A4 PDF reports containing machine specifications, utilization statistics, 2×2 vector telemetry graphs, alert summaries, and recommendations.

---

## Dashboard Screenshots

Screenshots below are actual captures taken from a live dual-machine VirtualBox lab (`Windows-01` host + `Ubuntu-01` VirtualBox guest). Additional feature-specific screenshots appear inline in their corresponding sections below.

### Overview Dashboard (Light & Dark Themes)

![Overview dashboard in light mode monitoring Windows-01](docs/screenshots/01-overview-windows-light.png)
*Overview page in Light Mode monitoring `Windows-01` in Multi-VM receiver mode: compact warning banner (`89.4% > 85%`), balanced 8-column Machine Summary strip, 4 KPI cards, and 1-minute Live Resource History chart with peak markers and W/C thresholds.*

![Overview dashboard in dark mode monitoring Ubuntu-01 with custom machine selector open](docs/screenshots/02-overview-ubuntu-dark.png)
*Overview page in Dark Mode switched to `Ubuntu-01` (`Linux 6.8.0-163-generic`), showing the custom machine selector dropdown with live status dots alongside `Ubuntu-01` peak badges (`Disk 52.0%`, `RAM 17.1%`, `CPU 9.2%`).*

### Overview Operational Widgets & Connected Machines

![Overview bottom widgets showing Top 5 Processes, Active Alerts, Resource Recommendations, and Connected Machines](docs/screenshots/03-overview-widgets-recommendations.png)
*Overview operational widgets: Top 5 resource consumers (including `VirtualBoxVM.exe`), active alert summary, sustained RAM rule-based recommendation, and live status cards for `Ubuntu-01` and `Windows-01`.*

---

## System Architecture

VM Pulse uses an agent-based pull/push architecture tailored for isolated VirtualBox labs. Lightweight Python agents (`agent.py`) sample host and guest metrics with `psutil` and transmit JSON telemetry over a VirtualBox host-only network to a centralized Flask receiver (`app.py --listen`). The receiver authenticates every request with a Bearer token, validates bounded payloads, updates an in-memory live cache, persists telemetry and incident state to SQLite (`data/vm_pulse.db`), and serves the eight-page web dashboard.

```mermaid
flowchart TD
    Host["Windows 11 Host Laptop"] --> VBox["Oracle VirtualBox Hypervisor"]
    VBox --> Ubuntu["Ubuntu Server Guest VM"]
    Host --> WinAgent["Windows Monitoring Agent (agent.py + psutil)"]
    Ubuntu --> UbuAgent["Ubuntu Systemd Agent (agent.py + psutil)"]
    WinAgent -->|"Bearer Token HTTP (/api/readings & /api/agent/details)"| Receiver["Flask Receiver (app.py --listen)"]
    UbuAgent -->|"Host-Only Network 192.168.56.x"| Receiver
    Receiver --> DB["SQLite WAL Database (data/vm_pulse.db)"]
    Receiver --> Alerts["Alert Incident Manager & Recommendations"]
    Receiver --> Dashboard["VM Pulse Web Dashboard (8 Pages)"]
    Dashboard --> LiveUI["Live Monitoring & Processes"]
    Dashboard --> AnalyticsUI["Analytics & Peak Charts"]
    Dashboard --> ReportsUI["CSV & A4 PDF Export"]
```

### Architecture Components

| Component | Responsibility |
| --- | --- |
| Windows Host Laptop | Runs VirtualBox, hosts the Flask receiver, and optionally runs `Windows-01` telemetry collection |
| Oracle VirtualBox | Provides isolated virtualization and the host-only virtual network interface (`192.168.56.x`) |
| Ubuntu Server Guest VM | Isolated Linux guest executing `agent.py` continuously under user `systemd` |
| Python Agents (`agent.py`) | Collect CPU, RAM, Disk, Network, static metadata, interfaces, partitions, and opt-in process metrics via `psutil` |
| Flask Receiver (`app.py`) | Enforces Bearer auth, validates 4 KB `/api/readings` and 64 KB `/api/agent/details` payloads, protects local admin routes with CSRF/origin checks |
| SQLite Database (`core/database.py`) | Stores machine specs, readings, incidents, and settings in WAL mode with peak-preserving downsampling |
| Alert & Analytics Engines (`core/alerts.py`, `core/analytics.py`) | Tracks deduplicated incidents, computes timestamp-weighted stats excluding gaps, and generates rule-based advice |
| VM Pulse Dashboard (`templates/`, `static/`) | Renders responsive SVG charts, live tables, themes, and download triggers with vanilla ES6 |

### Monitoring Modes

- **Local Monitoring (`app.py --name <label>`)**: Runs two background threads inside the Flask process (`sample_here` and `sample_processes_here`) to sample and display only the local computer on `127.0.0.1:5050` with receiver ingestion routes disabled (`404`).
- **Multi-VM Receiver Mode (`app.py --listen <host-only-ip>`)**: Listens on the private host-only adapter, rejects non-private/unspecified/multicast addresses, accepts token-authenticated agent pushes from up to `32` machines, and isolates host telemetry from guest telemetry.

---

## VirtualBox Integration

VM Pulse pairs a dual-NIC VirtualBox VM configuration so the guest retains internet access during setup while sending monitoring traffic exclusively across the host-only network:

- **Adapter 1 — NAT**: Used inside Ubuntu Server for OS updates, `pip install psutil`, and cloning or downloading `ubuntu.py` / `agent.py`.
- **Adapter 2 — Host-only Adapter**: Connects the guest directly to the Windows host on a private subnet (for example `192.168.56.1` on Windows (`ipconfig`) and `192.168.56.101` on Ubuntu (`ip -br -4 addr`)).

Because host-only traffic never leaves the local VirtualBox virtual switch, telemetry stays inside the isolated lab network.

---

## Automatic Startup and Reconnection Workflow

First-time pairing (`launch.py` option `3` + `ubuntu.py`) establishes a durable token and a boot-persistent Linux user service so neither machine needs manual token entry or SSH session babysitting on future runs.

```mermaid
sequenceDiagram
    participant User as Operator
    participant Win as Windows Launcher (launch.py)
    participant DPAPI as Windows DPAPI / Linux Env
    participant Rx as Flask Receiver (app.py --listen)
    participant Ubu as Ubuntu Guest (ubuntu.py + systemd)

    rect rgb(235, 248, 246)
        Note over User,Ubu: First-Time Pairing (Launcher Option 3)
        User->>Win: Choose Option 3 (Pair Ubuntu)
        Win->>DPAPI: receiver_token(pair=True) -> protect in receiver.dpapi
        Win->>Rx: Start receiver & display token once
        User->>Ubu: Run python3 ubuntu.py & enter hidden token
        Ubu->>Rx: POST /api/agent/check (Bearer token)
        Rx-->>Ubu: HTTP 204 No Content (token verified)
        Ubu->>DPAPI: Write ~/.config/vm-pulse/agent.env (0600)
        Ubu->>Ubu: sudo loginctl enable-linger & enable vm-pulse-agent.service
    end

    rect rgb(238, 242, 255)
        Note over User,Ubu: Normal Lab Boot & Auto-Reconnection (Launcher Option 2)
        Ubu->>Ubu: Ubuntu boots -> systemd starts agent.py (even without login)
        Ubu->>Rx: POST /api/readings (retries every 2s if receiver offline)
        User->>Win: Choose Option 2 (reuses saved DPAPI token silently)
        Win->>Rx: Start receiver & Windows-01 agent
        Ubu->>Rx: Reconnects automatically with saved token
        Rx-->>Win: Dashboard shows Windows-01 & Ubuntu-01 both Online
    end
```

![Ubuntu terminal pairing setup showing token validation and systemd user service activation](docs/screenshots/15-ubuntu-systemd-pairing.png)
*Ubuntu VM setup with `python3 ubuntu.py`: process sharing prompt, hidden token input verified against `192.168.56.1:5050`, boot lingering enabled, and `vm-pulse-agent.service` running as `active`.*

---

## Technology Stack

| Layer | Technology | Purpose |
| --- | --- | --- |
| Backend Framework | Python 3.10+, Flask `>=3.1,<4` | HTTP API routes, receiver ingestion, template rendering |
| System Telemetry | `psutil` `>=6,<8` | CPU, RAM, swap, disk, network counters, partitions, processes |
| Database | SQLite (`sqlite3`, WAL mode) | Durable metrics, machine metadata, incidents, and settings |
| Report Generation | ReportLab `>=4,<6`, Python `csv` | Styled A4 PDF telemetry reports with vector graphs & CSV export |
| Token Security | Windows `CryptProtectData` (DPAPI), `secrets` | User-scoped local token encryption and timing-safe Bearer checks |
| Frontend | HTML5, CSS3 (CSS Variables), Vanilla JS ES6, SVG | Zero-build 8-page SPA, theme system, responsive charts & tables |
| Automated Testing | Python `unittest` | Unit, integration, launcher, pairing, SQLite, and PDF report tests |

---

## Project Directory Structure

```text
VM-Pulse/
├── app.py                     # Flask application, validation, API endpoints, local sampler & CLI
├── agent.py                   # Lightweight standalone host/guest monitoring agent (psutil only)
├── launch.py                  # Interactive Windows launcher (modes 1, 2, 3 & host-only adapter picker)
├── ubuntu.py                  # Ubuntu user systemd installer (--host, --name, --remove)
├── Start VM Pulse.cmd         # One-click Windows bootstrapper (venv setup + launch.py)
├── requirements.txt           # Core runtime dependencies (Flask, psutil, reportlab)
├── README.md                  # Project documentation
├── .gitignore                 # Excludes venvs, SQLite DBs, tokens, logs, exports, VM images
├── test_monitor.py            # Core monitoring, CSV, validation, retention & auth tests
├── core/
│   ├── __init__.py
│   ├── alerts.py              # Threshold classification, incident deduplication, acknowledgement
│   ├── analytics.py           # Timestamp-weighted statistics & outage exclusion
│   ├── database.py            # WAL SQLite persistence, bucketed peak downsampling, retention
│   ├── lab_token.py           # DPAPI / Linux receiver token persistence
│   ├── monitor.py             # CoreMonitor coordinator, cache hydration, snapshot assembly
│   ├── network.py             # Monotonic delta transfer speed, reset guards, byte/speed formatting
│   ├── recommendations.py     # Rule-based spike vs. sustained resource advisor
│   ├── reports.py             # Backward-compatible CSV and A4 ReportLab PDF builder
│   ├── settings.py            # Validated persistent settings with CLI override precedence
│   └── system_info.py         # Static OS/hardware metadata, partitions, interfaces, ProcessSampler
├── templates/
│   └── index.html             # Single-page dashboard shell with inline theme-flash guard
├── static/
│   ├── css/
│   │   ├── style.css          # Core component and layout styling
│   │   ├── themes.css         # Light & Dark mode CSS variables
│   │   └── responsive.css     # Desktop, tablet, and mobile breakpoints
│   └── js/
│       ├── state.js           # Shared state, CSRF fetch helper, formatters, preferences
│       ├── charts.js          # SVG sparklines, percentage charts, peak markers, thresholds, network charts
│       ├── app.js             # Navigation, polling loop, custom machine selector, export & theme toggles
│       ├── overview.js        # Overview cards, summary strip, alert banner, dashboard widgets
│       ├── machines.js        # Machine table, side-by-side comparison, system & partition specs
│       ├── analytics.js       # Historical analytics page & breach breakdown
│       ├── processes.js       # Read-only process search, filter, sort & pagination
│       ├── network.js         # Network throughput chart, period vs. OS counters, interface table
│       ├── alerts.js          # Incident filtering & acknowledgement
│       ├── reports.js         # CSV/PDF report generator & telemetry preview
│       └── settings.js        # Appearance, monitoring, threshold, retention & app info form
├── docs/
│   └── screenshots/           # Actual captured lab screenshots referenced in documentation
└── tests/
    ├── __init__.py
    ├── test_boot_reports.py   # Launcher pairing, Ubuntu systemd setup & PDF window tests
    ├── test_features.py       # SQLite, analytics, recommendations, alerts, settings & peak downsampling tests
    └── test_lab.py            # Chart gap/envelope edge cases & launcher safety tests
```

---

## Installation and Prerequisites

### Prerequisites

- **Python**: `3.10` or newer (tested on Python `3.13.7` on Windows 11 and Python `3.12` on Ubuntu 24.04.5 LTS).
- **Windows Launcher**: Requires the Windows `py` launcher (`py -3`) when using `Start VM Pulse.cmd`.
- **Guest Dependencies**: Remote agents (`agent.py`) require only Python and `psutil`—`Flask` and `reportlab` are only required on the receiver/standalone machine.

### Windows Setup (PowerShell)

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Ubuntu / Debian Setup

```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

For an **agent-only Ubuntu VM** (when only running `agent.py` and `ubuntu.py`), installing `psutil` alone is sufficient:

```bash
mkdir -p ~/VM-Pulse && cd ~/VM-Pulse
python3 -m venv .venv
.venv/bin/python -m pip install "psutil>=6,<8"
```

---

## Windows Standalone Setup

Use standalone mode when monitoring a single Windows computer on `http://127.0.0.1:5050`:

1. **Quick Launch**: Double-click [Start VM Pulse.cmd](Start%20VM%20Pulse.cmd) and enter **`1`**.
2. **Command-Line Launch**:
   ```powershell
   .\.venv\Scripts\python.exe app.py --name Windows-01
   ```
3. **Optional CLI Threshold / Port Overrides** (CLI overrides take precedence over saved UI thresholds):
   ```powershell
   .\.venv\Scripts\python.exe app.py --name Windows-01 --port 5050 --cpu 75 --ram 80 --disk 90
   ```

Open `http://127.0.0.1:5050` in a browser. The SQLite database (`data/vm_pulse.db`) is initialized automatically on startup.

---

## Windows and Ubuntu VirtualBox Setup

### Step 1: Configure VirtualBox Networking

1. Open **Oracle VirtualBox > File > Tools > Network** and ensure a **Host-Only Ethernet Adapter** (e.g., `192.168.56.1/24`) exists.
2. On the Ubuntu Server VM (`VM Settings > Network`):
   - **Adapter 1**: `NAT` (for `apt` and `pip` downloads).
   - **Adapter 2**: `Host-only Adapter`.
3. Verify the host IPv4 address (`ipconfig` on Windows) and guest IPv4 address (`ip -br -4 addr` on Ubuntu).

### Step 2: Run via Launcher (Recommended) or Manual Commands

#### Manual Receiver + Dual-Agent Commands (Alternative to `launch.py`)

- **Windows Receiver Terminal**:
  ```powershell
  .\.venv\Scripts\python.exe app.py --listen 192.168.56.1
  ```
- **Windows Host Agent Terminal**:
  ```powershell
  .\.venv\Scripts\python.exe agent.py --server http://192.168.56.1:5050 --name Windows-01 --enable-processes
  ```
- **Ubuntu Guest Agent Terminal** (if not using the systemd auto-start setup):
  ```bash
  .venv/bin/python agent.py --server http://192.168.56.1:5050 --name Ubuntu-01 --enable-processes
  ```

Each prompt accepts the receiver token via hidden input (`getpass`) or the `VM_PULSE_TOKEN` environment variable.

---

## Launcher Options and Their Purposes

Running [Start VM Pulse.cmd](Start%20VM%20Pulse.cmd) (which creates `.venv` if absent, verifies `flask`, `psutil`, and `reportlab`, and executes [launch.py](launch.py)) presents three options:

| Option | Mode | What It Does |
| --- | --- | --- |
| **`1`** | Windows only | Starts `app.py --name <computer-name>` on `http://127.0.0.1:5050` with local telemetry and opens the dashboard in the default browser. |
| **`2`** | VirtualBox lab (receiver + Windows agent) | Detects local private IPv4 adapters (`10/8`, `172.16/12`, `192.168/16`), asks whether to share Windows processes (`--enable-processes`), reuses the saved DPAPI token (or `VM_PULSE_TOKEN`), starts `app.py --listen <ip>` and `agent.py`, and opens `http://<ip>:5050`. |
| **`3`** | Pair Ubuntu for automatic startup + start lab | Ensures `VM_PULSE_TOKEN` is unset, reads or creates the persistent DPAPI receiver token, prints it **once** in the host terminal for pairing, instructs you to run `python3 ubuntu.py` on Ubuntu, and starts the receiver + Windows agent. |

> Keep the launcher terminal open while monitoring; pressing **Ctrl+C** shuts down both the Flask receiver and the Windows agent cleanly.

---

## First-Time Ubuntu Pairing

Assuming `~/VM-Pulse/agent.py` and `~/VM-Pulse/.venv/bin/python` (with `psutil`) are present on Ubuntu:

1. Stop any old manual Ubuntu agent or Windows launcher with **Ctrl+C**.
2. Start **Start VM Pulse.cmd** on Windows, select **`3`**, pick your host-only IPv4 address (e.g., `192.168.56.1`), and copy the printed receiver token privately.
3. Copy [ubuntu.py](ubuntu.py) to `~/VM-Pulse` on Ubuntu (`scp .\ubuntu.py user@192.168.56.101:~/VM-Pulse/` or `wget -O ubuntu.py https://raw.githubusercontent.com/PrudhviRaavi/VM-Pulse/main/ubuntu.py`).
4. Run the installer once as your normal non-root user:
   ```bash
   cd ~/VM-Pulse
   python3 ubuntu.py
   ```
   Optional overrides: `python3 ubuntu.py --host 192.168.56.1 --name Ubuntu-01`.
5. Answer the prompt (`Share the Ubuntu process list? [y/N]`), enter the hidden receiver token (validated live via `POST /api/agent/check`), and enter your `sudo` password if prompted to enable `loginctl enable-linger`.

---

## Automatic Startup After Initial Pairing

Once paired:

- **Ubuntu**: `ubuntu.py` writes `~/.config/vm-pulse/agent.env` (`0600`) and installs `~/.config/systemd/user/vm-pulse-agent.service` (`Restart=always`, `RestartSec=15`, `NoNewPrivileges=yes`, `WantedBy=default.target`). Because user lingering is enabled, `agent.py` starts automatically when the VM boots—even without logging in via SSH or console—and retries every `2` seconds until the Windows receiver becomes reachable.
- **Windows**: Run **Start VM Pulse.cmd** and choose **`2`**. The launcher silently reuses the token encrypted in `%LOCALAPPDATA%\VM-Pulse\receiver.dpapi`, so both `Windows-01` and `Ubuntu-01` appear **Online** automatically in any boot order.

Useful Ubuntu service commands:

```bash
systemctl --user status vm-pulse-agent      # Check agent health & logs
systemctl --user stop vm-pulse-agent        # Temporarily pause guest telemetry
systemctl --user start vm-pulse-agent       # Resume guest telemetry
python3 ~/VM-Pulse/ubuntu.py --remove       # Uninstall service & delete saved guest token
```

*(If no other user services require lingering after `--remove`, optionally run `sudo loginctl disable-linger "$USER"`.)*

---

## Resource Monitoring and Analytics

### Multi-Machine Inventory & Side-by-Side Comparison

![Machines page showing monitored inventory table and side-by-side comparison](docs/screenshots/04-machines-comparison.png)
*Machines page showing live fleet counts (`Total: 2`, `Online: 2`, `Offline: 0`, `High Usage: 1`), per-machine summary table, and side-by-side Resource Comparison across `Ubuntu-01` and `Windows-01`.*

![System Information and Disk Partitions on Machines view](docs/screenshots/05-system-information.png)
*Detailed hardware/OS inventory and mounted partition table collected without hardcoding or fabricating unsupported hardware attributes.*

### Historical Resource Analytics & SQLite Persistence

- Telemetry is written to WAL-mode SQLite (`data/vm_pulse.db`) across `machines` (only written when hardware metadata hash changes), `readings`, `alert_incidents`, `settings`, and `schema_meta`.
- Retention defaults to `7` days (configurable from `1` to `365` days in Settings) with automatic background cleanup.
- **Timestamp-Weighted Analytics**: Averages, minimums, maximums, and breach durations integrate elapsed intervals between consecutive samples while **excluding offline outages** (`dt >= 10s`) rather than counting missing intervals as `0%`.

![Resource Analytics page displaying 15-minute SQLite history, KPI summaries, spike envelopes, and network throughput](docs/screenshots/06-resource-analytics.png)
*Resource Analytics (`Last 15 minutes`, `346` samples): CPU average `60.7%` / max `100.0%`, RAM average `90.4%` / max `98.4%`, monitored duration `13m 17s`, threshold breach count (`24`), peak-preserving historical trends, and network throughput graph.*

![Resource Analytics breach and duration breakdown table](docs/screenshots/07-analytics-breach-breakdown.png)
*Resource Breach & Duration Breakdown showing average, minimum, maximum, threshold breach count, and exact duration above thresholds.*

### Real-Time Network Monitoring

![Network monitoring page showing upload and download speeds and period vs cumulative counters](docs/screenshots/09-network-monitoring.png)
*Network page (`Last 15 minutes`): live Download/Upload rates computed via `time.monotonic()` byte counter deltas with reset guards, clearly separating period data transferred from cumulative OS counters.*

![Network interfaces table showing per-interface link state, speed, bytes, packets, and errors](docs/screenshots/10-network-interfaces.png)
*Per-interface breakdown reporting link status, link speed, OS RX/TX bytes, packet counts, and error counters across `Wi-Fi`, `Ethernet 2`, and virtual/loopback adapters.*

### Settings & Configuration

![Settings page displaying appearance, monitoring interval, thresholds, database statistics, and app stack](docs/screenshots/13-settings-configuration.png)
*Settings page managing Light/Dark/System themes, sidebar state, refresh interval (`2s`), default range, integer thresholds (`1–100%`), retention period (`7` days), SQLite storage stats (`5,283` readings tracked in screenshot), and historical CSV export—protected by localhost + CSRF + same-origin verification.*

---

## Graph Peak Preservation and Threshold Visualization

VM Pulse 2.0's SVG charting pipeline (`core/database.py` + `static/js/charts.js`) is designed so transient CPU/RAM spikes remain visible across both live 2-second views and multi-hour SQLite downsampled views:

1. **Exact Raw Sampling (`1m` / Short Ranges)**: When point counts fall at or below `max_points`, charts render every 2-second reading directly without smoothing.
2. **Segment-Aware SQLite Downsampling**: For longer time windows, `Database.get_readings()` first uses SQL window functions (`LAG(ts)`) to split contiguous runs wherever a gap `>= 10s` (`STALE`) or missing network reading occurs, preventing long buckets from bridging outages.
3. **Minimum–Maximum Spike Envelopes**: Each downsampled bucket calculates `AVG`, `MIN`, and `MAX` (`cpu_min`/`cpu_max`, `ram_min`/`ram_max`, `disk_min`/`disk_max`) and plots a subtle vertical/shaded min–max envelope around the averaged line so spikes to `100%` are never flattened away.
4. **Exact Peak Timestamps & Peak Markers**: Using SQLite `MAX(printf('%08.4f|%.6f', val, ts))`, every bucket preserves the exact peak timestamp (`cpu_peak_ts`, `ram_peak_ts`, `disk_peak_ts`), enabling peak callout pills (e.g., `CPU 9.2% · 11:32:00`, `RAM 98.4% · 11:20:32`) directly on the canvas.
5. **Summary Strip (`Cur / Min / Avg / Max`)**: Both `Live Resource History` and `Resource Analytics` display a live metric bar showing current status (or `Offline`), minimum, average, and maximum with exact `@ HH:MM:SS` peak time.
6. **Warning (`W`) & Critical (`C`) Threshold Lines**: Horizontal dashed guides render Warning limits (`80% / 85% / 90%`) and calculated Critical cutoffs (`90% / 95% / 95%`) in a dedicated right axis gutter with a persistent `Thresholds` toggle saved in `localStorage`.
7. **Adaptive Clock Formatting & Enriched Tooltips**: Axis ticks scale automatically between `HH:MM:SS`, `HH:MM`, and `Mon DD HH:MM`; hovering locks a vertical crosshair and reports exact values alongside bucket min–max ranges when downsampled.
8. **Outage Gaps & Theme Compatibility**: Outage intervals (`gap_before` or `dt >= STALE`) break SVG paths cleanly rather than drawing misleading drops to zero, and all colors bind to theme CSS variables.

![Ubuntu-01 15-minute chart showing a clean break in telemetry lines across an offline and reconnection gap](docs/screenshots/14-ubuntu-reconnection-gap.png)
*Reconnection gap handling on `Ubuntu-01`: an agent interruption creates a clean non-interpolated gap in the chart without zeroing out telemetry, resuming immediately upon reconnection.*

---

## Process Monitoring

![Processes page showing Top CPU Consumers, Top Memory Consumers, and paginated read-only process table](docs/screenshots/08-processes-monitoring.png)
*Read-only Process Monitor with CPU/RAM top consumers, real-time search by name or PID, status filter (`Running`, `Sleeping`, etc.), column sorting, and pagination.*

- Process CPU percentages are cached on a ~6-second cycle (`sample_processes_here` / `DETAILS_INTERVAL`) and normalized `0–100%` across logical CPUs, gracefully ignoring `NoSuchProcess`, `AccessDenied`, and `ZombieProcess`.
- Process inspection is strictly **read-only** (no terminate/kill controls, no command-line arguments or environment variables collected).
- In Multi-VM receiver mode, guest process lists are only shown when that agent explicitly passes `--enable-processes`; the receiver never substitutes host processes for a guest.

---

## Alerts and Notifications

![Alerts page showing active warning incident, resolved CPU spikes, connectivity incident, filters, and Acknowledge button](docs/screenshots/11-alerts-management.png)
*Alert Management view listing ongoing RAM threshold warning (`Windows-01`), resolved CPU critical/warning spikes with observed and peak values, resolved `Ubuntu-01` offline incident (`29s`), and non-resolving `Acknowledge` control.*

- **Inclusive Thresholds**: Default limits trigger when `reading >= limit`: **CPU `80%`**, **RAM `85%`**, **Disk `90%`**.
- **Transparent Severity Rules (`core/alerts.py`)**:
  - `Warning`: `limit <= value < critical_cutoff(limit)`
  - `Critical`: `value >= min(98, limit + 10)` (or `min(99, limit + 5)` when `limit >= 90`)
  - `Offline`: Tracked separately when no sample arrives within `10` seconds (`STALE`), preventing stale readings from appearing current.
- **Deduplication & Non-Resolving Acknowledge**: Sustained breaches update one open incident (`peak_value`, `last_ts`) instead of spamming new alerts every 2 seconds, auto-resolve once below threshold, and preserve open state even after operator acknowledgement.

---

## PDF Report Generation

![Reports page displaying CSV and PDF export controls alongside a live telemetry preview](docs/screenshots/12-reports-export.png)
*Reports page generating on-demand CSV (`/export.csv`) and A4 ReportLab PDF (`/export.pdf`) exports with pre-download telemetry summary previews.*

Each A4 PDF (`core/reports.py`) includes:
- **Header & Specifications**: VM Pulse branding, UTC generation timestamp, monitored window, OS/architecture/CPU/memory/disk capacity specs.
- **Utilization Summary Table**: Average, minimum, peak values, threshold breach counts, and period network RX/TX totals.
- **2×2 Vector Telemetry Graphs**: CPU, Memory, Disk (with threshold dashed lines), and Download/Upload Network traces preserving missing-sample gaps.
- **Alert & Recommendation Sections**: Latest 12 alert incidents **whose `start_ts` falls inside the requested period** (in UTC), rule-based recommendations, missing-data indicators, and page footers.

---

## Security and Token-Based Authentication

- **Bearer Authentication**: Remote ingestion (`POST /api/readings`, `POST /api/agent/details`, `POST /api/agent/check`) validates tokens with `secrets.compare_digest`. Invalid tokens return `401`; in standalone local mode these routes return `404`.
- **Bounded Payloads**: `/api/readings` strictly enforces a `4096`-byte limit (`413` on overflow), and `/api/agent/details` enforces `65536` bytes with strict schema/range validation (`validate()`, `validate_details()`).
- **Local Token Protection**:
  - Windows `launch.py`: Protects the generated 32-hex token in `%LOCALAPPDATA%\VM-Pulse\receiver.dpapi` via Windows user-scoped `CryptProtectData` (DPAPI) unless overridden by `VM_PULSE_TOKEN`.
  - Ubuntu `ubuntu.py`: Saves `VM_PULSE_TOKEN` outside the repository in `~/.config/vm-pulse/agent.env` with `0600` permissions inside a `0700` directory.
- **No Secret Leakage**: Receiver tokens are never rendered into HTML templates, JSON API snapshots, downloadable CSV/PDF exports, or committed files.
- **Admin Mutation Protection**: `POST /api/settings`, `POST /api/settings/reset`, and `POST /api/alerts/<id>/acknowledge` enforce `X-VM-Pulse-CSRF`, same-origin `Origin` / `Sec-Fetch-Site` headers, and local host IP restrictions (`_check_admin_authorization`).

---

## Actual Testing and Validation Results

Automated unit tests and live VirtualBox hardware tests are reported separately below.

### Automated Regression Suite (Windows Python `unittest`)

Executed via:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

| Metric | Verified Result |
| --- | --- |
| Total tests discovered | `39` (`test_monitor.py`, `tests/test_boot_reports.py`, `tests/test_features.py`, `tests/test_lab.py`) |
| Passed | `38` |
| Failed | `0` |
| Skipped | `1` (`test_service_install_and_remove` — POSIX/Linux user `systemd` mock test skipped on Windows) |

Covered areas include `psutil` sample format, threshold boundary & deduplication rules, offline/reconnection detection, network monotonic delta & counter-reset handling, SQLite restart persistence & retention, peak-preserving downsampling & outage-gap segmentation, recommendation classification, CSRF/token auth & payload bounds, launcher pairing (`launch.py`, `lab_token.py`), CSV/PDF export validation, and `ubuntu.py` service generation.

### Live VirtualBox Lab & Browser Validation (Manual + Visual Inspection)

- **Host Environment**: Windows 11 laptop (`Windows-01`, 8 logical / 4 physical CPUs, ~8 GB RAM), running Python `3.13.7`.
- **Guest Environment**: Oracle VirtualBox running Ubuntu Server `24.04.5 LTS` (`Ubuntu-01`, `Linux 6.8.0-163-generic`, 2 virtual CPUs, ~2 GiB RAM, 15 GB virtual disk) over NAT + Host-only adapter (`192.168.56.1` ↔ `192.168.56.101`).
- **Validated Workflows**:
  1. **Standalone Windows Monitoring**: Verified live telemetry, local process table, settings persistence, and exports on `127.0.0.1:5050`.
  2. **Simultaneous Host + Guest Monitoring**: Observed `Windows-01` (crossing `85%` RAM threshold into Warning/Critical) alongside healthy `Ubuntu-01` telemetry on the same `Overview`, `Machines`, and `Machine Comparison` pages.
  3. **Token Pairing, Boot Auto-Start & Auto-Reconnection**: Paired via launcher option `3` and `python3 ubuntu.py`; verified automatic systemd boot startup (`active`), receiver restart recovery, and non-interpolated outage gaps followed by automatic reconnection.
  4. **Graph Spikes & PDF Exports**: Verified peak markers (`100.0%` CPU / `98.4%` RAM spikes) preserved across downsampled 15-minute Analytics views and exported valid CSV and A4 PDF reports for both `Windows-01` and `Ubuntu-01`.
  5. **Browser & Responsive Verification**: Verified in Microsoft Edge across Light and Dark themes and desktop/laptop/mobile viewports (`1920×1080`, `1366×768`, `390×844`) with zero console errors and zero unintended horizontal overflow in the final verified build.

---

## Troubleshooting Guide

| Symptom | Likely Cause | Fix |
| --- | --- | --- |
| `401 Unauthorized` / `Token rejected` on agent | Receiver restarted with a new ephemeral token (`app.py --listen`) or DPAPI/agent token mismatch | With the launcher, run Option `3` once to view the saved token and re-run `python3 ubuntu.py`; for manual runs, restart agents with the printed token or set `VM_PULSE_TOKEN`. |
| Guest stays `Offline` on `Machines` | Wrong host-only IPv4 selected or Windows Firewall blocking TCP `5050` on the host-only profile | Verify adapter IPs (`ipconfig` / `ip -br -4 addr`), allow Python inbound traffic on port `5050` on the private/VirtualBox adapter, and verify with `systemctl --user status vm-pulse-agent`. |
| `ubuntu.py` prompts `systemd user bus` or stops after SSH logout | `systemd --user` lingering is disabled | Re-run `python3 ubuntu.py` and enter your `sudo` password when it executes `sudo loginctl enable-linger "$USER"`. |
| Guest `Processes` page shows `Unavailable` | `--enable-processes` was not enabled for that guest | Re-run pairing (`python3 ubuntu.py`) and answer `y` to process sharing, or add `--enable-processes` when launching `agent.py`. |
| No VirtualBox host-only IP listed in `launch.py` | Host-only adapter disabled or unconfigured in VirtualBox | Create/enable a Host-Only Network in VirtualBox (**File > Tools > Network**) with DHCP enabled and re-run the launcher. |
| High RAM warning immediately on Windows host | Modest 8 GB host running browser + VirtualBox VM simultaneously | Expected real reading from `Windows-01`; adjust threshold in **Settings** (`>= 1` to `<= 100`) if desired, or review **Top 5 Processes**. |

---

## Technical Limitations

- **Trusted Network Scope**: The Flask receiver uses plain HTTP (no TLS). Deploy only on localhost or a private, isolated VirtualBox host-only network—never expose `--listen` to the public internet.
- **Read-Only Telemetry**: VM Pulse cannot terminate processes, start/stop VirtualBox VMs, or resize guest CPU/RAM allocations.
- **Single-Guest Validation Scope**: Multi-VM lab verification covered one Windows 11 host and one Ubuntu Server 24.04.5 LTS guest simultaneously; scaling across multiple concurrent VirtualBox guests has not been benchmarked.
- **Visual Gap Interpretation**: Charts break traces whenever consecutive timestamps differ by `10` seconds or more (`STALE`). Check sample timestamps and **Alerts** connectivity records to distinguish a stopped agent from a user-configured sampling interval `>= 10s`.

---

## Author

**Raavi Prudhvi Krishna**

B.Tech — Computer Science and Engineering (Artificial Intelligence and Data Science)

Hindustan Institute of Technology and Science, Chennai

[GitHub](https://github.com/PrudhviRaavi)
