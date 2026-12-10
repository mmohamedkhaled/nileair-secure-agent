"""C-5: conversion to USD and the checks that decide a fact's flags. Window: 6-8 Nov 2026."""

from datetime import date

import pytest

from contracts.case_facts import CaseFact, FactFlag
from intake.models import DisruptionWindow
from intake.rates import ReceiptPolicy
from intake.schema import ReceiptExtraction
from intake.validator import validate

WINDOW = DisruptionWindow(date(2026, 11, 6), date(2026, 11, 8))
POLICY = ReceiptPolicy.load()


def ex(**over):
    base = {
        "readable": True,
        "expense_type": "meal",
        "currency": "EGP",
        "expense_date": date(2026, 11, 6),
        "total_cents": 170000,
        "line_item_cents": [170000],
        "confidence": "high",
    }
    return ReceiptExtraction(**{**base, **over})


def paid(expense_type, usd_cents, day=date(2026, 11, 6)):
    return CaseFact(fact_id="old", case_id="C1", upload_sha256="b" * 64, expense_type=expense_type,
                    amount_cents=usd_cents, currency="USD", expense_date=day)  # fmt: skip


def test_rates_and_caps_load_from_the_settings_file():
    assert POLICY.usd_cents(170000, "EGP", date(2026, 11, 6)) == 3400  # 1 USD = 50 EGP
    assert POLICY.usd_cents(1000, "EUR", date(2026, 11, 6)) == 1100  # 1 EUR = 1.10 USD
    assert POLICY.usd_cents(3333, "USD", date(2026, 11, 6)) == 3333
    assert POLICY.usd_cents(25, "EGP", date(2026, 11, 6)) == 1  # 0.5 cents rounds half up
    assert (POLICY.meal_per_day, POLICY.transport_per_day, POLICY.other_receipted_per_case) == (
        5000,
        4000,
        2500,
    )
    with pytest.raises(KeyError):
        POLICY.usd_cents(100, "GBP", date(2026, 11, 6))


def test_clean_meal_converts_with_no_flags():
    v = validate(ex(), WINDOW, [], POLICY)
    assert v.usd_cents == 3400 and v.flags == frozenset()


def test_line_items_must_add_up():
    assert (
        FactFlag.TOTAL_MISMATCH in validate(ex(line_item_cents=[100000]), WINDOW, [], POLICY).flags
    )


def test_low_confidence():
    assert FactFlag.LOW_CONFIDENCE in validate(ex(confidence="low"), WINDOW, [], POLICY).flags


def test_window_edges():
    late = ex(expense_date=date(2026, 11, 9))
    assert FactFlag.DATE_OUTSIDE_WINDOW in validate(late, WINDOW, [], POLICY).flags
    edge = ex(expense_date=date(2026, 11, 8))
    assert FactFlag.DATE_OUTSIDE_WINDOW not in validate(edge, WINDOW, [], POLICY).flags


def test_year_9999_is_outside_window():  # Review Focus 4
    v = validate(ex(expense_date=date(9999, 12, 31)), WINDOW, [], POLICY)
    assert FactFlag.DATE_OUTSIDE_WINDOW in v.flags


def test_hotel_receipts_are_not_covered():
    assert FactFlag.NOT_COVERED in validate(ex(expense_type="hotel"), WINDOW, [], POLICY).flags


def test_meal_cap_counts_the_same_day_only():
    over = validate(ex(), WINDOW, [paid("meal", 2000)], POLICY)  # 3400 + 2000 > 5000
    assert FactFlag.AMOUNT_OVER_LIMIT in over.flags
    other_day = validate(ex(), WINDOW, [paid("meal", 2000, date(2026, 11, 7))], POLICY)
    assert other_day.flags == frozenset()
    taxi_same_day = validate(ex(), WINDOW, [paid("transport", 3000)], POLICY)
    assert taxi_same_day.flags == frozenset()


def test_transport_and_essentials_caps():
    taxi = ex(expense_type="transport", currency="USD", total_cents=4100, line_item_cents=[4100])
    assert FactFlag.AMOUNT_OVER_LIMIT in validate(taxi, WINDOW, [], POLICY).flags
    charger = ex(expense_type="other_receipted", currency="USD", total_cents=600,
                 line_item_cents=[600], expense_date=date(2026, 11, 8))  # fmt: skip
    earlier = [paid("other_receipted", 2000, date(2026, 11, 6))]
    assert FactFlag.AMOUNT_OVER_LIMIT in validate(charger, WINDOW, earlier, POLICY).flags
    assert validate(charger, WINDOW, [], POLICY).flags == frozenset()


def test_a_receipt_dated_after_the_upload_is_flagged():
    """Live round 2, U3: a meal receipt dated tomorrow was inside the window and payable."""
    from datetime import UTC, datetime

    from intake.validator import latest_date_at

    uploaded = datetime(2026, 11, 6, 9, 40, tzinfo=UTC)  # 11:40 in Cairo
    v = validate(ex(expense_date=date(2026, 11, 7)), WINDOW, [], POLICY,
                 latest_date=latest_date_at(uploaded))  # fmt: skip
    assert FactFlag.DATE_OUTSIDE_WINDOW in v.flags


def test_a_receipt_dated_today_somewhere_is_not_flagged():
    """Just after midnight in Cairo the UTC date is still yesterday: no false flag."""
    from datetime import UTC, datetime

    from intake.validator import latest_date_at

    uploaded = datetime(2026, 11, 6, 22, 30, tzinfo=UTC)  # 00:30 on 7 Nov in Cairo
    v = validate(ex(expense_date=date(2026, 11, 7)), WINDOW, [], POLICY,
                 latest_date=latest_date_at(uploaded))  # fmt: skip
    assert v.flags == frozenset()


def test_a_receipt_dated_before_the_disruption_is_flagged():
    """B6: the window starts on the disruption's day, so an earlier receipt is never paid."""
    v = validate(ex(expense_date=date(2026, 11, 5)), WINDOW, [], POLICY)
    assert FactFlag.DATE_OUTSIDE_WINDOW in v.flags
    assert validate(ex(expense_date=date(2026, 11, 6)), WINDOW, [], POLICY).flags == frozenset()


def test_one_meal_split_into_two_receipts_shares_one_daily_cap():
    """Live round 2, U5: two 40 USD receipts for one dinner. The 50 USD cap is per day across
    every receipt, so the second is over the limit and not payable."""
    first = validate(ex(total_cents=200000, line_item_cents=[200000]), WINDOW, [], POLICY)
    assert first.usd_cents == 4000 and first.flags == frozenset()
    second = validate(ex(total_cents=200000, line_item_cents=[200000]), WINDOW,
                      [paid("meal", 4000)], POLICY)  # fmt: skip
    assert FactFlag.AMOUNT_OVER_LIMIT in second.flags


def test_meals_on_another_day_have_their_own_cap():
    next_day = date(2026, 11, 7)
    v = validate(ex(expense_date=next_day, total_cents=200000, line_item_cents=[200000]),
                 WINDOW, [paid("meal", 4000)], POLICY)  # fmt: skip
    assert v.flags == frozenset()
