"use strict";
window.VMPulse = window.VMPulse || {};

(function (VP) {
  VP.$ = id => document.getElementById(id);

  VP.esc = function (str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  };

  VP.state = {
    snapshot: null,
    selectedMachine: localStorage.getItem("vmpulse_machine") || "",
    activePage: "overview",
    chartMinutes: 1,
    chartPaused: false,
    showThresholds: localStorage.getItem("vmpulse_show_thresholds") !== "0",
    enabledSeries: new Set(["cpu", "ram", "disk"]),
    historyCache: null,
    intervalSec: Number(document.body.dataset.interval) || 2,
    autoRefresh: true,
    mode: document.body.dataset.mode || "local",
    version: document.body.dataset.version || "2.0.0",
    themeMode: localStorage.getItem("vmpulse_theme") || "system",
    backoffSec: 0,
    disconnected: false,
  };

  VP.csrfToken = function () {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") || "" : "";
  };

  VP.apiGet = async function (url, timeoutMs = 6000) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetch(url, { cache: "no-store", signal: ctrl.signal });
      if (!res.ok) throw new Error("HTTP " + res.status);
      return await res.json();
    } finally {
      clearTimeout(timer);
    }
  };

  VP.apiPost = async function (url, body) {
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-VM-Pulse-CSRF": VP.csrfToken(),
      },
      body: JSON.stringify(body || {}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const msg = (data.errors && data.errors.join(" ")) || data.error || ("Request failed (" + res.status + ")");
      throw new Error(msg);
    }
    return data;
  };

  VP.toast = function (msg, kind = "success") {
    const box = VP.$("toast-container");
    if (!box) return;
    const el = document.createElement("div");
    el.className = "toast " + kind;
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => { el.remove(); }, 3800);
  };

  VP.pct = x => (x === null || x === undefined || Number.isNaN(Number(x))) ? "—" : Number(x).toFixed(1) + "%";

  VP.formatBytes = function (bytes) {
    if (bytes === null || bytes === undefined || bytes < 0) return "Unavailable";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let val = Number(bytes);
    for (let i = 0; i < units.length - 1; i++) {
      if (val < 1024) return (i === 0 ? Math.round(val) : val.toFixed(2)) + " " + units[i];
      val /= 1024;
    }
    return val.toFixed(2) + " TB";
  };

  VP.formatGiB = bytes => {
    if (bytes === null || bytes === undefined || bytes < 0) return "—";
    return (Number(bytes) / 1073741824).toFixed(2) + " GiB";
  };

  VP.formatGiBNum = bytes => {
    if (bytes === null || bytes === undefined || bytes < 0) return "—";
    return (Number(bytes) / 1073741824).toFixed(2);
  };

  VP.formatSpeed = function (bps) {
    if (bps === null || bps === undefined || bps < 0) return "Unavailable";
    const units = ["B/s", "KB/s", "MB/s", "GB/s"];
    let val = Number(bps);
    for (let i = 0; i < units.length - 1; i++) {
      if (val < 1024) return (i === 0 ? Math.round(val) : val.toFixed(1)) + " " + units[i];
      val /= 1024;
    }
    return val.toFixed(2) + " GB/s";
  };

  VP.formatClock = t => {
    if (!t) return "—";
    return new Date(t * 1000).toLocaleTimeString([], { hour12: false });
  };

  VP.formatDateTime = t => {
    if (!t) return "—";
    return new Date(t * 1000).toLocaleString();
  };

  VP.formatDuration = function (sec) {
    if (sec === null || sec === undefined || sec < 0) return "Unavailable";
    const s = Math.floor(sec);
    const d = Math.floor(s / 86400);
    const h = Math.floor((s % 86400) / 3600);
    const m = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    if (d > 0) return d + "d " + h + "h " + m + "m";
    if (h > 0) return h + "h " + m + "m " + rem + "s";
    if (m > 0) return m + "m " + rem + "s";
    return rem + "s";
  };

  VP.currentMachine = function () {
    const snap = VP.state.snapshot;
    if (!snap || !snap.machines || !snap.machines.length) return null;
    return snap.machines.find(m => m.name === VP.state.selectedMachine) || snap.machines[0];
  };

  VP.setBadge = function (el, label, style) {
    if (!el) return;
    el.className = "badge " + (style || "");
    el.textContent = label;
  };

  const SUN_SVG = '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4m11.4-11.4 1.4-1.4"/></svg>';
  const MOON_SVG = '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';

  VP.applyTheme = function (mode) {
    VP.state.themeMode = mode;
    localStorage.setItem("vmpulse_theme", mode);
    const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    const resolved = mode === "dark" || (mode === "system" && prefersDark) ? "dark" : "light";
    document.documentElement.dataset.theme = resolved;
    document.documentElement.dataset.themeMode = mode;

    // Moon icon when Light mode is active; Sun icon when Dark mode is active
    const iconHtml = resolved === "dark" ? SUN_SVG : MOON_SVG;
    const topIcon = VP.$("topbar-theme-icon");
    const sbIcon = VP.$("sidebar-theme-icon");
    if (topIcon) topIcon.innerHTML = iconHtml;
    if (sbIcon) sbIcon.innerHTML = iconHtml;

    const tipText = `Theme: ${mode === "system" ? "Auto (" + resolved + ")" : mode} (click to cycle)`;
    const topBtn = VP.$("topbar-theme-btn");
    const sbBtn = VP.$("sidebar-theme-btn");
    if (topBtn) topBtn.title = tipText;
    if (sbBtn) sbBtn.title = tipText;

    const lbl = VP.$("sidebar-theme-value");
    if (lbl) lbl.textContent = mode === "system" ? "Auto" : (mode === "dark" ? "Dark" : "Light");
    if (VP.redrawAllCharts) VP.redrawAllCharts();
  };

  VP.cycleTheme = function () {
    const order = ["system", "light", "dark"];
    const next = order[(order.indexOf(VP.state.themeMode) + 1) % order.length];
    VP.applyTheme(next);
    const sel = VP.$("set-theme");
    if (sel) sel.value = next;
  };
})(window.VMPulse);
