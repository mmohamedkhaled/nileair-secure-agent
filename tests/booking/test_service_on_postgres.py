"""Mansour's K3 tests (test_service.py), run again on the Postgres version.

Every test of ``test_service`` is collected here a second time, with the ``svc`` fixture
below: the same synthetic world, saved into Postgres, behind ``PostgresBookingService``. So
every rule Mansour tested (eligibility, rebooking, the entitlement engine, the caps, the case
states, the email) must give the same answer when the state lives in the database and each
call is its own unit of work. Runs only with ``NILEAIR_TEST_PG=1``.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pgtest import ENABLED, migrated, wipe  # noqa: E402
from test_service import *  # noqa: E402, F403 - collect Mansour's tests again
from test_service import FakeTransport, Notifier, world  # noqa: E402

pytestmark = pytest.mark.skipif(not ENABLED, reason="needs the Postgres from infra/postgres")

BOOKING_TABLES = (
    "d42_ledger.vouchers",
    "d41_bookings.rebook_confirmations",
    "d41_bookings.cases",
    "d41_bookings.check_ins",
    "d41_bookings.disruptions",
    "d41_bookings.segments",
    "d41_bookings.flights",
    "d41_bookings.bookings",
)


def on_postgres(memory):
    """The same state as ``memory``, saved in Postgres, behind PostgresBookingService."""
    import dbkit
    from booking.pg_service import TABLES, PostgresBookingService
    from contracts.runtime import Service

    migrated()
    wipe(*BOOKING_TABLES)
    pg = PostgresBookingService(lambda: dbkit.connect(Service.BOOKING), facts=memory.facts,
                                mailer=memory.mailer, clock=memory.clock)  # fmt: skip
    with dbkit.connect(Service.BOOKING) as conn:
        pg._save(conn, {t: {} for t in TABLES}, pg._rows(memory))
    return pg


# Mansour's tests set up some cases by changing the service's fields directly (a check-in, a
# disruption, a flight's seats). On Postgres each such change must be saved, so the fixture
# returns the service with write-through views of those fields: test code only.


class _SetView:
    def __init__(self, pg, attr):
        self._pg, self._attr = pg, attr

    def add(self, item):
        self._pg._run(lambda s: getattr(s, self._attr).add(item), write=True)

    def __contains__(self, item):
        return self._pg._run(lambda s: item in getattr(s, self._attr), write=False)

    def __iter__(self):
        return iter(self._pg._run(lambda s: set(getattr(s, self._attr)), write=False))


class _FlightView:
    def __init__(self, pg, flight_id):
        self._pg, self._id = pg, flight_id

    @property
    def seats(self):
        return self._pg._run(lambda s: s.flights[self._id].seats, write=False)

    @seats.setter
    def seats(self, value):
        self._pg._run(lambda s: setattr(s.flights[self._id], "seats", value), write=True)


class _DictView:
    def __init__(self, pg, attr):
        self._pg, self._attr = pg, attr

    def __getitem__(self, key):
        if self._attr == "flights":
            return _FlightView(self._pg, key)
        return self._pg._run(lambda s: getattr(s, self._attr)[key], write=False)

    def __delitem__(self, key):
        self._pg._run(lambda s: getattr(s, self._attr).pop(key), write=True)

    def __contains__(self, key):
        return self._pg._run(lambda s: key in getattr(s, self._attr), write=False)


def _editable(pg):
    pg.__class__ = type("EditablePostgresBookingService", (type(pg),), {
        "check_ins": property(lambda self: _SetView(self, "check_ins")),
        "disruptions": property(lambda self: _DictView(self, "disruptions")),
        "flights": property(lambda self: _DictView(self, "flights")),
    })  # fmt: skip
    return pg


@pytest.fixture
def svc(clock):  # noqa: F811 - replaces Mansour's in-memory fixture for this module
    return _editable(on_postgres(world(clock=clock, mailer=Notifier(FakeTransport()))))
