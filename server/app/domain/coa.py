"""Default chart-of-accounts definition for a new company (Phase C0 seed).

ORM-free domain data (P3): the seed *service*
(``app.services.masters_seed``) reads these tables and writes them through the
repository ports. Nothing here imports SQLAlchemy.

What it defines:
  * ``DEFAULT_GROUPS`` — the 5-nature account-group tree (Tally-style), seeded
    per company. Natures are the five of ADR-0020/the ERD:
    ``asset | liability | income | expense | equity``.
  * ``SYSTEM_LEDGERS`` — the ledgers every company must have, each with a
    **stable system code** so the extraction→draft bridge (C5) and reports can
    resolve them by code, never by display name. Tax heads mirror
    ``config.LEDGER_*``; Round Off mirrors ``config.LEDGER_ROUND_OFF``; the
    receivable/payable control ledgers are Sundry Debtors / Sundry Creditors.
  * ``DEFAULT_VOUCHER_TYPES`` — the nine voucher types (SRS / Tally set + credit/debit notes), each
    with its own numbering prefix + width so the series are distinct.
  * ``purchase_nominal`` / ``sales_nominal`` — the per-rate nominal ledger
    specs, resolved find-or-create by the seed service (C0.6). Names mirror
    ``config.purchase_ledger`` / ``config.sales_ledger`` exactly so the engine
    and the existing Tally exporters agree on ledger names.

Account-group names used as parents below MUST exist in ``DEFAULT_GROUPS``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from . import config

# The five permitted natures (ERD / ADR-0020).
NATURE_ASSET = "asset"
NATURE_LIABILITY = "liability"
NATURE_INCOME = "income"
NATURE_EXPENSE = "expense"
NATURE_EQUITY = "equity"
NATURES = (NATURE_ASSET, NATURE_LIABILITY, NATURE_INCOME, NATURE_EXPENSE,
           NATURE_EQUITY)

# Parent-group names referenced by ledgers (kept as constants to avoid typos).
GRP_CAPITAL = "Capital Account"
GRP_CURRENT_ASSETS = "Current Assets"
# Cash / bank sub-groups of Current Assets (plan 0009 BE1): receipts and
# payments need a cash-or-bank side. Ledger ``kind`` (cash / bank) is decided
# from these group names (``app.domain.ledger_kind``), so do not rename them.
GRP_CASH_IN_HAND = "Cash-in-Hand"
GRP_BANK_ACCOUNTS = "Bank Accounts"
# Stock-in-Hand (plan 0012, ADR-0030), under Current Assets: holds only the
# STOCK_IN_HAND system ledger, which only opening vouchers touch.
GRP_STOCK_IN_HAND = "Stock-in-Hand"
GRP_CURRENT_LIABILITIES = "Current Liabilities"
GRP_DUTIES_AND_TAXES = "Duties & Taxes"
# Party sub-groups (plan 0016, ADR-0036): hold only the control ledger and the
# customer / supplier ledgers. Same text as the control ledgers' names.
GRP_SUNDRY_DEBTORS = "Sundry Debtors"
GRP_SUNDRY_CREDITORS = "Sundry Creditors"
GRP_FIXED_ASSETS = "Fixed Assets"
GRP_INVESTMENTS = "Investments"
GRP_LOANS_LIABILITY = "Loans (Liability)"
GRP_SALES = "Sales Accounts"
GRP_PURCHASE = "Purchase Accounts"
GRP_DIRECT_INCOMES = "Direct Incomes"
GRP_DIRECT_EXPENSES = "Direct Expenses"
GRP_INDIRECT_INCOMES = "Indirect Incomes"
GRP_INDIRECT_EXPENSES = "Indirect Expenses"


@dataclass(frozen=True)
class GroupSpec:
    name: str
    nature: str
    parent: Optional[str] = None  # parent group name, None = top-level


# The default group tree. Ordered parent-before-child so the seeder can resolve
# parents in one pass.
DEFAULT_GROUPS: tuple[GroupSpec, ...] = (
    # Balance-sheet — equity / capital
    GroupSpec(GRP_CAPITAL, NATURE_EQUITY),
    # Balance-sheet — assets
    GroupSpec(GRP_FIXED_ASSETS, NATURE_ASSET),
    GroupSpec(GRP_INVESTMENTS, NATURE_ASSET),
    GroupSpec(GRP_CURRENT_ASSETS, NATURE_ASSET),
    GroupSpec(GRP_CASH_IN_HAND, NATURE_ASSET, GRP_CURRENT_ASSETS),
    GroupSpec(GRP_BANK_ACCOUNTS, NATURE_ASSET, GRP_CURRENT_ASSETS),
    GroupSpec(GRP_STOCK_IN_HAND, NATURE_ASSET, GRP_CURRENT_ASSETS),
    GroupSpec(GRP_SUNDRY_DEBTORS, NATURE_ASSET, GRP_CURRENT_ASSETS),
    # Balance-sheet — liabilities
    GroupSpec(GRP_LOANS_LIABILITY, NATURE_LIABILITY),
    GroupSpec(GRP_CURRENT_LIABILITIES, NATURE_LIABILITY),
    GroupSpec(GRP_DUTIES_AND_TAXES, NATURE_LIABILITY, GRP_CURRENT_LIABILITIES),
    GroupSpec(GRP_SUNDRY_CREDITORS, NATURE_LIABILITY, GRP_CURRENT_LIABILITIES),
    # P&L — income
    GroupSpec(GRP_SALES, NATURE_INCOME),
    GroupSpec(GRP_DIRECT_INCOMES, NATURE_INCOME),
    GroupSpec(GRP_INDIRECT_INCOMES, NATURE_INCOME),
    # P&L — expense
    GroupSpec(GRP_PURCHASE, NATURE_EXPENSE),
    GroupSpec(GRP_DIRECT_EXPENSES, NATURE_EXPENSE),
    GroupSpec(GRP_INDIRECT_EXPENSES, NATURE_EXPENSE),
)


@dataclass(frozen=True)
class LedgerSpec:
    code: str          # stable system code (resolution key — never the name)
    name: str          # display name
    group: str         # parent account-group name
    # used instead of ``name`` when a ledger of that name already exists
    alt_name: Optional[str] = None


# Stable system ledger codes. Referenced from the C5 bridge + reports, so they
# are part of the contract — do not rename an existing code.
CODE_INPUT_CGST = "INPUT_CGST"
CODE_INPUT_SGST = "INPUT_SGST"
CODE_INPUT_IGST = "INPUT_IGST"
CODE_OUTPUT_CGST = "OUTPUT_CGST"
CODE_OUTPUT_SGST = "OUTPUT_SGST"
CODE_OUTPUT_IGST = "OUTPUT_IGST"
CODE_ROUND_OFF = "ROUND_OFF"
CODE_SUNDRY_DEBTORS = "SUNDRY_DEBTORS"
CODE_SUNDRY_CREDITORS = "SUNDRY_CREDITORS"
# Retained Earnings (equity, under Capital Account): the FY-close P&L sink
# (ADR-0025 #6). Net income/expense for a closed FY is transferred here and the
# P&L ledgers reset to 0 in the new FY. Resolved by this stable code at close.
CODE_RETAINED_EARNINGS = "RETAINED_EARNINGS"
# The default cash ledger (plan 0009 BE1), under Cash-in-Hand.
CODE_CASH = "CASH"
# Opening Balance Difference (plan 0010 K12, ADR-0028), equity under Capital
# Account: carries any Dr/Cr gap in a company's opening balances so a partial
# opening can be saved without fabricating capital (Tally convention).
CODE_OPENING_DIFF = "OPENING_DIFF"
# The owner's Capital ledger (plan 0010 BE10), equity under Capital Account, so
# opening balances can credit capital without creating ledgers by hand.
CODE_CAPITAL = "CAPITAL"
# Stock-in-Hand (plan 0012): the opening stock value. Only opening vouchers may
# carry it (= Σ opening item values); closing stock is computed, not posted.
CODE_STOCK_IN_HAND = "STOCK_IN_HAND"
STOCK_IN_HAND_NAME = "Stock-in-Hand"
STOCK_IN_HAND_ALT_NAME = "Stock-in-Hand (items)"

# The system ledgers seeded into every company. Tax heads + Round Off mirror the
# names in ``config`` so the Tally exporters and the engine never disagree.
SYSTEM_LEDGERS: tuple[LedgerSpec, ...] = (
    LedgerSpec(CODE_INPUT_CGST, config.LEDGER_INPUT_CGST, GRP_DUTIES_AND_TAXES),
    LedgerSpec(CODE_INPUT_SGST, config.LEDGER_INPUT_SGST, GRP_DUTIES_AND_TAXES),
    LedgerSpec(CODE_INPUT_IGST, config.LEDGER_INPUT_IGST, GRP_DUTIES_AND_TAXES),
    LedgerSpec(CODE_OUTPUT_CGST, config.LEDGER_OUTPUT_CGST, GRP_DUTIES_AND_TAXES),
    LedgerSpec(CODE_OUTPUT_SGST, config.LEDGER_OUTPUT_SGST, GRP_DUTIES_AND_TAXES),
    LedgerSpec(CODE_OUTPUT_IGST, config.LEDGER_OUTPUT_IGST, GRP_DUTIES_AND_TAXES),
    LedgerSpec(CODE_ROUND_OFF, config.LEDGER_ROUND_OFF, GRP_INDIRECT_EXPENSES),
    LedgerSpec(CODE_SUNDRY_DEBTORS, "Sundry Debtors", GRP_SUNDRY_DEBTORS),
    LedgerSpec(CODE_SUNDRY_CREDITORS, "Sundry Creditors", GRP_SUNDRY_CREDITORS),
    LedgerSpec(CODE_RETAINED_EARNINGS, "Retained Earnings", GRP_CAPITAL),
    LedgerSpec(CODE_CASH, "Cash", GRP_CASH_IN_HAND),
    LedgerSpec(CODE_OPENING_DIFF, "Opening Balance Difference", GRP_CAPITAL),
    LedgerSpec(CODE_CAPITAL, "Capital", GRP_CAPITAL),
    LedgerSpec(CODE_STOCK_IN_HAND, STOCK_IN_HAND_NAME, GRP_STOCK_IN_HAND,
               alt_name=STOCK_IN_HAND_ALT_NAME),
)


# Reverse charge + cess heads (plan 0018 E-C2): system ledgers under Duties &
# Taxes, resolved by these stable codes only, and created on first use (a
# company gets one only when a voucher first needs it — never seeded). A
# non-system ledger already holding the name is never adopted: the system one
# is then created as "<name> (GST)".
CODE_INPUT_IGST_RCM = "INPUT_IGST_RCM"
CODE_INPUT_CGST_RCM = "INPUT_CGST_RCM"
CODE_INPUT_SGST_RCM = "INPUT_SGST_RCM"
CODE_OUTPUT_IGST_RCM = "OUTPUT_IGST_RCM"
CODE_OUTPUT_CGST_RCM = "OUTPUT_CGST_RCM"
CODE_OUTPUT_SGST_RCM = "OUTPUT_SGST_RCM"
CODE_INPUT_CESS = "INPUT_CESS"
CODE_OUTPUT_CESS = "OUTPUT_CESS"
CODE_INPUT_CESS_RCM = "INPUT_CESS_RCM"
CODE_OUTPUT_CESS_RCM = "OUTPUT_CESS_RCM"


def _on_demand(code: str, name: str) -> LedgerSpec:
    return LedgerSpec(code, name, GRP_DUTIES_AND_TAXES,
                      alt_name=f"{name} (GST)")


ON_DEMAND_LEDGERS: dict = {s.code: s for s in (
    _on_demand(CODE_INPUT_IGST_RCM, "Input IGST (RCM)"),
    _on_demand(CODE_INPUT_CGST_RCM, "Input CGST (RCM)"),
    _on_demand(CODE_INPUT_SGST_RCM, "Input SGST (RCM)"),
    _on_demand(CODE_OUTPUT_IGST_RCM, "Output IGST (RCM)"),
    _on_demand(CODE_OUTPUT_CGST_RCM, "Output CGST (RCM)"),
    _on_demand(CODE_OUTPUT_SGST_RCM, "Output SGST (RCM)"),
    _on_demand(CODE_INPUT_CESS, "Input Cess"),
    _on_demand(CODE_OUTPUT_CESS, "Output Cess"),
    _on_demand(CODE_INPUT_CESS_RCM, "Input Cess (RCM)"),
    _on_demand(CODE_OUTPUT_CESS_RCM, "Output Cess (RCM)"),
)}


@dataclass(frozen=True)
class VoucherTypeSpec:
    code: str
    name: str
    nature: str
    number_prefix: str
    number_width: int


# Voucher-type natures (also used by vouchers / the posting engine later).
VT_SALES = "sales"
VT_PURCHASE = "purchase"
VT_PAYMENT = "payment"
VT_RECEIPT = "receipt"
VT_JOURNAL = "journal"
VT_CONTRA = "contra"
VT_OPENING_BALANCE = "opening_balance"
# GST documents (plan 0018 B, ADR-0039): a credit note is issued to a customer
# (sales return / price cut), a debit note to a supplier (purchase return).
VT_CREDIT_NOTE = "credit_note"
VT_DEBIT_NOTE = "debit_note"

# Stable voucher-type code for the FY-close opening voucher (resolution key —
# matches DEFAULT_VOUCHER_TYPES below).
CODE_OPENING_BALANCE = "OPENING_BALANCE"

# The nine default voucher types. Distinct prefixes ⇒ distinct number series
# (the series row is keyed company × type × FY; the prefix makes the printed
# numbers unambiguous across types).
DEFAULT_VOUCHER_TYPES: tuple[VoucherTypeSpec, ...] = (
    VoucherTypeSpec("SALES", "Sales", VT_SALES, "S", 4),
    VoucherTypeSpec("PURCHASE", "Purchase", VT_PURCHASE, "P", 4),
    VoucherTypeSpec("PAYMENT", "Payment", VT_PAYMENT, "PY", 4),
    VoucherTypeSpec("RECEIPT", "Receipt", VT_RECEIPT, "R", 4),
    VoucherTypeSpec("JOURNAL", "Journal", VT_JOURNAL, "J", 4),
    VoucherTypeSpec("CONTRA", "Contra", VT_CONTRA, "C", 4),
    VoucherTypeSpec("OPENING_BALANCE", "Opening Balance", VT_OPENING_BALANCE,
                    "OB", 4),
    VoucherTypeSpec("CREDIT_NOTE", "Credit Note", VT_CREDIT_NOTE, "CN", 4),
    VoucherTypeSpec("DEBIT_NOTE", "Debit Note", VT_DEBIT_NOTE, "DN", 4),
)


@dataclass(frozen=True)
class NominalSpec:
    """A per-rate nominal ledger to find-or-create (C0.6). No stable code — it is
    resolved by name (which is deterministic for a given rate)."""
    name: str
    group: str


def purchase_nominal(rate: float) -> NominalSpec:
    """The purchase nominal ledger for a GST rate (0 ⇒ exempted). Name mirrors
    ``config.purchase_ledger`` exactly."""
    return NominalSpec(config.purchase_ledger(rate), GRP_PURCHASE)


def sales_nominal(rate: float) -> NominalSpec:
    """The sales nominal ledger for a GST rate (0 ⇒ exempted). Name mirrors
    ``config.sales_ledger`` exactly."""
    return NominalSpec(config.sales_ledger(rate), GRP_SALES)


# Every name ``config.purchase_ledger`` / ``config.sales_ledger`` can produce
# ("Purchase GST 18%", "Sales GST 0.25%", "Purchase exempted", …), compared
# case-insensitively like the DB's unique ledger names (plan 0011).
_INBOX_NOMINAL_RE = re.compile(
    r"^(purchase|sales) (gst (0\.[0-9]*[1-9]|[1-9][0-9]*(\.[0-9]*[1-9])?)%"
    r"|exempted)$")


def is_inbox_nominal(name: Optional[str]) -> bool:
    """True for a per-rate nominal name the inbox bridge resolves BY NAME —
    such a ledger can't be renamed or moved, and the name is reserved."""
    return bool(_INBOX_NOMINAL_RE.match((name or "").strip().casefold()))
