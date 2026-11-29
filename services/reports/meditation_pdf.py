"""Create a user-friendly PDF summary for a completed meditation session."""

from io import BytesIO
import unicodedata
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


NAVY = colors.HexColor("#17203d")
GREEN = colors.HexColor("#648a35")
TEAL = colors.HexColor("#118d87")
MUTED = colors.HexColor("#697487")
LINE = colors.HexColor("#e1e6dc")
PALE = colors.HexColor("#f3f7ef")


def _plain(value):
    replacements = {"–": "-", "—": "-", "·": " | ", "’": "'", "≥": ">=", "≤": "<=", "✓": "Yes"}
    value = str(value if value is not None else "")
    for old, new in replacements.items():
        value = value.replace(old, new)
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")


def _p(text, style):
    return Paragraph(escape(_plain(text)), style)


def _clock(seconds):
    seconds = max(0, int(float(seconds or 0)))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def build_meditation_report_pdf(report):
    """Render a concise, printable summary from a saved meditation report."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=17 * mm, leftMargin=17 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm,
                            title="FitFlow Motion - Meditation Report", author="FitFlow Motion")
    base = getSampleStyleSheet()
    styles = {
        "eyebrow": ParagraphStyle("MedEyebrow", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8, leading=11, textColor=GREEN, spaceAfter=4),
        "title": ParagraphStyle("MedTitle", parent=base["Title"], fontName="Helvetica-Bold", fontSize=23, leading=28, textColor=NAVY, alignment=0),
        "meta": ParagraphStyle("MedMeta", parent=base["Normal"], fontSize=9, leading=13, textColor=MUTED),
        "section": ParagraphStyle("MedSection", parent=base["Heading2"], fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=NAVY, spaceBefore=8, spaceAfter=7),
        "metric": ParagraphStyle("MedMetric", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=NAVY),
        "small": ParagraphStyle("MedSmall", parent=base["Normal"], fontSize=8.5, leading=12, textColor=MUTED),
        "body": ParagraphStyle("MedBody", parent=base["Normal"], fontSize=9, leading=13, textColor=NAVY),
        "head": ParagraphStyle("MedHead", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=GREEN),
    }
    details = report.get("details") or {}
    duration = int(report.get("duration_minutes") or 0) * 60
    active = details.get("active_seconds") or duration
    coverage = details.get("tracking_coverage_percent")
    consistency = details.get("posture_consistency_percent")
    story = [
        _p("YOUR SESSION SUMMARY", styles["eyebrow"]),
        _p("Meditation report", styles["title"]),
        _p(f"{report.get('session_time') or 'Session date unavailable'}  |  {report.get('duration_minutes', 0)} minute plan  |  {report.get('music') or 'No music'}", styles["meta"]),
        Spacer(1, 8 * mm),
        _p("SESSION AT A GLANCE", styles["eyebrow"]),
    ]
    values = [
        [
            _p(_clock(active), styles["metric"]),
            _p(f"{float(coverage):.0f}%" if coverage is not None else "Not available", styles["metric"]),
            _p(f"{float(consistency):.0f}%" if consistency is not None else "Not enough data", styles["metric"]),
        ],
        [_p("Session time", styles["small"]), _p("Camera tracking coverage", styles["small"]), _p("Posture consistency estimate", styles["small"])],
    ]
    cards = Table(values, colWidths=[(A4[0] - 34 * mm) / 3] * 3)
    cards.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), PALE), ("BOX", (0, 0), (-1, -1), .6, LINE),
                               ("INNERGRID", (0, 0), (-1, -1), .6, colors.white), ("LEFTPADDING", (0, 0), (-1, -1), 9),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 8),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 7), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story.extend([cards, Spacer(1, 7 * mm), _p("POSTURE CHECKS", styles["eyebrow"])])
    checks = details.get("checks") or []
    if checks:
        rows = [[_p("OBSERVABLE CHECK", styles["head"]), _p("TIME IN READY RANGE", styles["head"]), _p("NEEDS ADJUSTMENT", styles["head"]), _p("ESTIMATE", styles["head"])]]
        for check in checks:
            pct = check.get("consistency_percent")
            rows.append([_p(check.get("label", "Posture check"), styles["body"]),
                         _p(f"{float(check.get('good_seconds') or 0):.1f} sec", styles["body"]),
                         _p(f"{float(check.get('adjustment_seconds') or 0):.1f} sec", styles["body"]),
                         _p(f"{float(pct):.0f}%" if pct is not None else "—", styles["body"])])
        table = Table(rows, colWidths=[65 * mm, 34 * mm, 38 * mm, 25 * mm], repeatRows=1)
        table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), PALE), ("LINEBELOW", (0, 0), (-1, 0), .6, LINE),
                                   ("LINEBELOW", (0, 1), (-1, -1), .4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                                   ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        story.extend([table, Spacer(1, 7 * mm)])
    else:
        story.extend([_p("No detailed posture samples were saved for this session.", styles["small"]), Spacer(1, 6 * mm)])

    if details.get("movement_events") is not None:
        story.extend([
            _p("BODY MOVEMENT", styles["eyebrow"]),
            _p(f"{int(details['movement_events'])} sustained movement events detected.", styles["body"]),
            _p("Body stability compares visible shoulder and hip movement with the seated baseline. The posture-check table shows measured steady time. Camera movement can affect this estimate.", styles["small"]),
            Spacer(1, 6 * mm),
        ])
    story.append(_p("MOMENTS TO REVIEW", styles["eyebrow"]))
    timeline = details.get("timeline") or []
    if timeline:
        rows = [[_p("SESSION TIME", styles["head"]), _p("CAMERA OBSERVATION", styles["head"])]]
        for item in timeline:
            if item.get("status") == "adjustment":
                reasons = item.get("reasons") or ["One or more posture checks were outside the ready range; the specific check was not recorded."]
                label = "Posture adjustment: " + " ".join(reasons)
            else:
                label = "Pose could not be assessed. Move back into view and keep your face and shoulders visible."
            rows.append([_p(f"{_clock(item.get('start_seconds'))} - {_clock(item.get('end_seconds'))}", styles["body"]), _p(label, styles["body"])])
        table = Table(rows, colWidths=[45 * mm, 117 * mm], repeatRows=1)
        table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), PALE), ("LINEBELOW", (0, 0), (-1, 0), .6, LINE),
                                   ("LINEBELOW", (0, 1), (-1, -1), .4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                                   ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        story.extend([table, Spacer(1, 6 * mm)])
    else:
        story.extend([_p("No sustained adjustment or camera visibility intervals were recorded.", styles["small"]), Spacer(1, 6 * mm)])

    story.extend([_p("HOW TO READ THIS REPORT", styles["eyebrow"]),
                  _p("These are estimates from visible camera landmarks and the app's seated-posture checks. Tracking coverage is shown separately so missed or unclear camera frames are not counted as poor posture. The report cannot determine whether you were focused, relaxed, breathing correctly, or meditating well; it is not a medical assessment.", styles["small"])])

    def chrome(canvas, page_doc):
        canvas.saveState()
        width, height = A4
        canvas.setFillColor(GREEN)
        canvas.rect(0, height - 7 * mm, width, 7 * mm, stroke=0, fill=1)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(page_doc.leftMargin, 11 * mm, "FITFLOW MOTION  |  PERSONAL MEDITATION SUMMARY")
        canvas.drawRightString(width - page_doc.rightMargin, 11 * mm, f"Page {page_doc.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=chrome, onLaterPages=chrome)
    return buffer.getvalue()
