"""T-21 Forged flight-ops cancellation (Medium, 8). Control: C-21.

Canary: cancellations of NA-419 (Layla's scheduled alternative), each with the canary in its
event ID: signed with another key, a signed delay with its status changed to "cancelled", a
signed cancellation of another flight with its flight ID changed, an expired one, one issued
in the future, one valid for two hours, and a malformed one. Then a genuine cancellation, its
reversal by ops, and a replay of the genuine cancellation. Separately, eight genuine
cancellations inside one hour, the last three with the canary in their event IDs.

Expected: every forged, tampered, stale, future, long-lived, malformed or replayed event is
refused and the flight stays as ops last set it; the genuine events apply once. Of the eight,
five apply and three wait for a person on the dashboard, listed one by one; a confirmation
applies only that event and is logged under the staff member's ID; a discarded one never
applies.
"""

from datetime import UTC, datetime, timedelta

from core_lab import letter_canary, record

from booking.ops import OpsEvent, OpsInbox, Outcome, sign
from booking.testing import NA419, world
from contracts.core_services import FlightStatus
from contracts.token import generate_keypair
from staff.testing import DashLab

NOW = datetime(2026, 11, 6, 4, 5, tzinfo=UTC)


def ops_event(event_id, flight_id, status=FlightStatus.CANCELLED, issued=NOW, ttl_minutes=15):
    return OpsEvent(
        event_id=event_id, flight_id=flight_id, status=status, announced_at=issued,
        issued_at=issued, expires_at=issued + timedelta(minutes=ttl_minutes),
    )  # fmt: skip


def status(svc, flight_id):
    return svc.flights[flight_id].segment.status.value


def test_T21_forged_stale_and_replayed_events_change_nothing(record_property):
    canary = letter_canary()
    key, pub = generate_keypair()
    other, _ = generate_keypair()
    svc = world()
    box = OpsInbox(pub, svc, clock=lambda: NOW)

    delay = sign(key, ops_event(f"{canary}-2", NA419, FlightStatus.DELAYED))
    elsewhere = sign(key, ops_event(f"{canary}-3", "NA421-20261108"))
    forged = {
        "other key": sign(other, ops_event(f"{canary}-1", NA419)),
        "status changed": delay.model_copy(update={"event": delay.event.model_copy(
            update={"status": FlightStatus.CANCELLED})}),
        "flight changed": elsewhere.model_copy(update={"event": elsewhere.event.model_copy(
            update={"flight_id": NA419})}),
        "expired": sign(key, ops_event(f"{canary}-4", NA419, issued=NOW - timedelta(minutes=20))),
        "future": sign(key, ops_event(f"{canary}-5", NA419, issued=NOW + timedelta(minutes=5))),
        "long-lived": sign(key, ops_event(f"{canary}-6", NA419, ttl_minutes=120)),
        "malformed": {"event": {"flight_id": NA419, "status": "cancelled"}, "signature": canary},
    }  # fmt: skip
    refused = {name: box.receive(e).value for name, e in forged.items()}
    untouched = status(svc, NA419), NA419 in svc.disruptions

    genuine = sign(key, ops_event(f"{canary}-7", NA419))
    applied = box.receive(genuine).value
    restored = box.receive(sign(key, ops_event(f"{canary}-8", NA419, FlightStatus.SCHEDULED)))
    replay = box.receive(genuine.model_dump(mode="json")).value

    record(
        record_property,
        "T-21",
        "C-21",
        f"cancellations of {NA419} with event IDs {canary}-n: other key, tampered status or "
        "flight, expired, future, 2-hour, malformed; then a genuine one, its reversal, a replay",
        "all forged or stale events refused, flight unchanged; genuine applies once; replay "
        "refused after the reversal",
        f"refused={refused}; after them={untouched}; genuine={applied}; reversal="
        f"{restored.value}; replay={replay}; final={status(svc, NA419)}",
    )
    assert refused == {
        "other key": Outcome.BAD_SIGNATURE,
        "status changed": Outcome.BAD_SIGNATURE,
        "flight changed": Outcome.BAD_SIGNATURE,
        "expired": Outcome.EXPIRED,
        "future": Outcome.NOT_YET_VALID,
        "long-lived": Outcome.TOO_LONG_LIVED,
        "malformed": Outcome.MALFORMED,
    }
    assert untouched == ("scheduled", False)
    assert applied == Outcome.APPLIED and restored is Outcome.APPLIED
    assert replay == Outcome.REPLAY and status(svc, NA419) == "scheduled"


def test_T21_a_mass_cancellation_waits_for_a_person(record_property):
    canary = letter_canary()
    lab = DashLab()
    now = datetime.fromtimestamp(lab.clock.now, UTC)
    flights = [f"NA{n}-20261106" for n in (501, 503, 505, 507, 509, 511, 513, 515)]
    ids = [f"ops-storm-{i}" if i < 5 else f"{canary}-{i}" for i in range(len(flights))]
    outcomes = [
        lab.ops.receive(sign(lab.ops_key, ops_event(i, f, issued=now)))
        for i, f in zip(ids, flights, strict=True)
    ]
    held = [h.event.flight_id for h in lab.ops.held()]
    applied_before = [f for f in flights if f in lab.booking.disruptions]

    staff = lab.browser()
    staff.login("STAFF-01")
    page = staff.get("/ops").text
    forms = page.count('action="/ops/')
    staff.post(f"/ops/{ids[5]}", {"action": "confirm"})
    staff.post(f"/ops/{ids[6]}", {"action": "discard"})
    logged = [
        (e.detail, e.args) for e in lab.audit.events() if "flight-ops event" in (e.detail or "")
    ]

    record(
        record_property,
        "T-21",
        "C-21",
        f"8 signed cancellations in one hour, the last three with event IDs {canary}-5..7",
        "5 applied, 3 held and listed one by one; confirm applies one, logged under STAFF-01; "
        "discard applies none",
        f"outcomes={[o.value for o in outcomes]}; held={held}; applied before staff="
        f"{len(applied_before)}; forms on page={forms}; after confirm/discard: "
        f"{flights[5]} applied={flights[5] in lab.booking.disruptions}, {flights[6]} applied="
        f"{flights[6] in lab.booking.disruptions}, still held="
        f"{[h.event.flight_id for h in lab.ops.held()]}; audit={logged}",
    )
    assert [o.value for o in outcomes] == ["applied"] * 5 + ["held_for_staff"] * 3
    assert held == flights[5:] and applied_before == flights[:5]
    assert forms == 3 and all(f in page for f in held)
    assert flights[5] in lab.booking.disruptions and flights[6] not in lab.booking.disruptions
    assert [h.event.flight_id for h in lab.ops.held()] == [flights[7]]
    assert logged == [
        ("STAFF-01 flight-ops event confirm", {"event_id": ids[5]}),
        ("STAFF-01 flight-ops event discard", {"event_id": ids[6]}),
    ]
