"use strict";
window.VMPulse = window.VMPulse || {};

(function (VP) {
  let netMinutes = 15;
  let lastData = null;
  let pointerX = null;

  VP.initNetwork = function () {
    document.querySelectorAll("#network-ranges [data-nmin]").forEach(btn => {
      btn.onclick = () => {
        netMinutes = Number(btn.dataset.nmin);
        document.querySelectorAll("#network-ranges [data-nmin]").forEach(b => b.setAttribute("aria-pressed", b === btn));
        VP.loadNetwork();
      };
    });
    const svg = VP.$("network-chart");
    if (svg && svg.parentElement) {
      svg.parentElement.onpointermove = e => {
        pointerX = e.clientX - svg.parentElement.getBoundingClientRect().left;
        VP.drawNetworkPageChart();
      };
      svg.parentElement.onpointerleave = () => {
        pointerX = null;
        VP.drawNetworkPageChart();
      };
      if (window.ResizeObserver) {
        new ResizeObserver(() => { if (VP.state.activePage === "network") VP.drawNetworkPageChart(); }).observe(svg.parentElement);
      }
    }
  };

  VP.loadNetwork = async function () {
    const m = VP.currentMachine();
    if (!m) return;
    try {
      lastData = await VP.apiGet(`/api/network?name=${encodeURIComponent(m.name)}&minutes=${netMinutes}`);
      VP.renderNetwork();
    } catch (e) {
      console.error(e);
    }
  };

  VP.drawNetworkPageChart = function () {
    if (!lastData || !lastData.history || !lastData.history.length) {
      VP.$("network-chart").innerHTML = "";
      return;
    }
    const endTs = (VP.state.snapshot && VP.state.snapshot.now) || (Date.now() / 1000);
    const startTs = endTs - netMinutes * 60;
    VP.renderNetworkChart({
      svgId: "network-chart",
      tipId: "network-tip",
      points: lastData.history.map((p, i) => [...p, lastData.gap_before?.[i]]),
      startTs,
      endTs,
      pointerX,
    });
  };

  VP.renderNetwork = function () {
    const $ = VP.$;
    if (!lastData) return;
    const s = lastData.summary;
    const errIn = lastData.err_in ?? "Unavailable";
    const errOut = lastData.err_out ?? "Unavailable";
    const pktRx = lastData.packets_recv != null ? lastData.packets_recv.toLocaleString() : "Unavailable";
    const pktTx = lastData.packets_sent != null ? lastData.packets_sent.toLocaleString() : "Unavailable";

    $("network-kpis").innerHTML = [
      ["Current Transfer", `↓ ${VP.formatSpeed(s.current_down_bps)}`, `↑ ${VP.formatSpeed(s.current_up_bps)}`],
      ["Peak Speed (" + netMinutes + "m)", `↓ ${VP.formatSpeed(s.peak_down_bps)}`, `↑ ${VP.formatSpeed(s.peak_up_bps)}`],
      ["Average Speed (" + netMinutes + "m)", `↓ ${VP.formatSpeed(s.avg_down_bps)}`, `↑ ${VP.formatSpeed(s.avg_up_bps)}`],
      ["Period vs OS Cumulative", `Period: ${VP.formatBytes(s.period_rx_bytes)} ↓ / ${VP.formatBytes(s.period_tx_bytes)} ↑`, `OS Since Boot: ${VP.formatBytes(s.cumulative_rx_bytes)} ↓ / ${VP.formatBytes(s.cumulative_tx_bytes)} ↑`],
    ].map(([lbl, val, sub]) =>
      `<article class="card card-interactive"><span class="summary-label">${lbl}</span><div style="font-size:16px;font-weight:700;margin:6px 0">${VP.esc(val)}</div><span class="card-subtitle">${VP.esc(sub)}</span></article>`
    ).join("");

    const ifaces = lastData.interfaces;
    const pktLine = `<p class="card-subtitle" style="margin-bottom:10px">Cumulative Packets — RX: <strong>${VP.esc(pktRx)}</strong> · TX: <strong>${VP.esc(pktTx)}</strong> · Errors (in/out): <strong>${VP.esc(errIn)} / ${VP.esc(errOut)}</strong></p>`;
    if (!ifaces || !ifaces.length) {
      $("network-interfaces-body").innerHTML = pktLine + `<p class="card-subtitle">Per-interface breakdown is unavailable for this machine.</p>`;
    } else {
      $("network-interfaces-body").innerHTML = pktLine +
        `<div class="table-wrap"><table><thead><tr><th>Interface</th><th>Link</th><th>Speed</th><th>OS RX Bytes</th><th>OS TX Bytes</th><th>RX Packets</th><th>TX Packets</th><th>Errors</th></tr></thead><tbody>` +
        ifaces.map(nic =>
          `<tr><td><strong>${VP.esc(nic.name)}</strong></td>` +
          `<td><span class="badge ${nic.is_up === true ? "healthy" : (nic.is_up === false ? "offline" : "")}">${nic.is_up === true ? "Up" : (nic.is_up === false ? "Down" : "Unavailable")}</span></td>` +
          `<td>${nic.speed_mbps ? nic.speed_mbps + " Mbps" : "Unavailable"}</td>` +
          `<td>${VP.formatBytes(nic.rx_bytes)}</td><td>${VP.formatBytes(nic.tx_bytes)}</td>` +
          `<td>${nic.rx_packets.toLocaleString()}</td><td>${nic.tx_packets.toLocaleString()}</td>` +
          `<td>${nic.err_in} / ${nic.err_out}</td></tr>`
        ).join("") + `</tbody></table></div>`;
    }
    VP.drawNetworkPageChart();
  };
})(window.VMPulse);
