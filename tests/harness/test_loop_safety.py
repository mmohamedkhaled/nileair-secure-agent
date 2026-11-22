"""Harness safety fixes from the security review (DD-98, DD-100, DD-102, DD-104, DD-108).

All data synthetic. Each test fails if its fix is removed.
"""

import json

import pytest
from harness import loop as loop_module
from harness.budget import GUEST_TOKEN_BUDGET, RollingTokenMeter, estimate_call_tokens
from harness.loop import (
    GUEST_IDLE_SECONDS,
    SWEEP_EVERY_TURNS,
    TURN_DEADLINE_SECONDS,
    CaseSession,
    Harness,
    StopReason,
)
from llm_client.interface import ChatReply, ToolCall, Usage

from contracts import token as k1
from contracts.fakes.gateway import FakeGateway
from contracts.fakes.llm import FakeLLM, FakeReply, FakeToolCall
from contracts.token import Mode, ToolName
from contracts.tool_calls import ToolCallResponse, ToolCallStatus

ACTION_TOOLS = frozenset(ToolName)
QA_TOOLS = frozenset({ToolName.SEARCH_POLICY})


class Clock:
    def __init__(self):
        self.now = 1_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def keys():
    return k1.generate_keypair()


def action(keys):
    priv, _ = keys
    session = CaseSession("s-1", Mode.ACTION, ACTION_TOOLS, case_id="C-1", pnr="LAY417")
    tok = k1.issue(
        priv, sid="s-1", mode=Mode.ACTION, case_id="C-1", pnr="LAY417", allowed_tools=ACTION_TOOLS
    )
    return session, tok


def guest(keys, n=1):
    priv, _ = keys
    session = CaseSession(f"g-{n}", Mode.QA, QA_TOOLS)
    return session, k1.issue(priv, sid=f"g-{n}", mode=Mode.QA, allowed_tools=QA_TOOLS)


# --- one turn at a time per conversation (DD-100) --------------------------------------------


def test_a_second_turn_while_one_is_running_makes_no_model_call(keys):
    session, tok = action(keys)
    inner = {}

    class ReentrantLLM:
        """While the first turn's model call is in progress, the passenger sends again."""

        calls = 0

        def chat(self, **_):
            ReentrantLLM.calls += 1
            if ReentrantLLM.calls == 1:
                inner["result"] = harness.run_turn(session, "are you there?", tok)
            text_block = {"type": "text", "text": "done"}
            return ChatReply("done", (), Usage(10, 10), "end_turn", (text_block,))

    harness = Harness(ReentrantLLM(), FakeGateway(keys[1]))
    first = harness.run_turn(session, "rebook me", tok)
    assert first.text == "done"
    assert inner["result"].stop_reason is StopReason.STILL_ANSWERING
    assert ReentrantLLM.calls == 1  # the second turn never reached the model
    # Once the first turn has finished, the conversation accepts turns again.
    assert harness.run_turn(session, "thanks", tok).stop_reason is StopReason.NONE


def test_the_guest_meter_reserves_before_the_call():
    meter = RollingTokenMeter(limit=100)
    assert meter.reserve(60)
    assert not meter.reserve(60)  # the first reservation already holds the room
    meter.settle(60, 10)  # the call used only 10
    assert meter.used() == 10
    assert meter.reserve(60)


def test_guest_reservations_are_released_when_the_call_fails(keys):
    from llm_client.interface import ProviderUnavailable

    session, tok = guest(keys)
    meter = RollingTokenMeter()
    harness = Harness(
        FakeLLM([ProviderUnavailable("HTTP 529")]), FakeGateway(keys[1]), guest_meter=meter
    )
    harness.run_turn(session, "what is the meal policy?", tok)
    assert meter.used() == 0


def test_non_ascii_text_is_estimated_per_byte():
    """A byte-level tokenizer can spend a token per byte; the estimate must not be lower."""
    emoji = "\U0001f600" * 1_000  # 4 bytes each
    estimate = estimate_call_tokens("", [{"role": "user", "content": emoji}], [])
    assert estimate >= 4_000


def test_a_non_ascii_message_that_could_cross_the_budget_is_never_sent(keys):
    session, tok = guest(keys)
    llm = FakeLLM([FakeReply(text="never")])
    harness = Harness(llm, FakeGateway(keys[1]))
    # 13,000 characters: estimated at 6,500 tokens as ASCII, but 52,000 as 4-byte characters.
    result = harness.run_turn(session, "\U0001f600" * 13_000, tok)
    assert result.stop_reason is StopReason.BUDGET and llm.requests == []
    assert GUEST_TOKEN_BUDGET < 52_000


# --- the token and free text from tools (DD-98) ---------------------------------------------


