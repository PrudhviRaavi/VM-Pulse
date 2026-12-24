"use strict";
window.VMPulse = window.VMPulse || {};

(function (VP) {
  let page = 1;
  let order = "desc";
  let lastProcFetch = 0;

  VP.initProcesses = function () {
    const $ = VP.$;
    let searchTimer = null;
    $("proc-search").oninput = () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { page = 1; VP.loadProcesses(true); }, 180);
    };
    $("proc-status").onchange = () => { page = 1; VP.loadProcesses(true); };
    $("proc-sort").onchange = () => { page = 1; VP.loadProcesses(true); };
    $("proc-order-btn").onclick = () => {
      order = order === "desc" ? "asc" : "desc";
      $("proc-order-btn").textContent = order === "desc" ? "Desc" : "Asc";
      VP.loadProcesses(true);
    };
    $("proc-refresh-btn").onclick = () => VP.loadProcesses(true);
  };

  VP.loadProcesses = async function (force = false) {
    const $ = VP.$;
    const m = VP.currentMachine();
    if (!m) return;
    if (!force && Date.now() - lastProcFetch < 4800) return;
    lastProcFetch = Date.now();

    const q = encodeURIComponent($("proc-search").value.trim());
    const status = encodeURIComponent($("proc-status").value);
    const sort = encodeURIComponent($("proc-sort").value);

    try {
      const data = await VP.apiGet(
        `/api/processes?name=${encodeURIComponent(m.name)}&q=${q}&status=${status}&sort=${sort}&order=${order}&page=${page}&per_page=20`
      );
      if (data.cpu_convention) {
        $("proc-convention").textContent = `${data.cpu_convention} · Total observed: ${data.total_processes} · Refreshes every ~5s`;
      }

      if (!data.available) {
        $("processes-top-cards").innerHTML = "";
        $("proc-container").innerHTML =
          `<div class="empty-state"><h3>Guest Process Telemetry Disabled</h3>` +
          `<p class="card-subtitle">${VP.esc(data.reason || "Not reported by remote agent.")}</p>` +
          `<code>python agent.py --server ${VP.esc(location.origin)} --name ${VP.esc(m.name)} --enable-processes</code></div>`;
        return;
      }

      if (data.warming_up && (!data.processes || !data.processes.length)) {
        $("processes-top-cards").innerHTML = "";
        $("proc-container").innerHTML =
          `<div class="empty-state"><h3>Collecting Initial Process Snapshot…</h3>` +
          `<p class="card-subtitle">Process counters are priming in the background and will appear automatically in a few seconds.</p></div>`;
        return;
      }

      const renderMini = (title, list, metricKey) =>
        `<article class="card"><div class="card-header"><h2 class="card-title">${title}</h2></div>` +
        `<div class="table-wrap"><table><thead><tr><th>Process</th><th>PID</th><th>CPU %</th><th>RAM %</th><th>RAM MB</th></tr></thead><tbody>` +
        (list || []).map(p =>
          `<tr><td>${VP.esc(p.name)}</td><td>${p.pid}</td><td class="${metricKey === "cpu_pct" ? "table-link" : ""}">${VP.pct(p.cpu_pct)}</td>` +
          `<td class="${metricKey === "mem_pct" ? "table-link" : ""}">${VP.pct(p.mem_pct)}</td><td>${p.mem_mb.toFixed(1)}</td></tr>`
        ).join("") + `</tbody></table></div></article>`;

      $("processes-top-cards").innerHTML =
        renderMini("Top CPU Consumers", data.top_cpu, "cpu_pct") +
        renderMini("Top Memory Consumers", data.top_mem, "mem_pct");

      const rows = (data.processes || []).map(p =>
        `<tr><td><strong>${VP.esc(p.name)}</strong></td><td>${p.pid}</td><td>${VP.pct(p.cpu_pct)}</td>` +
        `<td>${VP.pct(p.mem_pct)}</td><td>${p.mem_mb.toFixed(1)} MB</td>` +
        `<td><span class="badge ${p.status === "running" ? "healthy" : ""}">${VP.esc(p.status)}</span></td>` +
        `<td>${p.threads}</td></tr>`
      ).join("") || `<tr><td colspan="7" class="card-subtitle">No processes match current filter.</td></tr>`;

      $("proc-container").innerHTML =
        `<div class="table-wrap"><table><thead><tr><th>Name</th><th>PID</th><th>CPU %</th><th>Memory %</th><th>Memory MB</th><th>Status</th><th>Threads</th></tr></thead>` +
        `<tbody>${rows}</tbody></table></div>` +
        `<div class="pagination"><span>Showing page ${data.page} of ${data.total_pages} (${data.filtered_total} matching processes)</span>` +
        `<div class="controls-bar"><button class="btn btn-sm" id="proc-prev" ${data.page <= 1 ? "disabled" : ""}>Previous</button>` +
        `<button class="btn btn-sm" id="proc-next" ${data.page >= data.total_pages ? "disabled" : ""}>Next</button></div></div>`;

      const prevBtn = $("proc-prev");
      const nextBtn = $("proc-next");
      if (prevBtn) prevBtn.onclick = () => { if (page > 1) { page--; VP.loadProcesses(true); } };
      if (nextBtn) nextBtn.onclick = () => { if (page < data.total_pages) { page++; VP.loadProcesses(true); } };
    } catch (e) {
      console.error(e);
    }
  };
})(window.VMPulse);
