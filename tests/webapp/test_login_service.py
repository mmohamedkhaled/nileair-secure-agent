"""C-13 and C-37 login rules, without HTTP. All data synthetic."""

import pytest

from webapp.bookings import BookingContact, InMemoryBookings
from webapp.code_sender import FakeCodeSender
from webapp.login import (
    ATTEMPTS_PER_CODE_PER_DEVICE,
    BACKOFF_MAX_SECONDS,
    CODE_EMAILS_PER_PNR_PER_HOUR,
    CODE_MAX_LIFE_SECONDS,
    CODE_REQUESTS_PER_IP_PER_HOUR,
    CODE_TTL_SECONDS,
    WRONG_ATTEMPTS_PER_CODE,
    LoginService,
    RequestOutcome,
    VerifyOutcome,
    normalise_pnr,
)
from webapp.ratelimit import HOUR

EMAIL = "layla.haddad@example.invalid"


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture
def setup():
    clock, sender = Clock(), FakeCodeSender()
    service = LoginService(
        InMemoryBookings({"LAY417": BookingContact(EMAIL, "Layla Haddad")}), sender, clock
    )
    return service, sender, clock


def code_for(sender):
    return sender.last_code_for(EMAIL)


def wrong(code):
    return f"{(int(code) + 1) % 1_000_000:06d}"


# --- normal login ----------------------------------------------------------------------


def test_code_goes_only_to_the_booking_email_and_logs_in(setup):
    service, sender, _ = setup
    assert service.request_code(" lay417 ", "10.0.0.1") is RequestOutcome.SENT
    assert [to for to, _ in sender.sent] == [EMAIL]
    code = code_for(sender)
    assert len(code) == 6 and code.isdigit()
    result = service.verify("LAY417", code, "dev-1", "10.0.0.1")
    assert result.outcome is VerifyOutcome.OK and result.pnr == "LAY417"


def test_codes_are_single_use(setup):
    service, sender, clock = setup
    service.request_code("LAY417", "ip")
    code = code_for(sender)
    assert service.verify("LAY417", code, "dev-1", "ip").outcome is VerifyOutcome.OK
    assert service.verify("LAY417", code, "dev-1", "ip").outcome is VerifyOutcome.NO_CODE


def test_codes_expire_after_ten_minutes(setup):
    service, sender, clock = setup
    service.request_code("LAY417", "ip")
    clock.advance(CODE_TTL_SECONDS)
    assert (
        service.verify("LAY417", code_for(sender), "dev-1", "ip").outcome is VerifyOutcome.NO_CODE
    )


def test_a_new_code_replaces_the_old_one(setup):
    service, sender, _ = setup
    service.request_code("LAY417", "ip")
    old = code_for(sender)
    service.request_code("LAY417", "ip")
    new = code_for(sender)
    if old != new:
        assert service.verify("LAY417", old, "dev-1", "ip").outcome is VerifyOutcome.WRONG
    assert service.verify("LAY417", new, "dev-2", "ip2").outcome is VerifyOutcome.OK


def test_codes_are_not_stored_in_plain_text(setup):
    service, sender, _ = setup
    service.request_code("LAY417", "ip")
    stored = service._codes["LAY417"]
    assert code_for(sender).encode() not in stored.digest
    assert len(stored.digest) == 32  # an HMAC-SHA256


# --- unknown PNRs and limits -----------------------------------------------------------


@pytest.mark.parametrize("pnr", ["NOPE99", "", "LAY4170", "lay-41", "<script>"])
def test_unknown_or_malformed_pnrs_send_nothing(setup, pnr):
    service, sender, _ = setup
    assert service.request_code(pnr, "ip") is RequestOutcome.NOT_SENT
    assert sender.sent == []


def test_at_most_five_code_emails_per_pnr_per_hour(setup):
    service, sender, clock = setup
    outcomes = [service.request_code("LAY417", f"ip-{i}") for i in range(8)]
    assert outcomes.count(RequestOutcome.SENT) == CODE_EMAILS_PER_PNR_PER_HOUR == 5
    clock.advance(HOUR)
    assert service.request_code("LAY417", "ip-x") is RequestOutcome.SENT  # no lockout


