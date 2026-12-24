"""Data contracts for ClaimShield.

Three groups:
1. Extraction models (Bill, DischargeSummary, Policy): the LLM fills these.
   It copies amounts and dates as printed; code here parses them.
2. Flag: built only by our code. Confidence is computed, never supplied.
3. ClaimLabel: benchmark ground truth, strict so label mistakes fail loudly.
"""

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    WithJsonSchema,
    computed_field,
    model_validator,
)

# --- Parsing -----------------------------------------------------------------

_CURRENCY = re.compile(r"^(?:₹|rs\.?|inr)\s*", re.IGNORECASE)
# Plain digits, or comma groups (Indian or Western) ending in a 3-digit group.
_NUMBER = re.compile(r"-?(?:\d+|\d{1,3}(?:,\d{2,3})*,\d{3})(?:\.\d+)?")
_TIME = re.compile(r"[\sT,]+\d{1,2}:\d{2}(?::\d{2})?\s*(?:[ap]m)?$", re.IGNORECASE)
_ORDINAL = re.compile(r"(?<=\d)(?:st|nd|rd|th)\b", re.IGNORECASE)
# Slash, dot and dash dates are read day-first, the Indian convention.
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d-%m-%y",
    "%d %b %Y",
    "%d %B %Y",
    "%d %b %y",
    "%b %d %Y",
    "%B %d %Y",
)


def parse_money(value: Any) -> Any:
    """'₹ 1,20,000.00' -> Decimal. An unreadable string becomes None."""
    if isinstance(value, bool):
        raise ValueError("a boolean is not an amount")
    if isinstance(value, float):
        return Decimal(str(value))  # avoids binary float noise
    if not isinstance(value, str):
        return value
    text = _CURRENCY.sub("", value.strip()).removesuffix("/-").strip()
    if not _NUMBER.fullmatch(text):
        return None
    return Decimal(text.replace(",", ""))


def parse_date(value: Any) -> Any:
    """'14/12/2026' or '14th Dec 2026' -> date. Unreadable becomes None."""
    if isinstance(value, datetime):
        return value.date()
    if value is None or isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValueError("a date must be a string or a date")
    text = _ORDINAL.sub("", _TIME.sub("", value.strip()))
    text = re.sub(r"[/.]", "-", text)
    if re.search(r"[A-Za-z]", text):  # 14-Dec-2026, Dec 14, 2026
        text = re.sub(r"[-,\s]+", " ", text).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


# The LLM sees these as "string or null", so it copies text and never converts.
_TEXT_OR_NULL = WithJsonSchema({"anyOf": [{"type": "string"}, {"type": "null"}]})
Money = Annotated[Decimal | None, BeforeValidator(parse_money), _TEXT_OR_NULL]
Day = Annotated[date | None, BeforeValidator(parse_date), _TEXT_OR_NULL]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

# --- Shared enums ------------------------------------------------------------


class DocumentType(StrEnum):
    BILL = "bill"
    DISCHARGE_SUMMARY = "discharge_summary"
    POLICY = "policy"
    OPERATION_NOTES = "operation_notes"
    HISTOPATHOLOGY_REPORT = "histopathology_report"
    LAB_REPORT = "lab_report"
    IMAGING_REPORT = "imaging_report"
    PHARMACY_INVOICE = "pharmacy_invoice"


class ItemCategory(StrEnum):
    ROOM = "room"
    NURSING = "nursing"
    PROFESSIONAL_FEE = "professional_fee"
    OPERATION_THEATRE = "operation_theatre"
    PHARMACY = "pharmacy"
    CONSUMABLE = "consumable"
    LAB = "lab"
    IMAGING = "imaging"
    HISTOPATHOLOGY = "histopathology"
    OTHER = "other"


class ErrorType(StrEnum):
    AMOUNT_MISMATCH = "amount_mismatch"
    DATE_CONFLICT = "date_conflict"
    ROOM_RENT_LIMIT = "room_rent_limit"
    MISSING_DOCUMENT = "missing_document"
    EXCLUDED_ITEM = "excluded_item"
    OTHER = "other"  # reviewer findings outside the 5 types; never a label


# --- 1. Extraction models ----------------------------------------------------

_QUOTE = "Text copied exactly from the document, character for character."
_PRINTED = "Copy as printed. Do not calculate, correct or reformat. Null if absent."


class SourcedMoney(BaseModel):
    value: Money = Field(description=_PRINTED)
    quote: Text = Field(description=_QUOTE)


class SourcedDate(BaseModel):
    value: Day = Field(description=_PRINTED)
    quote: Text = Field(description=_QUOTE)


class BillLine(BaseModel):
    line_no: int = Field(ge=1, description="Serial number printed on the bill.")
    description: Text
    category: ItemCategory
    service_date: Day = Field(default=None, description=_PRINTED)
    quantity: Money = Field(default=None, description=_PRINTED)
    unit_price: Money = Field(default=None, description=_PRINTED)
    amount: Money = Field(default=None, description=_PRINTED)
    quote: Text = Field(description=_QUOTE)


