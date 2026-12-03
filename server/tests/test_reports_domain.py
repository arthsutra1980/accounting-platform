"""Plan 0014 step 1.2 — the pure report rules. No database."""
from __future__ import annotations

import uuid
from decimal import Decimal as D

import pytest

from app.domain import coa
from app.domain import reports as r

_SPECS = {g.name: g for g in coa.DEFAULT_GROUPS}
GROUPS = {n: r.Group(uuid.uuid4(), n, g.nature) for n, g in _SPECS.items()}


def _path(name):
    parent = _SPECS[name].parent
    return ((GROUPS[parent],) if parent else ()) + (GROUPS[name],)


def L(name, group, net, *, code=None, party=False):
    return r.LedgerNet(ledger_id=uuid.uuid4(), name=name, code=code,
                       net=D(net), path=_path(group), is_party=party)


def _fixture_a():
    """Plan 0014 Fixture A: the FY nets (Dr positive); S0002 nets to nothing."""
    sih = L("Stock-in-Hand", coa.GRP_STOCK_IN_HAND, "90000",
            code=coa.CODE_STOCK_IN_HAND)
    return sih, [
        sih,
        L("Opening Balance Difference", coa.GRP_CAPITAL, "-90000",
          code=coa.CODE_OPENING_DIFF),
        L("Purchase GST 18%", coa.GRP_PURCHASE, "190000"),
        L("Input CGST", coa.GRP_DUTIES_AND_TAXES, "17100"),
        L("Input SGST", coa.GRP_DUTIES_AND_TAXES, "17100"),
        L("Bharat Components", coa.GRP_CURRENT_LIABILITIES, "-224200",
          party=True),
        L("Acme Traders", coa.GRP_CURRENT_ASSETS, "254880", party=True),
        L("Sales GST 18%", coa.GRP_SALES, "-216000"),
        L("Output CGST", coa.GRP_DUTIES_AND_TAXES, "-19440"),
        L("Output SGST", coa.GRP_DUTIES_AND_TAXES, "-19440"),
        L("Cash", coa.GRP_CASH_IN_HAND, "0"),
    ]


def _tree(side):
    """``[(name, moved, amount, party_total, [(ledger, amount)], children)]``"""
    def node(g):
        return (g.name, g.moved, str(g.amount), str(g.party_total),
                [(x.name, str(x.amount)) for x in g.ledgers],
                [node(c) for c in g.children])
    return [node(g) for g in side.groups]


@pytest.mark.parametrize("root,nature,section", [
    (coa.GRP_SALES, "income", "revenue"),
    (coa.GRP_DIRECT_INCOMES, "income", "direct_incomes"),
    (coa.GRP_PURCHASE, "expense", "purchases"),
    (coa.GRP_DIRECT_EXPENSES, "expense", "direct_expenses"),
    (coa.GRP_INDIRECT_INCOMES, "income", "other_incomes"),
    (coa.GRP_INDIRECT_EXPENSES, "expense", "indirect_expenses"),
    ("Royalties", "income", "other_incomes"),
    ("Penalties", "expense", "indirect_expenses"),
    (coa.GRP_CURRENT_ASSETS, "asset", "assets"),
    (coa.GRP_LOANS_LIABILITY, "liability", "liabilities"),
    (coa.GRP_CAPITAL, "equity", "equity"),
    # the nature wins over a name
    (coa.GRP_SALES, "asset", "assets"),
])
def test_classify(root, nature, section):
    assert r.classify(root, nature) == section


def test_unknown_nature_is_an_integrity_error():
    with pytest.raises(r.ReportIntegrityError):
        r.classify("X", "mystery")


def test_natural_signs():
    for nature in ("income", "liability", "equity"):
        assert r.natural(D("-5"), nature) == D("5.00")
    for nature in ("asset", "expense"):
        assert r.natural(D("5"), nature) == D("5.00")
    assert str(r.natural(D("0.00"), "income")) == "0.00"


