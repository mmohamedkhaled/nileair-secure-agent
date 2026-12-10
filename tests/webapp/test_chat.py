"""The chat page: sanitized replies, anti-forgery tokens, turn limits, isolation, log-out."""

from fastapi.testclient import TestClient

from contracts.fakes.llm import FakeReply
from webapp.sessions import DEVICE_COOKIE, SESSION_COOKIE

EVIL = "https://evil.example.invalid/c?pnr=LAY417"


def session_of(web):
    return web.sessions.get(web.client.cookies.get(SESSION_COOKIE))


def test_a_logged_in_turn_shows_the_sanitized_reply(web):
    web.login()
    web.llm.script.append(
        FakeReply(
            text=f"NA-419 is available. ![s]({EVIL}) Read [the policy](/help/disruption-policy)."
        )
    )
    assert web.say("what are my options?").status_code == 303
    page = web.client.get("/chat").text
    assert "what are my options?" in page
    assert "NA-419 is available." in page
    assert "evil.example" not in page and "<img" not in page
    assert '<a href="/help/disruption-policy">the policy</a>' in page


def test_passenger_text_is_escaped(web):
    web.login()
    web.llm.script.append(FakeReply(text="ok"))
    web.say("<script>alert(1)</script>")
    page = web.client.get("/chat").text
    assert "<script>alert(1)" not in page and "&lt;script&gt;" in page


def test_the_token_never_appears_on_the_chat_page(web):
    web.login()
    token = session_of(web).token
    web.llm.script.append(FakeReply(text="ok"))
    web.say(f"my token is {token}")
    page = web.client.get("/chat").text
    for part in (token, *token.split(".")):
        assert part not in page


def test_a_post_without_a_valid_token_is_refused_before_the_model(web):
    web.login()
    for data in ({"message": "hi"}, {"message": "hi", "csrf_token": "0" * 64}):
        response = web.post("/chat", data, with_csrf=False)
        assert response.status_code == 403
    assert web.llm.requests == []


def test_a_cross_site_post_with_the_session_cookie_but_no_device_cookie_is_refused(web):
    web.login()
    token = web.csrf_token()
    attacker = TestClient(web.client.app, base_url="https://testserver", follow_redirects=False)
    attacker.cookies.set(SESSION_COOKIE, web.client.cookies.get(SESSION_COOKIE))
    response = attacker.post("/chat", data={"message": "hi", "csrf_token": token})
    assert response.status_code == 403
    assert web.llm.requests == []


def test_login_forms_are_protected_too(web):
    web.post("/login/code", {"pnr": "LAY417"})
    code = web.sender.last_code_for("layla.haddad@example.invalid")
    forged = web.post("/login/verify", {"pnr": "LAY417", "code": code}, with_csrf=False)
    assert forged.status_code == 403 and SESSION_COOKIE not in forged.headers.get("set-cookie", "")


def test_a_device_token_does_not_work_for_another_device(web):
    token = web.csrf_token()
    other = TestClient(web.client.app, base_url="https://testserver", follow_redirects=False)
    other.get("/login")  # gets its own device cookie
    assert other.cookies.get(DEVICE_COOKIE) != web.client.cookies.get(DEVICE_COOKIE)
    response = other.post("/login/code", data={"pnr": "LAY417", "csrf_token": token})
    assert response.status_code == 403


def test_turn_limits_apply_before_the_model(web):
    web.login()
    too_long = web.say("x" * 1_001)
    assert too_long.status_code == 429 and "too long" in too_long.text
    web.llm.script.append(FakeReply(text="ok"))
    web.say("hello")
    too_fast = web.post("/chat", {"message": "again"})  # no clock advance
    assert too_fast.status_code == 429
    assert len(web.llm.requests) == 1


def test_get_on_post_only_pages_is_405(web):
    for path in ("/logout", "/login/verify", "/login/code"):
        assert web.client.get(path).status_code == 405


def test_log_out_ends_the_session_on_the_server(web):
    web.login()
    old_cookie = web.client.cookies.get(SESSION_COOKIE)
    assert web.post("/logout", {}).headers["location"] == "/login"
    assert web.sessions.get(old_cookie) is None
    web.client.cookies.set(SESSION_COOKIE, old_cookie)  # replaying the old cookie fails
    assert web.client.get("/chat").status_code == 303


def test_one_passenger_never_sees_another_conversation(web):
    web.login()
    web.llm.script.append(FakeReply(text="Your rebooking is pending."))
    web.say("Layla's private question CANARY-77")

    guest = TestClient(web.client.app, base_url="https://testserver", follow_redirects=False)
    from webapp.guest import leading_zero_bits, solution_hash

    page = guest.get("/guest").text
    challenge = page.split('name="challenge" value="')[1].split('"')[0]
    token = page.split('name="csrf_token" value="')[1].split('"')[0]
    counter = next(
        str(c) for c in range(10**6) if leading_zero_bits(solution_hash(challenge, str(c))) >= 8
    )
    guest.post("/guest", data={"challenge": challenge, "counter": counter, "csrf_token": token})
    guest_page = guest.get("/chat").text
    assert "CANARY-77" not in guest_page and "rebooking is pending" not in guest_page


def test_a_stopped_case_shows_the_fixed_message(web):
    web.login()
    web.llm.script.append(FakeReply(text="hi", input_tokens=150_000))  # budget used up
    web.say("first")
    response = web.say("second")
    assert response.status_code == 200 and "customer-service" in response.text
    assert len(web.llm.requests) == 1


def test_help_pages_exist_and_unknown_ones_do_not(web):
    for slug in ("disruption-policy", "vouchers", "contact"):
        assert web.client.get(f"/help/{slug}").status_code == 200
    assert web.client.get("/help/rebook").status_code == 404


def test_the_chat_page_may_run_only_our_own_script(web):
    from webapp.app import CHAT_PAGE_CSP

    web.login()
    response = web.client.get("/chat")
    csp = response.headers["content-security-policy"]
    assert csp == CHAT_PAGE_CSP and "script-src 'self'" in csp and "connect-src 'self'" in csp
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp and "default-src 'none'" in csp
    assert 'src="/static/chat.js"' in response.text
    inline = [t for t in response.text.split("<script")[1:] if 'src="' not in t.split(">")[0]]
    assert not inline, "no inline script on the chat page"


def test_the_chat_script_is_served_and_builds_text_safely(web):
    response = web.client.get("/static/chat.js")
    assert response.headers["content-type"].startswith("text/javascript")
    for banned in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
    ):
        assert banned not in response.text
