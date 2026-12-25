"use strict";
window.VMPulse = window.VMPulse || {};

(function (VP) {
  function buildQuery() {
    const $ = VP.$;
    const machine = $("rep-machine").value;
    const range = $("rep-range").value;
    const params = new URLSearchParams({ name: machine });
    if (range === "custom") {
      const s = $("rep-start").value;
      const e = $("rep-end").value;
      const start = new Date(s).getTime() / 1000;
      const end = new Date(e).getTime() / 1000;
      if (!Number.isFinite(start) || !Number.isFinite(end) || start > end) return null;
      params.set("start", String(start));
      params.set("end", String(end));
    } else {
      params.set("minutes", range);
    }
    return params.toString();
  }

  VP.updateReportLinks = function () {
    const $ = VP.$;
    const machine = $("rep-machine").value;
    const qs = machine && buildQuery();
    if (!qs) {
      for (const id of ["rep-csv-btn", "rep-pdf-btn"]) {
        $(id).removeAttribute("href");
        $(id).setAttribute("aria-disabled", "true");
      }
      return;
    }
    $("rep-csv-btn").href = "/export.csv?" + qs;
    $("rep-pdf-btn").href = "/export.pdf?" + qs;
    $("rep-csv-btn").removeAttribute("aria-disabled");
    $("rep-pdf-btn").removeAttribute("aria-disabled");
  };

  VP.initReports = function () {
    const $ = VP.$;
    $("rep-range").onchange = () => {
      const isCustom = $("rep-range").value === "custom";
      $("rep-start-wrap").hidden = !isCustom;
      $("rep-end-wrap").hidden = !isCustom;
      VP.updateReportLinks();
    };
    ["rep-machine", "rep-start", "rep-end"].forEach(id => {
      $(id).onchange = () => VP.updateReportLinks();
    });
    $("rep-preview-btn").onclick = () => VP.loadReportPreview();
  };

  VP.syncReportsMachines = function () {
    const $ = VP.$;
    const snap = VP.state.snapshot;
    if (!snap || !snap.machines) return;
    const sel = $("rep-machine");
    const prev = sel.value || VP.state.selectedMachine;
    const names = snap.machines.map(m => m.name);
    sel.replaceChildren(...names.map(n => new Option(n, n)));
    if (names.includes(prev)) sel.value = prev;
    VP.updateReportLinks();
  };

  VP.loadReportPreview = async function () {
    const $ = VP.$;
    const machine = $("rep-machine").value;
    if (!machine) return;
    const qs = buildQuery();
    if (!qs) return VP.toast("Choose a valid start and end time.", "error");
    try {
      const data = await VP.apiGet("/api/analytics?" + qs);
      const st = data.stats;
      if (!st.has_data) {
        $("rep-preview-body").innerHTML = `<p class="card-subtitle">No telemetry samples recorded in this period for ${VP.esc(machine)}.</p>`;
        return;
      }
      $("rep-preview-body").innerHTML =
        `<div class="kv-grid">` +
        `<div class="kv-item"><span class="kv-key">Samples</span><span class="kv-val">${st.samples_count}</span></div>` +
        `<div class="kv-item"><span class="kv-key">Monitored Duration</span><span class="kv-val">${VP.formatDuration(st.monitored_duration_s)}</span></div>` +
        `<div class="kv-item"><span class="kv-key">CPU Avg / Peak</span><span class="kv-val">${VP.pct(st.cpu.avg)} / ${VP.pct(st.cpu.max)}</span></div>` +
        `<div class="kv-item"><span class="kv-key">RAM Avg / Peak</span><span class="kv-val">${VP.pct(st.ram.avg)} / ${VP.pct(st.ram.max)}</span></div>` +
        `<div class="kv-item"><span class="kv-key">Disk Avg / Peak</span><span class="kv-val">${VP.pct(st.disk.avg)} / ${VP.pct(st.disk.max)}</span></div>` +
        `<div class="kv-item"><span class="kv-key">Period Network RX / TX</span><span class="kv-val">${VP.formatBytes(st.network.period_rx_bytes)} / ${VP.formatBytes(st.network.period_tx_bytes)}</span></div>` +
        `</div>`;
    } catch (e) {
      VP.toast("Could not load preview.", "error");
    }
  };
})(window.VMPulse);
