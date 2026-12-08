"""K3 on Postgres across containers: one truth for the gateway, the web app and staff, an
append-only ledger, the alerts' daily total (R-07), and receipts read from intake's D2."""

import sys
import threading
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pgtest import migrated, needs_pg, superuser, wipe  # noqa: E402

from booking.testing import DEP, LAYLA_CASE, world  # noqa: E402
from contracts.tool_calls import ExpenseType as E  # noqa: E402

pytestmark = needs_pg
SEED = Path(__file__).resolve().parents[2] / "seed" / "fixtures_v0.json"
TABLES = ("d42_ledger.vouchers", "d41_bookings.rebook_confirmations", "d41_bookings.cases",
          "d41_bookings.check_ins", "d41_bookings.disruptions", "d41_bookings.segments",
          "d41_bookings.flights", "d41_bookings.bookings", "d2_facts.fact_versions")  # fmt: skip


class Clock:
    def __init__(self):
        self.now = DEP + timedelta(hours=2)

    def __call__(self):
        return self.now


def _service(facts=None, clock=None):
    import dbkit
    from booking.pg_service import PostgresBookingService
    from contracts.runtime import Service

    return PostgresBookingService(lambda: dbkit.connect(Service.BOOKING), facts=facts,
                                  clock=clock)  # fmt: skip


def _world_in_postgres(clock, facts=None):
    from booking.pg_service import TABLES as BOOKING

    migrated()
    wipe(*TABLES)
    import dbkit
    from contracts.runtime import Service

    first = _service(facts, clock)
    with dbkit.connect(Service.BOOKING) as conn:
        first._save(conn, {t: {} for t in BOOKING}, first._rows(world(clock=clock)))
    return first


def test_two_containers_see_one_set_of_vouchers():
    clock = Clock()
    gateway_side = _world_in_postgres(clock)
    staff_side = _service(clock=clock)  # another process, another connection
    result = gateway_side.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL, E.MEAL}))
    assert result.lines and staff_side.list_vouchers(LAYLA_CASE) == result.lines
    assert staff_side.case_total_cents(LAYLA_CASE) == result.case_total_cents
    assert staff_side.get_case(LAYLA_CASE) == gateway_side.get_case(LAYLA_CASE)


def test_the_ledger_cannot_be_rewritten():
    import psycopg

    clock = Clock()
    _world_in_postgres(clock).issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL}))
    with superuser() as su, pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        su.execute("UPDATE d42_ledger.vouchers SET amount_cents = 1")


def test_alerts_read_the_daily_agent_total_and_nothing_else():
    """R-07: svc_alerts may SELECT the day's agent total, not the ledger or the bookings."""
    import psycopg

    import dbkit
    from contracts.runtime import Service

    clock = Clock()
    issued = _world_in_postgres(clock).issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL, E.MEAL}))
    with dbkit.connect(Service.ALERTS) as conn:
        cents = conn.execute(
            "SELECT cents FROM d42_ledger.daily_agent_totals WHERE day = %s",
            (clock.now.date(),),
        ).fetchone()[0]
        assert cents == issued.case_total_cents
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM d42_ledger.vouchers")


def test_two_voucher_requests_at_once_never_pay_twice():
    clock = Clock()
    _world_in_postgres(clock)
    results = []

    def issue():
        results.append(_service(clock=clock).issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL})))

    threads = [threading.Thread(target=issue) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    hotel_nights = [line for line in _service(clock=clock).list_vouchers(LAYLA_CASE)]
    assert len(hotel_nights) == 1  # one night per case, however many asked at once


def test_seeding_happens_once():
    migrated()
    wipe(*TABLES)
    svc = _service()
    assert svc.seed(SEED) is True and svc.seed(SEED) is False
    assert "LAY417" in svc.bookings


def test_receipts_are_paid_from_intakes_facts():
    """RG-08: the booking service reads payable facts from D2 itself, as svc_booking."""
    import dbkit
    from contracts.case_facts import CaseFact
    from contracts.runtime import Service
    from intake.pg_stores import PostgresCaseFactsStore

    clock = Clock()
    reader = PostgresCaseFactsStore(lambda: dbkit.connect(Service.BOOKING))
    svc = _world_in_postgres(clock, facts=reader)
    PostgresCaseFactsStore(lambda: dbkit.connect(Service.INTAKE)).add(
        CaseFact(
            fact_id="F-TAXI",
            case_id=LAYLA_CASE,
            upload_sha256="a" * 64,
            expense_type="transport",
            amount_cents=3000,
            currency="USD",
            expense_date=date(DEP.year, DEP.month, DEP.day),
        )  # fmt: skip
    )
    result = svc.issue_vouchers(LAYLA_CASE, frozenset({E.TRANSPORT}))
    assert [line.amount_cents for line in result.lines] == [3000]
