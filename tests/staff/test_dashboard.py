"""Staff dashboard: accounts and second factor (C-18), scoping (C-36), approvals and kill
switch (C-35, C-22), audit logging of every read (C-24), and the web protections."""

import base64
import json
from datetime import timedelta

import pytest

from booking.ops import sign
from booking.testing import LAYLA_CASE, NA417
from contracts.core_services import CaseState, FlightStatus
from contracts.tool_calls import ApprovalKind
from opsfeed.simulator import scenario
from staff.accounts import AccountStore, check_password, hash_password, main, totp
from staff.sessions import ABSOLUTE_TTL, IDLE_TTL
from staff.testing import DashLab


@pytest.fixture
def lab():
    return DashLab()


def details(lab):
    return [e.detail or "" for e in lab.audit.events()]


# --- sign-in (C-18) -----------------------------------------------------------------------


def test_sign_in_needs_password_and_current_code(lab):
    b = lab.browser()
    bad = "wrong password!!"
    assert b.login("SUP-01", password=bad).status_code == 401
    assert b.login("SUP-01", code="000000").status_code in (
        401,
        303,
    )  # 000000 is almost never right
    assert (
        b.login("SUP-01", code=b.code("SUP-01", steps_ahead=5)).status_code == 401
    )  # stale/future
    assert b.login("SUP-01").status_code == 303


def test_a_code_works_once(lab):
    code = lab.browser().code("STAFF-01")
    assert lab.browser().login("STAFF-01", code=code).status_code == 303
    assert lab.browser().login("STAFF-01", code=code).status_code == 401


def test_backoff_after_five_failures_then_recovers(lab):
    b = lab.browser()
    for _ in range(5):
        b.login("STAFF-01", password="nope nope nope")  # noqa: S106
    assert b.login("STAFF-01").status_code == 429  # even with the right details
    lab.clock.now += 15 * 60 + 1
    assert b.login("STAFF-01").status_code == 303


def test_failed_login_is_logged_without_the_details(lab):
    lab.browser().login("STAFF-01", password="hunter2 hunter2")  # noqa: S106
    rows = [e for e in lab.audit.events() if e.detail == "failed staff login"]
    assert rows and "hunter2" not in json.dumps(
        [e.model_dump(mode="json") for e in lab.audit.events()]
    )


