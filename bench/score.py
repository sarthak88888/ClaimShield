"""ClaimBench scoring.

A match is the same claim, error type and target. Every other flag, including a
duplicate or a low-confidence one, is a false positive. Unmatched labels are misses.
"""

from collections import Counter
from dataclasses import dataclass, field

from claimshield.schemas import ClaimLabel, ErrorType, Flag


@dataclass
class Score:
    caught: Counter = field(default_factory=Counter)
    false_alarms: Counter = field(default_factory=Counter)
    missed: Counter = field(default_factory=Counter)
    claims: int = 0
    clean: int = 0
    clean_flagged: int = 0
    review_flags: int = 0
    details: list[str] = field(default_factory=list)

    def add(self, label: ClaimLabel, flags: list[Flag]) -> None:
        self.claims += 1
        self.review_flags += sum(flag.needs_human_review for flag in flags)
        if label.is_clean:
            self.clean += 1
            self.clean_flagged += bool(flags)
        open_labels = {(error.error_type, error.target) for error in label.errors}
        for flag in flags:
            key = (flag.error_type, flag.target)
            if key in open_labels:
                open_labels.remove(key)
                self.caught[flag.error_type] += 1
            else:
                self.false_alarms[flag.error_type] += 1
                self.details.append(
                    f"{label.claim_id} FALSE ALARM {flag.error_type.value} "
                    f"{flag.target} [{flag.source.value}, {flag.confidence.value}] "
                    f"{flag.message}"
                )
        for error_type, target in sorted(open_labels):
            self.missed[error_type] += 1
            self.details.append(f"{label.claim_id} MISSED {error_type.value} {target}")

    def table(self) -> str:
        rows = [
            f"{'error type':18}{'caught':>8}{'missed':>8}{'false':>8}"
            f"{'precision':>15}{'recall':>15}"
        ]
        for kind in [*ErrorType, None]:
            counters = (self.caught, self.missed, self.false_alarms)
            caught, missed, false = (
                c.total() if kind is None else c[kind] for c in counters
            )
            if kind is ErrorType.OTHER and not false:
                continue
            rows.append(
                f"{kind.value if kind else 'all':18}{caught:>8}{missed:>8}{false:>8}"
                f"{ratio(caught, caught + false):>15}{ratio(caught, caught + missed):>15}"
            )
        rows.append("")
        rows.append(f"Clean claims wrongly flagged: {self.clean_flagged} of {self.clean}")
        rows.append(f"Flags sent to human review: {self.review_flags}")
        return "\n".join(rows)


def ratio(part: int, whole: int) -> str:
    """Always show the raw counts, because the set is small."""
    return f"{part}/{whole} ({part / whole:.0%})" if whole else "n/a"
