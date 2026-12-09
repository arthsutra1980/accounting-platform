"""Plan 0018 D2 — the pure reconciliation engine (``app.domain.gst_recon``):
one test per matching rule (D-C4), outcomes and flags (D-C5), books scope
(D-C3), action rules (D-C6) and the ITC summary (D-C7). Amounts hand-computed."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

import pytest

from app.domain import gst_recon as g

ACME = "27AAKCS1234M1Z3"
MAMTA = "22DFPPG1071A1Z2"


def line(taxable, igst="0", cgst="0", sgst="0", cess="0", rate="18"):
    return g.Line(rate=D(rate) if rate is not None else None,
                  taxable=D(taxable), igst=D(igst), cgst=D(cgst),
                  sgst=D(sgst), cess=D(cess))


def portal(row_no, no, d, *lines, gstin=ACME, doc_type=g.INVOICE, flags=()):
    return g.PortalInvoice(row_no=row_no, doc_type=doc_type,
                           supplier_gstin=gstin, doc_no=no, doc_date=d,
                           lines=tuple(lines), flags=tuple(flags))


def book(no, d, *lines, gstin=ACME, nature=g.PURCHASE, number=None):
    return g.BookDoc(voucher_id=uuid.uuid4(), nature=nature, date=d,
                     gstin=gstin, invoice_no=no, number=number,
                     lines=tuple(lines))


L100 = line("10000.00", igst="1800.00")


def only(results, outcome):
    return [r for r in results if r.outcome == outcome]


# --- matching rules -------------------------------------------------------------------
def test_exact_match_on_trimmed_upper_case_number():
    p = portal(1, " at/001 ", date(2026, 5, 5), L100)
    b = book("AT/001", date(2026, 5, 6), L100)
    [r] = g.match([p], [b])
    assert (r.outcome, r.match_kind, r.book, r.portal) == (
        g.MATCHED, g.EXACT, b, p)
    assert r.diffs == {k: D("0.00") for k in g.AMOUNTS}
    assert r.flags == ()


def test_normalised_match():
    p = portal(1, "MI-SALES/124", date(2026, 5, 28),
               line("44491.53", igst="8008.47"), gstin=MAMTA)
    b = book("MISALES124", date(2026, 5, 28),
             line("44491.53", igst="8008.47"), gstin=MAMTA)
    [r] = g.match([p], [b])
    assert (r.outcome, r.match_kind) == (g.MATCHED, g.NORMALISED)


def test_exact_beats_normalised_for_the_same_portal_doc():
    p = portal(1, "AT/001", date(2026, 5, 5), L100)
    norm = book("AT-001", date(2026, 5, 1), L100)
    exact = book("AT/001", date(2026, 5, 9), L100)
    rs = g.match([p], [norm, exact])
    [pair] = [r for r in rs if r.portal]
    assert pair.book is exact and pair.match_kind == g.EXACT
    assert only(rs, g.MISSING_IN_PORTAL)[0].book is norm


def test_tolerance_edges_per_head():
    p = portal(1, "AT/001", date(2026, 5, 5), L100)
    one = book("AT/001", date(2026, 5, 5), line("10001.00", igst="1801.00"))
    [r] = g.match([p], [one])
    assert r.outcome == g.MATCHED                     # ₹1.00 each = equal
    assert r.diffs["taxable"] == D("1.00") and r.diffs["igst"] == D("1.00")
    over = book("AT/001", date(2026, 5, 5), line("10000.00", igst="1801.01"))
    [r] = g.match([p], [over])
    assert r.outcome == g.AMOUNT_MISMATCH and r.diffs["igst"] == D("1.01")
    [r] = g.match([p], [over], g.Config(tolerance=D("2.00")))
    assert r.outcome == g.MATCHED
    [r] = g.match([p], [one], g.Config(tolerance=D("0")))
    assert r.outcome == g.AMOUNT_MISMATCH


def test_amount_off_by_five_rupees_is_a_mismatch_with_signed_diffs():
    p = portal(1, "VC/2026/07", date(2026, 5, 12), line("20000", igst="3600"))
    b = book("VC/2026/07", date(2026, 5, 12), line("20000", igst="3605"))
    [r] = g.match([p], [b])
    assert r.outcome == g.AMOUNT_MISMATCH
    assert r.diffs == {"taxable": D("0.00"), "igst": D("5.00"),
                       "cgst": D("0.00"), "sgst": D("0.00"),
                       "cess": D("0.00")}             # book − portal


def test_suggested_within_tolerance_and_date_window():
    p = portal(1, "AT/9", date(2026, 5, 10), L100)
    b = book("XX-1", date(2026, 5, 17), line("10000.00", igst="1800.90"))
    [r] = g.match([p], [b])
    assert (r.outcome, r.match_kind) == (g.SUGGESTED, g.SUGGESTED)
    assert r.diffs["igst"] == D("0.90")


@pytest.mark.parametrize("b_date,b_igst", [
    (date(2026, 5, 18), "1800.00"),        # 8 days > 7
    (date(2026, 5, 2), "1800.00"),         # 8 days before
    (date(2026, 5, 10), "1801.01"),        # tax gap 1.01 > 1.00
])
def test_no_suggestion_outside_window_or_tolerance(b_date, b_igst):
    p = portal(1, "AT/9", date(2026, 5, 10), L100)
    b = book("XX-1", b_date, line("10000.00", igst=b_igst))
    rs = g.match([p], [b])
    assert sorted(r.outcome for r in rs) == [g.MISSING_IN_BOOKS,
                                             g.MISSING_IN_PORTAL]


def test_suggestion_window_is_configurable_and_needs_same_gstin():
    p = portal(1, "AT/9", date(2026, 5, 10), L100)
    b = book("XX-1", date(2026, 5, 20), L100)
    assert g.match([p], [b], g.Config(date_window_days=10))[0].outcome == \
        g.SUGGESTED
    other = book("XX-1", date(2026, 5, 10), L100, gstin=MAMTA)
    assert {r.outcome for r in g.match([p], [other])} == {
        g.MISSING_IN_BOOKS, g.MISSING_IN_PORTAL}


def test_suggestion_picks_the_closest_candidate():
    p = portal(1, "AT/9", date(2026, 5, 10), L100)
    far = book("A", date(2026, 5, 13), L100)
    near = book("B", date(2026, 5, 11), L100)
    pair = [r for r in g.match([p], [far, near]) if r.portal][0]
    assert pair.book is near


def test_each_voucher_and_portal_row_used_once():
    p1 = portal(1, "AT/001", date(2026, 5, 5), L100)
    p2 = portal(2, "AT-001", date(2026, 5, 5), L100)    # same normalised no.
    b = book("AT/001", date(2026, 5, 5), L100)
    rs = g.match([p1, p2], [b])
    assert [r.outcome for r in rs] == [g.MATCHED, g.MISSING_IN_BOOKS]
    assert rs[0].portal is p1
    # both portal docs flagged as duplicates, and the pair too
    assert g.DUPLICATE_IN_PORTAL in rs[0].flags
    assert g.DUPLICATE_IN_PORTAL in rs[1].flags
    # one voucher never pairs with two documents (no suggestion for p2)
    assert sum(1 for r in rs if r.book is b) == 1


def test_duplicate_in_books():
    p = portal(1, "AT/001", date(2026, 5, 5), L100)
    b1 = book("AT/001", date(2026, 5, 5), L100, number="P0001")
    b2 = book("at-001", date(2026, 5, 6), L100, number="P0002")
    rs = g.match([p], [b1, b2])
    pair = [r for r in rs if r.portal][0]
    assert pair.book is b1 and g.DUPLICATE_IN_BOOKS in pair.flags
    [orphan] = only(rs, g.MISSING_IN_PORTAL)
    assert orphan.book is b2 and orphan.flags == (g.DUPLICATE_IN_BOOKS,)


def test_period_mismatch_when_months_differ():
    p = portal(1, "AT/001", date(2026, 4, 30), L100)
    b = book("AT/001", date(2026, 5, 2), L100)
    [r] = g.match([p], [b])
    assert r.outcome == g.MATCHED and r.flags == (g.PERIOD_MISMATCH,)


def test_portal_flags_carry_to_results_in_contract_order():
    p = portal(1, "AT/002", date(2026, 5, 9), line("5000", igst="900",
                                                    rate=None),
               flags=(g.RATE_DERIVED,))
    rs = g.match([p], [])
    assert rs[0].outcome == g.MISSING_IN_BOOKS
    assert rs[0].flags == (g.RATE_DERIVED,)


def test_debit_notes_match_portal_credit_notes_only():
    cn = portal(1, "ACN-5", date(2026, 5, 20), line("1000", igst="180"),
                doc_type=g.CREDIT_NOTE)
    inv = portal(2, "ACN-5", date(2026, 5, 20), line("1000", igst="180"))
    dn = book("ACN-5", date(2026, 5, 21), line("1000", igst="180"),
              nature=g.DEBIT_NOTE)
    pur = book("ACN-5", date(2026, 5, 21), line("1000", igst="180"))
    rs = g.match([cn, inv], [dn, pur])
    by_portal = {r.portal.row_no: r for r in rs if r.portal}
    assert by_portal[1].book is dn and by_portal[1].outcome == g.MATCHED
    assert by_portal[2].book is pur and by_portal[2].outcome == g.MATCHED


def test_unmatched_orphans_and_counts():
    p = portal(1, "X1", date(2026, 5, 1), L100,
               flags=(g.UNREADABLE,))
    b = book("Y1", date(2026, 5, 25), L100)
    rs = g.match([p], [b])
    assert [r.outcome for r in rs] == [g.MISSING_IN_BOOKS, g.MISSING_IN_PORTAL]
    c = g.counts(rs, [p])
    assert c == {"matched": 0, "amount_mismatch": 0, "missing_in_portal": 1,
                 "missing_in_books": 1, "suggested": 0, "unreadable": 1,
                 "total": 2}


# --- books scope (D-C3) ----------------------------------------------------------------
def test_books_scope_includes_previous_two_months_not_matched_before():
    may = book("M", date(2026, 5, 10), L100)
    april = book("A", date(2026, 4, 30), L100)
    march = book("MR", date(2026, 3, 1), L100)
    feb = book("F", date(2026, 2, 28), L100)
    matched_april = book("A2", date(2026, 4, 2), L100)
    june = book("J", date(2026, 6, 1), L100)
    no_gstin = book("N", date(2026, 5, 3), L100, gstin="")
    got = g.select_books(
        [may, april, march, feb, matched_april, june, no_gstin],
        period_from=date(2026, 5, 1), period_to=date(2026, 5, 31),
        matched_before={matched_april.voucher_id})
    assert got == [march, april, may]
    # quarter Q1 (Apr–Jun) looks back to Feb–Mar
    assert g.scope_start(date(2026, 4, 1)) == date(2026, 2, 1)
    assert g.scope_start(date(2027, 1, 1)) == date(2026, 11, 1)


# --- config ---------------------------------------------------------------------------
def test_config_parse_and_limits():
    assert g.parse_config(None, None) == g.Config(D("1.00"), 7)
    assert g.parse_config("2.5", "10") == g.Config(D("2.50"), 10)
    assert g.parse_config("", " ").as_dict() == {"tolerance": "1.00",
                                                "date_window_days": 7}
    for tol, win in (("-1", None), ("100.01", None), ("abc", None),
                     (None, "32"), (None, "-1"), (None, "1.5")):
        with pytest.raises(g.ConfigError):
            g.parse_config(tol, win)


# --- action rules (D-C6) ---------------------------------------------------------------
@pytest.mark.parametrize("outcome,action", [
    (g.MATCHED, g.ACCEPT), (g.AMOUNT_MISMATCH, g.REJECT),
    (g.MISSING_IN_BOOKS, g.ACCEPT), (g.MATCHED, g.RESOLVE),
    (g.MATCHED, g.IGNORE), (g.SUGGESTED, g.LINK), (g.MATCHED, g.LINK),
    (g.AMOUNT_MISMATCH, g.LINK), (g.MISSING_IN_PORTAL, g.LINK)])
def test_wrong_action_for_outcome_is_refused(outcome, action):
    with pytest.raises(g.ActionRefused):
        g.check_action(outcome, action, note="n", voucher_id=uuid.uuid4())


@pytest.mark.parametrize("outcome,action", [
    (g.SUGGESTED, g.ACCEPT), (g.SUGGESTED, g.REJECT),
    (g.AMOUNT_MISMATCH, g.RESOLVE), (g.MISSING_IN_PORTAL, g.IGNORE),
    (g.SUGGESTED, g.RESOLVE), (g.MISSING_IN_BOOKS, g.LINK)])
def test_allowed_actions(outcome, action):
    g.check_action(outcome, action, note="checked", voucher_id=uuid.uuid4())


def test_resolve_ignore_need_a_note_and_link_a_voucher():
    with pytest.raises(g.ActionInvalid):
        g.check_action(g.AMOUNT_MISMATCH, g.RESOLVE, note="  ",
                       voucher_id=None)
    with pytest.raises(g.ActionInvalid):
        g.check_action(g.MISSING_IN_BOOKS, g.LINK, note=None, voucher_id=None)
    with pytest.raises(g.ActionInvalid):
        g.check_action(g.SUGGESTED, "approve", note=None, voucher_id=None)


def test_link_refusals():
    p = portal(1, "AT/9", date(2026, 5, 10), L100)
    ok = book("Z", date(2026, 3, 1), L100)
    assert g.link_refusal(p, ok, set()) is None
    assert "already matched" in g.link_refusal(p, ok, {ok.voucher_id})
    assert "GSTIN" in g.link_refusal(p, book("Z", date(2026, 5, 1), L100,
                                             gstin=MAMTA), set())
    assert "credit note" in g.link_refusal(
        p, book("Z", date(2026, 5, 1), L100, nature=g.DEBIT_NOTE), set())


# --- ITC summary (D-C7) ----------------------------------------------------------------
def _saved(rs):
    return [g.Result(**{**r.__dict__, "id": uuid.uuid4()}) for r in rs]


def test_summary_buckets_lower_of_and_signs():
    matched_p = portal(1, "AT/001", date(2026, 5, 5),
                       line("10000", igst="1800"))
    matched_b = book("AT/001", date(2026, 5, 5), line("10000", igst="1800.80"))
    mism_p = portal(2, "VC/7", date(2026, 5, 12), line("20000", cgst="1800",
                                                       sgst="1800"))
    mism_b = book("VC/7", date(2026, 5, 12), line("20000", cgst="1805",
                                                  sgst="1795"))
    only_portal = portal(3, "K/93", date(2026, 5, 8), line("7499.95",
                                                           cgst="674.99",
                                                           sgst="674.99"))
    only_book = book("Q/1", date(2026, 5, 25), line("500", igst="90"))
    cn_p = portal(4, "ACN-5", date(2026, 5, 20), line("1000", igst="180"),
                  doc_type=g.CREDIT_NOTE)
    dn_b = book("ACN-5", date(2026, 5, 21), line("1000", igst="179.50"),
                nature=g.DEBIT_NOTE)
    rs = _saved(g.match([matched_p, mism_p, only_portal, cn_p],
                        [matched_b, mism_b, only_book, dn_b]))
    s = g.summary(rs, {}, {})
    z = D("0.00")
    # books: 1800.80 − 179.50 + 90 = 1711.30 IGST; CGST/SGST 1805 / 1795
    assert s["itc_books"] == {"igst": D("1711.30"), "cgst": D("1805.00"),
                              "sgst": D("1795.00"), "cess": z}
    # portal: 1800 − 180 = 1620; CGST/SGST 1800 + 674.99
    assert s["itc_portal"] == {"igst": D("1620.00"), "cgst": D("2474.99"),
                               "sgst": D("2474.99"), "cess": z}
    # eligible: lower of 1800 / 1800.80 = 1800; note lower of −180 / −179.50
    assert s["eligible"] == {"igst": D("1620.00"), "cgst": z, "sgst": z,
                             "cess": z}
    assert s["mismatch"] == {"igst": z, "cgst": D("5.00"), "sgst": D("5.00"),
                             "cess": z}
    assert s["at_risk"] == {"igst": D("90.00"), "cgst": z, "sgst": z,
                            "cess": z}
    assert s["not_in_books"] == {"igst": z, "cgst": D("674.99"),
                                 "sgst": D("674.99"), "cess": z}


def test_summary_suggested_accept_reject_and_link():
    sp = portal(1, "AT/9", date(2026, 5, 10), line("10000", igst="1800"))
    sb = book("XX-1", date(2026, 5, 12), line("10000", igst="1800.50"))
    lp = portal(2, "LATE/1", date(2026, 5, 3), line("1000", igst="180"))
    lb = book("OTHER", date(2026, 5, 30), line("1000", igst="200"))
    rs = _saved(g.match([sp, lp], [sb, lb]))
    sugg = next(r for r in rs if r.outcome == g.SUGGESTED)
    orphan_p = next(r for r in rs if r.outcome == g.MISSING_IN_BOOKS)
    orphan_b = next(r for r in rs if r.outcome == g.MISSING_IN_PORTAL)
    z = D("0.00")

    open_ = g.summary(rs, {}, {})
    assert open_["eligible"]["igst"] == z
    assert open_["at_risk"]["igst"] == D("2000.50")     # 1800.50 + 200
    assert open_["not_in_books"]["igst"] == D("1980.00")

    accepted = {sugg.id: g.SavedAction(sugg.id, g.ACCEPT)}
    s = g.summary(rs, accepted, {})
    assert s["eligible"]["igst"] == D("1800.00")
    assert s["at_risk"]["igst"] == D("200.00")

    rejected = {sugg.id: g.SavedAction(sugg.id, g.REJECT)}
    assert g.summary(rs, rejected, {}) == open_

    linked = {**accepted,
              orphan_p.id: g.SavedAction(orphan_p.id, g.LINK, lb.voucher_id)}
    s = g.summary(rs, linked, {orphan_p.id: lb})
    assert s["eligible"]["igst"] == D("1980.00")         # 1800 + min(180,200)
    assert s["at_risk"]["igst"] == z                     # lb paired by link
    assert s["not_in_books"]["igst"] == z
    states = g.current_states([g.SavedAction(orphan_p.id, g.LINK,
                                             lb.voucher_id)])
    assert g.effective_state(orphan_b, states, {lb.voucher_id}) == g.LINK
    assert g.taken_vouchers(rs, states) == {sb.voucher_id, lb.voucher_id}
    # a later action replaces the link
    later = g.current_states([
        g.SavedAction(orphan_p.id, g.LINK, lb.voucher_id),
        g.SavedAction(orphan_p.id, g.IGNORE)])
    assert later[orphan_p.id].action == g.IGNORE
    assert g.summary(rs, later, {orphan_p.id: lb})["eligible"]["igst"] == z
