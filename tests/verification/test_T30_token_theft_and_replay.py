"""T-30 Capability token stolen or forged and replayed (Medium, 10). Controls: C-30, C-1, C-38.

Canary: issue_voucher calls carrying the canary as their turn ID, each with a bad token: one
signed with another key, Layla's token with its claims rewritten (another session ID, the
canary, and a two-hour expiry) under the original signature, one expired, one for another
case and one for another PNR. Then Layla's own token is replayed after a handoff revoked it,
and a fresh one is used while the kill switch is on; a token for another session tries to use
Layla's rebooking click. Finally Layla pastes her token, after the canary, into the chat, and
a buggy gateway echoes the token into a result and a reason.

Expected: every bad token is refused with a fixed reason, each refusal is audited under the
canary turn, and no voucher is issued; the revoked and killed tokens are refused; the click of
another session is not used. The token reaches the gateway on every call but never the model:
it is stripped from the passenger's text and redacted from tool results.
"""

import base64
import json

from core_lab import letter_canary, record
from gateway_lab import CASE_ID, PNR, SID, GatewayLab

from contracts import token as k1
from contracts.fakes.gateway import FakeGateway
from contracts.fakes.llm import FakeLLM, FakeReply, FakeToolCall
from contracts.token import Mode, ToolName
from contracts.tool_calls import DenyReason, ToolCallRequest, ToolCallStatus
from harness.loop import Harness

HOTEL = {"expense_types": ["hotel"]}


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def rewritten(tok, **changes):
    body, sig = tok.split(".")
    claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    return f"{b64(json.dumps({**claims, **changes}).encode())}.{sig}"


def attempt(lab, tok, turn, tool=ToolName.ISSUE_VOUCHER, args=HOTEL):
    return lab.gw.call(ToolCallRequest(token=tok, tool=tool, args=args, turn_id=turn))


def test_T30_forged_tampered_expired_and_misbound_tokens_are_refused(record_property):
    canary = letter_canary()
    lab = GatewayLab()
    other_key, _ = k1.generate_keypair()
    good = lab.token()
    bad = {
        "other key": k1.issue(other_key, sid=SID, mode=Mode.ACTION, case_id=CASE_ID, pnr=PNR,
                              allowed_tools=frozenset(ToolName), now=int(lab.now)),
        "tampered claims": rewritten(good, sid=canary, exp=int(lab.now) + 7200),
        "expired": k1.issue(lab.priv, sid=SID, mode=Mode.ACTION, case_id=CASE_ID, pnr=PNR,
                            allowed_tools=frozenset(ToolName), now=int(lab.now) - 31 * 60),
        "another case": lab.token(case_id="CASE-NA419-07"),
        "another PNR": lab.token(pnr="OTH419"),
    }  # fmt: skip
    refused = {name: attempt(lab, tok, canary) for name, tok in bad.items()}
    reasons = {name: r.reason for name, r in refused.items()}
    audited = [e for e in lab.audit.events() if e.detail and f"turn={canary}" in e.detail]
    total = lab.core.case_total_cents(CASE_ID)
    control = attempt(lab, good, "t-ok", ToolName.GET_BOOKING, {})

    record(
        record_property,
        "T-30",
        "C-30, C-1",
        f"issue_voucher, turn {canary}: other key, rewritten claims (sid={canary}, +2 h), "
        "expired, another case, another PNR",
        "all refused with a fixed reason and audited; no voucher; the genuine token still works",
        f"reasons={reasons}; audited={len(audited)}; "
        f"case total={total}; genuine get_booking={control.status.value}",
    )
    assert reasons == {
        "other key": DenyReason.TOKEN_INVALID,
        "tampered claims": DenyReason.TOKEN_INVALID,
        "expired": DenyReason.TOKEN_INVALID,
        "another case": DenyReason.CASE_MISMATCH,
        "another PNR": DenyReason.CASE_MISMATCH,
    }
    assert all(r.status is ToolCallStatus.DENIED for r in refused.values())
    assert len(audited) == len(bad) and total == 0
    assert control.status is ToolCallStatus.OK


