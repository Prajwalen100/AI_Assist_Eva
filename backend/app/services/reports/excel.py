"""Excel export (Phase 13).

openpyxl writes UTF-8 natively, so Devanagari needs no special handling here -
unlike the PDF path, which depends on a font being installed.
"""
from __future__ import annotations

import io
from typing import Any, Dict, List, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

_HEADER_FILL = PatternFill("solid", fgColor="1F2937")
_HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
_TITLE_FONT = Font(bold=True, size=13)
_THIN = Side(style="thin", color="D1D5DB")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _write_header(ws, headers: List[str], row: int = 1) -> None:
    for index, title in enumerate(headers, start=1):
        cell = ws.cell(row=row, column=index, value=title)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _BORDER
    ws.freeze_panes = ws.cell(row=row + 1, column=1)


def _autosize(ws, widths: List[int]) -> None:
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(index)].width = width


def render_examination_workbook(data: Dict[str, Any]) -> bytes:
    """Multi-sheet workbook: results, question analysis, and metadata."""
    exam = data["examination"]
    summary = data["summary"]
    wb = Workbook()

    # --- Results -------------------------------------------------------
    ws = wb.active
    ws.title = "Results"
    ws["A1"] = f"{exam['college_name']} - {exam['title']}"
    ws["A1"].font = _TITLE_FONT
    ws["A2"] = (
        f"{exam['subject_name']} | Semester {exam['semester']} | "
        f"Maximum marks {exam['maximum_marks']:g} | "
        f"Results {'published' if summary['results_published'] else 'NOT published'}"
    )
    headers = [
        "Roll Number", "Student Name", "Student Name (Hindi)", "Total Awarded",
        "Maximum", "Percentage", "Status", "Pending Questions",
        "Flagged for Review", "Teacher Overrides", "Approved",
    ]
    _write_header(ws, headers, row=4)
    for offset, student in enumerate(data["students"], start=5):
        values = [
            student["roll_number"],
            student["student_name"],
            student["student_name_hindi"] or "",
            student["total_awarded"],
            student["total_maximum"],
            student["percentage"] / 100.0,
            student["status"],
            student["pending_questions"],
            student["flagged_questions"],
            student["teacher_overrides"],
            "Yes" if student["approved"] else "No",
        ]
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row=offset, column=col, value=value)
            cell.border = _BORDER
            if col == 6:
                cell.number_format = "0.00%"
    _autosize(ws, [16, 26, 26, 14, 10, 12, 16, 16, 16, 16, 10])

    # --- Question analysis ---------------------------------------------
    qs = wb.create_sheet("Question Analysis")
    _write_header(
        qs,
        ["Q.No", "Question", "Max Marks", "Responses", "Average", "Average %",
         "Highest", "Lowest"],
    )
    for offset, q in enumerate(data["question_performance"], start=2):
        values = [
            q["question_number"], q["question_text"], q["maximum_marks"],
            q["responses"], q["average_marks"], 
            (q["average_percentage"] / 100.0) if q["average_percentage"] is not None else None,
            q["highest"], q["lowest"],
        ]
        for col, value in enumerate(values, start=1):
            cell = qs.cell(row=offset, column=col, value=value)
            cell.border = _BORDER
            if col == 6 and value is not None:
                cell.number_format = "0.0%"
            if col == 2:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    _autosize(qs, [8, 70, 12, 12, 12, 12, 10, 10])

    # --- Summary --------------------------------------------------------
    ss = wb.create_sheet("Summary")
    _write_header(ss, ["Metric", "Value"])
    metrics = [
        ("Examination", exam["title"]),
        ("Subject", exam["subject_name"]),
        ("Discipline", exam["subject_discipline"]),
        ("Status", exam["status"]),
        ("Maximum marks", exam["maximum_marks"]),
        ("Passing marks", exam["passing_marks"]),
        ("Total submissions", summary["total_submissions"]),
        ("Completed evaluations", summary["completed_evaluations"]),
        ("Pending evaluations", summary["pending_evaluations"]),
        ("Average marks", summary["average_marks"]),
        ("Average percentage", summary["average_percentage"]),
        ("Highest marks", summary["highest_marks"]),
        ("Lowest marks", summary["lowest_marks"]),
        ("Answers flagged for manual review", summary["manual_review_count"]),
        ("Teacher mark overrides", summary["ai_override_count"]),
        ("Approved sheets", summary["approved_sheets"]),
        ("Results published", "Yes" if summary["results_published"] else "No"),
        ("Published at", summary["published_at"] or "-"),
        ("Report generated at", data["generated_at"]),
        ("Note", data["note"]),
    ]
    for offset, (label, value) in enumerate(metrics, start=2):
        ss.cell(row=offset, column=1, value=label).border = _BORDER
        ss.cell(row=offset, column=2, value=value).border = _BORDER
    _autosize(ss, [38, 70])

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def render_ai_usage_workbook(
    rows: List[Dict[str, Any]],
    totals: Dict[str, Any],
    *,
    provider: Optional[str] = None,
) -> bytes:
    """AI usage and estimated-cost export (Phase 14).

    ``provider`` names the vendor the logged calls were served by, so the
    workbook tells the finance team which invoice to reconcile against. It is
    passed in rather than read from settings: a historical export may cover
    calls made before the provider was switched.
    """
    vendor = (provider or "AI provider").strip()
    wb = Workbook()
    ws = wb.active
    ws.title = "AI Usage"
    ws["A1"] = f"{vendor} API usage and ESTIMATED cost"
    ws["A1"].font = _TITLE_FONT
    ws["A2"] = (
        "Costs are estimated from configured per-million-token rates and are "
        f"NOT billed amounts. Reconcile against your {vendor} invoice."
    )
    _write_header(
        ws,
        ["Timestamp", "Operation", "Model", "Prompt Version", "Input Tokens",
         "Output Tokens", "Cache Read", "Duration (ms)", "Retries", "Success",
         "Estimated Cost (USD)", "Request ID"],
        row=4,
    )
    for offset, row in enumerate(rows, start=5):
        values = [
            row["created_at"], row["operation"], row["model_id"],
            row.get("prompt_version") or "", row["input_tokens"],
            row["output_tokens"], row["cache_read_tokens"], row.get("duration_ms"),
            row["retry_count"], "Yes" if row["success"] else "No",
            row["estimated_cost_usd"], row.get("request_id") or "",
        ]
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row=offset, column=col, value=value)
            cell.border = _BORDER
            if col == 11:
                cell.number_format = "$#,##0.000000"
    _autosize(ws, [22, 18, 22, 16, 13, 13, 12, 13, 9, 9, 20, 26])

    ts = wb.create_sheet("Totals")
    _write_header(ts, ["Metric", "Value"])
    for offset, (label, value) in enumerate(totals.items(), start=2):
        ts.cell(row=offset, column=1, value=label).border = _BORDER
        ts.cell(row=offset, column=2, value=value).border = _BORDER
    _autosize(ts, [36, 26])

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
