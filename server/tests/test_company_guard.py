"""Plan 0015 Phase A (ADR-0034) — the company-GSTIN guard. No database."""
from __future__ import annotations

import pytest

from app.domain.config import company_config_from_fields, use_company
from app.services.extraction import recompute
from shared.models import Invoice, LineItem

NARSINGH = "21AAAHN9743B1ZL"          # the seller on the client's sample
YB = "21AAACY2140C1Z5"                # its buyer
OTHER = "29AAAHN9743B1Z5"             # a valid GSTIN that is on neither side
CODE = "COMPANY_NOT_ON_INVOICE"


def test_a_reading_stored_before_the_fields_loads_unchanged():
    old = Invoice(source_file="old.pdf", direction="purchase",
                  party_gstin="21AAAHN9743B1ZL").model_dump()
    del old["printed_gstins"], old["direction_source"]
    inv = Invoice.model_validate(old)
    assert (inv.printed_gstins, inv.direction_source) == ([], "gstin")
    assert inv.model_dump() == {**old, "printed_gstins": [],
                                "direction_source": "gstin"}


def _invoice(**over) -> Invoice:
    return Invoice(**{
        "direction": "unknown", "party_name": "Narsingh Prasad",
        "party_gstin": NARSINGH, "party_state_code": "21",
        "invoice_number": "S-1", "invoice_date": "2026-04-10",
        "printed_gstins": [NARSINGH, YB],
        "items": [LineItem(description="Rod", quantity=1, unit="Nos",
                           rate=100.0, taxable_value=100.0, gst_rate=18.0)],
        **over})


def _classify(inv: Invoice, company: str = OTHER) -> Invoice:
    with use_company(company_config_from_fields(
            name="Co", gstin=company, state_code=company[:2])):
        return recompute(inv)


def _guard(inv: Invoice):
    return [e for e in inv.exceptions if e.code == CODE]


@pytest.mark.parametrize("direction, source", [
    ("unknown", "gstin"), ("purchase", "gstin"), ("purchase", "fallback")])
def test_a_company_gstin_that_is_not_printed_stops_the_invoice(direction,
                                                               source):
    inv = _classify(_invoice(direction=direction, direction_source=source))
    [error] = _guard(inv)
    assert (error.severity, inv.direction, inv.journal) == (
        "error", "unknown", [])
    assert OTHER in error.message and f"{NARSINGH}, {YB}" in error.message


@pytest.mark.parametrize("direction, ledger", [
    ("purchase", "Purchase GST 18%"), ("sale", "Sales GST 18%")])
def test_a_reviewers_choice_is_a_warning_and_is_booked(direction, ledger):
    inv = _classify(_invoice(direction=direction, direction_source="reviewer"))
    [warning] = _guard(inv)
    assert (warning.severity, inv.direction) == ("warning", direction)
    assert f"booked as {direction}" in warning.message
    assert ledger in [line.ledger for line in inv.journal]
    assert [e.code for e in _guard(_classify(inv))] == [CODE]   # survives


@pytest.mark.parametrize("over, company", [
    ({"source": "gstr2a"}, OTHER),
    ({"printed_gstins": []}, OTHER),     # no GSTIN printed, or an old reading
    ({}, NARSINGH),
    ({}, YB),
])
def test_no_guard(over, company):
    inv = _classify(_invoice(direction="purchase", **over), company)
    assert _guard(inv) == [] and inv.direction == "purchase"
