"use strict";
window.VMPulse = window.VMPulse || {};

(function (VP) {
  VP.initAlerts = function () {
    ["alert-filter-machine", "alert-filter-resource", "alert-filter-severity", "alert-filter-status"].forEach(id => {
      const el = VP.$(id);
      if (el) el.onchange = () => VP.loadAlerts();
    });
  };

  VP.loadAlerts = async function () {
    const $ = VP.$;
    const snap = VP.state.snapshot;
    if (snap && snap.machines) {
      const sel = $("alert-filter-machine");
      const prev = sel.value;
      const names = snap.machines.map(m => m.name);
      sel.replaceChildren(new Option("All machines", ""), ...names.map(n => new Option(n, n)));
      if (names.includes(prev)) sel.value = prev;
    }

    const params = new URLSearchParams();
    if ($("alert-filter-machine").value) params.set("machine", $("alert-filter-machine").value);
    if ($("alert-filter-resource").value) params.set("resource", $("alert-filter-resource").value);
    if ($("alert-filter-severity").value) params.set("severity", $("alert-filter-severity").value);
    if ($("alert-filter-status").value) params.set("status", $("alert-filter-status").value);

    try {
      const data = await VP.apiGet("/api/alerts?" + params.toString());
      const lim = data.limits || { cpu: 80, ram: 85, disk: 90 };
      $("alerts-rule-summary").textContent =
        `Active thresholds: CPU ${lim.cpu}%, RAM ${lim.ram}%, Disk ${lim.disk}%. Acknowledging an alert records operator review without resolving the underlying threshold breach.`;

      const list = data.incidents || [];
      if (!list.length) {
        $("alerts-table-body").innerHTML = `<p class="card-subtitle">No alert incidents match the selected filters.</p>`;
        return;
      }

      $("alerts-table-body").innerHTML =
        `<div class="table-wrap"><table><thead><tr><th>Severity</th><th>Status</th><th>Machine</th><th>Resource</th><th>Observed / Peak</th><th>Threshold</th><th>Started</th><th>Resolved</th><th>Duration</th><th>Action</th></tr></thead><tbody>` +
        list.map(inc => {
          const isConn = inc.resource === "connectivity";
          const valStr = isConn ? "Offline" : `${VP.pct(inc.last_value)} (peak ${VP.pct(inc.peak_value)})`;
          const thrStr = isConn ? `${inc.threshold}s stale` : `${inc.threshold}%`;
          const statusLabel = inc.status === "resolved" ? "Resolved" : (inc.stale_paused ? "Active (Machine Offline)" : "Active");
          const ackBtn = inc.acknowledged
            ? `<span class="badge">Ack ${VP.formatClock(inc.ack_ts)}</span>`
            : (inc.status === "active"
                ? `<button class="btn btn-sm" data-ack-id="${inc.id}">Acknowledge</button>`
                : `<span class="card-subtitle">—</span>`);
          return `<tr>` +
            `<td><span class="badge ${VP.esc(inc.severity)}">${VP.esc(inc.severity)}</span></td>` +
            `<td>${VP.esc(statusLabel)}</td>` +
            `<td><strong>${VP.esc(inc.machine_name)}</strong></td>` +
            `<td>${VP.esc(inc.resource.toUpperCase())}</td>` +
            `<td>${VP.esc(valStr)}</td>` +
            `<td>${VP.esc(thrStr)}</td>` +
            `<td>${VP.formatDateTime(inc.start_ts)}</td>` +
            `<td>${inc.end_ts ? VP.formatDateTime(inc.end_ts) : "Ongoing"}</td>` +
            `<td>${VP.formatDuration(inc.duration_s)}</td>` +
            `<td>${ackBtn}</td>` +
            `</tr>`;
        }).join("") + `</tbody></table></div>`;

      $("alerts-table-body").querySelectorAll("[data-ack-id]").forEach(btn => {
        btn.onclick = async () => {
          try {
            await VP.apiPost(`/api/alerts/${btn.dataset.ackId}/acknowledge`, {});
            VP.toast("Alert acknowledged.");
            VP.loadAlerts();
          } catch (err) {
            VP.toast(err.message, "error");
          }
        };
      });
    } catch (e) {
      console.error(e);
    }
  };
})(window.VMPulse);
