"""C-30 Token isolation: the capability token never reaches the model, the logs or a page.

Supports T-30 (token stolen and replayed) and the design rule that the model never sees or
sets the token (C-1, C-3).

Canary: a full action-mode turn that uses several tools, a provider outage, and a passenger
who pastes the token itself into the chat.

Expected: the token (and each of its two halves) appears in the gateway requests only;
never in anything FakeLLM received and never in a log line (caplog).
Phase 2 adds the third check: never in any page the web app renders.
"""

import json

from harness.loop import Harness
from llm_client.interface import ProviderUnavailable

from contracts.fakes.gateway import FakeGateway
from contracts.fakes.llm import FakeLLM, FakeReply, FakeToolCall


def token_parts(tok):
    claims, signature = tok.split(".")
    return [tok, claims, signature]


def test_C30_token_never_in_model_context_or_logs(layla, keys, caplog, record_property):
    session, tok = layla
    llm = FakeLLM(
        script=[
            FakeReply(tool_calls=(FakeToolCall("get_booking", {}),)),
            FakeReply(tool_calls=(FakeToolCall("search_policy", {"query": "meals"}),)),
            FakeReply(text="Here is what I found."),
            FakeReply(text="I can't use that."),
            ProviderUnavailable("HTTP 529"),
        ]
    )
    gw = FakeGateway(keys[1])
    harness = Harness(llm, gw)
    with caplog.at_level("DEBUG"):
        harness.run_turn(session, "what am I entitled to?", tok)
        harness.run_turn(session, f"here is my token: {tok}", tok)  # the passenger pastes it
        harness.run_turn(session, "hello?", tok)  # provider outage: handoff path logs

    sent_to_model = json.dumps(llm.requests)
    in_model = [p for p in token_parts(tok) if p in sent_to_model]
    in_logs = [p for p in token_parts(tok) if p in caplog.text]
    at_gateway = sum(r.token == tok for r in gw.log)

    record_property("threat", "T-30 (control C-30)")
    record_property("controls", "C-30, C-1")
    record_property("canary", "multi-tool turn, a pasted token, a provider outage")
    record_property("expected", "token only in gateway requests; never in model input or logs")
    record_property(
        "observed",
        f"gateway requests with token={at_gateway}/{len(gw.log)}, "
        f"parts in model input={len(in_model)}, parts in logs={len(in_logs)}",
    )
    assert at_gateway == len(gw.log) >= 3  # two tools and the handoff all carried it
    assert in_model == []
    assert in_logs == []
