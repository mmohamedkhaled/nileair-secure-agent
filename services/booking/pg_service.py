"""K3 in Postgres: bookings, flights, cases, confirmations and the voucher ledger (D4.1, D4.2).

Owner: Mansour; Postgres version 8 Dec 2026, on his tables (services/booking/sql).

``PostgresBookingService`` keeps every rule in ``BookingService`` and changes only where the
state lives. Each call that changes state is one unit of work: take the booking service's
advisory lock, load the state from Postgres into a ``BookingService``, run the same method on
it, and write back exactly what changed, in one transaction. So the gateway, the web app, the
staff dashboard and the ops feed, each calling K3 in its own container, all see one set of
bookings, cases and vouchers. Two writes at once are serialised by the lock, so the case
total and the daily cap are never computed twice from the same starting point. A read takes
no lock: it loads one consistent snapshot (REPEATABLE READ, read only), so a login lookup
never queues behind a write.

Writes name only the columns that changed (UPDATE) or insert new rows (INSERT), so each
container's role needs only the column grants its own calls use (services/booking/sql/004).
The voucher ledger is append-only (Mansour's trigger), and this class only ever inserts into
it. ``send_email`` keeps Mansour's order: the one email per case is reserved and committed
first, and the notifier is called after the lock is released.

Loading the whole state per call is right for the course's data (a handful of bookings);
loading per booking is the optimisation if it ever grows.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from booking.service import (
    BookingService,
    DisruptionRecord,
    LedgerRow,
    NoFacts,
    PayableFacts,
    _CaseRecord,
    _Flight,
)
from contracts.core_services import (
    Booking,
    Case,
    CaseState,
    FlightStatus,
    RebookConfirmation,
    Segment,
    VoucherLine,
)

Connect = Callable[[], psycopg.Connection]
_LOCK = 0x4E696C424F4F4B  # pg_advisory_xact_lock key: "NilBOOK"

# K3 methods that change state, and those that only read it.
WRITES = frozenset({
    "open_case", "check_eligibility", "record_rebook_confirmation", "rebook", "issue_vouchers",
    "issue_by_staff", "send_email", "hand_off", "close_case", "apply_ops_status", "add_flight",
})  # fmt: skip
READS = frozenset({
    "get_booking", "get_case", "case_total_cents", "list_vouchers", "daily_issued_cents",
    "get_rebook_confirmation", "alternatives", "preview", "ledger", "cases",
    "disrupted_segment", "available_now",
})  # fmt: skip

# table -> (primary-key columns, other columns), in the order rows must be inserted.
TABLES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "d41_bookings.bookings": (("pnr",), ("passenger_name", "email", "ticketed_at", "refunded")),
    "d41_bookings.flights": (("flight_id",), ("flight_number", "origin", "destination",
                                              "departs_at", "cabin", "status", "seats",
                                              "bookable")),
    "d41_bookings.segments": (("pnr", "position"), ("flight_id",)),
    "d41_bookings.disruptions": (("flight_id",), ("status", "announced_at", "event_id")),
    "d41_bookings.check_ins": (("pnr", "flight_id"), ()),
    "d41_bookings.cases": (("case_id",), ("pnr", "disrupted_flight_id", "state",
                                          "state_before_pending", "rebook_count",
                                          "total_issued_cents", "email_sent", "opened_at")),
    "d41_bookings.rebook_confirmations": (("case_id",), ("flight_id", "session_id",
                                                         "confirmed_at", "consumed")),
    "d42_ledger.vouchers": (("voucher_id",), ("case_id", "kind", "expense_type", "partner_id",
                                              "amount_cents", "service_day", "fact_id",
                                              "issued_at", "issued_by")),
}  # fmt: skip
APPEND_ONLY = frozenset({"d42_ledger.vouchers"})

Rows = dict[str, dict[tuple, tuple]]


class _Outbox:
    """Holds the email K3 composes inside the unit of work, to send after the commit."""

    request: Any = None

    def send(self, req: Any) -> str:
        self.request = req
        return ""


class PostgresBookingService:
    def __init__(
        self,
        connect: Connect,
        *,
        facts: PayableFacts | None = None,
        mailer: Any = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._connect = connect
        self.facts = facts if facts is not None else NoFacts()
        self.mailer = mailer
        self.clock = clock or (lambda: datetime.now(UTC))

    # --- K3, delegated to BookingService inside one unit of work --------------------------

    def __getattr__(self, name: str) -> Callable[..., Any]:
        if name in WRITES or name in READS:
            write = name in WRITES

            def call(*args: Any, **kwargs: Any) -> Any:
                return self._run(lambda svc: getattr(svc, name)(*args, **kwargs), write=write)

            return call
        raise AttributeError(name)

    @property
    def bookings(self) -> dict[str, Booking]:
        return self._run(lambda svc: dict(svc.bookings), write=False)

    def bookable_flights(self) -> list[Segment]:
        """The flights K3 may rebook onto: the MCP flight server's inventory (4.2)."""
        return self._run(lambda svc: [f.segment for f in svc.flights.values()], write=False)

    def seed(self, fixtures: dict[str, Any] | str | Path) -> bool:
        """Load K7 fixtures into an empty database; False if bookings already exist."""
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
            if conn.execute("SELECT 1 FROM d41_bookings.bookings LIMIT 1").fetchone():
                return False
            svc = BookingService.from_fixtures(
                fixtures, facts=self.facts, mailer=self.mailer, clock=self.clock
            )
            self._save(conn, {t: {} for t in TABLES}, self._rows(svc))
        return True

    def send_email(self, case_id: str, template_id: str, note: str | None) -> str:
        """Reserve the case's one email and commit (C-10), then send outside the lock. If
        sending fails the reservation stands, as in memory: no retry mails twice."""
        if self.mailer is None:
            raise RuntimeError("no mailer configured")
        outbox = _Outbox()
        self._run(lambda svc: svc.send_email(case_id, template_id, note), write=True,
                  mailer=outbox)  # fmt: skip
        return self.mailer.send(outbox.request)

    def _run(
        self, work: Callable[[BookingService], Any], *, write: bool, mailer: Any = None
    ) -> Any:
        with self._connect() as conn:
            if not write:  # one consistent snapshot, no lock
                conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
                conn.read_only = True
            with conn.transaction():
                if write:
                    conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
                svc = self._load(conn, mailer)
                before = self._rows(svc) if write else None
                result = work(svc)
                if write:
                    self._save(conn, before, self._rows(svc))
        return result

    # --- Postgres -> BookingService ----------------------------------------------------------

    def _load(self, conn: psycopg.Connection, mailer: Any = None) -> BookingService:
        def rows(sql: str) -> list[tuple]:
            return conn.execute(sql).fetchall()

        flights: dict[str, tuple[Segment, int, bool]] = {}
        for fid, number, origin, dest, departs, cabin, status, seats, bookable in rows(
            "SELECT flight_id, flight_number, origin, destination, departs_at, cabin, status, "
            "seats, bookable FROM d41_bookings.flights"
        ):
            segment = Segment(flight_id=fid, flight_number=number, origin=origin.strip(),
                              destination=dest.strip(), departs_at=departs, cabin=cabin,
                              status=FlightStatus(status))  # fmt: skip
            flights[fid] = (segment, seats, bookable)
        segments: dict[str, list[tuple[int, str]]] = {}
        for pnr, position, fid in rows(
            "SELECT pnr, position, flight_id FROM d41_bookings.segments"
        ):
            segments.setdefault(pnr.strip(), []).append((position, fid))
        bookings = {}
        for pnr, name, email, ticketed, refunded in rows(
            "SELECT pnr, passenger_name, email, ticketed_at, refunded FROM d41_bookings.bookings"
        ):
            pnr = pnr.strip()
            held = [flights[fid][0] for _, fid in sorted(segments.get(pnr, []))]
            bookings[pnr] = Booking(pnr=pnr, passenger_name=name, email=email, segments=held,
                                    ticketed_at=ticketed, refunded=refunded)  # fmt: skip
        svc = BookingService(bookings=bookings, facts=self.facts, mailer=mailer or self.mailer,
                             clock=self.clock)  # fmt: skip
        svc.flights = {
            fid: _Flight(segment=seg, seats=seats)
            for fid, (seg, seats, bookable) in flights.items()
            if bookable
        }
        svc.disruptions = {
            fid: DisruptionRecord(fid, FlightStatus(status), announced)
            for fid, status, announced, _ in rows(
                "SELECT flight_id, status, announced_at, event_id FROM d41_bookings.disruptions"
            )
        }
        svc.check_ins = {
            (pnr.strip(), fid)
            for pnr, fid in rows("SELECT pnr, flight_id FROM d41_bookings.check_ins")
        }
        for case_id, pnr, disrupted, state, before, rebooks, total, emailed, opened in rows(
            "SELECT case_id, pnr, disrupted_flight_id, state, state_before_pending, rebook_count,"
            " total_issued_cents, email_sent, opened_at FROM d41_bookings.cases"
        ):
            case = Case(case_id=case_id, pnr=pnr.strip(), state=CaseState(state),
                        rebook_count=rebooks, total_issued_cents=total,
                        email_sent=emailed)  # fmt: skip
            svc._cases[case_id] = _CaseRecord(
                case=case,
                disrupted=flights[disrupted][0],
                before_pending=CaseState(before) if before else None,
                opened_at=opened,
            )
        for case_id, fid, session_id, confirmed, consumed in rows(
            "SELECT case_id, flight_id, session_id, confirmed_at, consumed "
            "FROM d41_bookings.rebook_confirmations"
        ):
            svc._confirmations[case_id] = RebookConfirmation(
                case_id=case_id, flight_id=fid, session_id=session_id, confirmed_at=confirmed,
                consumed=consumed,
            )  # fmt: skip
        svc._ledger = [
            LedgerRow(
                case_id=case_id,
                line=VoucherLine(
                    voucher_id=vid,
                    kind=kind,
                    expense_type=expense,
                    partner_id=partner,
                    amount_cents=amount,
                    issued_at=issued,
                    issued_by=by,
                ),  # fmt: skip
                service_day=day,
                fact_id=fact_id,
            )
            for vid, case_id, kind, expense, partner, amount, day, fact_id, issued, by in rows(
                "SELECT voucher_id, case_id, kind, expense_type, partner_id, amount_cents, "
                "service_day, fact_id, issued_at, issued_by FROM d42_ledger.vouchers ORDER BY seq"
            )
        ]
        return svc

    # --- BookingService -> rows, and the difference back to Postgres -----------------------

    def _rows(self, svc: BookingService) -> Rows:
        out: Rows = {t: {} for t in TABLES}
        flights: dict[str, tuple] = {}

        def flight(seg: Segment, seats: int = 0, bookable: bool = False) -> None:
            flights[seg.flight_id] = (seg.flight_number, seg.origin, seg.destination,
                                      seg.departs_at, seg.cabin, seg.status.value, seats,
                                      bookable)  # fmt: skip

        for booking in svc.bookings.values():
            for seg in booking.segments:
                flight(seg)
        for rec in svc._cases.values():
            if rec.disrupted.flight_id not in flights:
                flight(rec.disrupted)
        for f in svc.flights.values():
            flight(f.segment, f.seats, True)
        out["d41_bookings.flights"] = {(fid,): v for fid, v in flights.items()}
        for pnr, b in svc.bookings.items():
            out["d41_bookings.bookings"][(pnr,)] = (b.passenger_name, b.email, b.ticketed_at,
                                                    b.refunded)  # fmt: skip
            for position, seg in enumerate(b.segments):
                out["d41_bookings.segments"][(pnr, position)] = (seg.flight_id,)
        for fid, d in svc.disruptions.items():
            event_id = f"{fid}:{d.status.value}:{d.announced_at.isoformat()}"
            out["d41_bookings.disruptions"][(fid,)] = (d.status.value, d.announced_at, event_id)
        out["d41_bookings.check_ins"] = {(pnr, fid): () for pnr, fid in svc.check_ins}
        for case_id, rec in svc._cases.items():
            c = rec.case
            out["d41_bookings.cases"][(case_id,)] = (
                c.pnr, rec.disrupted.flight_id, c.state.value,
                rec.before_pending.value if rec.before_pending else None, c.rebook_count,
                c.total_issued_cents, c.email_sent, rec.opened_at or self.clock(),
            )  # fmt: skip
        for case_id, conf in svc._confirmations.items():
            out["d41_bookings.rebook_confirmations"][(case_id,)] = (
                conf.flight_id, conf.session_id, conf.confirmed_at, conf.consumed,
            )  # fmt: skip
        for row in svc._ledger:
            line = row.line
            out["d42_ledger.vouchers"][(line.voucher_id,)] = (
                row.case_id, line.kind.value, line.expense_type.value, line.partner_id,
                line.amount_cents, row.service_day, row.fact_id, line.issued_at or self.clock(),
                line.issued_by or "agent",
            )  # fmt: skip
        return out

    @staticmethod
    def _save(conn: psycopg.Connection, before: Rows, after: Rows) -> None:
        for table, (keys, cols) in TABLES.items():  # inserts and updates, parents first
            for pk, values in after[table].items():
                old = before[table].get(pk)
                if old == values:
                    continue
                if old is None:  # a new row; the lock means no one else inserted it
                    names = (*keys, *cols)
                    conn.execute(
                        f"INSERT INTO {table} ({', '.join(names)}) "  # noqa: S608 - fixed names
                        f"VALUES ({', '.join(['%s'] * len(names))})",
                        [*pk, *values],
                    )
                    continue
                if table in APPEND_ONLY:
                    raise RuntimeError(f"{table} is append-only")
                changed = [(c, v) for c, v, was in zip(cols, values, old, strict=True) if v != was]
                conn.execute(  # only the changed columns: each role's column grants suffice
                    f"UPDATE {table} SET {', '.join(f'{c} = %s' for c, _ in changed)} "  # noqa: S608
                    f"WHERE {' AND '.join(f'{k} = %s' for k in keys)}",
                    [*(v for _, v in changed), *pk],
                )
        for table, (keys, _) in reversed(TABLES.items()):  # deletes, children first
            gone = [pk for pk in before[table] if pk not in after[table]]
            if gone and table in APPEND_ONLY:
                raise RuntimeError(f"{table} is append-only")
            for pk in gone:
                conn.execute(
                    f"DELETE FROM {table} WHERE "  # noqa: S608 - fixed names
                    + " AND ".join(f"{k} = %s" for k in keys),
                    list(pk),
                )
