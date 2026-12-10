"""The flight-ops inbox's state on Postgres (C-21): RG-45 and RG-46 from the stack canaries.

On the Compose stack the inbox kept its state in svc-booking's memory, so:
- RG-46 (T-21+): after a restart, a replayed genuine event applied again, and the hour's
  cancellation count started from zero;
- RG-45 (T-39): the held cancellations were never visible to svc-staff, whose /ops page
  listed none and answered 404 to a confirmation.
Here each side uses its own container's role: svc_booking receives, svc_staff confirms.
"""

import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pgtest import migrated, needs_pg, superuser, wipe  # noqa: E402

from booking.ops import HeldEvents, OpsEvent, OpsInbox, Outcome, sign  # noqa: E402
from booking.testing import DEP, NA419, world  # noqa: E402
from contracts.core_services import FlightStatus  # noqa: E402
from contracts.token import generate_keypair  # noqa: E402

pytestmark = needs_pg
NA421, NA431, NA433 = "NA421-20261108", "NA431-20261107", "NA433-20261107"  # world()
NOW = DEP - timedelta(hours=3)
OPS_TABLES = ("d41_bookings.ops_seen", "d41_bookings.ops_cancellations", "d41_bookings.ops_held")
K3_TABLES = ("d42_ledger.vouchers", "d41_bookings.rebook_confirmations", "d41_bookings.cases",
             "d41_bookings.check_ins", "d41_bookings.disruptions", "d41_bookings.segments",
             "d41_bookings.flights", "d41_bookings.bookings")  # fmt: skip


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


def event(event_id, flight_id, status=FlightStatus.CANCELLED, at=NOW):
    return OpsEvent(event_id=event_id, flight_id=flight_id, status=status, announced_at=at,
                    issued_at=at, expires_at=at + timedelta(minutes=15))  # fmt: skip


def connect(service_name):
    import dbkit
    from contracts.runtime import Service

    return lambda: dbkit.connect(Service[service_name])


def state(service_name):
    from booking.ops_pg import PostgresOpsState

    return PostgresOpsState(connect(service_name))


@pytest.fixture
def fresh():
    migrated()
    wipe(*OPS_TABLES)


def test_a_replay_after_a_restart_is_still_refused(fresh):
    """RG-46: cancel, refuse the replay, reverse, restart, replay again."""
    key, pub = generate_keypair()
    k3, clock = world(), Clock()
    cancel = sign(key, event("ops-cancel-0419", NA419))
    reverse = sign(key, event("ops-reverse-0419", NA419, FlightStatus.SCHEDULED))

    before = OpsInbox(pub, k3, clock=clock, state=state("BOOKING"))
    outcomes = [before.receive(cancel), before.receive(cancel), before.receive(reverse)]
    after = OpsInbox(pub, k3, clock=clock, state=state("BOOKING"))  # svc-booking restarted
    clock.now = NOW + timedelta(minutes=5)  # still inside the event's 15 minutes

    assert outcomes == [Outcome.APPLIED, Outcome.REPLAY, Outcome.APPLIED]
    assert after.receive(cancel) is Outcome.REPLAY
    assert k3.flights[NA419].segment.status is FlightStatus.SCHEDULED


def test_the_hours_cancellation_count_survives_a_restart(fresh):
    key, pub = generate_keypair()
    k3, clock = world(), Clock()
    flights = [NA419, NA421, NA431, NA433, NA419]
    before = OpsInbox(pub, k3, clock=clock, state=state("BOOKING"))
    applied = [before.receive(sign(key, event(f"ops-storm-{i}", f))) for i, f in
               enumerate(flights)]  # fmt: skip
    after = OpsInbox(pub, k3, clock=clock, state=state("BOOKING"))

    assert applied == [Outcome.APPLIED] * 5
    assert after.receive(sign(key, event("ops-storm-5", NA421))) is Outcome.HELD


def test_held_cancellations_reach_staff_who_confirm_them_one_by_one(fresh):
    """RG-45: svc-booking holds the sixth and seventh; svc-staff lists, confirms, discards."""
    from booking.pg_service import TABLES, PostgresBookingService

    wipe(*K3_TABLES)
    clock = Clock()
    booking_k3 = PostgresBookingService(connect("BOOKING"), clock=clock)
    with connect("BOOKING")() as conn:
        booking_k3._save(conn, {t: {} for t in TABLES}, booking_k3._rows(world(clock=clock)))
    staff_k3 = PostgresBookingService(connect("STAFF"), clock=clock)
    key, pub = generate_keypair()
    inbox = OpsInbox(pub, booking_k3, clock=clock, state=state("BOOKING"))
    for i, f in enumerate([NA419, NA421, NA431, NA419, NA421]):
        assert inbox.receive(sign(key, event(f"ops-storm-{i}", f))) is Outcome.APPLIED
    sixth, seventh = event("ops-storm-5", NA433), event("ops-storm-6", NA433)
    held_outcomes = [inbox.receive(sign(key, sixth)), inbox.receive(sign(key, seventh))]

    staff = HeldEvents(state("STAFF"), staff_k3)
    listed = staff.held()
    confirmed = staff.confirm(sixth.event_id)
    discarded = staff.discard(seventh.event_id)

    assert held_outcomes == [Outcome.HELD, Outcome.HELD]
    assert [h.event for h in listed] == [sixth, seventh]
    assert all(h.received_at == NOW for h in listed)
    assert (confirmed, discarded) == (sixth, seventh)
    # the booking side reads the change staff made
    assert NA433 in booking_k3._run(lambda svc: dict(svc.disruptions), write=False)
    assert staff.held() == [] and inbox.held() == []
    with pytest.raises(KeyError):
        staff.confirm(sixth.event_id)  # once only


def test_a_seen_event_is_kept_until_it_expires(fresh):
    key, pub = generate_keypair()
    clock = Clock()
    inbox = OpsInbox(pub, world(), clock=clock, state=state("BOOKING"))
    inbox.receive(sign(key, event("ops-early-0419", NA419)))
    clock.now = NOW + timedelta(minutes=16)  # the first event has expired
    inbox.receive(sign(key, event("ops-later-0421", NA421, at=clock.now)))
    with superuser() as su:
        seen = [r[0] for r in su.execute("SELECT event_id FROM d41_bookings.ops_seen")]

    assert seen == ["ops-later-0421"]


def test_only_svc_booking_writes_the_inbox_and_staff_only_reads_and_takes_held_events(fresh):
    roles = ("svc_booking", "svc_staff", "svc_gateway", "svc_webapp", "svc_mcp", "svc_harness",
             "svc_intake", "svc_retrieval", "svc_alerts")  # fmt: skip
    privileges = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
    with superuser() as su:
        granted = {
            (role, table.split(".")[1], p)
            for role in roles
            for table in OPS_TABLES
            for p in privileges
            if su.execute("SELECT has_table_privilege(%s, %s, %s)", (role, table, p)).fetchone()[0]
        }
    inbox = {"SELECT", "INSERT", "DELETE"}
    expected = {("svc_booking", t, p) for t in ("ops_seen", "ops_cancellations", "ops_held")
                for p in inbox} | {("svc_staff", "ops_held", "SELECT"),
                                   ("svc_staff", "ops_held", "DELETE")}  # fmt: skip
    assert granted == expected
