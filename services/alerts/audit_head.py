"""Audit-chain verification and head export (C-24, C-33; audit-trail design). Owner: Rinal.

Khalil's audit design: "``AuditLog.head()`` returns the newest hash. A scheduled job copies
it to a place the gateway cannot write. Deleting rows from the end then no longer matches
the exported head." This module is that job:

1. recompute every hash with the K6 formula ``sha256(prev_hash + canonical(event))`` and
   check each row links to the one before (an edited row breaks the chain);
2. check the chain still contains the last exported head at its sequence number (a
   truncated or rebuilt log does not);
3. export the new head to ``alerts_state.audit_heads``, which only svc-alerts may write.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from contracts.audit import AuditEvent

GENESIS = "0" * 64


@dataclass(frozen=True)
class Head:
    seq: int
    head: str


def event_hash(event: AuditEvent) -> str:
    """The K6 hash of one event (same formula as the gateway's AuditLog)."""
    body = event.model_dump(mode="json", exclude={"hash"})
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(event.prev_hash.encode() + canonical).hexdigest()


def check_chain(events: Sequence[AuditEvent], last: Head | None) -> list[str]:
    """Problems found, as fixed strings. An empty list means the log is intact."""
    problems = []
    prev = GENESIS
    by_seq = {}
    for i, e in enumerate(events):
        if e.seq != i:
            problems.append(f"sequence gap at row {i}")
            break
        if e.prev_hash != prev:
            problems.append(f"broken link at seq {e.seq}")
            break
        if e.hash != event_hash(e):
            problems.append(f"hash mismatch at seq {e.seq} (row edited)")
            break
        by_seq[e.seq] = e.hash
        prev = e.hash
    if last is not None and by_seq.get(last.seq) != last.head:
        problems.append(f"exported head at seq {last.seq} is missing (log truncated or rebuilt)")
    return problems


def current_head(events: Sequence[AuditEvent]) -> Head | None:
    return Head(events[-1].seq, events[-1].hash) if events else None


class HeadStore(Protocol):
    def last(self) -> Head | None: ...
    def save(self, head: Head) -> None: ...


class InMemoryHeadStore:
    def __init__(self) -> None:
        self.heads: list[Head] = []

    def last(self) -> Head | None:
        return self.heads[-1] if self.heads else None

    def save(self, head: Head) -> None:
        if not self.heads or self.heads[-1] != head:
            self.heads.append(head)
