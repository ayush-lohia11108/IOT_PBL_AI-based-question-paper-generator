"""PDF export helper for generated question papers using fpdf2."""

from __future__ import annotations

from typing import Any
from fpdf import FPDF, XPos, YPos


def _safe_text(text: str) -> str:
    """Normalize text to latin-1 safe characters for built-in PDF fonts."""
    return (
        text.replace("\u2013", "-")
        .replace("\u2014", "--")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .encode("latin-1", "replace")
        .decode("latin-1")
    )


def build_paper_pdf(
    paper: dict[str, Any],
    questions: list[dict[str, Any]],
    schedule: dict[str, Any] | None = None,
) -> bytes:
    """Render a question paper dictionary and its questions into PDF bytes."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 9, _safe_text("NIET, Greater Noida - Assessment Paper"), new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, _safe_text(paper["title"]), new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")

    pdf.set_font("Helvetica", "", 10)
    meta_line = f"Subject: {paper['subject']}  |  Total Marks: {paper['total_marks']}  |  Status: {paper['status'].upper()}"
    pdf.cell(0, 7, _safe_text(meta_line), new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")

    if schedule:
        sched_line = f"Scheduled: {schedule['date']} from {schedule['start_time']} to {schedule['end_time']}"
        pdf.cell(0, 6, _safe_text(sched_line), new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")

    pdf.ln(4)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(5)

    for idx, q in enumerate(questions, start=1):
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "B", 10)
        header = f"Q{idx}. [{q['marks']} Marks | {q['difficulty'].capitalize()} | {q['topic']}]"
        pdf.multi_cell(pdf.epw, 6, _safe_text(header), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(pdf.epw, 6, _safe_text(q["question_text"]), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        options = q.get("options", [])
        if options:
            labels = ["A", "B", "C", "D"]
            for i, opt in enumerate(options):
                lbl = labels[i] if i < len(labels) else str(i + 1)
                pdf.set_x(pdf.l_margin + 8)
                pdf.multi_cell(pdf.epw - 8, 5, _safe_text(f"({lbl}) {opt}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(3)

    return bytes(pdf.output())
