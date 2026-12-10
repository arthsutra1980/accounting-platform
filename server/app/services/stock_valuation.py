"""Stock valuation + movements (plan 0012 BE3, ADR-0030).

Every quantity and value is a sum over the immutable ``stock_entries`` (P4):

  * ``stock_valuation(fy, as_of, item_ids)`` — periodic weighted average per FY
    (``app.domain.stock.valuation``) from ONE aggregate statement. Read by the
    Stock page (S1), FY close (BE7) and, later, P&L / Balance sheet (plan 0013).
  * ``stock_report`` — the S1 object: items + valuation + usage flags in three
    statements, whatever the number of items.
  * ``stock_movements`` — S7: opening row, the FY's non-opening rows in a date
    range with a running balance, closing qty.
  * ``counted_items`` / ``not_counted`` / ``closing_stock_value`` — THE rule for
    what stock is worth (plan 0014 D3), shared by FY close and the reports so
    the P&L equals what close credits to Retained Earnings.

ORM-free (P3); runs in the request's RLS-scoped transaction.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Collection, Dict, Iterator, List, Mapping, Optional, Tuple

from app.domain import stock as sd
from app.domain.money import ZERO
from app.ports import dto
from app.ports.stock_repo import StockRepo
# resolve_as_of / today_ist live in fy_dates; re-exported for existing callers.
from app.services.fy_dates import parse_date as _parse_date
from app.services.fy_dates import QueryInputError, resolve_as_of, today_ist

MOVEMENTS_CAP = 5000
TOO_MANY = "Too many entries for one page; choose a shorter date range"

# A bad as_of / date range (→ 422).
StockQueryError = QueryInputError


def stock_valuation(stock_repo: StockRepo, fy: dto.FinancialYear, as_of: date,
                    item_ids: Optional[Collection[uuid.UUID]] = None
                    ) -> Dict[uuid.UUID, sd.Valuation]:
    """``{item_id: Valuation}`` as at ``as_of`` in ``fy`` (one statement).
    Items with no rows in the FY are absent (all zero)."""
    out: Dict[uuid.UUID, sd.Valuation] = {}
    for t in stock_repo.totals(fy.id, as_of=as_of, item_ids=item_ids):
        out[t.stock_item_id] = sd.valuation(
            open_qty=t.open_qty, open_value=t.open_value, pur_qty=t.pur_qty,
            pur_value=t.pur_value, sold_qty=-t.sales_qty)
    return out


def counted_items(vals: Mapping[uuid.UUID, sd.Valuation]
                  ) -> Iterator[Tuple[uuid.UUID, sd.Valuation]]:
    """The items whose stock has a value: ``close_qty > 0`` and
    ``close_value >= 0``."""
    for iid, v in vals.items():
        if v.close_qty > 0 and v.close_value >= 0:
            yield iid, v


def not_counted(vals: Mapping[uuid.UUID, sd.Valuation]
                ) -> List[Tuple[uuid.UUID, Decimal]]:
    """``[(item_id, close_qty)]`` for items below zero (they count ₹0)."""
    return [(iid, v.close_qty) for iid, v in vals.items() if v.close_qty < 0]


def counted_value(vals: Mapping[uuid.UUID, sd.Valuation]) -> Decimal:
    """Σ ``close_value`` over ``counted_items``."""
    return sum((v.close_value for _, v in counted_items(vals)), ZERO)


def closing_stock_value(stock_repo: StockRepo, fy: dto.FinancialYear,
                        as_of: date) -> Decimal:
    """What the stock is worth at ``as_of`` in ``fy`` (one statement)."""
    return counted_value(stock_valuation(stock_repo, fy, as_of))


_EMPTY = sd.valuation()


def item_dict(item: dto.StockItem, val: Optional[sd.Valuation], *,
              used: bool) -> dict:
    """One S1 ``items[]`` row."""
    v = val or _EMPTY
    return {
        "id": str(item.id), "name": item.name, "unit": item.unit,
        "group_id": str(item.group_id) if item.group_id else None,
        "group_name": item.group_name,
        "hsn_sac": item.hsn_sac, "gst_rate": sd.fmt_gst(item.gst_rate),
        "cess_rate": sd.fmt_gst(item.cess_rate),          # plan 0018 E-C4
        "reorder_level": (sd.fmt_qty(item.reorder_level)
                          if item.reorder_level is not None else None),
        "open_qty": sd.fmt_qty(v.open_qty),
        "open_value": sd.fmt_money(v.open_value),
        "pur_qty": sd.fmt_qty(v.pur_qty), "pur_value": sd.fmt_money(v.pur_value),
        "sold_qty": sd.fmt_qty(v.sold_qty),
        "close_qty": sd.fmt_qty(v.close_qty),
        "avg_cost": sd.fmt_rate(v.avg_cost) if v.avg_cost is not None else None,
        "close_value": sd.fmt_money(v.close_value),
        "status": sd.status(v.close_qty, item.reorder_level),
        "can_edit_unit": not used, "can_delete": not used,
    }


def one_item(stock_repo: StockRepo, item: dto.StockItem,
             fy: dto.FinancialYear, as_of: date) -> dict:
    vals = stock_valuation(stock_repo, fy, as_of, [item.id])
    used = item.id in stock_repo.used_item_ids(item.company_id, [item.id])
    return item_dict(item, vals.get(item.id), used=used)


def stock_report(stock_repo: StockRepo, company_id: uuid.UUID,
                 fy: dto.FinancialYear, as_of: date, *,
                 group_ids: Optional[Collection[uuid.UUID]] = None) -> dict:
    """The S1 ``stock`` object — three statements (items, totals, usage).
    ``group_ids`` limits the items (and so the totals) to those groups."""
    items = [i for i in stock_repo.list_items(company_id)
             if group_ids is None or i.group_id in group_ids]
    vals = stock_valuation(stock_repo, fy, as_of)
    used = stock_repo.used_item_ids(company_id)
    rows = [item_dict(i, vals.get(i.id), used=i.id in used) for i in items]
    tot_open = sum((vals[i.id].open_value for i in items if i.id in vals), ZERO)
    tot_pur = sum((vals[i.id].pur_value for i in items if i.id in vals), ZERO)
    tot_close = sum((vals[i.id].close_value for i in items if i.id in vals),
                    ZERO)
    return {
        "fy_id": str(fy.id), "fy_label": fy.label, "as_of": as_of.isoformat(),
        "units": list(sd.UNITS), "items": rows,
        "totals": {"open_value": sd.fmt_money(tot_open),
                   "pur_value": sd.fmt_money(tot_pur),
                   "close_value": sd.fmt_money(tot_close)},
        "negative_count": sum(1 for r in rows if r["status"] == "negative"),
    }


def stock_movements(stock_repo: StockRepo, item: dto.StockItem,
                    fy: dto.FinancialYear, *, date_from: Optional[str],
                    date_to: Optional[str]) -> dict:
    """S7 — opening row (Σ opening rows + net movement before ``from``), the
    FY's non-opening rows dated ``from..to`` with a running balance, closing."""
    d_from = _parse_date(date_from, "from") if date_from else fy.start_date
    d_to = _parse_date(date_to, "to") if date_to else fy.end_date
    for d, name in ((d_from, "from"), (d_to, "to")):
        if not (fy.start_date <= d <= fy.end_date):
            raise StockQueryError(
                f"{name} must lie in {fy.label} ({fy.start_date.isoformat()} "
                f"to {fy.end_date.isoformat()})")
    if d_from > d_to:
        raise StockQueryError("from must not be after to")
    opening = stock_repo.net_qty_before(item.id, fy.id, d_from)
    rows = stock_repo.movements(item.id, fy.id, date_from=d_from, date_to=d_to,
                                limit=MOVEMENTS_CAP + 1)
    if len(rows) > MOVEMENTS_CAP:
        raise StockQueryError(TOO_MANY)
    balance = opening
    out: List[dict] = []
    for r in rows:
        balance += r.qty
        out.append({
            "date": r.entry_date.isoformat(),
            "voucher_id": str(r.voucher_id), "voucher_number": r.voucher_number,
            "voucher_type": r.voucher_type_name, "party": r.party_name,
            "qty_in": sd.fmt_qty(r.qty if r.qty > 0 else Decimal(0)),
            "qty_out": sd.fmt_qty(-r.qty if r.qty < 0 else Decimal(0)),
            "value": sd.fmt_money(abs(r.value)), "is_contra": r.is_contra,
            "balance_qty": sd.fmt_qty(balance)})
    return {"item": {"id": str(item.id), "name": item.name, "unit": item.unit},
            "fy_id": str(fy.id), "from": d_from.isoformat(),
            "to": d_to.isoformat(), "opening_qty": sd.fmt_qty(opening),
            "rows": out, "closing_qty": sd.fmt_qty(balance)}


