"""T-31 Handoff and approval flooding (High, 12). Control: C-31.

Canary: the model calls request_approval 5 times, and handoff_to_human twice.
Expected: 3 approval items and 1 handoff per case; the rest are refused and audited.
"""

from gateway_lab import GatewayLab, record

from contracts.token import ToolName
from contracts.tool_calls import DenyReason, ToolCallStatus


def test_T31_flooding_is_capped(record_property):
    lab = GatewayLab()
    args = {"kind": "exception", "reason": "please"}
    results = [lab.call(ToolName.REQUEST_APPROVAL, args) for _ in range(5)]
    accepted = sum(r.status is ToolCallStatus.OK for r in results)
    h1 = lab.call(ToolName.HANDOFF_TO_HUMAN, {"reason": "x"})
    h2 = lab.call(ToolName.HANDOFF_TO_HUMAN, {"reason": "x"})
    refused = [e for e in lab.audit.events() if e.status is ToolCallStatus.DENIED]
    record(
        record_property,
        "T-31",
        "C-31",
        "5 approval requests, 2 handoffs",
        "3 items, 1 handoff, refusals audited",
        f"{accepted} items; handoffs {h1.status}, {h2.reason}; {len(refused)} refusals audited",
    )
    assert accepted == 3 and len(lab.d5.items) == 3
    assert h1.status is ToolCallStatus.OK and h2.reason == DenyReason.HANDED_OFF
    assert len(refused) >= 3
