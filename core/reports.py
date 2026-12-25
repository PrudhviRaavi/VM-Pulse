"""CSV and A4 PDF report generation using actual collected telemetry."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Any
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Circle, Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from core.database import STALE
from core.network import format_bytes, format_speed


def format_utc(ts: float | None) -> str:
    if ts is None:
        return "Unavailable"
    return datetime.fromtimestamp(float(ts), timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def build_csv(machine_name: str, readings: list[dict[str, Any]], limits: dict[str, int]) -> str | None:
    """Build CSV export preserving all original columns and adding network/alert columns."""
    if not readings:
        return None
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "utc",
            "machine",
            "cpu_pct",
            "ram_pct",
            "disk_pct",
            "ram_used_bytes",
            "ram_total_bytes",
            "disk_used_bytes",
            "disk_total_bytes",
            "high",
            "net_down_bps",
            "net_up_bps",
            "alert_state",
        ]
    )
    for r in readings:
        ts = r.get("ts") if "ts" in r else r.get("t")
        high = [k for k, limit in limits.items() if float(r[k]) >= limit]
        alert_state = r.get("alert_state") or (" ".join(high) if high else "normal")
        writer.writerow(
            [
                datetime.fromtimestamp(float(ts), timezone.utc).isoformat(),
                machine_name,
                r["cpu"],
                r["ram"],
                r["disk"],
                r["ram_used"],
                r["ram_total"],
                r["disk_used"],
                r["disk_total"],
                " ".join(high),
                r.get("net_down_bps") if r.get("net_down_bps") is not None else "",
                r.get("net_up_bps") if r.get("net_up_bps") is not None else "",
                alert_state,
            ]
        )
    return buf.getvalue()


def _chart_runs(readings, key):
    """Break at missing values or a real gap, even inside a downsampled chart."""
    run = []
    for row in readings:
        t = float(row["ts"] if "ts" in row else row["t"])
        value = row.get(key)
        if run and (value is None or row.get("gap_before", t - run[-1][0] >= STALE)):
            yield run
            run = []
        if value is not None:
            run.append((t, float(value)))
    if run:
        yield run


def _chart(title, readings, series, threshold=None, width=241, height=104):
    """Render time-proportional vector traces with a common timeline for all charts."""
    d = Drawing(width, height)
    ink = colors.HexColor
    muted = ink("#50657B")
    d.add(Rect(0, 0, width, height, fillColor=ink("#F7FAFC"),
               strokeColor=ink("#D8E2EB"), strokeWidth=0.5, rx=5, ry=5))

    def label(x, y, text, size=7, color=muted, bold=False, anchor="start"):
        d.add(String(x, y, text, fontName="Helvetica-Bold" if bold else "Helvetica",
                     fontSize=size, fillColor=color, textAnchor=anchor))

    label(10, height-14, title, 9, ink("#152F47"), True)
    runs = [(list(_chart_runs(readings, key)), ink(color)) for key, color in series]
    if not any(lines for lines, _ in runs):
        label(width/2, height/2-4, "No readings in this period", 8, anchor="middle")
        return d

    network = threshold is None
    peak = max(v for lines, _ in runs for line in lines for _, v in line)
    if network:
        scale, unit = 1, "B/s"
        for larger in ["KB/s", "MB/s", "GB/s"]:
            if peak < scale * 1024:
                break
            scale, unit = scale*1024, larger
        ceiling = max(2, round(peak/scale * 0.55 + 0.5)*2)
        label(63, height-14, unit)
        label(width-64, height-14, "Down", 7.5, runs[0][1], True)
        label(width-31, height-14, "Up", 7.5, runs[1][1], True)
    else:
        scale, ceiling = 1, 100
        label(width-10, height-14, f"Limit {threshold}%", 7, ink("#A34425"), anchor="end")

    start, end = [float(row["ts"] if "ts" in row else row["t"]) for row in (readings[0], readings[-1])]
    left, right, bottom, top = 32, width-10, 18, height-25

    def x(ts):
        return left + (right-left)*(ts-start)/(end-start) if end > start else (left+right)/2

    def y(value):
        return bottom + (top-bottom)*value/scale/ceiling

    for value in (0, ceiling/2, ceiling):
        yy = y(value*scale)
        label(left-5, yy-2.5, f"{value:g}" + ("" if network else "%"), 6.5, anchor="end")
        d.add(Line(left, yy, right, yy, strokeColor=ink("#D4E0E7"), strokeWidth=0.55))
    if not network:
        d.add(Line(left, y(threshold), right, y(threshold), strokeColor=ink("#E88B67"),
                   strokeWidth=0.8, strokeDashArray=[3, 2]))
    for lines, color in runs:
        for line in lines:
            if len(line) == 1:
                d.add(Circle(x(line[0][0]), y(line[0][1]), 1.5, fillColor=color, strokeColor=None))
            else:
                points = [c for ts, val in line for c in (x(ts), y(val))]
                d.add(PolyLine(points, strokeColor=color, strokeWidth=1.3, strokeLineJoin=1))
    fmt = "%d %b %H:%M" if end-start >= 86400 else "%H:%M:%S"
    for ts, anchor in [(start, "start"), (end, "end")] if end > start else [(start, "middle")]:
        label(x(ts), 5, datetime.fromtimestamp(ts, timezone.utc).strftime(fmt) + " UTC", 6.5, anchor=anchor)
    return d


def build_pdf_report(
    machine_name: str,
    machine_meta: dict[str, Any],
    readings: list[dict[str, Any]],
    analytics: dict[str, Any],
    alerts: list[dict[str, Any]],
    recommendations: list[dict[str, Any]],
    limits: dict[str, int],
    start_ts: float,
    end_ts: float,
    mode_label: str,
) -> bytes:
    """Generate a clean A4 PDF report using ReportLab."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=11 * mm,
        bottomMargin=16 * mm,
        title=f"VM Pulse Report - {machine_name}",
        author="VM Pulse",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "VMPTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "VMPSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        textColor=colors.HexColor("#0D9488"),
        spaceAfter=2,
    )
    h2_style = ParagraphStyle(
        "VMPH2",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        textColor=colors.HexColor("#0F172A"),
        spaceBefore=7,
        spaceAfter=4,
        keepWithNext=True,
        leading=13,
    )
    body_style = ParagraphStyle(
        "VMPBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor("#334155"),
    )

    story: list[Any] = []
    generated_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    story.append(Paragraph("VM Pulse 2.0", subtitle_style))
    story.append(Paragraph("Virtual Machine Resource Monitoring System", title_style))
    story.append(
        Paragraph(
            f"Machine: <b>{escape(machine_name)}</b> &nbsp;|&nbsp; Mode: {mode_label} &nbsp;|&nbsp; Generated: {generated_utc}",
            body_style,
        )
    )
    story.append(
        Paragraph(
            f"Monitoring Period: {format_utc(start_ts)} to {format_utc(end_ts)} &nbsp;|&nbsp; Samples: {analytics.get('samples_count', 0)}",
            body_style,
        )
    )
    story.append(Spacer(1, 3))

    # System specifications table
    story.append(Paragraph("System Specifications", h2_style))
    ram_total = machine_meta.get("ram_total")
    disk_total = machine_meta.get("disk_total")
    spec_rows = [
        ["Machine Name", str(machine_name), "Operating System", str(machine_meta.get("os_version") or machine_meta.get("os") or "Unavailable")],
        ["Hostname", str(machine_meta.get("hostname") or "Unavailable"), "Architecture", str(machine_meta.get("arch") or "Unavailable")],
        ["Logical CPUs", str(machine_meta.get("cores_logical") or machine_meta.get("cores") or "Unavailable"), "Physical Cores", str(machine_meta.get("cores_physical") or "Unavailable")],
        ["Total RAM", format_bytes(ram_total), "Total Disk (" + str(machine_meta.get("root") or "/") + ")", format_bytes(disk_total)],
    ]
    cell = ParagraphStyle("Cell", parent=body_style, fontSize=8, leading=11)
    for row in spec_rows:
        for index, value in enumerate(row):
            text = escape(value)
            row[index] = Paragraph(text if index % 2 else f"<b>{text}</b>", cell)
    spec_tbl = Table(spec_rows, colWidths=[34 * mm, 55 * mm, 36 * mm, 53 * mm])
    spec_tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#0F172A")),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
                ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F1F5F9")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(spec_tbl)

    # Resource utilization summary
    story.append(Paragraph("Resource Utilization Summary", h2_style))
    if analytics.get("has_data"):
        net = analytics["network"]
        def _breach_lbl(n: int) -> str:
            return f"{n} breach" if n == 1 else f"{n} breaches"

        summary_rows = [
            ["Resource", "Average", "Minimum", "Peak", "Threshold / Detail"],
            [
                "CPU Utilization",
                f"{analytics['cpu']['avg']:.1f}%",
                f"{analytics['cpu']['min']:.1f}%",
                f"{analytics['cpu']['max']:.1f}%",
                f"{limits['cpu']}% ({_breach_lbl(analytics['cpu']['breaches'])})",
            ],
            [
                "RAM Usage",
                f"{analytics['ram']['avg']:.1f}%",
                f"{analytics['ram']['min']:.1f}%",
                f"{analytics['ram']['max']:.1f}%",
                f"{limits['ram']}% ({_breach_lbl(analytics['ram']['breaches'])})",
            ],
            [
                "Disk Usage",
                f"{analytics['disk']['avg']:.1f}%",
                f"{analytics['disk']['min']:.1f}%",
                f"{analytics['disk']['max']:.1f}%",
                f"{limits['disk']}% ({_breach_lbl(analytics['disk']['breaches'])})",
            ],
            [
                "Network Download",
                format_speed(net.get("avg_down_bps")),
                "—",
                format_speed(net.get("peak_down_bps")),
                f"Period RX: {format_bytes(net.get('period_rx_bytes'))}",
            ],
            [
                "Network Upload",
                format_speed(net.get("avg_up_bps")),
                "—",
                format_speed(net.get("peak_up_bps")),
                f"Period TX: {format_bytes(net.get('period_tx_bytes'))}",
            ],
        ]
    else:
        summary_rows = [
            ["Resource", "Average", "Minimum", "Peak", "Detail"],
            ["All Metrics", "Unavailable", "Unavailable", "Unavailable", "No readings collected in selected range"],
        ]

    sum_tbl = Table(summary_rows, colWidths=[38 * mm, 28 * mm, 26 * mm, 28 * mm, 58 * mm])
    sum_tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("TEXTCOLOR", (0, 1), (-1, -1), colors.HexColor("#0F172A")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(sum_tbl)

    # Charts grid (2x2)
    story.append(Paragraph("Telemetry Graphs", h2_style))
    c_cpu = _chart("CPU utilization", readings, [("cpu", "#078677")], limits["cpu"])
    c_ram = _chart("Memory usage", readings, [("ram", "#514AD9")], limits["ram"])
    c_disk = _chart("Disk usage", readings, [("disk", "#943EC4")], limits["disk"])
    c_net = _chart("Network", readings, [("net_down_bps", "#2459D5"), ("net_up_bps", "#008783")])

    chart_tbl = Table([[c_cpu, c_ram], [c_disk, c_net]], colWidths=[89 * mm, 89 * mm])
    chart_tbl.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ]
        )
    )
    story.append(chart_tbl)
    gaps = sum(row.get("gap_before", row.get("ts", row.get("t")) - prev.get("ts", prev.get("t")) >= STALE)
               for prev, row in zip(readings, readings[1:]))
    if gaps:
        noun = "gap" if gaps == 1 else "gaps"
        story.append(Paragraph(f"<b>{gaps} sampling {noun}.</b> Breaks in the lines mark missing readings.", body_style))

    # Alert summary
    alert_heading = "Alert Summary - Incidents started in this period"
    if len(alerts) > 12:
        alert_heading += " (latest 12 shown)"
    story.append(Paragraph(alert_heading, h2_style))
    if alerts:
        alert_rows = [["Resource", "Severity", "Status", "Peak", "Started (UTC)"]]
        for inc in alerts[:12]:
            peak_str = f"{inc['peak_value']:.1f}%" if inc["resource"] in ("cpu", "ram", "disk") else "—"
            alert_rows.append(
                [
                    str(inc["resource"]).upper(),
                    str(inc["severity"]).capitalize(),
                    str(inc["status"]).capitalize(),
                    peak_str,
                    format_utc(inc["start_ts"]),
                ]
            )
    else:
        alert_rows = [["Resource", "Severity", "Status", "Peak", "Started (UTC)"], ["None", "—", "—", "—", "No incidents started in this period"]]

    al_tbl = Table(alert_rows, colWidths=[32 * mm, 26 * mm, 26 * mm, 24 * mm, 70 * mm], repeatRows=1)
    al_tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(al_tbl)

    # Recommendations
    story.append(Paragraph("Current Resource Recommendations", h2_style))
    if recommendations:
        for rec in recommendations:
            story.append(
                Paragraph(
                    f"<b>[{escape(rec['severity'].upper())} · {escape(rec['pattern'])}] {escape(rec['title'])}</b> — {escape(rec['reason'])} "
                    f"<i>Suggested actions:</i> {escape(' '.join(rec['actions']))}",
                    body_style,
                )
            )
            story.append(Spacer(1, 3))
    else:
        story.append(Paragraph("No recommendations available for the selected range.", body_style))

    def _draw_footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.setStrokeColor(colors.HexColor("#C9D6E2"))
        canvas.line(16 * mm, 13 * mm, A4[0] - 16 * mm, 13 * mm)
        canvas.drawString(16 * mm, 8.5 * mm, f"VM Pulse · Virtual Machine Resource Monitoring System · {machine_name}")
        canvas.drawRightString(A4[0] - 16 * mm, 8.5 * mm, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return buf.getvalue()
