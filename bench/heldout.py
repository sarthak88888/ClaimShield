"""Builds the 12-claim held-out set. Generate once, commit, then leave it alone.

    python -m bench.heldout

Everything the model sees differs from the dev set: layouts, date formats, item
names, and a discharge summary written as prose. Do not open these claims, tune
prompts on them or change this file after the first commit. Run the benchmark on
them once, after the feature freeze.
"""

import random
import textwrap
from datetime import date, timedelta
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from bench.generate import DATA_DIR, _write_json
from bench.render import FOOTER
from claimshield.money import inr
from claimshield.schemas import (
    Bill,
    ClaimLabel,
    DischargeSummary,
    DocumentType,
    ErrorType,
    ItemCategory,
    line_target,
)

OUT_DIR = DATA_DIR / "held_out"
SEED = 777001

AMOUNT, DATE = ErrorType.AMOUNT_MISMATCH, ErrorType.DATE_CONFLICT
ROOM, MISSING = ErrorType.ROOM_RENT_LIMIT, ErrorType.MISSING_DOCUMENT
EXCLUDED = ErrorType.EXCLUDED_ITEM

# 5 single, 2 double, 5 clean: 9 planted errors.
PLANS = [
    [(AMOUNT, "line")],
    [(DATE, "service")],
    [(ROOM, 5250)],
    [(MISSING, "lab")],
    [(EXCLUDED, "Soap, comb and toothpaste pack")],
    [(AMOUNT, "total"), (MISSING, "operation_theatre")],
    [(ROOM, 7400), (EXCLUDED, "Guest cafeteria bill")],
    [], [], [], [], [],
]  # fmt: skip

REPORTS = {
    "operation_theatre": DocumentType.OPERATION_NOTES,
    "histopathology": DocumentType.HISTOPATHOLOGY_REPORT,
    "imaging": DocumentType.IMAGING_REPORT,
    "lab": DocumentType.LAB_REPORT,
}

# columns: (field, heading, x, right-aligned)
LAYOUTS = {
    "C": {
        "title": "Statement of Hospital Charges",
        "admitted": "Date of Admission",
        "discharged": "Date of Discharge",
        "total": "Net Amount Due",
        "columns": [
            ("no", "#", 50, False),
            ("description", "Item", 72, False),
            ("qty", "No.", 320, True),
            ("rate", "Per Unit (Rs.)", 400, True),
            ("amount", "Charge (Rs.)", 480, True),
            ("date", "On", 495, False),
        ],
    },
    "D": {
        "title": "IPD Settlement Bill",
        "admitted": "DOA",
        "discharged": "DOD",
        "total": "Bill Total",
        "columns": [
            ("date", "Dt.", 50, False),
            ("no", "Line", 140, False),
            ("description", "Service / Item", 170, False),
            ("amount", "Value", 420, True),
            ("qty", "Nos", 455, True),
            ("rate", "Tariff", 545, True),
        ],
    },
}


def show(day: date, layout: str) -> str:
    if layout == "C":
        return day.strftime("%d.%m.%Y")
    return f"{day.day} {day.strftime('%b %Y')}"


