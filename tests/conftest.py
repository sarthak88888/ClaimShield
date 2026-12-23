import json

import pytest

from bench.generate import DEV_DIR
from claimshield import exclusions, extract, policy, reviewer
from claimshield.exclusions import ExclusionFindings
from claimshield.extract import ClaimDocuments
from claimshield.policy import load_reference_policy
from claimshield.reviewer import LocatedFindings


@pytest.fixture
def stub_llm(monkeypatch):
    """Answers as a perfect LLM for one committed dev claim: stub_llm("dev-001")."""

    def use(claim_id):
        path = DEV_DIR / "truth" / f"{claim_id}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        excluded = [
            {
                "line_no": int(error["target"].split(".")[-1]),
                "clause_no": "6.3",
                "reason": "Not payable.",
            }
            for error in data["label"]["errors"]
            if error["error_type"] == "excluded_item"
        ]
        answers = {
            policy: load_reference_policy(),
            extract: ClaimDocuments(
                bill=data["bill"], discharge_summary=data["discharge_summary"]
            ),
            exclusions: ExclusionFindings(findings=excluded),
            reviewer: LocatedFindings(findings=[]),
        }
        for module, result in answers.items():
            monkeypatch.setattr(module, "generate", lambda p, s, result=result: result)

    return use
