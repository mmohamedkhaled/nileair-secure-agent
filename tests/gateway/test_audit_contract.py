"""The audit log contract (K6, C-24, C-33), for the in-memory log and the Postgres one alike."""

import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pgtest import migrated, needs_pg, superuser, wipe  # noqa: E402

from contracts.audit import GENESIS, Actor, event_hash  # noqa: E402
from contracts.token import ToolName  # noqa: E402
from contracts.tool_calls import ToolCallStatus  # noqa: E402
from gateway.audit import AuditLog, AuditWriteError  # noqa: E402

NOW = datetime(2026, 11, 6, 21, 30, 15, 123456, tzinfo=UTC)


def _postgres_log():
    import dbkit
    from contracts.runtime import Service
    from gateway.audit_pg import PostgresAuditLog

    migrated()
    wipe("d6_audit.events")
    return PostgresAuditLog(lambda: dbkit.connect(Service.GATEWAY), now=lambda: NOW)


@pytest.fixture(params=["memory", pytest.param("postgres", marks=needs_pg)])
def log(request):
    return AuditLog(now=lambda: NOW) if request.param == "memory" else _postgres_log()


def test_rows_form_a_verifiable_chain(log):
    first = log.append(actor=Actor.AGENT, session_id="S1", case_id="CASE-1",
                       tool=ToolName.GET_BOOKING, args={"pnr": "LAY417"},
                       status=ToolCallStatus.OK, detail="result of get_booking")  # fmt: skip
    second = log.append(actor=Actor.SYSTEM, detail="kill switch engaged")
    assert (first.seq, first.prev_hash) == (0, GENESIS)
    assert (second.seq, second.prev_hash) == (1, first.hash)
    assert [e.hash for e in log.events()] == [first.hash, second.hash]
    assert log.head() == second.hash and log.verify()
    assert all(e.hash == event_hash(e) for e in log.events())  # alerts can check every row
    assert log.events()[0].args == {"pnr": "LAY417"} and log.events()[0].at == NOW


def test_an_empty_log_has_the_genesis_head(log):
    assert log.events() == () and log.head() == GENESIS and log.verify()


def test_rows_are_bounded(log):
    e = log.append(actor=Actor.AGENT, args={"text": "x" * 5000}, detail="d" * 900)
    assert e.args == {"_truncated": True} and len(e.detail) == 500
    assert log.events()[0] == e


def test_a_write_that_cannot_reach_the_store_raises():
    """C-33: the gateway refuses the action when its audit row cannot be written."""
    from gateway.audit_pg import PostgresAuditLog

    def down():
        import psycopg

        raise psycopg.OperationalError("connection refused")

    with pytest.raises(AuditWriteError):
        PostgresAuditLog(down).append(actor=Actor.SYSTEM, detail="x")


@needs_pg
def test_two_gateways_writing_at_once_keep_one_chain():
    import dbkit
    from contracts.runtime import Service
    from gateway.audit_pg import PostgresAuditLog

    _postgres_log()  # empty table
    logs = [PostgresAuditLog(lambda: dbkit.connect(Service.GATEWAY)) for _ in range(2)]
    threads = [
        threading.Thread(target=lambda lg=lg: [lg.append(actor=Actor.AGENT) for _ in range(15)])
        for lg in logs
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    events = logs[0].events()
    assert [e.seq for e in events] == list(range(30)) and logs[1].verify()


@needs_pg
def test_rows_written_here_cannot_be_changed_by_anyone():
    import psycopg

    log = _postgres_log()
    log.append(actor=Actor.SYSTEM, detail="original")
    with superuser() as su, pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        su.execute("UPDATE d6_audit.events SET detail = 'rewritten'")
    assert log.events()[0].detail == "original" and log.verify()


@needs_pg
def test_the_alert_service_reads_these_rows_and_finds_the_chain_intact():
    """C-25/C-33 across containers: written as svc_gateway, checked as svc_alerts."""
    from alerts.audit_head import check_chain
    from alerts.runner import PostgresAuditSource
    from contracts.runtime import Service, database_conninfo

    log = _postgres_log()
    for _ in range(3):
        log.append(actor=Actor.AGENT, tool=ToolName.SEARCH_POLICY, status=ToolCallStatus.DENIED)
    seen = PostgresAuditSource(database_conninfo(Service.ALERTS)).events()
    assert [e.hash for e in seen] == [e.hash for e in log.events()]
    assert check_chain(seen, None) == []


@pytest.mark.parametrize(
    "args",
    [
        {"amount": 1e22},  # jsonb gives back an integer
        {"amount": 1.5e300},
        {"amount": -0.0},
        {"when": datetime(2026, 12, 8, 9, 0, tzinfo=UTC)},  # not JSON at all
    ],
)
def test_model_written_args_never_break_the_chain(log, args):
    """Args are model-written. Whatever numbers they hold, the stored row must hash to what
    was chained, or one tool call makes the alerts report a forged log (final review)."""
    event = log.append(actor=Actor.AGENT, tool=ToolName.GET_BOOKING, args=args,
                       status=ToolCallStatus.OK)  # fmt: skip
    assert log.verify() and log.events()[-1].hash == event.hash
