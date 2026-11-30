"""Pure helpers for the extraction → draft-voucher bridge (Phase C5).

The bridge turns a classified ``Invoice.journal`` (balanced double entry, ledger
NAMES, ``float`` Dr/Cr — see ``app.domain.classify``) into a persisted **draft**
voucher. This module holds the ORM-free, repo-free pieces so they can be reasoned
about and unit-tested in isolation (P3):

  * ``SYSTEM_LEDGER_NAME_TO_CODE`` — maps the fixed ``config.LEDGER_*`` display
    names (tax heads + Round Off) to the stable system ledger codes the C0 seed
    laid down, so the bridge resolves them by **code**, never by display name.
  * ``journal_amount`` — the float→``Decimal`` conversion. The ``JournalLine``
    contract is float-based (``shared/models.py``, unchanged by P5); money in the
    engine is ``Decimal`` (ADR-0021). We ``str()`` each float first so the value
    is exact to the 2 dp classify already rounded to, then quantize HALF_UP.
  * ``rebalance_via_round_off`` — the decimal re-check (ADR-0021). ``classify``
    computes tax with Python ``round()`` = banker's **HALF_EVEN**; the engine is
    Decimal **HALF_UP**. Summed exactly, a journal that balanced in float can be
    off by a paisa. We rebalance by recomputing the **Round Off** line from the
    other lines — never touching a tax or party amount — so the persisted draft
    is exactly ``SUM(debit) == SUM(credit)`` in Decimal.

The bridge does NOT recompute GST (P4): the reader's figures are carried as a
draft for a CA to review. ``shared/models.py`` is untouched (P5).
"""
from __future__ import annotations

from decimal import Decimal
from typing import List

from app.domain import coa, config
from app.domain.money import ZERO, quantize_money, to_decimal
from app.ports.voucher_repo import DraftLineInput

# The fixed system ledgers that appear in a journal by their ``config`` name.
# Per-rate nominals ("Purchase GST 18%") and the party line are resolved
# separately (by the invoice's dominant rate / party identity) — they are not
# fixed names, so they do not belong in this map.
SYSTEM_LEDGER_NAME_TO_CODE: dict[str, str] = {
    config.LEDGER_INPUT_CGST: coa.CODE_INPUT_CGST,
    config.LEDGER_INPUT_SGST: coa.CODE_INPUT_SGST,
    config.LEDGER_INPUT_IGST: coa.CODE_INPUT_IGST,
    config.LEDGER_OUTPUT_CGST: coa.CODE_OUTPUT_CGST,
    config.LEDGER_OUTPUT_SGST: coa.CODE_OUTPUT_SGST,
    config.LEDGER_OUTPUT_IGST: coa.CODE_OUTPUT_IGST,
    config.LEDGER_ROUND_OFF: coa.CODE_ROUND_OFF,
}

# A genuine (non-artifact) invoice round-off is always under a rupee (classify
# only treats a sub-₹1 gap as round-off; a larger gap is a TOTAL_MISMATCH
# warning, never absorbed). So a Decimal imbalance of ₹1 or more is NOT a
# rounding artifact — it signals a real defect, and the bridge refuses to bury
# it in Round Off.
MAX_ROUND_OFF = Decimal("1.00")


class BridgeError(ValueError):
    """The invoice cannot be bridged into a draft voucher (bad direction,
    missing date, masters not seeded, …)."""


class UnresolvedLedgerName(BridgeError):
    """A ``JournalLine`` ledger name did not resolve to a real ``ledger_id`` in
    the company's chart of accounts. Raised loudly — the bridge never posts an
    unresolved name to a silent Suspense ledger (C5.2)."""


class BridgeImbalance(BridgeError):
    """The journal does not balance in Decimal by more than a rounding artifact
    (≥ ₹1). Not absorbed into Round Off — surfaced so the defect is seen."""


def journal_amount(value: float) -> Decimal:
    """A ``JournalLine`` float amount as a money ``Decimal`` (ADR-0021).

    ``str()`` first so the Decimal is exact to the 2 dp classify rounded to (a
    direct ``Decimal(float)`` would carry binary-float noise — ``money.to_decimal``
    refuses a float for exactly this reason), then quantize HALF_UP.
    """
    return quantize_money(to_decimal(str(value or 0)))


def rebalance_via_round_off(
        lines: List[DraftLineInput],
        round_off_ledger_id) -> List[DraftLineInput]:
    """Return ``lines`` made exactly Dr==Cr by recomputing the Round Off line.

    Every non-Round-Off line is kept verbatim (tax and party amounts are the
    reader's figures, never adjusted — P4). The Round Off line is dropped and a
    single fresh one is appended carrying exactly the figure that balances the
    rest; if the rest already balance, no Round Off line is emitted.

    Raises ``BridgeImbalance`` if the gap is ≥ ₹1 (not a rounding artifact).
    """
    non_round_off = [ln for ln in lines if ln.ledger_id != round_off_ledger_id]
    total_debit = sum((ln.debit for ln in non_round_off), ZERO)
    total_credit = sum((ln.credit for ln in non_round_off), ZERO)
    diff = quantize_money(total_debit - total_credit)

    if abs(diff) >= MAX_ROUND_OFF:
        raise BridgeImbalance(
            f"journal is off by {diff} after float→Decimal conversion; that "
            f"exceeds a rounding artifact (≥ {MAX_ROUND_OFF}) and is not "
            f"absorbed into Round Off — verify the extracted amounts")

    result = list(non_round_off)
    if diff > ZERO:
        # more debit than credit → Round Off on the credit side closes it
        result.append(DraftLineInput(ledger_id=round_off_ledger_id, credit=diff))
    elif diff < ZERO:
        result.append(DraftLineInput(ledger_id=round_off_ledger_id, debit=-diff))
    return result
