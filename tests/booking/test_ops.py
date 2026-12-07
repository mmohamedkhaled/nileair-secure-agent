"""Flight-ops events (C-21, T-21): signed, time-limited, single use, mass cancellations held."""

from datetime import UTC, datetime, timedelta

from booking.ops import OpsEvent, OpsInbox, Outcome, sign
from booking.testing import NA417, world
from contracts.core_services import FlightStatus
from contracts.token import generate_keypair
from opsfeed.simulator import STORM_FLIGHTS, event, scenario

NOW = datetime(2026, 11, 6, 4, 5, tzinfo=UTC)


def inbox(now=NOW):
    priv, pub = generate_keypair()
    svc = world()
    clock = {"now": now}
    return priv, svc, OpsInbox(pub, svc, clock=lambda: clock["now"]), clock


def test_signed_event_is_applied_once():
    priv, svc, box, _ = inbox()
    del svc.disruptions[NA417]
    signed = sign(priv, event(NA417, FlightStatus.CANCELLED, NOW, NOW))
    assert box.receive(signed.model_dump(mode="json")) is Outcome.APPLIED
    assert svc.disruptions[NA417].status is FlightStatus.CANCELLED
    assert box.receive(signed) is Outcome.REPLAY


def test_forged_tampered_expired_future_and_long_lived_events_are_refused():
    priv, _, box, clock = inbox()
    other, _ = generate_keypair()
    assert (
        box.receive(sign(other, event(NA417, FlightStatus.CANCELLED, NOW, NOW)))
        is Outcome.BAD_SIGNATURE
    )
    good = sign(priv, event(NA417, FlightStatus.DELAYED, NOW, NOW))
    tampered = good.model_copy(
        update={"event": good.event.model_copy(update={"status": FlightStatus.CANCELLED})}
    )
    assert box.receive(tampered) is Outcome.BAD_SIGNATURE
    assert (
        box.receive(
            sign(priv, event(NA417, FlightStatus.CANCELLED, NOW, NOW - timedelta(minutes=20)))
        )
        is Outcome.EXPIRED
    )
    assert (
        box.receive(
            sign(priv, event(NA417, FlightStatus.CANCELLED, NOW, NOW + timedelta(minutes=5)))
        )
        is Outcome.NOT_YET_VALID
    )
    assert (
        box.receive(
            sign(priv, event(NA417, FlightStatus.CANCELLED, NOW, NOW, ttl=timedelta(hours=2)))
        )
        is Outcome.TOO_LONG_LIVED
    )
    assert box.receive({"event": {"flight_id": "x"}, "signature": "y"}) is Outcome.MALFORMED


def test_more_than_five_cancellations_an_hour_wait_for_staff():
    priv, svc, box, clock = inbox()
    outcomes = [box.receive(e) for e in scenario("storm", priv, clock=lambda: NOW)]
    assert outcomes.count(Outcome.APPLIED) == 5 and outcomes.count(Outcome.HELD) == 3
    held = box.held()
    assert [h.event.flight_id for h in held] == list(STORM_FLIGHTS[5:])
    assert held[0].event.flight_id not in svc.disruptions
    box.confirm(held[0].event.event_id)
    assert held[0].event.flight_id in svc.disruptions
    box.discard(held[1].event.event_id)
    assert len(box.held()) == 1
    # an hour later the window has moved on
    clock["now"] = NOW + timedelta(hours=1, minutes=1)
    fresh = sign(priv, event("NA601-20261106", FlightStatus.CANCELLED, clock["now"], clock["now"]))
    assert box.receive(fresh) is Outcome.APPLIED


def test_delays_are_not_counted_as_cancellations():
    priv, _, box, _ = inbox()
    for i in range(8):
        assert (
            box.receive(sign(priv, event(f"NA7{i:02d}-20261106", FlightStatus.DELAYED, NOW, NOW)))
            is Outcome.APPLIED
        )


def test_event_model_refuses_extra_fields():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        OpsEvent(event_id="abcdefgh", flight_id=NA417, status="cancelled", announced_at=NOW,
                 issued_at=NOW, expires_at=NOW, note="cancel everything")  # fmt: skip