def build(claim_id: str, seed: int, errors: list[tuple]) -> dict:
    rng = random.Random(seed)
    wanted = dict(errors)
    layout = "C" if seed % 2 else "D"
    start = date(2025, 2, 3) + timedelta(days=rng.randint(0, 290))
    nights = rng.randint(3, 6)
    end = start + timedelta(days=nights)
    surgery = start + timedelta(days=1)
    pick = rng.choice

    items = [
        ("lab", "Liver and kidney function panel", start, 1, pick([1100, 1450])),
        ("imaging", pick(["USG whole abdomen", "Chest X-ray"]), start, 1, pick([900, 1750])),
        ("professional_fee", "Operating surgeon charges", surgery, 1, pick([28500, 36000])),
        ("professional_fee", "Anaesthesia professional charges", surgery, 1, pick([7600, 9900])),
        ("operation_theatre", "Theatre usage - appendix surgery", surgery, 1, pick([13800, 17250])),
        ("consumable", pick(["Suture packs", "Sterile drapes and gauze"]), surgery, 4, pick([310, 465])),
        ("room", pick(["Twin sharing accommodation", "Private cabin"]), start, nights,
         wanted.get(ROOM, pick([3900, 4750, 5000]))),
        ("nursing", "Nursing care", start, nights, pick([675, 725])),
        ("histopathology", "Biopsy examination of appendix", surgery, 1, pick([1350, 2100])),
        ("lab", "Serum electrolytes", surgery, 2, pick([380, 540])),
        ("pharmacy", "Injectable antibiotics", surgery, 6, pick([145, 212])),
        ("other", "Therapeutic diet as advised by dietician", start, nights, 275),
    ]  # fmt: skip
    if EXCLUDED in wanted:
        extra = ("other", wanted[EXCLUDED], end, 1, pick([260, 640]))
        items.insert(rng.randint(1, len(items)), extra)
    lines = [
        {
            "line_no": number,
            "category": ItemCategory(category),
            "description": description,
            "date": day,
            "qty": qty,
            "rate": rate,
            "amount": qty * rate,
        }
        for number, (category, description, day, qty, rate) in enumerate(items, start=1)
    ]

    def first(category):
        return next(line for line in lines if line["category"] == category)

    documents = [
        DocumentType.BILL,
        DocumentType.DISCHARGE_SUMMARY,
        DocumentType.POLICY,
        *REPORTS.values(),
    ]
    planted = []
    total_change = 0
    for kind, variant in errors:
        if kind is AMOUNT and variant == "total":
            total_change = 750
            target = "bill.total"
        elif kind is AMOUNT:
            line = first("pharmacy")
            line["amount"] += 180
            target = line_target(line["line_no"])
        elif kind is DATE:
            line = first("histopathology")
            line["date"] = start - timedelta(days=4)
            target = line_target(line["line_no"])
        elif kind is ROOM:
            target = line_target(first("room")["line_no"])
        elif kind is MISSING:
            documents.remove(REPORTS[variant])
            target = line_target(first(variant)["line_no"])
        else:
            line = next(x for x in lines if x["description"] == variant)
            target = line_target(line["line_no"])
        planted.append({"error_type": kind, "target": target, "note": str(variant)})

    style = LAYOUTS[layout]
    for line in lines:
        line["cells"] = {
            "no": str(line["line_no"]),
            "date": show(line["date"], layout),
            "description": line["description"],
            "qty": str(line["qty"]),
            "rate": inr(line["rate"]),
            "amount": inr(line["amount"]),
        }
        line["quote"] = " ".join(line["cells"][c[0]] for c in style["columns"])
    total = sum(line["amount"] for line in lines) + total_change
    a, b, s = (show(d, layout) for d in (start, end, surgery))
    return {
        "claim_id": claim_id,
        "layout": layout,
        "bill_no": f"HX/{rng.randint(1000, 9999)}/{start.year}",
        "patient": {
            "name": pick(["Ishaan Placeholder", "Leela Notreal", "Tara Exampleson"]),
            "id": f"MR{rng.randint(20000, 99999)}",
            "phone": f"00000{rng.randint(10000, 99999)}",
        },
        "documents": documents,
        "lines": lines,
        "start": start,
        "end": end,
        "surgery": surgery,
        "total": total,
        "quotes": {
            "admission": f"{style['admitted']}: {a}",
            "discharge": f"{style['discharged']}: {b}",
            "total": f"{style['total']} (Rs.): {inr(total)}",
            "s_admission": f"was admitted on {a}",
            "s_procedure": f"was performed on {s}",
            "s_discharge": f"was discharged on {b}",
        },
        "label": ClaimLabel(
            claim_id=claim_id, split="held_out", seed=seed, errors=planted
        ),
    }


def _page(path: Path, title: str) -> Canvas:
    path.parent.mkdir(parents=True, exist_ok=True)
    canvas = Canvas(str(path), pagesize=A4, invariant=1)
    canvas.setFont("Times-Bold", 15)
    canvas.drawCentredString(297, 795, "Example Care Centre (fictional)")
    canvas.setFont("Times-Roman", 12)
    canvas.drawCentredString(297, 777, title)
    canvas.setFont("Times-Italic", 7)
    canvas.drawString(50, 28, FOOTER)
    canvas.setFont("Times-Roman", 10)
    return canvas


