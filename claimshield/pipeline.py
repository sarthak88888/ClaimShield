"""Runs every check on one claim. It reports flags; it never approves or rejects."""

from pathlib import Path

from pydantic import BaseModel

from claimshield.exclusions import check_exclusions
from claimshield.extract import ClaimDocuments, ClaimInput, extract_claim
from claimshield.pdf_text import read_pdf
from claimshield.policy import POLICY_PATH, interpret_policy
from claimshield.reviewer import review
from claimshield.rules import run_rules
from claimshield.schemas import DocumentType, Flag, Policy
from claimshield.verify import verify_flag

POLICY_PDF = POLICY_PATH.with_suffix(".pdf")


class ClaimReport(BaseModel):
    claim_id: str
    documents: ClaimDocuments
    policy: Policy
    flags: list[Flag]
    hidden_text: dict[DocumentType, list[str]] = {}


def analyse(
    claim: ClaimInput,
    policy_pdf: Path | bytes = POLICY_PDF,
    with_reviewer: bool = True,
) -> ClaimReport:
    """Any LLM failure raises LLMError: a half-checked claim must not look clean."""
    policy_text, policy_hidden = read_pdf(policy_pdf)
    hidden = dict(claim.hidden_text)
    if policy_hidden:
        hidden[DocumentType.POLICY] = policy_hidden
    policy = interpret_policy(policy_text)
    documents = extract_claim(claim)
    flags = [
        *run_rules(
            documents.bill,
            documents.discharge_summary,
            policy,
            claim.documents_received,
        ),
        *check_exclusions(documents.bill, policy),
    ]
    if with_reviewer:
        flags += review(claim, policy_text, flags)
    texts = {**claim.texts, DocumentType.POLICY: policy_text}
    return ClaimReport(
        claim_id=claim.claim_id,
        documents=documents,
        policy=policy,
        flags=[verify_flag(flag, texts) for flag in flags],
        hidden_text=hidden,
    )
