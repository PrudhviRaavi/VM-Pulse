"""CSV and A4 PDF report generation using actual collected telemetry."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Any

from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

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


def _build_metric_chart(
    title: str,
    series_data: list[tuple[float, float]],
    stroke_color: colors.Color,
    y_max: float = 100.0,
    y_suffix: str = "%",
    threshold: float | None = None,
    width: float = 235,
    height: float = 105,
) -> Drawing:
    """Create a compact, clean ReportLab vector line chart without label overlap."""
    d = Drawing(width, height)
    d.add(Rect(0, 0, width, height, fillColor=colors.HexColor("#F8FAFC"), strokeColor=colors.HexColor("#E2E8F0"), strokeWidth=0.6, rx=4, ry=4))
    d.add(String(10, height - 14, title, fontName="Helvetica-Bold", fontSize=8.5, fillColor=colors.HexColor("#0F172A")))

    if not series_data:
        d.add(String(width / 2 - 42, height / 2 - 4, "No telemetry in range", fontName="Helvetica", fontSize=8, fillColor=colors.HexColor("#64748B")))
        return d

    # Normalize X values to [0, max(1, count-1)] or relative seconds to keep LinePlot numerically clean
    t0 = series_data[0][0]
    pts = [(max(0.0, float(t - t0)), float(v)) for t, v in series_data]
    if len(pts) == 1:
        pts = [(0.0, pts[0][1]), (1.0, pts[0][1])]
    x_max = max(p[0] for p in pts)
    if x_max <= 0:
        pts = [(float(i), p[1]) for i, p in enumerate(pts)]
        x_max = float(len(pts) - 1)

    lp = LinePlot()
    lp.x = 34
    lp.y = 18
    lp.width = width - 46
    lp.height = height - 40
    lp.data = [pts]
    lp.lines[0].strokeColor = stroke_color
    lp.lines[0].strokeWidth = 1.6
    lp.xValueAxis.valueMin = 0
    lp.xValueAxis.valueMax = x_max
    lp.xValueAxis.visibleLabels = 0
    lp.xValueAxis.strokeColor = colors.HexColor("#CBD5E1")
    lp.xValueAxis.tickDown = 0
    lp.yValueAxis.valueMin = 0
    lp.yValueAxis.valueMax = y_max if y_max > 0 else 1.0
    lp.yValueAxis.valueSteps = [0, round(y_max * 0.5, 1), round(y_max, 1)]
    escaped_suffix = y_suffix.replace("%", "%%")
    lp.yValueAxis.labelTextFormat = f"%.0f{escaped_suffix}" if y_max >= 10 else f"%.1f{escaped_suffix}"
    lp.yValueAxis.labels.fontSize = 6.5
    lp.yValueAxis.labels.fillColor = colors.HexColor("#64748B")
    lp.yValueAxis.strokeColor = colors.HexColor("#CBD5E1")
    lp.yValueAxis.gridStrokeColor = colors.HexColor("#E2E8F0")
    lp.yValueAxis.visibleGrid = 1

    d.add(lp)

    if threshold is not None and 0 <= threshold <= y_max and y_max > 0:
        ty = lp.y + (threshold / y_max) * lp.height
        d.add(Line(lp.x, ty, lp.x + lp.width, ty, strokeColor=colors.HexColor("#EF4444"), strokeWidth=0.7, strokeDashArray=[3, 2]))

    # Footer start/end timestamps
    start_lbl = datetime.fromtimestamp(series_data[0][0], timezone.utc).strftime("%H:%M:%S")
    end_lbl = datetime.fromtimestamp(series_data[-1][0], timezone.utc).strftime("%H:%M:%S")
    d.add(String(lp.x, 5, f"{start_lbl} UTC", fontName="Helvetica", fontSize=6.2, fillColor=colors.HexColor("#64748B")))
    d.add(String(lp.x + lp.width - 42, 5, f"{end_lbl} UTC", fontName="Helvetica", fontSize=6.2, fillColor=colors.HexColor("#64748B")))
    return d


def _build_network_chart(
    readings: list[dict[str, Any]],
    width: float = 235,
    height: float = 105,
) -> Drawing:
    """Create a dual-series ReportLab chart for network download/upload speeds."""
    valid = [
        r for r in readings
        if r.get("net_down_bps") is not None and r.get("net_up_bps") is not None
    ]
    d = Drawing(width, height)
    d.add(Rect(0, 0, width, height, fillColor=colors.HexColor("#F8FAFC"), strokeColor=colors.HexColor("#E2E8F0"), strokeWidth=0.6, rx=4, ry=4))
    d.add(String(10, height - 14, "Network Activity (KB/s)", fontName="Helvetica-Bold", fontSize=8.5, fillColor=colors.HexColor("#0F172A")))

    if not valid:
        d.add(String(width / 2 - 48, height / 2 - 4, "No network data in range", fontName="Helvetica", fontSize=8, fillColor=colors.HexColor("#64748B")))
        return d

    t0 = float(valid[0]["ts"] if "ts" in valid[0] else valid[0]["t"])
    down_pts = [(max(0.0, float((r.get("ts") or r.get("t")) - t0)), float(r["net_down_bps"]) / 1024.0) for r in valid]
    up_pts = [(max(0.0, float((r.get("ts") or r.get("t")) - t0)), float(r["net_up_bps"]) / 1024.0) for r in valid]
    if len(down_pts) == 1:
        down_pts = [(0.0, down_pts[0][1]), (1.0, down_pts[0][1])]
        up_pts = [(0.0, up_pts[0][1]), (1.0, up_pts[0][1])]

    x_max = max(p[0] for p in down_pts) or 1.0
    peak_kb = max([p[1] for p in down_pts] + [p[1] for p in up_pts] + [1.0])
    y_max = max(10.0, peak_kb * 1.15)

    lp = LinePlot()
    lp.x = 38
    lp.y = 18
    lp.width = width - 50
    lp.height = height - 40
    lp.data = [down_pts, up_pts]
    lp.lines[0].strokeColor = colors.HexColor("#2563EB")
    lp.lines[0].strokeWidth = 1.5
    lp.lines[1].strokeColor = colors.HexColor("#06B6D4")
    lp.lines[1].strokeWidth = 1.5
    lp.xValueAxis.valueMin = 0
    lp.xValueAxis.valueMax = x_max
    lp.xValueAxis.visibleLabels = 0
    lp.xValueAxis.strokeColor = colors.HexColor("#CBD5E1")
    lp.xValueAxis.tickDown = 0
    lp.yValueAxis.valueMin = 0
    lp.yValueAxis.valueMax = y_max
    lp.yValueAxis.valueSteps = [0, round(y_max * 0.5, 0), round(y_max, 0)]
    lp.yValueAxis.labelTextFormat = "%.0f"
    lp.yValueAxis.labels.fontSize = 6.5
    lp.yValueAxis.labels.fillColor = colors.HexColor("#64748B")
    lp.yValueAxis.strokeColor = colors.HexColor("#CBD5E1")
    lp.yValueAxis.gridStrokeColor = colors.HexColor("#E2E8F0")
    lp.yValueAxis.visibleGrid = 1
    d.add(lp)

    d.add(String(width - 96, height - 14, "Down", fontName="Helvetica-Bold", fontSize=6.8, fillColor=colors.HexColor("#2563EB")))
    d.add(String(width - 54, height - 14, "Up", fontName="Helvetica-Bold", fontSize=6.8, fillColor=colors.HexColor("#06B6D4")))
    start_lbl = datetime.fromtimestamp(float(valid[0].get("ts") or valid[0].get("t")), timezone.utc).strftime("%H:%M:%S")
    end_lbl = datetime.fromtimestamp(float(valid[-1].get("ts") or valid[-1].get("t")), timezone.utc).strftime("%H:%M:%S")
    d.add(String(lp.x, 5, f"{start_lbl} UTC", fontName="Helvetica", fontSize=6.2, fillColor=colors.HexColor("#64748B")))
    d.add(String(lp.x + lp.width - 42, 5, f"{end_lbl} UTC", fontName="Helvetica", fontSize=6.2, fillColor=colors.HexColor("#64748B")))
    return d


class _NumberedCanvasMixin:
    pass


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
        topMargin=18 * mm,
        bottomMargin=18 * mm,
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
        spaceAfter=10,
    )
    h2_style = ParagraphStyle(
        "VMPH2",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        textColor=colors.HexColor("#0F172A"),
        spaceBefore=10,
        spaceAfter=5,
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
            f"Machine: <b>{machine_name}</b> &nbsp;|&nbsp; Mode: {mode_label} &nbsp;|&nbsp; Generated: {generated_utc}",
            body_style,
        )
    )
    story.append(
        Paragraph(
            f"Monitoring Period: {format_utc(start_ts)} to {format_utc(end_ts)} &nbsp;|&nbsp; Samples: {analytics.get('samples_count', 0)}",
            body_style,
        )
    )
    story.append(Spacer(1, 8))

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
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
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
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(sum_tbl)

    # Charts grid (2x2)
    story.append(Paragraph("Telemetry Graphs", h2_style))
    cpu_pts = [(float(r.get("ts") or r.get("t")), float(r["cpu"])) for r in readings]
    ram_pts = [(float(r.get("ts") or r.get("t")), float(r["ram"])) for r in readings]
    disk_pts = [(float(r.get("ts") or r.get("t")), float(r["disk"])) for r in readings]

    c_cpu = _build_metric_chart("CPU Utilization (%)", cpu_pts, colors.HexColor("#0D9488"), 100.0, "%", limits["cpu"])
    c_ram = _build_metric_chart("RAM Usage (%)", ram_pts, colors.HexColor("#4F46E5"), 100.0, "%", limits["ram"])
    c_disk = _build_metric_chart("Disk Usage (%)", disk_pts, colors.HexColor("#9333EA"), 100.0, "%", limits["disk"])
    c_net = _build_network_chart(readings)

    chart_tbl = Table([[c_cpu, c_ram], [c_disk, c_net]], colWidths=[89 * mm, 89 * mm])
    chart_tbl.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(chart_tbl)

    # Alert summary
    story.append(Paragraph("Alert Summary", h2_style))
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
        alert_rows = [["Resource", "Severity", "Status", "Peak", "Started (UTC)"], ["None", "Normal", "No alerts", "—", "—"]]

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
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(al_tbl)

    # Recommendations
    story.append(Paragraph("Resource Recommendations", h2_style))
    if recommendations:
        for rec in recommendations:
            story.append(
                Paragraph(
                    f"<b>[{rec['severity'].upper()} · {rec['pattern']}] {rec['title']}</b> — {rec['reason']} "
                    f"<i>Suggested actions:</i> {' '.join(rec['actions'])}",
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
        canvas.line(16 * mm, 13 * mm, A4[0] - 16 * mm, 13 * mm)
        canvas.drawString(16 * mm, 8.5 * mm, f"VM Pulse · Virtual Machine Resource Monitoring System · {machine_name}")
        canvas.drawRightString(A4[0] - 16 * mm, 8.5 * mm, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return buf.getvalue()
