"""Exports a checked claim as a draft FHIR R4 Bundle.

It is plain FHIR R4. It has not been validated against the NHCX profiles, and nothing is
sent anywhere. Values are copied as printed, even where a flag says they are wrong, and
a value that does not appear in its own quote is left out. The patient's details stay
out too, because they are masked before extraction. The hospital must add them.
"""

import uuid
from datetime import date
from decimal import Decimal

from claimshield.pipeline import ClaimReport
from claimshield.schemas import DocumentType, SourcedDate
from claimshield.verify import trusted

_TERMINOLOGY = "http://terminology.hl7.org/CodeSystem/"
_NAMESPACE = uuid.UUID("6f1c7a52-2c0e-4c57-9d0f-3b1f5a7e9c11")


def _code(system: str, code: str) -> dict:
    return {"coding": [{"system": _TERMINOLOGY + system, "code": code}]}


def _rupees(value: Decimal | None) -> dict | None:
    return None if value is None else {"value": float(value), "currency": "INR"}


def _day(field: SourcedDate | None) -> str | None:
    value = trusted(field.value, field.quote) if field else None
    return value.isoformat() if value else None


def _filled(resource: dict) -> dict:
    """FHIR does not allow empty values, so leave those keys out."""
    return {key: value for key, value in resource.items() if value not in (None, [], {})}


def to_bundle(
    report: ClaimReport, documents_received: list[DocumentType], created: date
) -> dict:
    bill = report.documents.bill
    summary = report.documents.discharge_summary

    def url(kind: str) -> str:
        return f"urn:uuid:{uuid.uuid5(_NAMESPACE, f'{report.claim_id}/{kind}')}"

    def link(kind: str) -> dict:
        return {"reference": url(kind)}

    items = []
    for line in bill.lines:
        quantity = trusted(line.quantity, line.quote)
        day = trusted(line.service_date, line.quote)
        items.append(
            _filled(
                {
                    "sequence": line.line_no,
                    "productOrService": {"text": line.description},
                    "servicedDate": day.isoformat() if day else None,
                    "quantity": None if quantity is None else {"value": float(quantity)},
                    "unitPrice": _rupees(trusted(line.unit_price, line.quote)),
                    "net": _rupees(trusted(line.amount, line.quote)),
                }
            )
        )

    claim = _filled(
        {
            "resourceType": "Claim",
            "identifier": [{"value": bill.bill_no}] if bill.bill_no else None,
            "status": "draft",
            "type": _code("claim-type", "institutional"),
            "use": "claim",
            "patient": link("patient"),
            "billablePeriod": _filled(
                {"start": _day(bill.admission_date), "end": _day(bill.discharge_date)}
            ),
            "created": created.isoformat(),
            "provider": link("hospital"),
            "priority": _code("processpriority", "normal"),
            "supportingInfo": [
                {
                    "sequence": number,
                    "category": _code("claiminformationcategory", "info"),
                    "valueString": f"Received: {document.value.replace('_', ' ')}",
                }
                for number, document in enumerate(documents_received, start=1)
            ],
            "diagnosis": summary.diagnosis
            and [
                {
                    "sequence": 1,
                    "diagnosisCodeableConcept": {"text": summary.diagnosis},
                }
            ],
            "procedure": summary.procedure
            and [
                _filled(
                    {
                        "sequence": 1,
                        "date": _day(summary.procedure_date),
                        "procedureCodeableConcept": {"text": summary.procedure},
                    }
                )
            ],
            "insurance": [{"sequence": 1, "focal": True, "coverage": link("coverage")}],
            "item": items,
            "total": _rupees(
                trusted(bill.total.value, bill.total.quote) if bill.total else None
            ),
        }
    )
    policy_no = report.policy.policy_no
    resources = {
        "patient": {"resourceType": "Patient"},
        "hospital": {"resourceType": "Organization", "name": "Hospital (to be added)"},
        "insurer": {"resourceType": "Organization", "name": "Insurer (to be added)"},
        "coverage": _filled(
            {
                "resourceType": "Coverage",
                "identifier": [{"value": policy_no}] if policy_no else None,
                "status": "active",
                "beneficiary": link("patient"),
                "payor": [link("insurer")],
            }
        ),
        "claim": claim,
    }
    return {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": [
            {"fullUrl": url(kind), "resource": resource}
            for kind, resource in resources.items()
        ],
    }
