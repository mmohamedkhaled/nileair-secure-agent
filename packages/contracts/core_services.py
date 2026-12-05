"""K3 - Core services API (booking, entitlement, notifier). Provider: Mansour.
Consumers: Khalil (gateway), Khaled (web app: eligibility and rebook confirmation).

Status: DRAFT - Mansour to confirm by Fri 20 Nov 2026.
Gateway additions (Khalil, 6 Dec): RebookConfirmation, get_rebook_confirmation, session_id on
record_rebook_confirmation, approved flag on issue_vouchers. Mansour to confirm.

Amounts are integer cents in USD. The entitlement engine computes every amount; no caller
ever passes one in (T-12, C-20).
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, Field

from contracts.tool_calls import ExpenseType

CASE_CAP_CENTS = 200_00  # case total above this needs a supervisor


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
    def record_rebook_confirmation(
        self, case_id: str, flight_id: str, session_id: str
    ) -> None: ...
    def get_rebook_confirmation(self, case_id: str) -> RebookConfirmation | None: ...
    def rebook(self, case_id: str, flight_id: str) -> RebookResult: ...
    def issue_vouchers(
        self, case_id: str, expense_types: frozenset[ExpenseType], approved: bool = False
    ) -> IssueResult: ...  # approved=True is set only by the gateway, from D5 (C-8)
    def case_total_cents(self, case_id: str) -> int: ...
    def send_email(self, case_id: str, template_id: str, note: str | None) -> str: ...
