"""Plan 0021 BE3 — the pure retention rules (``app.domain.retention``): the
plan's fixtures D1–D10, the backfill floor and the grace edge cases. No
database."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.domain import retention as r

TODAY = date(2026, 12, 15)
# C1's FYs 2016-17 … 2026-27, April start
FYS = [(date(y, 4, 1), date(y + 1, 3, 31)) for y in range(2016, 2027)]


def facts(*, status="bridged", has_original=True, last=None, discarded=None,
          changed=None):
    return r.Facts(has_original=has_original, status=status,
                   discarded_on=discarded, status_changed_on=changed,
                   last_voucher_date=last)


def rule(f, years=8):
    return r.retain_until(f, years=years, fy_rows=FYS)


# --- fy_end / add_years -----------------------------------------------------
def test_fy_end_uses_the_fy_row_that_contains_the_date():
    assert r.fy_end(date(2026, 6, 10), FYS) == date(2027, 3, 31)
    assert r.fy_end(date(2027, 3, 31), FYS) == date(2027, 3, 31)
    assert r.fy_end(date(2026, 4, 1), FYS) == date(2027, 3, 31)
    assert r.fy_end(date(2026, 3, 31), FYS) == date(2026, 3, 31)


def test_fy_end_without_a_row_follows_fy_start_defaulting_to_april():
    assert r.fy_end(date(2030, 5, 5), []) == date(2031, 3, 31)
    assert r.fy_end(date(2030, 2, 5), []) == date(2030, 3, 31)
    assert r.fy_end(date(2030, 4, 1), []) == date(2031, 3, 31)   # a start day
    jan = date(2020, 1, 1)                      # a calendar-year company
    assert r.fy_end(date(2030, 5, 5), [], jan) == date(2030, 12, 31)
    assert r.fy_end(date(2030, 12, 31), [], jan) == date(2030, 12, 31)
    # a date outside every row falls back too
    assert r.fy_end(date(2030, 5, 5), FYS) == date(2031, 3, 31)


def test_overlapping_fy_rows_take_the_latest_end():
    rows = [(date(2026, 4, 1), date(2027, 3, 31)),
            (date(2026, 10, 1), date(2027, 9, 30))]
    assert r.fy_end(date(2026, 11, 1), rows) == date(2027, 9, 30)


def test_add_years_keeps_day_and_month_and_clamps_29_feb():
    assert r.add_years(date(2027, 3, 31), 8) == date(2035, 3, 31)
    assert r.add_years(date(2028, 2, 29), 9) == date(2037, 2, 28)
    assert r.add_years(date(2028, 2, 29), 12) == date(2040, 2, 29)


# --- the plan's fixtures ----------------------------------------------------
def test_d1_one_posted_voucher():
    f = facts(last=date(2026, 6, 10))
    assert r.classify(f) == r.BOOKS
    assert rule(f, 8) == date(2035, 3, 31)
    assert rule(f, 12) == date(2039, 3, 31)


def test_d2_two_vouchers_use_the_latest_date():
    f = facts(last=max(date(2026, 3, 20), date(2026, 4, 2)))
    assert rule(f, 8) == date(2035, 3, 31)         # FY 2026-27, not 2025-26


def test_d3_ten_years_then_lowered_to_eight():
    f = facts(last=date(2016, 7, 1))
    assert rule(f, 10) == date(2027, 3, 31)
    assert rule(f, 8) == date(2025, 3, 31)
    # grace: the old date is far, so the new one lands on today + 7
    assert r.apply_grace(date(2027, 3, 31), date(2025, 3, 31),
                         TODAY) == date(2026, 12, 22)
    due = date(2026, 12, 22)
    assert not r.is_due(due, date(2026, 12, 21))
    assert r.is_due(due, date(2026, 12, 22))


def test_d4_discarded_is_short_for_30_days():
    f = facts(status="extracted", discarded=date(2026, 12, 1))
    assert r.classify(f) == r.SHORT
    assert rule(f) == date(2026, 12, 31)


def test_d5_failed_is_short_from_the_status_change():
    f = facts(status="failed", changed=date(2026, 12, 10))
    assert rule(f) == date(2027, 1, 9)


def test_d6_duplicate_requeued_and_rechecked():
    dup = facts(status="rejected_duplicate", changed=date(2026, 12, 10))
    assert r.classify(dup) == r.SHORT and rule(dup) == date(2027, 1, 9)
    assert r.classify(facts(status="queued")) is None           # re-queued
    assert r.classify(facts(status="reviewed")) is None         # Fix & re-check


def test_the_discard_date_wins_over_the_status_change():
    f = facts(status="failed", discarded=date(2026, 12, 1),
              changed=date(2026, 12, 10))
    assert rule(f) == date(2026, 12, 31)


def test_d7_d8_d9_are_holds():
    assert r.classify(facts(status="extracted")) is None            # D7
    assert r.classify(facts(status="reviewed")) is None
    assert r.classify(facts(status="bridged")) is None              # D8: no vouchers
    assert r.classify(facts(status="failed", has_original=False,
                            last=date(2026, 4, 1))) is None         # D9
    assert r.derive(facts(status="extracted"), years=8, fy_rows=FYS) is None


def test_vouchers_beat_discard_and_failure():
    assert r.classify(facts(status="failed", last=date(2026, 6, 1),
                            discarded=date(2026, 12, 1))) == r.BOOKS


def test_d10_a_voucher_re_dated_to_the_next_fy_moves_the_date_later():
    before = rule(facts(last=date(2026, 6, 10)))
    after = rule(facts(last=date(2027, 4, 2)))
    assert before == date(2035, 3, 31)
    assert after == date(2036, 3, 31)
    assert r.next_stamp(before, r.derive(facts(last=date(2027, 4, 2)), years=8,
                                         fy_rows=FYS),
                        today=date(2035, 3, 31)) == date(2036, 3, 31)


# --- grace ------------------------------------------------------------------
@pytest.mark.parametrize("old,new,expected", [
    (date(2026, 12, 18), date(2025, 1, 1), date(2026, 12, 18)),   # due in 3 d: kept
    (date(2026, 12, 22), date(2025, 1, 1), date(2026, 12, 22)),   # exactly +7: kept
    (date(2026, 12, 23), date(2025, 1, 1), date(2026, 12, 22)),   # +8 → +7
    (date(2030, 1, 1), date(2026, 12, 20), date(2026, 12, 22)),   # new before +7 → +7
    (date(2030, 1, 1), date(2026, 12, 25), date(2026, 12, 25)),   # new after +7
    (date(2030, 1, 1), date(2026, 12, 22), date(2026, 12, 22)),
    (date(2030, 1, 1), date(2031, 1, 1), date(2031, 1, 1)),       # raising
    (date(2030, 1, 1), date(2030, 1, 1), date(2030, 1, 1)),       # unchanged
    (date(2026, 12, 1), date(2025, 1, 1), date(2026, 12, 1)),     # already due
    (None, date(2025, 1, 1), date(2025, 1, 1)),                   # first stamp
])
def test_apply_grace(old, new, expected):
    assert r.apply_grace(old, new, TODAY) == expected


# --- floors -----------------------------------------------------------------
def test_backfill_floor_for_a_pre_0021_discard():
    f = facts(status="extracted", discarded=date(2026, 10, 1))
    assert rule(f) == date(2026, 10, 31)
    d = r.derive(f, years=8, fy_rows=FYS)
    assert r.sweep_floor(d.retain_until, TODAY) == date(2027, 1, 14)
    assert r.next_stamp(None, d, today=TODAY, mode="sweep") == date(2027, 1, 14)


def test_a_hook_never_makes_a_first_stamp_due_within_a_week():
    d = r.derive(facts(status="extracted", discarded=date(2026, 10, 1)),
                 years=8, fy_rows=FYS)
    assert r.next_stamp(None, d, today=TODAY, mode="hook") == date(2026, 12, 22)
    far = r.derive(facts(last=date(2026, 6, 1)), years=8, fy_rows=FYS)
    assert r.next_stamp(None, far, today=TODAY) == date(2035, 3, 31)


def test_a_stamped_document_follows_the_grace_rule_not_the_floor():
    d = r.derive(facts(last=date(2016, 7, 1)), years=8, fy_rows=FYS)
    assert r.next_stamp(date(2027, 3, 31), d, today=TODAY,
                        mode="sweep") == date(2026, 12, 22)


def test_a_hold_clears_the_stamp():
    assert r.next_stamp(date(2030, 1, 1), None, today=TODAY) is None


def test_is_due_is_inclusive_and_holds_are_never_due():
    assert r.is_due(TODAY, TODAY) and r.is_due(TODAY - timedelta(1), TODAY)
    assert not r.is_due(TODAY + timedelta(1), TODAY)
    assert not r.is_due(None, TODAY)


def test_ist_date_rolls_over_at_half_past_five():
    from datetime import datetime, timezone
    assert r.ist_date(datetime(2035, 3, 31, 18, 29, tzinfo=timezone.utc)) == (
        date(2035, 3, 31))
    assert r.ist_date(datetime(2035, 3, 31, 18, 30, tzinfo=timezone.utc)) == (
        date(2035, 4, 1))
