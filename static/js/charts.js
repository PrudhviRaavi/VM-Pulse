"use strict";
window.VMPulse = window.VMPulse || {};

(function (VP) {
  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function buildPath(points, xFn, yFn, staleSec) {
    let d = "";
    let prev = null;
    for (const p of points) {
      if (p[1] === null || p[1] === undefined) {
        prev = null;
        continue;
      }
      // Bucket spacing can exceed STALE even when all raw samples were contiguous.
      const gap = !prev || (p[2] ?? (p[0] - prev[0] >= staleSec));
      d += (gap ? "M" : "L") + xFn(p[0]).toFixed(1) + " " + yFn(p[1]).toFixed(1);
      // Round caps make an isolated sample visible without extending it in time.
      if (gap) d += "l0 0";
      prev = p;
    }
    return d;
  }

  function clampTooltipLeft(tip, boxWidth, anchorX) {
    const tipW = tip.offsetWidth || 150;
    let left = anchorX > boxWidth / 2 ? anchorX - tipW - 14 : anchorX + 14;
    if (left + tipW > boxWidth - 8) left = Math.max(8, boxWidth - tipW - 8);
    if (left < 8) left = 8;
    return left;
  }

  VP.drawSparkline = function (svgEl, points, colorVar, maxVal = 100) {
    if (!svgEl) return;
    if (!points || !points.length) {
      svgEl.innerHTML = "";
      return;
    }
    const w = 106, h = 40, pad = 3.5;
    const tEnd = points[points.length - 1][0];
    const tStart = Math.min(tEnd - 60, points[0][0]);
    const span = Math.max(10, tEnd - tStart);
    const xFn = t => pad + ((t - tStart) / span) * (w - pad * 2);
    const yFn = v => h - pad - (Math.min(maxVal, Math.max(0, v)) / (maxVal || 1)) * (h - pad * 2);
    const color = cssVar(colorVar) || "#0D9488";
    const path = buildPath(points, xFn, yFn, 10);
    if (!path) { svgEl.innerHTML = ""; return; }
    const last = points[points.length - 1];
    svgEl.innerHTML =
      `<path d="${path}" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>` +
      `<circle cx="${xFn(last[0]).toFixed(1)}" cy="${yFn(last[1]).toFixed(1)}" r="2.8" fill="${color}"/>`;
  };

  VP.drawDualSparkline = function (svgEl, netPoints) {
    if (!svgEl) return;
    if (!netPoints || !netPoints.length) {
      svgEl.innerHTML = "";
      return;
    }
    const w = 106, h = 40, pad = 3.5;
    const tEnd = netPoints[netPoints.length - 1][0];
    const tStart = Math.min(tEnd - 60, netPoints[0][0]);
    const span = Math.max(10, tEnd - tStart);
    const maxRate = Math.max(1024, ...netPoints.map(p => Math.max(p[1] || 0, p[2] || 0)));
    const xFn = t => pad + ((t - tStart) / span) * (w - pad * 2);
    const yFn = v => h - pad - (Math.max(0, v) / maxRate) * (h - pad * 2);
    const downColor = cssVar("--net-down");
    const upColor = cssVar("--net-up");
    const pDown = buildPath(netPoints.map(p => [p[0], p[1]]), xFn, yFn, 10);
    const pUp = buildPath(netPoints.map(p => [p[0], p[2]]), xFn, yFn, 10);
    svgEl.innerHTML =
      `<path d="${pDown}" fill="none" stroke="${downColor}" stroke-width="1.8" stroke-linecap="round"/>` +
      `<path d="${pUp}" fill="none" stroke="${upColor}" stroke-width="1.6" stroke-linecap="round" stroke-dasharray="3 2"/>`;
  };

  VP.renderPercentChart = function ({
    svgId,
    tipId,
    points,
    startTs,
    endTs,
    enabledKeys,
    limits,
    showThresholds = true,
    staleSec = 10,
    pointerX = null,
  }) {
    const svg = VP.$(svgId);
    const tip = VP.$(tipId);
    if (!svg) return;
    const width = svg.clientWidth || 640;
    const height = svg.clientHeight || 240;
    const hasThr = Boolean(showThresholds && limits);
    const left = 44, right = width - (hasThr ? 60 : 20), top = 14, bottom = height - 28;
    const span = Math.max(1, endTs - startTs);
    const x = t => left + ((t - startTs) / span) * (right - left);
    const y = v => bottom - (Math.min(100, Math.max(0, v)) / 100) * (bottom - top);

    const gridColor = cssVar("--chart-grid");
    const axisColor = cssVar("--chart-axis");
    const crossColor = cssVar("--chart-crosshair");
    const cardBg = cssVar("--card");

    let markup = "";
    for (let n = 0; n <= 100; n += 25) {
      const yy = y(n).toFixed(1);
      markup += `<line x1="${left}" x2="${right}" y1="${yy}" y2="${yy}" stroke="${gridColor}" stroke-dasharray="${n === 0 ? "none" : "3 3"}"/>`;
      markup += `<text x="6" y="${Number(yy) + 4}" font-size="11" fill="${axisColor}">${n}%</text>`;
    }

    const ticks = width > 700 ? 6 : width > 420 ? 4 : 2;
    for (let i = 0; i <= ticks; i++) {
      const t = startTs + (span * i) / ticks;
      const xx = x(t).toFixed(1);
      const lbl = span > 86400 ? new Date(t * 1000).toLocaleDateString([], { month: "short", day: "numeric" }) : VP.formatClock(t);
      const anchor = i === 0 ? "start" : (i === ticks ? "end" : "middle");
      markup += `<text x="${xx}" y="${height - 6}" text-anchor="${anchor}" font-size="11" fill="${axisColor}">${lbl}</text>`;
    }

    const seriesDefs = [
      { key: "cpu", idx: 1, label: "CPU", color: cssVar("--cpu") },
      { key: "ram", idx: 2, label: "RAM", color: cssVar("--ram") },
      { key: "disk", idx: 3, label: "Disk", color: cssVar("--disk") },
    ];

    if (showThresholds && limits) {
      for (const s of seriesDefs) {
        if (!enabledKeys.has(s.key) || limits[s.key] === undefined) continue;
        const ty = y(limits[s.key]);
        markup += `<line x1="${left}" x2="${right}" y1="${ty.toFixed(1)}" y2="${ty.toFixed(1)}" stroke="${s.color}" stroke-opacity="0.48" stroke-width="1.1" stroke-dasharray="5 4"/>`;
        markup += `<text x="${right + 6}" y="${(ty + 3.5).toFixed(1)}" text-anchor="start" font-size="10" font-weight="600" fill="${s.color}" fill-opacity="0.9">${s.label} ${limits[s.key]}%</text>`;
      }
    }

    for (const s of seriesDefs) {
      if (!enabledKeys.has(s.key)) continue;
      const pts = points.map(p => [p[0], p[s.idx], p[4]]);
      const d = buildPath(pts, x, y, staleSec);
      if (d) {
        markup += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>`;
        const last = pts[pts.length - 1];
        markup += `<circle cx="${x(last[0]).toFixed(1)}" cy="${y(last[1]).toFixed(1)}" r="3.2" fill="${s.color}" stroke="${cardBg}" stroke-width="1.2"/>`;
      }
    }

    if (tip) tip.hidden = true;
    if (pointerX !== null && points.length) {
      const closest = points.reduce((a, b) => Math.abs(x(a[0]) - pointerX) < Math.abs(x(b[0]) - pointerX) ? a : b);
      if (Math.abs(x(closest[0]) - pointerX) <= Math.max(18, (right - left) / 16)) {
        const cxNum = x(closest[0]);
        const cx = cxNum.toFixed(1);
        markup += `<line x1="${cx}" x2="${cx}" y1="${top}" y2="${bottom}" stroke="${crossColor}" stroke-width="1" stroke-dasharray="2 2"/>`;
        for (const s of seriesDefs) {
          if (!enabledKeys.has(s.key)) continue;
          const cy = y(closest[s.idx]).toFixed(1);
          markup += `<circle cx="${cx}" cy="${cy}" r="4.5" fill="${s.color}" stroke="${cardBg}" stroke-width="1.8"/>`;
        }
        if (tip) {
          tip.hidden = false;
          const rowsHtml = seriesDefs
            .filter(s => enabledKeys.has(s.key))
            .map(s => `<div class="tip-row"><span class="tip-lbl"><span class="tip-dot" style="background:${s.color}"></span>${s.label}</span><strong>${VP.pct(closest[s.idx])}</strong></div>`)
            .join("");
          tip.innerHTML = `<div class="tip-time">${VP.formatClock(closest[0])}</div>${rowsHtml}`;
          tip.style.left = clampTooltipLeft(tip, width, cxNum) + "px";
        }
      }
    }
    svg.innerHTML = markup;
  };

  VP.renderNetworkChart = function ({
    svgId,
    tipId,
    points,
    startTs,
    endTs,
    pointerX = null,
  }) {
    const svg = VP.$(svgId);
    const tip = VP.$(tipId);
    if (!svg) return;
    const width = svg.clientWidth || 640;
    const height = svg.clientHeight || 240;
    const left = 68, right = width - 20, top = 14, bottom = height - 28;
    const span = Math.max(1, endTs - startTs);
    const maxBps = Math.max(1024, ...points.map(p => Math.max(p[1] || 0, p[2] || 0))) * 1.15;
    const x = t => left + ((t - startTs) / span) * (right - left);
    const y = v => bottom - (Math.max(0, v) / maxBps) * (bottom - top);

    const gridColor = cssVar("--chart-grid");
    const axisColor = cssVar("--chart-axis");
    const crossColor = cssVar("--chart-crosshair");
    const downColor = cssVar("--net-down");
    const upColor = cssVar("--net-up");
    const cardBg = cssVar("--card");

    let markup = "";
    for (let i = 0; i <= 4; i++) {
      const val = (maxBps * i) / 4;
      const yy = y(val).toFixed(1);
      markup += `<line x1="${left}" x2="${right}" y1="${yy}" y2="${yy}" stroke="${gridColor}" stroke-dasharray="${i === 0 ? "none" : "3 3"}"/>`;
      markup += `<text x="4" y="${Number(yy) + 4}" font-size="10.5" fill="${axisColor}">${VP.formatSpeed(val)}</text>`;
    }
    const ticks = width > 700 ? 6 : width > 420 ? 4 : 2;
    for (let i = 0; i <= ticks; i++) {
      const t = startTs + (span * i) / ticks;
      const anchor = i === 0 ? "start" : (i === ticks ? "end" : "middle");
      markup += `<text x="${x(t).toFixed(1)}" y="${height - 6}" text-anchor="${anchor}" font-size="11" fill="${axisColor}">${VP.formatClock(t)}</text>`;
    }

    const dDown = buildPath(points.map(p => [p[0], p[1], p[3]]), x, y, 10);
    const dUp = buildPath(points.map(p => [p[0], p[2], p[3]]), x, y, 10);
    if (dDown) markup += `<path stroke-linecap="round" d="${dDown}" fill="none" stroke="${downColor}" stroke-width="2.2" stroke-linejoin="round"/>`;
    if (dUp) markup += `<path stroke-linecap="round" d="${dUp}" fill="none" stroke="${upColor}" stroke-width="2" stroke-linejoin="round"/>`;

    if (tip) tip.hidden = true;
    if (pointerX !== null && points.length) {
      const closest = points.reduce((a, b) => Math.abs(x(a[0]) - pointerX) < Math.abs(x(b[0]) - pointerX) ? a : b);
      if (Math.abs(x(closest[0]) - pointerX) <= Math.max(18, (right - left) / 16)) {
        const cxNum = x(closest[0]);
        const cx = cxNum.toFixed(1);
        markup += `<line x1="${cx}" x2="${cx}" y1="${top}" y2="${bottom}" stroke="${crossColor}" stroke-width="1" stroke-dasharray="2 2"/>`;
        if (closest[1] != null) markup += `<circle cx="${cx}" cy="${y(closest[1]).toFixed(1)}" r="4.2" fill="${downColor}" stroke="${cardBg}" stroke-width="1.6"/>`;
        if (closest[2] != null) markup += `<circle cx="${cx}" cy="${y(closest[2]).toFixed(1)}" r="4.2" fill="${upColor}" stroke="${cardBg}" stroke-width="1.6"/>`;
        if (tip) {
          tip.hidden = false;
          tip.innerHTML =
            `<div class="tip-time">${VP.formatClock(closest[0])}</div>` +
            `<div class="tip-row"><span class="tip-lbl"><span class="tip-dot" style="background:${downColor}"></span>Download</span><strong>${VP.formatSpeed(closest[1])}</strong></div>` +
            `<div class="tip-row"><span class="tip-lbl"><span class="tip-dot" style="background:${upColor}"></span>Upload</span><strong>${VP.formatSpeed(closest[2])}</strong></div>`;
          tip.style.left = clampTooltipLeft(tip, width, cxNum) + "px";
        }
      }
    }
    svg.innerHTML = markup;
  };
})(window.VMPulse);