def draw_bill(path: Path, claim: dict) -> None:
    style = LAYOUTS[claim["layout"]]
    canvas = _page(path, style["title"])
    patient = claim["patient"]
    y = 750
    for text in (
        f"Name of Patient: {patient['name']}",
        f"UHID: {patient['id']}",
        f"Contact: {patient['phone']}",
        f"Invoice No: {claim['bill_no']}",
        claim["quotes"]["admission"],
        claim["quotes"]["discharge"],
    ):
        canvas.drawString(50, y, text)
        y -= 14

    def row(y, cells):
        for field, _, x, right in style["columns"]:
            (canvas.drawRightString if right else canvas.drawString)(x, y, cells[field])

    y -= 10
    row(y, {field: heading for field, heading, _, _ in style["columns"]})
    for line in claim["lines"]:
        y -= 17
        row(y, line["cells"])
    canvas.drawString(50, y - 26, claim["quotes"]["total"])
    canvas.save()


def draw_summary(path: Path, claim: dict) -> None:
    canvas = _page(path, "Clinical Summary at Discharge")
    patient, quotes = claim["patient"], claim["quotes"]
    canvas.drawString(50, 750, f"Name of Patient: {patient['name']}")
    canvas.drawString(50, 736, f"UHID: {patient['id']}")
    story = (
        f"The patient {quotes['s_admission']} with right lower abdominal pain and "
        f"fever. A diagnosis of acute appendicitis was made. An emergency "
        f"appendectomy {quotes['s_procedure']} under general anaesthesia. The "
        f"postoperative period was smooth. The patient {quotes['s_discharge']} in "
        f"good general condition with advice on wound care."
    )
    y = 710
    for text in textwrap.wrap(story, 95):
        canvas.drawString(50, y, text)
        y -= 15
    canvas.save()


def truth(claim: dict) -> dict:
    quotes = claim["quotes"]

    def field(value, name):
        return {"value": value, "quote": quotes[name]}

    bill = Bill(
        bill_no=claim["bill_no"],
        admission_date=field(claim["start"], "admission"),
        discharge_date=field(claim["end"], "discharge"),
        lines=[
            {
                "line_no": line["line_no"],
                "description": line["description"],
                "category": line["category"],
                "service_date": line["date"],
                "quantity": line["qty"],
                "unit_price": line["rate"],
                "amount": line["amount"],
                "quote": line["quote"],
            }
            for line in claim["lines"]
        ],
        total=field(claim["total"], "total"),
    )
    summary = DischargeSummary(
        diagnosis="acute appendicitis",
        procedure="appendectomy",
        admission_date=field(claim["start"], "s_admission"),
        discharge_date=field(claim["end"], "s_discharge"),
        procedure_date=field(claim["surgery"], "s_procedure"),
    )
    return {
        "label": claim["label"].model_dump(mode="json"),
        "patient": claim["patient"],
        "bill": bill.model_dump(mode="json"),
        "discharge_summary": summary.model_dump(mode="json"),
    }


def heldout_claims() -> list[dict]:
    plans = list(PLANS)
    random.Random(SEED).shuffle(plans)
    return [
        build(f"held-{number:03d}", SEED + number, errors)
        for number, errors in enumerate(plans, start=1)
    ]


def write(out: Path) -> list[dict]:
    claims = heldout_claims()
    for claim in claims:
        folder = out / "claims" / claim["claim_id"]
        draw_bill(folder / "bill.pdf", claim)
        draw_summary(folder / "discharge_summary.pdf", claim)
        _write_json(
            folder / "claim.json",
            {
                "claim_id": claim["claim_id"],
                "documents_received": [d.value for d in claim["documents"]],
            },
        )
        _write_json(out / "truth" / f"{claim['claim_id']}.json", truth(claim))
    return claims


def main() -> int:
    if OUT_DIR.exists():
        print(f"{OUT_DIR} already exists. The held-out set is frozen; nothing changed.")
        return 1
    claims = write(OUT_DIR)
    clean = sum(claim["label"].is_clean for claim in claims)
    errors = sum(len(claim["label"].errors) for claim in claims)
    print(f"{len(claims)} held-out claims: {clean} clean, {errors} planted errors")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
