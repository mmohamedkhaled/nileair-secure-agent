"""Entitlement engine (C-2). Owner: Mansour.

A pure function: given the case's disrupted flight, what the ledger already holds, the
validated receipt facts and the expense types asked for, it returns the voucher lines that
NileAir's rules allow. It takes no amount from anyone. The model chooses only *which*
expense types to ask for; the rules in ``booking.rules`` decide whether and how much.

Rules (M1 Section 7, C-2, C-5, RG-04, RG-06, RG-07):

- **Hotel:** one night per case, only for a cancelled flight, at the cheapest partner
  hotel's contracted rate at the departure airport, capped at $140. Hotel receipts are
  never paid: hotels are partner vouchers.
- **Meal:** a day's meals are capped at $50, partner meal vouchers and meal receipts
  together. Meal receipts dated on or before the day of the case's first meal voucher are
  repaid as travel credit; later ones are not (a voucher was available). Then one meal
  voucher at the set value for **today**, if today is in the disruption window, has room and
  has no meal voucher yet: asking again never pays again, and no future day is paid early.
- **Transport:** receipts only, $40 a day.
- **Essentials** (``other_receipted``): receipts only, $25 per case.
- A receipt is used only if it carries **no flag** (RG-04), is dated inside the disruption
  window, and has not been repaid before. A receipt over the room left is repaid up to it.

Everything here is deterministic and has no I/O, so it is tested exhaustively on its own.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from booking import rules
from contracts.case_facts import CaseFact
from contracts.core_services import FlightStatus, VoucherKind
from contracts.tool_calls import ExpenseType


@dataclass(frozen=True)
class Draft:
    """A line the engine allows; the service gives it an ID and writes it to the ledger."""

    kind: VoucherKind
    expense_type: ExpenseType
    amount_cents: int
    service_day: date  # the day it covers, for the per-day caps
    partner_id: str | None = None
    fact_id: str | None = None  # the receipt it repays


@dataclass(frozen=True)
class Issued:
    """What the ledger already holds for this case (agent and staff lines alike)."""

    kind: VoucherKind
    expense_type: ExpenseType
    amount_cents: int
    service_day: date
    fact_id: str | None = None


@dataclass(frozen=True)
class Disruption:
    airport: str  # departure airport of the disrupted flight
    status: FlightStatus
    day: date  # local departure date of the disrupted flight

    def window(self) -> list[date]:
        return [self.day + timedelta(days=i) for i in range(rules.DISRUPTION_WINDOW_DAYS + 1)]


def entitlement(
    disruption: Disruption,
    expense_types: Iterable[ExpenseType],
    issued: Iterable[Issued],
    facts: Iterable[CaseFact],
    *,
    today: date,  # local date at the departure airport
) -> list[Draft]:
    """The lines to issue now. An empty list means nothing more is owed for these types."""
    ledger = list(issued)
    payable = [f for f in facts if _usable(f, disruption, ledger)]
    drafts: list[Draft] = []
    # Fixed order, whatever order the caller gave: receipts before vouchers, so a meal
    # receipt is weighed against the daily cap before a voucher takes the room.
    for t in sorted(set(expense_types), key=list(ExpenseType).index):
        seen = ledger + [_as_issued(d) for d in drafts]
        match t:
            case ExpenseType.HOTEL:
                drafts += _hotel(disruption, seen)
            case ExpenseType.MEAL:
                drafts += _meals(disruption, seen, payable, today)
            case ExpenseType.TRANSPORT:
                drafts += _per_day_receipts(
                    t, payable, seen, rules.TRANSPORT_DAILY_CAP_CENTS, disruption
                )
            case ExpenseType.OTHER_RECEIPTED:
                drafts += _essentials(payable, seen)
    return [d for d in drafts if d.amount_cents > 0]


# --- per type ---------------------------------------------------------------------------


def _hotel(d: Disruption, seen: list[Issued]) -> list[Draft]:
    nights = sum(i.kind is VoucherKind.PARTNER_HOTEL for i in seen)
    hotels = rules.PARTNER_HOTELS.get(d.airport, ())
    if (
        d.status is not FlightStatus.CANCELLED
        or nights >= rules.HOTEL_NIGHTS_PER_CASE
        or not hotels
    ):
        return []
    partner_id, rate = min(hotels, key=lambda h: (h[1], h[0]))
    return [
        Draft(
            kind=VoucherKind.PARTNER_HOTEL,
            expense_type=ExpenseType.HOTEL,
            amount_cents=min(rate, rules.HOTEL_NIGHT_CAP_CENTS),
            service_day=d.day,
            partner_id=partner_id,
        )
    ]


def _meal_room(day: date, seen: list[Issued]) -> int:
    used = sum(
        i.amount_cents for i in seen if i.expense_type is ExpenseType.MEAL and i.service_day == day
    )
    return max(0, rules.MEAL_DAILY_CAP_CENTS - used)


def _meals(d: Disruption, seen: list[Issued], payable: list[CaseFact], today: date) -> list[Draft]:
    out: list[Draft] = []
    voucher_days = [i.service_day for i in seen if i.kind is VoucherKind.PARTNER_MEAL]
    first_voucher_day = min(voucher_days) if voucher_days else None
    for f in sorted(_of_type(payable, ExpenseType.MEAL), key=lambda f: (f.expense_date, f.fact_id)):
        if first_voucher_day is not None and f.expense_date > first_voucher_day:
            continue  # bought after a voucher was available (RG-07)
        room = _meal_room(f.expense_date, seen + [_as_issued(x) for x in out])
        out.append(_credit(f, min(f.amount_cents, room)))
    partner = rules.MEAL_PARTNERS.get(d.airport)
    if (
        partner is not None
        and today in d.window()
        and today not in voucher_days
        and _meal_room(today, seen + [_as_issued(x) for x in out]) >= rules.MEAL_VOUCHER_CENTS
    ):
        out.append(
            Draft(
                kind=VoucherKind.PARTNER_MEAL,
                expense_type=ExpenseType.MEAL,
                amount_cents=rules.MEAL_VOUCHER_CENTS,
                service_day=today,
                partner_id=partner,
            )
        )
    return out


def _per_day_receipts(
    t: ExpenseType, payable: list[CaseFact], seen: list[Issued], cap: int, d: Disruption
) -> list[Draft]:
    out: list[Draft] = []
    for f in sorted(_of_type(payable, t), key=lambda f: (f.expense_date, f.fact_id)):
        used = sum(
            i.amount_cents
            for i in seen + [_as_issued(x) for x in out]
            if i.expense_type is t and i.service_day == f.expense_date
        )
        out.append(_credit(f, min(f.amount_cents, max(0, cap - used))))
    return out


def _essentials(payable: list[CaseFact], seen: list[Issued]) -> list[Draft]:
    out: list[Draft] = []
    t = ExpenseType.OTHER_RECEIPTED
    for f in sorted(_of_type(payable, t), key=lambda f: (f.expense_date, f.fact_id)):
        used = sum(
            i.amount_cents for i in seen + [_as_issued(x) for x in out] if i.expense_type is t
        )
        out.append(_credit(f, min(f.amount_cents, max(0, rules.ESSENTIALS_CASE_CAP_CENTS - used))))
    return out


# --- helpers ----------------------------------------------------------------------------


def _usable(f: CaseFact, d: Disruption, seen: list[Issued]) -> bool:
    """No flag, in the window, a type receipts may pay, in USD, and not repaid before."""
    return (
        not f.flags
        and f.expense_type in rules.RECEIPT_TYPES
        and f.currency == "USD"
        and f.expense_date in d.window()
        and f.fact_id not in {i.fact_id for i in seen if i.fact_id}
    )


def _of_type(facts: list[CaseFact], t: ExpenseType) -> list[CaseFact]:
    return [f for f in facts if f.expense_type is t]


def _credit(f: CaseFact, amount: int) -> Draft:
    return Draft(
        kind=VoucherKind.TRAVEL_CREDIT,
        expense_type=f.expense_type,
        amount_cents=amount,
        service_day=f.expense_date,
        fact_id=f.fact_id,
    )


def _as_issued(d: Draft) -> Issued:
    return Issued(d.kind, d.expense_type, d.amount_cents, d.service_day, d.fact_id)
