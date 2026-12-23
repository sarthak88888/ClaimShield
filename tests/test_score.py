from bench.score import Score, ratio
from claimshield.schemas import ClaimLabel, Flag


def label(*errors):
    return ClaimLabel(
        claim_id="dev-001",
        split="dev",
        seed=1,
        errors=[{"error_type": kind, "target": target} for kind, target in errors],
    )


def flag(kind, target):
    return Flag(
        error_type=kind, source="rule", target=target, message="m", fix_action="f"
    )


TOTAL = ("amount_mismatch", "bill.total")
ROOM = ("room_rent_limit", "bill.line.1")


def test_match_miss_and_false_alarm():
    score = Score()
    score.add(label(TOTAL, ROOM), [flag(*TOTAL), flag("excluded_item", "bill.line.4")])
    assert score.caught == {"amount_mismatch": 1}
    assert score.missed == {"room_rent_limit": 1}
    assert score.false_alarms == {"excluded_item": 1}
    assert len(score.details) == 2


def test_right_type_on_the_wrong_line_is_a_miss_and_a_false_alarm():
    score = Score()
    score.add(label(ROOM), [flag("room_rent_limit", "bill.line.2")])
    assert score.caught.total() == 0
    assert score.missed.total() == score.false_alarms.total() == 1


def test_duplicate_flag_counts_as_a_false_alarm():
    score = Score()
    score.add(label(TOTAL), [flag(*TOTAL), flag(*TOTAL)])
    assert score.caught.total() == score.false_alarms.total() == 1


def test_clean_claims_are_counted_once_each():
    score = Score()
    score.add(label(), [flag(*TOTAL), flag(*ROOM)])
    score.add(label(), [])
    assert (score.clean, score.clean_flagged) == (2, 1)
    assert "Clean claims wrongly flagged: 1 of 2" in score.table()


def test_ratio_always_shows_counts():
    assert ratio(3, 4) == "3/4 (75%)"
    assert ratio(0, 0) == "n/a"
