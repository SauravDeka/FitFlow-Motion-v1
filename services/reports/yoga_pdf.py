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
    PageBreak,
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

    details = report.get("details") or {}
    postures = details.get("postures", [])
    demo = bool(details.get("is_demo"))
    story = []

    def table(rows, widths):
        result = Table([[_p(value, styles["small"] if i else styles["table_head"]) for value in row] for i, row in enumerate(rows)], colWidths=[value*mm for value in widths], repeatRows=1)
        result.setStyle(TableStyle([
            ("BACKGROUND", (0,0), (-1,0), PALE),
            ("ROWBACKGROUNDS", (0,1), (-1,-1), [WHITE, colors.HexColor("#fafbf8")]),
            ("GRID", (0,0), (-1,-1), .3, LINE), ("VALIGN", (0,0), (-1,-1), "TOP"),
            ("TOPPADDING", (0,0), (-1,-1), 6), ("BOTTOMPADDING", (0,0), (-1,-1), 6),
        ]))
        return result

    def score_text(posture):
        value = (posture.get("reference_comparison") or {}).get("similarity", {}).get("percent")
        return f"{value}%" if value is not None else "Not scored"

    def short_label(angle):
        name = {"elbow":"Elbow", "knee":"Knee", "v_angle":"Body line"}.get(angle.get("measurement"), angle.get("label", "Angle"))
        return name + " / " + angle.get("side", "") + (" / " + angle["leg_role"] if angle.get("leg_role") else "")

    story.extend([_p("YOUR PRACTICE, IN REVIEW", styles["eyebrow"]), _p("Surya Namaskar", styles["title"]),
                  _p(f"{report.get('session_time', 'Date unavailable')} | {float(report.get('duration_seconds') or 0):.1f} seconds", styles["meta"]), Spacer(1, 6*mm)])
    if demo:
        story.extend([_p("SIMULATED SAMPLE - NOT YOUR CAMERA RESULTS", styles["posture"]), _p("Invented measurements demonstrate the report layout and scoring behaviour.", styles["small"]), Spacer(1, 5*mm)])
    scored = sum(score_text(p) != "Not scored" for p in postures)
    checks = report.get("estimate_percent")
    story.append(table([
        ["COMPLETED", "WITH SIMILARITY DATA", "APP CHECKS MET", "TRACKING COVERAGE"],
        [f"{report.get('completed_postures', 0)} / 12", f"{scored} / {len(postures)}", f"{checks}%" if checks is not None else "Unavailable", f"{float(report.get('tracking_coverage') or 0):.0f}%"],
    ], [42, 48, 43, 43]))
    story.extend([Spacer(1, 5*mm), _p("Experimental reference similarity", styles["section"]), _p("A project-defined comparison of selected measured joints. This is not percent correct, a safety grade or a whole-body assessment. Missing or uncertain references are excluded, not scored as zero. Plank uses a separate project-defined reference.", styles["body"]), Spacer(1, 4*mm)])
    overview = [["STEP / POSTURE", "SIMILARITY", "JOINT TYPES", "REFERENCE"]]
    for posture in postures:
        comparison = posture.get("reference_comparison") or {}
        similarity = comparison.get("similarity", {})
        overview.append([f"{posture.get('number', 0):02d}  {posture.get('name', 'Posture')}", score_text(posture), f"{similarity.get('compared_joints', 0)} / {similarity.get('expected_joints', 2)}", "Project / plank" if comparison and not comparison.get("source_url") else "Study / exploratory" if comparison else "Unavailable"])
    if len(overview)>1:
        story.append(table(overview,[82,30,26,38]))
    story.extend([Spacer(1,5*mm), _p("How to use the result", styles["section"]), _p("Start with the practice tip on each posture. Review measurements alongside the tutorial. A high score can reflect only one joint type; check the coverage column. Avoid forcing your body toward a study average.", styles["body"])])

    for index, posture in enumerate(postures):
        # Two compact posture sections per page; long/legacy data can still flow.
        if index % 2 == 0:
            story.append(PageBreak())
        comparison = posture.get("reference_comparison") or {}
        similarity = comparison.get("similarity", {})
        evidence = posture.get("angle_evidence") or {}
        heading = table([[f"{posture.get('number', 0):02d}  {posture.get('name', 'Posture')}", score_text(posture) + " experimental similarity"]],[112,64])
        story.extend([heading, Spacer(1,2*mm), _p(f"Time in pose: {float(posture.get('hold_seconds') or 0):.1f}s | {similarity.get('compared_joints', 0)}/{similarity.get('expected_joints', 2)} joint types compared",styles["small"])])
        source = "Project-defined plank geometry" if comparison and not comparison.get("source_url") else "Mullerpatan et al. (2019), Table 1 - experimental conversion" if comparison else "Reference data unavailable in this saved report"
        story.append(_p(source,styles["small"]))
        if evidence.get("variants"):
            story.append(_p("Recorded variant: " + ", ".join(evidence["variants"]), styles["small"]))
        rows = [["MEASUREMENT", "ESTIMATE", "REFERENCE", "DIFFERENCE"]]
        for angle in comparison.get("rows", []):
            value, target, delta = angle.get("measured_degrees"), angle.get("reference_degrees"), angle.get("difference_degrees")
            rows.append([short_label(angle), f"{value} deg" if value is not None else "Not measured", f"{target} deg" if target is not None else "Unavailable", f"{delta:+.1f} deg" if delta is not None else "Not compared"])
        if len(rows)>1:
            story.extend([Spacer(1,2*mm),table(rows,[65,37,37,37])])
        elif not evidence:
            story.append(_p("Angle measurements unavailable in this report. Complete a new session to collect them.",styles["small"]))
        else:
            story.append(_p("No reliable comparison is available for this posture.",styles["small"]))
        story.extend([Spacer(1,2*mm),_p("FOR YOUR NEXT ROUND",styles["eyebrow"]),_p(comparison.get("practice_tip", "Review the tutorial and keep the required landmarks visible."),styles["body"]),_p(comparison.get("review_focus", (comparison.get("guidance") or ["No similarity score was saved for this report."])[0]),styles["small"])])
        reasons = list(dict.fromkeys(a.get("reference_reason") or a.get("reason") for a in comparison.get("rows",[]) if a.get("reference_reason") or a.get("reason")))
        for reason in reasons:
            story.append(_p(reason,styles["small"]))
        for note in posture.get("limitations",[]):
            story.append(_p(note,styles["small"]))
        story.append(Spacer(1,7*mm))

    story.extend([PageBreak(),_p("METHOD & REFERENCES",styles["eyebrow"]),_p("What the numbers mean",styles["title"])])
    sections = [
        ("Experimental similarity - formula v1", "For each eligible side and joint: max(0, 100 x (1 - absolute difference / 45 degrees)). Average the sides within each joint, then average the measured joint types equally. The 45-degree scale is an unvalidated project choice, not a tolerance from the paper. An exact match gives 100; a difference of 45 degrees or more gives 0. Neither implies correct or unsafe posture."),
        ("Measurements and coverage", "Use the median from the final accepted second. Comparisons require at least three samples over 0.5 seconds, at least 70% sample coverage and at most 15 degrees observed variation. These are project data-quality rules. World-landmark and image-depth measurements are not mixed. Missing references and poor measurements are excluded. Left/right and lunge front/rear identities are retained."),
        ("Research reference", "Mullerpatan RP, Agarwal BM, Shetty T, Nehete GR, Narasipura OS (2019). Kinematics of Suryanamaskar Using Three-Dimensional Motion Capture. International Journal of Yoga 12(2):124-131. DOI: 10.4103/ijoy.IJOY_26_18. Table 1. https://pmc.ncbi.nlm.nih.gov/articles/PMC6521759/"),
        ("Compatibility limits", "Estimated flexion = 180 minus the landmark included angle. This is only an approximation to anatomical motion-capture flexion. Knee hyperextension cannot be distinguished. Unclear knee references are withheld. Hip, spine and shoulder measures are excluded from similarity. Step-5 plank uses straight-chain geometry, not the study's mountain pose."),
        ("App checks are separate", "App checks met is the proportion of assessable detection checks passed. It is independent of reference similarity and must not be presented as research-based accuracy. The report samples accepted holds, not all movement throughout the session. No combined research/plank session score is calculated."),
        ("Validation status", "The software has regression tests, but the webcam measurements and scoring formula have not been validated against instructor labels or calibrated motion capture. Use the report as exploratory feedback. Historical reports are preserved; new scoring is not silently applied to previous sessions."),
    ]
    for title, text in sections:
        story.extend([_p(title,styles["section"]),_p(text,styles["body"])])
    def chrome(canvas, current_doc):
        _page_chrome(canvas,current_doc)
        if demo:
            canvas.saveState();canvas.setFont("Helvetica-Bold",8);canvas.setFillColor(WHITE)
            canvas.drawString(17*mm,A4[1]-5.3*mm,"SIMULATED SAMPLE - NOT A REAL USER SESSION");canvas.restoreState()
    doc.build(story,onFirstPage=chrome,onLaterPages=chrome)
    return buffer.getvalue()
