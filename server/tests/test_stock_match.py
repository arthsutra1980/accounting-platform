"""Plan 0012b BE2 — description key + inbox stock matcher (pure)."""
from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest

from app.domain import stock_match as sm
from app.domain.stock import StockInputError

P1, P2 = uuid.uuid4(), uuid.uuid4()


def line(desc="MS Angle 40x40", qty=10, unit="KGS", rate=5.0, amount=None,
         taxable=None, hsn="7216"):
    return NS(description=desc, quantity=qty, unit=unit, rate=rate,
              amount=amount, taxable_value=taxable, hsn_sac=hsn)


def item(name, unit="KGS"):
    return sm.ItemRef(uuid.uuid4(), name, unit)


def mp(desc, target, party=None):
    return sm.MappingRef(uuid.uuid4(), sm.description_key(desc),
                         target.id if target else None, party)


def ix(items=(), maps=()):
    return sm.StockIndex.build(items, maps)


# --- key -----------------------------------------------------------------------
@pytest.mark.parametrize("raw", [
    "MS ANGLE 40X40", "M.S. Angle 40 x 40", "ms angle 40*40",
    "MS Angle 40×40 ", "  ms   angle\t40 X 40\n", "ＭＳ Ａｎｇｌｅ ４０ｘ４０",
    "MS​ Angle‮ 40x40‏", "MS-Angle, 40x40"])
def test_real_ocr_variants_collide(raw):
    assert sm.description_key(raw) == "ms angle 40x40"


def test_key_edges():
    assert sm.description_key("   ​ ") == ""
    assert sm.description_key(None) == "" and sm.description_key(5) == ""
    assert sm.description_key("2x3x4 box") == "2x3x4 box"      # chained joins
    assert sm.description_key("x ray") == "x ray"              # lone x, no digits
    assert sm.description_key("Angle 1.5") != sm.description_key("Angle 15")
    assert sm.description_key("Pvt. Ltd.") == "pvt ltd"
    assert sm.description_key("स्टील पाइप") == "स्टील पाइप"     # marks kept
    long = sm.description_key("a" * 200)
    assert long == "a" * 120
    assert sm.description_key("ab " * 100).endswith("b")        # no trailing space
    # bounded: only the first 500 chars are examined
    assert sm.description_key("a" * 600) == "a" * 120


def test_raw_guard():
    sm.check_raw_description("x" * 500)
    for bad in ("x" * 501, None, 3):
        with pytest.raises(StockInputError):
            sm.check_raw_description(bad)


# --- lookup order ----------------------------------------------------------------
def test_party_mapping_beats_company_beats_name():
    a, b, c = item("MS Angle 40x40"), item("Angle B"), item("Angle C")
    ind = ix([a, b, c], [mp("ms angle 40x40", b),            # company → B
                         mp("ms angle 40x40", c, P1)])       # P1 → C
    r1 = sm.classify_line(line(), P1, ind)
    assert (r1.status, r1.via, r1.item.id) == (sm.MATCHED, "mapping_party", c.id)
    r2 = sm.classify_line(line(), P2, ind)                   # other party
    assert (r2.via, r2.item.id) == ("mapping", b.id)
    r3 = sm.classify_line(line(), None, ind)                 # unknown party
    assert (r3.via, r3.item.id) == ("mapping", b.id)
    r4 = sm.classify_line(line("MS Angle 40x40"), P1, ix([a]))   # name only
    assert (r4.via, r4.item.id, r4.mapping) == ("name", a.id, None)


def test_not_stock_mapping_beats_name_and_party_scopes():
    a = item("MS Angle 40x40")
    ind = ix([a], [mp("MS Angle 40x40", None)])
    r = sm.classify_line(line(), None, ind)
    assert (r.status, r.via, r.item) == (sm.NOT_STOCK, "mapping", None)
    both = ix([a], [mp("ms angle 40x40", a), mp("ms angle 40x40", None, P1)])
    assert sm.classify_line(line(), P1, both).status == sm.NOT_STOCK
    assert sm.classify_line(line(), P2, both).status == sm.MATCHED
    # party-scoped not-stock only for that party
    scoped = ix([], [mp("Service charges", None, P1)])
    sc = line("Service charges", hsn="")
    assert sm.classify_line(sc, P1, scoped).via == "mapping_party"
    assert sm.classify_line(sc, P2, scoped).status == sm.NEEDS_ITEM


def test_two_items_same_key_no_name_match():
    ind = ix([item("MS Angle 40x40"), item("M.S. angle 40 x 40")])
    r = sm.classify_line(line(), None, ind)
    assert (r.status, r.via) == (sm.NEEDS_ITEM, None)


