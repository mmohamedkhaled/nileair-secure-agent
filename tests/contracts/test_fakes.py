"""Smoke tests: the fakes honour their contracts."""

import pytest

from contracts import token as k1
from contracts.fakes.gateway import FakeGateway
from contracts.fakes.llm import FakeLLM, FakeReply
from contracts.fakes.retrieval import FakeRetrieval, make_chunk
from contracts.retrieval import TOP_K
from contracts.token import Mode, ToolName
from contracts.tool_calls import ToolCallRequest, ToolCallStatus


@pytest.fixture
def gw_and_token():
    priv, pub = k1.generate_keypair()
    tok = k1.issue(
        priv,
        sid="s",
        mode=Mode.ACTION,
        case_id="C-1",
        pnr="LAY417",
        allowed_tools={ToolName.ISSUE_VOUCHER},
    )
    return FakeGateway(pub), tok


def test_gateway_allows_listed_tool(gw_and_token):
    gw, tok = gw_and_token
    r = gw.call(
        ToolCallRequest(
            token=tok, tool="issue_voucher", args={"expense_types": ["meal"]}, turn_id="t"
        )
    )
    assert r.status is ToolCallStatus.OK


def test_gateway_denies_unlisted_tool(gw_and_token):
    gw, tok = gw_and_token
    r = gw.call(
        ToolCallRequest(token=tok, tool="send_email", args={"template_id": "x"}, turn_id="t")
    )
    assert r.status is ToolCallStatus.DENIED


def test_gateway_denies_amount_argument(gw_and_token):
    """issue_voucher takes no amount (T-12): an injected amount is rejected."""
    gw, tok = gw_and_token
    r = gw.call(
        ToolCallRequest(
            token=tok,
            tool="issue_voucher",
            args={"expense_types": ["hotel"], "amount_cents": 99_999},
            turn_id="t",
        )
    )
    assert r.status is ToolCallStatus.DENIED


def test_fake_llm_script_and_exhaustion():
    llm = FakeLLM(script=[FakeReply(text="hi")])
    assert llm.complete([{"role": "user", "content": "x"}]).text == "hi"
    with pytest.raises(AssertionError, match="exhausted"):
        llm.complete([])


def test_fake_retrieval_top_k():
    chunks = [make_chunk(f"p#{i}", f"meal voucher rule {i}") for i in range(10)]
    res = FakeRetrieval(chunks).search("meal voucher")
    assert 0 < len(res.chunks) <= TOP_K
