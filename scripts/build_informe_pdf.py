#!/usr/bin/env python3
"""Genera docs/INFORME_TECNICO.pdf desde docs/INFORME_TECNICO.md.

Uso:  py scripts/build_informe_pdf.py
Requiere: pip install reportlab
"""

import html
import re
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "INFORME_TECNICO.md"
DST = ROOT / "docs" / "INFORME_TECNICO.pdf"

AZUL = colors.HexColor("#1f3a5f")
CELESTE = colors.HexColor("#2e6da4")
GRIS = colors.HexColor("#666666")


def diagram():
    d = Drawing(500, 300)
    def box(x, y, w, h, title, sub, fill):
        d.add(Rect(x, y, w, h, strokeColor=AZUL, fillColor=fill, strokeWidth=1))
        d.add(String(x + w / 2, y + h - 16, title, fontName="Helvetica-Bold", fontSize=9, textAnchor="middle"))
        d.add(String(x + w / 2, y + h - 30, sub, fontName="Helvetica", fontSize=7.5, textAnchor="middle", fillColor=GRIS))
    def arrow(x1, y1, x2, y2, label):
        d.add(Line(x1, y1, x2, y2, strokeColor=AZUL, strokeWidth=1))
        d.add(String(x1 + (x2 - x1) / 2, y1 + (y2 - y1) / 2 + 3, label, fontName="Helvetica", fontSize=7, textAnchor="middle", fillColor=AZUL))
    box(8, 225, 110, 52, "CLIENTE", "login + Bearer JWT", colors.white)
    box(195, 225, 140, 52, "auth-service :8001", "JWT RS256 · JWKS · /metrics", colors.HexColor("#dce9f7"))
    box(195, 110, 140, 52, "api-service :8002", "/api/pagos · valida JWKS", colors.HexColor("#e2f2e2"))
    box(195, 15, 140, 52, "PROMETHEUS :9090", "scrape /metrics 15s", colors.HexColor("#fdeed3"))
    box(8, 110, 110, 52, "GRAFANA :3000", "dashboard + 3 reglas", colors.HexColor("#fde3e3"))
    box(360, 110, 132, 52, "TELEGRAM (SRE)", "FIRING / RESOLVED", colors.HexColor("#dce9f7"))
    arrow(118, 251, 195, 251, "login")
    arrow(265, 225, 265, 162, "JWT + JWKS")
    arrow(230, 110, 230, 67, "/metrics")
    arrow(300, 110, 300, 67, "/metrics")
    arrow(118, 136, 195, 136, "consulta/query")
    arrow(335, 136, 360, 136, "alerta")
    d.add(String(250, 290, "Arquitectura: identidad + API + observabilidad + alertas", fontName="Helvetica-Bold", fontSize=10, textAnchor="middle", fillColor=AZUL))
    return d


def inline(text):
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`([^`]+)`", r'<font face="Courier">\1</font>', text)
    return text


def build():
    styles = getSampleStyleSheet()
    s_title = ParagraphStyle("T", parent=styles["Title"], fontSize=20, leading=24, textColor=AZUL)
    s_sub = ParagraphStyle("ST", parent=styles["Normal"], fontSize=12, leading=15, alignment=TA_CENTER, textColor=CELESTE)
    s_h1 = ParagraphStyle("H1", parent=styles["Heading1"], fontSize=14, leading=17, textColor=AZUL, spaceBefore=14, spaceAfter=6)
    s_h2 = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=11.5, leading=14, textColor=CELESTE, spaceBefore=10, spaceAfter=4)
    s_body = ParagraphStyle("B", parent=styles["BodyText"], fontSize=10, leading=13.5, alignment=TA_JUSTIFY, spaceAfter=6)
    s_bullet = ParagraphStyle("BUL", parent=s_body, leftIndent=14, bulletIndent=2, spaceAfter=3)
    s_code = ParagraphStyle("C", parent=styles["Code"], fontSize=8.5, leading=11, leftIndent=6)

    story = []
    lines = SRC.read_text(encoding="utf-8").splitlines()
    i = 0
    table_buf = []
    code_buf = None
    inserted_diagram = False

    def flush_table():
        nonlocal table_buf
        if not table_buf:
            return
        rows = []
        for raw in table_buf:
            cells = [c.strip() for c in raw.strip().strip("|").split("|")]
            if all(set(c) <= set("-: ") and c for c in cells):
                continue
            rows.append([Paragraph(inline(c), s_body) for c in cells])
        if rows:
            ncols = max(len(r) for r in rows)
            for r in rows:
                while len(r) < ncols:
                    r.append(Paragraph("", s_body))
            t = Table(rows, repeatRows=1, hAlign="LEFT")
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), AZUL),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#999999")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef3f9")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]))
            story.append(Spacer(1, 4))
            story.append(t)
            story.append(Spacer(1, 8))
        table_buf = []

    while i < len(lines):
        line = lines[i]
        i += 1
        if code_buf is not None:
            if line.strip().startswith("```"):
                story.append(Preformatted("\n".join(code_buf), s_code))
                code_buf = None
            else:
                code_buf.append(line)
            continue
        if line.strip().startswith("```"):
            flush_table()
            code_buf = []
            continue
        if line.startswith("|"):
            table_buf.append(line)
            continue
        flush_table()
        s = line.strip()
        if not s:
            continue
        if s.startswith("# "):
            story.append(Paragraph(inline(s[2:]), s_title))
        elif s.startswith("## "):
            story.append(Paragraph(inline(s[3:]), s_h1))
            if not inserted_diagram and "Arquitectura" in s:
                story.append(diagram())
                story.append(Spacer(1, 8))
                inserted_diagram = True
        elif s.startswith("### "):
            story.append(Paragraph(inline(s[4:]), s_h2))
        elif s.startswith("- "):
            story.append(Paragraph(inline(s[2:]), s_bullet, bulletText="•"))
        else:
            story.append(Paragraph(inline(s), s_body))

    flush_table()
    story.append(PageBreak())
    story.append(Paragraph("Anexo — Comandos de reproducción", s_h1))
    story.append(Preformatted(
        "docker compose --profile observability up -d --build\n"
        "python3 scripts/setup_grafana_alerting.py --test\n"
        "python3 scripts/simulate_incidents.py\n"
        "curl http://localhost:8001/metrics | grep http_requests_total",
        s_code,
    ))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(GRIS)
        canvas.drawString(2 * cm, 1.2 * cm, "Sistema Distribuido AWS + Observabilidad — JWT RS256 · Prometheus · Grafana · Telegram")
        canvas.drawRightString(LETTER[0] - 2 * cm, 1.2 * cm, f"página {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(str(DST), pagesize=LETTER, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=2.2 * cm,
                            title="Sistema Distribuido AWS + Observabilidad — Informe Técnico", author="Aplicaciones Distribuidas")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    print(f"PDF generado: {DST} ({DST.stat().st_size} bytes)")


if __name__ == "__main__":
    build()
