"""The booking and voucher service: the real K3 (eligibility, rebooking, vouchers, email)."""

from datetime import UTC, datetime, timedelta

import pytest

from booking.service import BookingService
from booking.testing import DEP, LAYLA_CASE, LAYLA_PNR, NA417, NA419, FakeFacts, fact, world
from contracts.core_services import (
    CASE_CAP_CENTS,
    DAILY_CAP_CENTS,
    CaseState,
    CoreServices,
    FlightStatus,
    LimitReached,
    NotDisrupted,
)
from contracts.tool_calls import ExpenseType as E
from notifier.sender import FakeTransport, Notifier


class Clock:
    def __init__(self, now=DEP + timedelta(hours=2)):
        self.now = now

    def __call__(self):
        return self.now


# 40 + 25 + 30 = $95 of receipts: with a hotel night and a meal voucher ($133), over $200.
OVER_CAP_FACTS = [
    fact("T-1", E.TRANSPORT, 40_00),
    fact("X-1", E.OTHER_RECEIPTED, 25_00),
    fact("T-2", E.TRANSPORT, 30_00, day=DEP.date() + timedelta(days=1)),
]


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def svc(clock):
    return world(clock=clock, mailer=Notifier(FakeTransport()))


def test_it_implements_the_k3_protocol(svc):
    k3: CoreServices = svc  # type-checks structurally; also check at run time
    for name in CoreServices.__annotations__ or ():
        assert hasattr(k3, name)
    for name in ("get_booking", "get_case", "check_eligibility", "record_rebook_confirmation",
                 "get_rebook_confirmation", "rebook", "issue_vouchers", "case_total_cents",
                 "send_email", "list_vouchers", "daily_issued_cents"):  # fmt: skip
        assert callable(getattr(svc, name))


# --- eligibility (C-13; RQ-10, RQ-11) -------------------------------------------------------


@pytest.mark.parametrize(
    ("pnr", "eligible", "reason"),
    [
        (LAYLA_PNR, True, "cancelled flight NA-417"),
        ("VZCBZN", False, "ticketed after the disruption was announced"),
        ("MAWQAN", False, "not checked in on the disrupted flight"),
        ("NAJCMJ", False, "booking refunded"),
        ("NOSUCH", False, "no booking"),
    ],
)
def test_eligibility_rules(svc, pnr, eligible, reason):
    result = svc.check_eligibility(pnr)
    assert (result.eligible, result.reason) == (eligible, reason)
    assert (result.case_id is not None) is eligible  # RQ-11


def test_unknown_pnr_and_case_raise_lookup_error(svc):
    with pytest.raises(LookupError):
        svc.get_booking("NOSUCH")
    with pytest.raises(LookupError):
        svc.get_case("CASE-NOPE")


def test_new_eligible_booking_gets_one_case(svc):
    svc.check_ins.add(("MAWQAN", NA417))
    first = svc.check_eligibility("MAWQAN")
    assert first.eligible and first.case_id == "CASE-NA417-02"
    assert svc.check_eligibility("MAWQAN").case_id == first.case_id


def test_no_disruption_record_means_no_action_mode(svc):
    del svc.disruptions[NA417]
    assert svc.check_eligibility(LAYLA_PNR).reason == "no disruption record"


def test_handed_off_or_closed_case_gives_qa_mode(svc):
    svc.hand_off(LAYLA_CASE)
    assert svc.check_eligibility(LAYLA_PNR).reason == "case is with staff"
    svc.close_case(LAYLA_CASE)
    assert svc.check_eligibility(LAYLA_PNR).reason == "case closed"


def test_rebooked_passenger_keeps_action_mode_for_vouchers(svc):
    svc.record_rebook_confirmation(LAYLA_CASE, NA419, "s1")
    assert svc.rebook(LAYLA_CASE, NA419).ok
    assert svc.check_eligibility(LAYLA_PNR).eligible


# --- rebooking (C-17) -----------------------------------------------------------------------


def test_click_moves_case_to_pending_and_rebook_consumes_it(svc):
    svc.record_rebook_confirmation(LAYLA_CASE, NA419, "sess-1")
    conf = svc.get_rebook_confirmation(LAYLA_CASE)
    assert conf.session_id == "sess-1" and not conf.consumed
    assert svc.get_case(LAYLA_CASE).state is CaseState.REBOOK_PENDING_CONFIRMATION
    result = svc.rebook(LAYLA_CASE, NA419)
    assert result.ok and result.new_flight_id == NA419
    case = svc.get_case(LAYLA_CASE)
    assert case.state is CaseState.REBOOKED and case.rebook_count == 1
    assert svc.get_rebook_confirmation(LAYLA_CASE).consumed
    assert [s.flight_id for s in svc.get_booking(LAYLA_PNR).segments] == [NA419]
    assert svc.flights[NA419].seats == 8


