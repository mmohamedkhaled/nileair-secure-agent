"""Request handling fixes from the security review (DD-99, DD-102, DD-104, DD-100).

All data synthetic.
"""

from fastapi.testclient import TestClient

from webapp.app import MAX_BODY_BYTES, SECURITY_HEADERS
from webapp.sessions import DEVICE_COOKIE


def test_a_post_without_a_device_cookie_is_refused_before_its_body_is_read(web):
    """DD-99: a cross-site or scripted POST never gets its body buffered."""
    web.client.cookies.clear()
    response = web.client.post(
        "/login/code",
        content=b"pnr=LAY417&" + b"x" * (MAX_BODY_BYTES * 4),
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 403
    assert web.sender.sent == []


def test_a_body_over_the_limit_is_refused_unread(web):
    token = web.csrf_token()
    body = f"csrf_token={token}&message=" + "a" * MAX_BODY_BYTES
    response = web.client.post(
        "/chat",
        content=body.encode(),
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 413
    for name, value in SECURITY_HEADERS.items():
        assert response.headers[name] == value


def test_a_post_with_too_many_fields_is_refused(web):
    token = web.csrf_token()
    body = f"csrf_token={token}&" + "&".join(f"f{i}=1" for i in range(50))
    response = web.client.post(
        "/login/code",
        content=body.encode(),
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 403 and web.sender.sent == []


def test_a_device_id_we_didnt_issue_is_replaced(web):
    """DD-102: device IDs have one shape; a long or odd value is a new browser."""
    web.client.cookies.set(DEVICE_COOKIE, "D" * 3000)
    response = web.client.get("/login")
    issued = response.cookies.get(DEVICE_COOKIE)
    assert issued and issued != "D" * 3000 and len(issued) == 43


def test_an_unexpected_error_gives_a_plain_500_with_every_header(web):
    """DD-104: even a crash keeps the CSP and the framing refusal."""

    class Broken:
        def lookup(self, pnr):
            raise RuntimeError("K3 is down")

    web.login_service.bookings = Broken()
    token = web.csrf_token()  # sets the device cookie the new client must carry
    client = TestClient(
        web.client.app,
        base_url="https://testserver",
        raise_server_exceptions=False,
        cookies=web.client.cookies,
    )
    response = client.post("/login/code", data={"pnr": "LAY417", "csrf_token": token})
    assert response.status_code == 500
    for name, value in SECURITY_HEADERS.items():
        assert response.headers[name] == value
    assert "K3 is down" not in response.text


def test_sessions_expire_and_expired_ones_are_swept():
    """DD-56 (expiry was untested) and DD-102 (expired sessions don't pile up)."""
    from contracts.token import Mode
    from webapp.sessions import SESSION_TTL_SECONDS, SessionStore

    class Clock:
        now = 1_800_000_000.0

        def __call__(self):
            return self.now

    clock = Clock()
    store = SessionStore(clock)
    first = store.create(mode=Mode.QA, guest=True, mint=lambda sid: "tok")
    clock.now += SESSION_TTL_SECONDS
    assert store.get(first.session_id) is None  # expired: refused
    for _ in range(300):
        store.create(mode=Mode.QA, guest=True, mint=lambda sid: "tok")
    clock.now += SESSION_TTL_SECONDS
    for _ in range(256):
        store.create(mode=Mode.QA, guest=True, mint=lambda sid: "tok")
    assert len(store._sessions) <= 256  # the 300 expired ones were swept
