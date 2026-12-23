"""Deterministic checks. No LLM here: all arithmetic, dates and limits are code.

A missing or untrusted value never passes silently. It becomes a flag with
missing_field=True, which is low confidence and goes to human review.
"""

from collections.abc import Iterable
from decimal import Decimal

from claimshield.money import inr
from claimshield.schemas import (
    Bill,
    BillLine,
    DischargeSummary,
    DocumentType,
    ErrorType,
    Evidence,
    Flag,
    FlagSource,
    ItemCategory,
    Policy,
    SourcedDate,
    line_target,
)
from claimshield.verify import trusted

ROUNDING = Decimal("0.01")  # rupees; allows for paise rounding only

BILL = DocumentType.BILL
SUMMARY = DocumentType.DISCHARGE_SUMMARY
POLICY = DocumentType.POLICY


def _flag(
    error_type: ErrorType,
    target: str,
    message: str,
    fix_action: str,
    quotes: Iterable[tuple[DocumentType, str]],
    **extra,
) -> Flag:
    return Flag(
        error_type=error_type,
        source=FlagSource.RULE,
        target=target,
        message=message,
        fix_action=fix_action,
        evidence=[Evidence(document=doc, quote=quote) for doc, quote in quotes],
        **extra,
    )


def _name(line: BillLine) -> str:
    return f"Line {line.line_no} ({line.description})"


# --- Amounts -----------------------------------------------------------------


def check_amounts(bill: Bill) -> list[Flag]:
    flags = []
    amounts = []
    for line in bill.lines:
        quantity = trusted(line.quantity, line.quote)
        price = trusted(line.unit_price, line.quote)
        amount = trusted(line.amount, line.quote)
        amounts.append(amount)
        if quantity is None or price is None or amount is None:
            message = f"{_name(line)}: quantity, rate or amount could not be read."
            if amount is None:
                message += " The bill total could not be checked either."
            flags.append(
                _flag(
                    ErrorType.AMOUNT_MISMATCH,
                    line_target(line.line_no),
                    message,
                    "Check this line against the original bill.",
                    [(BILL, line.quote)],
                    missing_field=True,
                )
            )
        elif abs(quantity * price - amount) > ROUNDING:
            flags.append(
                _flag(
                    ErrorType.AMOUNT_MISMATCH,
                    line_target(line.line_no),
                    f"{_name(line)}: {quantity} x Rs. {inr(price)} is "
                    f"Rs. {inr(quantity * price)}, but the bill says "
                    f"Rs. {inr(amount)}.",
                    "Correct the quantity, rate or amount on this line.",
                    [(BILL, line.quote)],
                )
            )

    total = trusted(bill.total.value, bill.total.quote) if bill.total else None
    if total is None:
        flags.append(
            _flag(
                ErrorType.AMOUNT_MISMATCH,
                "bill.total",
                "The bill total could not be read.",
                "Check that the bill shows a clear total.",
                [(BILL, bill.total.quote)] if bill.total else [],
                missing_field=True,
            )
        )
    elif None not in amounts and abs(sum(amounts) - total) > ROUNDING:
        flags.append(
            _flag(
                ErrorType.AMOUNT_MISMATCH,
                "bill.total",
                f"The lines add up to Rs. {inr(sum(amounts))}, but the total is "
                f"Rs. {inr(total)}.",
                "Correct the total, or add the missing line.",
                [(BILL, bill.total.quote)],
            )
        )
    return flags


# --- Dates -------------------------------------------------------------------


def _day(field: SourcedDate | None):
    return trusted(field.value, field.quote) if field else None


def _quotes(*fields: tuple[DocumentType, SourcedDate | None]):
    return [(doc, field.quote) for doc, field in fields if field]


