"""Builds one new claim to upload by hand in front of an audience.

    python -m bench.live_demo

It is not part of any benchmark. It has two planted errors. Leaving a document
unticked on the upload screen adds a third.
"""

from pathlib import Path

from bench import render
from bench.generate import AMOUNT, DATA_DIR, EXCLUDED, build_claim

LIVE_DIR = DATA_DIR / "live_demo"
SEED = 990017
ERRORS = [(AMOUNT, "line"), (EXCLUDED, "Shampoo and shaving kit")]


def live_claim() -> dict:
    return build_claim("live-demo", SEED, ERRORS, room_rate=4800)


def write(out: Path) -> dict:
    claim = live_claim()
    render.draw_bill(out / "bill.pdf", claim)
    render.draw_summary(out / "discharge_summary.pdf", claim)
    return claim


if __name__ == "__main__":
    made = write(LIVE_DIR)
    print(f"Written to {LIVE_DIR}")
    for error in made["label"].errors:
        print(f"planted: {error.error_type.value} at {error.target} ({error.note})")