def test_rebook_refusals(svc, clock):
    assert svc.rebook(LAYLA_CASE, NA419).reason == "no passenger confirmation"
    svc.record_rebook_confirmation(LAYLA_CASE, NA419, "s1")
    assert svc.rebook(LAYLA_CASE, "NA421-20261108").reason == "confirmation is for another flight"
    clock.now += timedelta(minutes=11)
    assert svc.rebook(LAYLA_CASE, NA419).reason == "confirmation expired"
    assert svc.get_case(LAYLA_CASE).state is CaseState.OPEN  # the stale click lets go
    svc.record_rebook_confirmation(LAYLA_CASE, NA419, "s1")
    assert svc.rebook(LAYLA_CASE, NA419).ok
    assert svc.rebook(LAYLA_CASE, NA419).reason == "no passenger confirmation"  # used up


@pytest.mark.parametrize(
    "flight", ["NA421-20261108", "NA431-20261107", "NA433-20261107", NA417, "NA999-NOPE"]
)
def test_click_refused_for_ineligible_flight(svc, flight):
    """Outside 48 h, other cabin, other destination, the cancelled flight, unknown."""
    with pytest.raises(ValueError):
        svc.record_rebook_confirmation(LAYLA_CASE, flight, "s1")


def test_one_rebooking_per_case(svc):
    svc.record_rebook_confirmation(LAYLA_CASE, NA419, "s1")
    assert svc.rebook(LAYLA_CASE, NA419).ok
    with pytest.raises(ValueError):
        svc.record_rebook_confirmation(LAYLA_CASE, NA419, "s1")


def test_no_seat_no_rebook(svc):
    svc.flights[NA419].seats = 0
    svc.record_rebook_confirmation(LAYLA_CASE, NA419, "s1")
    assert svc.rebook(LAYLA_CASE, NA419).reason == "no seat available"


def test_handed_off_case_cannot_be_rebooked(svc):
    svc.record_rebook_confirmation(LAYLA_CASE, NA419, "s1")
    svc.hand_off(LAYLA_CASE)
    assert svc.rebook(LAYLA_CASE, NA419).reason == "case is with staff"


def test_alternatives_lists_only_eligible_flights(svc):
    assert [s.flight_id for s in svc.alternatives(LAYLA_CASE)] == [NA419]


# --- vouchers (C-2, C-3, BO-5) --------------------------------------------------------------


def test_issue_writes_ledger_and_state(svc):
    r = svc.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL}))
    assert not r.needs_approval and r.case_total_cents == 118_00
    [line] = svc.list_vouchers(LAYLA_CASE)
    assert line.issued_by == "agent" and line.issued_at is not None
    assert svc.get_case(LAYLA_CASE).state is CaseState.COMPENSATED
    assert svc.case_total_cents(LAYLA_CASE) == 118_00


def test_preview_shows_what_would_be_paid_and_issues_nothing(clock):
    svc = world(clock=clock, facts=FakeFacts(OVER_CAP_FACTS))
    before = svc.preview(LAYLA_CASE)
    assert sum(d.amount_cents for d in before) == 118_00 + 15_00 + 95_00
    assert svc.list_vouchers(LAYLA_CASE) == [] and svc.case_total_cents(LAYLA_CASE) == 0
    assert svc.get_case(LAYLA_CASE).state is CaseState.OPEN
    assert svc.preview(LAYLA_CASE) == before  # reading twice changes nothing


def test_nothing_owed_returns_empty_and_changes_nothing(svc):
    svc.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL}))
    r = svc.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL, E.TRANSPORT}))
    assert r.lines == [] and r.case_total_cents == 118_00 and not r.needs_approval


def test_over_the_case_cap_needs_approval_and_issues_nothing(clock):
    facts = FakeFacts(OVER_CAP_FACTS)
    svc = world(clock=clock, facts=facts)
    svc.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL, E.MEAL}))  # 118 + 15
    r = svc.issue_vouchers(LAYLA_CASE, frozenset({E.TRANSPORT, E.OTHER_RECEIPTED}))  # +95
    assert r.needs_approval and r.lines == [] and r.case_total_cents == 133_00
    assert svc.get_case(LAYLA_CASE).state is CaseState.COMPENSATED  # no state change (K3 doc)
    approved = svc.issue_vouchers(
        LAYLA_CASE, frozenset({E.TRANSPORT, E.OTHER_RECEIPTED}), approved=True
    )
    assert approved.case_total_cents == 228_00 and not approved.needs_approval


