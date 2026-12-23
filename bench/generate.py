"""Builds the 30-claim development set from one fixed seed.

    python -m bench.generate

data/dev/claims/<id>/  what the product sees: two PDFs and the document checklist
data/dev/truth/<id>.json  labels and correct extraction, for the benchmark only
"""

import json
import random
from datetime import date, timedelta
from pathlib import Path

from bench import render
from claimshield.policy import POLICY_PATH, load_reference_policy
from claimshield.schemas import (
    Bill,
    ClaimLabel,
    DischargeSummary,
    DocumentType,
    ErrorType,
    ItemCategory,
    line_target,
)

DATA_DIR = POLICY_PATH.parent.parent
DEV_DIR = DATA_DIR / "dev"
SEED = 20261223
ROOM_LIMIT = 5000  # 1% of Rs. 5,00,000

AMOUNT = ErrorType.AMOUNT_MISMATCH
DATE = ErrorType.DATE_CONFLICT
ROOM = ErrorType.ROOM_RENT_LIMIT
MISSING = ErrorType.MISSING_DOCUMENT
EXCLUDED = ErrorType.EXCLUDED_ITEM

# Each error is (type, variant). 20 single, 4 double, 6 clean.
SINGLES = [
    [(AMOUNT, "line")], [(AMOUNT, "line")], [(AMOUNT, "total")], [(AMOUNT, "total")],
    [(DATE, "admission")], [(DATE, "discharge")], [(DATE, "service")], [(DATE, "procedure")],
    [(ROOM, 5001)], [(ROOM, 5500)], [(ROOM, 6500)], [(ROOM, 8000)],
    [(MISSING, "operation_theatre")], [(MISSING, "histopathology")],
    [(MISSING, "imaging")], [(MISSING, "lab")],
    [(EXCLUDED, "Toiletries kit")], [(EXCLUDED, "Attendant meals")],
    [(EXCLUDED, "Television charges")], [(EXCLUDED, "Registration fee")],
]  # fmt: skip
DOUBLES = [
    [(AMOUNT, "total"), (ROOM, 7000)],
    [(DATE, "service"), (MISSING, "histopathology")],
    [(DATE, "discharge"), (EXCLUDED, "Laundry charges")],
    [(MISSING, "imaging"), (EXCLUDED, "Medical file charges")],
]  # fmt: skip
CLEAN = [[] for _ in range(6)]

FIRST = ["Asha", "Rohan", "Meera", "Kabir", "Nisha", "Dev", "Farah", "Arjun"]
LAST = ["Testwala", "Sampleson", "Demoria", "Mockar", "Fakeram", "Dummyal"]
REQUIRED = {
    "operation_theatre": DocumentType.OPERATION_NOTES,
    "histopathology": DocumentType.HISTOPATHOLOGY_REPORT,
    "imaging": DocumentType.IMAGING_REPORT,
    "lab": DocumentType.LAB_REPORT,
}