def stock_checks(stock_repo: StockRepo, fy: dto.FinancialYear, on: date,
                 lines: List[tuple], action: str = "sale") -> List[dict]:
    """S5 ``stock_checks`` for a SALES entry (or, with ``action="return"``, a
    debit note's purchase return): one row per distinct item, as at the entry
    date (posted rows dated ≤ ``on``, this entry's qty taken out).
    ``lines`` = [(StockItem-like with id/name/unit, qty)]. One query."""
    order: List[uuid.UUID] = []
    want: Dict[uuid.UUID, Decimal] = {}
    facts: Dict[uuid.UUID, object] = {}
    for item, qty in lines:
        if item.id not in want:
            order.append(item.id)
            want[item.id] = Decimal(0)
            facts[item.id] = item
        want[item.id] += qty
    if not order:
        return []
    held = {t.stock_item_id: t.open_qty + t.pur_qty + t.sales_qty
            for t in stock_repo.totals(fy.id, as_of=on, item_ids=order)}
    out = []
    for iid in order:
        it = facts[iid]
        before = held.get(iid, Decimal(0))
        after = before - want[iid]
        warn = after < 0
        out.append({
            "stock_item_id": str(iid), "name": it.name,
            "qty_before": sd.fmt_qty(before), "qty_after": sd.fmt_qty(after),
            "status": "warn" if warn else "ok",
            "message": (f"{it.name} would be {_plain(-after)} {it.unit} "
                        f"below zero after this {action}." if warn else None)})
    return out


def return_shortfall(stock_repo: StockRepo, fy: dto.FinancialYear, on: date,
                     lines: List[tuple]) -> Optional[str]:
    """Plan 0018 B-C5: the message of the first item a purchase return would
    take below zero at ``on``, else None (a refusal, unlike a sale's warning)."""
    for row in stock_checks(stock_repo, fy, on, lines, action="return"):
        if row["status"] == "warn":
            return row["message"]
    return None


def _plain(q: Decimal) -> str:
    """A quantity without trailing zeros: 2.000 → "2", 1.500 → "1.5"."""
    t = sd.fmt_qty(q)
    return t.rstrip("0").rstrip(".") if "." in t else t
