"""K3 on Postgres across containers: one truth for the gateway, the web app and staff, an
append-only ledger, the alerts' daily total (R-07), and receipts read from intake's D2."""

import sys
import threading
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pgtest import migrated, needs_pg, superuser, wipe  # noqa: E402

from booking.testing import DEP, LAYLA_CASE, LAYLA_PNR, world  # noqa: E402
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


# --- final review of the Postgres branch (8 Dec 2026) -----------------------------------------


def _as(role, clock, mailer=None):
    import dbkit
    from booking.pg_service import PostgresBookingService
    from contracts.runtime import Service

    return PostgresBookingService(lambda: dbkit.connect(Service[role]), mailer=mailer,
                                  clock=clock)  # fmt: skip


def test_a_read_does_not_wait_for_a_write_in_progress():
    """Reads take no lock: a login lookup is not queued behind a slow write (review I-2)."""
    import dbkit
    from booking.pg_service import _LOCK
    from booking.testing import LAYLA_PNR
    from contracts.runtime import Service

    clock = Clock()
    svc = _world_in_postgres(clock)
    found = {}
    with dbkit.connect(Service.BOOKING) as writer:
        writer.execute("SELECT pg_advisory_lock(%s)", (_LOCK,))
        reader = threading.Thread(target=lambda: found.update(b=svc.get_booking(LAYLA_PNR)))
        reader.start()
        reader.join(timeout=5)
        waited = reader.is_alive()
        writer.execute("SELECT pg_advisory_unlock(%s)", (_LOCK,))
    reader.join()
    assert not waited and found["b"].pnr == LAYLA_PNR


class _Mailbox:
    def __init__(self, fail=False):
        self.fail, self.seen = fail, {}

    def send(self, req):
        import dbkit
        from booking.pg_service import _LOCK
        from contracts.runtime import Service

        with dbkit.connect(Service.BOOKING) as other:
            self.seen["lock_free"] = other.execute(
                "SELECT pg_try_advisory_xact_lock(%s)", (_LOCK,)).fetchone()[0]  # fmt: skip
            self.seen["reserved"] = other.execute(
                "SELECT email_sent FROM d41_bookings.cases WHERE case_id = %s", (req.case_id,)
            ).fetchone()[0]
        if self.fail:
            raise OSError("svc-notify is down")
        return "MAIL-1"


def test_the_email_is_sent_after_its_reservation_commits_and_outside_the_lock():
    """Mansour's order, kept across containers: reserve the one email per case, commit, then
    send. A slow notifier holds up nobody else's K3 call (review I-2)."""
    clock = Clock()
    _world_in_postgres(clock)
    mailbox = _Mailbox()
    sent = _as("BOOKING", clock, mailbox).send_email(LAYLA_CASE, "voucher_summary", None)
    assert sent == "MAIL-1"
    assert mailbox.seen == {"lock_free": True, "reserved": True}


def test_a_failed_send_still_counts_as_the_one_email():
    """As in memory: the reservation stands when sending fails, so a retry never mails the
    passenger twice (C-10)."""
    clock = Clock()
    _world_in_postgres(clock)
    with pytest.raises(OSError):
        _as("BOOKING", clock, _Mailbox(fail=True)).send_email(LAYLA_CASE, "voucher_summary", None)
    assert _as("BOOKING", clock).get_case(LAYLA_CASE).email_sent is True


def test_the_web_app_role_opens_cases_and_records_clicks_but_cannot_pay():
    """svc_webapp faces the internet: through K3 it opens a case and records the passenger's
    click, and it can neither issue a voucher nor change a case's total (review I-3)."""
    import psycopg

    import dbkit
    from booking.testing import NA419
    from contracts.runtime import Service

    clock = Clock()
    _world_in_postgres(clock)
    webapp = _as("WEBAPP", clock)
    assert webapp.check_eligibility(LAYLA_PNR).case_id == LAYLA_CASE
    webapp.record_rebook_confirmation(LAYLA_CASE, NA419, "session-1")
    assert webapp.get_rebook_confirmation(LAYLA_CASE).session_id == "session-1"
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        webapp.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL}))
    for sql in ("UPDATE d41_bookings.cases SET total_issued_cents = 0",
                "UPDATE d41_bookings.bookings SET refunded = false",
                "UPDATE d41_bookings.flights SET seats = 99",
                "DELETE FROM d41_bookings.rebook_confirmations"):  # fmt: skip
        with (
            dbkit.connect(Service.WEBAPP) as conn,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            conn.execute(sql)


def test_the_gateway_role_runs_the_agents_flow_and_nothing_more():
    """svc_gateway rebooks on a recorded click, pays and emails through K3; it cannot edit a
    booking, a disruption or a check-in, and deletes nothing (review I-3)."""
    import psycopg

    import dbkit
    from booking.testing import NA419
    from contracts.runtime import Service

    clock = Clock()
    _world_in_postgres(clock)
    _as("WEBAPP", clock).record_rebook_confirmation(LAYLA_CASE, NA419, "session-1")
    gateway = _as("GATEWAY", clock, _Mailbox())
    gateway.rebook(LAYLA_CASE, NA419)
    assert gateway.issue_vouchers(LAYLA_CASE, frozenset({E.HOTEL, E.MEAL})).lines
    assert gateway.send_email(LAYLA_CASE, "voucher_summary", None) == "MAIL-1"
    for sql in ("UPDATE d41_bookings.bookings SET refunded = false",
                "UPDATE d41_bookings.flights SET status = 'scheduled'",
                "DELETE FROM d41_bookings.disruptions",
                "INSERT INTO d41_bookings.check_ins VALUES ('VZCBZN', 'NA419-20261107')",
                "DELETE FROM d41_bookings.segments"):  # fmt: skip
        with (
            dbkit.connect(Service.GATEWAY) as conn,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            conn.execute(sql)


def test_staff_issue_a_manual_voucher_with_their_own_role():
    """The ledger is append-only, so no role but svc_booking may UPDATE it; an upsert there
    needed UPDATE and refused every voucher from the gateway and staff (found 8 Dec)."""
    clock = Clock()
    _world_in_postgres(clock)
    staff = _as("STAFF", clock)
    issued = staff.issue_by_staff(LAYLA_CASE, frozenset({E.MEAL}), staff_id="STAFF-01",
                                  supervisor=False)  # fmt: skip
    assert issued and staff.list_vouchers(LAYLA_CASE)
