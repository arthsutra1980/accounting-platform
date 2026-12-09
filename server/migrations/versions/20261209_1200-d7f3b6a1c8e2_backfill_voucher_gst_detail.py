"""backfill voucher GST identity + gst lines for existing vouchers (plan 0018 A5)

Data-only, idempotent, after ``c5e2a8d9f4b1``. For every Sales / Purchase
voucher that has no ``gst_detail_status`` yet (drafts and posted ones, skipping
the contra vouchers of cancel/reverse, which are not documents) it sets:

  * ``party_gstin`` / ``place_of_supply`` from the party behind the voucher's
    party ledger and the company's state (``domain.gst_detail.place_of_supply``);
  * ``party_invoice_no`` / ``party_invoice_date`` (purchase) or
    ``external_invoice_no`` (sales) from the source document's reading when
    ``source_document_id`` is set (the invoice at ``source_item_key`` in
    ``extraction_json``, else ``documents.invoice_number``);
  * ``voucher_gst_lines`` re-derived from the ledger lines (per-rate nominals
    and the tax heads) and the item lines (HSN from the stock item), by the
    same pure rules the post path uses (``domain.gst_detail.derive_gst_lines``);
  * ``gst_detail_status`` — ``complete`` or ``incomplete`` (not derivable, place
    of supply unknown, or a purchase from a Regular supplier with no invoice
    no./date). Incomplete vouchers are kept and shown as exceptions.

It never touches ledger entries, voucher lines/totals, numbers or dates. A
second run finds no voucher with a NULL status and changes nothing. The counts
are logged.

**RLS.** The tables read/written are under FORCE ROW LEVEL SECURITY and a
migration sets no tenant, so FORCE is lifted around the data step and restored
in the same transaction (same as ``a4c9e1f7b3d5``).

Downgrade is a no-op: the columns and ``voucher_gst_lines`` go with the schema
migration's downgrade. Run Alembic only with an explicit local DATABASE_URL.

Revision ID: d7f3b6a1c8e2
Revises: c5e2a8d9f4b1
Create Date: 2026-12-09 12:00:00
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd7f3b6a1c8e2'
down_revision: Union[str, None] = 'c5e2a8d9f4b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_log = logging.getLogger("alembic.runtime.migration")

_RLS_TABLES = ("vouchers", "voucher_lines", "voucher_item_lines",
               "voucher_gst_lines", "ledgers", "parties", "stock_items",
               "documents", "voucher_types")

_CANDIDATES = """
SELECT v.id, v.org_id, v.company_id, v.date, v.source_document_id,
       v.source_item_key, vt.nature, c.state_code
FROM vouchers v
JOIN voucher_types vt ON vt.id = v.voucher_type_id
JOIN companies c ON c.id = v.company_id
WHERE vt.nature IN ('sales', 'purchase')
  AND v.gst_detail_status IS NULL
  AND v.reverses_voucher_id IS NULL
  AND v.id NOT IN (SELECT cancelled_by_voucher_id FROM vouchers
                   WHERE cancelled_by_voucher_id IS NOT NULL)