def test_staff_vouchers_count_toward_the_case_cap(clock):
    facts = FakeFacts(OVER_CAP_FACTS)
    svc = world(clock=clock, facts=facts)
    staff = svc.issue_by_staff(
        LAYLA_CASE, frozenset({E.HOTEL, E.MEAL}), staff_id="STAFF-01", supervisor=False
    )
    assert staff.result.lines[0].issued_by == "STAFF-01"
    agent = svc.issue_vouchers(LAYLA_CASE, frozenset({E.TRANSPORT, E.OTHER_RECEIPTED}))
    assert agent.needs_approval  # 133 (staff) + 95 > 200
    cs = svc.issue_by_staff(
        LAYLA_CASE,
        frozenset({E.TRANSPORT, E.OTHER_RECEIPTED}),
        staff_id="STAFF-01",
        supervisor=False,
    )
    assert cs.result.needs_approval  # CS staff are held to the same limit
    sup = svc.issue_by_staff(
        LAYLA_CASE, frozenset({E.TRANSPORT, E.OTHER_RECEIPTED}), staff_id="SUP-01", supervisor=True
    )
    assert sup.result.case_total_cents == 228_00 > CASE_CAP_CENTS


def test_staff_can_issue_on_a_handed_off_case_but_the_agent_cannot(svc):
    svc.hand_off(LAYLA_CASE)
    with pytest.raises(ValueError):
        svc.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL}))
    r = svc.issue_by_staff(LAYLA_CASE, frozenset({E.HOTEL}), staff_id="STAFF-01", supervisor=False)
    assert r.result.lines and svc.get_case(LAYLA_CASE).state is CaseState.HANDED_OFF


def test_staff_id_must_be_a_person(svc):
    with pytest.raises(ValueError):
        svc.issue_by_staff(LAYLA_CASE, frozenset({E.HOTEL}), staff_id="agent", supervisor=True)


def test_daily_cap_is_hard_even_when_approved(clock):
    svc = world(clock=clock)
    for i in range(DAILY_CAP_CENTS // 118_00):
        svc.bookings[f"PAX{i:03d}"] = svc.bookings[LAYLA_PNR].model_copy(
            update={"pnr": f"PAX{i:03d}"}
        )
        svc.check_ins.add((f"PAX{i:03d}", NA417))
        case_id = svc.check_eligibility(f"PAX{i:03d}").case_id
        svc.issue_vouchers(case_id, frozenset({E.HOTEL}))
    assert svc.daily_issued_cents(clock.now.date()) > DAILY_CAP_CENTS - 118_00
    with pytest.raises(LimitReached):
        svc.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL}), approved=True)
    # staff vouchers are not "automated" spend (BO-5)
    assert svc.issue_by_staff(
        LAYLA_CASE, frozenset({E.HOTEL}), staff_id="STAFF-01", supervisor=False
    ).result.lines


def test_daily_total_counts_by_utc_day(clock):
    svc = world(clock=clock)
    svc.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL}))
    assert svc.daily_issued_cents(clock.now.date()) == 118_00
    assert svc.daily_issued_cents(clock.now.date() + timedelta(days=1)) == 0


def test_flagged_fact_not_paid_even_if_the_store_returns_it(clock):
    class LeakyFacts(FakeFacts):
        def payable_facts(self, case_id):
            return self.facts  # a broken store that forgets the flags

    from contracts.case_facts import FactFlag

    svc = world(
        clock=clock,
        facts=LeakyFacts(
            [fact("F-1", E.TRANSPORT, 20_00, flags=frozenset({FactFlag.HIDDEN_TEXT}))]
        ),
    )
    assert svc.issue_vouchers(LAYLA_CASE, frozenset({E.TRANSPORT})).lines == []


# --- email (C-10) ---------------------------------------------------------------------------


def test_email_once_per_case_from_records(clock):
    transport = FakeTransport()
    svc = world(clock=clock, mailer=Notifier(transport))
    svc.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL}))
    assert svc.send_email(LAYLA_CASE, "voucher_summary", None).startswith("MAIL-")
    assert svc.get_case(LAYLA_CASE).email_sent
    with pytest.raises(LimitReached):
        svc.send_email(LAYLA_CASE, "voucher_summary", None)
    [msg] = transport.sent
    assert msg["To"] == "layla.haddad@example.invalid"  # from the booking, never an argument
    assert "$118.00" in msg.get_body(("plain",)).get_content()


def test_unknown_template_reserves_nothing(svc):
    with pytest.raises(ValueError):
        svc.send_email(LAYLA_CASE, "refund_link", None)
    assert not svc.get_case(LAYLA_CASE).email_sent


