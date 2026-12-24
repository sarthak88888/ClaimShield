"""Runs ClaimBench.

    python -m bench.run --system B dev-001 dev-003       (named claims)
    python -m bench.run --system ABC --all               (full ablation)
    python -m bench.run --set stress --system AC --all   (long bills)
    python -m bench.run --system A --all --repeat 3      (same answer every time?)
    python -m bench.run --set held_out --system ABC --all --final

A: one LLM prompt does everything    B: extraction + rules + exclusion check
C: B + insurer reviewer

Cached answers cost nothing. If the quota runs out, run the same command again
later: finished claims come from the cache. Every complete --all run is saved in
results/.
"""

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from bench.baseline import run_baseline
from bench.generate import DEV_DIR
from bench.heldout import OUT_DIR
from bench.score import Score
from bench.stress import STRESS_DIR
from claimshield.extract import load_claim
from claimshield.llm_client import LLMError
from claimshield.pdf_text import extract_text
from claimshield.pipeline import POLICY_PDF, analyse
from claimshield.schemas import ClaimLabel, Flag

SETS = {"dev": DEV_DIR, "stress": STRESS_DIR, "held_out": OUT_DIR}
RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"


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


def show(flags: list[Flag]) -> str:
    return ", ".join(sorted(f"{f.error_type.value}@{f.target}" for f in flags)) or (
        "no flags"
    )


def run_benchmark(
    system: str, chosen: list[str], name: str
) -> tuple[Score, dict[str, str]]:
    """Score one system. Stops early, and says so, if the LLM is unavailable."""
    score = Score()
    found: dict[str, str] = {}
    for claim_id in chosen:
        try:
            flags = run_system(system, claim_id, name)
        except LLMError as exc:
            print(f"{claim_id}: STOPPED. {exc}")
            break
        score.add(load_label(claim_id, name), flags)
        found[claim_id] = show(flags)
        print(f"{claim_id}: {found[claim_id]}")

    note = "" if len(found) == len(chosen) else "  ** PARTIAL RUN **"
    print(f"\nSystem {system}, {name} set, {score.claims} of {len(chosen)} claims{note}\n")
    print(score.table())
    if score.details:
        print("\nEvery miss and false alarm:")
        print("\n".join(score.details))
    print()
    return score, found


def result_path(name: str, system: str, run: int) -> Path:
    model = os.getenv("LLM_MODEL", "unknown").replace("/", "_")
    suffix = f"_run{run}" if run > 1 else ""
    return RESULTS_DIR / f"{name}_{system}_{model}{suffix}.json"


def save(path: Path, score: Score, found: dict[str, str]) -> None:
    kinds = sorted({*score.caught, *score.missed, *score.false_alarms})
    data = {
        "saved": datetime.now(UTC).isoformat(timespec="seconds"),
        "claims": score.claims,
        "clean_claims": score.clean,
        "clean_claims_flagged": score.clean_flagged,
        "flags_for_human_review": score.review_flags,
        "per_type": {
            kind: {
                "caught": score.caught[kind],
                "missed": score.missed[kind],
                "false_alarms": score.false_alarms[kind],
            }
            for kind in kinds
        },
        "misses_and_false_alarms": score.details,
        "flags": found,
    }
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Saved {path.name}\n")


def compare_runs(system: str, runs: list[dict[str, str]]) -> None:
    """Same claims, asked again: did the flags change?"""
    shared = [claim for claim in runs[0] if all(claim in run for run in runs)]
    changed = [claim for claim in shared if len({run[claim] for run in runs}) > 1]
    print(f"=== System {system}: repeatability over {len(runs)} runs ===")
    print(f"Same flags every time: {len(shared) - len(changed)} of {len(shared)} claims")
    for claim in changed:
        for number, run in enumerate(runs, start=1):
            print(f"  {claim} run {number}: {run[claim]}")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("claims", nargs="*")
    parser.add_argument("--system", default="B", help="any of A, B, C, e.g. ABC")
    parser.add_argument("--set", choices=SETS, default="dev", dest="name")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--repeat", type=int, default=1, help="number of runs")
    parser.add_argument("--final", action="store_true", help="allow the held-out set")
    args = parser.parse_args()
    if not args.system or set(args.system) - set("ABC"):
        parser.error("--system takes the letters A, B and C, for example ABC")
    if args.repeat < 1:
        parser.error("--repeat must be 1 or more")
    held_out = args.name == "held_out"
    if held_out and not (args.final and args.all and args.repeat == 1):
        parser.error("held_out runs once, after the freeze: use --all --final")

    known = sorted(path.stem for path in (SETS[args.name] / "truth").glob("*.json"))
    chosen = known if args.all else args.claims
    unknown = set(chosen) - set(known)
    if not chosen or unknown:
        parser.error(f"unknown claims: {sorted(unknown)}" if unknown else "name a claim")

    complete = True
    for system in args.system:
        if held_out and result_path(args.name, system, 1).exists():
            print(f"System {system} has already had its one held-out run. Skipped.")
            continue
        runs = []
        for number in range(1, args.repeat + 1):
            os.environ["LLM_RUN_ID"] = str(number) if number > 1 else ""
            title = f" run {number}" if args.repeat > 1 else ""
            print(f"=== System {system}{title} ===")
            score, found = run_benchmark(system, chosen, args.name)
            runs.append(found)
            if len(found) < len(chosen):
                complete = False
                break
            if args.all:
                save(result_path(args.name, system, number), score, found)
        if len(runs) > 1:
            compare_runs(system, runs)
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
