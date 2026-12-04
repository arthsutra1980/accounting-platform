"""Plan 0015 A2 / A3 (ADR-0034) — the readers decide a direction only from the
company's own GSTIN. No network, no database."""
from __future__ import annotations

import pytest

from app.domain.config import company_config_from_fields, use_company
from reading.parser import parse_invoice

NARSINGH = "21AAAHN9743B1ZL"          # the seller on the client's sample
YB = "21AAACY2140C1Z5"                # its buyer
OTHER = "29AAACX1234C1Z5"             # a company that is on neither side

PAGE = f"""TAX INVOICE
Narsingh Prasad Bishnu Prasad
Main Road, Jharsuguda
GSTIN/UIN: {NARSINGH}
Invoice No: S-1
Dated: 10-Apr-2026
Buyer (Bill to)
Y B Construction
GSTIN/UIN: {YB}
Total 2,690.00"""


def _parse(company: str, page: str = PAGE):
    with use_company(company_config_from_fields(gstin=company)):
        return parse_invoice(page, page, "sales 1.pdf", "google-vision")


@pytest.mark.parametrize("company, direction, party", [
    (NARSINGH, "sale", YB),
    (YB, "purchase", NARSINGH),
    (OTHER, "unknown", NARSINGH),
])
def test_parser_direction_follows_the_company_gstin(company, direction, party):
    inv = _parse(company)
    assert (inv.direction, inv.party_gstin) == (direction, party)
    assert inv.printed_gstins == [NARSINGH, YB]
    assert inv.direction_source == "gstin"


def test_parser_still_names_the_seller_when_neither_side_is_ours():
    assert _parse(OTHER).party_name == "Narsingh Prasad Bishnu Prasad"


def test_parser_with_no_gstin_is_unknown_as_before():
    inv = _parse(OTHER, "CASH MEMO\nSome Shop\nTotal 118.00")
    assert (inv.direction, inv.printed_gstins, inv.party_gstin) == (
        "unknown", [], "")
