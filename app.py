"""ClaimShield demo.   streamlit run app.py"""

import json
from datetime import date
from pathlib import Path

import streamlit as st

from claimshield.extract import load_claim, make_claim
from claimshield.fhir import to_bundle
from claimshield.llm_client import LLMError, has_key
from claimshield.pdf_text import NoTextError, UnreadablePdfError
from claimshield.pdf_view import page_images
from claimshield.pipeline import POLICY_PDF, ClaimReport, analyse
from claimshield.schemas import DocumentType, ErrorType, Flag, FlagSource, Policy

CLAIMS_DIR = Path(__file__).parent / "data/dev/claims"
# dev-008 with hidden text added to the bill. See bench/tampered_demo.py.
TAMPERED, TAMPERED_DIR = "tampered-008", Path(__file__).parent / "data/tampered_demo"
# Checked in advance, so these run from the cache without a key or a network.
DEMO_CLAIMS = ["dev-022", "dev-001", "dev-004", "dev-008", "dev-003"]
ALWAYS_SENT = [DocumentType.BILL, DocumentType.DISCHARGE_SUMMARY, DocumentType.POLICY]

# One fixed order, so the order of the clicks never causes a new LLM call.
EXTRA_DOCUMENTS = [
    DocumentType.OPERATION_NOTES,
    DocumentType.HISTOPATHOLOGY_REPORT,
    DocumentType.LAB_REPORT,
    DocumentType.PHARMACY_INVOICE,
    DocumentType.IMAGING_REPORT,
]

TITLES = {
    ErrorType.AMOUNT_MISMATCH: "Amount mismatch",
    ErrorType.DATE_CONFLICT: "Date conflict",
    ErrorType.ROOM_RENT_LIMIT: "Room rent above limit",
    ErrorType.MISSING_DOCUMENT: "Missing document",
    ErrorType.EXCLUDED_ITEM: "Excluded item",
    ErrorType.OTHER: "Other concern",
}
FOUND_BY = {
    FlagSource.RULE: "Deterministic rule",
    FlagSource.LLM_CLAUSE: "LLM reading of a policy clause",
    FlagSource.LLM_REVIEWER: "LLM insurer reviewer",
}
COLOURS = {"high": "green", "medium": "orange", "low": "red"}


def label(document: DocumentType) -> str:
    return document.value.replace("_", " ").capitalize()


def plain(text: str) -> str:
    """Document and LLM text is shown as text, never as formatting."""
    for character in "\\`*_{}[]<>()#+-!|~$:":
        text = text.replace(character, "\\" + character)
    return text


def choose_demo_claim():
    claim_id = st.sidebar.selectbox("Example claim", [*DEMO_CLAIMS, TAMPERED])
    folder = TAMPERED_DIR if claim_id == TAMPERED else CLAIMS_DIR / claim_id
    files = {
        DocumentType.BILL: (folder / "bill.pdf").read_bytes(),
        DocumentType.DISCHARGE_SUMMARY: (
            folder / "discharge_summary.pdf"
        ).read_bytes(),
        DocumentType.POLICY: POLICY_PDF.read_bytes(),
    }
    return claim_id, files, lambda: load_claim(folder)


def choose_upload():
    st.sidebar.warning("Synthetic documents only. Do not upload real patient data.")
    bill = st.sidebar.file_uploader("Bill", type="pdf")
    summary = st.sidebar.file_uploader("Discharge summary", type="pdf")
    policy = st.sidebar.file_uploader("Policy (blank = sample policy)", type="pdf")
    chosen = st.sidebar.multiselect(
        "Other documents in this claim",
        EXTRA_DOCUMENTS,
        format_func=label,
    )
    extra = [document for document in EXTRA_DOCUMENTS if document in chosen]
    if not bill or not summary:
        return None
    files = {
        DocumentType.BILL: bill.getvalue(),
        DocumentType.DISCHARGE_SUMMARY: summary.getvalue(),
        DocumentType.POLICY: policy.getvalue() if policy else POLICY_PDF.read_bytes(),
    }
    key = (bill.file_id, summary.file_id, policy and policy.file_id, tuple(extra))

    def load():
        return make_claim(
            "uploaded",
            files[DocumentType.BILL],
            files[DocumentType.DISCHARGE_SUMMARY],
            ALWAYS_SENT + extra,
        )

    return key, files, load


def run_checks(load, policy_pdf: bytes) -> tuple[ClaimReport, list] | None:
    try:
        with st.spinner("Reading the documents and running the checks..."):
            claim = load()
            return analyse(claim, policy_pdf), claim.documents_received
    except NoTextError:
        st.error("A PDF has no text in it. Scanned documents are not supported yet.")
    except UnreadablePdfError as exc:
        st.error(f"A file could not be opened: {exc}.")
    except LLMError as exc:
        st.error(
            "The check did not finish, so there is no result for this claim. "
            "This is not a clean result. Try again in a minute."
        )
        with st.expander("Technical details"):
            st.code(str(exc))
    return None


def clause_label(quote: str, policy: Policy) -> str:
    """The clause that this quote comes from. Empty if it is not in exactly one."""
    wanted = " ".join(quote.split()).lower()
    found = [
        clause.clause_no
        for clause in policy.clauses
        if wanted in " ".join(clause.text.split()).lower()
    ]
    return f", clause {found[0]}" if len(found) == 1 else ""