def test_fixture_a_profit_and_loss():
    _, nets = _fixture_a()
    p = r.profit_and_loss(nets, opening_stock=D("90000"),
                          closing_stock=D("112000"))
    assert [(x.name, str(x.amount)) for x in p.revenue.ledgers] == [
        ("Sales GST 18%", "216000.00")]
    assert (str(p.revenue.total), str(p.purchases.total), str(p.cogs),
            str(p.gross_profit), str(p.net_profit)) == (
        "216000.00", "190000.00", "168000.00", "48000.00", "48000.00")
    assert (str(p.gross_margin_pct), str(p.net_margin_pct)) == ("22.22",
                                                                "22.22")
    assert p.direct_incomes.total == 0 and p.indirect_expenses.ledgers == []


def test_pnl_formulas_use_every_section():
    nets = [
        L("S", coa.GRP_SALES, "-1000"), L("DI", coa.GRP_DIRECT_INCOMES, "-100"),
        L("P", coa.GRP_PURCHASE, "400"), L("DE", coa.GRP_DIRECT_EXPENSES, "50"),
        L("OI", coa.GRP_INDIRECT_INCOMES, "-30"),
        L("b rent", coa.GRP_INDIRECT_EXPENSES, "80"),
        L("Round Off", coa.GRP_INDIRECT_EXPENSES, "-0.01"),
        L("Cash", coa.GRP_CASH_IN_HAND, "600.01")]
    p = r.profit_and_loss(nets, opening_stock=D("10"), closing_stock=D("20"))
    assert str(p.cogs) == "440.00"                    # 10 + 400 + 50 − 20
    assert str(p.gross_profit) == "660.00"            # 1000 + 100 − 440
    assert str(p.net_profit) == "610.01"              # 660 + 30 − 79.99
    assert [(x.name, str(x.amount)) for x in p.indirect_expenses.ledgers] == [
        ("b rent", "80.00"), ("Round Off", "-0.01")]


def test_margins():
    assert str(r.margin_pct(D("1"), D("3"))) == "33.33"
    assert str(r.margin_pct(D("-0.125"), D("100"))) == "-0.13"
    assert r.margin_pct(D("5"), D("0")) is None
    assert r.margin_pct(D("5"), D("-1")) is None
    empty = r.profit_and_loss([], opening_stock=D("0"), closing_stock=D("0"))
    assert (str(empty.net_profit), empty.net_margin_pct) == ("0.00", None)


def test_guard_raises_when_nets_do_not_add_to_zero():
    nets = [L("Cash", coa.GRP_CASH_IN_HAND, "1.00")]
    with pytest.raises(r.ReportIntegrityError):
        r.profit_and_loss(nets, opening_stock=D("0"), closing_stock=D("0"))
    with pytest.raises(r.ReportIntegrityError):
        r.balance_sheet(nets, closing_stock=D("0"), stock_ledger=None)


def test_fixture_a_balance_sheet():
    sih, nets = _fixture_a()
    b = r.balance_sheet(nets, closing_stock=D("112000"), stock_ledger=sih)
    assert _tree(b.assets) == [
        ("Current Assets", False, "366880.00", "254880.00",
         [("Acme Traders", "254880.00")],
         [("Stock-in-Hand", False, "112000.00", "0.00",
           [("Stock-in-Hand", "112000.00")], [])]),
        ("Duties & Taxes", True, "34200.00", "0.00",
         [("Input CGST", "17100.00"), ("Input SGST", "17100.00")], [])]
    assert _tree(b.liabilities) == [
        ("Current Liabilities", False, "263080.00", "224200.00",
         [("Bharat Components", "224200.00")],
         [("Duties & Taxes", False, "38880.00", "0.00",
           [("Output CGST", "19440.00"), ("Output SGST", "19440.00")], [])])]
    assert _tree(b.equity) == [
        ("Capital Account", False, "90000.00", "0.00",
         [("Opening Balance Difference", "90000.00")], [])]
    assert (str(b.assets.total), str(b.liabilities.total), str(b.equity.total),
            str(b.current_profit), str(b.closing_stock),
            str(b.equity_and_liabilities_total), b.balanced,
            str(b.difference), str(b.opening_difference)) == (
        "401080.00", "263080.00", "90000.00", "48000.00", "112000.00",
        "401080.00", True, "0.00", "90000.00")
    stock_line = b.assets.groups[0].children[0].ledgers[0]
    assert (stock_line.source, stock_line.ledger_id) == ("stock_items",
                                                         sih.ledger_id)


