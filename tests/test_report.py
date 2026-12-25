import json

from bench import report, run


def test_table_comes_from_saved_files(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(report, "README", tmp_path / "README.md")
    data = {
        "clean_claims": 6,
        "clean_claims_flagged": 1,
        "per_type": {"date_conflict": {"caught": 5, "missed": 2, "false_alarms": 3}},
        "flags": {"dev-001": "no flags", "dev-002": "x"},
    }
    run.result_path("dev", "A", 1).write_text(json.dumps(data), encoding="utf-8")
    data["flags"] = data["flags"] | {"dev-002": "y"}
    run.result_path("dev", "A", 2).write_text(json.dumps(data), encoding="utf-8")
    report.README.write_text(f"top\n{report.START}\nold\n{report.END}\nend\n")

    report.main()
    text = report.README.read_text(encoding="utf-8")
    assert "| A: one prompt | 5 of 7 | 3 | 1 of 6 |" in text
    assert "same flags on 1 of 2 claims" in text
    assert "not complete yet" in text
    assert text.startswith("top\n") and text.endswith("\nend\n") and "old" not in text