def build_claim(claim_id: str, seed: int, errors: list[tuple], room_rate: int) -> dict:
    """Build a consistent claim, then plant exactly the requested errors."""
    rng = random.Random(seed)
    wanted = dict(errors)
    stay = rng.randint(2, 5)
    admitted = date(2026, 1, 5) + timedelta(days=rng.randint(0, 300))
    discharged = admitted + timedelta(days=stay)
    operated = admitted + timedelta(days=rng.randint(0, 1))

    def line(category, description, day, qty, rate):
        return {
            "category": ItemCategory(category),
            "description": description,
            "date": day,
            "qty": qty,
            "rate": rate,
            "amount": qty * rate,
        }

    pick = rng.choice
    lines = [
        line("room", pick(["Room rent - single room", "Ward bed charges"]),
             admitted, stay, wanted.get(ROOM, room_rate)),
        line("nursing", "Nursing charges", admitted, stay, pick([600, 800, 950])),
        line("professional_fee", "Surgeon fee - appendectomy", operated, 1,
             pick([25000, 32000, 38500])),
        line("professional_fee", "Anaesthetist fee", operated, 1, pick([8000, 9500])),
        line("operation_theatre", pick(["Operation theatre charges", "OT charges"]),
             operated, 1, pick([12000, 15500])),
        line("histopathology", "Histopathology - appendix specimen", operated, 1,
             pick([1200, 1850])),
        line("imaging", pick(["Ultrasound abdomen", "CT abdomen"]), admitted, 1,
             pick([1500, 4200])),
        line("lab", "Complete blood count", admitted, 2, pick([350, 420])),
        # Look excluded, but the policy says they are payable.
        line("consumable", pick(["Sterile gloves and sutures", "Surgical dressings"]),
             operated, pick([1, 3]), pick([850, 1175])),
        line("other", "Patient diet (hospital ordered)", admitted, stay, 300),
        # Dated on the discharge day itself, which is allowed.
        line("pharmacy", "Medicines", discharged, 1, pick([2340, 3785])),
    ]  # fmt: skip
    if EXCLUDED in wanted:
        extra = line("other", wanted[EXCLUDED], admitted, 1, pick([250, 480, 900]))
        lines.insert(rng.randint(2, len(lines)), extra)
    for number, item in enumerate(lines, start=1):
        item["line_no"] = number

    claim = {
        "claim_id": claim_id,
        "layout": pick(["A", "B"]),
        "bill_no": f"SYN-{rng.randint(10000, 99999)}",
        "patient": {
            "name": f"{pick(FIRST)} {pick(LAST)}",
            "id": f"PID-{rng.randint(100000, 999999)}",
            "phone": f"+91 00000 {rng.randint(10000, 99999)}",  # not a real series
        },
        "bill_admission": admitted,
        "bill_discharge": discharged,
        "summary_admission": admitted,
        "summary_discharge": discharged,
        "procedure_date": operated,
        "diagnosis": pick(["Acute appendicitis", "Acute suppurative appendicitis"]),
        "procedure": pick(["Laparoscopic appendectomy", "Open appendectomy"]),
        "lines": lines,
        "documents": [
            DocumentType.BILL,
            DocumentType.DISCHARGE_SUMMARY,
            DocumentType.POLICY,
            *REQUIRED.values(),
        ],
    }

    def find(category):
        return next(item for item in lines if item["category"] == category)

    planted = []

    def plant(error_type, target, note):
        planted.append({"error_type": error_type, "target": target, "note": note})

    total_change = 0
    for error_type, variant in errors:
        if error_type is ROOM:
            target = line_target(find("room")["line_no"])
            plant(ROOM, target, f"rate {variant} is above {ROOM_LIMIT} per day")
        elif error_type is MISSING:
            claim["documents"].remove(REQUIRED[variant])
            target = line_target(find(variant)["line_no"])
            plant(MISSING, target, f"{REQUIRED[variant].value} not received")
        elif error_type is EXCLUDED:
            item = next(i for i in lines if i["description"] == variant)
            plant(EXCLUDED, line_target(item["line_no"]), variant)
        elif error_type is AMOUNT and variant == "line":
            item = find(pick(["lab", "nursing", "consumable"]))
            change = pick([90, 500, -100])
            item["amount"] += change
            plant(AMOUNT, line_target(item["line_no"]), f"line is off by {change}")
        elif error_type is AMOUNT:
            total_change = pick([10, 1000, -900])
            plant(AMOUNT, "bill.total", f"total is off by {total_change}")
        elif variant == "admission":
            claim["summary_admission"] = admitted - timedelta(days=1)
            plant(DATE, "bill.admission_date", "summary says one day earlier")
        elif variant == "discharge":
            claim["summary_discharge"] = discharged + timedelta(days=1)
            plant(DATE, "bill.discharge_date", "summary says one day later")
        elif variant == "service":
            item = find(pick(["lab", "imaging", "pharmacy"]))
            item["date"] = discharged + timedelta(days=rng.randint(1, 3))
            plant(DATE, line_target(item["line_no"]), "service after discharge")
        elif variant == "procedure":
            claim["procedure_date"] = discharged + timedelta(days=2)
            plant(DATE, "summary.procedure_date", "procedure after discharge")
        else:
            raise ValueError(f"unknown error {error_type} / {variant}")

    # The total adds up the printed amounts, so a wrong line is one error, not two.
    claim["total"] = sum(item["amount"] for item in lines) + total_change
    claim["label"] = ClaimLabel(
        claim_id=claim_id, split="dev", seed=seed, errors=planted
    )
    return claim