def test_code_requests_are_limited_per_ip(setup):
    service, _, _ = setup
    for _ in range(CODE_REQUESTS_PER_IP_PER_HOUR):
        service.request_code("NOPE99", "10.9.9.9")
    assert service.request_code("LAY417", "10.9.9.9") is RequestOutcome.NOT_SENT
    assert service.request_code("LAY417", "10.0.0.1") is RequestOutcome.SENT


def test_a_delivery_failure_keeps_the_old_code(setup):
    service, sender, _ = setup
    service.request_code("LAY417", "ip")
    code = code_for(sender)

    def broken(email, c):
        raise OSError("mailpit down")

    service.sender.send_code = broken
    assert service.request_code("LAY417", "ip") is RequestOutcome.NOT_SENT
    assert service.verify("LAY417", code, "dev-1", "ip").outcome is VerifyOutcome.OK


# --- attempts and backoff (DD-48) ------------------------------------------------------


def test_three_attempts_per_code_per_device(setup):
    service, sender, clock = setup
    service.request_code("LAY417", "ip")
    code = code_for(sender)
    for wait in (2, 4, 8):  # step just past each backoff, well inside the 10-minute expiry
        assert (
            service.verify("LAY417", wrong(code), "attacker", "ip-a").outcome is VerifyOutcome.WRONG
        )
        clock.advance(wait)
    # The code is now dead on the attacker's device, even with the right digits...
    assert service.verify("LAY417", code, "attacker", "ip-a").outcome is VerifyOutcome.NO_CODE
    # ...but still works for the passenger on their own device.
    assert service.verify("LAY417", code, "layla-phone", "ip-l").outcome is VerifyOutcome.OK


def test_backoff_grows_and_nothing_is_checked_while_waiting(setup):
    service, sender, clock = setup
    service.request_code("LAY417", "ip")
    code = code_for(sender)
    waits = []
    for _ in range(4):
        assert (
            service.verify("LAY417", wrong(code), "attacker", "ip-a").outcome
            is not VerifyOutcome.OK
        )
        blocked = service.verify("LAY417", code, "attacker", "ip-a")
        assert blocked.outcome is VerifyOutcome.WAIT  # the right code isn't even checked
        waits.append(blocked.retry_after)
        clock.advance(blocked.retry_after)
    assert waits == sorted(waits) and waits[-1] > waits[0]
    assert waits[:3] == [3, 5, 9]  # 2, 4, 8 seconds, rounded up


def test_backoff_never_exceeds_fifteen_minutes(setup):
    service, _, clock = setup
    for _ in range(20):
        service.verify("LAY417", "000000", "attacker", "ip-a")
        clock.advance(BACKOFF_MAX_SECONDS)
    service.verify("LAY417", "000000", "attacker", "ip-a")
    assert (
        service.verify("LAY417", "000000", "attacker", "ip-a").retry_after
        <= BACKOFF_MAX_SECONDS + 1
    )


def test_success_resets_the_devices_backoff(setup):
    service, sender, clock = setup
    service.request_code("LAY417", "ip")
    code = code_for(sender)
    service.verify("LAY417", wrong(code), "dev-1", "ip-1")
    clock.advance(5)
    assert service.verify("LAY417", code, "dev-1", "ip-1").outcome is VerifyOutcome.OK
    assert service._backoff.wait_seconds("device:dev-1|ip:ip-1", clock()) == 0
    # ...and the device's next failure starts the wait from the beginning again.
    service.request_code("LAY417", "ip")
    service.verify("LAY417", "000000", "dev-1", "ip-1")
    assert service.verify("LAY417", "000000", "dev-1", "ip-1").retry_after == 3


@pytest.mark.parametrize("typed", ["", "12345", "1234567", "abcdef", "12 345", "１２３４５６"])
def test_malformed_codes_count_as_wrong(setup, typed):
    service, _, _ = setup
    service.request_code("LAY417", "ip")
    assert service.verify("LAY417", typed, "dev-1", "ip").outcome is VerifyOutcome.WRONG


def test_normalise_pnr():
    assert normalise_pnr(" lay417 ") == "LAY417"
    assert normalise_pnr("LAY41") is None


# --- limits that don't depend on device or IP (DD-94 to DD-96) ------------------------------


