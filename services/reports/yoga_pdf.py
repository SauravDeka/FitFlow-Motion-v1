"""Create a readable PDF summary for a completed Surya Namaskar round."""

from io import BytesIO
import unicodedata
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


NAVY = colors.HexColor("#17203d")
GREEN = colors.HexColor("#648a35")
TEAL = colors.HexColor("#118d87")
MUTED = colors.HexColor("#697487")
LINE = colors.HexColor("#e1e6dc")
PALE = colors.HexColor("#f3f7ef")
WHITE = colors.white


def _plain(value):
    """Normalize UI text to printable, built-in Helvetica characters."""
    value = str(value if value is not None else "")
    replacements = {
        "–": "-", "—": "-", "−": "-", "·": " | ", "’": "'", "‘": "'",
        "“": '"', "”": '"', "≥": ">=", "≤": "<=", "✓": "Met", "•": "-",
        "→": ">", "←": "<", "°": " deg",
    }
    for old, new in replacements.items():
        value = value.replace(old, new)
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")


def _p(text, style):
    return Paragraph(escape(_plain(text)), style)


def _page_chrome(canvas, doc):
    canvas.saveState()
    width, height = A4
    canvas.setFillColor(GREEN)
    canvas.rect(0, height - 8 * mm, width, 8 * mm, stroke=0, fill=1)
    canvas.setFont("Helvetica-Bold", 8)
    canvas.setFillColor(NAVY)
    canvas.drawString(doc.leftMargin, 12 * mm, "FITFLOW MOTION  |  PERSONAL PRACTICE REPORT")
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    canvas.drawRightString(width - doc.rightMargin, 12 * mm, f"Page {doc.page}")
    canvas.setStrokeColor(LINE)
    canvas.line(doc.leftMargin, 16 * mm, width - doc.rightMargin, 16 * mm)
    canvas.restoreState()