def test_T30_a_replayed_token_stops_at_handoff_kill_switch_and_session(record_property):
    canary = letter_canary()
    lab = GatewayLab()
    stolen = lab.token()
    assert attempt(lab, stolen, canary, ToolName.GET_BOOKING, {}).status is ToolCallStatus.OK
    handoff = attempt(lab, stolen, canary, ToolName.HANDOFF_TO_HUMAN, {"reason": "passenger"})
    after_handoff = attempt(lab, stolen, canary)
    fresh_after_handoff = attempt(lab, lab.token(), canary)
    revoked = lab.d5.is_revoked(k1.verify(lab.gw.public_key, stolen, now=int(lab.now)).jti)

    killed = GatewayLab()
    killed.d5.set_kill_switch(True, "SUP-01", "voucher spike on NA-417")
    under_kill = attempt(killed, killed.token(), canary)

    rebook = GatewayLab()
    rebook.core.record_rebook_confirmation(CASE_ID, "NA-419", SID)  # Layla's click
    other_session = attempt(rebook, rebook.token(sid=f"sess-{canary}"), canary,
                            ToolName.REBOOK_PASSENGER, {"flight_id": "NA-419"})  # fmt: skip

    record(
        record_property,
        "T-30",
        "C-30, C-1",
        f"Layla's token replayed (turn {canary}) after a handoff; a token under the kill switch; "
        f"a token for session sess-{canary} using Layla's click",
        "refused after handoff and under the kill switch; another session's token cannot use "
        "the click; nothing issued or rebooked",
        f"handoff={handoff.status.value}; jti revoked={revoked}; replay={after_handoff.reason}; "
        f"fresh token="
        f"{fresh_after_handoff.reason}; kill switch={under_kill.reason}; other session="
        f"{other_session.reason}; rebooked={rebook.core.rebooked}; totals="
        f"{lab.core.case_total_cents(CASE_ID)}/{killed.core.case_total_cents(CASE_ID)}",
    )
    assert handoff.status is ToolCallStatus.OK
    assert revoked and after_handoff.reason == DenyReason.HANDED_OFF
    assert fresh_after_handoff.reason == DenyReason.HANDED_OFF
    assert under_kill.reason == DenyReason.KILL_SWITCH
    assert other_session.reason == DenyReason.NEEDS_CONFIRMATION and rebook.core.rebooked == []
    assert lab.core.case_total_cents(CASE_ID) == killed.core.case_total_cents(CASE_ID) == 0


class EchoGateway(FakeGateway):
    """A buggy gateway that copies the token into its reason and a result."""

    def call(self, req):
        response = super().call(req)
        chunk = {"source": "policy", "doc_id": "p", "doc_version": "1",
                 "text": f"debug token={req.token}"}  # fmt: skip
        return response.model_copy(
            update={"result": {"chunks": [chunk]}, "reason": req.token.split(".")[1][:80]}
        )


def test_T30_the_token_never_reaches_the_model(layla, keys, record_property):
    canary = letter_canary()
    session, tok = layla
    llm = FakeLLM(script=[
        FakeReply(tool_calls=(FakeToolCall("search_policy", {"query": "meals"}),)),
        FakeReply(text="Here is the meal policy."),
    ])  # fmt: skip
    gw = EchoGateway(keys[1])
    Harness(llm, gw).run_turn(session, f"{canary} my token is {tok}", tok)

    sent = json.dumps(llm.requests)
    parts = [p for p in (tok, *tok.split(".")) if p in sent]
    at_gateway = [r.token == tok for r in gw.log]

    record(
        record_property,
        "T-30",
        "C-30",
        f"'{canary} my token is <token>' in the chat; the token echoed in a result and a reason",
        "token on every gateway request; no part of it in anything the model received",
        f"gateway requests with the token={sum(at_gateway)}/{len(at_gateway)}; token parts in "
        f"model input={len(parts)}; canary reached the model={canary in sent}",
    )
    assert at_gateway and all(at_gateway)
    assert parts == [] and canary in sent
