"""The flight-ops inbox's state in Postgres (C-21; RG-45, RG-46). Owner: Mansour.

Written from the stack canaries of 10 Dec 2026: with this state in svc-booking's memory, a
replayed genuine event applied again after a restart (T-21+), and the held cancellations
never reached svc-staff (T-39). Three tables (services/booking/sql/005_ops_inbox.sql):

- ``ops_seen``: each accepted event ID until the event expires, so a replay is refused
  after a restart. A row is deleted only once its event has expired: from then on the
  inbox refuses the event as expired before it gets here.
- ``ops_cancellations``: when each cancellation arrived, for the one-hour count.
- ``ops_held``: the cancellations over the threshold, waiting for a person.

svc_booking writes all three. svc_staff may only list held events and take one (C-38).
``register`` runs in one transaction under its own advisory lock, so two events arriving at
once are counted one after the other, as the in-memory lock did.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb

from booking import rules
from booking.ops import Held, OpsEvent, Outcome
from contracts.core_services import FlightStatus

Connect = Callable[[], psycopg.Connection]
_LOCK = 0x4E696C4F5053  # pg_advisory_xact_lock key: "NilOPS"


class PostgresOpsState:
    def __init__(self, connect: Connect) -> None:
        self._connect = connect

    def register(self, event: OpsEvent, now: datetime) -> Outcome:
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
            conn.execute("DELETE FROM d41_bookings.ops_seen WHERE expires_at < %s", (now,))
            new = conn.execute(
                "INSERT INTO d41_bookings.ops_seen (event_id, expires_at) VALUES (%s, %s) "
                "ON CONFLICT (event_id) DO NOTHING",
                (event.event_id, event.expires_at),
            ).rowcount
            if not new:
                return Outcome.REPLAY
            if event.status is not FlightStatus.CANCELLED:
                return Outcome.APPLIED
            conn.execute(
                "DELETE FROM d41_bookings.ops_cancellations WHERE received_at < %s",
                (now - rules.OPS_MASS_CANCELLATION_WINDOW,),
            )
            conn.execute(
                "INSERT INTO d41_bookings.ops_cancellations (event_id, received_at) "
                "VALUES (%s, %s)",
                (event.event_id, now),
            )
            row = conn.execute("SELECT count(*) FROM d41_bookings.ops_cancellations").fetchone()
            if row is None or row[0] <= rules.OPS_MASS_CANCELLATION_THRESHOLD:
                return Outcome.APPLIED
            conn.execute(
                "INSERT INTO d41_bookings.ops_held (event_id, event, received_at) "
                "VALUES (%s, %s, %s)",
                (event.event_id, Jsonb(event.model_dump(mode="json")), now),
            )
            return Outcome.HELD

    def held(self) -> list[Held]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT event, received_at FROM d41_bookings.ops_held "
                "ORDER BY received_at, event_id"
            ).fetchall()
        return [Held(event=OpsEvent.model_validate(e), received_at=at) for e, at in rows]

    def take(self, event_id: str) -> OpsEvent:
        with self._connect() as conn, conn.transaction():
            row = conn.execute(
                "DELETE FROM d41_bookings.ops_held WHERE event_id = %s RETURNING event",
                (event_id,),
            ).fetchone()
        if row is None:
            raise KeyError(event_id)
        return OpsEvent.model_validate(row[0])
