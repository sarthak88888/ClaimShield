"""Builds the 6-claim stress set: bills with about 40 lines and uneven amounts.

    python -m bench.stress

It asks one question: does the LLM-only baseline still match the pipeline when the
bill is long? Commit it before running anything on it. Never edit it afterwards, and
report the result whichever system wins. It is reported apart from the dev set.
"""

import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from bench import render
from bench.generate import DATA_DIR, REQUIRED, _write_json, truth
from claimshield.schemas import (
    ClaimLabel,
    DocumentType,
    ErrorType,
    ItemCategory,
    line_target,
)

STRESS_DIR = DATA_DIR / "stress"
SEED = 424200

AMOUNT, DATE = ErrorType.AMOUNT_MISMATCH, ErrorType.DATE_CONFLICT
ROOM, MISSING = ErrorType.ROOM_RENT_LIMIT, ErrorType.MISSING_DOCUMENT
EXCLUDED = ErrorType.EXCLUDED_ITEM

# 4 single, 1 double, 1 clean: 6 planted errors.
PLANS = [
    [(AMOUNT, "line")],
    [(AMOUNT, "total")],
    [(DATE, "service")],
    [(EXCLUDED, "Bath soap and shampoo")],
    [(ROOM, 5150), (MISSING, "imaging")],
    [],
]

MEDICINES = [
    ("Inj. ceftriaxone 1 g", "87.35"), ("Inj. metronidazole 500 mg", "42.60"),
    ("Inj. pantoprazole 40 mg", "56.15"), ("Inj. paracetamol 1 g", "118.45"),
    ("Inj. ondansetron 4 mg", "23.70"), ("IV fluid - Ringer lactate", "94.85"),
    ("IV fluid - normal saline", "71.25"), ("Tab. cefixime 200 mg", "13.40"),
    ("Tab. paracetamol 650 mg", "2.15"), ("Tab. pantoprazole 40 mg", "9.65"),
]  # fmt: skip
SUPPLIES = [
    ("IV cannula", "137.50"), ("IV infusion set", "164.25"), ("Syringe 5 ml", "11.35"),
    ("Sterile gauze pack", "58.90"), ("Surgical gloves (pair)", "46.75"),
    ("Absorbable suture", "412.60"),
]  # fmt: skip
LAB_TESTS = [
    ("Complete blood count", "365.00"), ("C-reactive protein", "540.50"),
    ("Serum creatinine", "215.75"), ("Serum electrolytes", "448.25"),
]  # fmt: skip


def build(claim_id: str, seed: int, errors: list[tuple]) -> dict:
    rng = random.Random(seed)
    wanted = dict(errors)
    nights = 7
    start = date(2026, 2, 2) + timedelta(days=rng.randint(0, 280))
    end = start + timedelta(days=nights)
    surgery = start + timedelta(days=1)

    def between(first, last):
        """A day of the stay, counted from admission."""
        return start + timedelta(days=rng.randint(first, last))

    items = [
        ("room", "Room rent - single room", start, nights, wanted.get(ROOM, 4850)),
        ("nursing", "Nursing charges", start, nights, "827.50"),
        ("professional_fee", "Surgeon fee - appendectomy", surgery, 1, "34750.00"),
        ("professional_fee", "Anaesthetist fee", surgery, 1, "9125.00"),
        ("operation_theatre", "Operation theatre charges", surgery, 1, "16480.00"),
        ("histopathology", "Histopathology - appendix specimen", surgery, 1, "1635.00"),
        ("imaging", "Ultrasound abdomen", start, 1, "1890.00"),
        ("other", "Patient diet (hospital ordered)", start, nights, "312.75"),
    ]
    for offset in range(nights):
        day = start + timedelta(days=offset)
        items.append(("professional_fee", "Consultant visit", day, 1, "875.00"))
    for name, rate in MEDICINES:
        items.append(("pharmacy", name, between(1, 3), rng.randint(3, 19), rate))
    for name, rate in SUPPLIES:
        items.append(("consumable", name, surgery, rng.randint(2, 13), rate))
    for name, rate in LAB_TESTS:  # repeated later in the stay, never on one day
        items.append(("lab", name, between(0, 2), 1, rate))
        items.append(("lab", name, between(4, 6), 1, rate))
    if EXCLUDED in wanted:
        items.append(("other", wanted[EXCLUDED], between(1, 3), 1, "236.40"))
    rng.shuffle(items)

    lines = [
        {
            "line_no": number,
            "category": ItemCategory(category),
            "description": description,
            "date": day,
            "qty": qty,
            "rate": Decimal(rate),
            "amount": qty * Decimal(rate),
        }
        for number, (category, description, day, qty, rate) in enumerate(items, start=1)
    ]

    def first(category):
        return next(line for line in lines if line["category"] == category)

    documents = [
        DocumentType.BILL,
        DocumentType.DISCHARGE_SUMMARY,
        DocumentType.POLICY,
        *REQUIRED.values(),
    ]
    planted = []
    total_change = 0
    for kind, variant in errors:
        if kind is AMOUNT and variant == "total":
            total_change = 270
            target = "bill.total"
        elif kind is ROOM:
            target = line_target(first("room")["line_no"])
        elif kind is MISSING:
            documents.remove(REQUIRED[variant])
            target = line_target(first(variant)["line_no"])
        elif kind is EXCLUDED:
            line = next(x for x in lines if x["description"] == variant)
            target = line_target(line["line_no"])
        else:
            line = rng.choice([x for x in lines if x["category"] == "pharmacy"])
            if kind is AMOUNT:
                line["amount"] += 36
            else:
                line["date"] = end + timedelta(days=2)
            target = line_target(line["line_no"])
        planted.append({"error_type": kind, "target": target, "note": str(variant)})

    return {
        "claim_id": claim_id,
        "layout": "A" if seed % 2 else "B",
        "bill_no": f"SYN-{rng.randint(10000, 99999)}",
        "patient": {
            "name": rng.choice(["Asha Sampleson", "Kabir Mockar", "Farah Demoria"]),
            "id": f"PID-{rng.randint(100000, 999999)}",
            "phone": f"+91 00000 {rng.randint(10000, 99999)}",
        },
        "bill_admission": start,
        "bill_discharge": end,
        "summary_admission": start,
        "summary_discharge": end,
        "procedure_date": surgery,
        "diagnosis": "Acute appendicitis with localised peritonitis",
        "procedure": "Open appendectomy",
        "lines": lines,
        "documents": documents,
        "total": sum(line["amount"] for line in lines) + total_change,
        "label": ClaimLabel(
            claim_id=claim_id, split="stress", seed=seed, errors=planted
        ),
    }


def stress_claims() -> list[dict]:
    plans = list(PLANS)
    random.Random(SEED).shuffle(plans)
    return [
        build(f"stress-{number:03d}", SEED + number, errors)
        for number, errors in enumerate(plans, start=1)
    ]


def write(out: Path) -> list[dict]:
    claims = stress_claims()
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


def main() -> int:
    if STRESS_DIR.exists():
        print(f"{STRESS_DIR} already exists. The stress set is frozen; nothing changed.")
        return 1
    claims = write(STRESS_DIR)
    lines = sorted({len(claim["lines"]) for claim in claims})
    errors = sum(len(claim["label"].errors) for claim in claims)
    clean = sum(claim["label"].is_clean for claim in claims)
    print(f"{len(claims)} stress claims, {lines[0]}-{lines[-1]} lines each")
    print(f"{clean} clean, {errors} planted errors")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
