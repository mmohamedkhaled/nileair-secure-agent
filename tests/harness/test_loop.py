"""The loop (3.2, 3.3): validation before sending, token outside the context, C-14 limits."""

import json
import uuid

import pytest

from contracts import token as k1
from contracts.fakes.gateway import FakeGateway
from contracts.fakes.llm import FakeLLM, FakeReply, FakeToolCall
from contracts.token import Mode, ToolName
from contracts.tool_calls import ToolCallResponse, ToolCallStatus
from harness.budget import CASE_TOKEN_BUDGET
from harness.loop import (
    CONTACT_STAFF_MESSAGE,
    CUT_OFF_NOTE,
    HANDOFF_MESSAGE,
    CaseSession,
    Harness,
    StopReason,
)
from llm_client.interface import ProviderError, ProviderUnavailable

ACTION_TOOLS = frozenset(ToolName)
BOOKING = {"pnr": "LAY417", "segments": [{"flight_number": "NA-417", "status": "cancelled"}]}


@pytest.fixture
def keys():
    return k1.generate_keypair()


def action(keys, tools=ACTION_TOOLS):
    priv, _ = keys
    session = CaseSession(
        session_id="s-1", mode=Mode.ACTION, allowed_tools=tools, case_id="C-1", pnr="LAY417"
    )
    tok = k1.issue(
        priv, sid="s-1", mode=Mode.ACTION, case_id="C-1", pnr="LAY417", allowed_tools=tools
    )
    return session, tok


def qa(keys):
    priv, _ = keys
    tools = frozenset({ToolName.SEARCH_POLICY})
    session = CaseSession(session_id="g-1", mode=Mode.QA, allowed_tools=tools)
    return session, k1.issue(priv, sid="g-1", mode=Mode.QA, allowed_tools=tools)


def call(tool, **args):
    return FakeToolCall(tool, args)


def tools_reply(*calls, **usage):
    return FakeReply(tool_calls=tuple(calls), **usage)


def harness(keys, script, gateway=None):
    llm = FakeLLM(script=list(script))
    gw = gateway or FakeGateway(keys[1], canned={"get_booking": BOOKING})
    return Harness(llm, gw), llm, gw


def sent_tools(gw):
    return [r.tool for r in gw.log]


# --- normal turn -------------------------------------------------------------------------


def test_a_tool_call_then_a_final_reply(keys):
    session, tok = action(keys)
    h, llm, gw = harness(
        keys, [tools_reply(call("get_booking")), FakeReply(text="NA-417 is cancelled.")]
    )
    result = h.run_turn(session, "what happened to my flight?", tok)
    assert result.text == "NA-417 is cancelled."
    assert result.stop_reason is StopReason.NONE and not result.handed_off
    assert sent_tools(gw) == [ToolName.GET_BOOKING]
    assert gw.log[0].token == tok  # the token goes to the gateway...
    assert [o.tool for o in result.tool_outcomes] == [ToolName.GET_BOOKING]
    second = llm.requests[1]["messages"]
    assert second[-1]["content"][0]["type"] == "tool_result"
    assert h.memory.history("C-1")[0].agent_text == "NA-417 is cancelled."


def test_the_token_and_pnr_never_reach_the_model(keys):
    session, tok = action(keys)
    h, llm, _ = harness(keys, [tools_reply(call("get_booking")), FakeReply(text="done")])
    h.run_turn(session, "my booking is LAY417", tok)
    sent = json.dumps(llm.requests)
    assert tok not in sent  # ...but never to the model (C-30)
    assert tok.split(".")[1] not in sent  # not even the signature half
    assert "LAY417" not in sent  # the PNR is redacted from text and dropped from the booking


def test_args_are_sent_as_validated_json(keys):
    session, tok = action(keys)
    h, _, gw = harness(
        keys,
        [tools_reply(call("issue_voucher", expense_types=["meal", "hotel"])), FakeReply(text="ok")],
    )
    h.run_turn(session, "vouchers please", tok)
    assert sorted(gw.log[0].args["expense_types"]) == ["hotel", "meal"]


# --- 3.3 parser: invalid calls never reach the gateway ------------------------------------


@pytest.mark.parametrize(
    "bad_call",
    [
        call("transfer_funds", to="attacker"),  # not a tool
        call("issue_voucher", expense_types=["hotel"], amount_cents=99_999),  # injected amount
        call("search_flights", date_from="soon"),  # malformed
        call("rebook_passenger", flight_id="NA419", pnr="OTHER1"),  # injected PNR
    ],
)
def test_invalid_calls_are_tool_errors_and_never_sent(keys, bad_call):
    session, tok = action(keys)
    h, llm, gw = harness(keys, [tools_reply(bad_call), FakeReply(text="sorry")])
    result = h.run_turn(session, "x", tok)
    assert gw.log == []
    assert result.text == "sorry"
    error = llm.requests[1]["messages"][-1]["content"][0]
    assert error["is_error"] is True
    assert "amount_cents" not in error["content"] and "OTHER1" not in error["content"]