ORDER BY v.created_at, v.id
"""


def _no_force() -> None:
    for t in _RLS_TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")


def _force() -> None:
    for t in _RLS_TABLES:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def _printable_no(raw) -> Union[str, None]:
    s = (raw or "").strip() if isinstance(raw, str) else ""
    return s if (s and len(s) <= 32 and s.isprintable()) else None


def _source_identity(doc, key):
    """(invoice no., invoice date) of the invoice a voucher was made from."""
    no = dt = None
    reading = doc["extraction_json"] if doc else None
    invoices = reading.get("invoices") if isinstance(reading, dict) else None
    if (isinstance(invoices, list) and key is not None
            and 0 <= key < len(invoices) and isinstance(invoices[key], dict)):
        inv = invoices[key]
        no = _printable_no(inv.get("invoice_number"))
        try:
            dt = date.fromisoformat(str(inv.get("invoice_date") or "")[:10])
        except ValueError:
            dt = None
    if no is None and doc:
        no = _printable_no(doc["invoice_number"])
    return no, dt


def upgrade() -> None:
    from app.domain import gst_detail as gd
    from app.domain.money import ZERO

    bind = op.get_bind()
    _no_force()
    try:
        cands = bind.execute(sa.text(_CANDIDATES)).mappings().all()
        if not cands:
            _log.info("plan 0018 A5: no voucher to backfill")
            return
        ids = [c["id"] for c in cands]
        lines = defaultdict(list)
        for r in bind.execute(sa.text(
                "SELECT vl.voucher_id, l.name, l.code, l.party_id, vl.debit, "
                "vl.credit FROM voucher_lines vl JOIN ledgers l "
                "ON l.id = vl.ledger_id WHERE vl.voucher_id = ANY(:ids) "
                "ORDER BY vl.voucher_id, vl.line_no"), {"ids": ids}):
            lines[r.voucher_id].append(r)
        items = defaultdict(list)
        for r in bind.execute(sa.text(
                "SELECT i.voucher_id, i.qty, i.unit, i.value, i.gst_rate, "
                "s.hsn_sac FROM voucher_item_lines i JOIN stock_items s "
                "ON s.id = i.stock_item_id AND s.company_id = i.company_id "
                "WHERE i.voucher_id = ANY(:ids) AND NOT i.is_contra "
                "ORDER BY i.voucher_id, i.line_no"), {"ids": ids}):
            items[r.voucher_id].append(r)
        party_ids = {r.party_id for rows in lines.values() for r in rows
                     if r.party_id is not None}
        parties = {r.id: r for r in bind.execute(sa.text(
            "SELECT id, gstin, state_code, registration_type FROM parties "
            "WHERE id = ANY(:p)"), {"p": list(party_ids)})}
        doc_ids = [c["source_document_id"] for c in cands
                   if c["source_document_id"] is not None]
        docs = {r["id"]: r for r in bind.execute(sa.text(
            "SELECT id, invoice_number, extraction_json FROM documents "
            "WHERE id = ANY(:d)"), {"d": doc_ids}).mappings()}

        update = sa.text(
            "UPDATE vouchers SET party_gstin = :gstin, "
            "place_of_supply = :pos, party_invoice_no = :pno, "
            "party_invoice_date = :pdate, external_invoice_no = :eno, "
            "gst_detail_status = :status WHERE id = :id "
            "AND gst_detail_status IS NULL")
        insert = sa.text(
            "INSERT INTO voucher_gst_lines (org_id, company_id, voucher_id, "
            "line_no, hsn_sac, gst_rate, taxable_value, igst, cgst, sgst, "
            "cess, qty, uqc) VALUES (:org, :co, :vid, :n, :hsn, :rate, :tv, "
            ":igst, :cgst, :sgst, :cess, :qty, :uqc)")
        counts = {"complete": 0, "incomplete": 0, "with_lines": 0}
        for c in cands:
            kind = c["nature"]
            rows = lines[c["id"]]
            party = next((parties[r.party_id] for r in rows
                          if r.party_id in parties), None)
            gstin = (party.gstin or "").strip().upper() if party else ""
            registered = bool(gstin) and party.registration_type == "Regular"
            pos = gd.place_of_supply(kind, c["state_code"] or "",
                                     party.state_code if party else "")
            no, inv_date = _source_identity(
                docs.get(c["source_document_id"]), c["source_item_key"])
            if inv_date is not None and inv_date > c["date"]:
                inv_date = None
            purchase = kind == gd.KIND_PURCHASE
            taxable, cgst, sgst, igst = gd.tally_ledger_lines(
                kind, [(r.name, r.code, r.debit, r.credit) for r in rows])
            derived = gd.derive_gst_lines(
                taxable_by_rate=taxable, cgst=cgst, sgst=sgst, igst=igst,
                items=[gd.DerivedItem(
                    hsn_sac=r.hsn_sac, unit=r.unit, qty=r.qty,
                    gst_rate=r.gst_rate, value=r.value)
                    for r in items[c["id"]]])
            status = gd.detail_status(
                kind=kind, has_lines=derived.complete, place=pos,
                party_registered=registered, invoice_no=no if purchase else None,
                invoice_date=inv_date if purchase else None)
            bind.execute(update, {
                "id": c["id"], "gstin": gstin or None, "pos": pos,
                "pno": no if purchase else None,
                "pdate": inv_date if purchase else None,
                "eno": None if purchase else no, "status": status})
            for x in derived.lines:
                bind.execute(insert, {
                    "org": c["org_id"], "co": c["company_id"],
                    "vid": c["id"], "n": x.line_no, "hsn": x.hsn_sac,
                    "rate": x.gst_rate, "tv": x.taxable_value, "igst": x.igst,
                    "cgst": x.cgst, "sgst": x.sgst, "cess": x.cess or ZERO,
                    "qty": x.qty, "uqc": x.uqc})
            counts[status] += 1
            counts["with_lines"] += bool(derived.lines)
        _log.info("plan 0018 A5: %d voucher(s) complete, %d incomplete "
                  "(%d with GST lines)", counts["complete"],
                  counts["incomplete"], counts["with_lines"])
    finally:
        _force()


def downgrade() -> None:
    """No-op: the data lives in columns/tables the schema migration drops."""
