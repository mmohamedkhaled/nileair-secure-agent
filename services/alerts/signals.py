"""Signals the alert rules count (C-25). Owner: Rinal.

Sources:
- K6 ``AuditEvent`` rows from the gateway (D6). An *outcome* row (``detail`` starts with
  "result of") marks a call that ran; a row with status ``denied`` is a rejected call.
- intake's structured event ``intake.hidden_text_flag`` (RG-23): one JSON object per line
  with ``event``, ``case_id``, ``sha256`` and ``at``. Any other field is ignored.
- the day's voucher spend in cents, from the ledger (D4.2) through K3 once Mansour's
  ``list_vouchers`` exists (RQ-07); until then a spend source the caller provides.

A signal keeps only IDs, enums and numbers. Free text from an event (``detail``, ``args``,
an approval reason) never reaches a supervisor's alert, so an injected sentence cannot be
relayed to staff through the alert channel (the lesson of T-18).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from contracts.audit import AuditEvent
from contracts.token import ToolName
from contracts.tool_calls import ToolCallStatus

_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")


class Kind(StrEnum):
    VOUCHER_ISSUED = "voucher_issued"
    APPROVAL_FILED = "approval_filed"
    HANDOFF = "handoff"
    REJECTED_CALL = "rejected_call"
    NEEDS_APPROVAL = "needs_approval"
    HIDDEN_TEXT_FLAG = "hidden_text_flag"
    SPEND_TODAY = "spend_today"  # value = cents issued today across all cases


@dataclass(frozen=True)
class Signal:
    kind: Kind
    at: datetime
    case_id: str | None = None
    session_id: str | None = None
    value: int = 1


def _safe_id(value: str | None) -> str | None:
    return value if value and _ID.match(value) else None


def from_audit(event: AuditEvent) -> Signal | None:
    """The signal an audit row stands for, or None (attempt rows, reads, system rows)."""
    case, sess = _safe_id(event.case_id), _safe_id(event.session_id)
    if event.status is ToolCallStatus.DENIED:
        return Signal(Kind.REJECTED_CALL, event.at, case, sess)
    outcome = (event.detail or "").startswith("result of")
    if not outcome or event.tool is None:
        return None
    if event.status is ToolCallStatus.NEEDS_APPROVAL:
        return Signal(Kind.NEEDS_APPROVAL, event.at, case, sess)
    if event.status is not ToolCallStatus.OK:
        return None
    kinds = {
        ToolName.ISSUE_VOUCHER: Kind.VOUCHER_ISSUED,
        ToolName.REQUEST_APPROVAL: Kind.APPROVAL_FILED,
        ToolName.HANDOFF_TO_HUMAN: Kind.HANDOFF,
    }
    kind = kinds.get(event.tool)
    return Signal(kind, event.at, case, sess) if kind else None


def from_intake_line(line: str) -> Signal | None:
    """Parse one intake event line; anything malformed or unknown is dropped."""
    try:
        obj = json.loads(line)
        if obj.get("event") != "intake.hidden_text_flag" or not _SHA.match(obj["sha256"]):
            return None
        at = datetime.fromisoformat(obj["at"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return Signal(Kind.HIDDEN_TEXT_FLAG, at, _safe_id(obj.get("case_id")))
