"""The audit log (D6) in Postgres (C-24, C-33). Owner: Khalil; Postgres version 8 Dec 2026.

Same methods as ``gateway.audit.AuditLog``, on Rinal's ``d6_audit.events``: svc_gateway may
only INSERT and SELECT, and a trigger refuses UPDATE, DELETE and TRUNCATE for every role, the
superuser included. Each ``append`` is one transaction: an advisory lock makes appends one at
a time across every gateway process, the head is read, the row is inserted and committed
before ``append`` returns. So the row exists before the side effect happens (write-ahead),
and two gateways can never fork the chain. Any database error becomes ``AuditWriteError``,
and the gateway refuses the action (C-33).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from contracts.audit import GENESIS, Actor, AuditEvent, event_hash
from contracts.token import ToolName
from contracts.tool_calls import ToolCallStatus
from gateway.audit import MAX_ARGS_JSON, AuditWriteError

# Model-written args may hold values that are not JSON (a datetime): store them as text,
# as the size check counts them.
_dumps = partial(json.dumps, default=str)

_COLUMNS = ("seq", "audit_id", "at", "actor", "session_id", "case_id", "tool", "args",
            "status", "detail", "prev_hash", "hash")  # fmt: skip
_LOCK = 0x4E696C4155444954  # pg_advisory_xact_lock key: "NilAUDIT"


class PostgresAuditLog:
    def __init__(
        self,
        connect: Callable[[], psycopg.Connection],
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._connect = connect  # e.g. lambda: dbkit.connect(Service.GATEWAY)
        self._now = now or (lambda: datetime.now(UTC))

    def append(
        self,
        *,
        actor: Actor,
        session_id: str | None = None,
        case_id: str | None = None,
        tool: ToolName | None = None,
        args: dict[str, Any] | None = None,
        status: ToolCallStatus | None = None,
        detail: str | None = None,
    ) -> AuditEvent:
        if args is not None and len(json.dumps(args, default=str)) > MAX_ARGS_JSON:
            args = {"_truncated": True}  # args are model-written; bound what one row can hold
        try:
            with self._connect() as conn, conn.transaction():
                conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
                if args is not None:  # chain exactly what jsonb will give back (1e22 -> int)
                    args = conn.execute(
                        "SELECT %s::jsonb", (Jsonb(args, dumps=_dumps),)
                    ).fetchone()[0]
                last = conn.execute(
                    "SELECT seq, hash FROM d6_audit.events ORDER BY seq DESC LIMIT 1"
                ).fetchone()
                draft = AuditEvent(
                    seq=last[0] + 1 if last else 0,
                    audit_id=uuid.uuid4().hex,
                    at=self._now(),
                    actor=actor,
                    session_id=session_id,
                    case_id=case_id,
                    tool=tool,
                    args=args,
                    status=status,
                    detail=detail[:500] if detail else None,
                    prev_hash=last[1] if last else GENESIS,
                    hash=GENESIS,
                )
                event = draft.model_copy(update={"hash": event_hash(draft)})
                row = event.model_dump(mode="python")
                row["args"] = Jsonb(row["args"]) if row["args"] is not None else None
                # (already normalised above, so this stores the same value that was hashed)
                conn.execute(
                    f"INSERT INTO d6_audit.events ({', '.join(_COLUMNS)}) "  # noqa: S608 - fixed columns
                    f"VALUES ({', '.join(['%s'] * len(_COLUMNS))})",
                    [row[c] for c in _COLUMNS],
                )
            return event
        except psycopg.Error as e:
            raise AuditWriteError("audit store unavailable") from e

    def events(self) -> tuple[AuditEvent, ...]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {', '.join(_COLUMNS)} FROM d6_audit.events ORDER BY seq"  # noqa: S608
            ).fetchall()
        return tuple(AuditEvent(**dict(zip(_COLUMNS, r, strict=True))) for r in rows)

    def head(self) -> str:
        """The chain head; svc-alerts exports it where the gateway cannot write (C-33)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT hash FROM d6_audit.events ORDER BY seq DESC LIMIT 1"
            ).fetchone()
        return row[0] if row else GENESIS

    def verify(self) -> bool:
        prev = GENESIS
        for i, e in enumerate(self.events()):
            if e.seq != i or e.prev_hash != prev or e.hash != event_hash(e):
                return False
            prev = e.hash
        return True
