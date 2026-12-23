"""Basic masking of patient name, ID and phone before any LLM call.

This is NOT full de-identification. It relies on labels such as "Patient Name:"
and does not catch addresses, relatives' names or unlabelled names.
"""

import re

NAME, ID, PHONE = "[PATIENT_NAME]", "[PATIENT_ID]", "[PHONE]"

_NAME_LABEL = r"(?:patient(?:'s)?\s+name|name\s+of\s+(?:the\s+)?patient|patient|name)"
_ID_LABEL = r"(?:patient\s+id|uhid|mrn|ip\s+no|registration\s+no)\.?"
# Labels that may follow a name on the same row. If none does, the rest of the
# row is masked: hiding too much is safer than leaking a surname.
_NEXT_LABEL = (
    r"(?:bill|invoice|patient|uhid|mrn|ip\s+no|registration|phone|mobile|contact|"
    r"age|sex|gender|admi|discharg|date|operated)[^:\n]{0,25}:"
)
_NAME = re.compile(
    rf"\b{_NAME_LABEL}[ \t]*:[ \t]*(?P<value>\S[^\n]*?)(?=[ \t]+{_NEXT_LABEL}|[ \t]*$)",
    re.IGNORECASE | re.MULTILINE,
)
_ID = re.compile(rf"\b{_ID_LABEL}[ \t]*:[ \t]*(?P<value>[^\s,;]+)", re.IGNORECASE)
_PHONE = re.compile(r"(?<![\d,.])(?:\+?91[ -]?|0)?\d{5}[ -]?\d{5}(?![\d,.]\d|\d)")


def _hide_everywhere(text: str, value: str, mask: str) -> str:
    return re.sub(rf"(?<!\w){re.escape(value)}(?!\w)", mask, text, flags=re.IGNORECASE)


def mask(text: str) -> str:
    """Mask labelled values, then every other place the same value appears."""
    names = [m["value"].strip() for m in _NAME.finditer(text)]
    ids = [m["value"] for m in _ID.finditer(text)]
    for value in ids:
        text = _hide_everywhere(text, value, ID)
    for name in names:
        text = _hide_everywhere(text, name, NAME)
        surname = name.split()[-1]
        if len(surname) >= 3:
            text = _hide_everywhere(text, surname, NAME)
    return _PHONE.sub(PHONE, text)