def test_overdraft_and_customer_advance_move_to_liabilities():
    nets = [
        L("HDFC", coa.GRP_BANK_ACCOUNTS, "-10000"),
        L("Zed", coa.GRP_CURRENT_ASSETS, "-500", party=True),
        L("Machine", coa.GRP_FIXED_ASSETS, "10500"),
        L("Loan", coa.GRP_LOANS_LIABILITY, "-70"),
        L("Cash", coa.GRP_CASH_IN_HAND, "70")]
    b = r.balance_sheet(nets, closing_stock=D("0"), stock_ledger=None)
    # the side's own groups first, then moved nodes in DEFAULT_GROUPS order
    assert [(g.name, g.moved, str(g.amount), str(g.party_total))
            for g in b.liabilities.groups] == [
        ("Loans (Liability)", False, "70.00", "0.00"),
        ("Current Assets", True, "500.00", "500.00"),
        ("Bank Accounts", True, "10000.00", "0.00")]
    # a parent with only a child is kept, and carries the child's amount
    assert _tree(b.assets) == [
        ("Fixed Assets", False, "10500.00", "0.00",
         [("Machine", "10500.00")], []),
        ("Current Assets", False, "70.00", "0.00", [],
         [("Cash-in-Hand", False, "70.00", "0.00", [("Cash", "70.00")], [])])]
    assert b.balanced and str(b.assets.total) == "10570.00"


def test_debit_equity_moves_to_assets_and_stays_balanced():
    nets = [L("Capital", coa.GRP_CAPITAL, "40"),
            L("Opening Balance Difference", coa.GRP_CAPITAL, "10",
              code=coa.CODE_OPENING_DIFF),
            L("Loan", coa.GRP_LOANS_LIABILITY, "-50")]
    b = r.balance_sheet(nets, closing_stock=D("0"), stock_ledger=None)
    assert [(g.name, g.moved, str(g.amount)) for g in b.assets.groups] == [
        ("Capital Account", True, "50.00")]
    assert b.equity.groups == [] and b.balanced
    assert str(b.opening_difference) == "-10.00"


def test_stock_line_needs_no_journal_entries_and_replaces_the_net():
    sih = L("Stock-in-Hand", coa.GRP_STOCK_IN_HAND, "0",
            code=coa.CODE_STOCK_IN_HAND)
    # bought mid-year, nothing ever opened: the ledger has no entries
    nets = [L("P", coa.GRP_PURCHASE, "100"),
            L("Cash", coa.GRP_CASH_IN_HAND, "-100")]
    b = r.balance_sheet(nets, closing_stock=D("100"), stock_ledger=sih)
    assert str(b.assets.total) == "100.00" and str(b.current_profit) == "0.00"
    assert b.balanced
    # opening stock all sold: the journal net is not shown
    held = L("Stock-in-Hand", coa.GRP_STOCK_IN_HAND, "30",
             code=coa.CODE_STOCK_IN_HAND)
    b = r.balance_sheet([held, L("Capital", coa.GRP_CAPITAL, "-30")],
                        closing_stock=D("0"), stock_ledger=held)
    assert b.assets.groups == [] and str(b.current_profit) == "-30.00"
    assert b.balanced
    with pytest.raises(r.ReportIntegrityError):
        r.balance_sheet([], closing_stock=D("1"), stock_ledger=None)


def test_voucher_roles():
    ref = uuid.uuid4()
    role = r.voucher_role
    assert role(status="cancelled", is_cancel_contra=True,
                reverses=None) == "cancelled"
    assert role(status="posted", is_cancel_contra=True,
                reverses=None) == "cancel_contra"
    assert role(status="posted", is_cancel_contra=False,
                reverses=ref) == "reversal"
    assert role(status="posted", is_cancel_contra=False,
                reverses=None) == "normal"
