"""Runs ClaimBench on the development set or the stress set.

    python -m bench.run --system B dev-001 dev-003     (named claims)
    python -m bench.run --system ABC --all             (full ablation)
    python -m bench.run --set stress --system AC --all (long bills)

A: one LLM prompt does everything    B: extraction + rules + exclusion check
C: B + insurer reviewer

Cached answers cost nothing. If the quota runs out, run the same command again
later: finished claims come from the cache.
"""

import argparse
import json

from bench.baseline import run_baseline
from bench.generate import DEV_DIR
from bench.score import Score
from bench.stress import STRESS_DIR
from claimshield.extract import load_claim
from claimshield.llm_client import LLMError
from claimshield.pdf_text import extract_text
from claimshield.pipeline import POLICY_PDF, analyse
from claimshield.schemas import ClaimLabel, Flag


SETS = {"dev": DEV_DIR, "stress": STRESS_DIR}


def load_label(claim_id: str, name: str = "dev") -> ClaimLabel:
    path = SETS[name] / "truth" / f"{claim_id}.json"
    return ClaimLabel.model_validate(
        json.loads(path.read_text(encoding="utf-8"))["label"]
    )


def run_system(system: str, claim_id: str, name: str = "dev") -> list[Flag]:
    claim = load_claim(SETS[name] / "claims" / claim_id)
    if system == "A":
        return run_baseline(claim, extract_text(POLICY_PDF))
    return analyse(claim, with_reviewer=system == "C").flags


def run_benchmark(system: str, chosen: list[str], name: str) -> bool:
    """Print one system's results. Returns False if the run was cut short."""
    print(f"=== System {system} ===")
    score = Score()
    for claim_id in chosen:
        try:
            flags = run_system(system, claim_id, name)
        except LLMError as exc:
            print(f"{claim_id}: STOPPED. {exc}")
            break
        score.add(load_label(claim_id, name), flags)
        found = ", ".join(f"{f.error_type.value}@{f.target}" for f in flags)
        print(f"{claim_id}: {found or 'no flags'}")

    complete = score.claims == len(chosen)
    note = "" if complete else "  ** PARTIAL RUN **"
    print(f"\nSystem {system}, {name} set, {score.claims} of {len(chosen)} claims{note}\n")
    print(score.table())
    if score.details:
        print("\nEvery miss and false alarm:")
        print("\n".join(score.details))
    print()
    return complete


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("claims", nargs="*")
    parser.add_argument("--system", default="B", help="any of A, B, C, e.g. ABC")
    parser.add_argument("--set", choices=SETS, default="dev", dest="name")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    if not args.system or set(args.system) - set("ABC"):
        parser.error("--system takes the letters A, B and C, for example ABC")
    known = sorted(path.stem for path in (SETS[args.name] / "truth").glob("*.json"))
    chosen = known if args.all else args.claims
    unknown = set(chosen) - set(known)
    if not chosen or unknown:
        parser.error(f"unknown claims: {sorted(unknown)}" if unknown else "name a claim")
    results = [run_benchmark(system, chosen, args.name) for system in args.system]
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