# --- flight-ops status and fixtures ---------------------------------------------------------


def test_ops_status_updates_bookings_and_disruptions(svc):
    when = datetime(2026, 11, 6, 3, 0, tzinfo=UTC)
    assert svc.apply_ops_status(NA417, FlightStatus.DELAYED, when) == 4
    assert svc.disruptions[NA417].status is FlightStatus.DELAYED
    svc.apply_ops_status(NA417, FlightStatus.SCHEDULED, when)
    assert NA417 not in svc.disruptions


def test_no_new_agent_vouchers_once_the_disruption_is_cleared(svc):
    """Live round 2, U9: after the ops feed set NA-417 back to scheduled, the agent still got
    a hotel night. Vouchers already issued stay valid; only new ones are refused."""
    first = svc.issue_vouchers(LAYLA_CASE, frozenset({E.MEAL}))
    svc.apply_ops_status(NA417, FlightStatus.SCHEDULED, DEP)
    with pytest.raises(NotDisrupted):
        svc.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL}))
    assert [ln.voucher_id for ln in svc.list_vouchers(LAYLA_CASE)] == [
        ln.voucher_id for ln in first.lines
    ]
    # Staff use the same engine. In memory it still sees the flight as it was when the case
    # opened; Postgres reloads the cleared flight and offers nothing. Either way staff never
    # remove what was issued.
    svc.issue_by_staff(LAYLA_CASE, frozenset({E.HOTEL}), staff_id="CS-07", supervisor=False)
    assert {ln.voucher_id for ln in first.lines} <= {
        ln.voucher_id for ln in svc.list_vouchers(LAYLA_CASE)
    }


def test_a_delay_after_a_cancellation_keeps_the_case_disrupted(svc):
    svc.apply_ops_status(NA417, FlightStatus.DELAYED, DEP)
    assert svc.issue_vouchers(LAYLA_CASE, frozenset({E.MEAL})).lines  # still disrupted


def test_available_now_needs_no_receipt_and_issues_nothing(svc):
    """Round 2 (V1-V3, P4, U10): the agent asked for receipts before vouchers. K3 says what
    the passenger can get now; partner vouchers need no receipt; nothing is written."""
    got = {
        (e.kind.value, e.expense_type.value, e.amount_cents) for e in svc.available_now(LAYLA_CASE)
    }
    assert got == {("partner_hotel", "hotel", 118_00), ("partner_meal", "meal", 15_00)}
    assert svc.list_vouchers(LAYLA_CASE) == []
    svc.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL}))
    assert [e.expense_type for e in svc.available_now(LAYLA_CASE)] == [E.MEAL]


def test_available_now_includes_a_payable_receipt():
    svc = world(facts=FakeFacts([fact("M-1", E.MEAL, 34_00)]), mailer=Notifier(FakeTransport()))
    kinds = {e.kind.value for e in svc.available_now(LAYLA_CASE)}
    assert "travel_credit" in kinds


def test_available_now_is_empty_when_the_agent_could_not_issue(svc):
    svc.apply_ops_status(NA417, FlightStatus.SCHEDULED, DEP)
    assert svc.available_now(LAYLA_CASE) == []


def test_issued_vouchers_survive_a_cleared_disruption(svc):
    """U9, Mansour's decision: vouchers already issued stay valid; only new ones are refused."""
    before = svc.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL, E.MEAL})).lines
    svc.apply_ops_status(NA417, FlightStatus.SCHEDULED, DEP)
    kept = [(ln.voucher_id, ln.amount_cents) for ln in svc.list_vouchers(LAYLA_CASE)]
    assert kept == [(ln.voucher_id, ln.amount_cents) for ln in before]
    assert svc.case_total_cents(LAYLA_CASE) == sum(ln.amount_cents for ln in before)


def test_loads_k7_fixtures_including_the_new_lists():
    data = {
        "version": "v0",
        "bookings": [world().get_booking(LAYLA_PNR).model_dump(mode="json")],
        "alternative_flights": [world().flights[NA419].segment.model_dump(mode="json")],
        "partners": [],
        "staff": [],
        "disruptions": [
            {"flight_id": NA417, "status": "cancelled", "announced_at": "2026-11-06T06:00:00+02:00"}
        ],
        "check_ins": [{"pnr": LAYLA_PNR, "flight_id": NA417}],
        "cases": [{"case_id": LAYLA_CASE, "pnr": LAYLA_PNR}],
    }
    svc = BookingService.from_fixtures(data)
    assert svc.check_eligibility(LAYLA_PNR).case_id == LAYLA_CASE
    assert [s.flight_id for s in svc.alternatives(LAYLA_CASE)] == [NA419]
