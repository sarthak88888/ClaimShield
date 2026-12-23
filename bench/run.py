"""Runs ClaimBench on the development set.

    python -m bench.run dev-001 dev-003     (named claims)
    python -m bench.run --all               (all 30)

Cached answers cost nothing. If the quota runs out, run the same command again
later: finished claims come from the cache.
"""

import argparse
import json

from bench.generate import DEV_DIR
from bench.score import Score
from claimshield.extract import load_claim
from claimshield.llm_client import LLMError
from claimshield.pipeline import analyse
from claimshield.schemas import ClaimLabel


def load_label(claim_id: str) -> ClaimLabel:
    path = DEV_DIR / "truth" / f"{claim_id}.json"
    return ClaimLabel.model_validate(
        json.loads(path.read_text(encoding="utf-8"))["label"]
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

    score = Score()
    for claim_id in chosen:
        try:
            report = analyse(load_claim(DEV_DIR / "claims" / claim_id))
        except LLMError as exc:
            print(f"{claim_id}: STOPPED. {exc}\n")
            break
        score.add(load_label(claim_id), report.flags)
        found = ", ".join(f"{f.error_type.value}@{f.target}" for f in report.flags)
        print(f"{claim_id}: {found or 'no flags'}")

    partial = "" if score.claims == len(chosen) else "  ** PARTIAL RUN **"
    print(f"\nSystem B, dev set, {score.claims} of {len(chosen)} claims{partial}\n")
    print(score.table())
    if score.details:
        print("\nEvery miss and false alarm:")
        print("\n".join(score.details))
    return 1 if partial else 0


if __name__ == "__main__":
    raise SystemExit(main())
