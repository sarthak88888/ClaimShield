"""Checks that quotes are real and that extracted values match their quotes."""

from collections.abc import Mapping
from datetime import date
from decimal import Decimal

from claimshield.pdf_text import squash
from claimshield.schemas import DocumentType, Flag, parse_date, parse_money

MIN_QUOTE_LENGTH = 5  # "1" or "Rs." would be found in any document


def quote_exists(quote: str, text: str) -> bool:
    """Exact match, ignoring only line breaks and repeated spaces."""
    quote = squash(quote)
    return len(quote) >= MIN_QUOTE_LENGTH and quote in squash(text)


def verify_flag(flag: Flag, texts: Mapping[DocumentType, str]) -> Flag:
    """Set `verified` on each quote. Pass the same text the LLM saw."""
    evidence = [
        item.model_copy(
            update={
                "verified": quote_exists(item.quote, texts.get(item.document, ""))
            }
        )
        for item in flag.evidence
    ]
    return flag.model_copy(update={"evidence": evidence})


def trusted[V: (Decimal, date)](value: V | None, quote: str) -> V | None:
    """Return the value only if it is printed in its own quote, else None.

    Catches the case where the LLM copies the right row but misreads a number.
    """
    if value is None:
        return None
    words = squash(quote).split()
    if isinstance(value, date):
        spans = (
            " ".join(words[i : i + size])
            for size in (1, 2, 3)
            for i in range(len(words) - size + 1)
        )
        return value if any(parse_date(s.rstrip(",;")) == value for s in spans) else None
    numbers = (parse_money(w.strip("():;%").rstrip(".,")) for w in words)
    return value if any(n == value for n in numbers) else None
