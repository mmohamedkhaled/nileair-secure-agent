"""svc-alerts: poll the audit log, raise alerts, export the chain head (C-25, C-33).

    python -m alerts.runner                     # in Compose (role svc_alerts, K8)
    python -m alerts.runner --intake-events F   # also read intake's hidden-text events

Every ``--interval`` seconds the monitor reads new audit rows, turns them into signals and
feeds the engine, reads new intake event lines, asks the spend source for today's total,
then verifies the whole chain against the last exported head and exports the new one. A
broken chain is a CRITICAL alert: someone edited or truncated the log.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from alerts.audit_head import HeadStore, InMemoryHeadStore, check_chain, current_head
from alerts.engine import Alert, AlertEngine, Severity
from alerts.signals import Kind, Signal, from_audit, from_intake_line
from contracts.audit import AuditEvent
from contracts.runtime import Service, database_conninfo


class AuditSource(Protocol):
    def events(self) -> Sequence[AuditEvent]: ...


SpendSource = Callable[[], int]  # cents issued today across all cases


class Monitor:
    def __init__(
        self,
        source: AuditSource,
        engine: AlertEngine,
        heads: HeadStore | None = None,
        spend: SpendSource | None = None,
        intake_events: Path | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.source, self.engine, self.spend, self.now = source, engine, spend, now
        self.heads = heads or InMemoryHeadStore()
        self.intake_events = intake_events
        self._next_seq = 0
        self._intake_offset = 0
        self._chain_alerted = False

    def tick(self) -> list[Alert]:
        before = len(self.engine.alerts)
        events = list(self.source.events())
        for e in events[self._next_seq :]:
            if (s := from_audit(e)) is not None:
                self.engine.feed(s)
        self._next_seq = max(self._next_seq, len(events))
        self._read_intake()
        if self.spend is not None:
            self.engine.feed(Signal(Kind.SPEND_TODAY, self.now(), value=self.spend()))
        problems = check_chain(events, self.heads.last())
        if problems:
            if not self._chain_alerted:  # once, until the log is repaired and re-exported
                self._chain_alerted = True
                self.engine.raise_alert("audit-chain-broken", Severity.CRITICAL, self.now(),
                                        "audit-chain-broken")  # fmt: skip
        elif (head := current_head(events)) is not None:
            self._chain_alerted = False
            self.heads.save(head)
        return self.engine.alerts[before:]

    def _read_intake(self) -> None:
        if self.intake_events is None or not self.intake_events.exists():
            return
        with self.intake_events.open("rb") as f:
            f.seek(self._intake_offset)
            data = f.read(1 << 20)
        complete = data[: data.rfind(b"\n") + 1]  # a half-written last line waits
        self._intake_offset += len(complete)
        for line in complete.decode("utf-8", "replace").splitlines():
            if (s := from_intake_line(line)) is not None:
                self.engine.feed(s)


def connect(conninfo: str):
    """A psycopg connection whose session time zone is UTC, whatever the server default.

    The K6 hash covers ``at`` as JSON text. Read back in another zone, the same instant
    serialises differently (``+02:00`` instead of ``Z``), every hash would mismatch and the
    chain check would raise a false tampering alert.
    """
    import psycopg  # imported here so the engine and its tests need no driver

    return psycopg.connect(conninfo, autocommit=True, options="-c TimeZone=UTC")


class PostgresAuditSource:
    """Reads d6_audit.events as svc_alerts (SELECT only)."""

    def __init__(self, conninfo: str) -> None:
        self._conn = connect(conninfo)

    def events(self) -> list[AuditEvent]:
        cols = ("seq", "audit_id", "at", "actor", "session_id", "case_id", "tool", "args",
                "status", "detail", "prev_hash", "hash")  # fmt: skip
        with self._conn.cursor() as cur:
            cur.execute(f"SELECT {', '.join(cols)} FROM d6_audit.events ORDER BY seq")  # noqa: S608 - fixed columns
            return [AuditEvent(**dict(zip(cols, row, strict=True))) for row in cur.fetchall()]


class PostgresSpendSource:
    """Today's agent-issued voucher total (UTC day, all cases), from Mansour's view
    ``d42_ledger.daily_agent_totals`` (R-07). svc_alerts may read the view, never the ledger.
    """

    QUERY = (
        "SELECT cents FROM d42_ledger.daily_agent_totals"
        " WHERE day = (now() AT TIME ZONE 'UTC')::date"
    )

    def __init__(self, conninfo: str) -> None:
        self._conn = connect(conninfo)

    def __call__(self) -> int:
        row = self._conn.execute(self.QUERY).fetchone()
        return int(row[0]) if row and row[0] is not None else 0


class PostgresHeadStore:
    """Exported heads in alerts_state.audit_heads: svc-alerts writes, the gateway cannot."""

    def __init__(self, conninfo: str) -> None:
        self._conn = connect(conninfo)

    def last(self):
        from alerts.audit_head import Head

        with self._conn.cursor() as cur:
            cur.execute("SELECT seq, head FROM alerts_state.audit_heads "
                        "ORDER BY exported_at DESC, seq DESC LIMIT 1")  # fmt: skip
            row = cur.fetchone()
        return Head(row[0], row[1].strip()) if row else None

    def save(self, head) -> None:
        if self.last() == head:
            return
        with self._conn.cursor() as cur:
            cur.execute("INSERT INTO alerts_state.audit_heads (seq, head) VALUES (%s, %s)",
                        (head.seq, head.head))  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    from alerts.sinks import MailSink, log_sink

    parser = argparse.ArgumentParser(description="NileAir alerts and audit-head export.")
    parser.add_argument("--interval", type=float, default=30.0)
    parser.add_argument("--intake-events", type=Path, default=None)
    parser.add_argument("--no-mail", action="store_true")
    args = parser.parse_args(argv)
    conninfo = database_conninfo(Service.ALERTS)
    sinks = [log_sink] if args.no_mail else [log_sink, MailSink()]
    monitor = Monitor(
        PostgresAuditSource(conninfo),
        AlertEngine(sinks),
        heads=PostgresHeadStore(conninfo),
        spend=PostgresSpendSource(conninfo),
        intake_events=args.intake_events,
    )
    while True:
        monitor.tick()
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
