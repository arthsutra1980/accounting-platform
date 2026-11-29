"""Phase C6.1 — the whole of lifecycle stages 6→10, end to end (Postgres, RLS).

One path through every engine phase, with each stage consuming what the previous
one really produced (nothing is hand-built in between):

    seed company (C0 + C3.1) → classify() an invoice → bridge to a draft (C5)
    → review the draft (C1) → post (C2) → trial balance balances (C4)
    → reverse (C3) → trial balance reflects the reversal (C4)

The invoices go through the **real** ``classify()``, so the journal the bridge
consumes is the one production would hand it. A second (sale) invoice stays on
the books throughout, so "the trial balance after reversal" is a meaningful
report — exactly the sale remains — and not merely an empty one.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

import _c3_helpers as h
from app.adapters.persistence import repositories as repo
from app.domain import config as cfg
from app.domain.classify import classify
from app.domain.money import ZERO
from app.services import corrections, extraction_bridge, posting
from app.services import trial_balance as tb_service
from app.services import vouchers
from shared.models import Invoice, LineItem

_INVOICE_DATE = "2026-04-10"
_REVERSAL_DATE = dt.date(2026, 5, 2)

# The client whose books we post into. Pinned so the intra/inter-state split
# does not depend on COMPANY_* environment variables.
_COMPANY = dict(name="Co A", gstin="21AAAHN9743B1ZL", state_code="21")

# Expected net balances as {ledger name: (debit, credit)}. The purchase is
# intra-state (CGST + SGST) with a printed whole-rupee total, so it carries a
# real Round Off line; the sale is inter-state (IGST).
_PURCHASE_TB = {
    "Purchase GST 18%": ("1000.55", "0.00"),
    "Input CGST": ("90.05", "0.00"),
    "Input SGST": ("90.05", "0.00"),
    "Round Off": ("0.35", "0.00"),
    "Acme Supplies": ("0.00", "1181.00"),
}
_SALE_TB = {
    "Beta Buyer": ("2360.00", "0.00"),
    "Sales GST 18%": ("0.00", "2000.00"),
    "Output IGST": ("0.00", "360.00"),
}


def _classified(*, direction, party, gstin, number, taxable, total=0.0):
    state = gstin[:2]
    invoice = Invoice(
        direction=direction, party_name=party, party_gstin=gstin,
        party_state_code=state, invoice_number=number,
        invoice_date=_INVOICE_DATE, invoice_total=total,
        items=[LineItem(description="Widget", quantity=1, unit="Nos",
                        rate=taxable, taxable_value=taxable, amount=taxable,
                        gst_rate=18.0)])
    with cfg.use_company(cfg.company_config_from_fields(**_COMPANY)):
        return classify(invoice)


def _bridge(db, org_id, company_id, fy_id, invoice):
    document = repo.SqlDocumentRepo(db).create(
        org_id=org_id, company_id=company_id,
        filename=f"{invoice.invoice_number}.pdf")
    return extraction_bridge.extraction_to_draft(
        invoice=invoice, org_id=org_id, company_id=company_id, fy_id=fy_id,
        source_document_id=document.id, source_item_key=0,
        voucher_repo=repo.SqlVoucherRepo(db),
        voucher_type_repo=repo.SqlVoucherTypeRepo(db),
        ledger_repo=repo.SqlLedgerRepo(db),
        account_group_repo=repo.SqlAccountGroupRepo(db),
        party_repo=repo.SqlPartyRepo(db),
        financial_year_repo=repo.SqlFinancialYearRepo(db))


def _trial_balance(db, fy_id, as_of=None):
    return tb_service.trial_balance(
        entry_repo=repo.SqlLedgerEntryRepo(db),
        ledger_repo=repo.SqlLedgerRepo(db),
        account_group_repo=repo.SqlAccountGroupRepo(db), fy_id=fy_id,
        as_of=as_of)


def _assert_trial_balance(report, expected, total):
    assert {ln.name: (str(ln.debit), str(ln.credit))
            for ln in report.lines} == expected
    assert report.balanced
    assert report.total_debit == report.total_credit == Decimal(total)


def test_stage_6_to_10_bridge_review_post_trial_balance_reverse(db, set_tenant):
    # --- seed company: masters-lite CoA + FY with its 12 periods -------------
    org_id, a, _b = h.two_companies(db)
    set_tenant(org_id, a)
    h.seed_masters(db, org_id, a)
    fy = h.make_fy(db, org_id, a)
    vrepo = repo.SqlVoucherRepo(db)
    entry_repo = repo.SqlLedgerEntryRepo(db)
    audit_repo = repo.SqlAuditLogRepo(db)

    # --- stage 6: classified invoices → draft vouchers -----------------------
    purchase_invoice = _classified(
        direction="purchase", party="Acme Supplies",
        gstin="21AAAAA0000A1Z5", number="P-1", taxable=1000.55, total=1181.0)
    sale_invoice = _classified(
        direction="sale", party="Beta Buyer", gstin="07AAAAA0000A1Z5",
        number="S-1", taxable=2000.0)
    purchase = _bridge(db, org_id, a, fy.id, purchase_invoice)
    sale = _bridge(db, org_id, a, fy.id, sale_invoice)

    # --- stage 7: review — drafts are balanced and touch no ledger -----------
    for draft in (purchase, sale):
        assert draft.status == "draft" and draft.number is None
        assert draft.source == "extraction"
        assert vouchers.draft_balance(vrepo, draft.id) == ZERO
    # the draft carries the reader's figures line for line (P4)
    assert sorted((ln.debit, ln.credit) for ln in purchase.lines) == sorted(
        (Decimal(str(j.debit)).quantize(ZERO),
         Decimal(str(j.credit)).quantize(ZERO))
        for j in purchase_invoice.journal)
    assert entry_repo.list_for_company(a) == []
    _assert_trial_balance(_trial_balance(db, fy.id), {}, "0.00")
    # the reviewer annotates the draft before approving it
    vouchers.edit_draft(vrepo, purchase.id, narration="Checked against bill P-1")

    # --- stage 8→9: approve & post -------------------------------------------
    posted_purchase = h.post(db, purchase.id, audit_repo=audit_repo)
    posted_sale = h.post(db, sale.id, audit_repo=audit_repo)
    assert posted_purchase.status == posted_sale.status == "posted"
    assert (posted_purchase.number, posted_sale.number) == ("P0001", "S0001")
    assert posted_purchase.narration == "Checked against bill P-1"
    # a retried Post is a no-op
    assert h.post(db, purchase.id, audit_repo=audit_repo).number == "P0001"
    assert len(entry_repo.list_for_voucher(purchase.id)) == len(purchase.lines)
    # re-running the bridge after posting returns the posted voucher, no new one
    replay = extraction_bridge.extraction_to_draft(
        invoice=purchase_invoice, org_id=org_id, company_id=a, fy_id=fy.id,
        source_document_id=purchase.source_document_id, source_item_key=0,
        voucher_repo=vrepo,
        voucher_type_repo=repo.SqlVoucherTypeRepo(db),
        ledger_repo=repo.SqlLedgerRepo(db),
        account_group_repo=repo.SqlAccountGroupRepo(db),
        party_repo=repo.SqlPartyRepo(db),
        financial_year_repo=repo.SqlFinancialYearRepo(db))
    assert replay.id == purchase.id and replay.status == "posted"

    # --- stage 10: the trial balance balances --------------------------------
    before_reversal = _trial_balance(db, fy.id)
    _assert_trial_balance(
        before_reversal, {**_PURCHASE_TB, **_SALE_TB}, "3541.00")

    # --- reverse the purchase -------------------------------------------------
    journal_before = entry_repo.list_for_voucher(purchase.id)
    reversal = corrections.reverse_voucher(
        ports=h.posting_ports(db), voucher_id=purchase.id,
        reversal_date=_REVERSAL_DATE, reason="Goods returned",
        audit_repo=audit_repo)

    assert reversal.status == "posted" and reversal.number == "P0002"
    assert reversal.date == _REVERSAL_DATE
    assert reversal.reverses_voucher_id == purchase.id
    original = vrepo.get(purchase.id)
    assert original.status == "posted"
    assert original.reversal_voucher_id == reversal.id
    assert entry_repo.list_for_voucher(purchase.id) == journal_before

    # --- the trial balance reflects the reversal: only the sale remains ------
    _assert_trial_balance(_trial_balance(db, fy.id), _SALE_TB, "2360.00")
    # …while a report as of the day before still shows the purchase
    _assert_trial_balance(
        _trial_balance(db, fy.id,
                       as_of=_REVERSAL_DATE - dt.timedelta(days=1)),
        {**_PURCHASE_TB, **_SALE_TB}, "3541.00")

    # the supplier's ledger shows both entries and nets to zero
    supplier = repo.SqlLedgerRepo(db).find_by_name(a, "Acme Supplies")
    view = tb_service.ledger_view(
        entry_repo=entry_repo, ledger_repo=repo.SqlLedgerRepo(db),
        account_group_repo=repo.SqlAccountGroupRepo(db),
        ledger_id=supplier.id, fy_id=fy.id)
    assert [(e.debit, e.credit) for e in view.entries] == [
        (ZERO, Decimal("1181.00")), (Decimal("1181.00"), ZERO)]
    assert view.net == ZERO

    # one audit row per action: two posts (the retry adds none) + one reversal
    assert sorted(r.action for r in audit_repo.list_for_company(a)) == [
        "voucher.post", "voucher.post", "voucher.reverse"]
    # and a reversed voucher cannot be posted into a second journal
    assert posting.post_voucher(
        voucher_id=purchase.id, **h.posting_kwargs(db)).number == "P0001"
    assert len(entry_repo.list_for_voucher(purchase.id)) == len(journal_before)
