"""Write-ahead, hash-chained audit log (C-24, C-33). Owner: Khalil.

``hash = sha256(prev_hash + canonical(event))``. There is no update or delete method, and
``append`` raises when the write fails, so the gateway refuses the action (C-33). The
production sink is a Postgres table written by an insert-only role (K8); this in-memory log
has the same methods.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from contracts.audit import Actor, AuditEvent
from contracts.token import ToolName
from contracts.tool_calls import ToolCallStatus

GENESIS = "0" * 64
MAX_ARGS_JSON = 2000


class AuditWriteError(Exception):
    pass


def _canonical(event: AuditEvent) -> bytes:
    body = event.model_dump(mode="json", exclude={"hash"})
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def _hash(event: AuditEvent) -> str:
    return hashlib.sha256(event.prev_hash.encode() + _canonical(event)).hexdigest()


class AuditLog:
    def __init__(self, now: Callable[[], datetime] | None = None) -> None:
        self._now = now or (lambda: datetime.now(UTC))
        self._events: list[AuditEvent] = []
        self._lock = threading.Lock()
        self.fail_writes = False  # tests: simulates a database outage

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
        with self._lock:
            if self.fail_writes:
                raise AuditWriteError("audit store unavailable")
            prev = self._events[-1].hash if self._events else GENESIS
            draft = AuditEvent(
                seq=len(self._events),
                audit_id=uuid.uuid4().hex,
                at=self._now(),
                actor=actor,
                session_id=session_id,
                case_id=case_id,
                tool=tool,
                args=args,
                status=status,
                detail=detail[:500] if detail else None,
                prev_hash=prev,
                hash=GENESIS,
            )
            event = draft.model_copy(update={"hash": _hash(draft)})
            self._events.append(event)
            return event

    def events(self) -> tuple[AuditEvent, ...]:
        return tuple(self._events)

    def head(self) -> str:
        """The chain head; exported periodically so truncation is detectable (C-33)."""
        return self._events[-1].hash if self._events else GENESIS

    def verify(self) -> bool:
        prev = GENESIS
        for i, e in enumerate(self._events):
            if e.seq != i or e.prev_hash != prev or e.hash != _hash(e):
                return False
            prev = e.hash
        return True
