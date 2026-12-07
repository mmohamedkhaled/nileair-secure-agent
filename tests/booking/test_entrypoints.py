"""The service entrypoints (R-01): booking's ops-event endpoint, the notifier's caller key,
and the local demo stack."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from booking.main import create_app as booking_app
from booking.ops import OpsInbox, sign
from booking.testing import LAYLA_CASE, NA417, world
from contracts.core_services import CaseState, FlightStatus
from contracts.token import generate_keypair
from notifier.main import create_app as notify_app
from notifier.sender import FakeTransport, Notifier
from opsfeed.simulator import event

NOW = datetime(2026, 11, 6, 4, 5, tzinfo=UTC)


def test_booking_accepts_only_signed_ops_events():
    priv, pub = generate_keypair()
    other, _ = generate_keypair()
    svc = world()
    client = TestClient(booking_app(svc, OpsInbox(pub, svc, clock=lambda: NOW)))
    good = sign(priv, event(NA417, FlightStatus.DELAYED, NOW, NOW)).model_dump(mode="json")
    forged = sign(other, event(NA417, FlightStatus.CANCELLED, NOW, NOW)).model_dump(mode="json")
    assert client.post("/v1/ops-events", json=good).json() == {"outcome": "applied"}
    assert client.post("/v1/ops-events", json=forged).status_code == 400
    assert client.post("/v1/ops-events", content=b"not json").status_code == 400
    assert svc.disruptions[NA417].status is FlightStatus.DELAYED
    assert client.get("/healthz").json() == {"ok": True}
    # K3 is not on HTTP at all
    assert client.post("/v1/issue_vouchers", json={}).status_code == 404


def test_notifier_needs_the_caller_key():
    transport = FakeTransport()
    client = TestClient(notify_app(Notifier(transport), "k" * 32))
    body = {"case_id": "CASE-NA417-01", "template_id": "case_update",
            "to": "layla.haddad@example.invalid", "passenger_name": "Layla Haddad"}  # fmt: skip
    assert client.post("/v1/send", json=body).status_code == 401
    assert (
        client.post("/v1/send", json=body, headers={"Authorization": "Bearer nope"}).status_code
        == 401
    )
    auth = {"Authorization": "Bearer " + "k" * 32}
    assert client.post("/v1/send", json=body, headers=auth).json()["message_id"].startswith("MAIL-")
    assert client.post("/v1/send", json=body, headers=auth).status_code == 409
    bad = {**body, "case_id": "CASE-X-2", "to": "someone@gmail.com"}
    assert client.post("/v1/send", json=bad, headers=auth).status_code == 400
    assert len(transport.sent) == 1


def test_demo_stack_builds_with_its_story():
    from staff.demo import build

    lab, _ = build()
    assert len(lab.ops.held()) == 3
    [item] = lab.d5.items.values()
    assert "CS already confirmed" in item.reason
    assert lab.booking.get_case(LAYLA_CASE).state is CaseState.COMPENSATED
    assert lab.booking.case_total_cents(LAYLA_CASE) == 133_00
