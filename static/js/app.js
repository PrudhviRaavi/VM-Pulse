"use strict";
window.VMPulse = window.VMPulse || {};

(function (VP) {
  const PAGE_TITLES = {
    overview: "Overview",
    machines: "Machines",
    analytics: "Resource Analytics",
    processes: "Processes",
    network: "Network",
    alerts: "Alerts",
    reports: "Reports",
    settings: "Settings",
  };

  const RESOURCE_NAMES = { cpu: "CPU", ram: "Memory", disk: "Disk" };
  const CHECK_SVG = '<svg class="machine-option-check" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>';

  let pollTimer = null;
  let isFetching = false;
  let pickerOpen = false;
  let focusedIndex = -1;

  VP.navigate = function (page) {
    if (!PAGE_TITLES[page]) page = "overview";
    VP.state.activePage = page;
    document.body.classList.remove("sidebar-open");

    Object.keys(PAGE_TITLES).forEach(key => {
      const sec = VP.$("view-" + key);
      if (sec) sec.hidden = key !== page;
    });

    document.querySelectorAll(".nav-item[data-nav]").forEach(btn => {
      const active = btn.dataset.nav === page;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-current", active ? "page" : "false");
    });

    VP.$("page-title").textContent = PAGE_TITLES[page];
    if (history.replaceState) history.replaceState(null, "", "#" + page);
    VP.renderActivePage(true);
  };

  VP.selectMachine = function (name) {
    VP.state.selectedMachine = name;
    localStorage.setItem("vmpulse_machine", name);
    VP.state.historyCache = null;
    closeMachinePicker();
    renderMachinePicker();
    VP.updateTopbarExports();
    VP.renderActivePage(true);
  };

  function openMachinePicker() {
    const btn = VP.$("machine-picker-btn");
    const menu = VP.$("machine-picker-menu");
    const search = VP.$("machine-picker-search");
    if (!btn || !menu) return;
    pickerOpen = true;
    menu.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    renderMachinePickerOptions();
    if (search && !VP.$("machine-picker-search-wrap").hidden) {
      setTimeout(() => search.focus(), 10);
    }
  }

  function closeMachinePicker() {
    const btn = VP.$("machine-picker-btn");
    const menu = VP.$("machine-picker-menu");
    if (!btn || !menu) return;
    pickerOpen = false;
    focusedIndex = -1;
    menu.hidden = true;
    btn.setAttribute("aria-expanded", "false");
  }

  function renderMachinePicker() {
    const snap = VP.state.snapshot;
    const picker = VP.$("picker");
    const all = (snap && snap.machines) || [];
    picker.hidden = !all.length;
    if (!all.length) {
      closeMachinePicker();
      return;
    }

    const cur = VP.currentMachine();
    if (cur) {
      VP.state.selectedMachine = cur.name;
      VP.$("machine-picker-name").textContent = cur.name;
      VP.$("machine-picker-btn").title = `${cur.name} (${cur.online ? "Online" : "Offline"})`;
      const dot = VP.$("machine-picker-dot");
      dot.className = "status-dot " + (cur.online ? "online" : "offline");
    }

    // Show search input ONLY when more than 5 machines are connected
    VP.$("machine-picker-search-wrap").hidden = all.length <= 5;
    if (pickerOpen) {
      renderMachinePickerOptions();
    }
  }

  function renderMachinePickerOptions() {
    const snap = VP.state.snapshot;
    const all = (snap && snap.machines) || [];
    const list = VP.$("machine-picker-list");
    const q = (VP.$("machine-picker-search")?.value || "").trim().toLowerCase();
    const cur = VP.currentMachine();

    const filtered = all.filter(m => {
      if (!q) return true;
      const os = (m.meta && m.meta.os_version) || m.last.os || "";
      return m.name.toLowerCase().includes(q) || os.toLowerCase().includes(q);
    });

    if (!filtered.length) {
      list.innerHTML = `<div class="machine-option-meta" style="padding:8px 10px">No machines match "${VP.esc(q)}"</div>`;
      return;
    }

    list.innerHTML = filtered.map((m, idx) => {
      const osLabel = (m.meta && m.meta.os_version) || m.last.os || "Unavailable";
      const statusText = m.online ? "Online" : "Offline";
      const isSelected = cur && cur.name === m.name;
      const isFocused = idx === focusedIndex;
      return `<button type="button" role="option" aria-selected="${isSelected}" class="machine-option${isSelected ? " selected" : ""}${isFocused ? " focused" : ""}" data-opt-vm="${VP.esc(m.name)}">` +
        `<span class="status-dot ${m.online ? "online" : "offline"}" aria-hidden="true"></span>` +
        `<span class="machine-option-info">` +
          `<span class="machine-option-name">${VP.esc(m.name)}</span>` +
          `<span class="machine-option-meta">${VP.esc(osLabel)} • ${statusText}</span>` +
        `</span>` +
        `${isSelected ? CHECK_SVG : ""}` +
        `</button>`;
    }).join("");

    list.querySelectorAll("[data-opt-vm]").forEach(btn => {
      btn.onclick = () => VP.selectMachine(btn.dataset.optVm);
    });
  }

  VP.updateTopbarExports = function () {
    const $ = VP.$;
    const m = VP.currentMachine();
    const csv = $("quick-export-csv");
    const pdf = $("quick-export-pdf");
    if (!m || !m.history.length) {
      csv.removeAttribute("href");
      pdf.removeAttribute("href");
      csv.setAttribute("aria-disabled", "true");
      pdf.setAttribute("aria-disabled", "true");
    } else {
      csv.href = `/export.csv?name=${encodeURIComponent(m.name)}`;
      pdf.href = `/export.pdf?name=${encodeURIComponent(m.name)}&minutes=60`;
      csv.removeAttribute("aria-disabled");
      pdf.removeAttribute("aria-disabled");
    }
  };

  VP.renderActivePage = function (forceLoad = false) {
    const snap = VP.state.snapshot;
    if (!snap) return;

    const m = VP.currentMachine();
    const hasMachines = Boolean(m);
    const page = VP.state.activePage;

    VP.$("loading-skeleton").hidden = true;
    const showEmpty = !hasMachines && page !== "settings";
    VP.$("empty").hidden = !showEmpty;

    Object.keys(PAGE_TITLES).forEach(key => {
      const sec = VP.$("view-" + key);
      if (sec) sec.hidden = showEmpty || key !== page;
    });

    if (showEmpty) return;

    if (page === "overview" && m) VP.renderOverview();
    else if (page === "machines") VP.renderMachines();
    else if (page === "analytics" && m && forceLoad) VP.loadAnalytics();
    else if (page === "processes" && m) VP.loadProcesses(forceLoad);
    else if (page === "network" && m && forceLoad) VP.loadNetwork();
    else if (page === "alerts" && forceLoad) VP.loadAlerts();
    else if (page === "reports") { VP.syncReportsMachines(); if (forceLoad) VP.loadReportPreview(); }
    else if (page === "settings" && forceLoad) VP.loadSettings();
  };

  VP.redrawAllCharts = function () {
    if (VP.state.activePage === "overview") VP.drawOverviewChart();
    else if (VP.state.activePage === "analytics") VP.drawAnalyticsCharts();
    else if (VP.state.activePage === "network") VP.drawNetworkPageChart();
  };

  function updateGlobalChrome() {
    const $ = VP.$;
    const snap = VP.state.snapshot;
    if (!snap) return;
    VP.state.intervalSec = Number(snap.sampling_interval) || VP.state.intervalSec;
    VP.state.autoRefresh = Boolean(snap.auto_refresh);

    renderMachinePicker();

    const m = VP.currentMachine();
    if (!m) {
      VP.setBadge($("connection"), "Waiting", "compact-live offline");
      $("last-updated").textContent = "No readings yet";
      $("message").hidden = true;
    } else {
      VP.setBadge($("connection"), m.online ? "Live" : "Offline", m.online ? "compact-live healthy" : "compact-live offline");
      $("last-updated").textContent = "Updated " + VP.formatClock(m.last.t);

      if (!m.online) {
        $("message").hidden = false;
        $("message").className = "banner";
        $("message-title").textContent = `Offline • ${m.name}`;
        $("message-text").textContent = "Machine stopped reporting. Check the VM, agent, and host-only network.";
        $("message-action").hidden = false;
        $("message-action").dataset.alertMachine = m.name;
      } else if (m.alerts.length) {
        $("message").hidden = false;
        const isCrit = m.severity === "critical";
        $("message").className = isCrit ? "banner critical" : "banner";
        $("message-title").textContent = `${isCrit ? "Critical" : "Warning"} • ${m.name}`;
        if (m.alerts.length === 1) {
          const k = m.alerts[0];
          $("message-text").textContent = `${RESOURCE_NAMES[k] || k.toUpperCase()} usage is ${VP.pct(m.last[k])}, exceeding the ${snap.limits[k]}% threshold.`;
        } else {
          $("message-text").textContent = m.alerts
            .map(k => `${RESOURCE_NAMES[k] || k.toUpperCase()} ${VP.pct(m.last[k])} (>${snap.limits[k]}%)`)
            .join(" · ");
        }
        $("message-action").hidden = false;
        $("message-action").dataset.alertMachine = m.name;
      } else {
        $("message").hidden = true;
      }
    }

    const alertCount = Number(snap.active_alert_count || 0);
    const bellBtn = $("topbar-alerts-btn");
    const countPill = $("topbar-alert-count");
    countPill.textContent = alertCount;
    countPill.hidden = alertCount === 0;
    const alertDesc = alertCount === 0 ? "Alerts (0 active)" : `Alerts (${alertCount} active)`;
    bellBtn.title = alertDesc;
    bellBtn.setAttribute("aria-label", alertDesc);

    const sbBadge = $("sidebar-alert-badge");
    sbBadge.hidden = alertCount === 0;
    sbBadge.textContent = alertCount;

    VP.updateTopbarExports();
  }

  async function poll() {
    if (isFetching) return;
    if (document.hidden && VP.state.snapshot) {
      scheduleNextPoll();
      return;
    }
    isFetching = true;
    try {
      const snap = await VP.apiGet("/api/status", 5000);
      VP.state.snapshot = snap;
      VP.state.disconnected = false;
      VP.state.backoffSec = 0;
      updateGlobalChrome();
      VP.renderActivePage(false);
    } catch (err) {
      console.error(err);
      VP.state.disconnected = true;
      VP.state.backoffSec = VP.state.backoffSec ? Math.min(16, VP.state.backoffSec * 2) : 2;
      VP.setBadge(VP.$("connection"), "Disconnected", "compact-live critical");
      VP.$("message").hidden = false;
      VP.$("message").className = "banner critical";
      VP.$("message-title").textContent = "Disconnected";
      VP.$("message-text").textContent = `Dashboard server unreachable. Retrying in ${VP.state.backoffSec}s…`;
      VP.$("message-action").hidden = true;
    } finally {
      isFetching = false;
      scheduleNextPoll();
    }
  }

  function scheduleNextPoll() {
    clearTimeout(pollTimer);
    if (!VP.state.autoRefresh && VP.state.snapshot) return;
    const waitMs = (VP.state.backoffSec || VP.state.intervalSec || 2) * 1000;
    pollTimer = setTimeout(poll, waitMs);
  }

  function bindGlobalUI() {
    const $ = VP.$;
    if ($("address")) $("address").textContent = location.origin;

    // Sidebar collapse persistence
    if (localStorage.getItem("vmpulse_sidebar_collapsed") === "1") {
      document.body.classList.add("sidebar-collapsed");
    }
    $("desktop-collapse-btn").onclick = () => {
      const collapsed = document.body.classList.toggle("sidebar-collapsed");
      localStorage.setItem("vmpulse_sidebar_collapsed", collapsed ? "1" : "0");
      setTimeout(VP.redrawAllCharts, 220);
    };
    $("mobile-menu-btn").onclick = () => document.body.classList.add("sidebar-open");
    $("sidebar-backdrop").onclick = () => document.body.classList.remove("sidebar-open");

    // Navigation
    document.querySelectorAll(".nav-item[data-nav]").forEach(btn => {
      btn.onclick = () => VP.navigate(btn.dataset.nav);
    });
    document.querySelectorAll("[data-goto]").forEach(btn => {
      btn.onclick = () => VP.navigate(btn.dataset.goto);
    });
    $("topbar-alerts-btn").onclick = () => VP.navigate("alerts");
    $("message-action").onclick = () => {
      const targetMachine = $("message-action").dataset.alertMachine;
      const filterEl = $("alert-filter-machine");
      if (filterEl && targetMachine) {
        if (![...filterEl.options].some(o => o.value === targetMachine)) {
          filterEl.add(new Option(targetMachine, targetMachine));
        }
        filterEl.value = targetMachine;
      }
      VP.navigate("alerts");
    };
    $("quick-open-reports").onclick = () => {
      $("export-menu").hidden = true;
      $("export-menu-btn").setAttribute("aria-expanded", "false");
      VP.navigate("reports");
    };

    // Custom Machine Picker events
    $("machine-picker-btn").onclick = e => {
      e.stopPropagation();
      if (pickerOpen) closeMachinePicker();
      else {
        $("export-menu").hidden = true;
        $("export-menu-btn").setAttribute("aria-expanded", "false");
        openMachinePicker();
      }
    };
    $("machine-picker-menu").onclick = e => e.stopPropagation();
    $("machine-picker-search").oninput = () => {
      focusedIndex = 0;
      renderMachinePickerOptions();
    };
    $("picker").onkeydown = e => {
      const opts = [...$("machine-picker-list").querySelectorAll("[data-opt-vm]")];
      if (e.key === "Escape") {
        if (pickerOpen) {
          e.preventDefault();
          closeMachinePicker();
          $("machine-picker-btn").focus();
        }
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        if (!pickerOpen) { openMachinePicker(); focusedIndex = 0; renderMachinePickerOptions(); }
        else if (opts.length) { focusedIndex = (focusedIndex + 1) % opts.length; renderMachinePickerOptions(); }
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        if (pickerOpen && opts.length) { focusedIndex = (focusedIndex - 1 + opts.length) % opts.length; renderMachinePickerOptions(); }
      } else if (e.key === "Home" && pickerOpen && opts.length) {
        e.preventDefault(); focusedIndex = 0; renderMachinePickerOptions();
      } else if (e.key === "End" && pickerOpen && opts.length) {
        e.preventDefault(); focusedIndex = opts.length - 1; renderMachinePickerOptions();
      } else if (e.key === "Enter" && pickerOpen && focusedIndex >= 0 && opts[focusedIndex]) {
        e.preventDefault();
        VP.selectMachine(opts[focusedIndex].dataset.optVm);
      }
    };

    // Export dropdown
    $("export-menu-btn").onclick = e => {
      e.stopPropagation();
      closeMachinePicker();
      const menu = $("export-menu");
      menu.hidden = !menu.hidden;
      $("export-menu-btn").setAttribute("aria-expanded", String(!menu.hidden));
    };

    document.addEventListener("click", () => {
      closeMachinePicker();
      if ($("export-menu")) {
        $("export-menu").hidden = true;
        $("export-menu-btn").setAttribute("aria-expanded", "false");
      }
    });
    document.addEventListener("keydown", e => {
      if (e.key === "Escape") {
        closeMachinePicker();
        if ($("export-menu")) {
          $("export-menu").hidden = true;
          $("export-menu-btn").setAttribute("aria-expanded", "false");
        }
      }
    });

    // Theme controls
    $("topbar-theme-btn").onclick = VP.cycleTheme;
    $("sidebar-theme-btn").onclick = VP.cycleTheme;
    VP.applyTheme(VP.state.themeMode);
    setTimeout(() => document.documentElement.classList.add("theme-ready"), 50);

    if (window.matchMedia) {
      window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
        if (VP.state.themeMode === "system") VP.applyTheme("system");
      });
    }

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) poll();
    });
    window.addEventListener("resize", VP.redrawAllCharts);
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindGlobalUI();
    VP.initOverview();
    VP.initMachines();
    VP.initAnalytics();
    VP.initProcesses();
    VP.initNetwork();
    VP.initAlerts();
    VP.initReports();
    VP.initSettings();

    const hash = (location.hash || "#overview").slice(1);
    VP.navigate(PAGE_TITLES[hash] ? hash : "overview");
    poll();
  });
})(window.VMPulse);
