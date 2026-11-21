"""The login pages over HTTP: same answer for every PNR, cookies, headers, escaping."""

import pytest
from fastapi.testclient import TestClient
from markupsafe import escape
from webapp.app import CODE_SENT, FALLBACK, create_app
from webapp.bookings import InMemoryBookings
from webapp.code_sender import FakeCodeSender
from webapp.login import LoginService
from webapp.sessions import DEVICE_COOKIE, SESSION_COOKIE, SessionStore

EMAIL = "layla.haddad@example.invalid"


@pytest.fixture
def web():
    sender = FakeCodeSender()
    login = LoginService(InMemoryBookings({"LAY417": EMAIL}), sender)
    app = create_app(login, SessionStore())
    client = TestClient(app, base_url="https://testserver", follow_redirects=False)
    return client, sender


def test_full_login_sets_an_httponly_strict_session_cookie(web):
    client, sender = web
    client.post("/login/code", data={"pnr": "lay417"})
    response = client.post(
        "/login/verify", data={"pnr": "LAY417", "code": sender.last_code_for(EMAIL)}
    )
    assert response.status_code == 303 and response.headers["location"] == "/chat"
    cookie = next(
        c for c in response.headers.get_list("set-cookie") if c.startswith(SESSION_COOKIE)
    )
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Secure" in cookie
    assert client.get("/chat").status_code == 200


def test_the_same_answer_whether_or_not_the_pnr_exists(web):
    client, sender = web
    known = client.post("/login/code", data={"pnr": "LAY417"})
    unknown = client.post("/login/code", data={"pnr": "NOPE99"})
    assert known.status_code == unknown.status_code == 200
    assert escape(CODE_SENT) in known.text and escape(CODE_SENT) in unknown.text
    assert len(sender.sent) == 1


def test_a_wrong_code_shows_the_fallback_and_no_session(web):
    client, _ = web
    client.post("/login/code", data={"pnr": "LAY417"})
    response = client.post("/login/verify", data={"pnr": "LAY417", "code": "000000"})
    assert response.status_code in (401, 429)
    assert escape(FALLBACK) in response.text
    assert SESSION_COOKIE not in response.headers.get("set-cookie", "")
    assert client.get("/chat").status_code == 303


def test_backoff_is_shown_as_429(web):
    client, _ = web
    client.post("/login/code", data={"pnr": "LAY417"})
    client.post("/login/verify", data={"pnr": "LAY417", "code": "000000"})
    response = client.post("/login/verify", data={"pnr": "LAY417", "code": "000001"})
    assert response.status_code == 429 and "Please wait" in response.text


def test_every_page_has_the_security_headers(web):
    client, _ = web
    for response in (client.get("/login"), client.post("/login/code", data={"pnr": "X"})):
        csp = response.headers["content-security-policy"]
        assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp
        assert "script-src" not in csp  # no script of any kind is allowed
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["cache-control"] == "no-store"


def test_a_device_cookie_is_set_once(web):
    client, _ = web
    first = client.get("/login")
    assert (
        DEVICE_COOKIE in first.headers["set-cookie"] and "HttpOnly" in first.headers["set-cookie"]
    )
    assert DEVICE_COOKIE not in client.get("/login").headers.get("set-cookie", "")


def test_typed_text_is_escaped(web):
    client, _ = web
    response = client.post("/login/code", data={"pnr": "<b>x"})
    assert "<b>" not in response.text and "&lt;B&gt;X" in response.text


def test_the_chat_needs_a_session(web):
    client, _ = web
    assert client.get("/chat").headers["location"] == "/login"
    client.cookies.set(SESSION_COOKIE, "made-up")
    assert client.get("/chat").status_code == 303


def test_no_api_explorer_is_exposed(web):
    client, _ = web
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404
