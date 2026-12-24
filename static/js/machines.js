"use strict";
window.VMPulse = window.VMPulse || {};

(function (VP) {
  let lastSysFetch = 0;

  VP.initMachines = function () {
    const search = VP.$("machines-search");
    if (search) search.oninput = () => VP.renderMachines();
  };

  VP.renderMachines = function () {
    const $ = VP.$;
    const snap = VP.state.snapshot;
    if (!snap) return;
    const all = snap.machines || [];
    const onlineCnt = all.filter(m => m.online).length;
    const offlineCnt = all.length - onlineCnt;
    const highCnt = all.filter(m => m.alerts.length > 0).length;

    $("machines-kpis").innerHTML = [
      ["Total Machines", all.length, "Max " + 32 + " slots"],
      ["Online", onlineCnt, "Reporting within " + snap.stale + "s"],
      ["Offline", offlineCnt, "Stale or disconnected"],
      ["High Usage", highCnt, "Exceeding thresholds"],
    ].map(([lbl, val, sub]) =>
      `<article class="card card-interactive"><span class="summary-label">${lbl}</span><div class="metric-value" style="margin:6px 0">${val}</div><span class="card-subtitle">${sub}</span></article>`
    ).join("");

    const q = ($("machines-search")?.value || "").trim().toLowerCase();
    const filtered = all.filter(m => !q || m.name.toLowerCase().includes(q) || (m.last.os || "").toLowerCase().includes(q));
    const cur = VP.currentMachine();

    const tbody = $("machines-tbody");
    tbody.innerHTML = filtered.map(m => {
      const r = m.last;
      const selClass = cur && m.name === cur.name ? "selected-row" : "";
      const netTxt = (m.online && r.net_down_bps != null) ? `${VP.formatSpeed(r.net_down_bps)} / ${VP.formatSpeed(r.net_up_bps)}` : "Unavailable";
      const alTxt = m.alerts.length ? m.alerts.map(a => a.toUpperCase()).join(", ") : "None";
      return `<tr class="${selClass}">` +
        `<td><button class="table-link" data-vm-select="${VP.esc(m.name)}">${VP.esc(m.name)}</button></td>` +
        `<td><span class="badge ${VP.esc(m.severity)}">${m.online ? (m.alerts.length ? "High" : "Online") : "Offline"}</span></td>` +
        `<td class="${m.alerts.includes("cpu") ? "val-high" : ""}">${m.online ? VP.pct(r.cpu) : "—"}</td>` +
        `<td class="${m.alerts.includes("ram") ? "val-high" : ""}">${m.online ? VP.pct(r.ram) : "—"}</td>` +
        `<td class="${m.alerts.includes("disk") ? "val-high" : ""}">${m.online ? VP.pct(r.disk) : "—"}</td>` +
        `<td>${VP.esc(netTxt)}</td>` +
        `<td>${VP.esc(alTxt)}</td>` +
        `<td>${m.online ? VP.formatClock(r.t) : Math.floor(snap.now - r.t) + "s ago"}</td>` +
        `<td><button class="btn btn-sm" data-vm-overview="${VP.esc(m.name)}">View Dashboard</button></td>` +
        `</tr>`;
    }).join("") || `<tr><td colspan="9" class="card-subtitle">No machines match your filter.</td></tr>`;

    tbody.querySelectorAll("[data-vm-select]").forEach(b => {
      b.onclick = () => { VP.selectMachine(b.dataset.vmSelect); lastSysFetch = 0; VP.refreshMachineSystemInfo(); };
    });
    tbody.querySelectorAll("[data-vm-overview]").forEach(b => {
      b.onclick = () => { VP.selectMachine(b.dataset.vmOverview); VP.navigate("overview"); };
    });

    // Comparison table
    const bar = (val, colorVar) => val == null ? "—" :
      `<div class="bar-inline"><div class="bar-mini"><span style="width:${Math.min(100, val)}%;background:var(${colorVar})"></span></div><span>${VP.pct(val)}</span></div>`;

    $("compare-tbody").innerHTML = all.map(m => {
      const r = m.last;
      const net = m.online && r.net_down_bps != null ? `↓ ${VP.formatSpeed(r.net_down_bps)} · ↑ ${VP.formatSpeed(r.net_up_bps)}` : "Unavailable";
      return `<tr>` +
        `<td><strong>${VP.esc(m.name)}</strong></td>` +
        `<td><span class="badge ${VP.esc(m.severity)}">${m.online ? "Online" : "Offline"}</span></td>` +
        `<td>${VP.esc((m.meta && m.meta.os_version) || r.os || "Unavailable")}</td>` +
        `<td>${m.online ? bar(r.cpu, "--cpu") : "—"}</td>` +
        `<td>${m.online ? bar(r.ram, "--ram") : "—"}</td>` +
        `<td>${m.online ? bar(r.disk, "--disk") : "—"}</td>` +
        `<td>${VP.esc(net)}</td>` +
        `<td>${m.alerts.length ? VP.esc(m.alerts.map(k => k.toUpperCase()).join(", ")) : "0"}</td>` +
        `</tr>`;
    }).join("") || `<tr><td colspan="8" class="card-subtitle">No machines to compare yet.</td></tr>`;

    if (Date.now() - lastSysFetch > 6000) {
      lastSysFetch = Date.now();
      VP.refreshMachineSystemInfo();
    }
  };

  VP.refreshMachineSystemInfo = async function () {
    const $ = VP.$;
    const m = VP.currentMachine();
    if (!m) return;
    $("sysinfo-machine-label").textContent = m.name;
    try {
      const data = await VP.apiGet(`/api/system?name=${encodeURIComponent(m.name)}`);
      const s = data.specs;
      const items = [
        ["Machine Name", s.machine_name],
        ["Hostname", s.hostname || "Unavailable"],
        ["Operating System", s.os_version || s.os || "Unavailable"],
        ["Architecture", s.arch || "Unavailable"],
        ["Processor", s.processor || "Unavailable"],
        ["Physical Cores", s.cores_physical ?? "Unavailable"],
        ["Logical CPUs", s.cores_logical ?? "Unavailable"],
        ["CPU Frequency", s.cpu_freq_mhz ? s.cpu_freq_mhz + " MHz" : "Unavailable"],
        ["Total RAM", VP.formatBytes(s.ram_total)],
        ["Available RAM", VP.formatBytes(s.ram_available)],
        ["Swap Memory", s.swap_total ? `${VP.formatBytes(s.swap_used)} / ${VP.formatBytes(s.swap_total)}` : "Unavailable"],
        ["System Partition", s.root || "Unavailable"],
        ["Total Storage", VP.formatBytes(s.disk_total)],
        ["Free Storage", VP.formatBytes(s.disk_free)],
        ["System Boot Time", s.boot_time ? VP.formatDateTime(s.boot_time) : "Unavailable"],
        ["System Uptime", s.uptime_s !== null ? VP.formatDuration(s.uptime_s) : "Unavailable"],
        ["Python Version", s.python_version || "Unavailable"],
        ["Monitoring Mode", s.monitoring_mode],
        ["Last Sample", s.last_sample_ts ? VP.formatDateTime(s.last_sample_ts) : "Unavailable"],
      ];
      $("sysinfo-specs").innerHTML = items.map(([k, v]) =>
        `<div class="kv-item"><span class="kv-key">${VP.esc(k)}</span><span class="kv-val">${VP.esc(String(v))}</span></div>`
      ).join("");

      const parts = data.partitions;
      if (!parts || !parts.length) {
        $("sysinfo-partitions").innerHTML = `<p class="card-subtitle">Partition breakdown unavailable for this machine.</p>`;
      } else {
        $("sysinfo-partitions").innerHTML =
          `<div class="table-wrap"><table><thead><tr><th>Mount</th><th>FS</th><th>Used</th><th>Free</th><th>Total</th><th>Usage</th></tr></thead><tbody>` +
          parts.map(p =>
            `<tr><td>${VP.esc(p.mountpoint)}</td><td>${VP.esc(p.fstype)}</td><td>${VP.formatBytes(p.used)}</td>` +
            `<td>${VP.formatBytes(p.free)}</td><td>${VP.formatBytes(p.total)}</td><td>${VP.pct(p.percent)}</td></tr>`
          ).join("") + `</tbody></table></div>`;
      }
    } catch (e) {
      console.error(e);
    }
  };
})(window.VMPulse);
