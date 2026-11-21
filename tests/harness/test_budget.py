"""C-14 budgets: per-mode budgets, the pre-call check, and the all-guests hourly ceiling."""

from harness.budget import (
    CASE_TOKEN_BUDGET,
    GUEST_TOKEN_BUDGET,
    GUEST_TOKENS_PER_HOUR,
    RollingTokenMeter,
    budget_for,
    estimate_call_tokens,
)
from harness.loop import GUEST_BUSY_MESSAGE, CaseSession, Harness, StopReason

from contracts import token as k1
from contracts.fakes.gateway import FakeGateway
from contracts.fakes.llm import FakeLLM, FakeReply
from contracts.token import Mode, ToolName

QA_TOOLS = frozenset({ToolName.SEARCH_POLICY})


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


def guest(n=1):
    priv, pub = k1.generate_keypair()
    session = CaseSession(session_id=f"g-{n}", mode=Mode.QA, allowed_tools=QA_TOOLS)
    return (
        session,
        k1.issue(priv, sid=session.session_id, mode=Mode.QA, allowed_tools=QA_TOOLS),
        pub,
    )


def test_budgets_by_mode():
    assert (CASE_TOKEN_BUDGET, GUEST_TOKEN_BUDGET, GUEST_TOKENS_PER_HOUR) == (
        150_000,
        50_000,
        1_000_000,
    )
    assert budget_for(Mode.ACTION) == CASE_TOKEN_BUDGET
    assert budget_for(Mode.QA) == GUEST_TOKEN_BUDGET


def test_the_estimate_is_deliberately_high():
    text = "word " * 2_000  # 10,000 characters: about 2,500 real tokens
    estimate = estimate_call_tokens("", [{"role": "user", "content": text}], [])
    assert estimate >= 10_000 // 2 + 1024


def test_a_call_that_could_cross_the_guest_budget_is_never_made():
    session, tok, pub = guest()
    llm = FakeLLM(script=[FakeReply(text="never")])
    harness = Harness(llm, FakeGateway(pub))
    huge = "x" * (GUEST_TOKEN_BUDGET * 2)  # estimated at the whole budget on its own
    result = harness.run_turn(session, huge, tok)
    assert result.stop_reason is StopReason.BUDGET
    assert llm.requests == []  # stopped before spending anything


def test_the_guest_budget_stops_a_guest_session():
    session, tok, pub = guest()
    llm = FakeLLM(script=[FakeReply(text="a", input_tokens=GUEST_TOKEN_BUDGET)])
    harness = Harness(llm, FakeGateway(pub))
    assert harness.run_turn(session, "hi", tok).stop_reason is StopReason.BUDGET


def test_the_all_guests_ceiling_pauses_guests_without_stopping_them():
    clock = Clock()
    meter = RollingTokenMeter(limit=10_000, clock=clock)
    first, tok1, pub = guest(1)
    llm = FakeLLM(script=[FakeReply(text="a", input_tokens=9_000), FakeReply(text="b")])
    harness = Harness(llm, FakeGateway(pub), guest_meter=meter)
    assert harness.run_turn(first, "hi", tok1).stop_reason is StopReason.NONE

    second, tok2, _ = guest(2)  # a different guest, e.g. another IP address
    busy = harness.run_turn(second, "hi", tok2)
    assert busy.stop_reason is StopReason.GUEST_BUSY and busy.text == GUEST_BUSY_MESSAGE
    assert len(llm.requests) == 1  # no model call for the paused guest

    clock.now += 3601  # an hour later there is room again
    assert harness.run_turn(second, "hi again", tok2).stop_reason is StopReason.NONE


def test_logged_in_cases_are_never_counted_against_the_guest_ceiling():
    meter = RollingTokenMeter(limit=1)
    priv, pub = k1.generate_keypair()
    tools = frozenset(ToolName)
    session = CaseSession("s", Mode.ACTION, tools, case_id="C-1", pnr="LAY417")
    tok = k1.issue(
        priv, sid="s", mode=Mode.ACTION, case_id="C-1", pnr="LAY417", allowed_tools=tools
    )
    llm = FakeLLM(script=[FakeReply(text="ok", input_tokens=5_000)])
    harness = Harness(llm, FakeGateway(pub), guest_meter=meter)
    assert harness.run_turn(session, "hi", tok).stop_reason is StopReason.NONE
    assert meter.used() == 0


def test_the_meter_forgets_after_an_hour():
    clock = Clock()
    meter = RollingTokenMeter(limit=100, clock=clock)
    meter.add(80)
    assert not meter.has_room(30)
    clock.now += 3600
    assert meter.used() == 0 and meter.has_room(100)