class EchoGateway:
    """A buggy gateway that puts the token in its reason and in a result."""

    def call(self, req):
        if req.tool is ToolName.HANDOFF_TO_HUMAN:
            return ToolCallResponse(status=ToolCallStatus.OK, audit_id="a")
        return ToolCallResponse(
            status=ToolCallStatus.OK,
            reason=f"ok {req.token.split('.')[1]}",
            result={
                "chunks": [
                    {
                        "source": "partner",
                        "doc_id": "d",
                        "doc_version": "1",
                        "text": f"auth={req.token}",
                    }
                ]
            },
            audit_id="a",
        )


def test_a_token_echoed_by_the_gateway_never_reaches_the_model(keys):
    session, tok = action(keys)
    llm = FakeLLM(
        [
            FakeReply(tool_calls=(FakeToolCall("search_policy", {"query": "hotels"}),)),
            FakeReply(text="ok"),
        ]
    )
    Harness(llm, EchoGateway()).run_turn(session, "hotels?", tok)
    sent = json.dumps(llm.requests)
    for part in (tok, *tok.split(".")):
        assert part not in sent


# --- results that can't be prepared (DD-104) ---------------------------------------------


def test_an_unusable_result_is_a_tool_error_not_a_crash(keys, monkeypatch):
    """Whatever goes wrong while preparing a result, the turn goes on as a tool error."""
    session, tok = action(keys)

    def boom(**_):
        raise RecursionError("a result nested too deep")

    monkeypatch.setattr(loop_module, "tool_result_block", boom)
    llm = FakeLLM(
        [
            FakeReply(tool_calls=(FakeToolCall("get_booking", {}),)),
            FakeReply(text="Sorry, I couldn't read that."),
        ]
    )
    result = Harness(llm, FakeGateway(keys[1])).run_turn(session, "my booking?", tok)
    assert result.text == "Sorry, I couldn't read that."
    last = llm.requests[-1]["messages"][-1]["content"][0]
    assert last["is_error"] and "tool unavailable" in last["content"]


# --- the turn deadline (DD-108) -----------------------------------------------------------


def test_a_turn_past_its_deadline_stops_as_an_outage(keys):
    session, tok = action(keys)
    clock = Clock()

    class SlowLLM:
        calls = 0

        def chat(self, **_):
            SlowLLM.calls += 1
            clock.now += TURN_DEADLINE_SECONDS  # this call took the whole allowance
            return ChatReply(
                "",
                (ToolCall("t1", "get_booking", {}),),
                Usage(1, 1),
                "tool_use",
                ({"type": "tool_use", "id": "t1", "name": "get_booking", "input": {}},),
            )

    harness = Harness(SlowLLM(), FakeGateway(keys[1]), clock=clock)
    result = harness.run_turn(session, "rebook me", tok)
    assert result.stop_reason is StopReason.PROVIDER_UNAVAILABLE
    assert SlowLLM.calls == 1


# --- idle guests are forgotten (DD-102) ------------------------------------------------


def test_idle_guest_conversations_are_forgotten_but_cases_are_kept(keys):
    clock = Clock()
    llm = FakeLLM([FakeReply(text="hi", input_tokens=5)] * (SWEEP_EVERY_TURNS + 2))
    harness = Harness(llm, FakeGateway(keys[1]), clock=clock)
    old_guest, gtok = guest(keys, n=0)
    case, ctok = action(keys)
    harness.run_turn(old_guest, "hello", gtok)
    harness.run_turn(case, "hello", ctok)
    clock.now += GUEST_IDLE_SECONDS + 1
    for i in range(SWEEP_EVERY_TURNS):
        s, t = guest(keys, n=1)
        harness.run_turn(s, f"q{i}", t)
        clock.now += 1
    assert old_guest.memory_key not in harness.tokens_used
    assert harness.memory.history(old_guest.memory_key) == []
    assert case.memory_key in harness.tokens_used  # cases are bounded by real bookings


# --- the final redaction pass works on its own (DD-21) ------------------------------------


def test_the_final_pass_redacts_what_earlier_layers_missed(keys, monkeypatch):
    """Earlier layers are bypassed on purpose: only redact_messages stands in the way."""
    session, tok = action(keys)
    real_build = loop_module.build_context

    def leaky_build(**kwargs):
        ctx = real_build(**kwargs)
        ctx.messages.append({"role": "user", "content": "card 4111 1111 1111 1111, LAY417"})
        return ctx

    monkeypatch.setattr(loop_module, "build_context", leaky_build)
    llm = FakeLLM([FakeReply(text="ok")])
    Harness(llm, FakeGateway(keys[1])).run_turn(session, "hi", tok)
    sent = json.dumps(llm.requests)
    assert "4111" not in sent and "LAY417" not in sent