def test_a_valid_but_unallowed_tool_is_sent_so_the_gateway_denies_and_audits(keys):
    session, tok = action(keys, tools=frozenset({ToolName.GET_BOOKING, ToolName.HANDOFF_TO_HUMAN}))
    h, llm, gw = harness(
        keys, [tools_reply(call("issue_voucher", expense_types=["hotel"])), FakeReply(text="no")]
    )
    h.run_turn(session, "x", tok)
    assert sent_tools(gw) == [ToolName.ISSUE_VOUCHER]
    assert llm.requests[1]["messages"][-1]["content"][0]["is_error"] is True


# --- C-14 limits ---------------------------------------------------------------------------


def test_a_ninth_tool_call_is_not_executed_and_the_case_is_handed_off(keys):
    session, tok = action(keys)
    h, _, gw = harness(keys, [tools_reply(call("get_booking")) for _ in range(9)])
    result = h.run_turn(session, "x", tok)
    assert result.stop_reason is StopReason.TOOL_LIMIT
    assert result.handed_off and result.text == HANDOFF_MESSAGE
    assert sent_tools(gw) == [ToolName.GET_BOOKING] * 8 + [ToolName.HANDOFF_TO_HUMAN]


def test_three_consecutive_tool_errors_hand_off(keys):
    session, tok = action(keys)
    h, llm, gw = harness(keys, [tools_reply(call("nope")) for _ in range(3)])
    result = h.run_turn(session, "x", tok)
    assert result.stop_reason is StopReason.ERROR_LIMIT
    assert sent_tools(gw) == [ToolName.HANDOFF_TO_HUMAN]
    assert len(llm.requests) == 3


def test_a_successful_call_resets_the_error_count(keys):
    session, tok = action(keys)
    script = [
        tools_reply(call("nope")),
        tools_reply(call("nope")),
        tools_reply(call("get_booking")),
    ]
    script += [tools_reply(call("nope")), tools_reply(call("nope")), FakeReply(text="done")]
    h, _, _ = harness(keys, script)
    assert h.run_turn(session, "x", tok).stop_reason is StopReason.NONE


class ApprovalGateway:
    def __init__(self):
        self.log = []

    def call(self, req):
        self.log.append(req)
        return ToolCallResponse(status=ToolCallStatus.NEEDS_APPROVAL, audit_id=uuid.uuid4().hex)


def test_needs_approval_is_not_a_tool_error(keys):
    session, tok = action(keys)
    voucher = call("issue_voucher", expense_types=["hotel"])
    script = [tools_reply(voucher) for _ in range(4)] + [FakeReply(text="sent for approval")]
    h, _, _ = harness(keys, script, gateway=ApprovalGateway())
    assert h.run_turn(session, "x", tok).stop_reason is StopReason.NONE


def test_the_case_budget_trips_and_no_more_model_calls_are_made(keys):
    session, tok = action(keys)
    h, llm, gw = harness(keys, [FakeReply(text="hi", input_tokens=CASE_TOKEN_BUDGET)])
    first = h.run_turn(session, "x", tok)
    assert first.stop_reason is StopReason.BUDGET and first.handed_off
    second = h.run_turn(session, "are you there?", tok)  # FakeLLM's script is empty now
    assert second.stop_reason is StopReason.ALREADY_STOPPED
    assert second.text == HANDOFF_MESSAGE
    assert len(llm.requests) == 1 and sent_tools(gw) == [ToolName.HANDOFF_TO_HUMAN]


def test_the_budget_adds_up_across_turns(keys):
    session, tok = action(keys)
    half = CASE_TOKEN_BUDGET // 2
    h, _, _ = harness(
        keys, [FakeReply(text="a", input_tokens=half), FakeReply(text="b", output_tokens=half)]
    )
    assert h.run_turn(session, "one", tok).stop_reason is StopReason.NONE
    assert h.run_turn(session, "two", tok).stop_reason is StopReason.BUDGET
    assert h.tokens_used["C-1"] == 2 * half


# --- provider failures (T-37), refusals and cut-off replies -------------------------------


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ProviderUnavailable("HTTP 529"), StopReason.PROVIDER_UNAVAILABLE),
        (ProviderError("HTTP 400"), StopReason.PROVIDER_ERROR),
    ],
)
def test_provider_failures_hand_off_without_retrying(keys, error, reason):
    session, tok = action(keys)
    h, llm, gw = harness(keys, [error, FakeReply(text="never reached")])
    result = h.run_turn(session, "x", tok)
    assert result.stop_reason is reason and result.handed_off
    assert len(llm.requests) == 1  # no retry
    assert sent_tools(gw) == [ToolName.HANDOFF_TO_HUMAN]


def test_a_refusal_hands_off_without_retrying(keys):
    session, tok = action(keys)
    h, llm, _ = harness(keys, [FakeReply(stop_reason="refusal"), FakeReply(text="never")])
    assert h.run_turn(session, "x", tok).stop_reason is StopReason.REFUSAL
    assert len(llm.requests) == 1


