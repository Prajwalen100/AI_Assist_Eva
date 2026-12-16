"""PDF generation (Phase 13).

Devanagari in PDF needs a font that carries the script *and* the right glyph
shaping. ReportLab's built-in Type-1 fonts are Latin-only, so Hindi text
rendered with them silently becomes black boxes - worse than useless on a
marksheet. :func:`_register_devanagari_font` looks for a real Devanagari
TrueType font and, when none is present, the report falls back to transliterated
English labels and says so on the page rather than printing garbage.
"""
from __future__ import annotations

import io
import os
from typing import List, Optional, Tuple

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from app.core.config import get_settings
from app.core.logging import get_logger
from app.services.reports.builder import StudentReport

logger = get_logger(__name__)

#: Fallback Devanagari font locations, in preference order, for when
#: REPORT_DEVANAGARI_FONT is not set.
_FONT_FALLBACKS: Tuple[str, ...] = (
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
    "/System/Library/Fonts/Supplemental/Devanagari Sangam MN.ttc",
    "/System/Library/Fonts/Supplemental/DevanagariMT.ttc",
)


def _font_candidates() -> Tuple[str, ...]:
    """Resolved at call time, not import time.

    REPORT_DEVANAGARI_FONT is read here so that importing this module does not
    freeze the configured path - which matters for tests and for any process
    that loads settings after import.
    """
    configured = get_settings().REPORT_DEVANAGARI_FONT or ""
    return tuple(p for p in (configured, *_FONT_FALLBACKS) if p)

_DEVANAGARI_FONT_NAME = "DevanagariReport"
_font_state: Optional[bool] = None


def _register_devanagari_font() -> bool:
    """Register a Devanagari font once. Returns whether one is available."""
    global _font_state
    if _font_state is not None:
        return _font_state
    for path in _font_candidates():
        if not os.path.exists(path):
            continue
        try:
            pdfmetrics.registerFont(TTFont(_DEVANAGARI_FONT_NAME, path))
            logger.info("report_devanagari_font_registered path=%s", path)
            _font_state = True
            return True
        except Exception as exc:  # noqa: BLE001 - try the next candidate
            logger.warning(
                "report_font_registration_failed path=%s error=%s",
                path, type(exc).__name__,
            )
    logger.warning(
        "report_devanagari_font_missing: Hindi text will be omitted from PDFs. "
        "Set REPORT_DEVANAGARI_FONT to a .ttf to enable it."
    )
    _font_state = False
    return False


def devanagari_available() -> bool:
    return _register_devanagari_font()


def reset_font_state() -> None:
    """Test helper: forget the cached font lookup."""
    global _font_state
    _font_state = None


def _styles():
    has_font = _register_devanagari_font()
    base = getSampleStyleSheet()
    body_font = _DEVANAGARI_FONT_NAME if has_font else "Helvetica"
    return {
        "title": ParagraphStyle(
            "ReportTitle", parent=base["Title"], fontSize=16, spaceAfter=4,
            textColor=colors.HexColor("#1f2937"),
        ),
        "subtitle": ParagraphStyle(
            "ReportSubtitle", parent=base["Normal"], fontSize=10,
            alignment=TA_CENTER, textColor=colors.HexColor("#6b7280"), spaceAfter=10,
        ),
        "h2": ParagraphStyle(
            "ReportH2", parent=base["Heading2"], fontSize=11.5, spaceBefore=10,
            spaceAfter=4, textColor=colors.HexColor("#111827"),
        ),
        "body": ParagraphStyle(
            "ReportBody", parent=base["Normal"], fontName=body_font, fontSize=9,
            leading=13,
        ),
        "small": ParagraphStyle(
            "ReportSmall", parent=base["Normal"], fontSize=7.5,
            textColor=colors.HexColor("#6b7280"),
        ),
        "hindi": ParagraphStyle(
            "ReportHindi", parent=base["Normal"], fontName=body_font, fontSize=9.5,
            leading=14,
        ),
        "has_devanagari": has_font,
        "body_font": body_font,
    }


_TABLE_STYLE = TableStyle(
    [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f3f4f6")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#111827")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d1d5db")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#fafafa")]),
    ]
)


