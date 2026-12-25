"use strict";
window.VMPulse = window.VMPulse || {};

(function (VP) {
  let rangeMin = 60;
  let customStart = null;
  let customEnd = null;
  let lastData = null;
  let resPointerX = null;
  let netPointerX = null;

  VP.initAnalytics = function () {
    const $ = VP.$;
    document.querySelectorAll("#analytics-ranges [data-amin]").forEach(btn => {
      btn.onclick = () => {
        document.querySelectorAll("#analytics-ranges [data-amin]").forEach(b => b.setAttribute("aria-pressed", b === btn));
        const val = btn.dataset.amin;
        if (val === "custom") {
          $("analytics-custom-row").hidden = false;
        } else {
          $("analytics-custom-row").hidden = true;
          customStart = customEnd = null;
          rangeMin = Number(val);
          VP.loadAnalytics();
        }
      };
    });

    $("analytics-apply-custom").onclick = () => {
      const s = $("analytics-start").value;
      const e = $("analytics-end").value;
      if (!s || !e) { VP.toast("Choose both start and end timestamps.", "error"); return; }
      const st = new Date(s).getTime() / 1000;
      const en = new Date(e).getTime() / 1000;
      if (en <= st) { VP.toast("End time must be after start time.", "error"); return; }
      customStart = st;
      customEnd = en;
      VP.loadAnalytics();
    };

    $("analytics-refresh-btn").onclick = () => VP.loadAnalytics();

    const rSvg = $("analytics-res-chart");
    const nSvg = $("analytics-net-chart");
    if (rSvg && rSvg.parentElement) {
      rSvg.parentElement.onpointermove = e => { resPointerX = e.clientX - rSvg.parentElement.getBoundingClientRect().left; VP.drawAnalyticsCharts(); };
      rSvg.parentElement.onpointerleave = () => { resPointerX = null; VP.drawAnalyticsCharts(); };
      if (window.ResizeObserver) {
        new ResizeObserver(() => { if (VP.state.activePage === "analytics") VP.drawAnalyticsCharts(); }).observe(rSvg.parentElement);
      }
    }
    if (nSvg && nSvg.parentElement) {
      nSvg.parentElement.onpointermove = e => { netPointerX = e.clientX - nSvg.parentElement.getBoundingClientRect().left; VP.drawAnalyticsCharts(); };
      nSvg.parentElement.onpointerleave = () => { netPointerX = null; VP.drawAnalyticsCharts(); };
      if (window.ResizeObserver) {
        new ResizeObserver(() => { if (VP.state.activePage === "analytics") VP.drawAnalyticsCharts(); }).observe(nSvg.parentElement);
      }
    }
  };

  VP.loadAnalytics = async function () {
    const m = VP.currentMachine();
    if (!m) return;
    let url = `/api/analytics?name=${encodeURIComponent(m.name)}&minutes=${rangeMin}`;
    if (customStart !== null && customEnd !== null) {
      url = `/api/analytics?name=${encodeURIComponent(m.name)}&start=${customStart}&end=${customEnd}`;
    }
    try {
      lastData = await VP.apiGet(url);
      VP.renderAnalytics();
    } catch (e) {
      console.error(e);
    }
  };

  VP.drawAnalyticsCharts = function () {
    if (!lastData || !lastData.series || !lastData.series.length) {
      VP.$("analytics-res-chart").innerHTML = "";
      VP.$("analytics-net-chart").innerHTML = "";
      VP.renderChartStatsBar("analytics-res-stats", [], true, 60);
      return;
    }
    const enabled = new Set(["cpu", "ram", "disk"]);
    const m = VP.currentMachine();
    const isOnline = Boolean(m && m.name === lastData.machine && m.online);
    const curLast = m && m.name === lastData.machine ? m.last : null;
    const span = Math.max(1, lastData.end_ts - lastData.start_ts);
    const stats = VP.computeSeriesStats(lastData.series, enabled, curLast, isOnline);
    VP.renderChartStatsBar("analytics-res-stats", stats, isOnline, span);

    VP.renderPercentChart({
      svgId: "analytics-res-chart",
      tipId: "analytics-res-tip",
      points: lastData.series,
      startTs: lastData.start_ts,
      endTs: lastData.end_ts,
      enabledKeys: enabled,
      limits: lastData.limits,
      criticalLimits: lastData.critical_limits || null,
      showThresholds: VP.state.showThresholds,
      showPeaks: true,
      online: isOnline,
      staleSec: 10,
      pointerX: resPointerX,
    });
    const netPts = lastData.series.map(r => [r.ts, r.net_down_bps, r.net_up_bps, r.gap_before]);
    VP.renderNetworkChart({
      svgId: "analytics-net-chart",
      tipId: "analytics-net-tip",
      points: netPts,
      startTs: lastData.start_ts,
      endTs: lastData.end_ts,
      pointerX: netPointerX,
    });
  };

  VP.renderAnalytics = function () {
    const $ = VP.$;
    if (!lastData) return;
    const st = lastData.stats;
    if (!st.has_data) {
      $("analytics-kpis").innerHTML = `<article class="card" style="grid-column:1/-1"><p class="card-subtitle">No historical telemetry recorded in SQLite for this machine and time range.</p></article>`;
      $("analytics-breakdown").innerHTML = `<p class="card-subtitle">No data available.</p>`;
      VP.drawAnalyticsCharts();
      return;
    }

    const totalBreaches = st.cpu.breaches + st.ram.breaches + st.disk.breaches;
    $("analytics-kpis").innerHTML = [
      ["CPU Avg / Peak", `${VP.pct(st.cpu.avg)} / ${VP.pct(st.cpu.max)}`, `Min ${VP.pct(st.cpu.min)}`],
      ["RAM Avg / Peak", `${VP.pct(st.ram.avg)} / ${VP.pct(st.ram.max)}`, `Min ${VP.pct(st.ram.min)}`],
      ["Monitored Time", VP.formatDuration(st.monitored_duration_s), `${st.samples_count} samples (offline excluded)`],
      ["Threshold Breaches", totalBreaches, `Disk change: ${st.disk_trend_delta_pct >= 0 ? "+" : ""}${st.disk_trend_delta_pct}%`],
    ].map(([lbl, val, sub]) =>
      `<article class="card card-interactive"><span class="summary-label">${lbl}</span><div class="metric-value" style="font-size:24px;margin:6px 0">${val}</div><span class="card-subtitle">${sub}</span></article>`
    ).join("");

    $("analytics-breakdown").innerHTML =
      `<div class="table-wrap"><table><thead><tr><th>Resource</th><th>Average</th><th>Minimum</th><th>Maximum</th><th>Breach Incidents</th><th>Time Above Threshold</th></tr></thead><tbody>` +
      [["CPU", st.cpu], ["RAM", st.ram], ["Disk", st.disk]].map(([name, m]) =>
        `<tr><td><strong>${name}</strong></td><td>${VP.pct(m.avg)}</td><td>${VP.pct(m.min)}</td><td>${VP.pct(m.max)}</td>` +
        `<td>${m.breaches}</td><td>${VP.formatDuration(m.time_above_s)}</td></tr>`
      ).join("") + `</tbody></table></div>`;

    VP.drawAnalyticsCharts();
  };
})(window.VMPulse);