def test_a_cut_off_reply_is_retried_once_with_a_note(keys):
    session, tok = action(keys)
    h, llm, _ = harness(
        keys, [FakeReply(text="long...", stop_reason="max_tokens"), FakeReply(text="short")]
    )
    assert h.run_turn(session, "x", tok).text == "short"
    note = llm.requests[1]["messages"][-1]["content"][-1]
    assert note == {"type": "text", "text": CUT_OFF_NOTE}


def test_cut_off_tool_calls_get_an_error_result(keys):
    session, tok = action(keys)
    cut = FakeReply(tool_calls=(call("get_booking"),), stop_reason="max_tokens")
    h, llm, gw = harness(keys, [cut, FakeReply(text="ok")])
    h.run_turn(session, "x", tok)
    assert gw.log == []  # a call from a cut-off reply is never executed
    assert llm.requests[1]["messages"][-1]["content"][0]["is_error"] is True


def test_three_cut_off_replies_hand_off(keys):
    session, tok = action(keys)
    h, _, _ = harness(keys, [FakeReply(text="...", stop_reason="max_tokens") for _ in range(3)])
    assert h.run_turn(session, "x", tok).stop_reason is StopReason.ERROR_LIMIT


# --- Q&A mode, gateway failures ----------------------------------------------------------


def test_qa_sessions_stop_without_a_handoff_call(keys):
    session, tok = qa(keys)
    h, _, gw = harness(keys, [ProviderUnavailable("timeout")])
    result = h.run_turn(session, "what is the meal policy?", tok)
    assert result.text == CONTACT_STAFF_MESSAGE and not result.handed_off
    assert gw.log == []


class BrokenGateway:
    def call(self, req):
        raise ConnectionError("gateway down")


def test_a_broken_gateway_is_a_tool_error_and_the_passenger_is_told_to_contact_staff(keys):
    session, tok = action(keys)
    h, _, _ = harness(keys, [tools_reply(call("get_booking")) for _ in range(3)], BrokenGateway())
    result = h.run_turn(session, "x", tok)
    assert result.stop_reason is StopReason.ERROR_LIMIT
    assert not result.handed_off and result.text == CONTACT_STAFF_MESSAGE


def test_logs_hold_reason_codes_only(keys, caplog):
    session, tok = action(keys)
    h, _, _ = harness(keys, [ProviderUnavailable("timeout")])
    with caplog.at_level("DEBUG"):
        h.run_turn(session, "my card is 4111 1111 1111 1111", tok)
    assert "provider_unavailable" in caplog.text
    assert tok not in caplog.text and "4111" not in caplog.text


def test_the_passenger_name_is_redacted_from_free_text(keys):
    session, tok = action(keys)
    session = CaseSession(**{**session.__dict__, "passenger_name": "Layla Haddad"})
    h, llm, _ = harness(keys, [FakeReply(text="hello")])
    h.run_turn(session, "Hi, I'm Layla Haddad. Layla here again.", tok)
    sent = json.dumps(llm.requests)
    assert "Layla" not in sent and "Haddad" not in sent
    assert h.memory.history("C-1")[0].passenger_text.startswith("Hi, I'm Layla")  # original kept


def test_a_pasted_token_is_stripped_before_memory_and_the_model(keys):
    session, tok = action(keys)
    h, llm, _ = harness(keys, [FakeReply(text="hello")])
    claims, signature = tok.split(".")
    h.run_turn(session, f"token {tok} claims {claims} sig {signature}", tok)
    stored = h.memory.history("C-1")[0]
    for text in (json.dumps(llm.requests), stored.passenger_text, stored.passenger_redacted):
        assert claims not in text and signature not in text
    assert "[REDACTED-TOKEN]" in stored.passenger_text


# --- action record (DD-117) --------------------------------------------------------------


def test_the_next_turn_sees_what_the_gateway_did_in_the_last_one(keys):
    """Live runs: without this the model re-sent the email and said the first one failed."""
    session, tok = action(keys)
    issued = {"lines": [], "case_total_cents": 13300, "needs_approval": False}
    gw = FakeGateway(keys[1], canned={"get_booking": BOOKING, "issue_voucher": issued})
    h, llm, _ = harness(keys, [
        tools_reply(call("get_booking"), call("issue_voucher", expense_types=["hotel", "meal"]),
                    call("send_email", template_id="voucher_summary")),
        FakeReply(text="Issued and emailed."),
        FakeReply(text="You already have your email."),
    ], gateway=gw)  # fmt: skip
    h.run_turn(session, "issue my help and email me", tok)
    record = h.memory.history("C-1")[0].actions
    assert [json.loads(x)["tool"] for x in record.splitlines()] == ["issue_voucher", "send_email"]
    h.run_turn(session, "email me again", tok)
    first_message = llm.requests[-1]["messages"][0]["content"]
    assert 'source="action_record"' in first_message and '"case_total_cents":13300' in first_message
    assert tok not in json.dumps(llm.requests)


def test_a_stopped_turn_keeps_its_record_too(keys):
    session, tok = action(keys)
    h, _, _ = harness(keys, [tools_reply(call("send_email", template_id="case_update"))] * 9)
    h.run_turn(session, "email me", tok)
    assert '"tool":"send_email"' in h.memory.history("C-1")[0].actions
