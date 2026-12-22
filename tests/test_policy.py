from decimal import Decimal

from claimshield.policy import load_reference_policy, policy_text


def test_every_reference_quote_is_in_the_clause_it_cites():
    policy = load_reference_policy()
    clauses = {c.clause_no: c.text for c in policy.clauses}
    assert len(clauses) == len(policy.clauses)
    for item in [
        policy.room_rent_limit,
        *policy.required_documents,
        *policy.exclusions,
    ]:
        assert item.quote in clauses[item.clause_no]
    assert policy.sum_insured.quote in clauses["1.2"]


def test_reference_values():
    policy = load_reference_policy()
    assert policy.sum_insured.value == Decimal("500000")
    assert policy.room_rent_limit.percent_of_sum_insured == Decimal("1")


def test_policy_text_does_not_leak_our_interpretation():
    text = policy_text(load_reference_policy())
    assert "3.1 Room rent is payable" in text
    assert "percent_of_sum_insured" not in text
    assert "operation_notes" not in text
