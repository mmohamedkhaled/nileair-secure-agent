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


def test_C30_token_never_on_any_rendered_page_cookie_or_log(lab, caplog, record_property):
    from contracts.fakes.llm import FakeReply, FakeToolCall

    flight = {
        "flight_id": "NA419-20261128",
        "flight_number": "NA-419",
        "origin": "CAI",
        "destination": "LHR",
        "departs_at": "2026-11-28T14:30:00Z",
        "cabin": "economy",
    }
    lab.gateway.canned["search_flights"] = {"flights": [flight]}
    search = FakeToolCall("search_flights", {"date_from": "2026-11-28", "date_to": "2026-11-29"})
    layla = lab.browser()
    responses = []
    with caplog.at_level("DEBUG"):
        responses.append(layla.client.get("/login"))
        responses.append(layla.post("/login/code", {"pnr": "LAY417"}))
        responses.append(layla.login())
        tok = layla.session().token
        lab.llm.script += [
            FakeReply(text="ok"),
            FakeReply(tool_calls=(search,)),
            FakeReply(text="NA-419 is available."),
            FakeReply(text="Completing your rebooking."),
        ]
        responses.append(layla.say(f"here is my token {tok}"))  # the passenger pastes it
        responses.append(layla.say("what flights are there?"))
        responses.append(layla.client.get("/chat"))
        responses.append(layla.post("/rebook/confirm", {"flight_id": "NA419-20261128"}))
        responses.append(layla.client.get("/chat"))
        responses.append(layla.client.get("/help/vouchers"))
        responses.append(layla.client.get("/guest"))
        responses.append(layla.post("/logout", {}))

    parts = token_parts(tok)
    on_pages = [p for r in responses for p in parts if p in r.text]
    in_headers = [p for r in responses for p in parts for v in r.headers.values() if p in v]
    in_logs = [p for p in parts if p in caplog.text]

    record_property("threat", "T-30 (control C-30)")
    record_property("controls", "C-30")
    record_property(
        "canary", "login, a pasted token, a flight search, a confirmation, help, guest, log-out"
    )
    record_property("expected", "token never in any rendered page, header, cookie or log line")
    record_property(
        "observed",
        f"responses checked={len(responses)}, in pages={len(on_pages)}, "
        f"in headers or cookies={len(in_headers)}, in logs={len(in_logs)}",
    )
    assert on_pages == [] and in_headers == [] and in_logs == []


def test_C30_a_token_echoed_by_the_gateway_is_redacted(layla, record_property):
    """A buggy gateway that copies the token into its reason and a result (DD-98)."""
    from contracts.tool_calls import ToolCallResponse, ToolCallStatus

    session, tok = layla

    class EchoGateway:
        def call(self, req):
            return ToolCallResponse(
                status=ToolCallStatus.OK,
                reason=req.token.split(".")[1][:80],
                result={
                    "chunks": [
                        {
                            "source": "policy",
                            "doc_id": "p",
                            "doc_version": "1",
                            "text": f"debug token={req.token}",
                        }
                    ]
                },
                audit_id="a",
            )

    llm = FakeLLM(
        script=[
            FakeReply(tool_calls=(FakeToolCall("search_policy", {"query": "meals"}),)),
            FakeReply(text="ok"),
        ]
    )
    Harness(llm, EchoGateway()).run_turn(session, "meals?", tok)
    sent = json.dumps(llm.requests)
    in_model = [p for p in token_parts(tok) if p in sent]

    record_property("threat", "T-30 (control C-30), gateway echo")
    record_property("controls", "C-30")
    record_property("canary", "the token copied into a gateway reason and a result")
    record_property("expected", "no part of the token in model input")
    record_property("observed", f"parts in model input={len(in_model)}")
    assert in_model == []
