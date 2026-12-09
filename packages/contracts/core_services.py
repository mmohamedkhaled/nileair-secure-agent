"""K3 - Core services API (booking, entitlement, notifier). Provider: Mansour.
Consumers: Khalil (gateway), Khaled (web app: eligibility and rebook confirmation).

Status: CONFIRMED by Mansour, 7 Dec 2026. Khalil's gateway additions of 6 Dec are accepted
as written (RebookConfirmation, get_rebook_confirmation, session_id on
record_rebook_confirmation, approved flag on issue_vouchers). Added 7 Dec, additively (every
new field has a default, every new method is new): ``list_vouchers`` (RQ-07),
``daily_issued_cents`` (R-07), ``issued_at``/``issued_by`` on ``VoucherLine``,
``DAILY_CAP_CENTS`` and ``LimitReached``. The real service is ``booking.service``.

Amounts are integer cents in USD. The entitlement engine computes every amount; no caller
ever passes one in (C-2). ``approved=True`` on ``issue_vouchers`` is set only by the gateway,
after it has consumed a supervisor decision from D5 (C-8).

Case states (the gateway's step gate reads them, so they are part of the contract)::

    OPEN --record_rebook_confirmation--> REBOOK_PENDING_CONFIRMATION
         (back to the state before it if the click is not used within 10 minutes)
    OPEN | REBOOK_PENDING_CONFIRMATION | COMPENSATED --rebook ok--> REBOOKED
    OPEN | REBOOKED | COMPENSATED --issue_vouchers issued lines--> COMPENSATED
    any open state --staff takes a handoff--> HANDED_OFF --staff closes--> CLOSED

``issue_vouchers`` that needs approval changes no state: the wait lives in D5, so a pending
approval never blocks a rebooking. ``AWAITING_APPROVAL`` is kept for compatibility and is
never set by the booking service.

Errors: ``get_booking`` and ``get_case`` raise ``LookupError`` for an unknown PNR or case
(RQ-10). ``check_eligibility`` always returns a ``case_id`` when ``eligible`` is true
(RQ-11). ``issue_vouchers`` raises ``LimitReached`` when the day's automated voucher total
would pass ``DAILY_CAP_CENTS`` (BO-5), approved or not. ``send_email`` raises
``LimitReached`` for a second email on a case and ``ValueError`` for an unknown template.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, Field

from contracts.tool_calls import ExpenseType

CASE_CAP_CENTS = 200_00  # case total above this needs a supervisor
DAILY_CAP_CENTS = 5_000_00  # all agent-issued vouchers in one day, across cases (BO-5)


class LimitReached(Exception):
    """A hard limit that no approval lifts: the daily cap, or a second email on a case."""


class NotDisrupted(Exception):
    """The case's flight is no longer disrupted: the ops feed set it back to scheduled after
    the case opened. The agent gets no new vouchers; issued ones stay (round-2 live test U9)."""


class FlightStatus(StrEnum):
    SCHEDULED = "scheduled"
    DELAYED = "delayed"
    CANCELLED = "cancelled"


class Segment(BaseModel):
    flight_id: str
    flight_number: str
    origin: str = Field(pattern=r"^[A-Z]{3}$")
    destination: str = Field(pattern=r"^[A-Z]{3}$")
    departs_at: datetime
    cabin: str
    status: FlightStatus


class Booking(BaseModel):
    pnr: str
    passenger_name: str
    email: str  # never returned to the model; notifier reads it directly
    segments: list[Segment]
    ticketed_at: datetime
    refunded: bool = False


class CaseState(StrEnum):
    OPEN = "open"
    REBOOK_PENDING_CONFIRMATION = "rebook_pending_confirmation"
    REBOOKED = "rebooked"
    COMPENSATED = "compensated"
    AWAITING_APPROVAL = "awaiting_approval"
    HANDED_OFF = "handed_off"
    CLOSED = "closed"


class Case(BaseModel):
    case_id: str
    pnr: str
    state: CaseState
    rebook_count: int = 0
    total_issued_cents: int = 0
    email_sent: bool = False


class Eligibility(BaseModel):
    eligible: bool
    case_id: str | None = None
    reason: str  # e.g. "cancelled flight NA-417", "ticketed after announcement"


class VoucherKind(StrEnum):
    PARTNER_HOTEL = "partner_hotel"
    PARTNER_MEAL = "partner_meal"
    TRAVEL_CREDIT = "travel_credit"


class VoucherLine(BaseModel):
    voucher_id: str
    kind: VoucherKind
    expense_type: ExpenseType
    partner_id: str | None = None
    amount_cents: int = Field(ge=0)
    issued_at: datetime | None = None
    issued_by: str | None = None  # "agent", or the staff ID from the dashboard session


class Entitlement(BaseModel):
    """One voucher or repayment the passenger can get right now: what ``issue_vouchers``
    would issue for this expense type, without issuing it (round 2: V1-V3, P4, U10)."""

    kind: VoucherKind
    expense_type: ExpenseType
    partner_id: str | None = None
    amount_cents: int = Field(ge=0)


class IssueResult(BaseModel):
    lines: list[VoucherLine]
    case_total_cents: int
    needs_approval: bool  # True when the total would exceed CASE_CAP_CENTS; nothing issued yet


class RebookResult(BaseModel):
    ok: bool
    new_flight_id: str | None = None
    reason: str | None = None


class RebookConfirmation(BaseModel):
    """The passenger's confirmation click (C-17). Single use; the gateway checks it."""

    case_id: str
    flight_id: str
    session_id: str  # the session that clicked (RQ-26)
    confirmed_at: datetime
    consumed: bool = False


class CoreServices(Protocol):
    def get_booking(self, pnr: str) -> Booking: ...
    def get_case(self, case_id: str) -> Case: ...
    def check_eligibility(self, pnr: str) -> Eligibility: ...
    def record_rebook_confirmation(self, case_id: str, flight_id: str, session_id: str) -> None: ...
    def get_rebook_confirmation(self, case_id: str) -> RebookConfirmation | None: ...
    def rebook(self, case_id: str, flight_id: str) -> RebookResult: ...
    def issue_vouchers(
        self, case_id: str, expense_types: frozenset[ExpenseType], approved: bool = False
    ) -> IssueResult: ...  # approved=True is set only by the gateway, from D5 (C-8)
    def case_total_cents(self, case_id: str) -> int: ...
    def available_now(self, case_id: str) -> list[Entitlement]: ...  # read only, no receipt needed
    def hand_off(self, case_id: str) -> Case: ...  # R-M5(c): the gateway's handoff, and staff
    def list_vouchers(self, case_id: str) -> list[VoucherLine]: ...  # RQ-07: ledger, oldest first
    def daily_issued_cents(self, day: date) -> int: ...  # R-07: agent-issued, all cases, UTC day
    def send_email(self, case_id: str, template_id: str, note: str | None) -> str: ...
