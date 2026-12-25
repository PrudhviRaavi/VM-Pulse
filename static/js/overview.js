"use strict";
window.VMPulse = window.VMPulse || {};

(function (VP) {
  let pointerX = null;
  let lastAuxFetchTs = 0;

  const PAUSE_ICON = '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/></svg>';
  const PLAY_ICON = '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="6 4 20 12 6 20 6 4"/></svg>';
  const EXPAND_ICON = '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>';
  const COMPRESS_ICON = '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 14h6v6M20 10h-6V4M14 10l7-7M10 14l-7 7"/></svg>';

  VP.initOverview = function () {
    const $ = VP.$;
    document.querySelectorAll("#overview-ranges [data-min]").forEach(btn => {
      btn.onclick = async () => {
        VP.state.chartMinutes = Number(btn.dataset.min);
        document.querySelectorAll("#overview-ranges [data-min]").forEach(b => b.setAttribute("aria-pressed", b === btn));
        if (VP.state.chartMinutes > 15) {
          await VP.fetchOverviewHistory();
        } else {
          VP.state.historyCache = null;
        }
        VP.drawOverviewChart();
      };
    });

    document.querySelectorAll("#overview-legend [data-key]").forEach(btn => {
      btn.onclick = () => {
        const key = btn.dataset.key;
        if (VP.state.enabledSeries.has(key)) {
          if (VP.state.enabledSeries.size === 1) return;
          VP.state.enabledSeries.delete(key);
        } else {
          VP.state.enabledSeries.add(key);
        }
        btn.setAttribute("aria-pressed", VP.state.enabledSeries.has(key));
        VP.drawOverviewChart();
      };
    });

    const thrBtn = $("chart-thresholds-btn");
    if (thrBtn) {
      thrBtn.setAttribute("aria-pressed", String(VP.state.showThresholds));
      thrBtn.onclick = () => {
        VP.state.showThresholds = !VP.state.showThresholds;
        localStorage.setItem("vmpulse_show_thresholds", VP.state.showThresholds ? "1" : "0");
        thrBtn.setAttribute("aria-pressed", String(VP.state.showThresholds));
        VP.drawOverviewChart();
      };
    }

    $("chart-pause-btn").onclick = () => {
      VP.state.chartPaused = !VP.state.chartPaused;
      $("chart-pause-label").textContent = VP.state.chartPaused ? "Resume" : "Pause";
      $("chart-pause-icon").innerHTML = VP.state.chartPaused ? PLAY_ICON : PAUSE_ICON;
      if (!VP.state.chartPaused) VP.drawOverviewChart();
    };

    $("chart-fullscreen-btn").onclick = () => {
      const card = $("history-card");
      const isFull = card.classList.toggle("fullscreen-chart");
      $("chart-fullscreen-icon").innerHTML = isFull ? COMPRESS_ICON : EXPAND_ICON;
      setTimeout(VP.drawOverviewChart, 40);
    };

    const wrap = $("overview-graph-wrap");
    wrap.onpointermove = e => {
      pointerX = e.clientX - wrap.getBoundingClientRect().left;
      VP.drawOverviewChart();
    };
    wrap.onpointerleave = () => {
      pointerX = null;
      VP.drawOverviewChart();
    };

    if (window.ResizeObserver) {
      new ResizeObserver(() => {
        if (VP.state.activePage === "overview") VP.drawOverviewChart();
      }).observe(wrap);
    }
  };

  VP.fetchOverviewHistory = async function () {
    const m = VP.currentMachine();
    if (!m) return;
    try {
      const minutes = VP.state.chartMinutes;
      const data = await VP.apiGet(`/api/history?name=${encodeURIComponent(m.name)}&minutes=${minutes}&max_points=420`);
      if (VP.currentMachine()?.name === m.name && VP.state.chartMinutes === minutes) {
        VP.state.historyCache = { ...data, minutes };
      }
    } catch (e) {
      console.error(e);
    }
  };

  VP.drawOverviewChart = function () {
    const m = VP.currentMachine();
    const snap = VP.state.snapshot;
    if (!m || !snap) return;

    const mins = VP.state.chartMinutes;
    const endTs = snap.now;
    const startTs = endTs - mins * 60;
    let pts;

    if (mins <= 15) {
      pts = m.history.filter(p => p[0] >= startTs);
    } else if (VP.state.historyCache && VP.state.historyCache.machine === m.name && VP.state.historyCache.minutes === mins) {
      pts = VP.state.historyCache.points;
    } else {
      pts = m.history.filter(p => p[0] >= startTs);
    }

    const stats = VP.computeSeriesStats(pts, VP.state.enabledSeries, m.last, m.online);
    VP.renderChartStatsBar("overview-chart-stats", stats, m.online, mins * 60);

    VP.renderPercentChart({
      svgId: "overview-chart",
      tipId: "overview-tip",
      points: pts,
      startTs,
      endTs,
      enabledKeys: VP.state.enabledSeries,
      limits: snap.limits,
      criticalLimits: snap.critical_limits || null,
      showThresholds: VP.state.showThresholds,
      showPeaks: true,
      online: m.online,
      staleSec: snap.stale,
      pointerX,
    });
  };

  VP.renderOverview = function () {
    const $ = VP.$;
    const snap = VP.state.snapshot;
    const m = VP.currentMachine();
    if (!snap || !m) return;

    const r = m.last;
    const osLabel = (m.meta && m.meta.os_version) || r.os || "Unavailable";

    // Section A: Machine summary
    $("sum-name").textContent = m.name;
    $("sum-name").title = m.name;
    $("sum-os").textContent = osLabel;
    $("sum-os").title = osLabel;
    $("sum-status").innerHTML = `<span class="badge ${m.online ? "healthy" : "offline"}">${m.online ? "Online" : "Offline"}</span>`;
    $("sum-mode").textContent = snap.mode === "receiver" ? "Multi-VM receiver" : "Local monitor";
    $("sum-uptime").textContent = m.uptime_s !== null && m.uptime_s !== undefined ? VP.formatDuration(m.uptime_s) : "Unavailable";
    $("sum-last").textContent = VP.formatClock(r.t);
    $("sum-interval").textContent = snap.sampling_interval + "s";

    const healthMap = {
      normal: ["Healthy", "healthy"],
      warning: ["Warning", "warning"],
      critical: ["Critical", "critical"],
      offline: ["Offline", "offline"],
    };
    const [hLabel, hCls] = healthMap[m.severity] || ["Healthy", "healthy"];
    $("sum-health").innerHTML = `<span class="badge ${hCls}">${hLabel}</span>`;

    // Section B: 4 Resource Cards
    const setResCard = (key, valHtml, topText, bottomText, limit) => {
      const high = m.alerts.includes(key);
      const sev = !m.online ? "offline" : (high ? (m.severity === "critical" && r[key] >= limit + 5 ? "critical" : "warning") : "healthy");
      const badgeLabel = !m.online ? "Offline" : (high ? "High" : "Healthy");
      VP.setBadge($(key + "-badge"), badgeLabel, sev);
      $(key + "-val").innerHTML = m.online ? valHtml : "—";
      $(key + "-sub-top").textContent = m.online ? topText : "No recent reading";
      $(key + "-sub-bottom").textContent = m.online ? bottomText : "—";
      $(key + "-bar").style.width = (m.online ? Math.min(100, r[key]) : 0) + "%";
      $(key + "-limit-mark").style.left = limit + "%";
      $(key + "-limit-text").textContent = "Limit " + limit + "%";
      const recent = m.history.filter(p => p[0] >= snap.now - 60);
      const idx = key === "cpu" ? 1 : key === "ram" ? 2 : 3;
      VP.drawSparkline($(key + "-spark"), recent.map(p => [p[0], p[idx]]), "--" + key, 100);
    };

    const phys = r.cores_physical || (m.meta && m.meta.cores_physical);
    const cpuTop = `${r.cores} Logical${phys ? ` • ${phys} Physical` : ""}`;
    const cpuBot = r.cpu_freq_mhz ? `${(r.cpu_freq_mhz / 1000).toFixed(2)} GHz` : "Frequency unavailable";
    setResCard("cpu", `${r.cpu.toFixed(1)}<small>%</small>`, cpuTop, cpuBot, snap.limits.cpu);

    const ramTop = `${VP.formatGiBNum(r.ram_used)} / ${VP.formatGiB(r.ram_total)} Used`;
    const ramBot = r.ram_available !== undefined && r.ram_available !== null
      ? `${VP.formatGiB(r.ram_available)} Available`
      : "Available memory unknown";
    setResCard("ram", `${r.ram.toFixed(1)}<small>%</small>`, ramTop, ramBot, snap.limits.ram);

    const diskCard = $("card-disk");
    if (diskCard) diskCard.title = r.root ? "System partition: " + r.root : "";
    const diskTop = `${VP.formatGiBNum(r.disk_used)} / ${VP.formatGiB(r.disk_total)} Used${r.root ? ` (${r.root})` : ""}`;
    const diskBot = (r.disk_total && r.disk_used !== undefined)
      ? `${VP.formatGiB(r.disk_total - r.disk_used)} Free`
      : "Free: Unavailable";
    setResCard("disk", `${r.disk.toFixed(1)}<small>%</small>`, diskTop, diskBot, snap.limits.disk);

    // Network Card
    const hasNet = r.net_down_bps !== undefined && r.net_down_bps !== null;
    VP.setBadge($("net-badge"), !m.online ? "Offline" : (hasNet ? "Active" : "Unavailable"), !m.online ? "offline" : (hasNet ? "healthy" : ""));
    $("net-down-val").textContent = m.online && hasNet ? VP.formatSpeed(r.net_down_bps) : "—";
    $("net-up-val").textContent = m.online && hasNet ? VP.formatSpeed(r.net_up_bps) : "—";
    $("net-rx-total").textContent = m.online && hasNet ? VP.formatBytes(r.net_rx_bytes) : "Unavailable";
    $("net-tx-total").textContent = m.online && hasNet ? VP.formatBytes(r.net_tx_bytes) : "Unavailable";
    const recentNet = (m.net_history || []).filter(p => p[0] >= snap.now - 60);
    VP.drawDualSparkline($("net-spark"), recentNet);

    // Section C: Chart
    if (!VP.state.chartPaused) {
      const cached = VP.state.historyCache;
      if (VP.state.chartMinutes > 15 && (!cached || cached.machine !== m.name ||
          cached.minutes !== VP.state.chartMinutes || snap.now - cached.end_ts >= 10)) {
        VP.fetchOverviewHistory().then(VP.drawOverviewChart);
      } else {
        VP.drawOverviewChart();
      }
    }

    // Section D: Aux widgets (throttled to ~5s)
    const nowMs = Date.now();
    if (nowMs - lastAuxFetchTs >= 4500) {
      lastAuxFetchTs = nowMs;
      VP.refreshOverviewWidgets(m.name);
    }
  };

  VP.refreshOverviewWidgets = async function (machineName) {
    const $ = VP.$;
    const snap = VP.state.snapshot;
    if (!snap) return;

    const m = VP.currentMachine();
    if (m) {
      const mRows = snap.machines.slice(0, 6).map(item =>
        `<tr><td><button class="table-link" data-pick-vm="${VP.esc(item.name)}">${VP.esc(item.name)}</button></td>` +
        `<td><span class="badge ${item.severity}">${item.online ? (item.alerts.length ? "High" : "Online") : "Offline"}</span></td>` +
        `<td>${item.online ? VP.pct(item.last.cpu) : "—"}</td>` +
        `<td>${item.online ? VP.pct(item.last.ram) : "—"}</td></tr>`
      ).join("");
      $("ov-machines-sysinfo").innerHTML =
        `<div class="table-wrap"><table><thead><tr><th>Machine</th><th>Status</th><th>CPU</th><th>RAM</th></tr></thead><tbody>${mRows}</tbody></table></div>` +
        `<div class="kv-grid">` +
        `<div class="kv-item"><span class="kv-key">Hostname</span><span class="kv-val">${VP.esc((m.meta && m.meta.hostname) || m.last.hostname || "Unavailable")}</span></div>` +
        `<div class="kv-item"><span class="kv-key">Architecture</span><span class="kv-val">${VP.esc((m.meta && m.meta.arch) || m.last.arch || "Unavailable")}</span></div>` +
        `</div>`;
      $("ov-machines-sysinfo").querySelectorAll("[data-pick-vm]").forEach(btn => {
        btn.onclick = () => VP.selectMachine(btn.dataset.pickVm);
      });
    }

    try {
      const [procRes, alertRes, recRes] = await Promise.all([
        VP.apiGet(`/api/processes?name=${encodeURIComponent(machineName)}&per_page=5&sort=cpu_pct&order=desc`),
        VP.apiGet(`/api/alerts?status=active`),
        VP.apiGet(`/api/recommendations?name=${encodeURIComponent(machineName)}`),
      ]);

      if (!procRes.available) {
        $("ov-processes-body").innerHTML = `<p class="card-subtitle">${VP.esc(procRes.reason || "Process list unavailable.")}</p>`;
      } else if (procRes.warming_up && (!procRes.top_cpu || !procRes.top_cpu.length)) {
        $("ov-processes-body").innerHTML = `<p class="card-subtitle">Collecting initial process snapshot…</p>`;
      } else if (!procRes.top_cpu || !procRes.top_cpu.length) {
        $("ov-processes-body").innerHTML = `<p class="card-subtitle">No process samples yet.</p>`;
      } else {
        const rows = procRes.top_cpu.slice(0, 5).map(p =>
          `<tr><td>${VP.esc(p.name)}</td><td>${p.pid}</td><td>${VP.pct(p.cpu_pct)}</td><td>${p.mem_mb.toFixed(1)} MB</td></tr>`
        ).join("");
        $("ov-processes-body").innerHTML =
          `<div class="table-wrap"><table><thead><tr><th>Process</th><th>PID</th><th>CPU %</th><th>Memory</th></tr></thead><tbody>${rows}</tbody></table></div>`;
      }

      const activeIncidents = (alertRes.incidents || []).slice(0, 5);
      if (!activeIncidents.length) {
        $("ov-alerts-body").innerHTML = `<p class="card-subtitle">No active alerts across monitored machines.</p>`;
      } else {
        const aRows = activeIncidents.map(inc =>
          `<tr><td><span class="badge ${VP.esc(inc.severity)}">${VP.esc(inc.severity)}</span></td>` +
          `<td>${VP.esc(inc.machine_name)}</td><td>${VP.esc(inc.resource.toUpperCase())}</td>` +
          `<td>${inc.resource === "connectivity" ? "Offline" : VP.pct(inc.last_value)}</td></tr>`
        ).join("");
        $("ov-alerts-body").innerHTML =
          `<div class="table-wrap"><table><thead><tr><th>Severity</th><th>Machine</th><th>Resource</th><th>Current</th></tr></thead><tbody>${aRows}</tbody></table></div>`;
      }

      const recs = recRes.recommendations || [];
      $("ov-recommendations-body").innerHTML = recs.map(rec =>
        `<div class="rec-item"><div class="rec-head"><span class="rec-title">${VP.esc(rec.title)}</span>` +
        `<span class="badge ${VP.esc(rec.severity)}">${VP.esc(rec.pattern)}</span></div>` +
        `<p class="rec-reason">${VP.esc(rec.reason)}</p>` +
        `<ul class="rec-actions">${rec.actions.map(a => `<li>${VP.esc(a)}</li>`).join("")}</ul></div>`
      ).join("") || `<p class="card-subtitle">No recommendations available.</p>`;
    } catch (e) {
      console.error(e);
    }
  };
})(window.VMPulse);
