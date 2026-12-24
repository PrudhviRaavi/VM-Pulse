"use strict";
window.VMPulse = window.VMPulse || {};

(function (VP) {
  VP.initSettings = function () {
    const $ = VP.$;
    $("set-theme").onchange = e => VP.applyTheme(e.target.value);
    $("set-sidebar-collapsed").onchange = e => {
      const collapsed = e.target.value === "collapsed";
      document.body.classList.toggle("sidebar-collapsed", collapsed);
      localStorage.setItem("vmpulse_sidebar_collapsed", collapsed ? "1" : "0");
    };

    $("settings-form").onsubmit = async e => {
      e.preventDefault();
      const payload = {
        theme: $("set-theme").value,
        sampling_interval: Number($("set-interval").value),
        default_range_minutes: Number($("set-default-range").value),
        auto_refresh: $("set-auto-refresh").checked,
        cpu_threshold: Number($("set-cpu").value),
        ram_threshold: Number($("set-ram").value),
        disk_threshold: Number($("set-disk").value),
        retention_days: Number($("set-retention").value),
      };
      try {
        const res = await VP.apiPost("/api/settings", payload);
        VP.applySettingsToRuntime(res.settings);
        VP.toast("Settings saved and applied.");
        VP.loadSettings();
      } catch (err) {
        VP.toast(err.message, "error");
      }
    };

    $("set-reset-btn").onclick = async () => {
      try {
        const res = await VP.apiPost("/api/settings/reset", {});
        VP.applySettingsToRuntime(res.settings);
        VP.toast("Settings reset to defaults.");
        VP.loadSettings();
      } catch (err) {
        VP.toast(err.message, "error");
      }
    };

    $("set-export-all-btn").onclick = () => {
      const m = VP.currentMachine();
      if (!m) { VP.toast("No machine selected.", "error"); return; }
      const days = Number($("set-retention").value) || 7;
      window.location.href = `/export.csv?name=${encodeURIComponent(m.name)}&minutes=${days * 1440}`;
    };
  };

  VP.applySettingsToRuntime = function (s) {
    if (!s) return;
    VP.state.intervalSec = Number(s.sampling_interval) || 2;
    VP.state.autoRefresh = Boolean(s.auto_refresh);
    VP.applyTheme(s.theme || "system");
  };

  VP.loadSettings = async function () {
    const $ = VP.$;
    try {
      const data = await VP.apiGet("/api/settings");
      const s = data.settings;
      const appInfo = data.app;
      const db = data.db;

      $("set-theme").value = localStorage.getItem("vmpulse_theme") || s.theme || "system";
      $("set-sidebar-collapsed").value = document.body.classList.contains("sidebar-collapsed") ? "collapsed" : "expanded";
      $("set-interval").value = s.sampling_interval;
      $("set-default-range").value = String(s.default_range_minutes);
      $("set-auto-refresh").checked = Boolean(s.auto_refresh);
      $("set-cpu").value = s.cpu_threshold;
      $("set-ram").value = s.ram_threshold;
      $("set-disk").value = s.disk_threshold;
      $("set-retention").value = s.retention_days;

      if (appInfo.mode === "receiver") {
        $("set-interval-label").textContent = "Dashboard Refresh Interval (seconds)";
        $("set-interval-hint").textContent = "Controls browser poll frequency (remote agents sample at their configured 2s interval).";
      } else {
        $("set-interval-label").textContent = "Sampling & Refresh Interval (seconds)";
        $("set-interval-hint").textContent = "Applies to local psutil sampler and dashboard refresh (1–60s).";
      }

      const ovKeys = Object.keys(data.cli_overrides || {});
      if (ovKeys.length) {
        $("cli-override-note").hidden = false;
        $("cli-override-note").textContent =
          "Startup CLI override active for: " + ovKeys.map(k => `--${k} ${data.cli_overrides[k]}`).join(", ") +
          ". Saving updates the active runtime and database.";
      } else {
        $("cli-override-note").hidden = true;
      }

      $("set-db-stats").textContent =
        `${VP.formatBytes(db.size_bytes)} · ${db.readings_count.toLocaleString()} readings · ${db.alerts_count} alert records`;

      $("set-app-info").innerHTML = [
        ["Application Version", appInfo.version],
        ["Monitoring Mode", appInfo.mode === "receiver" ? "Multi-VM receiver" : "Local monitor"],
        ["Server Status", VP.state.disconnected ? "Disconnected" : "Running"],
        ["Python Runtime", appInfo.python_version],
        ["Technology Stack", (appInfo.stack || []).join(", ")],
      ].map(([k, v]) =>
        `<div class="kv-item"><span class="kv-key">${VP.esc(k)}</span><span class="kv-val">${VP.esc(String(v))}</span></div>`
      ).join("");
    } catch (e) {
      console.error(e);
    }
  };
})(window.VMPulse);
