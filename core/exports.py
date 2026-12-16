"""Excel / CSV / PDF export helpers used by every list and report."""
import csv
import datetime
import io
from decimal import Decimal
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone


def _plain(v):
    if v is None:
        return ""
    if isinstance(v, (Decimal, int, float)):
        return v
    if isinstance(v, datetime.datetime):
        if timezone.is_aware(v):
            v = timezone.localtime(v)
        return v.strftime("%d-%m-%Y %H:%M")
    if isinstance(v, datetime.date):
        return v.strftime("%d-%m-%Y")
    return str(v)


def _fname(title, ext):
    safe = "".join(c if c.isalnum() else "_" for c in title)[:60]
    return f"{safe}_{timezone.localdate():%Y%m%d}.{ext}"


def export_csv(title, columns, rows):
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{_fname(title, "csv")}"'
    resp.write("\ufeff")      # so that Excel reads Tamil letters correctly
    w = csv.writer(resp)
    w.writerow(columns)
    for r in rows:
        w.writerow([_plain(v) for v in r])
    return resp


def export_xlsx(title, columns, rows, subtitle=""):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "".join(ch for ch in title if ch not in "/\\?*[]:")[:30] or "Report"
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([subtitle or f"Generated {timezone.localtime():%d-%m-%Y %H:%M}"])
    ws.append([])
    ws.append(list(columns))
    hdr = ws.max_row
    for c in ws[hdr]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="16325C")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for r in rows:
        out = []
        for v in r:
            v = _plain(v)
            if isinstance(v, Decimal):
                v = float(v)
            out.append(v)
        ws.append(out)
    for i, col in enumerate(columns, 1):
        width = max([len(str(col))] + [len(str(_plain(r[i - 1]))) for r in rows[:500] if i - 1 < len(r)] + [8])
        ws.column_dimensions[get_column_letter(i)].width = min(width + 2, 45)
    ws.freeze_panes = ws.cell(row=hdr + 1, column=1)
    buf = io.BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{_fname(title, "xlsx")}"'
    return resp


def export_pdf(title, columns, rows, subtitle=""):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from .models import Config

    buf = io.BytesIO()
    pagesize = landscape(A4) if len(columns) > 6 else A4
    doc = SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=10 * mm, rightMargin=10 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title=title)
    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=7, leading=8.5)
    head = styles["BodyText"].clone("head", fontSize=7, leading=8.5, textColor=colors.white, fontName="Helvetica-Bold")
    story = [Paragraph(f"<b>{Config.get('company_name')}</b>", styles["Title"]),
             Paragraph(title, styles["Heading2"]),
             Paragraph(subtitle or f"Generated {timezone.localtime():%d-%m-%Y %H:%M}", styles["Normal"]),
             Spacer(1, 4 * mm)]
    data = [[Paragraph(str(c), head) for c in columns]]
    for r in rows:
        data.append([Paragraph(escape(str(_plain(v))), small) for v in r])
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#16325C")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#B0B8C4")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F5F9")]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(t)
    doc.build(story)
    resp = HttpResponse(buf.getvalue(), content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{_fname(title, "pdf")}"'
    return resp


def export(fmt, title, columns, rows, subtitle=""):
    rows = [list(r) for r in rows]
    if fmt == "csv":
        return export_csv(title, columns, rows)
    if fmt == "xlsx":
        return export_xlsx(title, columns, rows, subtitle)
    if fmt == "pdf":
        return export_pdf(title, columns, rows, subtitle)
    return None
