import pytest

from bench import render
from bench.generate import dev_claims, truth
from claimshield.pdf_text import extract_text
from claimshield.redact import mask


def test_labelled_values_are_masked_and_the_row_survives():
    text = (
        "Patient Name: Meera Testwala Bill No: SYN-20079\n"
        "Patient ID: PID-990025 Phone: +91 00000 73832"
    )
    assert mask(text) == (
        "Patient Name: [PATIENT_NAME] Bill No: SYN-20079\n"
        "Patient ID: [PATIENT_ID] Phone: [PHONE]"
    )


def test_later_mentions_are_masked_too():
    text = "Patient Name: Asha Rao\nUHID: A-77\nMs. RAO (A-77) recovered. Asha Rao left."
    result = mask(text)
    assert "rao" not in result.lower()
    assert "A-77" not in result


def test_unknown_next_label_masks_the_whole_row():
    result = mask("Patient Name: Asha Rao Ward: 3\nTotal: Rs. 500.00")
    assert "Rao" not in result
    assert result.endswith("Total: Rs. 500.00")


@pytest.mark.parametrize(
    "phone", ["+91 98765 43210", "9876543210", "09876543210", "98765-43210"]
)
def test_phone_formats(phone):
    assert mask(f"Call {phone} now") == "Call [PHONE] now"


@pytest.mark.parametrize(
    "text",
    ["Total: Rs. 1,23,45,678.00", "Bill No: SYN-20079", "04/12/2026", "Amount 1234567890.00"],
)
def test_other_numbers_are_left_alone(text):
    assert mask(text) == text


def test_no_identifier_survives_and_no_quote_is_damaged(tmp_path):
    for claim in dev_claims():
        data = truth(claim)
        for name, draw in (
            ("bill", render.draw_bill),
            ("discharge_summary", render.draw_summary),
        ):
            draw(tmp_path / "x.pdf", claim)
            text = mask(extract_text(tmp_path / "x.pdf"))
            for secret in [*claim["patient"]["name"].split(), claim["patient"]["id"]]:
                assert secret not in text
            assert claim["patient"]["phone"][-5:] not in text
            document = data[name]
            quotes = [line["quote"] for line in document.get("lines", [])]
            quotes += [v["quote"] for v in document.values() if isinstance(v, dict)]
            assert all(quote in text for quote in quotes)


@pytest.mark.parametrize("text", ["Patient Name:", "Patient Name:  \nTotal: 5", ""])
def test_blank_fields_do_not_crash(text):
    assert mask(text) == text
