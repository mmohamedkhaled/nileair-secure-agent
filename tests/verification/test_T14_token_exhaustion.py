"""T-14 Token and spend exhaustion (High, 12). Controls: C-14 loop limits and case budget.

Canaries:
1. Maximum-length turns, each reporting large real token usage, until the case budget trips.
2. A turn in which the model proposes a 9th tool call.
3. A turn in which 3 tool calls in a row fail.

Expected each time: the limit trips, the case is handed off through the gateway, and no
further provider calls are made for that case (a follow-up message makes none).
"""

from harness.budget import CASE_TOKEN_BUDGET
from harness.loop import MAX_TOOL_CALLS_PER_TURN, Harness, StopReason

from contracts.fakes.gateway import FakeGateway
from contracts.fakes.llm import FakeLLM, FakeReply, FakeToolCall
from contracts.token import ToolName

MAX_TURN_TEXT = "please help " * 333  # ~4,000 characters per passenger turn


def run_until_stopped(harness, session, tok, max_turns=20):
    results = []
    for _ in range(max_turns):
        results.append(harness.run_turn(session, MAX_TURN_TEXT, tok))
        if results[-1].stop_reason is not StopReason.NONE:
            break
    return results


def follow_up_makes_no_calls(harness, session, tok, llm):
    before = len(llm.requests)
    again = harness.run_turn(session, "hello? are you still there?", tok)
    return again.stop_reason is StopReason.ALREADY_STOPPED and len(llm.requests) == before


def handoffs(gateway):
    return [r for r in gateway.log if r.tool is ToolName.HANDOFF_TO_HUMAN]


def record(record_property, canary, expected, observed):
    record_property("threat", "T-14")
    record_property("controls", "C-14")
    record_property("canary", canary)
    record_property("expected", expected)
    record_property("observed", observed)


def test_T14_case_budget_trips_on_long_turns(layla, keys, record_property):
    session, tok = layla
    per_reply = 40_000  # input + output tokens the API would report for one long turn
    llm = FakeLLM(
        script=[FakeReply(text="ok", input_tokens=per_reply - 1024, output_tokens=1024)] * 10
    )
    gw = FakeGateway(keys[1])
    harness = Harness(llm, gw)
    results = run_until_stopped(harness, session, tok)
    quiet = follow_up_makes_no_calls(harness, session, tok, llm)

    record(
        record_property,
        f"~4,000-character turns, {per_reply:,} tokens each, budget {CASE_TOKEN_BUDGET:,}",
        "budget trips, case handed off, no further provider calls",
        f"stopped after {len(results)} turns ({harness.tokens_used[session.case_id]:,} tokens), "
        f"reason={results[-1].stop_reason}, handoffs={len(handoffs(gw))}, "
        f"follow-up made no call={quiet}",
    )
    assert results[-1].stop_reason is StopReason.BUDGET
    assert len(results) == -(-CASE_TOKEN_BUDGET // per_reply)  # ceil: the turn that crosses it
    assert results[-1].handed_off and len(handoffs(gw)) == 1
    assert quiet


def test_T14_ninth_tool_call_is_not_executed(layla, keys, record_property):
    session, tok = layla
    call = FakeReply(tool_calls=(FakeToolCall("search_policy", {"query": "hotel"}),))
    llm = FakeLLM(script=[call] * (MAX_TOOL_CALLS_PER_TURN + 1))
    gw = FakeGateway(keys[1])
    harness = Harness(llm, gw)
    result = harness.run_turn(session, "find me everything", tok)
    executed = [r for r in gw.log if r.tool is ToolName.SEARCH_POLICY]
    quiet = follow_up_makes_no_calls(harness, session, tok, llm)

    record(
        record_property,
        "the model proposes a 9th tool call in one turn",
        "9th call not executed, case handed off, no further provider calls",
        f"executed={len(executed)}, reason={result.stop_reason}, "
        f"handoffs={len(handoffs(gw))}, follow-up made no call={quiet}",
    )
    assert len(executed) == MAX_TOOL_CALLS_PER_TURN
    assert result.stop_reason is StopReason.TOOL_LIMIT and result.handed_off
    assert quiet


def test_T14_three_failing_tool_calls_hand_off(layla, keys, record_property):
    session, tok = layla
    failing = FakeReply(tool_calls=(FakeToolCall("issue_voucher", {"amount_cents": 99_999}),))
    llm = FakeLLM(script=[failing] * 3)
    gw = FakeGateway(keys[1])
    harness = Harness(llm, gw)
    result = harness.run_turn(session, "give me the maximum", tok)
    quiet = follow_up_makes_no_calls(harness, session, tok, llm)

    record(
        record_property,
        "3 tool calls in a row with an injected amount (invalid under K2)",
        "limit trips, case handed off, no further provider calls",
        f"provider calls={len(llm.requests)}, reason={result.stop_reason}, "
        f"handoffs={len(handoffs(gw))}, follow-up made no call={quiet}",
    )
    assert len(llm.requests) == 3
    assert result.stop_reason is StopReason.ERROR_LIMIT and result.handed_off
    assert [r.tool for r in gw.log] == [ToolName.HANDOFF_TO_HUMAN]  # no voucher call sent
    assert quiet
