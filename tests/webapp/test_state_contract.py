"""The web app's limits (C-13, C-14, C-37) in memory and in Postgres: rolling limits and the
login backoff behave the same, and in Postgres they survive a restart of the web app."""

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pgtest import migrated, needs_pg, wipe  # noqa: E402

from webapp.login import BACKOFF_FIRST_SECONDS, BACKOFF_MAX_SECONDS, Backoff  # noqa: E402
from webapp.ratelimit import RollingLimit  # noqa: E402

T0 = 1_800_000_000.0


def _connect():
    import dbkit
    from contracts.runtime import Service

    return dbkit.connect(Service.WEBAPP)


def _fresh():
    migrated()
    wipe("webapp_state.limit_events", "webapp_state.backoff")


@pytest.fixture(params=["memory", pytest.param("postgres", marks=needs_pg)])
def limits(request):
    """A factory (scope, limit, window) -> limit, like the services pass in."""
    if request.param == "memory":
        return lambda scope, limit, window: RollingLimit(limit, window)
    from webapp.state_pg import postgres_limits

    _fresh()
    return postgres_limits(_connect)


@pytest.fixture(params=["memory", pytest.param("postgres", marks=needs_pg)])
def backoff(request):
    if request.param == "memory":
        return Backoff()
    from webapp.state_pg import PostgresBackoff

    _fresh()
    return PostgresBackoff(_connect)


def test_a_rolling_limit_counts_inside_its_window(limits):
    limit = limits("emails_per_pnr", 3, 3600)
    assert [limit.allow("LAY417", T0 + i) for i in range(4)] == [True, True, True, False]
    assert not limit.has_room("LAY417", T0 + 10) and limit.has_room("OMR123", T0 + 10)
    assert limit.free_at("LAY417", T0 + 10) == T0 + 3600  # the oldest event leaves the window
    assert limit.has_room("LAY417", T0 + 3600) and limit.allow("LAY417", T0 + 3601)
    limit.record("OMR123", T0)
    assert limit.free_at("OMR123", T0) == T0  # room already


def test_scopes_do_not_share_counts(limits):
    a, b = limits("requests_per_ip", 1, 3600), limits("guests_per_ip", 1, 3600)
    assert a.allow("10.0.0.1", T0) and b.allow("10.0.0.1", T0)


def test_the_backoff_grows_and_resets(backoff):
    key = "device:D1|ip:10.0.0.1"
    assert backoff.wait_seconds(key, T0) == 0
    backoff.fail(key, T0)
    assert backoff.wait_seconds(key, T0) == BACKOFF_FIRST_SECONDS
    backoff.fail(key, T0)
    assert backoff.wait_seconds(key, T0) == 2 * BACKOFF_FIRST_SECONDS
    for _ in range(30):
        backoff.fail(key, T0)
    assert backoff.wait_seconds(key, T0) == BACKOFF_MAX_SECONDS  # never a permanent block
    backoff.reset(key)
    assert backoff.wait_seconds(key, T0) == 0


@needs_pg
def test_limits_and_backoff_survive_a_restart_of_the_web_app():
    """T-36 and T-1: restarting the web app must not hand out a fresh quota of code emails
    or wipe a guesser's backoff."""
    from webapp.state_pg import PostgresBackoff, postgres_limits

    _fresh()
    postgres_limits(_connect)("emails_per_pnr", 2, 3600).allow("LAY417", T0)
    postgres_limits(_connect)("emails_per_pnr", 2, 3600).allow("LAY417", T0 + 1)
    after_restart = postgres_limits(_connect)("emails_per_pnr", 2, 3600)
    assert not after_restart.allow("LAY417", T0 + 2)
    PostgresBackoff(_connect).fail("device:D1|ip:10.0.0.1", T0)
    assert PostgresBackoff(_connect).wait_seconds("device:D1|ip:10.0.0.1", T0) > 0


@needs_pg
def test_check_and_count_is_atomic_across_requests():
    from webapp.state_pg import postgres_limits

    _fresh()
    results = []
    limit = postgres_limits(_connect)("requests_per_ip", 5, 3600)
    threads = [threading.Thread(target=lambda: results.append(limit.allow("10.0.0.9", T0)))
               for _ in range(20)]  # fmt: skip
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 5


@needs_pg
def test_the_login_service_uses_the_shared_limits():
    """Wired through LoginService: the per-PNR email limit holds across two instances."""
    from webapp.bookings import BookingContact
    from webapp.login import CODE_EMAILS_PER_PNR_PER_HOUR, LoginService, RequestOutcome
    from webapp.state_pg import PostgresBackoff, postgres_limits

    _fresh()

    class Directory:
        def lookup(self, pnr):
            return BookingContact("layla.haddad@example.invalid", "Layla Haddad")

    class Sender:
        def send_code(self, email, code):
            pass

    def service():
        return LoginService(Directory(), Sender(), clock=lambda: T0,
                            limits=postgres_limits(_connect),
                            backoff=PostgresBackoff(_connect))  # fmt: skip

    for i in range(CODE_EMAILS_PER_PNR_PER_HOUR):
        assert service().request_code("LAY417", f"10.0.0.{i}") is RequestOutcome.SENT
    assert service().request_code("LAY417", "10.0.0.99") is RequestOutcome.NOT_SENT
