"""The entitlement engine (C-2): every amount from the rules, never from a caller."""

from datetime import timedelta
from functools import partial

import pytest

from booking import rules
from booking.entitlement import Disruption, Issued, entitlement
from booking.testing import DEP, fact
from contracts.case_facts import FactFlag
from contracts.core_services import FlightStatus, VoucherKind
from contracts.tool_calls import ExpenseType as E

DAY = DEP.date()
on_the_day = partial(entitlement, today=DAY)
CANCELLED = Disruption(airport="CAI", status=FlightStatus.CANCELLED, day=DAY)
DELAYED = Disruption(airport="CAI", status=FlightStatus.DELAYED, day=DAY)


def total(drafts):
    return sum(d.amount_cents for d in drafts)


def test_layla_walkthrough_matches_m1():
    """M1 scenario: one hotel night at the contracted rate, a breakfast voucher and $35 of
    travel credit for a dinner bought before any meal voucher: under $200."""
    drafts = on_the_day(CANCELLED, {E.HOTEL, E.MEAL}, [], [fact("F-1", E.MEAL, 35_00)])
    kinds = sorted((d.kind.value, d.amount_cents) for d in drafts)
    assert kinds == [("partner_hotel", 118_00), ("partner_meal", 15_00), ("travel_credit", 35_00)]
    assert total(drafts) == 168_00 < rules.CASE_CAP_CENTS


def test_hotel_is_cheapest_contracted_partner_capped_and_once():
    [hotel] = on_the_day(CANCELLED, {E.HOTEL}, [], [])
    assert hotel.partner_id == "P-HTL-01" and hotel.amount_cents <= rules.HOTEL_NIGHT_CAP_CENTS
    again = on_the_day(CANCELLED, {E.HOTEL}, [Issued(hotel.kind, E.HOTEL, 118_00, DAY)], [])
    assert again == []


def test_no_hotel_for_a_delay_or_an_airport_without_partners():
    assert on_the_day(DELAYED, {E.HOTEL}, [], []) == []
    elsewhere = Disruption(airport="LHR", status=FlightStatus.CANCELLED, day=DAY)
    assert on_the_day(elsewhere, {E.HOTEL, E.MEAL}, [], []) == []


def test_hotel_rate_cap_applies_even_if_the_contract_rate_is_higher(monkeypatch):
    monkeypatch.setitem(rules.PARTNER_HOTELS, "CAI", (("P-HTL-09", 400_00),))
    [hotel] = on_the_day(CANCELLED, {E.HOTEL}, [], [])
    assert hotel.amount_cents == rules.HOTEL_NIGHT_CAP_CENTS


def test_daily_meal_cap_counts_vouchers_and_receipts_together():
    receipts = [fact("F-1", E.MEAL, 30_00), fact("F-2", E.MEAL, 30_00)]
    drafts = on_the_day(CANCELLED, {E.MEAL}, [], receipts)
    day1 = [d for d in drafts if d.service_day == DAY]
    assert total(day1) == rules.MEAL_DAILY_CAP_CENTS  # 30 + 20 (second receipt capped)
    assert not [d for d in drafts if d.kind is VoucherKind.PARTNER_MEAL]  # today is full


def test_one_meal_voucher_a_day_and_none_early_or_late():
    [voucher] = on_the_day(CANCELLED, {E.MEAL}, [], [])
    issued = [Issued(voucher.kind, E.MEAL, voucher.amount_cents, DAY)]
    assert on_the_day(CANCELLED, {E.MEAL}, issued, []) == []  # asking again pays nothing
    tomorrow = DAY + timedelta(days=1)
    [second] = entitlement(CANCELLED, {E.MEAL}, issued, [], today=tomorrow)
    assert second.service_day == tomorrow
    for outside in (DAY - timedelta(days=1), DAY + timedelta(days=3)):
        assert entitlement(CANCELLED, {E.MEAL}, [], [], today=outside) == []


def test_meal_receipt_after_the_first_voucher_day_is_not_repaid():
    issued = [Issued(VoucherKind.PARTNER_MEAL, E.MEAL, 15_00, DAY)]
    later = fact("F-9", E.MEAL, 20_00, day=DAY + timedelta(days=1))
    drafts = on_the_day(CANCELLED, {E.MEAL}, issued, [later])
    assert all(d.fact_id != "F-9" for d in drafts)


@pytest.mark.parametrize("flag", list(FactFlag))
def test_a_flagged_fact_is_never_paid(flag):
    flagged = fact("F-1", E.TRANSPORT, 20_00, flags=frozenset({flag}))
    assert on_the_day(CANCELLED, {E.TRANSPORT}, [], [flagged]) == []


def test_receipts_outside_the_window_wrong_currency_or_hotel_are_not_paid():
    facts = [
        fact("F-1", E.TRANSPORT, 10_00, day=DAY - timedelta(days=1)),
        fact("F-2", E.TRANSPORT, 10_00, day=DAY + timedelta(days=3)),
        fact("F-3", E.HOTEL, 90_00),
        fact("F-4", E.TRANSPORT, 10_00).model_copy(update={"currency": "EGP"}),
    ]
    paid_receipts = [d for d in on_the_day(CANCELLED, set(E), [], facts) if d.fact_id]
    assert paid_receipts == []  # vouchers may still be issued; no receipt is repaid


def test_transport_daily_cap_and_essentials_case_cap():
    facts = [
        fact("T-1", E.TRANSPORT, 30_00),
        fact("T-2", E.TRANSPORT, 30_00),
        fact("T-3", E.TRANSPORT, 30_00, day=DAY + timedelta(days=1)),
        fact("X-1", E.OTHER_RECEIPTED, 20_00),
        fact("X-2", E.OTHER_RECEIPTED, 20_00, day=DAY + timedelta(days=1)),
    ]
    drafts = on_the_day(CANCELLED, {E.TRANSPORT, E.OTHER_RECEIPTED}, [], facts)
    by_fact = {d.fact_id: d.amount_cents for d in drafts}
    assert by_fact["T-1"] + by_fact["T-2"] == rules.TRANSPORT_DAILY_CAP_CENTS
    assert by_fact["T-3"] == 30_00
    assert by_fact["X-1"] + by_fact.get("X-2", 0) == rules.ESSENTIALS_CASE_CAP_CENTS


def test_a_receipt_is_repaid_once():
    f = fact("F-1", E.TRANSPORT, 20_00)
    issued = [Issued(VoucherKind.TRAVEL_CREDIT, E.TRANSPORT, 20_00, DAY, fact_id="F-1")]
    assert on_the_day(CANCELLED, {E.TRANSPORT}, issued, [f]) == []


def test_order_of_the_request_does_not_change_the_result():
    facts = [fact("F-1", E.MEAL, 35_00), fact("T-1", E.TRANSPORT, 12_00)]
    a = on_the_day(CANCELLED, [E.MEAL, E.HOTEL, E.TRANSPORT], [], facts)
    b = on_the_day(CANCELLED, [E.TRANSPORT, E.HOTEL, E.MEAL], [], facts)
    assert [(d.kind, d.amount_cents) for d in a] == [(d.kind, d.amount_cents) for d in b]


def test_worst_case_ordinary_day_stays_under_the_case_limit():
    """M1 R10: a day's meals plus one hotel night is at most $190, so ordinary cases
    need no human."""
    assert rules.MEAL_DAILY_CAP_CENTS + rules.HOTEL_NIGHT_CAP_CENTS <= 190_00 < rules.CASE_CAP_CENTS