def truth(claim: dict) -> dict:
    """What a perfect extraction would return, plus the label."""
    layout = claim["layout"]
    style = render.LAYOUTS[layout]

    def dated(label, day):
        return {"value": day, "quote": f"{label}: {render.fmt_date(day, layout)}"}

    bill = Bill(
        bill_no=claim["bill_no"],
        admission_date=dated(style["admitted"], claim["bill_admission"]),
        discharge_date=dated(style["discharged"], claim["bill_discharge"]),
        lines=[
            {
                "line_no": item["line_no"],
                "description": item["description"],
                "category": item["category"],
                "service_date": item["date"],
                "quantity": item["qty"],
                "unit_price": item["rate"],
                "amount": item["amount"],
                "quote": render.row_quote(item, layout),
            }
            for item in claim["lines"]
        ],
        total={"value": claim["total"], "quote": render.total_quote(claim)},
    )
    summary = DischargeSummary(
        diagnosis=claim["diagnosis"],
        procedure=claim["procedure"],
        admission_date=dated(style["admitted"], claim["summary_admission"]),
        discharge_date=dated(style["discharged"], claim["summary_discharge"]),
        procedure_date=dated(style["operated"], claim["procedure_date"]),
    )
    return {
        "label": claim["label"].model_dump(mode="json"),
        "patient": claim["patient"],
        "bill": bill.model_dump(mode="json"),
        "discharge_summary": summary.model_dump(mode="json"),
    }


def dev_claims() -> list[dict]:
    # The 6 clean claims get the room rates closest to the limit.
    plans = [(errors, None) for errors in SINGLES + DOUBLES]
    plans += zip(CLEAN, [5000, 5000, 4999, 4500, 4000, 3500], strict=True)
    rng = random.Random(SEED)
    rng.shuffle(plans)  # so a claim's number says nothing about its errors
    return [
        build_claim(
            f"dev-{number:03d}",
            SEED + number,
            errors,
            room_rate or rng.choice([3500, 4200, 4800, 5000]),
        )
        for number, (errors, room_rate) in enumerate(plans, start=1)
    ]


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def write_dev_set(out: Path = DEV_DIR) -> list[dict]:
    claims = dev_claims()
    for claim in claims:
        folder = out / "claims" / claim["claim_id"]
        render.draw_bill(folder / "bill.pdf", claim)
        render.draw_summary(folder / "discharge_summary.pdf", claim)
        _write_json(
            folder / "claim.json",
            {
                "claim_id": claim["claim_id"],
                "documents_received": [d.value for d in claim["documents"]],
            },
        )
        _write_json(out / "truth" / f"{claim['claim_id']}.json", truth(claim))
    return claims


def main() -> None:
    render.draw_policy(POLICY_PATH.with_suffix(".pdf"), load_reference_policy())
    claims = write_dev_set()
    counts: dict[str, int] = {}
    for claim in claims:
        for error in claim["label"].errors:
            counts[error.error_type.value] = counts.get(error.error_type.value, 0) + 1
    print(f"{len(claims)} claims written to {DEV_DIR}")
    print(f"clean: {sum(c['label'].is_clean for c in claims)}")
    for name, count in sorted(counts.items()):
        print(f"{name}: {count}")
    print(f"planted errors: {sum(counts.values())}")


if __name__ == "__main__":
    main()
