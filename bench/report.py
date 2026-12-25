"""Writes the results table in README.md from the saved files in results/.

    python -m bench.report

No number in that table is typed by hand.
"""

import json
from pathlib import Path

from bench.run import result_path

README = Path(__file__).resolve().parent.parent / "README.md"
START, END = "<!-- results:start -->", "<!-- results:end -->"
SETS = {
    "dev": "Development, short bills",
    "stress": "Stress, about 40 lines per bill",
    "held_out": "Held-out, run once after the freeze",
}
SYSTEMS = {"A": "A: one prompt", "B": "B: rules + exclusions", "C": "C: full product"}


def load(name: str, system: str, run: int = 1) -> dict | None:
    path = result_path(name, system, run)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def build() -> str:
    rows = [
        "| Test set | System | Planted errors caught | False alarms "
        "| Clean claims wrongly flagged |",
        "|---|---|---|---|---|",
    ]
    repeats = []
    for name, title in SETS.items():
        for system, label in SYSTEMS.items():
            data = load(name, system)
            if data is None:
                rows.append(f"| {title} | {label} | not complete yet | | |")
                continue
            kinds = data["per_type"].values()
            caught = sum(kind["caught"] for kind in kinds)
            planted = caught + sum(kind["missed"] for kind in kinds)
            false = sum(kind["false_alarms"] for kind in kinds)
            rows.append(
                f"| {title} | {label} | {caught} of {planted} | {false} "
                f"| {data['clean_claims_flagged']} of {data['clean_claims']} |"
            )
            again = load(name, system, run=2)
            if again:
                same = sum(again["flags"][c] == f for c, f in data["flags"].items())
                repeats.append(
                    f"- {title}, system {system}: same flags on {same} of "
                    f"{len(data['flags'])} claims when asked a second time."
                )
    if repeats:
        rows += ["", "Repeatability, without saved answers:", "", *repeats]
    return "\n".join(rows)


def main() -> None:
    text = README.read_text(encoding="utf-8")
    before, rest = text.split(START)
    after = rest.split(END)[1]
    README.write_text(
        f"{before}{START}\n{build()}\n{END}{after}", encoding="utf-8", newline="\n"
    )
    print(build())


if __name__ == "__main__":
    main()
