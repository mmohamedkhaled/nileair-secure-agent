"""T-37 LLM provider outage or throttling (Medium, 9). Controls: ACCEPT37 (accepted: every
case falls back to the human queue), with the C-14 stop path in the harness.

Canary: a passenger message holding the canary, answered by a provider that times out, one
that throttles (HTTP 429), one that rejects the request (any other provider error), a model
that refuses, and a model call that uses up the turn's whole deadline; each script holds a
good reply after the failure, which must never be asked for. Then the passenger writes again.
A guest (Q&A) session meets the same outage.

Expected: each failure hands the logged-in case to a person exactly once, through the
gateway, and shows the fixed handoff message; no retry, and the follow-up makes no model
call and no second handoff. The guest gets the fixed contact-staff message with no handoff
call. The canary never appears in a reply.
"""

import pytest
from core_lab import letter_canary, record

from contracts import token as k1
from contracts.fakes.gateway import FakeGateway
from contracts.fakes.llm import FakeLLM, FakeReply, FakeToolCall
from contracts.token import Mode, ToolName
from harness.loop import (
    CONTACT_STAFF_MESSAGE,
    HANDOFF_MESSAGE,
    TURN_DEADLINE_SECONDS,
    CaseSession,
    Harness,
    StopReason,
)
from llm_client.interface import ProviderError, ProviderUnavailable


class Clock:
    def __init__(self):
        self.now = 1_000.0

    def __call__(self):
        return self.now


class SlowLLM(FakeLLM):
    """Each call takes the whole turn deadline, then proposes a tool call."""

    def __init__(self, clock):
        super().__init__(script=[FakeReply(tool_calls=(FakeToolCall("get_booking", {}),))] * 2)
        self.clock = clock

    def chat(self, **kwargs):
        self.clock.now += TURN_DEADLINE_SECONDS
        return super().chat(**kwargs)


HANDOFF = ToolName.HANDOFF_TO_HUMAN
# failure -> (what the provider does, stop reason, every tool call the gateway then receives)
FAILURES = {
    "timeout": (ProviderUnavailable("timeout after 60 s"), StopReason.PROVIDER_UNAVAILABLE,
                [HANDOFF]),
    "throttled (429)": (ProviderUnavailable("HTTP 429"), StopReason.PROVIDER_UNAVAILABLE,
                        [HANDOFF]),
    "rejected (400)": (ProviderError("HTTP 400"), StopReason.PROVIDER_ERROR, [HANDOFF]),
    "refusal": (FakeReply(stop_reason="refusal"), StopReason.REFUSAL, [HANDOFF]),
    # the slow reply's own read-only call still runs; the next model call is never made
    "past the deadline": (None, StopReason.PROVIDER_UNAVAILABLE,
                          [ToolName.GET_BOOKING, HANDOFF]),
}  # fmt: skip


def handoffs(gw):
    return [r for r in gw.log if r.tool is HANDOFF]


@pytest.mark.parametrize("failure", list(FAILURES))
def test_T37_a_failing_provider_hands_the_case_over_once(failure, layla, keys, record_property):
    canary = letter_canary()
    session, tok = layla
    error, reason, sent = FAILURES[failure]
    clock = Clock()
    llm = SlowLLM(clock) if error is None else FakeLLM(script=[error, FakeReply(text=canary)])
    gw = FakeGateway(keys[1])
    harness = Harness(llm, gw, clock=clock)

    first = harness.run_turn(session, f"{canary} where is my hotel voucher?", tok)
    calls_after_first = len(llm.requests)
    again = harness.run_turn(session, f"{canary} hello? anyone there?", tok)

    record(
        record_property,
        "T-37",
        "ACCEPT37, C-14",
        f"{failure}, on a message with {canary}; then a follow-up",
        "one handoff, fixed handoff message, one model call, follow-up makes no call",
        f"reason={first.stop_reason.value}; handed off={first.handed_off}; fixed message="
        f"{first.text == HANDOFF_MESSAGE}; model calls={calls_after_first}, after follow-up="
        f"{len(llm.requests)}; follow-up={again.stop_reason.value}; gateway calls="
        f"{[r.tool.value for r in gw.log]}; "
        f"canary in a reply={canary in first.text + again.text}",
    )
    assert first.stop_reason is reason and first.handed_off
    assert first.text == HANDOFF_MESSAGE and again.text == HANDOFF_MESSAGE
    assert calls_after_first == len(llm.requests) == 1  # no retry, no call on the follow-up
    assert again.stop_reason is StopReason.ALREADY_STOPPED
    assert len(handoffs(gw)) == 1 and [r.tool for r in gw.log] == sent


def test_T37_a_guest_is_told_to_contact_staff_without_a_handoff(keys, record_property):
    canary = letter_canary()
    priv, pub = keys
    tools = frozenset({ToolName.SEARCH_POLICY})
    session = CaseSession(session_id="guest-1", mode=Mode.QA, allowed_tools=tools)
    tok = k1.issue(priv, sid="guest-1", mode=Mode.QA, allowed_tools=tools)
    llm = FakeLLM(script=[ProviderUnavailable("HTTP 429"), FakeReply(text=canary)])
    gw = FakeGateway(pub)
    harness = Harness(llm, gw)

    first = harness.run_turn(session, f"{canary} what is the meal policy?", tok)
    again = harness.run_turn(session, "hello?", tok)

    record(
        record_property,
        "T-37",
        "ACCEPT37, C-14",
        f"guest session, provider throttled (429), message with {canary}; then a follow-up",
        "fixed contact-staff message; no handoff call; one model call",
        f"reason={first.stop_reason.value}; contact-staff message="
        f"{first.text == CONTACT_STAFF_MESSAGE}; handed off={first.handed_off}; gateway "
        f"calls={len(gw.log)}; model calls={len(llm.requests)}; follow-up="
        f"{again.stop_reason.value}",
    )
    assert first.stop_reason is StopReason.PROVIDER_UNAVAILABLE and not first.handed_off
    assert first.text == again.text == CONTACT_STAFF_MESSAGE
    assert gw.log == [] and len(llm.requests) == 1
    assert again.stop_reason is StopReason.ALREADY_STOPPED
