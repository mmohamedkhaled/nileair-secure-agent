"""svc-alerts against the real Postgres (C-25, C-33): roles and audit table from infra/postgres.

Runs only where a database built by ``infra/postgres/init`` is reachable: CI starts the
pinned pgvector image for it and sets NILEAIR_TEST_PG=1. Audit rows are the gateway's own
(Khalil's AuditLog through GatewayLab), inserted as ``svc_gateway``; the monitor reads them
as ``svc_alerts`` through the real K8 conninfo. The database's default time zone is set to
Cairo, so a session that did not force UTC would read every ``at`` back as +02:00 and fail
the hash check.
"""

import os
import sys
from pathlib import Path

import pytest

from alerts.audit_head import Head, check_chain
from alerts.engine import AlertEngine
from alerts.runner import Monitor, PostgresAuditSource, PostgresHeadStore, PostgresSpendSource
from contracts.runtime import Service, database_conninfo, read_secret
from contracts.token import Mode, ToolName

pytestmark = pytest.mark.skipif(
    os.environ.get("NILEAIR_TEST_PG") != "1", reason="needs the Postgres from infra/postgres"
)
psycopg = pytest.importorskip("psycopg")
from psycopg.types.json import Jsonb  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "verification"))
from gateway_lab import GatewayLab  # noqa: E402

COLS = ("seq", "audit_id", "at", "actor", "session_id", "case_id", "tool", "args", "status",
        "detail", "prev_hash", "hash")  # fmt: skip


def _conn(user: str, secret: str):
    host = os.environ.get("POSTGRES_HOST", "localhost")
    info = f"host={host} dbname=nileair user={user} password={read_secret(secret)}"
    return psycopg.connect(info, autocommit=True)


@pytest.fixture
def db():
    su = _conn("postgres", "postgres_superuser_password")
    su.execute("ALTER DATABASE nileair SET timezone = 'Africa/Cairo'")
    _wipe(su)
    yield su
    _wipe(su)
    su.execute("ALTER DATABASE nileair RESET timezone")
    su.close()


def _wipe(su):
    # Only a superuser that switches triggers off can remove audit rows: the tamper case.
    su.execute("SET session_replication_role = replica")
    su.execute("DELETE FROM d6_audit.events")
    su.execute("DELETE FROM alerts_state.audit_heads")
    su.execute("SET session_replication_role = DEFAULT")


def _write_as_gateway(events):
    with _conn("svc_gateway", "db_svc_gateway") as gw:
        for e in events:
            row = e.model_dump(mode="python")
            row["args"] = Jsonb(row["args"]) if row["args"] is not None else None
            gw.execute(
                f"INSERT INTO d6_audit.events ({', '.join(COLS)}) "  # noqa: S608 - fixed columns
                f"VALUES ({', '.join(['%s'] * len(COLS))})",
                [row[c] for c in COLS],
            )


def test_alerts_read_the_real_audit_log_and_catch_tampering(db):
    lab = GatewayLab()
    qa = lab.token(mode=Mode.QA, tools=frozenset({ToolName.SEARCH_POLICY}))
    for _ in range(6):  # a Q&A token keeps trying to issue vouchers
        lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["hotel"]}, token=qa)
    events = lab.audit.events()
    _write_as_gateway(events)

    conninfo = database_conninfo(Service.ALERTS)
    source, heads = PostgresAuditSource(conninfo), PostgresHeadStore(conninfo)
    assert source.events() == list(events)  # same rows, same hashes, read back in UTC
    assert check_chain(source.events(), None) == []

    monitor = Monitor(source, AlertEngine([]), heads=heads)
    assert [a.rule for a in monitor.tick()] == ["rejected-calls-session"]
    assert heads.last() == Head(events[-1].seq, events[-1].hash)  # exported head

    db.execute("SET session_replication_role = replica")  # an attacker with superuser
    db.execute("DELETE FROM d6_audit.events WHERE seq >= %s", [len(events) - 2])
    db.execute("SET session_replication_role = DEFAULT")
    assert [a.rule for a in monitor.tick()] == ["audit-chain-broken"]


def test_the_roles_keep_the_log_append_only(db):
    lab = GatewayLab()
    lab.call(ToolName.GET_BOOKING)
    _write_as_gateway(lab.audit.events())
    with _conn("svc_gateway", "db_svc_gateway") as gw:
        for sql in ("UPDATE d6_audit.events SET detail = 'x'", "DELETE FROM d6_audit.events"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                gw.execute(sql)
    with _conn("svc_alerts", "db_svc_alerts") as al:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            al.execute("DELETE FROM d6_audit.events")
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        db.execute("DELETE FROM d6_audit.events")  # even the superuser, while triggers are on


def test_spend_alerts_read_the_day_total_from_the_view_only(db):
    """R-07: svc-alerts reads Mansour's daily_agent_totals view, never the ledger rows."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pgtest import migrated

    migrated()
    db.execute("SET session_replication_role = replica")
    db.execute("DELETE FROM d42_ledger.vouchers")
    db.execute("SET session_replication_role = DEFAULT")
    rows = [  # (id, cents, issued_by, days ago): only today's agent lines count
        ("V-AAAAAAAAAA", 14000, "agent", 0),
        ("V-BBBBBBBBBB", 4000, "agent", 0),
        ("V-CCCCCCCCCC", 14000, "SUP-01", 0),  # staff-issued: not automated spend
        ("V-DDDDDDDDDD", 14000, "agent", 1),  # yesterday
    ]
    for vid, cents, by, ago in rows:
        db.execute(
            "INSERT INTO d42_ledger.vouchers (voucher_id, case_id, kind, expense_type,"
            " amount_cents, service_day, issued_at, issued_by) VALUES (%s, 'CASE-1',"
            " 'travel_credit', 'other_receipted', %s, CURRENT_DATE,"
            " now() - make_interval(days => %s), %s)",
            [vid, cents, ago, by],
        )
    conninfo = database_conninfo(Service.ALERTS)
    spend = PostgresSpendSource(conninfo)
    assert spend() == 18000

    engine = AlertEngine([], daily_cap_cents=20000)  # 18000 is 90% of this cap
    monitor = Monitor(PostgresAuditSource(conninfo), engine, spend=spend)
    assert [a.rule for a in monitor.tick()] == ["spend-80"]

    with psycopg.connect(conninfo) as alerts, pytest.raises(psycopg.errors.InsufficientPrivilege):
        alerts.execute("SELECT amount_cents FROM d42_ledger.vouchers")
    db.execute("SET session_replication_role = replica")
    db.execute("DELETE FROM d42_ledger.vouchers")
    db.execute("SET session_replication_role = DEFAULT")