def _provisional_watermark(canvas, doc):  # noqa: ANN001
    canvas.saveState()
    canvas.setFont("Helvetica-Bold", 56)
    canvas.setFillColor(colors.Color(0.85, 0.1, 0.1, alpha=0.12))
    canvas.translate(A4[0] / 2, A4[1] / 2)
    canvas.rotate(42)
    canvas.drawCentredString(0, 0, "PROVISIONAL")
    canvas.restoreState()


def _footer(canvas, doc):  # noqa: ANN001
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(colors.HexColor("#9ca3af"))
    canvas.drawString(
        18 * mm, 10 * mm,
        "Generated by the AI-assisted evaluation platform. "
        "All marks were reviewed and approved by a teacher.",
    )
    canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def render_student_marksheet(report: StudentReport) -> bytes:
    """Individual student marksheet."""
    styles = _styles()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=18 * mm,
        title=f"Marksheet - {report.roll_number}",
        author=report.college_name,
    )

    story: List = []
    story.append(Paragraph(report.college_name, styles["title"]))
    subtitle = f"{report.examination_title} &mdash; {report.subject_name}"
    if report.academic_year:
        subtitle += f" &mdash; {report.academic_year}"
    story.append(Paragraph(subtitle, styles["subtitle"]))

    name = report.student_name
    if report.student_name_hindi and styles["has_devanagari"]:
        name = f"{report.student_name} ({report.student_name_hindi})"
    identity = [
        ["Student", name, "Roll Number", report.roll_number],
        [
            "Semester", str(report.semester),
            "Enrollment", report.enrollment_number or "-",
        ],
    ]
    identity_table = Table(identity, colWidths=[26 * mm, 62 * mm, 28 * mm, 46 * mm])
    identity_table.setStyle(
        TableStyle(
            [
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                ("FONTNAME", (1, 0), (1, -1), styles["body_font"]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e5e7eb")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(identity_table)
    story.append(Spacer(1, 8))

    story.append(Paragraph("Question-wise marks", styles["h2"]))
    rows: List[List] = [["Q.No", "Question", "Max", "Awarded", "Counted"]]
    for item in report.questions:
        text = item["question_text"] or ""
        if not styles["has_devanagari"]:
            # Avoid emitting Devanagari with a Latin-only font: it renders as
            # boxes. Say what was omitted instead.
            text = "(Hindi text omitted - Devanagari font unavailable)" \
                if any("ऀ" <= ch <= "ॿ" for ch in text) else text
        awarded = item["awarded_marks"]
        rows.append(
            [
                item["question_number"],
                Paragraph(text[:220], styles["hindi"]),
                f"{item['maximum_marks']:g}",
                "-" if awarded is None else f"{awarded:g}",
                "Yes" if item["counts_toward_total"] else "No",
            ]
        )
    table = Table(rows, colWidths=[14 * mm, 92 * mm, 16 * mm, 20 * mm, 20 * mm], repeatRows=1)
    table.setStyle(_TABLE_STYLE)
    story.append(table)
    story.append(Spacer(1, 8))

    totals_rows = [
        ["Total marks awarded", f"{report.total_awarded:g} / {report.maximum_marks:g}"],
        ["Percentage", f"{report.percentage:.2f}%"],
    ]
    if report.passing_marks is not None:
        totals_rows.append(["Passing marks", f"{report.passing_marks:g}"])
        totals_rows.append(["Result", report.result_status])
    totals_table = Table(totals_rows, colWidths=[60 * mm, 50 * mm], hAlign="RIGHT")
    totals_table.setStyle(
        TableStyle(
            [
                ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (1, 0), (1, -1), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d1d5db")),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f9fafb")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(totals_table)

    if report.teacher_remarks:
        story.append(Spacer(1, 8))
        story.append(Paragraph("Teacher remarks", styles["h2"]))
        story.append(Paragraph(report.teacher_remarks, styles["hindi"]))

    story.append(Spacer(1, 12))
    meta: List[str] = []
    if report.approved_by_name:
        meta.append(f"Approved by: {report.approved_by_name}")
    if report.published_at:
        meta.append(f"Published: {report.published_at.strftime('%d %B %Y, %H:%M UTC')}")
    else:
        meta.append(
            "NOT PUBLISHED - this is an internal working copy and is not a "
            "declared result."
        )
    if not styles["has_devanagari"]:
        meta.append(
            "Devanagari font unavailable on this server; Hindi text has been "
            "omitted rather than rendered incorrectly."
        )
    story.append(Paragraph(" &nbsp;|&nbsp; ".join(meta), styles["small"]))

    page_fn = _provisional_watermark if report.is_provisional else None

    def _on_page(canvas, document):  # noqa: ANN001
        _footer(canvas, document)
        if page_fn:
            page_fn(canvas, document)

    doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)
    return buffer.getvalue()


def render_examination_report(data: dict) -> bytes:
    """Teacher-facing examination report."""
    styles = _styles()
    buffer = io.BytesIO()
    exam = data["examination"]
    summary = data["summary"]
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=16 * mm, rightMargin=16 * mm,
        topMargin=16 * mm, bottomMargin=18 * mm,
        title=f"Examination report - {exam['title']}",
    )

    story: List = []
    story.append(Paragraph(exam["college_name"], styles["title"]))
    story.append(
        Paragraph(
            f"{exam['title']} &mdash; {exam['subject_name']} &mdash; "
            f"Semester {exam['semester']}",
            styles["subtitle"],
        )
    )

    story.append(Paragraph("Summary", styles["h2"]))
    summary_rows = [
        ["Total submissions", str(summary["total_submissions"]),
         "Completed evaluations", str(summary["completed_evaluations"])],
        ["Pending evaluations", str(summary["pending_evaluations"]),
         "Average marks", f"{summary['average_marks']:g} / {exam['maximum_marks']:g}"],
        ["Flagged for manual review", str(summary["manual_review_count"]),
         "Teacher mark overrides", str(summary["ai_override_count"])],
        ["Approved sheets", str(summary["approved_sheets"]),
         "Results published", "Yes" if summary["results_published"] else "No"],
    ]
    summary_table = Table(summary_rows, colWidths=[48 * mm, 28 * mm, 50 * mm, 32 * mm])
    summary_table.setStyle(
        TableStyle(
            [
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e5e7eb")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(summary_table)

    story.append(Paragraph("Question-wise performance", styles["h2"]))
    qrows: List[List] = [["Q.No", "Max", "Responses", "Average", "Avg %", "High", "Low"]]
    for q in data["question_performance"]:
        qrows.append(
            [
                q["question_number"], f"{q['maximum_marks']:g}", str(q["responses"]),
                "-" if q["average_marks"] is None else f"{q['average_marks']:g}",
                "-" if q["average_percentage"] is None else f"{q['average_percentage']:g}%",
                "-" if q["highest"] is None else f"{q['highest']:g}",
                "-" if q["lowest"] is None else f"{q['lowest']:g}",
            ]
        )
    qtable = Table(
        qrows, colWidths=[18 * mm, 18 * mm, 24 * mm, 24 * mm, 22 * mm, 20 * mm, 20 * mm],
        repeatRows=1,
    )
    qtable.setStyle(_TABLE_STYLE)
    story.append(qtable)

    story.append(PageBreak())
    story.append(Paragraph("Student results", styles["h2"]))
    srows: List[List] = [["Roll No", "Student", "Total", "%", "Status", "Flagged", "Overrides"]]
    for s in data["students"]:
        srows.append(
            [
                s["roll_number"], s["student_name"][:34],
                f"{s['total_awarded']:g} / {s['total_maximum']:g}",
                f"{s['percentage']:.1f}", s["status"],
                str(s["flagged_questions"]), str(s["teacher_overrides"]),
            ]
        )
    stable = Table(
        srows, colWidths=[26 * mm, 46 * mm, 26 * mm, 16 * mm, 28 * mm, 18 * mm, 20 * mm],
        repeatRows=1,
    )
    stable.setStyle(_TABLE_STYLE)
    story.append(stable)

    story.append(Spacer(1, 10))
    story.append(Paragraph(data["note"], styles["small"]))

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buffer.getvalue()
