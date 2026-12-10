"""Fake K3 core services, for the gateway's tests. Owner: Mansour. The real service is
``booking.service.BookingService``; this fake keeps the same methods with simpler rules.

Amounts are fixed per expense type, so a total over the $200 cap is easy to reach.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from contracts.core_services import (
    CASE_CAP_CENTS,
    Booking,
    Case,
    CaseState,
    Eligibility,
    Entitlement,
    IssueResult,
    RebookConfirmation,
    RebookResult,
    VoucherKind,
    VoucherLine,
)
from contracts.tool_calls import ExpenseType

AMOUNTS = {
    ExpenseType.HOTEL: (VoucherKind.PARTNER_HOTEL, 140_00),
    ExpenseType.MEAL: (VoucherKind.PARTNER_MEAL, 50_00),
    ExpenseType.TRANSPORT: (VoucherKind.TRAVEL_CREDIT, 30_00),
    ExpenseType.OTHER_RECEIPTED: (VoucherKind.TRAVEL_CREDIT, 25_00),
}


class FakeCore:
    def __init__(self, bookings: list[Booking], cases: list[Case]) -> None:
        self.bookings = {b.pnr: b for b in bookings}
        self.cases = {c.case_id: c for c in cases}
        self.confirmations: dict[str, RebookConfirmation] = {}
        self.emails: list[tuple[str, str, str | None]] = []
        self.rebooked: list[tuple[str, str]] = []
        self.issued: dict[str, list[VoucherLine]] = {}

    def get_booking(self, pnr: str) -> Booking:
        if pnr not in self.bookings:
            raise LookupError(pnr)
        return self.bookings[pnr]

    def get_case(self, case_id: str) -> Case:
        if case_id not in self.cases:
            raise LookupError(case_id)
        return self.cases[case_id]

    def check_eligibility(self, pnr: str) -> Eligibility:
        return Eligibility(eligible=False, reason="not used by the gateway")

    def record_rebook_confirmation(self, case_id: str, flight_id: str, session_id: str) -> None:
        self.confirmations[case_id] = RebookConfirmation(
            case_id=case_id,
            flight_id=flight_id,
            session_id=session_id,
            confirmed_at=datetime.now(UTC),
        )

    def get_rebook_confirmation(self, case_id: str) -> RebookConfirmation | None:
        return self.confirmations.get(case_id)

    def rebook(self, case_id: str, flight_id: str) -> RebookResult:
        conf = self.confirmations.get(case_id)
        if conf is None or conf.consumed or conf.flight_id != flight_id:
            return RebookResult(ok=False, reason="no confirmation")
        self.confirmations[case_id] = conf.model_copy(update={"consumed": True})
        case = self.cases[case_id]
        self.cases[case_id] = case.model_copy(
            update={"rebook_count": case.rebook_count + 1, "state": CaseState.REBOOKED}
        )
        self.rebooked.append((case_id, flight_id))
        return RebookResult(ok=True, new_flight_id=flight_id)

    def issue_vouchers(self, case_id, expense_types, approved: bool = False) -> IssueResult:
        case = self.cases[case_id]
        lines = [
            VoucherLine(
                voucher_id=f"V-{case_id}-{i}-{t.value}",
                kind=AMOUNTS[t][0],
                expense_type=t,
                amount_cents=AMOUNTS[t][1],
            )
            for i, t in enumerate(sorted(expense_types))
        ]
        total = case.total_issued_cents + sum(line.amount_cents for line in lines)
        if total > CASE_CAP_CENTS and not approved:
            return IssueResult(
                lines=[], case_total_cents=case.total_issued_cents, needs_approval=True
            )
        self.cases[case_id] = case.model_copy(
            update={"total_issued_cents": total, "state": CaseState.COMPENSATED}
        )
        self.issued.setdefault(case_id, []).extend(lines)
        return IssueResult(lines=lines, case_total_cents=total, needs_approval=False)

    def hand_off(self, case_id: str) -> Case:
        self.cases[case_id] = self.cases[case_id].model_copy(update={"state": CaseState.HANDED_OFF})
        return self.cases[case_id]

    def available_now(self, case_id: str) -> list[Entitlement]:
        issued = {ln.expense_type for ln in self.issued.get(case_id, [])}
        return [
            Entitlement(kind=AMOUNTS[t][0], expense_type=t, amount_cents=AMOUNTS[t][1])
            for t in (ExpenseType.HOTEL, ExpenseType.MEAL)
            if t not in issued
        ]

    def case_total_cents(self, case_id: str) -> int:
        return self.cases[case_id].total_issued_cents

    def list_vouchers(self, case_id: str) -> list[VoucherLine]:
        return list(self.issued.get(case_id, []))

    def daily_issued_cents(self, day: date) -> int:
        return sum(ln.amount_cents for lines in self.issued.values() for ln in lines)

    def send_email(self, case_id: str, template_id: str, note: str | None) -> str:
        self.emails.append((case_id, template_id, note))
        case = self.cases[case_id]
        self.cases[case_id] = case.model_copy(update={"email_sent": True})
        return f"MAIL-{len(self.emails)}"
