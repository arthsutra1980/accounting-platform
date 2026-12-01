"""Plan 0011 BE3 — the shared, pure party/ledger/company field rules."""
from __future__ import annotations

import pytest

from app.domain import party_fields as pf

GSTIN = "29BBBBB0000B1ZP"     # valid checksum (Karnataka)


def test_normalise_gstin():
    assert pf.normalise_gstin("  29bbbbb 0000b1zp ") == GSTIN
    assert pf.normalise_gstin("29BBBBB0000B1ZP\t") == GSTIN
    assert pf.normalise_gstin(None) == "" and pf.normalise_gstin("   ") == ""


def test_check_gstin_and_state():
    assert pf.check_gstin(GSTIN) == GSTIN
    assert pf.gstin_state(GSTIN) == "29"
    with pytest.raises(pf.FieldError, match="^gstin: GSTIN checksum"):
        pf.check_gstin("29BBBBB0000B1ZQ")
    assert pf.check_state_code("27") == "27"
    for bad in ("7", "99", "ab", ""):
        with pytest.raises(pf.FieldError, match="not a valid 2-digit GST state"):
            pf.check_state_code(bad)
    assert pf.state_name("29") == "Karnataka"
    assert pf.state_name("") is None and pf.state_name(None) is None
    assert "registered in state 29" in str(pf.gstin_state_conflict("27", GSTIN))


@pytest.mark.parametrize("raw,ok", [
    ("  Acme  ", "Acme"), ("x" * 120, "x" * 120), ("Café & Co.", "Café & Co.")])
def test_clean_name_ok(raw, ok):
    assert pf.clean_name(raw) == ok


@pytest.mark.parametrize("raw,msg", [
    ("", "must not be blank"), ("   ", "must not be blank"),
    (None, "must not be blank"), ("x" * 121, "at most 120 characters"),
    ("Acme\nTraders", "control characters"), ("Acme\x07", "control characters"),
    ("A\tB", "control characters")])
def test_clean_name_refusals(raw, msg):
    with pytest.raises(pf.FieldError, match=msg):
        pf.clean_name(raw)


def test_clean_name_custom_max():
    assert pf.clean_name("y" * 200, max_len=200) == "y" * 200


def test_same_name():
    assert pf.same_name(" ACME traders", "acme Traders ")
    assert not pf.same_name("Acme", "Acme 2")


def test_pan_pin_registration():
    assert pf.clean_pan(" aaaaa0000a ") == "AAAAA0000A" and pf.clean_pan("") == ""
    with pytest.raises(pf.FieldError, match="not a valid PAN"):
        pf.clean_pan("AAAA0000A")
    assert pf.clean_pincode(" 560001 ") == "560001" and pf.clean_pincode(None) == ""
    with pytest.raises(pf.FieldError, match="6 digits"):
        pf.clean_pincode("56001")
    with pytest.raises(pf.FieldError, match="must be one of"):
        pf.check_registration_type("Consumer")


@pytest.mark.parametrize("gstin,rt,out", [
    (GSTIN, None, "Regular"), (GSTIN, "", "Regular"),
    (GSTIN, "Composition", "Composition"), ("", None, "Unregistered"),
    ("", "Unregistered", "Unregistered")])
def test_party_registration(gstin, rt, out):
    assert pf.party_registration(gstin, rt) == out


@pytest.mark.parametrize("gstin,rt", [
    (GSTIN, "Unregistered"), ("", "Regular"), ("", "Composition"),
    (GSTIN, "Other")])
def test_party_registration_contradictions(gstin, rt):
    with pytest.raises(pf.FieldError):
        pf.party_registration(gstin, rt)