def show_flag(flag: Flag, number: int, run: int, policy: Policy) -> None:
    with st.container(border=True):
        st.markdown(f"**{number}. {TITLES[flag.error_type]}**")
        level = flag.confidence.value
        badges = f":{COLOURS[level]}-badge[{level.capitalize()} confidence]"
        if flag.needs_human_review:
            badges += " :red-badge[Needs human review]"
        st.markdown(badges)
        st.markdown(plain(flag.message))
        st.markdown(f"**Fix:** {plain(flag.fix_action)}")
        for item in flag.evidence:
            place = label(item.document)
            if item.document is DocumentType.POLICY:
                place += clause_label(item.quote, policy)
            status = "found in document" if item.verified else "NOT found in document"
            st.caption(f"{place} ({status})")
            st.code(item.quote, language=None, wrap_lines=True)
        if flag.documents_received is not None:
            received = ", ".join(label(d) for d in flag.documents_received)
            st.caption(f"Documents received: {received}")
        st.caption(f"Found by: {FOUND_BY[flag.source]}")
        st.segmented_control(
            "Your decision",
            ["Confirm", "Dismiss"],
            key=f"decision-{run}-{number}",
        )


def show_hidden_text(hidden: dict[DocumentType, list[str]]) -> None:
    for document, rows in hidden.items():
        st.error(
            f"**Hidden text found: {label(document)}.** This PDF contains text that a "
            "reader cannot see. It was not sent to the LLM. A person must check where "
            "this file came from."
        )
        st.code("\n".join(rows), language=None, wrap_lines=True)


def show_report(report: ClaimReport, received: list, files: dict, run: int) -> None:
    show_hidden_text(report.hidden_text)
    findings, documents = st.columns([5, 6], gap="large")
    with findings:
        # Uncertain flags come last, but they are never hidden.
        flags = sorted(report.flags, key=lambda flag: flag.needs_human_review)
        if flags:
            st.subheader(f"{len(flags)} possible problem{'s' * (len(flags) > 1)}")
        else:
            other = "other " if report.hidden_text else ""
            st.subheader(f"No {other}problems found by these checks")
            st.info("This is not an approval. A person still needs to review the claim.")
        for number, flag in enumerate(flags, start=1):
            show_flag(flag, number, run, report.policy)
        if flags:
            decided = sum(
                st.session_state.get(f"decision-{run}-{n}") is not None
                for n in range(1, len(flags) + 1)
            )
            st.caption(f"You have decided {decided} of {len(flags)} flags.")
        st.download_button(
            "Download report (JSON)",
            report.model_dump_json(indent=2, include={"claim_id", "flags", "hidden_text"}),
            file_name=f"{report.claim_id}_report.json",
            mime="application/json",
        )
        st.download_button(
            "Download draft claim (FHIR R4)",
            json.dumps(to_bundle(report, received, date.today()), indent=2),
            file_name=f"{report.claim_id}_fhir.json",
            mime="application/json",
        )
        st.caption(
            "Draft only: values are as printed, so fix any flagged problems first. "
            "Patient details are left out. Not validated against NHCX profiles."
        )
    with documents:
        st.subheader("Documents")
        st.caption("Highlighted rows are the evidence for the flags.")
        for tab, document in zip(
            st.tabs([label(d) for d in ALWAYS_SENT]), ALWAYS_SENT, strict=True
        ):
            quotes = [
                item.quote
                for flag in report.flags
                for item in flag.evidence
                if item.document is document
            ]
            with tab:
                for image in page_images(files[document], quotes):
                    st.image(image, width="stretch")


def main() -> None:
    st.set_page_config(page_title="ClaimShield", layout="wide")
    st.title("ClaimShield")
    st.markdown(
        "Checks a hospital insurance claim for problems before it is submitted. "
        "It never approves or rejects a claim. You decide."
    )
    modes = ["Example claims", "Upload PDFs"] if has_key() else ["Example claims"]
    mode = st.sidebar.radio("Claim", modes)
    if not has_key():
        st.sidebar.caption(
            "Demo mode: these claims use saved LLM answers. "
            "Run the app with your own API key to upload PDFs."
        )
    choice = choose_demo_claim() if mode == "Example claims" else choose_upload()
    st.sidebar.caption(
        "Patient name, ID and phone are masked before any text is sent to the LLM. "
        "This is basic masking, not full de-identification."
    )
    if choice is None:
        st.info("Upload a bill and a discharge summary to start.")
        return

    key, files, load = choice
    if st.sidebar.button("Check claim", type="primary", width="stretch"):
        st.session_state.pop("result", None)
        checked = run_checks(load, files[DocumentType.POLICY])
        if checked is None:
            return
        run = st.session_state.get("run", 0) + 1
        st.session_state["run"] = run  # new decision buttons for every run
        st.session_state["result"] = (key, checked, run)

    saved_key, checked, run = st.session_state.get("result", (None, None, 0))
    if checked is None or saved_key != key:
        st.info("Press **Check claim** to start.")
        return
    report, received = checked
    show_report(report, received, files, run)


if __name__ == "__main__":
    main()
