"use strict";
window.VMPulse = window.VMPulse || {};

(function (VP) {
  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function formatAxisClock(t, spanSec) {
    const d = new Date(t * 1000);
    if (spanSec > 86400) {
      return d.toLocaleDateString([], { month: "short", day: "numeric" }) + " " +
        d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
    }
    if (spanSec > 3600) {
      return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
    }
    return d.toLocaleTimeString([], { hour12: false });
  }

  function formatPeakTime(t, spanSec) {
    if (t === null || t === undefined) return "";
    const d = new Date(t * 1000);
    if (spanSec > 86400) {
      return d.toLocaleDateString([], { month: "short", day: "numeric" }) + " " +
        d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
    }
    return d.toLocaleTimeString([], { hour12: false });
  }

  // Normalize raw tuples [t, cpu, ram, disk, gap?] or rich SQLite row objects into uniform records.
  function normalizePercentPoints(points) {
    return (points || []).map(p => {
      if (Array.isArray(p)) {
        return {
          ts: Number(p[0]),
          cpu: p[1] === null || p[1] === undefined ? null : Number(p[1]),
          ram: p[2] === null || p[2] === undefined ? null : Number(p[2]),
          disk: p[3] === null || p[3] === undefined ? null : Number(p[3]),
          gapBefore: Boolean(p[4]),
          cpuMin: p[1] === null || p[1] === undefined ? null : Number(p[1]),
          cpuMax: p[1] === null || p[1] === undefined ? null : Number(p[1]),
          cpuPeakTs: Number(p[0]),
          ramMin: p[2] === null || p[2] === undefined ? null : Number(p[2]),
          ramMax: p[2] === null || p[2] === undefined ? null : Number(p[2]),
          ramPeakTs: Number(p[0]),
          diskMin: p[3] === null || p[3] === undefined ? null : Number(p[3]),
          diskMax: p[3] === null || p[3] === undefined ? null : Number(p[3]),
          diskPeakTs: Number(p[0]),
          downsampled: false,
        };
      }
      const ts = Number(p.ts ?? p.t);
      const val = k => (p[k] === null || p[k] === undefined ? null : Number(p[k]));
      const cpu = val("cpu");
      const ram = val("ram");
      const disk = val("disk");
      const cpuMax = val("cpu_max") ?? cpu;
      const ramMax = val("ram_max") ?? ram;
      const diskMax = val("disk_max") ?? disk;
      const cpuMin = val("cpu_min") ?? cpu;
      const ramMin = val("ram_min") ?? ram;
      const diskMin = val("disk_min") ?? disk;
      const downsampled = (p.cpu_max !== undefined && p.cpu_max !== null);
      return {
        ts,
        cpu,
        ram,
        disk,
        gapBefore: Boolean(p.gap_before),
        cpuMin,
        cpuMax,
        cpuPeakTs: Number(p.cpu_peak_ts ?? ts),
        ramMin,
        ramMax,
        ramPeakTs: Number(p.ram_peak_ts ?? ts),
        diskMin,
        diskMax,
        diskPeakTs: Number(p.disk_peak_ts ?? ts),
        downsampled,
      };
    });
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

  function buildEnvelopePaths(runs, xFn, yFn) {
    let d = "";
    for (const run of runs) {
      if (run.length < 2) continue;
      const hasRange = run.some(r => (r.max - r.min) >= 0.5);
      if (!hasRange) continue;
      const top = run.map((r, i) => (i === 0 ? "M" : "L") + xFn(r.ts).toFixed(1) + " " + yFn(r.max).toFixed(1)).join("");
      const bot = [...run].reverse().map(r => "L" + xFn(r.ts).toFixed(1) + " " + yFn(r.min).toFixed(1)).join("");
      d += top + bot + "Z";
    }
    return d;
  }

  function clampTooltipLeft(tip, boxWidth, anchorX) {
    const tipW = tip.offsetWidth || 165;
    let left = anchorX > boxWidth / 2 ? anchorX - tipW - 14 : anchorX + 14;
    if (left + tipW > boxWidth - 8) left = Math.max(8, boxWidth - tipW - 8);
    if (left < 8) left = 8;
    return left;
  }

  VP.computeSeriesStats = function (points, enabledKeys, currentLast, online = true) {
    const norm = normalizePercentPoints(points);
    const defs = [
      { key: "cpu", label: "CPU", colorVar: "--cpu", minK: "cpuMin", maxK: "cpuMax", peakTsK: "cpuPeakTs" },
      { key: "ram", label: "RAM", colorVar: "--ram", minK: "ramMin", maxK: "ramMax", peakTsK: "ramPeakTs" },
      { key: "disk", label: "Disk", colorVar: "--disk", minK: "diskMin", maxK: "diskMax", peakTsK: "diskPeakTs" },
    ];
    return defs.filter(d => enabledKeys.has(d.key)).map(d => {
      const valid = norm.filter(p => p[d.key] !== null);
      if (!valid.length) {
        return {
          ...d,
          cur: online && currentLast && currentLast[d.key] !== undefined ? Number(currentLast[d.key]) : null,
          min: null,
          avg: null,
          max: null,
          maxTs: null,
        };
      }
      let minV = Infinity;
      let maxV = -Infinity;
      let maxTs = valid[0].ts;
      let sum = 0;
      for (const p of valid) {
        const vMin = p[d.minK] ?? p[d.key];
        const vMax = p[d.maxK] ?? p[d.key];
        if (vMin < minV) minV = vMin;
        if (vMax > maxV) {
          maxV = vMax;
          maxTs = p[d.peakTsK] ?? p.ts;
        }
        sum += p[d.key];
      }
      const curVal = online
        ? (currentLast && currentLast[d.key] !== undefined ? Number(currentLast[d.key]) : valid[valid.length - 1][d.key])
        : null;
      return {
        ...d,
        cur: curVal,
        min: minV,
        avg: sum / valid.length,
        max: maxV,
        maxTs,
      };
    });
  };

  VP.renderChartStatsBar = function (containerId, stats, online = true, spanSec = 60) {
    const el = VP.$(containerId);
    if (!el) return;
    if (!stats || !stats.length) {
      el.innerHTML = "";
      return;
    }
    el.innerHTML = stats.map(s => {
      const curTxt = online ? VP.pct(s.cur) : "Offline";
      const minTxt = VP.pct(s.min);
      const avgTxt = VP.pct(s.avg);
      const maxTxt = VP.pct(s.max);
      const peakTime = s.maxTs !== null ? formatPeakTime(s.maxTs, spanSec) : "";
      return `<div class="chart-stat-pill">` +
        `<span class="chart-stat-res"><span class="legend-dot" style="background:var(${s.colorVar})"></span>${s.label}</span>` +
        `<span class="chart-stat-vals">` +
          `<span>Cur <b>${curTxt}</b></span>` +
          `<span>Min <b>${minTxt}</b></span>` +
          `<span>Avg <b>${avgTxt}</b></span>` +
          `<span>Max <b>${maxTxt}</b>${peakTime ? ` <span class="chart-stat-peak-time">@ ${peakTime}</span>` : ""}</span>` +
        `</span>` +
      `</div>`;
    }).join("");
  };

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
    criticalLimits = null,
    showThresholds = true,
    showPeaks = true,
    online = true,
    staleSec = 10,
    pointerX = null,
  }) {
    const svg = VP.$(svgId);
    const tip = VP.$(tipId);
    if (!svg) return;
    const width = svg.clientWidth || 640;
    const height = svg.clientHeight || 250;
    const hasThr = Boolean(showThresholds && limits);
    const gutter = hasThr ? (width > 520 ? 112 : 84) : 20;
    const left = 44, right = Math.max(left + 80, width - gutter), top = 22, bottom = height - 30;
    const span = Math.max(1, endTs - startTs);
    const x = t => left + ((t - startTs) / span) * (right - left);
    const y = v => bottom - (Math.min(100, Math.max(0, v)) / 100) * (bottom - top);

    const gridColor = cssVar("--chart-grid");
    const axisColor = cssVar("--chart-axis");
    const crossColor = cssVar("--chart-crosshair");
    const cardBg = cssVar("--card");
    const critColor = cssVar("--critical");
    const offlineColor = cssVar("--offline");

    let markup = "";
    for (let n = 0; n <= 100; n += 25) {
      const yy = y(n).toFixed(1);
      markup += `<line x1="${left}" x2="${right}" y1="${yy}" y2="${yy}" stroke="${gridColor}" stroke-dasharray="${n === 0 ? "none" : "3 3"}"/>`;
      markup += `<text x="6" y="${Number(yy) + 4}" font-size="11" fill="${axisColor}">${n}%</text>`;
    }

    const ticks = width > 720 ? 6 : width > 440 ? 4 : 2;
    for (let i = 0; i <= ticks; i++) {
      const t = startTs + (span * i) / ticks;
      const xx = x(t).toFixed(1);
      const lbl = formatAxisClock(t, span);
      const anchor = i === 0 ? "start" : (i === ticks ? "end" : "middle");
      markup += `<text x="${xx}" y="${height - 7}" text-anchor="${anchor}" font-size="11" fill="${axisColor}">${lbl}</text>`;
    }

    const seriesDefs = [
      { key: "cpu", label: "CPU", color: cssVar("--cpu"), minK: "cpuMin", maxK: "cpuMax", peakTsK: "cpuPeakTs" },
      { key: "ram", label: "RAM", color: cssVar("--ram"), minK: "ramMin", maxK: "ramMax", peakTsK: "ramPeakTs" },
      { key: "disk", label: "Disk", color: cssVar("--disk"), minK: "diskMin", maxK: "diskMax", peakTsK: "diskPeakTs" },
    ];

    const norm = normalizePercentPoints(points);

    // Offline shaded zone when disconnected beyond STALE
    if (!online && norm.length) {
      const lastTs = norm[norm.length - 1].ts;
      const offlineStart = lastTs + staleSec;
      if (offlineStart < endTs && offlineStart >= startTs) {
        const ox = Math.max(left, Math.min(right, x(offlineStart)));
        const ow = Math.max(0, right - ox);
        if (ow > 4) {
          markup += `<rect x="${ox.toFixed(1)}" y="${top}" width="${ow.toFixed(1)}" height="${bottom - top}" fill="${offlineColor}" fill-opacity="0.08"/>`;
          markup += `<line x1="${ox.toFixed(1)}" x2="${ox.toFixed(1)}" y1="${top}" y2="${bottom}" stroke="${offlineColor}" stroke-opacity="0.5" stroke-dasharray="3 3"/>`;
          if (ow > 42) {
            markup += `<text x="${(ox + ow / 2).toFixed(1)}" y="${top + 13}" text-anchor="middle" font-size="10" font-weight="600" fill="${offlineColor}">Offline</text>`;
          }
        }
      }
    }

    // Warning & Critical Threshold Lines with de-overlapped gutter labels
    if (showThresholds && limits) {
      const thrItems = [];
      for (const s of seriesDefs) {
        if (!enabledKeys.has(s.key) || limits[s.key] === undefined) continue;
        const wVal = Number(limits[s.key]);
        const wy = y(wVal);
        markup += `<line x1="${left}" x2="${right}" y1="${wy.toFixed(1)}" y2="${wy.toFixed(1)}" stroke="${s.color}" stroke-opacity="0.52" stroke-width="1.15" stroke-dasharray="5 4"/>`;
        thrItems.push({ pct: wVal, y: wy, tag: `${s.label} W`, color: s.color });

        if (criticalLimits && criticalLimits[s.key] !== undefined) {
          const cVal = Number(criticalLimits[s.key]);
          if (cVal > wVal) {
            const cy = y(cVal);
            markup += `<line x1="${left}" x2="${right}" y1="${cy.toFixed(1)}" y2="${cy.toFixed(1)}" stroke="${critColor}" stroke-opacity="0.55" stroke-width="1.15" stroke-dasharray="2 3"/>`;
            thrItems.push({ pct: cVal, y: cy, tag: `${s.label} C`, color: critColor });
          }
        }
      }

      // Group identical percentages and enforce >= 12px vertical separation in the right gutter
      const grouped = new Map();
      for (const item of thrItems) {
        const key = item.pct.toFixed(1);
        if (!grouped.has(key)) grouped.set(key, { pct: item.pct, y: item.y, tags: [], color: item.color });
        const g = grouped.get(key);
        g.tags.push(item.tag);
        if (item.color === critColor) g.color = critColor;
      }
      const sortedGutter = [...grouped.values()].sort((a, b) => a.y - b.y);
      let lastLabelY = top - 6;
      for (const g of sortedGutter) {
        const labelY = Math.max(g.y, lastLabelY + 12);
        lastLabelY = labelY;
        const labelText = width > 520 ? `${g.tags.join("/")} ${g.pct}%` : `${g.pct}%`;
        if (Math.abs(labelY - g.y) > 2) {
          markup += `<line x1="${right}" x2="${right + 4}" y1="${g.y.toFixed(1)}" y2="${labelY.toFixed(1)}" stroke="${g.color}" stroke-opacity="0.55" stroke-width="0.9"/>`;
        }
        markup += `<text x="${right + 6}" y="${(labelY + 3.2).toFixed(1)}" text-anchor="start" font-size="9.5" font-weight="600" fill="${g.color}" fill-opacity="0.92">${labelText}</text>`;
      }
    }

    if (!norm.length) {
      markup += `<text x="${((left + right) / 2).toFixed(1)}" y="${((top + bottom) / 2).toFixed(1)}" text-anchor="middle" font-size="12.5" fill="${axisColor}">No readings recorded in this time range.</text>`;
      if (tip) tip.hidden = true;
      svg.innerHTML = markup;
      return;
    }

    // Plot each enabled series: min-max spike band (when downsampled), peak trace, main line, and visible peak marker
    const placedPeakBoxes = [];
    for (const s of seriesDefs) {
      if (!enabledKeys.has(s.key)) continue;
      const validPts = norm.filter(p => p[s.key] !== null);
      if (!validPts.length) continue;

      const runs = [];
      let curRun = [];
      for (const p of validPts) {
        const prev = curRun.length ? curRun[curRun.length - 1] : null;
        const isGap = !prev || p.gapBefore || (p.ts - prev.ts >= staleSec && !p.downsampled);
        if (isGap && curRun.length) {
          runs.push(curRun);
          curRun = [];
        }
        curRun.push({ ts: p.ts, val: p[s.key], min: p[s.minK] ?? p[s.key], max: p[s.maxK] ?? p[s.key], peakTs: p[s.peakTsK] ?? p.ts });
      }
      if (curRun.length) runs.push(curRun);

      // 1. Spike range envelope + spike crest when downsampled
      const envD = buildEnvelopePaths(runs, x, y);
      if (envD) {
        markup += `<path d="${envD}" fill="${s.color}" fill-opacity="0.14" stroke="none"/>`;
      }
      if (validPts.some(p => (p[s.maxK] ?? p[s.key]) - p[s.key] >= 1.5)) {
        const maxTuples = validPts.map(p => [p.ts, p[s.maxK] ?? p[s.key], p.gapBefore]);
        const maxPath = buildPath(maxTuples, x, y, staleSec);
        if (maxPath) {
          markup += `<path d="${maxPath}" fill="none" stroke="${s.color}" stroke-opacity="0.45" stroke-width="1.15" stroke-dasharray="2 2"/>`;
        }
      }

      // 2. Main series line + singleton dots
      const tuples = validPts.map(p => [p.ts, p[s.key], p.gapBefore]);
      const d = buildPath(tuples, x, y, staleSec);
      if (d) {
        markup += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>`;
        const last = validPts[validPts.length - 1];
        markup += `<circle cx="${x(last.ts).toFixed(1)}" cy="${y(last[s.key]).toFixed(1)}" r="3.2" fill="${s.color}" stroke="${cardBg}" stroke-width="1.3"/>`;
      }

      // 3. Visible peak marker with percentage & timestamp
      if (showPeaks) {
        let peakVal = -Infinity;
        let peakTs = validPts[0].ts;
        for (const p of validPts) {
          const pv = p[s.maxK] ?? p[s.key];
          if (pv > peakVal) {
            peakVal = pv;
            peakTs = p[s.peakTsK] ?? p.ts;
          }
        }
        const px = Math.max(left, Math.min(right, x(peakTs)));
        const py = y(peakVal);
        markup += `<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="6" fill="${s.color}" fill-opacity="0.22"/>`;
        markup += `<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="3.6" fill="${s.color}" stroke="${cardBg}" stroke-width="1.5"/>`;

        const peakLbl = `${s.label} ${peakVal.toFixed(1)}% · ${formatPeakTime(peakTs, span)}`;
        const boxW = Math.max(96, peakLbl.length * 6.0 + 14);
        const boxH = 16;
        let bx = Math.max(left + 2, Math.min(right - boxW - 2, px - boxW / 2));
        let by = Math.max(2, py - boxH - 5);

        for (const prevBox of placedPeakBoxes) {
          const xOverlap = !(bx + boxW < prevBox.x - 4 || bx > prevBox.x + prevBox.w + 4);
          const yOverlap = Math.abs(by - prevBox.y) < boxH + 3;
          if (xOverlap && yOverlap) {
            const altDown = prevBox.y + boxH + 3;
            const altUp = prevBox.y - boxH - 3;
            by = altDown + boxH <= bottom - 4 ? altDown : Math.max(2, altUp);
          }
        }
        placedPeakBoxes.push({ x: bx, y: by, w: boxW, h: boxH });
        markup += `<rect x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${boxW.toFixed(1)}" height="${boxH}" rx="4" fill="${cardBg}" fill-opacity="0.92" stroke="${s.color}" stroke-opacity="0.65" stroke-width="0.9"/>`;
        markup += `<text x="${(bx + boxW / 2).toFixed(1)}" y="${(by + 11.2).toFixed(1)}" text-anchor="middle" font-size="9.5" font-weight="700" fill="${s.color}">${peakLbl}</text>`;
      }
    }

    if (tip) tip.hidden = true;
    if (pointerX !== null && norm.length) {
      const closest = norm.reduce((a, b) => Math.abs(x(a.ts) - pointerX) < Math.abs(x(b.ts) - pointerX) ? a : b);
      if (Math.abs(x(closest.ts) - pointerX) <= Math.max(18, (right - left) / 16)) {
        const cxNum = x(closest.ts);
        const cx = cxNum.toFixed(1);
        markup += `<line x1="${cx}" x2="${cx}" y1="${top}" y2="${bottom}" stroke="${crossColor}" stroke-width="1" stroke-dasharray="2 2"/>`;
        for (const s of seriesDefs) {
          if (!enabledKeys.has(s.key) || closest[s.key] === null) continue;
          const cy = y(closest[s.key]).toFixed(1);
          markup += `<circle cx="${cx}" cy="${cy}" r="4.5" fill="${s.color}" stroke="${cardBg}" stroke-width="1.8"/>`;
        }
        if (tip) {
          tip.hidden = false;
          const rowsHtml = seriesDefs
            .filter(s => enabledKeys.has(s.key) && closest[s.key] !== null)
            .map(s => {
              const v = closest[s.key];
              const vMax = closest[s.maxK];
              const vMin = closest[s.minK];
              const critLim = criticalLimits ? criticalLimits[s.key] : undefined;
              const warnLim = limits ? limits[s.key] : undefined;
              let badge = "";
              const checkVal = vMax ?? v;
              if (critLim !== undefined && checkVal >= critLim) badge = `<span class="tip-tag crit">Crit</span>`;
              else if (warnLim !== undefined && checkVal >= warnLim) badge = `<span class="tip-tag warn">Warn</span>`;
              const sub = (closest.downsampled && vMax !== null && (vMax - vMin >= 0.5))
                ? `<div class="tip-sub">Range ${VP.pct(vMin)} – ${VP.pct(vMax)}</div>`
                : "";
              return `<div><div class="tip-row"><span class="tip-lbl"><span class="tip-dot" style="background:${s.color}"></span>${s.label}</span><span><strong>${VP.pct(v)}</strong>${badge}</span></div>${sub}</div>`;
            })
            .join("");
          const timeLbl = span > 86400 ? VP.formatDateTime(closest.ts) : VP.formatClock(closest.ts);
          tip.innerHTML = `<div class="tip-time">${timeLbl}</div>${rowsHtml}`;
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
    const left = 68, right = width - 20, top = 16, bottom = height - 30;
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
    const ticks = width > 720 ? 6 : width > 440 ? 4 : 2;
    for (let i = 0; i <= ticks; i++) {
      const t = startTs + (span * i) / ticks;
      const anchor = i === 0 ? "start" : (i === ticks ? "end" : "middle");
      markup += `<text x="${x(t).toFixed(1)}" y="${height - 7}" text-anchor="${anchor}" font-size="11" fill="${axisColor}">${formatAxisClock(t, span)}</text>`;
    }

    if (!points.length) {
      markup += `<text x="${((left + right) / 2).toFixed(1)}" y="${((top + bottom) / 2).toFixed(1)}" text-anchor="middle" font-size="12.5" fill="${axisColor}">No network readings recorded in this time range.</text>`;
      if (tip) tip.hidden = true;
      svg.innerHTML = markup;
      return;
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
          const timeLbl = span > 86400 ? VP.formatDateTime(closest[0]) : VP.formatClock(closest[0]);
          tip.innerHTML =
            `<div class="tip-time">${timeLbl}</div>` +
            `<div class="tip-row"><span class="tip-lbl"><span class="tip-dot" style="background:${downColor}"></span>Download</span><strong>${VP.formatSpeed(closest[1])}</strong></div>` +
            `<div class="tip-row"><span class="tip-lbl"><span class="tip-dot" style="background:${upColor}"></span>Upload</span><strong>${VP.formatSpeed(closest[2])}</strong></div>`;
          tip.style.left = clampTooltipLeft(tip, width, cxNum) + "px";
        }
      }
    }
    svg.innerHTML = markup;
  };
})(window.VMPulse);
