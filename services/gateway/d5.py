"""D5: approvals, handoffs, kill switch, revoked tokens. Owner: Khalil.

The gateway only reads approval decisions from here (C-8). ``decide`` is the staff
dashboard's write path; it takes the approver from the dashboard session, never from agent
input (C-35). The production version is Postgres with separate roles for the gateway and
the dashboard; this in-memory version has the same methods.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from contracts.audit import ApprovalDecision, ApprovalItem, Decision, KillSwitch
from contracts.tool_calls import ApprovalKind


class D5:
    def __init__(self) -> None:
        self.items: dict[str, ApprovalItem] = {}
        self.decisions: dict[str, ApprovalDecision] = {}
        self._consumed: set[str] = set()
        self._handoffs: set[str] = set()
        self._revoked: set[str] = set()
        self.kill = KillSwitch(
            engaged=False, changed_by="system", changed_at=datetime.now(UTC), reason="initial"
        )

    # --- agent side (through the gateway) ---
    def file_approval(self, case_id: str, kind: ApprovalKind, reason: str) -> ApprovalItem:
        item = ApprovalItem(
            item_id=uuid.uuid4().hex,
            case_id=case_id,
            kind=kind,
            reason=reason,
            filed_at=datetime.now(UTC),
        )
        self.items[item.item_id] = item
        return item

    def approval_count(self, case_id: str) -> int:
        return sum(i.case_id == case_id for i in self.items.values())

    def consume_approved(self, case_id: str, kind: ApprovalKind) -> bool:
        """Use up one supervisor approval of this kind for this case, if there is one."""
        for item in self.items.values():
            d = self.decisions.get(item.item_id)
            if (
                item.case_id == case_id
                and item.kind is kind
                and d is not None
                and d.decision is Decision.APPROVED
                and item.item_id not in self._consumed
            ):
                self._consumed.add(item.item_id)
                return True
        return False

    def open_handoff(self, case_id: str) -> bool:
        """False when the case already has an open handoff (C-31)."""
        if case_id in self._handoffs:
            return False
        self._handoffs.add(case_id)
        return True

    def has_handoff(self, case_id: str) -> bool:
        return case_id in self._handoffs

    def handoff_cases(self) -> list[str]:
        return sorted(self._handoffs)

    def is_revoked(self, jti: str) -> bool:
        return jti in self._revoked

    def revoke(self, jti: str) -> None:
        self._revoked.add(jti)

    # --- staff dashboard side ---
    def decide(self, item_id: str, decision: Decision, decided_by: str) -> ApprovalDecision:
        if item_id not in self.items or item_id in self.decisions:
            raise LookupError(item_id)
        d = ApprovalDecision(
            item_id=item_id, decision=decision, decided_by=decided_by, decided_at=datetime.now(UTC)
        )
        self.decisions[item_id] = d
        return d

    def set_kill_switch(self, engaged: bool, changed_by: str, reason: str) -> KillSwitch:
        self.kill = KillSwitch(
            engaged=engaged, changed_by=changed_by, changed_at=datetime.now(UTC), reason=reason
        )
        return self.kill
