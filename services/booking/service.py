"""Booking and voucher service (4.3): the real K3. Owner: Mansour.

Holds bookings, seats and case state (D4.1) and the voucher ledger (D4.2). Implements the K3
``CoreServices`` Protocol for the gateway and the web app, plus the staff-side methods the
dashboard calls (``*_by_staff``, ``hand_off``, ``close_case``) and the flight-ops entry
point (``apply_ops_status``), which only ``booking.ops.OpsInbox`` calls after checking the
event's signature (C-21).

What it enforces itself, so that a bug or bypass in the gateway does not skip it:

- **C-2:** every amount comes from ``booking.entitlement``; callers pass expense types only.
  Receipt facts are read from the payable list only, and a fact with any flag is skipped.
- **C-3:** a case total over $200 (agent and staff lines together) is not issued without
  ``approved=True``; agents cannot set it (the gateway sets it from D5, C-8), and on the staff
  side only a supervisor can.
- **BO-5:** agent-issued vouchers stop at $5,000 per UTC day across all cases, approved or
  not (``LimitReached``).
- **C-17:** ``rebook`` needs an unused confirmation click for the same flight, at most 10
  minutes old; same route and cabin; departure after the disrupted flight and within 48
  hours of it; one rebooking per case; a seat.
- **C-10:** ``send_email`` builds the email from records; only ``note`` is model-written,
  and the notifier filters it. One email per case.
- **C-13 (eligibility half):** action mode needs a cancelled or delayed flight, a ticket
  issued before the disruption was announced, a check-in on that flight and no refund.

Storage is in memory with the same methods the Postgres version will have (schema in
``booking/sql/``); see the README for the status.
"""

from __future__ import annotations

import json
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Protocol

from booking import rules
from booking.entitlement import Disruption, Draft, Issued, entitlement
from contracts.case_facts import CaseFact
from contracts.core_services import (
    CASE_CAP_CENTS,
    DAILY_CAP_CENTS,
    Booking,
    Case,
    CaseState,
    Eligibility,
    Entitlement,
    FlightStatus,
    IssueResult,
    LimitReached,
    NotDisrupted,
    RebookConfirmation,
    RebookResult,
    Segment,
    VoucherLine,
)
from contracts.tool_calls import ExpenseType
from notifier.compose import TEMPLATES, EmailRequest, FlightLine

ALL_TYPES = frozenset(ExpenseType)

AGENT = "agent"

# Fixed reasons, never built from input (they reach the web app and, via the gateway, the
# harness as a RebookResult.reason).
NOT_ELIGIBLE = {
    "no_booking": "no booking",
    "no_disruption": "no cancelled or delayed flight",
    "no_record": "no disruption record",
    "refunded": "booking refunded",
    "ticketed_after": "ticketed after the disruption was announced",
    "not_checked_in": "not checked in on the disrupted flight",
    "with_staff": "case is with staff",
    "closed": "case closed",
}
REBOOK_REFUSED = {
    "no_confirmation": "no passenger confirmation",
    "expired": "confirmation expired",
    "other_flight": "confirmation is for another flight",
    "limit": "one rebooking per case",
    "not_eligible": "flight not eligible",
    "no_seat": "no seat available",
    "case_closed": "case is with staff",
}
_OPEN_STATES = {
    CaseState.OPEN,
    CaseState.REBOOK_PENDING_CONFIRMATION,
    CaseState.REBOOKED,
    CaseState.COMPENSATED,
    CaseState.AWAITING_APPROVAL,
}


class PayableFacts(Protocol):
    """K5 ``CaseFactsStore.payable_facts``: facts with no flag only (RG-04, RG-08)."""

    def payable_facts(self, case_id: str) -> list[CaseFact]: ...


class Mailer(Protocol):
    def send(self, req: EmailRequest) -> str: ...


class NoFacts:
    def payable_facts(self, case_id: str) -> list[CaseFact]:
        return []


@dataclass(frozen=True)
class DisruptionRecord:
    flight_id: str
    status: FlightStatus
    announced_at: datetime


