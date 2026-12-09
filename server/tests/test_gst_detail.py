"""Plan 0018 A2 — pure GST detail domain (no DB)."""
from decimal import Decimal as D

import pytest

from app.domain import gst_detail as g
from app.domain import manual_entry as me
from app.domain import stock as sd


def test_normalise_invoice_no():
    assert g.normalise_invoice_no(" at/001-a.b ") == "AT001AB"
    assert g.normalise_invoice_no(None) == ""
    assert g.normalise_invoice_no("a b-c/d.e") == "ABCDE"


def test_place_of_supply():
    assert g.place_of_supply("purchase", "21", "29") == "21"
    assert g.place_of_supply("sales", "21", "29") == "29"
    assert g.place_of_supply("sales", "21", "") == "21"      # no customer state
    assert g.place_of_supply("sales", "21", "29", "intra") == "21"
    assert g.place_of_supply("sales", "21", "29", "inter") == "29"
    assert g.place_of_supply("sales", "21", "", "inter") is None
    assert g.place_of_supply("sales", "", "") is None


def test_uqc_mapping():
    assert g.uqc_for_unit("kgs") == "KGS"
    assert g.uqc_for_unit("KG") == "KGS"       # alias
    assert g.uqc_for_unit("Weird") == "OTH"
    assert g.uqc_for_unit(None) == "OTH"


def test_nominal_rate():
    assert g.nominal_rate("Sales GST 18%") == D("18")
    assert g.nominal_rate("Purchase GST 0.25%") == D("0.25")
    assert g.nominal_rate("Purchase exempted") == D("0")
    assert g.nominal_rate("Cash") is None


def _calc(qty, rate, gst, intra):
    c = sd.item_line(D(qty), D(rate), D(gst), intra)
    return g.ItemTax("7208", "KGS", c.qty, c.gst_rate, c.taxable, c.cgst,
                     c.sgst, c.igst)


@pytest.mark.parametrize("intra", [True, False])
def test_item_lines_multi_rate_sum_to_heads(intra):
    its = [_calc("10", "749.995", "18", intra), _calc("3", "100.33", "18", intra),
           _calc("1", "55.55", "5", intra)]
    lines = g.build_gst_lines(items=its)
    assert [x.gst_rate for x in lines] == [D("5"), D("18")]
    assert [x.line_no for x in lines] == [1, 2]
    tot = sd.item_totals([sd.item_line(D(q), D(r), D(t), intra)
                          for q, r, t in (("10", "749.995", "18"),
                                          ("3", "100.33", "18"),
                                          ("1", "55.55", "5"))])
    assert g.lines_balance(lines, tot["cgst"], tot["sgst"], tot["igst"])
    assert sum(x.taxable_value for x in lines) == tot["taxable"]   # no round-off
    eighteen = lines[1]
    assert eighteen.qty == D("13") and eighteen.uqc == "KGS"
    if intra:
        assert eighteen.igst == 0 and eighteen.cgst == eighteen.sgst
    else:
        assert eighteen.cgst == 0 and eighteen.sgst == 0


def test_same_rate_different_hsn_split_and_mixed_uqc_dropped():
    a = g.ItemTax("1001", "KGS", D("1"), D("5"), D("100"), D("2.50"), D("2.50"))
    b = g.ItemTax("1002", "NOS", D("2"), D("5"), D("100"), D("2.50"), D("2.50"))
    c = g.ItemTax("1002", "KGS", D("2"), D("5"), D("100"), D("2.50"), D("2.50"))
    lines = g.build_gst_lines(items=[a, b, c])
    assert [x.hsn_sac for x in lines] == ["1001", "1002"]
    assert lines[1].qty is None and lines[1].uqc is None      # NOS + KGS
    assert lines[0].qty == D("1")


def test_money_only_line():
    t = me.compute_tax(D("7499.95"), D("18"), me.SPLIT_CGST_SGST)
    (ln,) = g.build_gst_lines(taxable=D("7499.95"), gst_rate=D("18"),
                              cgst=t["cgst"], sgst=t["sgst"], igst=t["igst"])
    assert (ln.hsn_sac, ln.qty, ln.uqc) == (None, None, None)
    assert ln.taxable_value == D("7499.95") and ln.cgst == D("675.00")
    assert g.lines_balance([ln], t["cgst"], t["sgst"], t["igst"])


def test_derive_money_only_exact():
    t = me.compute_tax(D("7499.95"), D("18"), me.SPLIT_IGST)
    d = g.derive_gst_lines(taxable_by_rate={D("18"): D("7499.95")},
                           cgst=D("0"), sgst=D("0"), igst=t["igst"])
    assert d.complete and len(d.lines) == 1 and d.lines[0].igst == t["igst"]


def test_derive_items_with_remainder_line():
    it = g.DerivedItem("7208", "KGS", D("2"), D("18"), D("100.00"))
    d = g.derive_gst_lines(taxable_by_rate={D("18"): D("150.00")},
                           cgst=D("13.50"), sgst=D("13.50"), igst=D("0"),
                           items=[it])
    assert d.complete
    assert [(x.hsn_sac, x.taxable_value) for x in d.lines] == [
        ("7208", D("100.00")), (None, D("50.00"))]
    assert g.lines_balance(d.lines, D("13.50"), D("13.50"), D("0"))


def test_derive_pushes_paisa_difference_and_refuses_big_gap():
    # printed-invoice rounding: heads 0.01 above the recomputed tax
    d = g.derive_gst_lines(taxable_by_rate={D("18"): D("100.03")},
                           cgst=D("9.01"), sgst=D("9.01"), igst=D("0"))
    assert d.complete and d.lines[0].cgst == D("9.01")
    bad = g.derive_gst_lines(taxable_by_rate={D("18"): D("100.00")},
                             cgst=D("5.00"), sgst=D("5.00"), igst=D("0"))
    assert not bad.complete and bad.lines == []


def test_derive_refusals():
    assert not g.derive_gst_lines(taxable_by_rate={}, cgst=D("0"), sgst=D("0"),
                                  igst=D("0")).complete
    assert not g.derive_gst_lines(taxable_by_rate={D("18"): D("100")},
                                  cgst=D("9"), sgst=D("9"), igst=D("1")).complete
    over = g.DerivedItem(None, None, D("1"), D("18"), D("500"))
    assert not g.derive_gst_lines(taxable_by_rate={D("18"): D("100")},
                                  cgst=D("9"), sgst=D("9"), igst=D("0"),
                                  items=[over]).complete
    stray = g.DerivedItem(None, None, D("1"), D("5"), D("50"))
    assert not g.derive_gst_lines(taxable_by_rate={D("18"): D("100")},
                                  cgst=D("9"), sgst=D("9"), igst=D("0"),
                                  items=[stray]).complete


def test_detail_status():
    f = dict(kind="purchase", has_lines=True, place="21",
             party_registered=True, invoice_no="A1", invoice_date="2026-04-01")
    assert g.detail_status(**f) == "complete"
    assert g.detail_status(**{**f, "invoice_no": None}) == "incomplete"
    assert g.detail_status(**{**f, "party_registered": False,
                              "invoice_no": None}) == "complete"
    assert g.detail_status(**{**f, "place": None}) == "incomplete"
    assert g.detail_status(**{**f, "has_lines": False}) == "incomplete"
    assert g.detail_status(**{**f, "kind": "sales", "invoice_no": None}) == "complete"
