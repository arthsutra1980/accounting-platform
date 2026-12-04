"""Plan 0015 Phase A (ADR-0034) — the company-GSTIN guard. No database."""
from __future__ import annotations

from shared.models import Invoice


def test_a_reading_stored_before_the_fields_loads_unchanged():
    old = Invoice(source_file="old.pdf", direction="purchase",
                  party_gstin="21AAAHN9743B1ZL").model_dump()
    del old["printed_gstins"], old["direction_source"]
    inv = Invoice.model_validate(old)
    assert (inv.printed_gstins, inv.direction_source) == ([], "gstin")
    assert inv.model_dump() == {**old, "printed_gstins": [],
                                "direction_source": "gstin"}
