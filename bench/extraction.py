"""Measures how well the LLM reads dev claims, field by field.

    python -m bench.extraction dev-001 dev-002     (named claims)
    python -m bench.extraction --all               (all 30)

One Gemini call per claim that is not cached. Dev set only, by design.
"""

import argparse
import json
from collections import Counter

from bench.generate import DEV_DIR
from claimshield.extract import ClaimDocuments, extract_claim, load_claim
from claimshield.llm_client import LLMError
from claimshield.schemas import DocumentType
from claimshield.verify import quote_exists

LINE_FIELDS = ("category", "service_date", "quantity", "unit_price", "amount")
DATE_FIELDS = {
    "bill": ("admission_date", "discharge_date"),
    "discharge_summary": ("admission_date", "discharge_date", "procedure_date"),
}


def compare(actual: ClaimDocuments, expected: ClaimDocuments, texts: dict) -> list:
    """Return (field, correct, detail) for every value we expected."""
    results = []

    def check(field, got, want):
        results.append((field, got == want, f"got {got}, expected {want}"))

    def check_quote(where, document, quote):
        ok = quote_exists(quote, texts[document])
        results.append(("quote", ok, f"{where}: not in the document: {quote!r}"))

    lines = {line.line_no: line for line in actual.bill.lines}
    for want in expected.bill.lines:
        got = lines.pop(want.line_no, None)
        results.append(("line found", got is not None, f"line {want.line_no}"))
        if got is None:
            continue
        for field in LINE_FIELDS:
            check(field, getattr(got, field), getattr(want, field))
        check_quote(f"line {want.line_no}", DocumentType.BILL, got.quote)
    for number in lines:
        results.append(("line found", False, f"invented line {number}"))

    sourced = [("bill", "total")]
    sourced += [(doc, name) for doc, names in DATE_FIELDS.items() for name in names]
    for document, name in sourced:
        got = getattr(getattr(actual, document), name)
        want = getattr(getattr(expected, document), name)
        check(f"{document}.{name}", got and got.value, want.value)
        if got:
            check_quote(f"{document}.{name}", DocumentType(document), got.quote)
    return results


def load_truth(claim_id: str) -> ClaimDocuments:
    path = DEV_DIR / "truth" / f"{claim_id}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return ClaimDocuments.model_validate(
        {key: data[key] for key in ("bill", "discharge_summary")}
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("claims", nargs="*")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    known = sorted(path.stem for path in (DEV_DIR / "truth").glob("*.json"))
    chosen = known if args.all else args.claims
    unknown = set(chosen) - set(known)
    if not chosen or unknown:
        parser.error(f"unknown claims: {sorted(unknown)}" if unknown else "name a claim")

    correct, total = Counter(), Counter()
    done = 0
    for claim_id in chosen:
        claim = load_claim(DEV_DIR / "claims" / claim_id)
        try:
            actual = extract_claim(claim)
        except LLMError as exc:
            print(f"{claim_id}: STOPPED. {exc}")
            break
        done += 1
        results = compare(actual, load_truth(claim_id), claim.texts)
        wrong = [(field, detail) for field, ok, detail in results if not ok]
        print(f"{claim_id}: {len(results) - len(wrong)}/{len(results)} correct")
        for field, detail in wrong:
            print(f"    {field}: {detail}")
        for field, ok, _ in results:
            total[field] += 1
            correct[field] += ok

    print(f"\nClaims read: {done} of {len(chosen)}")
    for field in total:
        print(f"{field:35} {correct[field]}/{total[field]}")
    return 0 if done == len(chosen) else 1


if __name__ == "__main__":
    raise SystemExit(main())
