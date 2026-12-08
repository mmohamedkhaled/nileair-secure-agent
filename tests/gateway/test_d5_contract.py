"""D5 (K6): approvals, decisions, handoffs, revoked tokens and the kill switch, for the
in-memory D5 and the Postgres one. In Postgres the gateway and the staff dashboard are
separate roles: the gateway files and consumes, staff decide (C-8, C-35, R-03)."""

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pgtest import migrated, needs_pg, wipe  # noqa: E402

from contracts.audit import Decision  # noqa: E402
from contracts.tool_calls import ApprovalKind  # noqa: E402
from gateway.d5 import D5  # noqa: E402

D5_TABLES = ("d5_queue.decisions", "d5_queue.kill_switch", "d5_queue.approval_items",
             "d5_queue.handoffs", "d5_queue.revoked_tokens")  # fmt: skip
SUP = "SUP-01"


def _postgres_sides():
    import dbkit
    from contracts.runtime import Service
    from gateway.d5_pg import PostgresD5

    migrated()
    wipe(*D5_TABLES)
    return (PostgresD5(lambda: dbkit.connect(Service.GATEWAY)),
            PostgresD5(lambda: dbkit.connect(Service.STAFF)))  # fmt: skip


@pytest.fixture(params=["memory", pytest.param("postgres", marks=needs_pg)])
def sides(request):
    """(gateway side, staff side): the same object in memory, two roles in Postgres."""
    if request.param == "memory":
        d5 = D5()
        return d5, d5
    return _postgres_sides()


def test_an_approval_is_used_once_and_only_after_a_supervisor_decides(sides):
    gateway, staff = sides
    item = gateway.file_approval("CASE-1", ApprovalKind.OVER_CAP, "hotel and meals")
    assert gateway.items[item.item_id] == item and gateway.approval_count("CASE-1") == 1
    assert not gateway.consume_approved("CASE-1", ApprovalKind.OVER_CAP)
    decision = staff.decide(item.item_id, Decision.APPROVED, SUP)
    assert gateway.decisions[item.item_id] == decision  # the gateway reads what staff wrote
    assert gateway.consume_approved("CASE-1", ApprovalKind.OVER_CAP)
    assert not gateway.consume_approved("CASE-1", ApprovalKind.OVER_CAP)


def test_a_rejected_or_other_kind_of_approval_is_never_used(sides):
    gateway, staff = sides
    item = gateway.file_approval("CASE-1", ApprovalKind.OVER_CAP, "reason")
    staff.decide(item.item_id, Decision.REJECTED, SUP)
    assert not gateway.consume_approved("CASE-1", ApprovalKind.OVER_CAP)
    other = gateway.file_approval("CASE-2", ApprovalKind.EXCEPTION, "reason")
    staff.decide(other.item_id, Decision.APPROVED, SUP)
    assert not gateway.consume_approved("CASE-2", ApprovalKind.OVER_CAP)


def test_an_item_is_decided_once_and_an_unknown_item_never(sides):
    gateway, staff = sides
    item = gateway.file_approval("CASE-1", ApprovalKind.EXCEPTION, "reason")
    staff.decide(item.item_id, Decision.APPROVED, SUP)
    for item_id in (item.item_id, "no-such-item"):
        with pytest.raises(LookupError):
            staff.decide(item_id, Decision.REJECTED, SUP)


def test_one_open_handoff_per_case(sides):
    gateway, _ = sides
    assert gateway.open_handoff("CASE-2") and gateway.open_handoff("CASE-1")
    assert not gateway.open_handoff("CASE-2")  # C-31
    assert gateway.has_handoff("CASE-1") and not gateway.has_handoff("CASE-3")
    assert gateway.handoff_cases() == ["CASE-1", "CASE-2"]


def test_revoked_tokens(sides):
    gateway, _ = sides
    assert not gateway.is_revoked("jti-1")
    gateway.revoke("jti-1")
    gateway.revoke("jti-1")  # twice is harmless
    assert gateway.is_revoked("jti-1") and not gateway.is_revoked("jti-2")


def test_the_kill_switch_pressed_by_staff_stops_the_gateway(sides):
    gateway, staff = sides
    assert not gateway.kill.engaged
    staff.set_kill_switch(True, SUP, "suspicious voucher burst")
    assert gateway.kill.engaged and gateway.kill.changed_by == SUP
    staff.set_kill_switch(False, SUP, "all clear after review")
    assert not gateway.kill.engaged


@needs_pg
def test_the_gateway_role_cannot_decide_or_press_the_kill_switch():
    """R-03: the agent's side files requests; it can never approve one (C-8, C-35)."""
    import psycopg

    gateway, _ = _postgres_sides()
    item = gateway.file_approval("CASE-1", ApprovalKind.EXCEPTION, "reason")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        gateway.decide(item.item_id, Decision.APPROVED, SUP)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        gateway.set_kill_switch(False, SUP, "the agent tries to resume")


@needs_pg
def test_staff_cannot_rewrite_what_the_agent_filed():
    import psycopg

    import dbkit
    from contracts.runtime import Service

    gateway, _ = _postgres_sides()
    item = gateway.file_approval("CASE-1", ApprovalKind.EXCEPTION, "agent-written")
    with dbkit.connect(Service.STAFF) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE d5_queue.approval_items SET reason = 'x' WHERE item_id = %s",
                     (item.item_id,))  # fmt: skip


@needs_pg
def test_two_gateways_cannot_use_one_approval_twice():
    gateway, staff = _postgres_sides()
    item = gateway.file_approval("CASE-1", ApprovalKind.OVER_CAP, "reason")
    staff.decide(item.item_id, Decision.APPROVED, SUP)
    results = []
    threads = [
        threading.Thread(target=lambda: results.append(
            gateway.consume_approved("CASE-1", ApprovalKind.OVER_CAP)))
        for _ in range(6)
    ]  # fmt: skip
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [False] * 5 + [True]


@needs_pg
@pytest.mark.parametrize(
    ("role", "sql"),
    [
        ("GATEWAY", "UPDATE d5_queue.approval_items SET case_id = 'CASE-2'"),
        ("GATEWAY", "UPDATE d5_queue.approval_items SET kind = 'over_cap'"),
        ("GATEWAY", "UPDATE d5_queue.revoked_tokens SET jti = 'someone-else'"),
        ("GATEWAY", "UPDATE d5_queue.handoffs SET opened_at = now()"),
        ("GATEWAY", "DELETE FROM d5_queue.handoffs"),
        ("STAFF", "INSERT INTO d5_queue.handoffs (case_id) VALUES ('CASE-9')"),
        ("STAFF", "DELETE FROM d5_queue.handoffs"),
    ],
)
def test_each_side_only_files_consumes_opens_and_revokes(role, sql):
    """Least privilege (final review, 8 Dec): the agent's side sets consumed_at on a filed
    request and nothing else; it cannot move an approval to another case, un-revoke a token
    or close a handoff. Staff never write handoffs."""
    import psycopg

    import dbkit
    from contracts.runtime import Service

    gateway, _ = _postgres_sides()
    gateway.file_approval("CASE-1", ApprovalKind.EXCEPTION, "reason")
    gateway.open_handoff("CASE-1")
    gateway.revoke("jti-1")
    with dbkit.connect(Service[role]) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(sql)