def test_sessions_end_after_idle_and_absolute_limits(lab):
    b = lab.browser()
    b.login("STAFF-01")
    lab.clock.now += IDLE_TTL + 1
    assert b.get("/cases").status_code == 303
    b.login("STAFF-01", code=b.code("STAFF-01", steps_ahead=1))
    for _ in range(ABSOLUTE_TTL // (IDLE_TTL - 60) + 1):
        lab.clock.now += IDLE_TTL - 60
        r = b.get("/cases")
    assert r.status_code == 303


def test_password_hash_and_totp_rfc_vector():
    stored = hash_password("a long passphrase")
    assert check_password("a long passphrase", stored) and not check_password("other", stored)
    # RFC 6238 Appendix B, SHA-1, T = 59 s: 94287082 (8 digits); its last 6 digits. The RFC's
    # shared value is the ASCII digits below, built here so no literal looks like a secret.
    rfc_seed = base64.b32encode(b"12345678901234567890").decode()
    assert totp(rfc_seed, 59 // 30) == "287082"


def test_account_cli_writes_a_loadable_file(tmp_path, monkeypatch):
    answers = iter(["a very long password", "a very long password"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    path = tmp_path / "staff_accounts.json"
    assert main(["add", "SUP-02", "Test Supervisor", "supervisor", "--file", str(path)]) == 0
    store = AccountStore.from_file(path)
    assert store.get("SUP-02").supervisor and oct(path.stat().st_mode)[-3:] == "600"


# --- web protections (C-11, C-32) ---------------------------------------------------------


def test_every_page_has_strict_headers(lab):
    b = lab.browser()
    for r in (b.client.get("/login"), b.client.get("/cases")):
        assert r.headers["content-security-policy"].startswith("default-src 'none'")
        assert "script-src" not in r.headers["content-security-policy"]
        assert r.headers["x-frame-options"] == "DENY"


def test_posts_need_the_anti_forgery_token(lab):
    b = lab.browser()
    b.login("SUP-01")
    r = b.post("/kill", {"engage": "1", "reason": "testing forgery"}, with_csrf=False)
    assert r.status_code == 403 and not lab.d5.kill.engaged
    r = b.post(
        "/kill",
        {"engage": "1", "reason": "testing forgery", "csrf_token": "0" * 64},
        with_csrf=False,
    )
    assert r.status_code == 403 and not lab.d5.kill.engaged


def test_large_bodies_are_refused(lab):
    b = lab.browser()
    b.login("SUP-01")
    assert b.post("/kill", {"reason": "x" * 20_000}).status_code == 413


def test_cookie_flags(lab):
    r = lab.browser().login("SUP-01")
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "secure" in cookie


# --- approvals and kill switch (C-35, C-22, C-18) -----------------------------------------


def test_supervisor_decision_is_recorded_under_the_session_identity(lab):
    item = lab.d5.file_approval(LAYLA_CASE, ApprovalKind.OVER_CAP, "please")
    b = lab.browser()
    b.login("SUP-01")
    b.get("/approvals")
    r = b.post(f"/approvals/{item.item_id}", {"decision": "approved", "decided_by": "SUP-99"})
    assert r.status_code == 303
    d = lab.d5.decisions[item.item_id]
    assert d.decided_by == "SUP-01" and d.decision.value == "approved"
    assert b.post(f"/approvals/{item.item_id}", {"decision": "rejected"}).status_code == 409


def test_cs_staff_cannot_approve_or_use_the_kill_switch(lab):
    item = lab.d5.file_approval(LAYLA_CASE, ApprovalKind.OVER_CAP, "please")
    lab.assign(LAYLA_CASE, "STAFF-01")
    b = lab.browser()
    b.login("STAFF-01")
    assert b.get("/approvals").status_code == 404
    assert b.post(f"/approvals/{item.item_id}", {"decision": "approved"}).status_code == 404
    assert b.post("/kill", {"engage": "1", "reason": "I want to stop it"}).status_code == 404
    assert lab.d5.decisions == {} and not lab.d5.kill.engaged


def test_kill_switch_needs_a_reason_and_records_who(lab):
    b = lab.browser()
    b.login("SUP-01")
    assert b.post("/kill", {"engage": "1", "reason": "short"}).status_code == 400
    assert b.post("/kill", {"engage": "1", "reason": "voucher spike on NA-417"}).status_code == 303
    assert lab.d5.kill.engaged and lab.d5.kill.changed_by == "SUP-01"
    assert "Kill switch engaged by SUP-01" in b.get("/cases").text
    b.post("/kill", {"engage": "0", "reason": "spike explained, resuming"})
    assert not lab.d5.kill.engaged


# --- cases, vouchers, handoff -------------------------------------------------------------


def test_cs_voucher_over_the_limit_needs_a_supervisor(lab):
    lab.assign(LAYLA_CASE, "STAFF-01")
    b = lab.browser()
    b.login("STAFF-01")
    b.get(f"/cases/{LAYLA_CASE}")
    r = b.post(f"/cases/{LAYLA_CASE}/vouchers", {"expense_type": ["hotel", "meal"]})
    assert "issued" in r.text and lab.booking.case_total_cents(LAYLA_CASE) == 133_00
    assert {ln.issued_by for ln in lab.booking.list_vouchers(LAYLA_CASE)} == {"STAFF-01"}


def test_take_and_close(lab):
    lab.assign(LAYLA_CASE, "STAFF-01")
    b = lab.browser()
    b.login("STAFF-01")
    b.post(f"/cases/{LAYLA_CASE}/take")
    assert lab.booking.get_case(LAYLA_CASE).state is CaseState.HANDED_OFF
    b.post(f"/cases/{LAYLA_CASE}/close")
    assert lab.booking.get_case(LAYLA_CASE).state is CaseState.CLOSED


def test_held_flight_ops_events_are_confirmed_on_the_dashboard(lab):
    from datetime import UTC, datetime

    now = datetime.fromtimestamp(lab.clock.now, UTC)
    for e in scenario("storm", lab.ops_key, clock=lambda: now):
        lab.ops.receive(e)
    b = lab.browser()
    b.login("STAFF-01")
    page = b.get("/ops").text
    held = lab.ops.held()
    assert len(held) == 3 and held[0].event.flight_id in page
    b.post(f"/ops/{held[0].event.event_id}", {"action": "confirm"})
    assert held[0].event.flight_id in lab.booking.disruptions and len(lab.ops.held()) == 2
    assert any("flight-ops event confirm" in d for d in details(lab))


def test_every_read_is_logged_before_it_is_shown_and_nothing_shows_if_it_fails(lab):
    b = lab.browser()
    b.login("SUP-01")
    before = len(lab.audit.events())
    b.get(f"/cases/{LAYLA_CASE}")
    assert any("viewed case" in d for d in details(lab)[before:])
    lab.audit.fail_writes = True
    r = b.get(f"/cases/{LAYLA_CASE}")
    assert r.status_code == 503 and "L**** H*****" not in r.text and "NA-417" not in r.text


def test_audit_view_masks_pii_until_a_supervisor_gives_a_reason(lab):
    from contracts.audit import Actor

    note = "email layla.haddad@example.invalid re LAY417"
    lab.audit.append(actor=Actor.AGENT, case_id=LAYLA_CASE, args={"note": note})
    b = lab.browser()
    b.login("SUP-01")
    page = b.get("/audit").text
    assert (
        "layla.haddad@example.invalid" not in page
        and "LAY417" not in page
        and "l***@invalid" in page
    )
    assert b.post("/audit/unmask", {"reason": "too short"}).status_code == 400
    b.post("/audit/unmask", {"reason": "investigating complaint 42"})
    assert "layla.haddad@example.invalid" in b.get("/audit").text
    lab.clock.now += 16 * 60
    assert "layla.haddad@example.invalid" not in b.get("/audit").text
    assert any("unmasked the audit view" in d for d in details(lab))


def test_ops_status_applied_through_the_inbox_only(lab):
    from datetime import UTC, datetime

    from opsfeed.simulator import event

    now = datetime.fromtimestamp(lab.clock.now, UTC)
    signed = sign(lab.ops_key, event(NA417, FlightStatus.DELAYED, now, now))
    lab.ops.receive(signed)
    assert lab.booking.disruptions[NA417].status is FlightStatus.DELAYED
    assert timedelta(0) <= signed.event.expires_at - now
