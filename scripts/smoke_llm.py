"""One live Gemini call: read the policy, compare it with our own reading.

Run:  python -m scripts.smoke_llm
A second run is served from cache and uses no quota.
"""

import time

from claimshield.policy import interpret_policy, load_reference_policy, policy_text


def main() -> int:
    expected = load_reference_policy()
    text = policy_text(expected)
    start = time.perf_counter()
    actual = interpret_policy(text)
    seconds = time.perf_counter() - start

    quotes = [r.quote for r in actual.required_documents]
    quotes += [e.quote for e in actual.exclusions]
    quotes += [x.quote for x in (actual.sum_insured, actual.room_rent_limit) if x]
    want, got = expected.room_rent_limit, actual.room_rent_limit

    def documents(policy):
        return {(r.clause_no, r.category, r.document) for r in policy.required_documents}

    checks = {
        "all clauses read": [c.clause_no for c in actual.clauses]
        == [c.clause_no for c in expected.clauses],
        "sum insured": actual.sum_insured is not None
        and actual.sum_insured.value == expected.sum_insured.value,
        "room rent limit": got is not None
        and (got.clause_no, got.percent_of_sum_insured, got.amount_per_day)
        == (want.clause_no, want.percent_of_sum_insured, want.amount_per_day),
        "required documents": documents(actual) == documents(expected),
        "exclusion clauses": {e.clause_no for e in actual.exclusions}
        == {e.clause_no for e in expected.exclusions},
        "quotes exist in policy": bool(quotes) and all(q in text for q in quotes),
    }
    for name, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    print(f"Took {seconds:.1f}s")
    if not all(checks.values()):
        print(actual.model_dump_json(indent=2, exclude={"clauses"}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
