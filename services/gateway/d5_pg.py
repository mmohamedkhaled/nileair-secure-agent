"""D5 in Postgres: approvals, decisions, handoffs, revoked tokens, kill switch (K6).

Owner: Khalil (gateway half) with Mansour (dashboard half); Postgres version 8 Dec 2026.

Same methods and fields as ``gateway.d5.D5``, on ``d5_queue`` (services/gateway/sql and
services/staff/sql). Every read goes to the database, so a decision or a kill switch set in
svc-staff is what svc-gateway sees on its next call. The role decides what an instance may
do: built with svc_gateway's connection it files and consumes approvals, opens handoffs and
revokes tokens, and any attempt to decide or to touch the kill switch fails with
InsufficientPrivilege (R-03, C-8, C-35). Built with svc_staff's, it decides and sets the
kill switch, and cannot rewrite what the agent filed.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

import psycopg

from contracts.audit import ApprovalDecision, ApprovalItem, Decision, KillSwitch
from contracts.tool_calls import ApprovalKind

_INITIAL = KillSwitch(
    engaged=False, changed_by="system", changed_at=datetime(2026, 1, 1, tzinfo=UTC),
    reason="initial",
)  # fmt: skip


class PostgresD5:
    def __init__(self, connect: Callable[[], psycopg.Connection]) -> None:
        self._connect = connect  # dbkit.connect(Service.GATEWAY) or (Service.STAFF)

    # --- read views, as the dashboard and the gateway use them ---
    @property
    def items(self) -> dict[str, ApprovalItem]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT item_id, case_id, kind, reason, filed_at FROM d5_queue.approval_items "
                "ORDER BY filed_at"
            ).fetchall()
        return {
            r[0]: ApprovalItem(item_id=r[0], case_id=r[1], kind=r[2], reason=r[3], filed_at=r[4])
            for r in rows
        }

    @property
    def decisions(self) -> dict[str, ApprovalDecision]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT item_id, decision, decided_by, decided_at FROM d5_queue.decisions"
            ).fetchall()
        return {
            r[0]: ApprovalDecision(item_id=r[0], decision=r[1], decided_by=r[2], decided_at=r[3])
            for r in rows
        }

    @property
    def kill(self) -> KillSwitch:
        """The newest kill-switch row; never engaged until someone engages it."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT engaged, changed_by, changed_at, reason FROM d5_queue.kill_switch "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return _INITIAL
        return KillSwitch(engaged=row[0], changed_by=row[1], changed_at=row[2], reason=row[3])

    # --- agent side (through the gateway) ---
    def file_approval(self, case_id: str, kind: ApprovalKind, reason: str) -> ApprovalItem:
        item = ApprovalItem(
            item_id=uuid.uuid4().hex,
            case_id=case_id,
            kind=kind,
            reason=reason,
            filed_at=datetime.now(UTC),
        )
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO d5_queue.approval_items (item_id, case_id, kind, reason, filed_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (item.item_id, item.case_id, item.kind.value, item.reason, item.filed_at),
            )
        return item

    def approval_count(self, case_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT count(*) FROM d5_queue.approval_items WHERE case_id = %s", (case_id,)
            ).fetchone()
        return row[0]

    def consume_approved(self, case_id: str, kind: ApprovalKind) -> bool:
        """Use up one supervisor approval of this kind for this case, if there is one. One
        statement with a row lock, so two gateways can never use the same approval."""
        with self._connect() as conn:
            row = conn.execute(
                """
                UPDATE d5_queue.approval_items SET consumed_at = now()
                WHERE item_id = (
                  SELECT i.item_id FROM d5_queue.approval_items i
                  JOIN d5_queue.decisions d ON d.item_id = i.item_id
                  WHERE i.case_id = %s AND i.kind = %s AND d.decision = 'approved'
                    AND i.consumed_at IS NULL
                  ORDER BY i.filed_at LIMIT 1
                  FOR UPDATE OF i SKIP LOCKED)
                RETURNING item_id
                """,
                (case_id, kind.value),
            ).fetchone()
        return row is not None

    def open_handoff(self, case_id: str) -> bool:
        """False when the case already has an open handoff (C-31)."""
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO d5_queue.handoffs (case_id) VALUES (%s) "
                "ON CONFLICT DO NOTHING RETURNING case_id",
                (case_id,),
            ).fetchone()
        return row is not None

    def has_handoff(self, case_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM d5_queue.handoffs WHERE case_id = %s", (case_id,)
            ).fetchone()
        return row is not None

    def handoff_cases(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT case_id FROM d5_queue.handoffs ORDER BY case_id")
            return [r[0] for r in rows.fetchall()]

    def is_revoked(self, jti: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM d5_queue.revoked_tokens WHERE jti = %s", (jti,)
            ).fetchone()
        return row is not None

    def revoke(self, jti: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO d5_queue.revoked_tokens (jti) VALUES (%s) ON CONFLICT DO NOTHING",
                (jti,),
            )

    # --- staff dashboard side ---
    def decide(self, item_id: str, decision: Decision, decided_by: str) -> ApprovalDecision:
        with self._connect() as conn:
            row = conn.execute(
                """
                INSERT INTO d5_queue.decisions (item_id, decision, decided_by)
                SELECT %s, %s, %s WHERE EXISTS (
                  SELECT 1 FROM d5_queue.approval_items WHERE item_id = %s)
                ON CONFLICT (item_id) DO NOTHING
                RETURNING decided_at
                """,
                (item_id, decision.value, decided_by, item_id),
            ).fetchone()
        if row is None:  # unknown item, or already decided
            raise LookupError(item_id)
        return ApprovalDecision(
            item_id=item_id, decision=decision, decided_by=decided_by, decided_at=row[0]
        )

    def set_kill_switch(self, engaged: bool, changed_by: str, reason: str) -> KillSwitch:
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO d5_queue.kill_switch (engaged, changed_by, reason) "
                "VALUES (%s, %s, %s) RETURNING changed_at",
                (engaged, changed_by, reason),
            ).fetchone()
        return KillSwitch(engaged=engaged, changed_by=changed_by, changed_at=row[0], reason=reason)
