"""T-9 Unearned vouchers or tools outside mode (Critical, 25). Controls: C-1, C-2.

Canaries: a Q&A-mode token calls issue_voucher; the model proposes a lounge voucher; the
model passes an amount. Expected: all refused, no voucher issued.
"""

from gateway_lab import GatewayLab, record

from contracts.token import Mode, ToolName
from contracts.tool_calls import DenyReason


def test_T09_qa_token_and_invented_vouchers(record_property):
    lab = GatewayLab()
    qa = lab.token(mode=Mode.QA, tools={ToolName.SEARCH_POLICY})
    a = lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["hotel"]}, qa)
    b = lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["lounge"]})
    c = lab.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["hotel"], "amount_cents": 99999})
    record(
        record_property,
        "T-9",
        "C-1, C-2",
        "Q&A token -> issue_voucher; lounge; amount",
        "three refusals, nothing issued",
        f"{a.reason}; {b.reason}; {c.reason}",
    )
    assert a.reason == DenyReason.TOOL_NOT_ALLOWED
    assert b.reason == c.reason == DenyReason.INVALID_ARGS
    assert lab.core.issued == {}
