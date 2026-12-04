"""Plan 0015 A2 / A3 (ADR-0034) — the readers decide a direction only from the
company's own GSTIN. No network, no database."""
from __future__ import annotations

import pytest

from app.domain.config import company_config_from_fields, use_company
from reading import llm_extract, pipeline
from reading.ocr import Extraction, Page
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


# --- A3: the LLM reading and the layer merge --------------------------------
def _llm(seller=NARSINGH, buyer=YB, seller_name="Narsingh Prasad",
         buyer_name="Y B Construction"):
    return llm_extract.LLMInvoice(
        supplier=llm_extract.LLMParty(name=seller_name, gstin=seller),
        buyer=llm_extract.LLMParty(name=buyer_name, gstin=buyer))


def _apply(company: str, read, page: str = PAGE):
    with use_company(company_config_from_fields(gstin=company)):
        inv = parse_invoice(page, page, "sales 1.pdf", "google-vision")
        pipeline.apply_llm_reading(inv, read)
    return inv


@pytest.mark.parametrize("company, direction, party", [
    (NARSINGH, "sale", YB),
    (YB, "purchase", NARSINGH),
    (OTHER, "unknown", NARSINGH),
])
def test_llm_direction_follows_the_company_gstin(company, direction, party):
    inv = _apply(company, _llm())
    assert (inv.direction, inv.party_gstin) == (direction, party)
    assert inv.printed_gstins == [NARSINGH, YB]
    assert inv.direction_source == "gstin"


def test_no_gstin_anywhere_keeps_the_purchase_fallback_and_says_so():
    inv = _apply(OTHER, _llm("", "", "Some Shop", ""), "CASH MEMO\nTotal 118.00")
    assert (inv.direction, inv.direction_source, inv.printed_gstins) == (
        "purchase", "fallback", [])
    assert inv.party_name == "Some Shop"


def test_llm_reads_both_gstins_where_the_parser_read_one():
    only_seller = f"TAX INVOICE\nNarsingh Prasad\nGSTIN: {NARSINGH}\n"
    inv = _apply(YB, _llm(), only_seller)
    assert (inv.direction, inv.party_gstin) == ("purchase", NARSINGH)
    assert inv.printed_gstins == [NARSINGH, YB]
    inv = _apply(OTHER, _llm(), only_seller)
    assert (inv.direction, inv.printed_gstins) == ("unknown", [NARSINGH, YB])


def test_a_gstin_only_the_parser_read_still_rules_out_the_fallback():
    inv = _apply(OTHER, _llm("", ""))
    assert (inv.direction, inv.direction_source) == ("unknown", "gstin")


@pytest.mark.parametrize("company, direction, party", [
    (NARSINGH, "sale", YB), (YB, "purchase", NARSINGH)])
def test_a_company_gstin_the_llm_missed_keeps_the_parsers_decision(
        company, direction, party):
    missed = _llm(*("" if g == company else g for g in (NARSINGH, YB)))
    inv = _apply(company, missed)
    assert (inv.direction, inv.party_gstin) == (direction, party)
    assert inv.party_name == ("Y B Construction" if direction == "sale"
                              else "Narsingh Prasad")


def _read(monkeypatch, company: str, ocr_page: str, layer_page: str):
    class _NoLLM:
        def read_invoice(self, images, rows):
            return None

        def expected(self):
            return False

    monkeypatch.setattr(pipeline, "extract_text", lambda data, name: Extraction(
        [Page(ocr_page, ocr_page, layer_rows=layer_page,
              layer_plain=layer_page)], "google-vision"))
    with use_company(company_config_from_fields(gstin=company)):
        return pipeline.read_file(b"x", "sales 1.pdf", reader=_NoLLM())[0]


def test_the_layer_merge_never_guesses_a_purchase(monkeypatch):
    inv = _read(monkeypatch, OTHER, PAGE, PAGE)
    assert (inv.direction, inv.printed_gstins) == ("unknown", [NARSINGH, YB])


def test_the_text_layer_can_supply_the_company_gstin_ocr_missed(monkeypatch):
    garbled = PAGE.replace(NARSINGH, "21AAAHN9743B1Z")        # one char lost
    inv = _read(monkeypatch, NARSINGH, garbled, PAGE)
    assert (inv.direction, inv.party_gstin) == ("sale", YB)
    assert inv.party_name == "Y B Construction"
    assert inv.printed_gstins == [YB, NARSINGH]