class Bill(BaseModel):
    bill_no: str | None = None
    admission_date: SourcedDate | None = None
    discharge_date: SourcedDate | None = None
    lines: list[BillLine] = Field(min_length=1)
    total: SourcedMoney | None = None

    @model_validator(mode="after")
    def _unique_line_numbers(self) -> "Bill":
        numbers = [line.line_no for line in self.lines]
        if len(numbers) != len(set(numbers)):
            raise ValueError("bill line numbers must be unique")
        return self


class DischargeSummary(BaseModel):
    diagnosis: str | None = None
    procedure: str | None = None
    admission_date: SourcedDate | None = None
    discharge_date: SourcedDate | None = None
    procedure_date: SourcedDate | None = None


class PolicyClause(BaseModel):
    clause_no: Text
    text: Text = Field(description=_QUOTE)


class RoomRentLimit(BaseModel):
    """Per-day cap. The clause states a fixed amount, a percentage, or both."""

    clause_no: Text
    quote: Text = Field(description=_QUOTE)
    amount_per_day: Money = Field(default=None, description=_PRINTED)
    percent_of_sum_insured: Money = Field(
        default=None,
        description="Only the number, e.g. '1' for 1%. Do not calculate the cap.",
    )


class RequiredDocument(BaseModel):
    """A bill line in `category` makes `document` mandatory."""

    clause_no: Text
    quote: Text = Field(description=_QUOTE)
    category: ItemCategory
    document: DocumentType


class Exclusion(BaseModel):
    clause_no: Text
    quote: Text = Field(description=_QUOTE)
    item: Text


class Policy(BaseModel):
    policy_no: str | None = None
    sum_insured: SourcedMoney | None = None
    clauses: list[PolicyClause] = Field(min_length=1)
    room_rent_limit: RoomRentLimit | None = None
    required_documents: list[RequiredDocument] = Field(default_factory=list)
    exclusions: list[Exclusion] = Field(default_factory=list)


# --- Targets: the "same bill line or field" used for benchmark matching ------
# If the bill and the summary disagree on a date, the target is always the
# bill's field, so one error has exactly one correct target.

_LINE = r"bill\.line\.[1-9]\d*"
_TARGETS = {
    ErrorType.AMOUNT_MISMATCH: rf"{_LINE}|bill\.total",
    ErrorType.DATE_CONFLICT: (
        rf"{_LINE}|bill\.admission_date|bill\.discharge_date|summary\.procedure_date"
    ),
    ErrorType.ROOM_RENT_LIMIT: _LINE,
    ErrorType.MISSING_DOCUMENT: _LINE,  # the line that requires the document
    ErrorType.EXCLUDED_ITEM: _LINE,
}


def line_target(line_no: int) -> str:
    return f"bill.line.{line_no}"


def _check_target(error_type: ErrorType, target: str) -> None:
    pattern = _TARGETS.get(error_type)
    if pattern and not re.fullmatch(pattern, target):
        raise ValueError(f"'{target}' is not a valid target for {error_type.value}")


# --- 2. Flags ----------------------------------------------------------------


class FlagSource(StrEnum):
    RULE = "rule"
    LLM_CLAUSE = "llm_clause"
    LLM_REVIEWER = "llm_reviewer"
    LLM_BASELINE = "llm_baseline"  # ablation A only


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Evidence(BaseModel):
    document: DocumentType
    quote: Text
    verified: bool = False  # only the quote verifier sets this to True


class Flag(BaseModel):
    """A finding for a human. Never use this as an LLM response schema."""

    error_type: ErrorType
    source: FlagSource
    target: str | None = None
    message: Text
    fix_action: Text
    clause_no: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    documents_received: list[DocumentType] | None = None
    missing_field: bool = False  # a value the check needed was absent/unreadable

    @model_validator(mode="after")
    def _consistent(self) -> "Flag":
        if self.target is not None:
            _check_target(self.error_type, self.target)
        if (
            self.error_type is ErrorType.MISSING_DOCUMENT
            and self.documents_received is None
        ):
            raise ValueError("missing_document needs the list of documents received")
        return self

    @computed_field
    @property
    def confidence(self) -> Confidence:
        quotes_ok = bool(self.evidence) and all(e.verified for e in self.evidence)
        if not quotes_ok or self.missing_field or self.target is None:
            return Confidence.LOW
        if self.source is FlagSource.RULE:
            return Confidence.HIGH
        return Confidence.MEDIUM

    @computed_field
    @property
    def needs_human_review(self) -> bool:
        return self.confidence is Confidence.LOW


# --- 3. Benchmark ground truth -----------------------------------------------


class Split(StrEnum):
    DEV = "dev"
    HELD_OUT = "held_out"
    STRESS = "stress"


class PlantedError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error_type: ErrorType
    target: str
    note: str = ""

    @model_validator(mode="after")
    def _valid(self) -> "PlantedError":
        if self.error_type is ErrorType.OTHER:
            raise ValueError("'other' cannot be a planted error")
        _check_target(self.error_type, self.target)
        return self


class ClaimLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: Text
    split: Split
    seed: int
    errors: list[PlantedError] = Field(max_length=2)  # required; [] means clean

    @model_validator(mode="after")
    def _no_duplicates(self) -> "ClaimLabel":
        keys = [(e.error_type, e.target) for e in self.errors]
        if len(keys) != len(set(keys)):
            raise ValueError("the same error is planted twice")
        return self

    @property
    def is_clean(self) -> bool:
        return not self.errors
