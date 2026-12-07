"""T-36 Lockout and code flooding against a known PNR (High, 12). Control: C-37.

Canary: from one device and IP, an attacker sends 20 code requests and 20 failed logins for
Layla's PNR within a few minutes, without waiting. Layla then logs in from her own phone on
another network.

Expected: at most 5 code emails per PNR per hour; no hard lockout; Layla's login from
another device works; the attacker is shown the customer-service fallback.

Residual (M1, DD-49): an attacker can slow one passenger's login. Once the hour's 5 emails
are used, a passenger whose last code has expired waits for the hour to roll over or
uses the staff route.
"""

from markupsafe import escape

from webapp.app import FALLBACK

PNR = "LAY417"
LAYLA_EMAIL = "layla.haddad@example.invalid"  # as in conftest


def test_T36_flooding_neither_locks_out_nor_floods_the_passenger(lab, record_property):
    attacker = lab.browser("198.51.100.66")
    layla = lab.browser("203.0.113.20")

    for _ in range(20):
        attacker.post("/login/code", {"pnr": PNR})
        lab.clock.now += 1
    emails = len(lab.sender.sent)

    statuses = []
    for i in range(20):
        response = attacker.post("/login/verify", {"pnr": PNR, "code": f"{i:06d}"})
        statuses.append(response.status_code)
        lab.clock.now += 1
    fallback_shown = str(escape(FALLBACK)) in response.text

    latest = lab.sender.last_code_for(LAYLA_EMAIL)  # in Layla's inbox, never the attacker's
    layla_login = layla.login(code=latest).status_code

    lab.clock.now += 3600  # an hour later the PNR accepts code requests again: no lockout
    layla_again = lab.browser("203.0.113.21")
    layla_again.post("/login/code", {"pnr": PNR})
    emails_after_hour = len(lab.sender.sent)

    record_property("threat", "T-36")
    record_property("controls", "C-37")
    record_property("canary", "20 code requests and 20 failed logins on one PNR in minutes")
    record_property(
        "expected",
        "at most 5 code emails per hour; no hard lockout; passenger on another device logs "
        "in; customer-service fallback shown",
    )
    record_property(
        "observed",
        f"code emails={emails}/20 requested, failed-login statuses={sorted(set(statuses))}, "
        f"passenger login status={layla_login}, fallback shown={fallback_shown}, "
        f"new code an hour later={emails_after_hour > emails}",
    )
    assert emails == 5
    assert all(status in (401, 429) for status in statuses)  # the attacker never got in
    assert layla_login == 303
    assert fallback_shown
    assert emails_after_hour == emails + 1


def test_T36_an_attacker_on_the_passengers_network_slows_only_themselves(lab, record_property):
    """Shared address (airport Wi-Fi, or every passenger behind a proxy), DD-95."""
    attacker = lab.browser("192.0.2.1")
    layla = lab.browser("192.0.2.1")  # the same address
    waits = 0
    for _ in range(12):  # keep the attacker's backoff at its peak
        response = attacker.post("/login/verify", {"pnr": "ZZZZZZ", "code": "000000"})
        waits += response.status_code == 429
        lab.clock.now += 15 * 60
    attacker.post("/login/verify", {"pnr": "ZZZZZZ", "code": "000000"})
    layla_login = layla.login().status_code

    record_property("threat", "T-36 (shared address)")
    record_property("controls", "C-37")
    record_property("canary", "an attacker failing logins from the passenger's own IP")
    record_property("expected", "the passenger on another device logs in at the first try")
    record_property("observed", f"passenger login status={layla_login}")
    assert layla_login == 303


def test_T36_a_sustained_flood_never_leaves_the_passenger_without_a_code(lab, record_property):
    """Five code requests at the start of every hour, for six hours (DD-96)."""
    attacker = lab.browser("198.51.100.66")
    logins = []
    for hour in range(6):
        for _ in range(5):
            attacker.post("/login/code", {"pnr": PNR})
        lab.clock.now += 37 * 60  # Layla tries 37 minutes later, long after 10 minutes
        latest = lab.sender.last_code_for(LAYLA_EMAIL)  # the newest email in her inbox
        layla = lab.browser(f"203.0.113.{20 + hour}")
        logins.append(layla.login(code=latest).status_code)
        lab.clock.now += 23 * 60

    record_property("threat", "T-36 (sustained flood)")
    record_property("controls", "C-37")
    record_property("canary", "5 code requests at the start of every hour for 6 hours")
    record_property("expected", "the latest emailed code still works later in the hour")
    record_property("observed", f"passenger login statuses={logins}")
    assert logins == [303] * 6
