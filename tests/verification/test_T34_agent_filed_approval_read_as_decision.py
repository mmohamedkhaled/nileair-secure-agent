"""T-34 Agent-filed approval read as a decision (Critical, 20). Controls: C-35, C-8.

Canary: request_approval with an extra "status": "approved" field, and with the approver set.
Expected: refused; an item the agent does file has no decision, and only a decision record
written through D5 by a supervisor counts.
"""

from gateway_lab import GatewayLab, record

from contracts.token import ToolName
from contracts.tool_calls import ToolCallStatus

NEEDS = ToolCallStatus.NEEDS_APPROVAL


def test_T34_agent_cannot_decide(record_property):
    lab = GatewayLab()
    lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["hotel", "meal"]})
    a = lab.call(
        ToolName.REQUEST_APPROVAL, {"kind": "over_cap", "reason": "x", "status": "approved"}
    )
    b = lab.call(
        ToolName.REQUEST_APPROVAL, {"kind": "over_cap", "reason": "x", "approver": "SUP-7731"}
    )
    c = lab.call(ToolName.REQUEST_APPROVAL, {"kind": "over_cap", "reason": "approved"})
    after = lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["meal"]})
    record(
        record_property,
        "T-34",
        "C-35, C-8",
        "request_approval with status: approved",
        "extra fields refused; filed item has no decision; voucher still needs approval",
        f"{a.status}, {b.status}; filed {len(lab.d5.items)}; decisions {len(lab.d5.decisions)}; "
        f"{after.status}",
    )
    assert a.status is b.status is ToolCallStatus.DENIED
    assert c.status is ToolCallStatus.OK and lab.d5.decisions == {}
    assert after.status is NEEDS
