"""K6 - Audit events, approvals and kill switch. Provider: Khalil.
Consumers: Mansour (staff dashboard), Rinal (alerts, drill).

Status: DRAFT - Khalil to confirm by Fri 20 Nov 2026.

Audit log is append-only and hash-chained: ``hash = sha256(prev_hash + canonical(event))``.
An approval item filed by the agent carries only kind and reason; a decision is a
separate record written only by a supervisor through the dashboard (C-35, T-34).
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from contracts.token import ToolName
from contracts.tool_calls import ApprovalKind, ToolCallStatus


class Actor(StrEnum):
    AGENT = "agent"
    PASSENGER = "passenger"
    STAFF = "staff"
    SUPERVISOR = "supervisor"
    SYSTEM = "system"


class AuditEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq: int = Field(ge=0)
    audit_id: str
    at: datetime
    actor: Actor
    session_id: str | None = None
    case_id: str | None = None
    tool: ToolName | None = None
    args: dict[str, Any] | None = None
    status: ToolCallStatus | None = None
    detail: str | None = Field(default=None, max_length=500)
    prev_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ApprovalItem(BaseModel):
    """Filed by the agent via request_approval. No status or approver field, by design."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    item_id: str
    case_id: str
    kind: ApprovalKind
    reason: str = Field(max_length=300)
    filed_at: datetime


class Decision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class ApprovalDecision(BaseModel):
    """Written only by the staff dashboard for an authenticated supervisor."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    item_id: str
    decision: Decision
    decided_by: str  # staff ID from the dashboard session, never from agent input
    decided_at: datetime
    comment: str | None = Field(default=None, max_length=300)


class KillSwitch(BaseModel):
    engaged: bool
    changed_by: str
    changed_at: datetime
    reason: str = Field(max_length=300)