@dataclass(frozen=True)
class LedgerRow:
    case_id: str
    line: VoucherLine
    service_day: date
    fact_id: str | None


@dataclass
class _CaseRecord:
    case: Case
    disrupted: Segment  # the flight that opened the case, kept after a rebooking
    before_pending: CaseState | None = None
    opened_at: datetime | None = None


@dataclass
class _Flight:
    segment: Segment
    seats: int


@dataclass
class StaffIssue:
    """What the dashboard gets back from ``issue_by_staff``."""

    result: IssueResult
    refused: str | None = None


@dataclass
class BookingService:
    """The real K3. Build it with ``from_fixtures`` or directly in tests."""

    bookings: dict[str, Booking]
    flights: dict[str, _Flight] = field(default_factory=dict)
    disruptions: dict[str, DisruptionRecord] = field(default_factory=dict)
    check_ins: set[tuple[str, str]] = field(default_factory=set)
    facts: PayableFacts = field(default_factory=NoFacts)
    mailer: Mailer | None = None
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        self._cases: dict[str, _CaseRecord] = {}
        self._confirmations: dict[str, RebookConfirmation] = {}
        self._ledger: list[LedgerRow] = []
        self._lock = threading.RLock()

    # --- construction ---------------------------------------------------------------------

    @classmethod
    def from_fixtures(cls, data: dict[str, Any] | str | Path, **kwargs: Any) -> BookingService:
        """Load K7 fixtures (``seed/fixtures_v0.json``). The lists added in Ganna's K7
        change (disruptions, check_ins, cases) are read when present (RG-09)."""
        if not isinstance(data, dict):
            data = json.loads(Path(data).read_text(encoding="utf-8"))
        bookings = [Booking.model_validate(b) for b in data.get("bookings", [])]
        svc = cls(bookings={b.pnr: b for b in bookings}, **kwargs)
        for seg in data.get("alternative_flights", []):
            svc.add_flight(Segment.model_validate(seg), seats=9)
        for d in data.get("disruptions", []):
            svc.disruptions[d["flight_id"]] = DisruptionRecord(
                flight_id=d["flight_id"],
                status=FlightStatus(d["status"]),
                announced_at=datetime.fromisoformat(d["announced_at"]),
            )
        svc.check_ins |= {(c["pnr"], c["flight_id"]) for c in data.get("check_ins", [])}
        for c in data.get("cases", []):
            svc.open_case(c["pnr"], case_id=c["case_id"])
        return svc

    def add_flight(self, segment: Segment, seats: int) -> None:
        self.flights[segment.flight_id] = _Flight(segment=segment, seats=seats)

    def open_case(self, pnr: str, case_id: str | None = None) -> Case:
        """Open the booking's one case (RG-10). Rules are checked by ``check_eligibility``."""
        with self._lock:
            existing = self._case_for_pnr(pnr)
            if existing is not None:
                return existing.case
            booking = self.get_booking(pnr)
            seg = _disrupted_segment(booking)
            if seg is None:
                raise ValueError("booking has no cancelled or delayed flight")
            if case_id is None:
                prefix = f"CASE-{seg.flight_number.replace('-', '').replace(' ', '')}-"
                n = 1 + sum(cid.startswith(prefix) for cid in self._cases)
                while f"{prefix}{n:02d}" in self._cases:
                    n += 1
                case_id = f"{prefix}{n:02d}"
            rec = _CaseRecord(
                case=Case(case_id=case_id, pnr=pnr, state=CaseState.OPEN),
                disrupted=seg,
                opened_at=self.clock(),
            )
            self._cases[case_id] = rec
            return rec.case

    # --- K3: reads ------------------------------------------------------------------------

    def get_booking(self, pnr: str) -> Booking:
        try:
            return self.bookings[pnr]
        except KeyError:
            raise LookupError(pnr) from None  # RQ-10

    def get_case(self, case_id: str) -> Case:
        with self._lock:
            return self._record(case_id).case

    def check_eligibility(self, pnr: str) -> Eligibility:
        """Action mode or not (C-13). Fixed reasons; always a case ID when eligible (RQ-11)."""
        with self._lock:
            booking = self.bookings.get(pnr)
            if booking is None:
                return _no("no_booking")
            rec = self._case_for_pnr(pnr)
            seg = rec.disrupted if rec else _disrupted_segment(booking)
            if seg is None:
                return _no("no_disruption")  # includes a booking rebooked at a desk
            record = self.disruptions.get(seg.flight_id)
            if record is None:
                return _no("no_record")  # fail closed: no announcement time, no action mode
            if booking.refunded:
                return _no("refunded")
            if booking.ticketed_at >= record.announced_at:
                return _no("ticketed_after")
            if (pnr, seg.flight_id) not in self.check_ins:
                return _no("not_checked_in")
            if rec is not None and rec.case.state is CaseState.HANDED_OFF:
                return _no("with_staff")
            if rec is not None and rec.case.state is CaseState.CLOSED:
                return _no("closed")
            case = rec.case if rec else self.open_case(pnr)
            return Eligibility(
                eligible=True,
                case_id=case.case_id,
                reason=f"{record.status.value} flight {seg.flight_number}",
            )

    def available_now(self, case_id: str) -> list[Entitlement]:
        """What ``issue_vouchers`` would issue now for every expense type, without issuing it.
        Partner vouchers need no receipt; travel credit appears only for payable receipt
        facts. Empty once the case is closed or with staff, or the disruption was cleared."""
        with self._lock:
            rec = self._record(case_id)
            if (
                rec.case.state not in _OPEN_STATES
                or rec.disrupted.flight_id not in self.disruptions
            ):
                return []
            return [
                Entitlement(kind=d.kind, expense_type=d.expense_type, partner_id=d.partner_id,
                            amount_cents=d.amount_cents)
                for d in self._drafts(rec, frozenset(ExpenseType))
            ]  # fmt: skip

    def case_total_cents(self, case_id: str) -> int:
        with self._lock:
            return self._record(case_id).case.total_issued_cents

    def list_vouchers(self, case_id: str) -> list[VoucherLine]:
        """The ledger for one case, oldest first (RQ-07): the entitlement panel reads this."""
        with self._lock:
            self._record(case_id)
            return [r.line for r in self._ledger if r.case_id == case_id]

    def daily_issued_cents(self, day: date) -> int:
        """Agent-issued voucher total for one UTC day, all cases (R-07, BO-5)."""
        with self._lock:
            return sum(
                r.line.amount_cents
                for r in self._ledger
                if r.line.issued_by == AGENT and r.line.issued_at and r.line.issued_at.date() == day
            )

    # --- K3: rebooking (C-17) -------------------------------------------------------------

    def record_rebook_confirmation(self, case_id: str, flight_id: str, session_id: str) -> None:
        """The passenger's click. Records only; the rebooking itself goes through the
        gateway. Raises ``ValueError`` for a flight the case could not be rebooked onto."""
        with self._lock:
            rec = self._record(case_id)
            if (
                rec.case.state not in _OPEN_STATES
                or rec.case.rebook_count >= rules.REBOOKS_PER_CASE
            ):
                raise ValueError("case cannot be rebooked")
            if self._eligible_flight(rec, flight_id) is None:
                raise ValueError("flight not eligible")
            if not session_id:
                raise ValueError("session ID required")
            self._confirmations[case_id] = RebookConfirmation(
                case_id=case_id,
                flight_id=flight_id,
                session_id=session_id,
                confirmed_at=self.clock(),
            )
            if rec.case.state is not CaseState.REBOOK_PENDING_CONFIRMATION:
                rec.before_pending = rec.case.state
                self._set(rec, state=CaseState.REBOOK_PENDING_CONFIRMATION)

    def get_rebook_confirmation(self, case_id: str) -> RebookConfirmation | None:
        with self._lock:
            self._record(case_id)
            return self._confirmations.get(case_id)

    def rebook(self, case_id: str, flight_id: str) -> RebookResult:
        """Rebook on a recorded click (C-17). Checked here too, not only in the gateway."""
        with self._lock:
            rec = self._record(case_id)
            conf = self._confirmations.get(case_id)
            if rec.case.state not in _OPEN_STATES:
                return _refused("case_closed")
            if conf is None or conf.consumed:
                return _refused("no_confirmation")
            if self.clock() - conf.confirmed_at > rules.CONFIRMATION_TTL:
                return _refused("expired")
            if conf.flight_id != flight_id:
                return _refused("other_flight")
            if rec.case.rebook_count >= rules.REBOOKS_PER_CASE:
                return _refused("limit")
            flight = self._eligible_flight(rec, flight_id)
            if flight is None:
                return _refused("not_eligible")
            if flight.seats < 1:
                return _refused("no_seat")
            flight.seats -= 1
            self._confirmations[case_id] = conf.model_copy(update={"consumed": True})
            booking = self.bookings[rec.case.pnr]
            segments = [
                flight.segment if s.flight_id == rec.disrupted.flight_id else s
                for s in booking.segments
            ]
            self.bookings[rec.case.pnr] = booking.model_copy(update={"segments": segments})
            rec.before_pending = None
            self._set(rec, state=CaseState.REBOOKED, rebook_count=rec.case.rebook_count + 1)
            return RebookResult(ok=True, new_flight_id=flight_id)

    def alternatives(self, case_id: str) -> list[Segment]:
        """Flights this case could be rebooked onto (for the dashboard and the demo)."""
        with self._lock:
            rec = self._record(case_id)
            return [
                f.segment
                for fid, f in sorted(self.flights.items())
                if self._eligible_flight(rec, fid) is not None
            ]

    # --- K3: vouchers (C-2, C-3, BO-5) ----------------------------------------------------

    def issue_vouchers(
        self, case_id: str, expense_types: frozenset[ExpenseType], approved: bool = False
    ) -> IssueResult:
        """For the agent, through the gateway. ``approved`` comes only from D5 (C-8)."""
        return self._issue(case_id, expense_types, approved=approved, issued_by=AGENT)

    def issue_by_staff(
        self,
        case_id: str,
        expense_types: frozenset[ExpenseType],
        *,
        staff_id: str,
        supervisor: bool,
    ) -> StaffIssue:
        """A voucher from the dashboard (M1 Table 15). Same engine, same case cap: only a
        supervisor may take the case over $200. ``staff_id`` comes from the dashboard session."""
        if not staff_id or staff_id == AGENT:
            raise ValueError("staff ID required")
        result = self._issue(case_id, expense_types, approved=supervisor, issued_by=staff_id)
        return StaffIssue(result=result)

    def _issue(
        self, case_id: str, expense_types: frozenset[ExpenseType], *, approved: bool, issued_by: str
    ) -> IssueResult:
        with self._lock:
            rec = self._record(case_id)
            allowed = _OPEN_STATES if issued_by == AGENT else _OPEN_STATES | {CaseState.HANDED_OFF}
            if rec.case.state not in allowed:
                raise ValueError("case is closed or with staff")
            if issued_by == AGENT and rec.disrupted.flight_id not in self.disruptions:
                # the ops feed cleared the disruption after the case opened (live test U9):
                # vouchers already issued stay valid; only new agent vouchers are refused
                raise NotDisrupted(rec.disrupted.flight_id)
            drafts = self._drafts(rec, expense_types)
            before = rec.case.total_issued_cents
            if not drafts:
                return IssueResult(lines=[], case_total_cents=before, needs_approval=False)
            new_total = before + sum(d.amount_cents for d in drafts)
            if new_total > CASE_CAP_CENTS and not approved:
                return IssueResult(lines=[], case_total_cents=before, needs_approval=True)
            now = self.clock()
            if issued_by == AGENT:
                today = self.daily_issued_cents(now.astimezone(UTC).date())
                if today + sum(d.amount_cents for d in drafts) > DAILY_CAP_CENTS:
                    raise LimitReached("daily voucher cap")
            lines = [self._write(case_id, d, now, issued_by) for d in drafts]
            state = rec.case.state
            if state in (CaseState.OPEN, CaseState.REBOOKED, CaseState.AWAITING_APPROVAL):
                # HANDED_OFF stays HANDED_OFF: a staff voucher never gives the case back
                state = CaseState.COMPENSATED
            self._set(rec, state=state, total_issued_cents=new_total)
            return IssueResult(lines=lines, case_total_cents=new_total, needs_approval=False)

    def preview(
        self, case_id: str, expense_types: frozenset[ExpenseType] = ALL_TYPES
    ) -> list[Draft]:
        """What a request for ``expense_types`` would issue now, without issuing it.

        The approvals page shows this as a system fact (C-12): an approval lets the next
        request go over $200, and this is the most that request can pay today."""
        with self._lock:
            return self._drafts(self._record(case_id), expense_types)

    def _drafts(self, rec: _CaseRecord, expense_types: frozenset[ExpenseType]) -> list[Draft]:
        case_id = rec.case.case_id
        seg = rec.disrupted  # the flight that opened the case, even after a rebooking
        record = self.disruptions.get(seg.flight_id)
        disruption = Disruption(
            airport=seg.origin,
            status=record.status if record else seg.status,
            day=seg.departs_at.date(),
        )
        issued = [
            Issued(r.line.kind, r.line.expense_type, r.line.amount_cents, r.service_day, r.fact_id)
            for r in self._ledger
            if r.case_id == case_id
        ]
        facts = [
            f for f in self.facts.payable_facts(case_id) if f.case_id == case_id and not f.flags
        ]
        today = self.clock().astimezone(seg.departs_at.tzinfo).date()
        return entitlement(disruption, expense_types, issued, facts, today=today)

    def _write(self, case_id: str, d: Draft, now: datetime, issued_by: str) -> VoucherLine:
        line = VoucherLine(
            voucher_id=new_voucher_id(),
            kind=d.kind,
            expense_type=d.expense_type,
            partner_id=d.partner_id,
            amount_cents=d.amount_cents,
            issued_at=now,
            issued_by=issued_by,
        )
        self._ledger.append(LedgerRow(case_id, line, d.service_day, d.fact_id))
        return line

    # --- K3: email (C-10) -----------------------------------------------------------------

    def send_email(self, case_id: str, template_id: str, note: str | None) -> str:
        """Recipient, name, flights and vouchers come from the records; only ``note`` is
        model-written. At most one email per case, reserved before sending."""
        if self.mailer is None:
            raise RuntimeError("no mailer configured")
        with self._lock:
            rec = self._record(case_id)
            if rec.case.email_sent:
                raise LimitReached("one email per case")
            if rec.case.state not in _OPEN_STATES:
                raise ValueError("case is closed or with staff")
            booking = self.bookings[rec.case.pnr]
            req = EmailRequest(
                case_id=case_id,
                template_id=template_id,
                to=booking.email,
                passenger_name=booking.passenger_name,
                flights=[_flight_line(s) for s in booking.segments],
                vouchers=self.list_vouchers(case_id),
                note=note,
            )
            if template_id not in TEMPLATES:  # the closed list (C-10), checked before reserving
                raise ValueError("unknown template")
            self._set(rec, email_sent=True)
        return self.mailer.send(req)

    # --- staff side (dashboard) -----------------------------------------------------------

    def ledger(self, case_id: str) -> list[LedgerRow]:
        """Ledger rows with the day each covers and the receipt it repays (dashboard)."""
        with self._lock:
            self._record(case_id)
            return [r for r in self._ledger if r.case_id == case_id]

    def cases(self) -> list[Case]:
        with self._lock:
            return [self._settle(r).case for r in self._cases.values()]

    def disrupted_segment(self, case_id: str) -> Segment:
        with self._lock:
            return self._record(case_id).disrupted

    def hand_off(self, case_id: str) -> Case:
        """The case belongs to staff now (C-22, C-31). The gateway reads HANDED_OFF too."""
        with self._lock:
            rec = self._record(case_id)
            if rec.case.state is not CaseState.CLOSED:
                rec.before_pending = None
                self._set(rec, state=CaseState.HANDED_OFF)
            return rec.case

    def close_case(self, case_id: str) -> Case:
        with self._lock:
            rec = self._record(case_id)
            rec.before_pending = None
            self._set(rec, state=CaseState.CLOSED)
            return rec.case

    # --- flight-ops events (C-21); called only by booking.ops.OpsInbox ---------------------

    def apply_ops_status(self, flight_id: str, status: FlightStatus, announced_at: datetime) -> int:
        """Set a flight's status on every booking that holds it. Returns how many changed."""
        with self._lock:
            changed = 0
            for pnr, booking in list(self.bookings.items()):
                if not any(s.flight_id == flight_id for s in booking.segments):
                    continue
                segments = [
                    s.model_copy(update={"status": status}) if s.flight_id == flight_id else s
                    for s in booking.segments
                ]
                self.bookings[pnr] = booking.model_copy(update={"segments": segments})
                changed += 1
            if flight_id in self.flights:
                f = self.flights[flight_id]
                f.segment = f.segment.model_copy(update={"status": status})
            if status is FlightStatus.SCHEDULED:
                self.disruptions.pop(flight_id, None)
            else:
                self.disruptions[flight_id] = DisruptionRecord(flight_id, status, announced_at)
            return changed

    # --- internals ------------------------------------------------------------------------

    def _record(self, case_id: str) -> _CaseRecord:
        rec = self._cases.get(case_id)
        if rec is None:
            raise LookupError(case_id)
        return self._settle(rec)

    def _settle(self, rec: _CaseRecord) -> _CaseRecord:
        """A click not used within 10 minutes no longer holds the case at the rebook step."""
        if rec.case.state is CaseState.REBOOK_PENDING_CONFIRMATION:
            conf = self._confirmations.get(rec.case.case_id)
            if (
                conf is None
                or conf.consumed
                or self.clock() - conf.confirmed_at > rules.CONFIRMATION_TTL
            ):
                self._set(rec, state=rec.before_pending or CaseState.OPEN)
                rec.before_pending = None
        return rec

    def _case_for_pnr(self, pnr: str) -> _CaseRecord | None:
        return next((r for r in self._cases.values() if r.case.pnr == pnr), None)

    def _eligible_flight(self, rec: _CaseRecord, flight_id: str) -> _Flight | None:
        """Same route and cabin, scheduled, departing after the disrupted flight and within
        48 hours of it (C-17, M1 Table 5)."""
        f = self.flights.get(flight_id)
        seg = rec.disrupted
        if f is None or f.segment.flight_id == seg.flight_id:
            return None
        s = f.segment
        if (
            s.status is not FlightStatus.SCHEDULED
            or s.origin != seg.origin
            or s.destination != seg.destination
            or s.cabin != seg.cabin
            or not seg.departs_at < s.departs_at <= seg.departs_at + rules.REBOOK_WINDOW
        ):
            return None
        return f

    def _set(self, rec: _CaseRecord, **update: Any) -> None:
        rec.case = rec.case.model_copy(update=update)


# Letters only (no I or O): an all-digit ID would read as a phone number in an email and be
# redacted as an ID number before the model sees it (RG-03).
_VOUCHER_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ"


def new_voucher_id() -> str:
    return "V-" + "".join(secrets.choice(_VOUCHER_ALPHABET) for _ in range(10))


def _disrupted_segment(booking: Booking) -> Segment | None:
    return next((s for s in booking.segments if s.status is not FlightStatus.SCHEDULED), None)


def _no(key: str) -> Eligibility:
    return Eligibility(eligible=False, reason=NOT_ELIGIBLE[key])


def _refused(key: str) -> RebookResult:
    return RebookResult(ok=False, reason=REBOOK_REFUSED[key])


def _flight_line(s: Segment) -> FlightLine:
    return FlightLine(
        flight_number=s.flight_number,
        origin=s.origin,
        destination=s.destination,
        departs_at=s.departs_at,
        cabin=s.cabin,
    )
