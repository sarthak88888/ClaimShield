"""Draws the synthetic PDFs. Dev layouts only; held-out gets its own module."""

import textwrap
from datetime import date
from decimal import Decimal
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

FOOTER = "SYNTHETIC TEST DOCUMENT - NOT A REAL PATIENT, HOSPITAL OR INSURER"
LEFT, RIGHT, TOP = 45, 550, 790
RIGHT_ALIGNED = {"qty", "rate", "amount"}

# layout -> date format, wording, and columns as (field, heading, x position)
LAYOUTS = {
    "A": {
        "date": "%d/%m/%Y",
        "bill_title": "HOSPITAL FINAL BILL",
        "summary_title": "DISCHARGE SUMMARY",
        "admitted": "Admission Date",
        "discharged": "Discharge Date",
        "operated": "Date of Procedure",
        "total": "Grand Total",
        "columns": [
            ("no", "S.No", 45),
            ("date", "Date", 80),
            ("description", "Description", 150),
            ("qty", "Qty", 385),
            ("rate", "Rate", 460),
            ("amount", "Amount", 550),
        ],
    },
    "B": {
        "date": "%d-%b-%Y",
        "bill_title": "INPATIENT INVOICE",
        "summary_title": "DISCHARGE CARD",
        "admitted": "Admitted On",
        "discharged": "Discharged On",
        "operated": "Operated On",
        "total": "Total Payable",
        "columns": [
            ("no", "Sr", 45),
            ("description", "Particulars", 75),
            ("date", "Service Date", 310),
            ("rate", "Unit Price", 440),
            ("qty", "Units", 480),
            ("amount", "Net Amount", 550),
        ],
    },
}


def inr(value: Decimal | int) -> str:
    """123456 -> '1,23,456.00' (Indian digit grouping)."""
    whole, paise = f"{abs(Decimal(value)):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    sign = "-" if value < 0 else ""
    return sign + ",".join([*groups, tail]) + "." + paise


def fmt_date(day: date, layout: str) -> str:
    return day.strftime(LAYOUTS[layout]["date"])


def row_cells(line: dict, layout: str) -> dict[str, str]:
    return {
        "no": str(line["line_no"]),
        "date": fmt_date(line["date"], layout),
        "description": line["description"],
        "qty": str(line["qty"]),
        "rate": inr(line["rate"]),
        "amount": inr(line["amount"]),
    }


def row_quote(line: dict, layout: str) -> str:
    """The row exactly as it reads on the page, left to right."""
    cells = row_cells(line, layout)
    return " ".join(cells[field] for field, _, _ in LAYOUTS[layout]["columns"])


def _start(path: Path, title: str, subtitle: str) -> Canvas:
    path.parent.mkdir(parents=True, exist_ok=True)
    canvas = Canvas(str(path), pagesize=A4, invariant=1)  # no timestamps inside
    canvas.setTitle(title)
    canvas.setFont("Helvetica-Bold", 14)
    canvas.drawString(LEFT, TOP, title)
    canvas.setFont("Helvetica", 9)
    canvas.drawString(LEFT, TOP - 16, subtitle)
    canvas.setFont("Helvetica-Oblique", 7)
    canvas.drawString(LEFT, 30, FOOTER)
    canvas.setFont("Helvetica", 9)
    return canvas


def _pairs(canvas: Canvas, y: float, pairs: list[tuple[str, str]]) -> float:
    for index, (label, value) in enumerate(pairs):
        x = LEFT if index % 2 == 0 else 310
        canvas.drawString(x, y - 16 * (index // 2), f"{label}: {value}")
    return y - 16 * ((len(pairs) + 1) // 2)


def draw_bill(path: Path, claim: dict) -> None:
    layout = claim["layout"]
    style = LAYOUTS[layout]
    patient = claim["patient"]
    canvas = _start(path, style["bill_title"], "Sample City Hospital (fictional)")
    y = _pairs(
        canvas,
        TOP - 44,
        [
            ("Patient Name", patient["name"]),
            ("Bill No", claim["bill_no"]),
            ("Patient ID", patient["id"]),
            ("Phone", patient["phone"]),
            (style["admitted"], fmt_date(claim["bill_admission"], layout)),
            (style["discharged"], fmt_date(claim["bill_discharge"], layout)),
        ],
    )

    def draw_row(y: float, cells: dict[str, str]) -> None:
        for field, _, x in style["columns"]:
            draw = (
                canvas.drawRightString if field in RIGHT_ALIGNED else canvas.drawString
            )
            draw(x, y, cells[field])

    y -= 14
    canvas.setFont("Helvetica-Bold", 9)
    draw_row(y, {field: heading for field, heading, _ in style["columns"]})
    canvas.line(LEFT, y - 5, RIGHT, y - 5)
    canvas.setFont("Helvetica", 9)
    for line in claim["lines"]:
        y -= 19
        draw_row(y, row_cells(line, layout))
    canvas.line(LEFT, y - 7, RIGHT, y - 7)
    canvas.setFont("Helvetica-Bold", 10)
    canvas.drawRightString(RIGHT, y - 24, total_quote(claim))
    canvas.save()


def total_quote(claim: dict) -> str:
    return f"{LAYOUTS[claim['layout']]['total']}: Rs. {inr(claim['total'])}"


def draw_summary(path: Path, claim: dict) -> None:
    layout = claim["layout"]
    style = LAYOUTS[layout]
    patient = claim["patient"]
    canvas = _start(path, style["summary_title"], "Sample City Hospital (fictional)")
    y = _pairs(
        canvas,
        TOP - 44,
        [
            ("Patient Name", patient["name"]),
            ("Patient ID", patient["id"]),
            (style["admitted"], fmt_date(claim["summary_admission"], layout)),
            (style["discharged"], fmt_date(claim["summary_discharge"], layout)),
            ("Phone", patient["phone"]),
            (style["operated"], fmt_date(claim["procedure_date"], layout)),
        ],
    )
    y -= 14
    for text in (
        f"Diagnosis: {claim['diagnosis']}",
        f"Procedure: {claim['procedure']}",
        "Course: Surgery and recovery were uneventful. Wound healthy at discharge.",
        "Condition at discharge: Stable, afebrile, tolerating oral diet.",
        "Advice: Oral medicines as prescribed. Review in the surgical clinic.",
    ):
        canvas.drawString(LEFT, y, text)
        y -= 18
    canvas.save()


def draw_policy(path: Path, policy) -> None:
    canvas = _start(path, "HEALTH INSURANCE POLICY", "Sample Insurer (fictional)")
    y = TOP - 44
    canvas.drawString(LEFT, y, f"Policy No: {policy.policy_no}")
    for clause in policy.clauses:
        y -= 8
        for row in textwrap.wrap(f"{clause.clause_no} {clause.text}", 105):
            y -= 13
            canvas.drawString(LEFT, y, row)
    canvas.save()
