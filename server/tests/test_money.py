"""The central money helper (ADR-0021): Decimal in, HALF_UP, no float.

Pure-unit (no DB), so it runs even without TEST_DATABASE_URL.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.money import MONEY_QUANTUM, quantize_money, to_decimal


def test_quantize_is_half_up_to_two_places():
    assert quantize_money("2.005") == Decimal("2.01")   # HALF_UP, not HALF_EVEN
    assert quantize_money("2.015") == Decimal("2.02")
    assert quantize_money(Decimal("100")) == Decimal("100.00")
    assert quantize_money("0") == Decimal("0.00")
    assert MONEY_QUANTUM == Decimal("0.01")


def test_float_is_refused():
    # binary float is poison in a ledger — must be str()'d first (ADR-0021)
    with pytest.raises(TypeError):
        to_decimal(2.5)
    with pytest.raises(TypeError):
        quantize_money(0.1 + 0.2)