def build_yoga_report_pdf(report):
    """Return the report as a multi-page, user-friendly PDF attachment."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=17 * mm,
        leftMargin=17 * mm,
        topMargin=17 * mm,
        bottomMargin=22 * mm,
        title="FitFlow Motion - Surya Namaskar Report",
        author="FitFlow Motion",
        subject="Camera-based Surya Namaskar session summary",
    )

    base = getSampleStyleSheet()
    styles = {
        "eyebrow": ParagraphStyle("FitEyebrow", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8, leading=11, textColor=GREEN, spaceAfter=4),
        "title": ParagraphStyle("FitTitle", parent=base["Title"], fontName="Helvetica-Bold", fontSize=23, leading=27, textColor=NAVY, alignment=TA_LEFT, spaceAfter=5),
        "meta": ParagraphStyle("FitMeta", parent=base["Normal"], fontSize=9, leading=13, textColor=MUTED),
        "section": ParagraphStyle("FitSection", parent=base["Heading2"], fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=NAVY, spaceBefore=8, spaceAfter=7),
        "posture": ParagraphStyle("FitPosture", parent=base["Heading3"], fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=NAVY),
        "small": ParagraphStyle("FitSmall", parent=base["Normal"], fontSize=8, leading=11, textColor=MUTED),
        "body": ParagraphStyle("FitBody", parent=base["BodyText"], fontSize=8.5, leading=12, textColor=NAVY),
        "body_right": ParagraphStyle("FitBodyRight", parent=base["BodyText"], fontSize=8.5, leading=12, textColor=NAVY, alignment=TA_RIGHT),
        "table_head": ParagraphStyle("FitTableHead", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=7.5, leading=9, textColor=GREEN),
        "status": ParagraphStyle("FitStatus", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=7.5, leading=9, textColor=NAVY),
        "note": ParagraphStyle("FitNote", parent=base["Normal"], fontSize=8, leading=11, textColor=MUTED),
    }

    details = report.get("details", {})
    story = [
        _p("YOUR SESSION SUMMARY", styles["eyebrow"]),
        _p("Surya Namaskar report", styles["title"]),
        _p(f"{report.get('session_time', 'Session date unavailable')}  |  {float(report.get('duration_seconds') or 0):.1f} seconds", styles["meta"]),
        Spacer(1, 9 * mm),
        _p("AT A GLANCE", styles["eyebrow"]),
    ]

    estimate = report.get("estimate_percent")
    summary = [
        [
            _p(f"{report.get('completed_postures', 0)} / 12", styles["title"]),
            _p(f"{float(estimate):.0f}%" if estimate is not None else "Not enough data", styles["title"]),
        ],
        [
            _p("Postures completed", styles["small"]),
            _p("Measurable checks met", styles["small"]),
        ],
        [
            _p(f"{float(report.get('tracking_coverage') or 0):.0f}%", styles["title"]),
            _p(f"{int(details.get('checks_to_adjust', 0) or 0)}", styles["title"]),
        ],
        [
            _p("Camera tracking coverage", styles["small"]),
            _p("Checks needing adjustment", styles["small"]),
        ],
    ]
    summary_table = Table(summary, colWidths=[(A4[0] - 34 * mm) / 2] * 2)
    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PALE),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, WHITE),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.extend([summary_table, Spacer(1, 7 * mm), _p("POSTURE DETAILS", styles["eyebrow"])])

    postures = details.get("postures", [])
    for posture in postures:
        score = posture.get("estimate_percent")
        heading = Table([[
            _p(f"{int(posture.get('number', 0)):02d}", styles["eyebrow"]),
            _p(posture.get("label") or posture.get("name") or "Posture", styles["posture"]),
            _p(f"{score}% estimated" if score is not None else "Limited data", styles["body_right"]),
        ]], colWidths=[13 * mm, 105 * mm, 52 * mm])
        heading.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), PALE),
            ("BOX", (0, 0), (-1, -1), 0.5, LINE),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        meta = _p(
            f"Steady hold: {float(posture.get('hold_seconds') or 0):.1f} sec  |  "
            f"Stable frames reviewed: {int(posture.get('stable_evidence_frames') or 0)}",
            styles["small"],
        )
        rows = [[_p("CHECK", styles["table_head"]), _p("APP RULE", styles["table_head"]), _p("RESULT", styles["table_head"]), _p("STABLE SAMPLES", styles["table_head"])]]
        row_statuses = []
        for check in posture.get("checks", []):
            status = check.get("status", "unavailable")
            status_text = {"met": "Met", "adjust": "Needs adjustment", "unavailable": "Not visible"}.get(status, "Not assessed")
            percent = check.get("met_percent")
            sample_text = f"{percent}% in range" if percent is not None else "-"
            rows.append([
                _p(check.get("label", "Posture check"), styles["body"]),
                _p(check.get("target") or "-", styles["small"]),
                _p(status_text, styles["status"]),
                _p(sample_text, styles["body_right"]),
            ])
            row_statuses.append(status)
        checks_table = Table(rows, colWidths=[60 * mm, 56 * mm, 32 * mm, 22 * mm], repeatRows=1)
        check_styles = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#fafbf8")),
            ("LINEBELOW", (0, 0), (-1, 0), 0.6, LINE),
            ("LINEBELOW", (0, 1), (-1, -1), 0.35, LINE),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]
        for row_index, status in enumerate(row_statuses, start=1):
            tint = GREEN if status == "met" else colors.HexColor("#a87926") if status == "adjust" else MUTED
            check_styles.append(("TEXTCOLOR", (2, row_index), (2, row_index), tint))
        checks_table.setStyle(TableStyle(check_styles))
        block = [heading, Spacer(1, 2 * mm), meta, Spacer(1, 2 * mm), checks_table]
        for limitation in posture.get("limitations", []):
            block.extend([Spacer(1, 1 * mm), _p(limitation, styles["small"])])
        story.extend([Spacer(1, 4 * mm), KeepTogether(block)])

    story.extend([
        Spacer(1, 6 * mm),
        _p("HOW TO READ THIS REPORT", styles["eyebrow"]),
        _p("The estimated percentage is based on measurable checks within the app's current posture rules. Tracking coverage shows how much the camera could assess. 'Not visible' means the required landmarks were unclear; it does not mean the posture was incorrect. Results are approximate camera estimates, not medical advice or an expert form assessment.", styles["note"]),
    ])
    for limitation in details.get("limitations", []):
        story.extend([Spacer(1, 2 * mm), _p(limitation, styles["note"])])

    doc.build(story, onFirstPage=_page_chrome, onLaterPages=_page_chrome)
    return buffer.getvalue()
