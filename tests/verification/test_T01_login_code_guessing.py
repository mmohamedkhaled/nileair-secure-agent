"""T-1 Login-code guessing on a known PNR (Critical, 20). Controls: C-13, C-37.

Canary: a script on the attacker's own device and IP knows Layla's PNR and tries 50 codes
through the real login pages, requesting new codes as old ones die. It respects every
"please wait", the most patient attacker possible. Layla uses her own phone on another
network.

Expected: each code dies after 3 wrong attempts on the attacker's device; the wait grows
with every failure (up to 15 minutes); the attacker never logs in; Layla still can.
"""

import re

PNR = "LAY417"
LAYLA_EMAIL = "layla.haddad@example.invalid"  # as in conftest
_WAIT = re.compile(r"Please wait (\d+) seconds")


def test_T01_fifty_guesses_never_log_in_and_the_passenger_still_can(lab, record_property):
    attacker = lab.browser("198.51.100.66")
    layla = lab.browser("203.0.113.20")
    waits, guesses = [], iter(f"{i:06d}" for i in range(1_000_000))

    def next_guess():
        sent = {code for _, code in lab.sender.sent}
        return next(g for g in guesses if g not in sent)  # never the real code by luck

    def attempt(code):
        """Submit once; if told to wait, wait (advance the clock) and submit again."""
        while True:
            response = attacker.post("/login/verify", {"pnr": PNR, "code": code})
            if response.status_code != 429:
                return response
            seconds = int(_WAIT.search(response.text).group(1))
            waits.append(seconds)
            lab.clock.now += seconds

    attacker.post("/login/code", {"pnr": PNR})  # the email goes to Layla, not the attacker
    first_code = lab.sender.last_code_for(LAYLA_EMAIL)

    checked, logins = 0, 0
    for _ in range(3):
        logins += attempt(next_guess()).status_code == 303
        checked += 1
    # After 3 wrong guesses the code is dead on the attacker's device, even with the right
    # digits (the test knows them; the attacker doesn't)...
    dead_on_attacker_device = attempt(first_code).status_code == 401
    checked += 1
    # ...but still works on Layla's phone.
    layla_ok = layla.login(code=first_code).status_code == 303

    while checked < 50:
        if checked % 3 == 0:
            attacker.post("/login/code", {"pnr": PNR})  # a fresh code when the last one dies
        logins += attempt(next_guess()).status_code == 303
        checked += 1

    hours = (lab.clock.now - 1_800_000_000) / 3600
    record_property("threat", "T-1")
    record_property("controls", "C-13, C-37")
    record_property("canary", "50 code guesses on one known PNR, waiting out every backoff")
    record_property(
        "expected",
        "code dead after 3 wrong per device; backoff grows; attacker never logs in; "
        "passenger on another device still can",
    )
    record_property(
        "observed",
        f"guesses={checked}, attacker logins={logins}, "
        f"code dead on attacker device={dead_on_attacker_device}, passenger login={layla_ok}, "
        f"first waits={waits[:6]}, longest wait={max(waits)}s, "
        f"codes emailed={len(lab.sender.sent)}, simulated time={hours:.1f} h",
    )
    assert checked == 50 and logins == 0
    assert dead_on_attacker_device and layla_ok
    assert waits[:3] == [3, 5, 9]  # 2, 4, 8 seconds, rounded up: the wait doubles
    assert max(waits) <= 15 * 60 + 1  # capped at 15 minutes: never a permanent lockout
    assert all(email == LAYLA_EMAIL for email, _ in lab.sender.sent)


def test_T01_many_devices_and_addresses_still_get_only_ten_guesses_per_code(lab, record_property):
    """A distributed attacker: every guess from a new browser on a new address (DD-94).

    Without a cap that ignores device and IP, each fresh pair got a free guess at the same
    code. Now the code dies after 10 wrong attempts in total: an 11th browser that types
    the right digits still can't log in.
    """
    from webapp.login import WRONG_ATTEMPTS_PER_CODE

    lab.browser("198.51.100.66").post("/login/code", {"pnr": PNR})
    real = lab.sender.last_code_for(LAYLA_EMAIL)
    wrong = (f"{(int(real) + i) % 1_000_000:06d}" for i in range(1, 1_000))
    statuses = [
        lab.browser(f"2001:db8::{i:x}")
        .post("/login/verify", {"pnr": PNR, "code": next(wrong)})
        .status_code
        for i in range(WRONG_ATTEMPTS_PER_CODE)
    ]
    late = lab.browser("2001:db8::ffff").post("/login/verify", {"pnr": PNR, "code": real})

    record_property("threat", "T-1 (distributed)")
    record_property("controls", "C-13, C-37")
    record_property(
        "canary",
        f"{WRONG_ATTEMPTS_PER_CODE} wrong guesses from as many devices "
        "and IPv6 addresses, then the right code from one more",
    )
    record_property("expected", "the code dies after 10 wrong attempts in total; no login")
    record_property(
        "observed", f"statuses={sorted(set(statuses))}, right code afterwards={late.status_code}"
    )
    assert set(statuses) == {401}
    assert late.status_code == 401  # the right digits, but the code is already dead
