import json
import os

import pytest

from bench import run
from claimshield.llm_client import LLMError
from claimshield.schemas import Flag


@pytest.fixture
def bench(tmp_path, monkeypatch):
    """Runs the command line with a scripted system in place of the LLM."""
    monkeypatch.setattr(run, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setenv("LLM_MODEL", "model-a")
    monkeypatch.setenv("LLM_RUN_ID", "")

    def start(arguments, answer=lambda claim_id: []):
        monkeypatch.setattr(
            run, "run_system", lambda system, claim_id, name: answer(claim_id)
        )
        monkeypatch.setattr("sys.argv", ["run", *arguments.split()])
        return run.main()

    start.results = tmp_path / "results"
    return start


def flag(target):
    return Flag(
        error_type="amount_mismatch",
        source="rule",
        target=target,
        message="m",
        fix_action="f",
    )


def test_complete_run_is_saved_with_raw_counts(bench):
    assert bench("--set stress --system A --all") == 0
    saved = bench.results / "stress_A_model-a.json"
    data = json.loads(saved.read_text(encoding="utf-8"))
    assert (data["claims"], data["clean_claims"]) == (6, 1)
    assert sum(kind["missed"] for kind in data["per_type"].values()) == 6
    assert len(data["misses_and_false_alarms"]) == 6


def test_partial_or_hand_picked_runs_are_not_saved(bench):
    def fail(claim_id):
        raise LLMError("quota")

    assert bench("--set stress --system A --all", fail) == 1
    assert bench("--set stress --system A stress-001") == 0
    assert not bench.results.exists()


def test_repeat_reports_changed_answers(bench, capsys):
    def unstable(claim_id):
        second = os.environ["LLM_RUN_ID"] == "2"
        return [flag("bill.total")] if second and claim_id == "stress-002" else []

    assert bench("--set stress --system A --all --repeat 2", unstable) == 0
    printed = capsys.readouterr().out
    assert "Same flags every time: 5 of 6 claims" in printed
    assert "stress-002 run 2: amount_mismatch@bill.total" in printed
    assert (bench.results / "stress_A_model-a_run2.json").exists()


@pytest.mark.parametrize(
    "arguments",
    [
        "--set held_out --system A --all",
        "--set held_out --system A --final",
        "--set held_out --system A --all --final --repeat 2",
        "--system X --all",
        "--system A --all --repeat 0",
        "--system A",
        "--system A dev-999",
    ],
)
def test_wrong_commands_are_refused(bench, arguments):
    with pytest.raises(SystemExit):
        bench(arguments)


def test_held_out_set_runs_only_once(bench, monkeypatch, tmp_path, capsys):
    # The stress claims stand in here, so this test never reads the held-out set.
    monkeypatch.setitem(run.SETS, "held_out", run.STRESS_DIR)
    assert bench("--set held_out --system A --all --final") == 0

    def must_not_run(claim_id):
        raise AssertionError("ran twice")

    assert bench("--set held_out --system A --all --final", must_not_run) == 0
    assert "already had its one held-out run" in capsys.readouterr().out
