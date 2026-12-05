"""Phase C5 — extraction → draft-voucher bridge (Postgres, under RLS context).

Covers the plan's C5 acceptance points:
  * C5.1 — a classified invoice yields one balanced DRAFT voucher
    (``source='extraction'``) linked to its document, type chosen from direction.
  * C5.2 — name→id resolution: system heads by code, per-rate nominal, and the
    party line → its control ledger; an unresolved name raises (no Suspense).
  * C5.3 — float→Decimal rebalance: a journal off by a paisa becomes a
    Decimal-balanced draft, the gap absorbed into Round Off ONLY (tax/party
    amounts untouched); a ≥₹1 gap is refused, not buried.
  * C5.5 — re-bridging the same document + type returns the existing draft,
    creating nothing.

Mirrors the C1 voucher tests: one org + two companies on the identity plane, then
all tenant-data work under the company's RLS context (``set_tenant``), inside the
test's single rolled-back transaction.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.adapters.persistence import repositories as repo
from app.domain import bridge, coa
from app.domain import config as cfg
from app.domain.money import ZERO
from app.services import extraction_bridge as eb
from app.services import masters_seed, vouchers
from shared.models import Invoice, JournalLine

_DATE = "2026-04-10"


# --- fixtures / builders -----------------------------------------------------
def _two_companies(db):
    orgs, companies = repo.SqlOrgRepo(db), repo.SqlCompanyRepo(db)
    o = orgs.create(name="Bridge Firm")
    a = companies.create(o.id, {"name": "Co A", "gstin": ""})
    b = companies.create(o.id, {"name": "Co B", "gstin": ""})
    return o.id, a.id, b.id


def _seed(db, org_id, company_id):
    masters_seed.seed_company_masters(
        org_id=org_id, company_id=company_id,
        groups=repo.SqlAccountGroupRepo(db), ledgers=repo.SqlLedgerRepo(db),
        voucher_types=repo.SqlVoucherTypeRepo(db))


def _fy(db, org_id, company_id):
    return repo.SqlFinancialYearRepo(db).create(
        org_id=org_id, company_id=company_id, start_date=dt.date(2026, 4, 1),
        end_date=dt.date(2027, 3, 31), label="2026-27")


def _document(db, org_id, company_id):
    return repo.SqlDocumentRepo(db).create(
        org_id=org_id, company_id=company_id, filename="invoice.pdf")


def _bridge(db, org_id, company_id, fy, inv, doc_id, **extra):
    return eb.extraction_to_draft(
        invoice=inv, org_id=org_id, company_id=company_id, fy_id=fy.id,
        source_document_id=doc_id, source_item_key=extra.pop("item", 0),
        voucher_repo=repo.SqlVoucherRepo(db),
        voucher_type_repo=repo.SqlVoucherTypeRepo(db),
        ledger_repo=repo.SqlLedgerRepo(db),
        account_group_repo=repo.SqlAccountGroupRepo(db),
        party_repo=repo.SqlPartyRepo(db),
        financial_year_repo=repo.SqlFinancialYearRepo(db), **extra)


def _intra_purchase(*, party="Acme Supplies", taxable=1000.0, cgst=90.0,
                    sgst=90.0, total=1180.0, rate=18.0, number="INV-1",
                    round_off=None):
    """A classify-style intra-state purchase journal (Dr nominal + Dr Input
    CGST/SGST + optional Round Off + Cr party)."""
    inv = Invoice(
        direction="purchase", accounting_classification=cfg.purchase_ledger(rate),
        dominant_gst_rate=rate, party_name=party,
        party_gstin="21AAAAA0000A1Z5", party_state_code="21",
        invoice_number=number, invoice_date=_DATE)
    j = [JournalLine(ledger=cfg.purchase_ledger(rate), debit=taxable),
         JournalLine(ledger=cfg.LEDGER_INPUT_CGST, debit=cgst),
         JournalLine(ledger=cfg.LEDGER_INPUT_SGST, debit=sgst)]
    if round_off is not None:
        if round_off >= 0:
            j.append(JournalLine(ledger=cfg.LEDGER_ROUND_OFF, debit=round_off))
        else:
            j.append(JournalLine(ledger=cfg.LEDGER_ROUND_OFF, credit=-round_off))
    j.append(JournalLine(ledger=party, credit=total))
    inv.journal = j
    return inv


def _sums(voucher):
    dr = sum((ln.debit for ln in voucher.lines), ZERO)
    cr = sum((ln.credit for ln in voucher.lines), ZERO)
    return dr, cr


# --- C5.1: a classified invoice → one balanced extraction draft --------------
def test_bridge_builds_balanced_extraction_draft(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)

    v = _bridge(db, org_id, a, fy, _intra_purchase(), doc.id)

    assert v.status == "draft"
    assert v.number is None                         # no number until POST (C2)
    assert v.source == "extraction"
    assert v.source_document_id == doc.id
    vt = repo.SqlVoucherTypeRepo(db).get(v.voucher_type_id)
    assert vt.code == "PURCHASE"                    # direction → type
    dr, cr = _sums(v)
    assert dr == cr == Decimal("1180.00")           # balanced in Decimal


def test_sale_direction_picks_sales_type(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)

    inv = Invoice(
        direction="sale", accounting_classification=cfg.sales_ledger(18.0),
        dominant_gst_rate=18.0, party_name="Beta Buyer",
        party_gstin="07AAAAA0000A1Z5", party_state_code="07",
        invoice_number="S-1", invoice_date=_DATE)
    inv.journal = [
        JournalLine(ledger="Beta Buyer", debit=1180.0),
        JournalLine(ledger=cfg.sales_ledger(18.0), credit=1000.0),
        JournalLine(ledger=cfg.LEDGER_OUTPUT_IGST, credit=180.0)]

    v = _bridge(db, org_id, a, fy, inv, doc.id)
    vt = repo.SqlVoucherTypeRepo(db).get(v.voucher_type_id)
    assert vt.code == "SALES"
    dr, cr = _sums(v)
    assert dr == cr == Decimal("1180.00")
    buyer = repo.SqlLedgerRepo(db).find_by_name(a, "Beta Buyer")
    sub = repo.SqlAccountGroupRepo(db).get(buyer.account_group_id)
    assert sub.name == coa.GRP_SUNDRY_DEBTORS        # ADR-0036


# --- C5.2: name resolution (system head, per-rate nominal, party) ------------
def test_lines_resolve_to_real_ledgers(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)
    led = repo.SqlLedgerRepo(db)

    v = _bridge(db, org_id, a, fy, _intra_purchase(), doc.id)

    by_id = {ln.ledger_id for ln in v.lines}
    nominal = led.find_by_name(a, cfg.purchase_ledger(18.0))
    cgst = led.find_by_code(a, coa.CODE_INPUT_CGST)
    sgst = led.find_by_code(a, coa.CODE_INPUT_SGST)
    assert nominal is not None and nominal.id in by_id   # per-rate nominal
    assert cgst.id in by_id and sgst.id in by_id          # system heads by code
    # every line points at a real ledger in this company
    assert all(led.get(lid) is not None for lid in by_id)


def test_unresolved_ledger_name_raises(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)

    inv = _intra_purchase()
    # a stray line whose name is neither a system head, the nominal, nor the party
    inv.journal.insert(1, JournalLine(ledger="Totally Unknown Ledger", debit=1.0))
    with pytest.raises(bridge.UnresolvedLedgerName):
        _bridge(db, org_id, a, fy, inv, doc.id)


# --- C5.2: party → its AR/AP control sub-ledger ------------------------------
def test_named_party_gets_party_control_ledger(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)

    _bridge(db, org_id, a, fy, _intra_purchase(party="Acme Supplies"), doc.id)

    party = repo.SqlPartyRepo(db).find_by_name(a, "Acme Supplies")
    assert party is not None and party.party_type == "supplier"
    control = repo.SqlLedgerRepo(db).find_by_name(a, "Acme Supplies")
    assert control is not None and control.party_id == party.id   # linked
    # a supplier control sub-ledger sits under the system AP group
    sysap = repo.SqlLedgerRepo(db).find_by_code(a, coa.CODE_SUNDRY_CREDITORS)
    assert control.account_group_id == sysap.account_group_id
    sub = repo.SqlAccountGroupRepo(db).get(control.account_group_id)
    assert sub.name == coa.GRP_SUNDRY_CREDITORS      # ADR-0036


def test_unnamed_party_uses_system_control_ledger(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)
    led = repo.SqlLedgerRepo(db)

    # classify falls back to "Sundry Creditor" when no party is named.
    inv = _intra_purchase(party="")
    # rebuild the party line to carry classify's fallback name
    inv.party_name = ""
    inv.journal[-1] = JournalLine(ledger="Sundry Creditor", credit=1180.0)

    v = _bridge(db, org_id, a, fy, inv, doc.id)

    sys_creditors = led.find_by_code(a, coa.CODE_SUNDRY_CREDITORS)
    assert any(ln.ledger_id == sys_creditors.id and ln.credit == Decimal("1180.00")
               for ln in v.lines)
    assert repo.SqlPartyRepo(db).find_by_name(a, "Sundry Creditor") is None


# --- C5.3: float→Decimal rebalance via Round Off -----------------------------
def test_paisa_float_artifact_rebalanced_via_round_off(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)
    led = repo.SqlLedgerRepo(db)

    # Tax read as 90.01/90.00 (HALF_EVEN vs HALF_UP artifact) but the party total
    # is 1180.00 — the non-round lines are off by a paisa. No Round Off line yet.
    inv = _intra_purchase(cgst=90.01, sgst=90.00, total=1180.00)
    v = _bridge(db, org_id, a, fy, inv, doc.id)

    dr, cr = _sums(v)
    assert dr == cr                                   # Decimal-balanced draft
    ro = led.find_by_code(a, coa.CODE_ROUND_OFF)
    ro_lines = [ln for ln in v.lines if ln.ledger_id == ro.id]
    assert len(ro_lines) == 1
    assert ro_lines[0].credit == Decimal("0.01")      # the paisa, on Round Off
    # tax + party amounts are the reader's figures, untouched
    cgst = led.find_by_code(a, coa.CODE_INPUT_CGST)
    party = led.find_by_name(a, "Acme Supplies")
    cgst_line = next(ln for ln in v.lines if ln.ledger_id == cgst.id)
    party_line = next(ln for ln in v.lines if ln.ledger_id == party.id)
    assert cgst_line.debit == Decimal("90.01")
    assert party_line.credit == Decimal("1180.00")


def test_stale_round_off_line_is_recomputed(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)
    led = repo.SqlLedgerRepo(db)

    # Balanced already (1000+90+90 == 1180); carry a bogus Round Off line that
    # must be dropped, leaving no Round Off line in the balanced draft.
    inv = _intra_purchase(round_off=0.05, total=1180.0)
    # make the party total absorb nothing: with the stale 0.05 the raw journal is
    # unbalanced on purpose; the bridge recomputes Round Off from the real lines.
    v = _bridge(db, org_id, a, fy, inv, doc.id)

    dr, cr = _sums(v)
    assert dr == cr
    ro = led.find_by_code(a, coa.CODE_ROUND_OFF)
    ro_lines = [ln for ln in v.lines if ln.ledger_id == ro.id]
    # 1000+90+90 == 1180 exactly → no Round Off needed; the stale line is gone
    assert ro_lines == []


def test_large_imbalance_refused(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)

    # off by ₹2 — not a rounding artifact; must not be buried in Round Off
    inv = _intra_purchase(total=1182.0)
    with pytest.raises(bridge.BridgeImbalance):
        _bridge(db, org_id, a, fy, inv, doc.id)


# --- C5.5: idempotent re-bridge of the same document -------------------------
def test_rebridge_same_document_returns_existing(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)

    first = _bridge(db, org_id, a, fy, _intra_purchase(), doc.id)
    second = _bridge(db, org_id, a, fy, _intra_purchase(), doc.id)

    assert first.id == second.id
    drafts = repo.SqlVoucherRepo(db).list_for_company(a, status="draft")
    assert len([x for x in drafts if x.source_document_id == doc.id]) == 1


def test_bad_direction_refused(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)

    inv = _intra_purchase()
    inv.direction = "unknown"
    with pytest.raises(bridge.BridgeError):
        _bridge(db, org_id, a, fy, inv, doc.id)


# --- plan 0005 D1.0.1: several invoices of one document stay distinct --------
def test_three_same_direction_invoices_make_three_drafts(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)
    # numbers are missing / duplicated on purpose: position is the identity
    invoices = [_intra_purchase(number=n) for n in ("", "INV-1", "INV-1")]

    def _bridge_all():
        return [_bridge(db, org_id, a, fy, inv, doc.id, item=i).id
                for i, inv in enumerate(invoices)]

    first = _bridge_all()
    assert len(set(first)) == 3
    assert _bridge_all() == first            # re-bridge returns the same three

    rows = repo.SqlVoucherRepo(db).list_for_source_document(
        company_id=a, source_document_id=doc.id)
    assert [v.source_item_key for v in rows] == [0, 1, 2]
    assert [v.id for v in rows] == first


@pytest.mark.parametrize("source,key", [("extraction", None), ("manual", 0)])
def test_db_enforces_item_key_matches_source(db, set_tenant, source, key):
    """The CHECK backstops the service rule."""
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)
    v = _bridge(db, org_id, a, fy, _intra_purchase(), doc.id)
    with pytest.raises(IntegrityError, match="source_item_key_matches_source"):
        db.execute(text("UPDATE vouchers SET source=:s, source_item_key=:k "
                        "WHERE id=:i"), {"s": source, "k": key, "i": v.id})


def test_bridge_refuses_a_date_outside_the_given_fy(db, set_tenant):
    org_id, a, _b = _two_companies(db)
    set_tenant(org_id, a)
    _seed(db, org_id, a)
    fy = _fy(db, org_id, a)
    doc = _document(db, org_id, a)
    inv = _intra_purchase()
    inv.invoice_date = "2027-04-01"
    with pytest.raises(vouchers.DateOutsideFinancialYear):
        _bridge(db, org_id, a, fy, inv, doc.id)