def test_sac_then_needs_item_and_empty_key():
    r = sm.classify_line(line("Freight", hsn="9965"), None, ix())
    assert (r.status, r.via) == (sm.NOT_STOCK, "sac")
    r = sm.classify_line(line("Bolts", hsn="7318"), None, ix())
    assert (r.status, r.via, r.message) == (sm.NEEDS_ITEM, None, sm.MSG_NEEDS_ITEM)
    r = sm.classify_line(line("  ", hsn="9965"), None, ix())
    assert (r.status, r.message) == (sm.NEEDS_ITEM, "This line has no description")
    # a name match beats SAC
    w = item("Freight")
    assert sm.classify_line(line("Freight", hsn="9965"), None, ix([w])).via == "name"


def test_disabled():
    r = sm.classify_line(line(), None, ix([item("MS Angle 40x40")]),
                         stock_enabled=False)
    assert (r.status, r.via) == (sm.NOT_STOCK, "disabled") and not r.blocking


def test_mapping_to_missing_item_falls_through():
    ghost = item("Ghost")
    r = sm.classify_line(line(), None, ix([], [mp("ms angle 40x40", ghost)]))
    assert r.status == sm.NEEDS_ITEM


# --- unit / qty / value ------------------------------------------------------------
def test_unit_check():
    a = item("MS Angle 40x40", "NOS")
    ind = ix([a])
    r = sm.classify_line(line(unit="KGS"), None, ind)
    assert r.status == sm.NEEDS_UNIT and r.item.id == a.id
    assert r.message == ("Invoice says KGS; the item is in NOS — fix the unit "
                         "on the line or choose another item")
    assert sm.classify_line(line(unit="Nos."), None, ind).status == sm.MATCHED
    assert sm.classify_line(line(unit="pcs"), None, ind).status == sm.NEEDS_UNIT
    for unknown in ("", None, "bundle", "tonnes"):          # unknown → no check
        assert sm.classify_line(line(unit=unknown), None, ind).status == sm.MATCHED


@pytest.mark.parametrize("text,uqc", [
    ("nos", "NOS"), ("No", "NOS"), ("number", "NOS"), ("Pcs.", "PCS"),
    ("piece", "PCS"), ("pieces", "PCS"), ("KG", "KGS"), ("gm", "GMS"),
    ("g", "GMS"), ("Ltr", "LTR"), ("litre", "LTR"), ("ml", "MLT"),
    ("mtr", "MTR"), ("m", "MTR"), ("metre", "MTR"), ("box", "BOX"),
    ("set", "SET"), ("doz", "DOZ"), ("dozen", "DOZ"), ("prs", "PRS"),
    ("pair", "PRS"), ("quintal", None), ("", None)])
def test_uqc_map(text, uqc):
    assert sm.uqc_for(text) == uqc


def test_qty_rounding_and_missing():
    a = item("MS Angle 40x40")
    ind = ix([a])
    assert sm.line_qty(line(qty=1.0005)) == Decimal("1.001")
    assert sm.line_qty(line(qty=0.0004)) == Decimal("0.000")
    assert sm.classify_line(line(qty=0.0004), None, ind).status == sm.NEEDS_QTY
    for q in (None, 0, -2):
        assert sm.classify_line(line(qty=q), None, ind).status == sm.NEEDS_QTY
    assert sm.classify_line(line(qty=1.0005), None, ind).status == sm.MATCHED
    assert sm.classify_line(line(qty=0.0005), None, ind).status == sm.MATCHED  # → 0.001


def test_value_fallbacks():
    assert sm.line_value(line(taxable=100.5, amount=99, rate=1)) == Decimal("100.50")
    assert sm.line_value(line(amount=99.994, rate=1)) == Decimal("99.99")
    assert sm.line_value(line(qty=3, rate=2.505)) == Decimal("7.52")   # HALF_UP
    assert sm.line_value(line(amount=0)) == Decimal("0.00")             # free goods
    assert sm.line_value(line(rate=None)) is None
    assert sm.line_value(line(qty=None, rate=5)) is None
    a = item("MS Angle 40x40")
    r = sm.classify_line(line(rate=None), None, ix([a]))
    assert (r.status, r.message) == (sm.NEEDS_QTY, "Enter the line amount")
    assert sm.classify_line(line(rate=None, amount=0), None,
                            ix([a])).status == sm.MATCHED
    # qty problem is reported before the value one; unit before both
    r = sm.classify_line(line(qty=None, rate=None, unit="NOS"), None, ix([a]))
    assert r.status == sm.NEEDS_UNIT and r.message.startswith("Invoice says NOS")
    r = sm.classify_line(line(qty=None, rate=None), None, ix([a]))
    assert r.message == "Enter the quantity"
