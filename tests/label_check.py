"""An independent check of the labels, written without the generators' logic."""

from decimal import Decimal

NEEDED = {
    "operation_theatre": "operation_notes",
    "histopathology": "histopathology_report",
    "imaging": "imaging_report",
    "lab": "lab_report",
}


def problems(bill, summary, documents, excluded_words):
    found = set()
    missing_seen = set()
    start, end = bill.admission_date.value, bill.discharge_date.value
    for line in bill.lines:
        target = f"bill.line.{line.line_no}"
        if line.quantity * line.unit_price != line.amount:
            found.add(("amount_mismatch", target))
        if not start <= line.service_date <= end:
            found.add(("date_conflict", target))
        if line.category == "room" and line.unit_price > Decimal("5000"):
            found.add(("room_rent_limit", target))
        needed = NEEDED.get(line.category)
        if needed and needed not in documents and needed not in missing_seen:
            missing_seen.add(needed)  # only the first line that needs it counts
            found.add(("missing_document", target))
        if any(word in line.description.lower() for word in excluded_words):
            found.add(("excluded_item", target))
    if sum(line.amount for line in bill.lines) != bill.total.value:
        found.add(("amount_mismatch", "bill.total"))
    if summary.admission_date.value != start:
        found.add(("date_conflict", "bill.admission_date"))
    if summary.discharge_date.value != end:
        found.add(("date_conflict", "bill.discharge_date"))
    if not start <= summary.procedure_date.value <= end:
        found.add(("date_conflict", "summary.procedure_date"))
    return found