def check_dates(bill: Bill, summary: DischargeSummary) -> list[Flag]:
    flags = []
    start, end = _day(bill.admission_date), _day(bill.discharge_date)

    for word, target, on_bill, on_summary in (
        ("admission", "bill.admission_date", bill.admission_date, summary.admission_date),
        ("discharge", "bill.discharge_date", bill.discharge_date, summary.discharge_date),
    ):
        first, second = _day(on_bill), _day(on_summary)
        quotes = _quotes((BILL, on_bill), (SUMMARY, on_summary))
        if first is None or second is None:
            flags.append(
                _flag(
                    ErrorType.DATE_CONFLICT,
                    target,
                    f"The {word} date could not be read from both documents.",
                    f"Check the {word} date on the bill and the summary.",
                    quotes,
                    missing_field=True,
                )
            )
        elif first != second:
            flags.append(
                _flag(
                    ErrorType.DATE_CONFLICT,
                    target,
                    f"The {word} date is {first:%d %b %Y} on the bill but "
                    f"{second:%d %b %Y} on the discharge summary.",
                    f"Correct the {word} date so both documents agree.",
                    quotes,
                )
            )

    if start is None or end is None:
        return flags  # already flagged above; the stay is unknown
    stay_quotes = _quotes((BILL, bill.admission_date), (BILL, bill.discharge_date))
    if end < start:
        if not any(flag.target == "bill.discharge_date" for flag in flags):
            flags.append(
                _flag(
                    ErrorType.DATE_CONFLICT,
                    "bill.discharge_date",
                    "The discharge date is before the admission date.",
                    "Correct the admission or discharge date.",
                    stay_quotes,
                )
            )
        return flags

    stay = f"the stay ({start:%d %b %Y} to {end:%d %b %Y})"
    for line in bill.lines:
        day = trusted(line.service_date, line.quote)
        if day is not None and start <= day <= end:
            continue
        message = (
            f"{_name(line)}: the service date could not be read."
            if day is None
            else f"{_name(line)} is dated {day:%d %b %Y}, outside {stay}."
        )
        flags.append(
            _flag(
                ErrorType.DATE_CONFLICT,
                line_target(line.line_no),
                message,
                "Correct the service date, or remove the line from this claim.",
                [(BILL, line.quote), *stay_quotes],
                missing_field=day is None,
            )
        )

    operated = _day(summary.procedure_date)
    if operated is None or not start <= operated <= end:
        message = (
            "The procedure date could not be read from the discharge summary."
            if operated is None
            else f"The procedure is dated {operated:%d %b %Y}, outside {stay}."
        )
        flags.append(
            _flag(
                ErrorType.DATE_CONFLICT,
                "summary.procedure_date",
                message,
                "Check the procedure date with the treating team.",
                [*_quotes((SUMMARY, summary.procedure_date)), *stay_quotes],
                missing_field=operated is None,
            )
        )
    return flags


# --- Room rent ---------------------------------------------------------------


def room_limit(policy: Policy) -> Decimal | None:
    """Per-day limit in rupees. None if it cannot be worked out.

    If the clause gives a fixed amount and a percentage, the lower one applies.
    """
    rule = policy.room_rent_limit
    if rule is None:
        return None
    limits = []
    if rule.amount_per_day is not None:
        limits.append(trusted(rule.amount_per_day, rule.quote))
    if rule.percent_of_sum_insured is not None:
        insured = policy.sum_insured
        percent = trusted(rule.percent_of_sum_insured, rule.quote)
        base = trusted(insured.value, insured.quote) if insured else None
        known = percent is not None and base is not None
        limits.append(base * percent / 100 if known else None)
    if not limits or None in limits:
        return None
    return min(limits)


def check_room_rent(bill: Bill, policy: Policy) -> list[Flag]:
    rule = policy.room_rent_limit
    if rule is None:
        return []  # this policy has no room-rent limit
    limit = room_limit(policy)
    policy_quotes = [(POLICY, rule.quote)]
    if policy.sum_insured and rule.percent_of_sum_insured is not None:
        policy_quotes.append((POLICY, policy.sum_insured.quote))

    flags = []
    for line in bill.lines:
        if line.category is not ItemCategory.ROOM:
            continue
        rate = trusted(line.unit_price, line.quote)
        unknown = limit is None or rate is None
        if not unknown and rate <= limit:
            continue
        flags.append(
            _flag(
                ErrorType.ROOM_RENT_LIMIT,
                line_target(line.line_no),
                f"{_name(line)}: the rate or the policy limit could not be read."
                if unknown
                else f"{_name(line)}: Rs. {inr(rate)} per day is above the policy "
                f"limit of Rs. {inr(limit)} per day.",
                "Check the room rate and the limit in the policy."
                if unknown
                else "Bill the excess to the patient, or attach the insurer's approval.",
                [(BILL, line.quote), *policy_quotes],
                clause_no=rule.clause_no,
                missing_field=unknown,
            )
        )
    return flags


# --- Missing documents -------------------------------------------------------


def check_documents(
    bill: Bill, policy: Policy, received: list[DocumentType]
) -> list[Flag]:
    """One flag per missing document, on the first bill line that requires it."""
    flags = []
    seen = set(received)
    for rule in policy.required_documents:
        lines = [line for line in bill.lines if line.category is rule.category]
        if not lines or rule.document in seen:
            continue
        seen.add(rule.document)  # two clauses may ask for the same document
        name = rule.document.value.replace("_", " ")
        flags.append(
            _flag(
                ErrorType.MISSING_DOCUMENT,
                line_target(lines[0].line_no),
                f"{_name(lines[0])} requires the {name}, which was not received.",
                f"Attach the {name}.",
                [(BILL, lines[0].quote), (POLICY, rule.quote)],
                clause_no=rule.clause_no,
                documents_received=list(received),
            )
        )
    return flags


def run_rules(
    bill: Bill,
    summary: DischargeSummary,
    policy: Policy,
    received: list[DocumentType],
) -> list[Flag]:
    """All deterministic checks. Pass each result through verify_flag next."""
    return [
        *check_amounts(bill),
        *check_dates(bill, summary),
        *check_room_rent(bill, policy),
        *check_documents(bill, policy, received),
    ]
