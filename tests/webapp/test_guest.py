"""Guest sessions (C-14): the self-hosted challenge, its single use, and per-IP limits."""

import pytest

from contracts import token as k1
from contracts.token import Mode, ToolName
from webapp.app import GUEST_PAGE_CSP
from webapp.guest import (
    GUEST_SESSIONS_PER_IP_PER_DAY,
    GUEST_SESSIONS_PER_IP_PER_HOUR,
    GuestGate,
    leading_zero_bits,
    solution_hash,
)
from webapp.sessions import SESSION_COOKIE


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


def solve(challenge):
    """What pow.js does in the browser."""
    bits = int(challenge.split(".")[2])
    counter = 0
    while leading_zero_bits(solution_hash(challenge, str(counter))) < bits:
        counter += 1
    return str(counter)


def challenge_from(page):
    return page.text.split('name="challenge" value="')[1].split('"')[0]


def post_solved(web):
    challenge = challenge_from(web.client.get("/guest"))
    return web.post("/guest", {"challenge": challenge, "counter": solve(challenge)})


def test_a_solved_challenge_starts_a_q_and_a_guest_session(web):
    response = post_solved(web)
    assert response.status_code == 303 and response.headers["location"] == "/chat"
    session = web.sessions.get(web.client.cookies.get(SESSION_COOKIE))
    claims = k1.verify(web.public_key, session.token)
    assert session.guest and session.mode is Mode.QA
    assert claims.allowed_tools == frozenset({ToolName.SEARCH_POLICY})


def test_a_challenge_works_only_once(web):
    challenge = challenge_from(web.client.get("/guest"))
    data = {"challenge": challenge, "counter": solve(challenge)}
    assert web.post("/guest", data).status_code == 303
    assert web.post("/guest", data).status_code == 400


def test_an_unsolved_or_forged_challenge_is_refused(web):
    challenge = challenge_from(web.client.get("/guest"))
    nonce, expires, _, sig = challenge.split(".")
    easier = f"{nonce}.{expires}.0.{sig}"  # lower the difficulty: the signature no longer fits
    for data in (
        {"challenge": challenge, "counter": "not-a-number"},
        {"challenge": easier, "counter": "0"},
        {"challenge": "made.up.challenge.value", "counter": "1"},
    ):
        assert web.post("/guest", data).status_code == 400
    assert SESSION_COOKIE not in web.client.cookies


def test_challenges_expire_after_five_minutes():
    clock = Clock()
    gate = GuestGate(clock=clock, bits=4)
    challenge = gate.new_challenge()
    counter = solve(challenge)
    clock.now += 5 * 60
    assert gate.check_solution(challenge, counter) is False


def test_a_wrong_answer_is_refused():
    gate = GuestGate(bits=12)
    challenge = gate.new_challenge()
    right = int(solve(challenge))
    wrong = next(
        c for c in range(right) if leading_zero_bits(solution_hash(challenge, str(c))) < 12
    )
    assert gate.check_solution(challenge, str(wrong)) is False


def test_five_guest_sessions_per_ip_per_hour_and_twenty_per_day():
    clock = Clock()
    gate = GuestGate(clock=clock)
    assert [gate.allow_new_session("ip") for _ in range(6)] == [True] * 5 + [False]
    assert gate.allow_new_session("other-ip")  # another address is unaffected
    allowed = 5
    for _ in range(10):  # hour after hour
        clock.now += 3600
        allowed += sum(gate.allow_new_session("ip") for _ in range(5))
    assert allowed == GUEST_SESSIONS_PER_IP_PER_DAY == 20
    assert GUEST_SESSIONS_PER_IP_PER_HOUR == 5
    clock.now += 24 * 3600
    assert gate.allow_new_session("ip")


def test_the_per_ip_limit_is_shown_with_a_login_suggestion(web):
    for _ in range(GUEST_SESSIONS_PER_IP_PER_HOUR):
        assert post_solved(web).status_code == 303
    response = post_solved(web)
    assert response.status_code == 429 and "booking reference" in response.text


def test_only_the_guest_page_may_run_script_and_only_our_own(web):
    guest_csp = web.client.get("/guest").headers["content-security-policy"]
    assert guest_csp == GUEST_PAGE_CSP and "script-src 'self'" in guest_csp
    assert "unsafe-inline" not in guest_csp and "unsafe-eval" not in guest_csp
    for path in ("/login", "/static/pow.js"):
        assert "script-src" not in web.client.get(path).headers["content-security-policy"]


def test_the_script_is_served_as_javascript(web):
    response = web.client.get("/static/pow.js")
    assert response.headers["content-type"].startswith("text/javascript")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "crypto.subtle.digest" in response.text


@pytest.mark.parametrize(("digest", "bits"), [(b"\x00\x00\xff", 16), (b"\x0f", 4), (b"\x80", 0)])
def test_leading_zero_bits(digest, bits):
    assert leading_zero_bits(digest) == bits


def test_used_challenges_are_pruned_in_expiry_order():
    """DD-102: the used-nonce set only ever holds challenges that are still alive."""
    clock = Clock()
    gate = GuestGate(clock=clock, bits=1)
    for _ in range(50):
        challenge = gate.new_challenge()
        assert gate.check_solution(challenge, solve(challenge))
    assert len(gate._used) == 50
    clock.now += 5 * 60 + 1
    challenge = gate.new_challenge()
    assert gate.check_solution(challenge, solve(challenge))
    assert len(gate._used) == 1


def test_a_solution_still_works_only_once_after_pruning():
    clock = Clock()
    gate = GuestGate(clock=clock, bits=1)
    challenge = gate.new_challenge()
    counter = solve(challenge)
    assert gate.check_solution(challenge, counter)
    clock.now += 60
    assert not gate.check_solution(challenge, counter)


def test_the_stylesheet_and_images_are_served_and_nothing_else_under_static(web):
    assert web.client.get("/static/style.css").headers["content-type"].startswith("text/css")
    for name in ("plane", "skyline"):
        response = web.client.get(f"/static/{name}.svg")
        assert response.status_code == 200 and response.headers["content-type"] == "image/svg+xml"
        assert "<script" not in response.text
    for name in ("secret", "..%2Fapp", "style"):
        assert web.client.get(f"/static/{name}.svg").status_code == 404