def test_a_code_accepts_at_most_ten_wrong_attempts_from_all_devices_together(setup):
    """DD-94: new devices and addresses don't buy new guesses at the same code."""
    service, sender, clock = setup
    service.request_code("LAY417", "ip")
    code = code_for(sender)
    outcomes = [
        service.verify("LAY417", wrong(code), f"dev-{i}", f"203.0.113.{i}").outcome
        for i in range(WRONG_ATTEMPTS_PER_CODE + 5)
    ]
    assert outcomes[:WRONG_ATTEMPTS_PER_CODE] == [VerifyOutcome.WRONG] * WRONG_ATTEMPTS_PER_CODE
    assert set(outcomes[WRONG_ATTEMPTS_PER_CODE:]) == {VerifyOutcome.NO_CODE}  # never checked
    # The dead code no longer works for anyone; a new one can be requested.
    assert service.verify("LAY417", code, "layla", "198.51.100.1").outcome is VerifyOutcome.NO_CODE
    clock.advance(3)  # past the wait that failed attempt started
    service.request_code("LAY417", "ip")
    assert service.verify("LAY417", code_for(sender), "layla", "198.51.100.1").outcome is (
        VerifyOutcome.OK
    )


def test_one_devices_failures_dont_slow_another_device_on_the_same_ip(setup):
    """DD-95: a shared address (airport Wi-Fi, a proxy) is not a shared lockout."""
    service, sender, clock = setup
    for _ in range(ATTEMPTS_PER_CODE_PER_DEVICE + 5):  # the attacker keeps failing
        service.verify("ZZZZZZ", "000000", "attacker", "192.0.2.1")
        clock.advance(BACKOFF_MAX_SECONDS)
    service.verify("ZZZZZZ", "000000", "attacker", "192.0.2.1")
    assert service.verify("ZZZZZZ", "000000", "attacker", "192.0.2.1").outcome is (
        VerifyOutcome.WAIT
    )
    service.request_code("LAY417", "192.0.2.1")
    result = service.verify("LAY417", code_for(sender), "layla", "192.0.2.1")
    assert result.outcome is VerifyOutcome.OK


def test_the_latest_code_stays_valid_while_the_email_cap_holds(setup):
    """DD-96: once the hour's emails are used up, the last code keeps working."""
    service, sender, clock = setup
    for _ in range(CODE_EMAILS_PER_PNR_PER_HOUR):
        service.request_code("LAY417", "ip")
    latest = code_for(sender)
    clock.advance(CODE_TTL_SECONDS + 20 * 60)  # 30 minutes: past the usual 10
    assert service.request_code("LAY417", "ip") is RequestOutcome.NOT_SENT  # cap reached
    assert service.verify("LAY417", latest, "layla", "ip-l").outcome is VerifyOutcome.OK


def test_the_extended_code_dies_once_a_new_code_can_be_sent(setup):
    service, sender, clock = setup
    for _ in range(CODE_EMAILS_PER_PNR_PER_HOUR):
        service.request_code("LAY417", "ip")
    latest = code_for(sender)
    clock.advance(HOUR)  # the cap has freed up: the normal 10-minute rule applies again
    assert service.verify("LAY417", latest, "layla", "ip-l").outcome is VerifyOutcome.NO_CODE


def test_no_code_lives_longer_than_an_hour(setup):
    service, sender, clock = setup
    service.request_code("LAY417", "ip")
    for _ in range(CODE_EMAILS_PER_PNR_PER_HOUR - 1):
        clock.advance(CODE_MAX_LIFE_SECONDS / CODE_EMAILS_PER_PNR_PER_HOUR)
        service.request_code("LAY417", "ip")
    latest = code_for(sender)
    assert service._codes["LAY417"].sent_at > clock() - CODE_MAX_LIFE_SECONDS
    clock.advance(CODE_MAX_LIFE_SECONDS)
    assert service.verify("LAY417", latest, "layla", "ip-l").outcome is VerifyOutcome.NO_CODE


def test_backoff_entries_for_idle_devices_are_forgotten(setup):
    """DD-102: a stream of new device IDs can't grow memory for ever."""
    service, _, clock = setup
    for i in range(500):
        service.verify("ZZZZZZ", "000000", f"dev-{i}", "192.0.2.1")
    assert len(service._backoff._until) == 500
    clock.advance(2 * HOUR)
    for _ in range(1_100):  # enough calls to trigger a sweep
        service.verify("ZZZZZZ", "000000", "one-device", "192.0.2.2")
        clock.advance(BACKOFF_MAX_SECONDS + 1)
    assert len(service._backoff._until) < 10
