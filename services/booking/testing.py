"""A small synthetic world for tests and the demo. Owner: Mansour.

It mirrors Ganna's K7 fixtures v0 (``seed/fixtures_v0.json``): Layla's NA-417 Cairo-London
on 6 Nov 2026, cancelled at 06:00 Cairo time, NA-419 the next morning as the alternative,
plus one passenger failing each eligibility rule. All data is synthetic.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from booking.service import BookingService, DisruptionRecord
from contracts.case_facts import CaseFact, FactFlag
from contracts.core_services import Booking, FlightStatus, Segment
from contracts.tool_calls import ExpenseType

DEP = datetime(2026, 11, 6, 7, 40, tzinfo=UTC)  # 09:40 Cairo
ANNOUNCED = datetime(2026, 11, 6, 4, 0, tzinfo=UTC)  # 06:00 Cairo
LAYLA_PNR, LAYLA_CASE = "LAY417", "CASE-NA417-01"
LAYLA_EMAIL = "layla.haddad@example.invalid"
NA417, NA419 = "NA417-20261106", "NA419-20261107"


def segment(
    fid: str, number: str, departs: datetime, status=FlightStatus.SCHEDULED, **kw
) -> Segment:
    return Segment(
        flight_id=fid,
        flight_number=number,
        origin=kw.get("origin", "CAI"),
        destination=kw.get("destination", "LHR"),
        departs_at=departs,
        cabin=kw.get("cabin", "economy"),
        status=status,
    )


def booking(pnr: str, name: str, ticketed: datetime, refunded: bool = False) -> Booking:
    return Booking(
        pnr=pnr,
        passenger_name=name,
        email=f"{name.lower().replace(' ', '.')}@example.invalid",
        segments=[segment(NA417, "NA-417", DEP, FlightStatus.CANCELLED)],
        ticketed_at=ticketed,
        refunded=refunded,
    )


def world(clock: Callable[[], datetime] | None = None, **kwargs) -> BookingService:
    """Layla (eligible, case open), Karim (ticketed after the announcement), Mona (not
    checked in), Ahmed (refunded). NA-419 has seats; NA-421 is outside 48 hours; NA-431
    is business class; NA-433 goes to another city."""
    people = [
        booking(LAYLA_PNR, "Layla Haddad", DEP - timedelta(days=17)),
        booking("VZCBZN", "Karim Fathy", ANNOUNCED + timedelta(hours=1)),
        booking("MAWQAN", "Mona Fathy", DEP - timedelta(days=39)),
        booking("NAJCMJ", "Ahmed Hamdy", DEP - timedelta(days=30), refunded=True),
    ]
    svc = BookingService(
        bookings={b.pnr: b for b in people},
        clock=clock or (lambda: DEP + timedelta(hours=2)),
        **kwargs,
    )
    svc.add_flight(segment(NA419, "NA-419", DEP + timedelta(hours=22, minutes=35)), seats=9)
    svc.add_flight(segment("NA421-20261108", "NA-421", DEP + timedelta(hours=50)), seats=9)
    svc.add_flight(
        segment("NA431-20261107", "NA-431", DEP + timedelta(hours=23), cabin="business"), seats=9
    )
    svc.add_flight(
        segment("NA433-20261107", "NA-433", DEP + timedelta(hours=23), destination="CDG"), seats=9
    )
    svc.disruptions[NA417] = DisruptionRecord(NA417, FlightStatus.CANCELLED, ANNOUNCED)
    svc.check_ins |= {(LAYLA_PNR, NA417), ("VZCBZN", NA417), ("NAJCMJ", NA417)}
    svc.open_case(LAYLA_PNR, case_id=LAYLA_CASE)
    return svc


class FakeFacts:
    """K5 stand-in: ``payable_facts`` drops flagged facts, as Ganna's store does."""

    def __init__(self, facts: list[CaseFact] | None = None) -> None:
        self.facts = list(facts or [])

    def payable_facts(self, case_id: str) -> list[CaseFact]:
        return [f for f in self.facts if f.case_id == case_id and not f.flags]

    def all_facts_for_display(self, case_id: str) -> list[CaseFact]:
        return [f for f in self.facts if f.case_id == case_id]


def fact(
    fid: str,
    t: ExpenseType,
    cents: int,
    day: date | None = None,
    flags: frozenset[FactFlag] = frozenset(),
    case_id: str = LAYLA_CASE,
) -> CaseFact:
    return CaseFact(
        fact_id=fid,
        case_id=case_id,
        upload_sha256="ab" * 32,
        expense_type=t,
        amount_cents=cents,
        currency="USD",
        expense_date=day or DEP.date(),
        flags=flags,
    )
